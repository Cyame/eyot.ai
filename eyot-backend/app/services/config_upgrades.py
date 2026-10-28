"""Persisted upgrade coordination. No runtime application is inferred from deployment."""
from copy import deepcopy
from datetime import timedelta

from sqlalchemy import select

from app.core.effective_config import resolve_effective_config
from app.core.errors import ConflictError, NotFoundError
from app.core.gene_versions import content_hash, require_version
from app.models.config_upgrade import ConfigUpgrade, UpgradeConsumer
from app.models.entity import Entity
from app.models.instance import Instance
from app.models.junctions import EntityAiGene
from app.services.execution_store import active_execution, lock_state, utcnow


def reject(code, message):
    return ConflictError("upgrade." + code, "errors.upgrade." + code, message)


def migration_chain(source, target, releases):
    if source.id == target.id:
        return []
    # Each target release declares an unambiguous edge from an earlier version.
    queue = [(source.version, [])]
    visited = set()
    while queue:
        version, steps = queue.pop(0)
        if version in visited:
            continue
        visited.add(version)
        for release in releases:
            for migration in release.migrations:
                if migration.get("from_version") != version:
                    continue
                edge = {**deepcopy(migration), "to_version": release.version, "release_id": release.id}
                chain = [*steps, edge]
                if release.id == target.id:
                    return chain
                queue.append((release.version, chain))
    raise reject("migration_missing", "Declare a migration path or an explicit no-data-change edge")


def validate_migration(step):
    from pathlib import PurePosixPath

    if step.get("no_data_change") is True:
        if step.get("directories"):
            raise reject("migration_invalid", "A no-data-change edge cannot migrate directories")
        return
    if not step.get("directories"):
        raise reject("migration_invalid", "A migration must declare its directories")
    for item in step["directories"]:
        path = item.get("path", "")
        parts = PurePosixPath(path).parts
        if (item.get("scope") not in {"shared", "private"} or not parts or path.startswith("/")
                or any(p.startswith(".") for p in parts) or "\\" in path):
            raise reject("migration_invalid", "Only declared relative asset data directories can be migrated")
        if item["scope"] == "private" and parts[0] in {"shared", "memory"}:
            raise reject("migration_invalid", "Private migration cannot target a shared or memory directory")
        if not isinstance(item.get("script"), str) or not isinstance(item.get("verify"), str):
            raise reject("migration_invalid", "Migration and verification entry scripts are required")


async def preview(db, entity_id, versions, instance_id=None):
    from app.core.knowledge_spawn import build_knowledge_snapshot
    from app.models.gene_version import GeneVersion

    entity = await db.get(Entity, entity_id)
    if not entity or entity.deleted_at:
        raise NotFoundError("entity.not_found", "errors.entity.not_found", "Entity not found")
    effective = await resolve_effective_config(db, entity)
    links = {link.ai_gene_id: link for link in await db.scalars(select(EntityAiGene).where(
        EntityAiGene.entity_id == entity_id, EntityAiGene.deleted_at.is_(None)))}
    source_instance = await db.get(Instance, instance_id) if instance_id else None
    if instance_id and (source_instance is None or source_instance.deleted_at
                        or source_instance.entity_id != entity_id):
        raise reject("instance_invalid", "Instance does not belong to Entity")
    source_overrides = ((source_instance.runtime_config or {}).get("gene_version_overrides", {})
                        if source_instance else {})
    targets, steps = {}, []
    for gene_id, version_id in versions.items():
        if gene_id not in links:
            raise reject("gene_not_bound", "Upgrade only genes bound to this Entity")
        source = await require_version(db, gene_id, source_overrides.get(gene_id, links[gene_id].gene_version_id))
        target = await require_version(db, gene_id, version_id)
        releases = list(await db.scalars(select(GeneVersion).where(
            GeneVersion.ai_gene_id == gene_id, GeneVersion.deleted_at.is_(None))))
        chain = migration_chain(source, target, releases)
        for step in chain:
            validate_migration(step)
        steps.extend(chain)
        targets[gene_id] = {"source_id": source.id, "version_id": target.id,
                            "version": target.version, "content_hash": target.content_hash}
    directories = {(d["scope"], d["path"]) for step in steps for d in step.get("directories", [])}
    for scope, path in directories:
        if any(other_scope == scope and other_path != path and other_path.startswith(path + "/")
               for other_scope, other_path in directories):
            raise reject("migration_invalid", "Overlapping directory roots are not supported")
    instances = list(await db.scalars(select(Instance).where(
        Instance.entity_id == entity_id, Instance.deleted_at.is_(None)).order_by(Instance.id)))
    if instance_id:
        instances = [i for i in instances if i.id == instance_id]
        if not instances:
            raise reject("instance_invalid", "Instance does not belong to Entity")
    if not instance_id:
        for instance in instances:
            overrides = (instance.runtime_config or {}).get("gene_version_overrides", {})
            if any(overrides.get(gene_id, links[gene_id].gene_version_id) != links[gene_id].gene_version_id
                   for gene_id in versions):
                raise reject("mixed_source_versions", "Align private source versions before a shared upgrade")
    shared = any(d["scope"] == "shared" for s in steps for d in s.get("directories", []))
    if instance_id and shared:
        raise reject("shared_requires_entity", "Shared data migration requires Entity-wide coordination")
    consumers = {i.id: i for i in instances}
    if shared:
        for inst in await db.scalars(select(Instance).where(
            Instance.workspace_id.in_({i.workspace_id for i in instances}), Instance.deleted_at.is_(None))):
            consumers[inst.id] = inst
    snapshots = {}
    from app.core.asset_contract import validate_assets
    from app.core.effective_config import merge_capabilities
    for inst in instances:
        config = deepcopy(effective)
        from app.core.effective_config import apply_instance_gene_overrides
        config = await apply_instance_gene_overrides(
            db, config, (inst.runtime_config or {}).get("gene_version_overrides"))
        if targets:
            # Remove only the old gene contributions, keeping direct bindings.
            from app.core.capabilities import capability_to_dict
            from app.models.capability_market import CapabilityMarketEntry
            from app.models.junctions import EntityCapability
            caps = [capability_to_dict(c) for c in await db.scalars(select(CapabilityMarketEntry).join(
                EntityCapability, EntityCapability.capability_id == CapabilityMarketEntry.id).where(
                    EntityCapability.entity_id == entity_id, EntityCapability.deleted_at.is_(None),
                    CapabilityMarketEntry.deleted_at.is_(None)))]
            required = set()
            for gene in config["gene_versions"]:
                selected = targets.get(gene["id"], {})
                release = await require_version(db, gene["id"], selected.get("version_id", gene["version_id"]))
                caps.extend(release.manifest.get("capabilities", []))
                required.update(release.manifest.get("required_knowledge", []))
                gene.update(version_id=release.id, version=release.version, content_hash=release.content_hash)
            config["default_capabilities"] = merge_capabilities(caps)
            for cap in caps:
                required.update(cap.get("required_knowledge") or [])
            config["required_knowledge"] = sorted(required)
            config.pop("configuration_hash", None)
            config["configuration_hash"] = content_hash(config)
        assets = validate_assets(config["default_capabilities"])
        knowledge = await build_knowledge_snapshot(db, inst, entity, required=config["required_knowledge"])
        snapshots[inst.id] = {"agent_config": config, "knowledge": knowledge, "assets": assets}
    for iid, consumer in consumers.items():
        if iid in snapshots:
            continue
        owner = await db.get(Entity, consumer.entity_id)
        current = await resolve_effective_config(db, owner)
        current = await apply_instance_gene_overrides(db, current,
            (consumer.runtime_config or {}).get("gene_version_overrides"))
        knowledge = await build_knowledge_snapshot(db, consumer, owner, required=current["required_knowledge"])
        snapshots[iid] = {"agent_config": current, "knowledge": knowledge,
                          "assets": validate_assets(current["default_capabilities"])}
    plan = {"entity_id": entity_id, "instance_id": instance_id, "targets": targets,
            "steps": steps, "instances": sorted(i.id for i in instances), "consumers": sorted(consumers),
            "workspaces": sorted({i.workspace_id for i in consumers.values()}),
            "source_hash": effective["configuration_hash"], "snapshots": snapshots}
    plan["preview_hash"] = content_hash(plan)
    return plan


async def create(db, plan, *, actor, key, expected_hash):
    await db.scalar(select(Entity).where(Entity.id == plan["entity_id"]).with_for_update())
    existing = await db.scalar(select(ConfigUpgrade).where(ConfigUpgrade.entity_id == plan["entity_id"],
        ConfigUpgrade.request_key == key, ConfigUpgrade.deleted_at.is_(None)))
    if existing:
        if existing.request_hash != expected_hash:
            raise reject("request_conflict", "Idempotency key already identifies another preview")
        return existing
    if plan["preview_hash"] != expected_hash:
        raise reject("preview_stale", "Configuration changed; preview again")
    row = ConfigUpgrade(entity_id=plan["entity_id"], requested_by=actor, request_key=key,
                        request_hash=expected_hash, plan=plan, progress={})
    db.add(row)
    await db.flush()
    return row


async def apply(db, row):
    if row.status not in {"pending", "blocked", "failed"}:
        return row
    if row.status == "pending":
        current = await preview(db, row.entity_id,
            {g: t["version_id"] for g, t in row.plan["targets"].items()}, row.plan["instance_id"])
        if current["preview_hash"] != row.request_hash:
            raise reject("preview_stale", "Configuration changed; preview again")
    from app.models.workspace import Workspace
    for wid in row.plan["workspaces"]:
        await db.scalar(select(Workspace).where(Workspace.id == wid).with_for_update())
    for iid in row.plan["consumers"]:
        state = await lock_state(db, iid)
        reservation = await db.scalar(select(UpgradeConsumer).where(
            UpgradeConsumer.instance_id == iid, UpgradeConsumer.deleted_at.is_(None)))
        if reservation and reservation.upgrade_id != row.id:
            raise reject("consumer_busy", "Another upgrade owns a shared-data consumer")
        if not reservation:
            run = await active_execution(db, iid)
            db.add(UpgradeConsumer(upgrade_id=row.id, instance_id=iid,
                                   cutoff_sequence=state.input_sequence,
                                   execution_id=run.id if run else None))
    row.status, row.error_code = "running", None
    row.attempt += 1
    row.deadline = utcnow() + timedelta(minutes=10)
    await db.flush()
    return row


async def consumer_gate(db, instance_id):
    return await db.scalar(select(UpgradeConsumer).where(
        UpgradeConsumer.instance_id == instance_id, UpgradeConsumer.deleted_at.is_(None)))


async def advance(db, row, driver):
    """Driver performs idempotent K8s operations; row lock serializes coordinators."""
    if row.status != "running":
        return
    # Deletion takes Instance locks before cancelling this upgrade. Recheck
    # after the same locks so a stale coordinator cannot create migration jobs.
    consumers = list(await db.scalars(select(Instance).where(Instance.id.in_(row.plan["consumers"]))
        .order_by(Instance.id).with_for_update().execution_options(populate_existing=True)))
    await db.refresh(row)
    if row.deleted_at or row.status != "running":
        return
    if len(consumers) != len(row.plan["consumers"]) or any(i.deleted_at or i.status == "deleting" for i in consumers):
        row.status, row.error_code = "failed", "upgrade.consumer_deleted"
        return
    if row.deadline and utcnow() >= row.deadline:
        row.status, row.error_code = "blocked", "upgrade.timeout"
        return
    previous_phase = row.phase
    if row.phase == "draining":
        for iid in row.plan["consumers"]:
            run = await active_execution(db, iid)
            if run:
                return
        row.phase = "stopping"
    elif row.phase == "stopping":
        for iid in row.plan["consumers"]:
            if not await driver.stop(iid):
                return
        row.phase = "migrating"
    elif row.phase == "migrating":
        if not await driver.migrate(row):
            return
        row.phase = "starting"
    elif row.phase == "starting":
        if not await driver.start(row):
            return
        row.phase = "confirming"
    elif row.phase == "confirming":
        for iid in row.plan["consumers"]:
            instance = await db.get(Instance, iid)
            runtime = instance.runtime_config or {}
            state = await lock_state(db, iid)
            if (not state.runtime_ready or runtime.get("configuration_status") != "applied" or
                runtime.get("applied_upgrade_id") != row.id):
                return
        if not row.plan["instance_id"]:
            for gene_id, target in row.plan["targets"].items():
                link = await db.scalar(select(EntityAiGene).where(EntityAiGene.entity_id == row.entity_id,
                    EntityAiGene.ai_gene_id == gene_id, EntityAiGene.deleted_at.is_(None)))
                if link is None or link.gene_version_id != target["source_id"]:
                    raise reject("binding_changed", "Binding changed during upgrade")
                link.gene_version_id = target["version_id"]
        for link in await db.scalars(select(UpgradeConsumer).where(
            UpgradeConsumer.upgrade_id == row.id, UpgradeConsumer.deleted_at.is_(None))):
            link.soft_delete()
        if not row.plan["instance_id"] and row.plan["targets"]:
            from app.core.capabilities import bump_entity_migration_hash
            await bump_entity_migration_hash(db, await db.get(Entity, row.entity_id))
        for iid in row.plan["consumers"]:
            instance = await db.get(Instance, iid)
            runtime = dict(instance.runtime_config or {})
            runtime.pop("upgrade_snapshot", None)
            if iid not in row.plan["instances"]:
                instance.runtime_config = runtime
                continue
            if row.plan["instance_id"]:
                runtime["gene_version_overrides"] = {**runtime.get("gene_version_overrides", {}),
                    **{g: t["version_id"] for g, t in row.plan["targets"].items()}}
            else:
                runtime["gene_version_overrides"] = {g: v for g, v in runtime.get("gene_version_overrides", {}).items()
                    if g not in row.plan["targets"]}
            instance.runtime_config = runtime
        row.status, row.phase = "applied", "complete"
    if row.phase != previous_phase:
        row.deadline = utcnow() + timedelta(minutes=10)
    await db.flush()


async def assert_entity_mutable(db, entity_id):
    reservation = await db.scalar(select(UpgradeConsumer.id).join(
        Instance, Instance.id == UpgradeConsumer.instance_id).where(
            Instance.entity_id == entity_id, Instance.deleted_at.is_(None),
            UpgradeConsumer.deleted_at.is_(None)).limit(1))
    if reservation:
        raise reject("consumer_busy", "Configuration is reserved by a coordinated upgrade")


async def assert_workspace_available(db, workspace_id):
    from app.models.workspace import Workspace
    await db.scalar(select(Workspace).where(Workspace.id == workspace_id).with_for_update())
    active = await db.scalar(select(UpgradeConsumer.id).join(Instance).where(
        Instance.workspace_id == workspace_id, Instance.deleted_at.is_(None),
        UpgradeConsumer.deleted_at.is_(None)).limit(1))
    if active:
        raise reject("consumer_busy", "Wait for the shared workspace upgrade before creating a consumer")
