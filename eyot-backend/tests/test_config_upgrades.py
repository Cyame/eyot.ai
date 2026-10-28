from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.errors import ConflictError
from app.core.gene_versions import publish_version
from app.models.ai_gene import AiGene
from app.models.config_upgrade import ConfigUpgrade, UpgradeConsumer
from app.models.entity import Entity
from app.models.junctions import EntityAiGene
from app.services.config_upgrades import advance, apply, create, migration_chain, preview
from app.services.execution_store import create_execution, utcnow


async def upgrade_row(db, instance, phase, consumers=None, identifier=None):
    from app.models.user import User
    user = User(username=str(uuid4()), email=f"{uuid4()}@fixture.invalid", password_hash="synthetic")
    db.add(user)
    await db.flush()
    row = ConfigUpgrade(id=identifier or str(uuid4()), entity_id=instance.entity_id, requested_by=user.id,
        request_key=str(uuid4()), request_hash="a" * 64, status="running", phase=phase,
        deadline=utcnow() + timedelta(minutes=1), plan={"consumers": consumers or [instance.id]})
    db.add(row)
    await db.flush()
    return row


@pytest.mark.asyncio
async def test_preview_is_read_only_and_upgrade_is_idempotent(session, instance_factory, monkeypatch):
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    inst = await instance_factory()
    entity = await session.get(Entity, inst.entity_id)
    from app.models.organization import Namespace
    ns = await session.get(Namespace, entity.namespace_id)
    gene = AiGene(slug="upgrade-" + str(uuid4()), name="Upgrade", scope="org", organization_id=ns.org_id)
    session.add(gene)
    await session.flush()
    first = await publish_version(session, gene, manifest={"capabilities": []})
    second = await publish_version(session, gene, manifest={"capabilities": []}, version="v0.1.1",
                                   migrations=[{"from_version": first.version, "no_data_change": True}])
    session.add(EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id, gene_version_id=first.id))
    await session.flush()
    plan = await preview(session, entity.id, {gene.id: second.id})
    assert not session.new and not session.dirty
    assert plan["targets"][gene.id]["version_id"] == second.id
    with pytest.raises(ConflictError):
        await create(session, plan, actor="unused", key="a", expected_hash="0"*64)
    # factory supplies an owner contract, use its actor for FK.
    from sqlalchemy import select

    from app.models.user import User
    user = User(username=str(uuid4()), email="upgrade@example.test", password_hash="fixture-only")
    session.add(user)
    await session.flush()
    actor = user.id
    row = await create(session, plan, actor=actor, key="a", expected_hash=plan["preview_hash"])
    again = await create(session, plan, actor=actor, key="a", expected_hash=plan["preview_hash"])
    assert row.id == again.id
    await apply(session, row)
    assert row.status == "running"
    assert await session.scalar(select(UpgradeConsumer).where(UpgradeConsumer.upgrade_id == row.id))


@pytest.mark.asyncio
async def test_drain_waits_and_timeout_never_marks_applied(session, instance_factory):
    inst = await instance_factory()
    run = await create_execution(session, inst.id, root_turn_id=str(uuid4()))
    run.status = "paused"
    row = await upgrade_row(session, inst, "draining")
    class Driver:
        async def stop(self, iid):
            raise AssertionError("must not stop before draining")
    await advance(session, row, Driver())
    assert row.phase == "draining"
    row.deadline = utcnow()-timedelta(seconds=1)
    await advance(session, row, Driver())
    assert row.status == "blocked" and row.error_code == "upgrade.timeout"


def test_migration_requires_explicit_path():
    old = SimpleNamespace(id="old", version="v0.1.0", migrations=[])
    new = SimpleNamespace(id="new", version="v0.1.1", migrations=[])
    with pytest.raises(ConflictError):
        migration_chain(old, new, [old, new])
    new.migrations = [{"from_version": "v0.1.0", "no_data_change": True}]
    assert migration_chain(old, new, [old, new])[0]["to_version"] == "v0.1.1"


@pytest.mark.asyncio
async def test_stop_proof_and_migration_success_are_required(session, instance_factory):
    inst = await instance_factory()
    row = await upgrade_row(session, inst, "stopping")
    class Driver:
        stopped = False
        migrated = False
        async def stop(self, iid):
            return self.stopped
        async def migrate(self, upgrade):
            return self.migrated
    driver = Driver()
    await advance(session, row, driver)
    assert row.phase == "stopping"
    driver.stopped = True
    await advance(session, row, driver)
    assert row.phase == "migrating"
    await advance(session, row, driver)
    assert row.phase == "migrating"
    driver.migrated = True
    await advance(session, row, driver)
    assert row.phase == "starting"


def test_private_migration_cannot_claim_shared_data():
    from app.services.config_upgrades import validate_migration
    with pytest.raises(ConflictError):
        validate_migration({"directories": [{"scope": "private", "path": "shared/data", "script": "", "verify": ""}]})
    with pytest.raises(ConflictError):
        validate_migration({"directories": [{"scope": "shared", "path": "../data", "script": "", "verify": ""}]})


@pytest.mark.asyncio
async def test_batch_restart_reserves_without_claiming_applied(session, instance_factory, monkeypatch):
    from app.api.v1.instances import batch_restart_instances
    from app.models.user import User
    from app.schemas.instance_actions import BatchRestartRequest
    from app.services.config_upgrades import consumer_gate

    async def authorize(*args, **kwargs):
        return None
    monkeypatch.setattr("app.api.v1.instances.require_workspace_permission", authorize)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    first = await instance_factory(active_hash="old-first", status="running")
    second = await instance_factory(entity_id=first.entity_id, active_hash="old-second", status="running")
    user = User(username=str(uuid4()), email="batch@example.test", password_hash="fixture")
    session.add(user)
    await session.flush()
    result = await batch_restart_instances(BatchRestartRequest(instance_ids=[first.id, second.id]),
        session, SimpleNamespace(user_id=user.id))
    assert result.application_status == "pending" and len(result.upgrade_ids) == 2
    assert first.active_hash == "old-first" and second.active_hash == "old-second"
    assert first.status == second.status == "running"
    assert await consumer_gate(session, first.id) and await consumer_gate(session, second.id)
    from app.models.config_upgrade import ConfigUpgrade
    from app.services.execution_store import lock_state
    for iid, upgrade_id in zip(result.instance_ids, result.upgrade_ids, strict=True):
        instance = await session.get(type(first), iid)
        instance.runtime_config = {**(instance.runtime_config or {}), "configuration_status": "applied",
                                   "applied_upgrade_id": upgrade_id}
        state = await lock_state(session, iid)
        state.runtime_ready = True
        row = await session.get(ConfigUpgrade, upgrade_id)
        row.phase = "confirming"
        await session.flush()
        await advance(session, row, None)
        assert row.status == "applied"



@pytest.mark.asyncio
async def test_shared_preview_freezes_other_consumers_and_target_knowledge(session, instance_factory, monkeypatch):
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    first = await instance_factory()
    other = await instance_factory(workspace_id=first.workspace_id)
    entity = await session.get(Entity, first.entity_id)
    from app.models.organization import Namespace
    ns = await session.get(Namespace, entity.namespace_id)
    gene = AiGene(slug="shared-upgrade", name="Shared", scope="org", organization_id=ns.org_id)
    session.add(gene)
    await session.flush()
    old = await publish_version(session, gene, manifest={"capabilities": []})
    new = await publish_version(session, gene, manifest={"capabilities": [], "required_knowledge": ["new-key"]},
        migrations=[{"from_version": old.version, "directories": [{"scope": "shared", "path": "records",
                      "script": "void 0", "verify": "void 0"}]}])
    session.add(EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id, gene_version_id=old.id))
    await session.flush()
    plan = await preview(session, entity.id, {gene.id: new.id})
    assert plan["instances"] == [first.id]
    assert set(plan["snapshots"]) == {first.id, other.id}
    assert plan["snapshots"][other.id]["agent_config"]["entity_id"] == other.entity_id
    assert plan["snapshots"][first.id]["knowledge"]["missing"] == ["new-key"]


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["runtime_ready", "configuration_status", "applied_upgrade_id"])
async def test_partial_start_never_completes_or_releases_gate(session, instance_factory, missing):
    from app.services.execution_store import lock_state
    first = await instance_factory(active_hash="old")
    second = await instance_factory(entity_id=first.entity_id, active_hash="old")
    upgrade_id = str(uuid4())
    for instance in (first, second):
        state = await lock_state(session, instance.id)
        state.runtime_ready = True
        instance.runtime_config = {"configuration_status": "applied", "applied_upgrade_id": upgrade_id}
    if missing == "runtime_ready":
        (await lock_state(session, second.id)).runtime_ready = False
    else:
        second.runtime_config = {**second.runtime_config, missing: "stale"}
    row = await upgrade_row(session, first, "confirming", [first.id, second.id], upgrade_id)
    await advance(session, row, None)
    assert row.status == "running" and row.phase == "confirming"
    assert first.active_hash == second.active_hash == "old"
