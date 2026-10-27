"""Learning preview, optimistic validation and atomic request replay."""

from sqlalchemy import select, text

from app.core.config import settings
from app.core.gene_versions import content_hash
from app.models.entity import Entity
from app.models.learning_operation import LearningOperation
from app.services.config_upgrades import assert_entity_mutable, reject


async def begin(db, body, actor, action, entity_id=None, resource_id=None):
    if not settings.EYOT_GENE_VERSIONS_ENABLED:
        return None
    is_preview = getattr(body, "snapshot_only", False)
    request_key = getattr(body, "request_key", None)
    request_hash = content_hash(
        {"body": body.model_dump(mode="json"), "entity_id": entity_id, "resource_id": resource_id}
    )
    if not is_preview:
        if not request_key:
            raise reject("request_key_required", "Learning writes require a request key")
        key = int(content_hash([actor, action, request_key])[:15], 16)
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
        existing = await db.scalar(
            select(LearningOperation).where(
                LearningOperation.actor_id == actor,
                LearningOperation.action == action,
                LearningOperation.request_key == request_key,
                LearningOperation.deleted_at.is_(None),
            )
        )
        if existing:
            if existing.request_hash != request_hash:
                raise reject("request_conflict", "Request key belongs to another learning operation")
            return existing.response
    source_hash = None
    if entity_id:
        entity = await db.scalar(
            select(Entity).where(Entity.id == entity_id, Entity.deleted_at.is_(None)).with_for_update()
        )
        if not entity:
            raise reject("source_missing", "Learning source is unavailable")
        from app.core.effective_config import resolve_effective_config

        source_hash = (await resolve_effective_config(db, entity))["configuration_hash"]
        if not is_preview:
            await assert_entity_mutable(db, entity_id)

    db.info["learning_operation"] = {
        "actor": actor,
        "action": action,
        "key": request_key,
        "hash": request_hash,
        "preview": is_preview,
        "source_hash": source_hash,
    }
    return None


def check_source(db, body, payload):
    context = db.info.get("learning_operation")
    if not context:
        return
    source_hash = content_hash({"configuration": context["source_hash"], "source": payload})
    context["source_hash"] = source_hash
    if not context["preview"] and body.expected_hash != source_hash:
        raise reject("preview_stale", "Preview the current source before committing")


async def finish(db, result):
    context = db.info.pop("learning_operation", None)
    if context:
        result = result.model_copy(
            update={
                "source_configuration_hash": context["source_hash"],
                "application_status": "preview" if context["preview"] else "pending_restart",
            }
        )
        if context["preview"]:
            return result
        db.add(
            LearningOperation(
                actor_id=context["actor"],
                action=context["action"],
                request_key=context["key"],
                request_hash=context["hash"],
                response=result.model_dump(mode="json"),
            )
        )
    await db.commit()
    return result


async def copy_gene_bindings(db, source_entity_id, target_id, *, base_class=False, runtime=None):
    from app.core.gene_versions import require_version
    from app.models.ai_gene import BaseClassAiGene
    from app.models.junctions import EntityAiGene

    model = BaseClassAiGene if base_class else EntityAiGene
    parent = "base_class_id" if base_class else "entity_id"
    versions = {g["id"]: g["version_id"] for g in ((runtime or {}).get("agent_config") or {}).get("gene_versions", [])}
    links = {
        link.ai_gene_id: link.gene_version_id
        for link in await db.scalars(
            select(EntityAiGene).where(EntityAiGene.entity_id == source_entity_id, EntityAiGene.deleted_at.is_(None))
        )
    }
    links.update(versions)
    for gene_id, version_id in links.items():
        if version_id:
            await require_version(db, gene_id, version_id)
        existing = await db.scalar(
            select(model).where(
                getattr(model, parent) == target_id, model.ai_gene_id == gene_id, model.deleted_at.is_(None)
            )
        )
        if existing:
            existing.gene_version_id = version_id
        else:
            db.add(model(**{parent: target_id, "ai_gene_id": gene_id, "gene_version_id": version_id}))
    await db.flush()


async def direct_capabilities(db, entity_id):
    from app.core.capabilities import capability_to_dict, entity_resource_visibility
    from app.models.capability_market import CapabilityMarketEntry
    from app.models.junctions import EntityCapability

    return [
        capability_to_dict(cap)
        for cap in await db.scalars(
            select(CapabilityMarketEntry)
            .join(EntityCapability, EntityCapability.capability_id == CapabilityMarketEntry.id)
            .where(
                EntityCapability.entity_id == entity_id,
                EntityCapability.deleted_at.is_(None),
                CapabilityMarketEntry.deleted_at.is_(None),
                await entity_resource_visibility(db, entity_id, CapabilityMarketEntry),
            )
        )
    ]
