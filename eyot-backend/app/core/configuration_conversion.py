"""Explicit transactional conversion; preview never changes business rows."""

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.core.gene_versions import publish_version
from app.models.ai_gene import AiGene, BaseClassAiGene
from app.models.base_class import BaseClass
from app.models.entity import Entity
from app.models.gene_version import ConfigurationConversion
from app.models.junctions import EntityAiGene

CONVERSION_KEY = "gene-versions-v1"


async def require_conversion(db: AsyncSession) -> None:
    marker = await db.scalar(select(ConfigurationConversion.id).where(
        ConfigurationConversion.key == CONVERSION_KEY, ConfigurationConversion.deleted_at.is_(None),
    ))
    if not marker:
        raise ConflictError("gene.conversion_required", "errors.gene.conversion_required",
                            "Run the configuration conversion before enabling versioned assets")


async def convert_configuration(db: AsyncSession, *, apply: bool = False) -> dict:
    from app.core.capabilities import entity_resource_visibility, load_entity_ai_gene_dicts
    from app.core.config import settings
    from app.core.knowledge_spawn import compute_has_knowledge

    if apply:
        # Block competing conversion and legacy writers during the short data transaction.
        await db.execute(text("LOCK TABLE entities, ai_genes, base_class_ai_genes, entity_ai_genes "
                              "IN SHARE ROW EXCLUSIVE MODE"))
    marker = await db.scalar(select(ConfigurationConversion).where(
        ConfigurationConversion.key == CONVERSION_KEY, ConfigurationConversion.deleted_at.is_(None),
    ))
    if marker:
        return {"status": "already_converted", **marker.summary}
    if settings.EYOT_GENE_VERSIONS_ENABLED:
        raise ConflictError("gene.conversion_required", "errors.gene.conversion_required",
                            "Disable the new resolver while converting legacy bindings")
    genes = (await db.scalars(select(AiGene).where(AiGene.deleted_at.is_(None)))).all()
    entities = (await db.scalars(select(Entity).where(Entity.deleted_at.is_(None)))).all()
    snapshots = []
    issues = []
    for entity in entities:
        refs = await load_entity_ai_gene_dicts(db, entity)
        names = [g["slug"] for g in refs]
        visible = await entity_resource_visibility(db, entity.id, AiGene)
        inherited = (await db.scalars(select(AiGene).where(
            AiGene.slug.in_(names), AiGene.deleted_at.is_(None), visible,
        ))).all()
        # Legacy JSON binding overrides cannot be silently ignored during conversion.
        override = entity.config_override or {}
        if any(key in override for key in ("capabilities", "default_capabilities", "gene_refs",
                                           "default_gene_refs", "installed_genes")):
            issues.append({"entity_id": entity.id, "reason": "legacy_binding_override"})
        snapshots.append((entity, inherited, sorted(await compute_has_knowledge(db, entity))))
    for gene in genes:
        for cap in (gene.manifest or {}).get("capabilities", []):
            if not isinstance(cap, dict) or not cap.get("config_template"):
                issues.append({"gene_id": gene.id, "reason": "incomplete_execution_config"})
    summary = {"entities": len(entities), "genes": len(genes), "issues": issues}
    if not apply:
        return {"status": "preview", **summary}
    if issues:
        raise ConflictError("gene.conversion_blocked", "errors.gene.conversion_blocked",
                            "Resolve incomplete or ambiguous legacy assets before conversion", details=summary)
    versions = {}
    for gene in genes:
        versions[gene.id] = await publish_version(db, gene, manifest=gene.manifest)
    for entity, inherited, has in snapshots:
        for gene in inherited:
            link = await db.scalar(select(EntityAiGene).where(
                EntityAiGene.entity_id == entity.id, EntityAiGene.ai_gene_id == gene.id,
                EntityAiGene.deleted_at.is_(None),
            ))
            if not link:
                link = EntityAiGene(entity_id=entity.id, ai_gene_id=gene.id)
                db.add(link)
            if not link.gene_version_id:
                link.gene_version_id = versions[gene.id].id
        entity.has_knowledge = has
    base_links = (await db.scalars(select(BaseClassAiGene).join(BaseClass).where(
        BaseClassAiGene.deleted_at.is_(None), BaseClass.deleted_at.is_(None),
    ))).all()
    for link in base_links:
        if link.ai_gene_id in versions and not link.gene_version_id:
            link.gene_version_id = versions[link.ai_gene_id].id
    db.add(ConfigurationConversion(key=CONVERSION_KEY, summary=summary))
    await db.flush()
    return {"status": "converted", **summary}
