"""Owned bindings, version pinning, and explicit legacy conversion."""

import pytest
from sqlalchemy import func, select

from app.core.capabilities import attach_entity_ai_gene
from app.core.config import settings
from app.core.configuration_conversion import convert_configuration
from app.core.effective_config import copy_base_bindings, resolve_effective_config
from app.core.errors import ConflictError
from app.core.gene_versions import publish_version
from app.models.ai_gene import AiGene, BaseClassAiGene
from app.models.base_class import BaseClass
from app.models.entity import Entity
from app.models.gene_version import ConfigurationConversion, GeneVersion
from app.models.junctions import EntityAiGene
from app.models.organization import Namespace


async def fixture_rows(db):
    ns = await db.scalar(select(Namespace).where(Namespace.slug == "default", Namespace.deleted_at.is_(None)))
    gene = AiGene(slug="owned-gene", name="Owned", scope="system", manifest={"capabilities": [
        {"name": "owned-skill", "type": "skill", "config_template": {"body": "version one"}},
    ]})
    base = BaseClass(slug="owned-base", name="Base", scope="system", has_knowledge=["a"],
                     manifest={"system_prompt": "base prompt"})
    db.add_all([gene, base])
    await db.flush()
    db.add(BaseClassAiGene(base_class_id=base.id, ai_gene_id=gene.id))
    entity = Entity(namespace_id=ns.id, slug="owned-entity", name="Owned", preset_slug=base.slug,
                    has_knowledge=["b"])
    db.add(entity)
    await db.flush()
    return gene, base, entity


@pytest.mark.asyncio
async def test_copy_then_remove_does_not_reinherit(session, monkeypatch):
    gene, base, entity = await fixture_rows(session)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    await copy_base_bindings(session, entity)
    first = await resolve_effective_config(session, entity)
    assert first["default_capabilities"][0]["config_template"]["body"] == "version one"
    await publish_version(session, gene, manifest={"capabilities": [
        {"name": "owned-skill", "type": "skill", "config_template": {"body": "version two"}},
    ]})
    assert (await resolve_effective_config(session, entity))["configuration_hash"] == first["configuration_hash"]
    base.manifest = {"system_prompt": "new prompt"}
    await session.flush()
    assert (await resolve_effective_config(session, entity))["configuration_hash"] != first["configuration_hash"]
    link = await session.scalar(select(EntityAiGene).where(EntityAiGene.entity_id == entity.id))
    link.soft_delete()
    await session.flush()
    assert (await resolve_effective_config(session, entity))["default_capabilities"] == []
    await attach_entity_ai_gene(session, entity_id=entity.id, ai_gene_id=gene.id)
    assert (await resolve_effective_config(session, entity))["gene_versions"][0]["version"] == "v0.1.1"


@pytest.mark.asyncio
async def test_conversion_preview_and_idempotence_preserve_legacy(session, monkeypatch):
    gene, _, entity = await fixture_rows(session)
    preview = await convert_configuration(session)
    assert preview["status"] == "preview"
    assert await session.scalar(select(func.count()).select_from(GeneVersion)) == 0
    assert await session.scalar(select(func.count()).select_from(EntityAiGene)) == 0
    assert entity.has_knowledge == ["b"]
    applied = await convert_configuration(session, apply=True)
    assert applied["status"] == "converted"
    assert entity.has_knowledge == ["a", "b"]
    assert (await convert_configuration(session, apply=True))["status"] == "already_converted"
    assert await session.scalar(select(func.count()).select_from(ConfigurationConversion)) == 1
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    config = await resolve_effective_config(session, entity)
    assert config["gene_versions"][0]["id"] == gene.id
    assert config["default_capabilities"][0]["name"] == "owned-skill"


@pytest.mark.asyncio
async def test_conversion_rejects_ambiguous_legacy_override_without_writes(session):
    _, _, entity = await fixture_rows(session)
    entity.config_override = {"capabilities": []}
    await session.flush()
    preview = await convert_configuration(session)
    assert preview["issues"] == [{"entity_id": entity.id, "reason": "legacy_binding_override"}]
    with pytest.raises(ConflictError):
        await convert_configuration(session, apply=True)
    assert await session.scalar(select(func.count()).select_from(GeneVersion)) == 0
    assert await session.scalar(select(func.count()).select_from(ConfigurationConversion)) == 0


@pytest.mark.asyncio
async def test_direct_capability_edit_updates_fingerprint_but_not_gene_snapshot(session, monkeypatch):
    from app.core.capabilities import attach_entity_capability, bump_entities_for_capability
    from app.models.capability_market import CapabilityMarketEntry

    _, _, entity = await fixture_rows(session)
    monkeypatch.setattr(settings, "EYOT_GENE_VERSIONS_ENABLED", True)
    await copy_base_bindings(session, entity)
    cap = CapabilityMarketEntry(name="direct", type="skill", scope="system", config_template={"body": "old"})
    session.add(cap)
    await session.flush()
    await attach_entity_capability(session, entity_id=entity.id, capability_id=cap.id)
    await bump_entities_for_capability(session, cap.id)
    before = entity.migration_hash
    cap.config_template = {"body": "new"}
    await session.flush()
    await bump_entities_for_capability(session, cap.id)
    assert entity.migration_hash != before
    config = await resolve_effective_config(session, entity)
    assert config["gene_versions"][0]["version"] == "v0.1.0"
