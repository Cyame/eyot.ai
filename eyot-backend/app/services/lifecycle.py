"""Atomic tenant-tree deletion and durable runtime cleanup intent.

Business mutation requests serialize per Organization before touching rows.
Runtime and deployment work keep the established Instance-row mutex. No K8s
side effect is performed inside this deletion transaction.
"""

import hashlib

from sqlalchemy import func, or_, select, text, update

from app.core.db import Base
from app.core.errors import NotFoundError
from app.models.central_hub import BrainstemSchedule, CentralHub, Vault
from app.models.collaboration import CollaborationRun
from app.models.config_upgrade import ConfigUpgrade, UpgradeConsumer
from app.models.deploy_record import DeployRecord
from app.models.entity import Entity
from app.models.instance import Instance, InstanceStatus
from app.models.lifecycle import RuntimeCleanup, RuntimeOrphan
from app.models.meeting import Meeting
from app.models.namespace_contract import NamespaceContract
from app.models.organization import Namespace
from app.models.organization_contract import OrganizationContract
from app.models.workspace import Membership, Workspace

ACTIVE_CLEANUPS = ("pending", "running", "failed", "blocked")


async def mutation_mutex(db, organization_id):
    key = int.from_bytes(hashlib.sha256(f"eyot:lifecycle:{organization_id}".encode()).digest()[:8],
                         "big", signed=True)
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


async def request_cleanup(db, instance, *, actor=None, source_kind="instance", source_id=None, operation_key=None):
    """Call under the Instance lock; keep one unfinished cleanup per body."""
    from app.core.resource_scope import load_resource_scope

    key = operation_key or f"delete:{instance.id}"
    old = await db.scalar(select(RuntimeCleanup).where(RuntimeCleanup.instance_id == instance.id,
        RuntimeCleanup.deleted_at.is_(None),
        or_(RuntimeCleanup.operation_key == key, RuntimeCleanup.status.in_(ACTIVE_CLEANUPS)))
        .order_by(RuntimeCleanup.status.in_(ACTIVE_CLEANUPS).desc(), RuntimeCleanup.created_at.desc()).limit(1))
    if old:
        if actor is not None and old.requested_by is None:
            old.requested_by = actor
        return old
    scope = await load_resource_scope(db, "workspace", instance.workspace_id, include_deleted=True)
    row = RuntimeCleanup(instance_id=instance.id, organization_id=scope.organization_id,
        namespace_id=scope.namespace_id, workspace_id=instance.workspace_id, requested_by=actor,
        source_kind=source_kind, source_id=source_id or instance.id, operation_key=key,
        retained=["namespace", "pvc", "shared", "work"])
    db.add(row)
    await db.flush()
    return row


async def _ids(db, model, condition):
    return list(await db.scalars(select(model.id).where(condition)))


async def delete_tree(db, kind, identifier, *, actor):
    """Revoke and soft-delete owned rows, leaving cleanup/history durable."""
    from app.core.resource_scope import load_resource_scope

    scope = await load_resource_scope(db, kind, identifier)
    await mutation_mutex(db, scope.organization_id)
    await db.flush()
    db.expire_all()
    scope = await load_resource_scope(db, kind, identifier)
    org_ids = [identifier] if kind == "organization" else []
    ns_ids = ([identifier] if kind == "namespace" else
              await _ids(db, Namespace, Namespace.org_id.in_(org_ids)) if org_ids else [])
    ws_ids = ([identifier] if kind == "workspace" else
              await _ids(db, Workspace, Workspace.namespace_id.in_(ns_ids)) if ns_ids else [])
    entity_ids = ([identifier] if kind == "entity" else
                  await _ids(db, Entity, Entity.namespace_id.in_(ns_ids)) if ns_ids else [])
    instances = list(await db.scalars(select(Instance).where(or_(
        Instance.id == identifier if kind == "instance" else False,
        Instance.workspace_id.in_(ws_ids), Instance.entity_id.in_(entity_ids),
    )).order_by(Instance.id).with_for_update().execution_options(populate_existing=True)))
    instance_ids = [row.id for row in instances]
    cleanup = []
    for instance in instances:
        cleanup.append(await request_cleanup(db, instance, actor=actor, source_kind=kind, source_id=identifier))
        instance.proxy_token = None
        instance.status = InstanceStatus.deleting.value

    hubs = await _ids(db, CentralHub, CentralHub.workspace_id.in_(ws_ids))
    vaults = await _ids(db, Vault, Vault.workspace_id.in_(ws_ids))
    meetings = await _ids(db, Meeting, Meeting.workspace_id.in_(ws_ids))
    org_contracts = await _ids(db, OrganizationContract, OrganizationContract.organization_id.in_(org_ids))
    ns_contracts = await _ids(db, NamespaceContract, NamespaceContract.namespace_id.in_(ns_ids))
    models = {mapper.class_.__name__: mapper.class_ for mapper in Base.registry.mappers}
    base_ids = await _ids(db, models["BaseClass"], or_(
        models["BaseClass"].organization_id.in_(org_ids), models["BaseClass"].namespace_id.in_(ns_ids)))
    gene_ids = await _ids(db, models["AiGene"], or_(
        models["AiGene"].organization_id.in_(org_ids), models["AiGene"].namespace_id.in_(ns_ids)))
    cap_ids = await _ids(db, models["CapabilityMarketEntry"], or_(
        models["CapabilityMarketEntry"].organization_id.in_(org_ids),
        models["CapabilityMarketEntry"].namespace_id.in_(ns_ids)))
    providers = await _ids(db, models["OrganizationProvider"],
                           models["OrganizationProvider"].organization_id.in_(org_ids))
    affected_upgrades = list(await db.scalars(select(UpgradeConsumer.upgrade_id).where(
        UpgradeConsumer.instance_id.in_(instance_ids), UpgradeConsumer.deleted_at.is_(None))))
    await db.execute(update(ConfigUpgrade).where(ConfigUpgrade.id.in_(affected_upgrades),
        ConfigUpgrade.status.in_(["pending", "running", "blocked", "failed"])).values(
            status="failed", error_code="upgrade.consumer_deleted"))
    await db.execute(update(UpgradeConsumer).where(UpgradeConsumer.upgrade_id.in_(affected_upgrades),
        UpgradeConsumer.deleted_at.is_(None)).values(deleted_at=func.now()))
    await db.execute(update(BrainstemSchedule).where(BrainstemSchedule.central_hub_id.in_(hubs),
        BrainstemSchedule.deleted_at.is_(None)).values(enabled=False, next_run_at=None,
                                                      last_error_code="lifecycle.resource_deleted"))
    await db.execute(update(CollaborationRun).where(CollaborationRun.workspace_id.in_(ws_ids),
        CollaborationRun.status.in_(["due", "dispatched", "applied"]),
        CollaborationRun.deleted_at.is_(None)).values(status="cancelled", error_code="lifecycle.resource_deleted"))
    await db.execute(update(DeployRecord).where(DeployRecord.instance_id.in_(instance_ids),
        DeployRecord.status.in_(["pending", "running"]), DeployRecord.deleted_at.is_(None)).values(
            status="cancelled", finished_at=func.now()))
    from app.models.execution import RuntimeControlRequest
    from app.models.inject_queue import InstanceInjectQueue
    await db.execute(update(InstanceInjectQueue).where(InstanceInjectQueue.instance_id.in_(instance_ids),
        InstanceInjectQueue.status.in_(["pending", "delivered"]), InstanceInjectQueue.deleted_at.is_(None))
        .values(status="failed", error_message="lifecycle.resource_deleted", lease_until=None))
    await db.execute(update(RuntimeControlRequest).where(RuntimeControlRequest.instance_id.in_(instance_ids),
        RuntimeControlRequest.status.in_(["requested", "accepted"]), RuntimeControlRequest.deleted_at.is_(None))
        .values(status="failed", error_code="lifecycle.resource_deleted", confirmed=False))
    ownership = {"organization_id": org_ids, "namespace_id": ns_ids, "workspace_id": ws_ids,
                 "instance_id": instance_ids, "entity_id": entity_ids, "central_hub_id": hubs,
                 "vault_id": vaults, "meeting_id": meetings, "base_class_id": base_ids,
                 "ai_gene_id": gene_ids, "capability_id": cap_ids, "provider_id": providers}
    roots = {"Organization": org_ids, "Namespace": ns_ids, "Workspace": ws_ids, "Entity": entity_ids,
             "Instance": instance_ids, "BaseClass": base_ids, "AiGene": gene_ids,
             "CapabilityMarketEntry": cap_ids, "OrganizationProvider": providers}
    # Events and reclamation facts are audit records, not active business data.
    for name, model in models.items():
        if model in {RuntimeCleanup, RuntimeOrphan} or name == "Event":
            continue
        conditions = [getattr(model, column).in_(values) for column, values in ownership.items()
                      if values and hasattr(model, column)]
        if name == "Namespace" and org_ids:
            conditions.append(Namespace.org_id.in_(org_ids))
        if name == "OrganizationContractGene" and org_contracts:
            conditions.append(model.contract_id.in_(org_contracts))
        if name == "NamespaceContractGene" and ns_contracts:
            conditions.append(model.contract_id.in_(ns_contracts))
        if roots.get(name):
            conditions.append(model.id.in_(roots[name]))
        if conditions:
            await db.execute(update(model).where(or_(*conditions), model.deleted_at.is_(None))
                             .values(deleted_at=func.now()))
    # Removing an Instance also removes every Passage touching its seat, even
    # when the Workspace itself remains live.
    if instance_ids and not ws_ids:
        from app.core.topology_cleanup import soft_delete_passages_touching
        seat_ids = await _ids(db, Membership, Membership.instance_id.in_(instance_ids))
        await soft_delete_passages_touching(db, seat_ids)
    await db.flush()
    return cleanup


async def finish_revocation(db, records):
    """Commit intent first, then disconnect old transports and stop deploy tasks."""
    from app.core.instance_identity import disconnect_instance
    from app.services.deploy_service import cancel_deploy_task

    await db.commit()
    for row in records:
        ids = list(await db.scalars(select(DeployRecord.id).where(DeployRecord.instance_id == row.instance_id)))
        for identifier in ids:
            cancel_deploy_task(identifier)
        await disconnect_instance(row.instance_id)


async def assert_instance_live(db, instance_id):
    row = await db.scalar(select(Instance).where(Instance.id == instance_id).with_for_update()
                          .execution_options(populate_existing=True))
    if row is None or row.deleted_at is not None or row.status == "deleting":
        raise NotFoundError("instance.not_found", "errors.instance.not_found", "Instance no longer exists")
    return row


async def assert_no_cleanup(db, instance_id):
    from app.core.errors import ConflictError
    row = await db.scalar(select(RuntimeCleanup.id).where(RuntimeCleanup.instance_id == instance_id,
        RuntimeCleanup.status.in_(ACTIVE_CLEANUPS), RuntimeCleanup.deleted_at.is_(None)))
    if row:
        raise ConflictError("cleanup.required", "errors.cleanup.required", "Runtime cleanup must finish before deploy")
