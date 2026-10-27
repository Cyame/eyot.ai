"""One resolver for explicitly owned capability bindings and pinned genes."""

from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.core.gene_versions import content_hash, require_version
from app.models.ai_gene import AiGene, BaseClassAiGene
from app.models.base_class import BaseClass
from app.models.capability_market import CapabilityMarketEntry
from app.models.entity import Entity
from app.models.junctions import BaseClassCapability, EntityAiGene, EntityCapability


def merge_capabilities(items: list[dict]) -> list[dict]:
    effective = {}
    for item in items:
        cap = deepcopy(item)
        cap.setdefault("type", "skill")
        cap["required_knowledge"] = sorted(set(cap.get("required_knowledge") or []))
        cap["config_template"] = cap.get("config_template") or {}
        cap["description"] = cap.get("description") or ""
        name = cap["name"]
        if name in effective and effective[name] != cap:
            raise ConflictError("gene.capability_conflict", "errors.gene.capability_conflict",
                                "Conflicting configurations for the same capability", details={"name": name})
        effective[name] = cap
    return [effective[name] for name in sorted(effective)]


async def resolve_entity_assets(db: AsyncSession, entity: Entity) -> dict:
    from app.core.capabilities import capability_to_dict, entity_resource_visibility

    cap_visible = await entity_resource_visibility(db, entity.id, CapabilityMarketEntry)
    caps = (await db.scalars(select(CapabilityMarketEntry).join(
        EntityCapability, EntityCapability.capability_id == CapabilityMarketEntry.id,
    ).where(EntityCapability.entity_id == entity.id, EntityCapability.deleted_at.is_(None),
            CapabilityMarketEntry.deleted_at.is_(None), cap_visible))).all()
    items = [capability_to_dict(cap) for cap in caps]
    visible = await entity_resource_visibility(db, entity.id, AiGene)
    links = (await db.execute(select(EntityAiGene, AiGene).join(
        AiGene, EntityAiGene.ai_gene_id == AiGene.id,
    ).where(EntityAiGene.entity_id == entity.id, EntityAiGene.deleted_at.is_(None),
            AiGene.deleted_at.is_(None), visible))).all()
    genes = []
    required = set()
    for link, gene in links:
        if not link.gene_version_id:
            raise ConflictError("gene.conversion_required", "errors.gene.conversion_required",
                                "Convert existing bindings before enabling versioned configuration")
        version = await require_version(db, gene.id, link.gene_version_id)
        items.extend(deepcopy(version.manifest.get("capabilities", [])))
        required.update(version.manifest.get("required_knowledge") or [])
        genes.append({"id": gene.id, "slug": gene.slug, "version_id": version.id,
                      "version": version.version, "content_hash": version.content_hash})
    items = merge_capabilities(items)
    for cap in items:
        required.update(cap["required_knowledge"])
    return {"capabilities": items, "genes": sorted(genes, key=lambda g: g["id"]),
            "required_knowledge": sorted(required)}


async def copy_base_bindings(db: AsyncSession, entity: Entity) -> None:
    """Only called once for a newly created Entity; never from reads."""
    from app.core.capabilities import attach_entity_capability, entity_resource_visibility
    from app.core.gene_versions import latest_version, publish_version

    if not entity.preset_slug:
        return
    base = await db.scalar(select(BaseClass).where(
        BaseClass.slug == entity.preset_slug, BaseClass.deleted_at.is_(None),
        await entity_resource_visibility(db, entity.id, BaseClass),
    ))
    if not base:
        return
    caps = (await db.scalars(select(BaseClassCapability).where(
        BaseClassCapability.base_class_id == base.id, BaseClassCapability.deleted_at.is_(None),
    ))).all()
    cap_visible = await entity_resource_visibility(db, entity.id, CapabilityMarketEntry)
    for link in caps:
        valid = await db.scalar(select(CapabilityMarketEntry.id).where(
            CapabilityMarketEntry.id == link.capability_id, CapabilityMarketEntry.deleted_at.is_(None), cap_visible,
        ))
        if valid:
            await attach_entity_capability(db, entity_id=entity.id, capability_id=valid)
    links = (await db.execute(select(BaseClassAiGene, AiGene).join(AiGene).where(
        BaseClassAiGene.base_class_id == base.id, BaseClassAiGene.deleted_at.is_(None),
        AiGene.deleted_at.is_(None), await entity_resource_visibility(db, entity.id, AiGene),
    ))).all()
    for link, gene in links:
        version = (await require_version(db, gene.id, link.gene_version_id)) if link.gene_version_id else (
            await latest_version(db, gene.id) or await publish_version(db, gene, manifest=gene.manifest)
        )
        existing = await db.scalar(select(EntityAiGene).where(
            EntityAiGene.entity_id == entity.id, EntityAiGene.ai_gene_id == gene.id,
            EntityAiGene.deleted_at.is_(None),
        ))
        if not existing:
            db.add(EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id, gene_version_id=version.id))
    await db.flush()


async def resolve_effective_config(db: AsyncSession, entity: Entity) -> dict:
    from app.core.capabilities import entity_resource_visibility
    from app.core.overlay import resolve_entity_config

    assets = await resolve_entity_assets(db, entity)
    base = await db.scalar(select(BaseClass).where(
        BaseClass.slug == entity.preset_slug, BaseClass.deleted_at.is_(None),
        await entity_resource_visibility(db, entity.id, BaseClass),
    )) if entity.preset_slug else None
    config = resolve_entity_config(entity, base.manifest if base else None,
                                   capabilities=assets["capabilities"], gene_refs=[g["slug"] for g in assets["genes"]])
    # No legacy JSON binding source may override the junctions.
    config["entity_id"] = entity.id
    config["default_capabilities"] = assets["capabilities"]
    config["default_gene_refs"] = [g["slug"] for g in assets["genes"]]
    config["gene_versions"] = assets["genes"]
    config["required_knowledge"] = assets["required_knowledge"]
    if base:
        config["baseclass_slug"] = base.slug
        config["baseclass_name"] = base.display_name or base.name
    config["configuration_hash"] = content_hash({"config": config, "has_knowledge": entity.has_knowledge})
    return config


async def apply_instance_gene_overrides(db, config, overrides):
    """Per-body private upgrades keep their pinned releases across later restarts."""
    if not overrides:
        return config
    from app.core.capabilities import capability_to_dict
    entity = await db.scalar(select(Entity).where(Entity.id == config["entity_id"], Entity.deleted_at.is_(None)))
    caps = [capability_to_dict(c) for c in await db.scalars(select(CapabilityMarketEntry).join(
        EntityCapability, EntityCapability.capability_id == CapabilityMarketEntry.id).where(
            EntityCapability.entity_id == entity.id, EntityCapability.deleted_at.is_(None),
            CapabilityMarketEntry.deleted_at.is_(None)))]
    config = deepcopy(config)
    required = set()
    for gene in config["gene_versions"]:
        version = await require_version(db, gene["id"], overrides.get(gene["id"], gene["version_id"]))
        caps.extend(version.manifest.get("capabilities", []))
        required.update(version.manifest.get("required_knowledge", []))
        gene.update(version_id=version.id, version=version.version, content_hash=version.content_hash)
    config["default_capabilities"] = merge_capabilities(caps)
    for cap in config["default_capabilities"]:
        required.update(cap.get("required_knowledge", []))
    config["required_knowledge"] = sorted(required)
    config.pop("configuration_hash", None)
    config["configuration_hash"] = content_hash(config)
    return config
