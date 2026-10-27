from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.asset_contract import validate_assets
from app.core.config import settings
from app.core.effective_config import resolve_effective_config
from app.core.errors import ConflictError, ValidationError
from app.core.gene_versions import publish_version
from app.models.ai_gene import AiGene
from app.models.capability_market import CapabilityMarketEntry
from app.models.entity import Entity
from app.models.gene_version import GeneVersion
from app.models.junctions import EntityAiGene, EntityCapability
from app.models.knowledge import KnowledgeEntry
from app.models.learning_operation import LearningOperation
from app.models.memory import Memory
from app.models.organization import Namespace
from app.models.user import User
from app.schemas.learning import DistillRequest
from app.services.clone import clone_entity


@pytest.mark.asyncio
async def test_clone_private_graph_pins_and_credentials(session, entity_factory, monkeypatch):
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    entity = await entity_factory(has_knowledge=["manual", "secret"])
    ns = await session.get(Namespace, entity.namespace_id)
    gene = AiGene(slug="clone-gene", name="Source", scope="org", organization_id=ns.org_id)
    cap = CapabilityMarketEntry(name="native-skill", type="skill", scope="org", organization_id=ns.org_id,
        config_template={"body": "Do the work", "credential_refs": {"TOKEN": "secret"}}, created_via="manual")
    session.add_all([gene, cap])
    await session.flush()
    first = await publish_version(session, gene, manifest={"capabilities": [
        {"name": "gene-skill", "type": "skill", "config_template": {"body": "old release"}}]})
    await publish_version(session, gene, manifest={"capabilities": []}, version="v0.1.1")
    session.add_all([
        EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id, gene_version_id=first.id),
        EntityCapability(entity_id=entity.id, capability_id=cap.id),
        KnowledgeEntry(key="manual", title="Manual", body="Useful instructions", content_kind="document",
                       scope="org", organization_id=ns.org_id),
        KnowledgeEntry(key="secret", title="Token", body="", content_kind="credential",
                       credential_encrypted="source-secret", scope="org", organization_id=ns.org_id),
    ])
    await session.flush()
    cloned = await clone_entity(session, source_id=entity.id, actor_user_id="actor")
    link = await session.scalar(select(EntityAiGene).where(EntityAiGene.entity_id == cloned.id))
    assert link.ai_gene_id != gene.id and link.gene_version_id != first.id
    pinned = await session.get(GeneVersion, link.gene_version_id)
    assert pinned.version == "v0.1.0" and pinned.manifest == first.manifest
    owned = await session.scalar(select(EntityCapability).where(EntityCapability.entity_id == cloned.id))
    assert owned.capability_id != cap.id
    credentials = list(await session.scalars(select(KnowledgeEntry).where(
        KnowledgeEntry.key.in_(cloned.has_knowledge), KnowledgeEntry.content_kind == "credential")))
    assert len(credentials) == 1 and credentials[0].binding_status == "unbound"
    assert credentials[0].credential_encrypted is None and credentials[0].body == ""
    gene.soft_delete()
    cap.soft_delete()
    entity.soft_delete()
    await session.flush()
    effective = await resolve_effective_config(session, cloned)
    assets = validate_assets(effective["default_capabilities"])["assets"]
    assert {a["name"] for a in assets} == {"gene-skill", "native-skill"}
    native = next(a for a in assets if a["name"] == "native-skill")
    assert native["config"]["credential_refs"]["TOKEN"] == credentials[0].key


@pytest.mark.asyncio
async def test_clone_requires_legacy_classification(session, entity_factory, monkeypatch):
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    entity = await entity_factory(has_knowledge=["legacy"])
    ns = await session.get(Namespace, entity.namespace_id)
    session.add(KnowledgeEntry(key="legacy", title="Unknown", body="possibly secret",
                               scope="org", organization_id=ns.org_id))
    await session.flush()
    with pytest.raises(ValidationError, match="Classify"):
        await clone_entity(session, source_id=entity.id, actor_user_id="actor")


@pytest.mark.asyncio
async def test_distill_preview_commit_replay_and_stale_source(session, instance_factory, monkeypatch):
    from app.api.v1.learning import distill_entity
    async def authorized(*args, **kwargs):
        return None
    monkeypatch.setattr("app.api.v1.learning.require_workspace_permission", authorized)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    inst = await instance_factory()
    user = User(username=str(uuid4()), email="learning@example.test", password_hash="fixture")
    memory = Memory(entity_id=inst.entity_id, kind="lesson", key="shell-check", content="Check exit status")
    session.add_all([user, memory])
    await session.flush()
    actor = SimpleNamespace(user_id=user.id)
    body = DistillRequest(target_skill_slug="learned", snapshot_only=True)
    before = await session.scalar(select(func.count()).select_from(CapabilityMarketEntry))
    preview = await distill_entity(inst.entity_id, body, session, actor)
    assert preview.application_status == "preview" and preview.source_configuration_hash
    assert await session.scalar(select(func.count()).select_from(CapabilityMarketEntry)) == before
    write = body.model_copy(update={"snapshot_only": False, "request_key": "once",
                                   "expected_hash": preview.source_configuration_hash})
    result = await distill_entity(inst.entity_id, write, session, actor)
    replay = await distill_entity(inst.entity_id, write, session, actor)
    assert replay == result.model_dump(mode="json")
    assert await session.scalar(select(func.count()).select_from(LearningOperation)) == 1
    entity = await session.get(Entity, inst.entity_id)
    caps = (await resolve_effective_config(session, entity))["default_capabilities"]
    assert validate_assets(caps)["assets"][0]["config"]["body"] == "Check exit status"
    preview = await distill_entity(inst.entity_id, body, session, actor)
    session.add(Memory(entity_id=inst.entity_id, kind="lesson", key="shell-new", content="Another lesson"))
    await session.flush()
    with pytest.raises(ConflictError):
        await distill_entity(inst.entity_id, write.model_copy(update={"request_key": "second",
            "expected_hash": preview.source_configuration_hash}), session, actor)


@pytest.mark.asyncio
async def test_transmute_registers_committed_ancestor_immediately(session, instance_factory, monkeypatch):
    from app.api.v1.learning import transmute_entity
    from app.core.preset_registry import registry
    from app.schemas.learning import TransmuteRequest

    async def authorized(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.v1.learning.require_workspace_permission", authorized)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    inst = await instance_factory()
    user = User(username=str(uuid4()), email="transmute@example.test", password_hash="fixture")
    session.add(user)
    await session.flush()
    slug = "learned-" + uuid4().hex
    actor = SimpleNamespace(user_id=user.id)
    body = TransmuteRequest(target_base_class_slug=slug, target_base_class_name="Learned", snapshot_only=True)
    preview = await transmute_entity(inst.entity_id, body, session, actor)
    assert registry.get(slug) is None
    result = await transmute_entity(inst.entity_id, body.model_copy(update={
        "snapshot_only": False, "request_key": "transmute-once", "expected_hash": preview.source_configuration_hash,
    }), session, actor)
    assert registry.get(slug).id == result.new_base_class_id


@pytest.mark.asyncio
async def test_clone_keeps_namespace_asset_visibility(session, entity_factory, monkeypatch):
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    entity = await entity_factory(has_knowledge=["scoped-secret"])
    ns = await session.get(Namespace, entity.namespace_id)
    cap = CapabilityMarketEntry(name="scoped-skill", type="skill", scope="namespace",
        organization_id=ns.org_id, namespace_id=ns.id, config_template={"body": "Private"}, created_via="manual")
    gene = AiGene(slug="scoped-gene", name="Private", scope="namespace", organization_id=ns.org_id, namespace_id=ns.id)
    session.add_all([cap, gene])
    await session.flush()
    version = await publish_version(session, gene, manifest={"capabilities": []})
    session.add_all([
        EntityCapability(entity_id=entity.id, capability_id=cap.id),
        EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id, gene_version_id=version.id),
        KnowledgeEntry(key="scoped-secret", title="Private", body="", content_kind="credential",
            scope="namespace", organization_id=ns.org_id, namespace_id=ns.id),
    ])
    await session.flush()
    cloned = await clone_entity(session, source_id=entity.id, actor_user_id="actor")
    link = await session.scalar(select(EntityCapability).where(EntityCapability.entity_id == cloned.id))
    copied_cap = await session.get(CapabilityMarketEntry, link.capability_id)
    link = await session.scalar(select(EntityAiGene).where(EntityAiGene.entity_id == cloned.id))
    copied_gene = await session.get(AiGene, link.ai_gene_id)
    copied_knowledge = await session.scalar(select(KnowledgeEntry).where(KnowledgeEntry.key.in_(cloned.has_knowledge)))
    for row in (copied_cap, copied_gene, copied_knowledge):
        assert row.scope == "namespace" and row.namespace_id == ns.id


@pytest.mark.asyncio
async def test_org_clone_has_independent_scopes_and_no_instances_or_copied_contracts(
    session, instance_factory, monkeypatch,
):
    from app.models.instance import Instance
    from app.models.organization_contract import OrganizationContract
    from app.services.clone import clone_organization

    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    instance = await instance_factory()
    entity = await session.get(Entity, instance.entity_id)
    namespace = await session.get(Namespace, entity.namespace_id)
    actor = User(username=str(uuid4()), email="org-clone@example.test", password_hash="fixture")
    gene = AiGene(slug="private-org-clone", name="Private", scope="namespace",
                  namespace_id=namespace.id, organization_id=namespace.org_id)
    session.add_all([actor, gene])
    await session.flush()
    version = await publish_version(session, gene, manifest={"capabilities": [
        {"name": "org-clone-skill", "type": "skill", "config_template": {"body": "Independent source"}}]})
    session.add(EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id, gene_version_id=version.id))
    await session.flush()
    org = await clone_organization(session, source_id=namespace.org_id, actor_user_id=actor.id)
    copied_entity = await session.scalar(select(Entity).join(Namespace).where(
        Namespace.org_id == org.id, Entity.slug == entity.slug, Entity.deleted_at.is_(None)))
    copied_link = await session.scalar(select(EntityAiGene).where(EntityAiGene.entity_id == copied_entity.id))
    copied_gene = await session.get(AiGene, copied_link.ai_gene_id)
    assert copied_gene.id != gene.id and copied_gene.namespace_id == copied_entity.namespace_id
    assert copied_gene.scope == "namespace"
    assert not await session.scalar(select(Instance.id).join(Entity).join(Namespace).where(Namespace.org_id == org.id))
    contracts = list(await session.scalars(select(OrganizationContract).where(
        OrganizationContract.organization_id == org.id, OrganizationContract.deleted_at.is_(None))))
    assert len(contracts) == 1 and contracts[0].user_id == actor.id
    gene.soft_delete()
    await session.flush()
    resolved = await resolve_effective_config(session, copied_entity)
    assert any(c["name"] == "org-clone-skill" for c in resolved["default_capabilities"])


@pytest.mark.asyncio
async def test_llm_commit_reuses_signed_preview_and_rejects_changed_memory(session, instance_factory, monkeypatch):
    from app.api.v1.learning import distill_entity

    async def authorized(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.v1.learning.require_workspace_permission", authorized)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    instance = await instance_factory()
    entity = await session.get(Entity, instance.entity_id)
    namespace = await session.get(Namespace, entity.namespace_id)
    actor = User(username=str(uuid4()), email="llm-preview@example.test", password_hash="fixture")
    memory = Memory(entity_id=entity.id, kind="lesson", key="signed-preview", content="Original lesson")
    session.add_all([actor, memory])
    await session.flush()

    async def provider(*args, **kwargs):
        return SimpleNamespace(organization_id=namespace.org_id), "synthetic-model"

    calls = []
    async def generate(*args, **kwargs):
        calls.append(True)
        return {"skills": ["signed-skill"], "prompt": f"Generated body {len(calls)}"}

    monkeypatch.setattr("app.services.llm.instance_pi_env.resolve_provider_for_instance", provider)
    monkeypatch.setattr("app.services.llm.org_provider.build_llm_client_from_org_provider", lambda *a, **k: object())
    monkeypatch.setattr("app.api.v1.learning.LLMDistiller.distill", generate)
    user = SimpleNamespace(user_id=actor.id)
    body = DistillRequest(target_skill_slug="signed", engine="llm", snapshot_only=True)
    preview = await distill_entity(entity.id, body, session, user)
    assert preview.preview_token and len(calls) == 1
    commit = body.model_copy(update={"snapshot_only": False, "request_key": "signed-commit",
        "preview_token": preview.preview_token, "expected_hash": preview.source_configuration_hash})
    result = await distill_entity(entity.id, commit, session, user)
    assert len(calls) == 1
    assert result.capability_candidates[0].config_template == preview.capability_candidates[0].config_template
    next_preview = await distill_entity(entity.id, body, session, user)
    memory.content = "Changed lesson"
    await session.flush()
    with pytest.raises(ConflictError, match="changed"):
        await distill_entity(entity.id, commit.model_copy(update={"request_key": "stale-commit",
            "preview_token": next_preview.preview_token, "expected_hash": next_preview.source_configuration_hash}),
            session, user)
    assert len(calls) == 2
    from app.services.learning_preview import restore
    with pytest.raises(ConflictError):
        restore(next_preview.preview_token + "tampered", {})


@pytest.mark.asyncio
async def test_reap_cannot_write_runtime_during_reserved_upgrade(session, instance_factory, monkeypatch):
    from app.api.v1.learning import reap_instance
    from app.schemas.learning import ReapRequest
    from app.services.config_upgrades import apply, create, preview

    async def authorized(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.v1.learning.require_workspace_permission", authorized)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    instance = await instance_factory()
    actor = User(username=str(uuid4()), email="reap-gate@example.test", password_hash="fixture")
    session.add(actor)
    await session.flush()
    plan = await preview(session, instance.entity_id, {})
    upgrade = await create(session, plan, actor=actor.id, key="reap-gate", expected_hash=plan["preview_hash"])
    await apply(session, upgrade)
    before = dict(instance.runtime_config or {})
    with pytest.raises(ConflictError, match="reserved"):
        await reap_instance(instance.id, ReapRequest(request_key="reap-once", expected_hash="unused"),
                            session, SimpleNamespace(user_id=actor.id))
    assert (instance.runtime_config or {}) == before
