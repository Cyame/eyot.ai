"""Independent private asset graphs. System references remain read-only shared assets."""

from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select

from app.core.errors import ValidationError
from app.core.gene_versions import publish_version, version_tuple
from app.models.ai_gene import AiGene
from app.models.capability_market import CapabilityMarketEntry
from app.models.gene_version import GeneVersion
from app.models.knowledge import KnowledgeDimension, KnowledgeEntry


def fresh(name):
    return f"{name[:230]}-clone-{uuid4().hex[:8]}"


class AssetCopier:
    def __init__(self, db, organization_id, namespaces=None, workspaces=None, entities=None):
        self.db, self.org = db, organization_id
        self.namespaces, self.workspaces, self.entities = namespaces or {}, workspaces or {}, entities or {}
        self.capabilities, self.genes, self.versions, self.keys = {}, {}, {}, {}

    def ownership(self, source):
        same_org = source.organization_id == self.org
        result = {"scope": source.scope, "organization_id": self.org}
        for field, mapping in (("namespace_id", self.namespaces), ("workspace_id", self.workspaces)):
            if not hasattr(source, field):
                continue
            original = getattr(source, field)
            target = mapping.get(original, original if same_org else None)
            if original and not target:
                raise ValidationError("clone.scope_missing", "errors.clone.scope_missing",
                                      "Private dependency scope was not copied")
            result[field] = target
        return result

    def rewrite(self, value):
        if isinstance(value, dict):
            result = deepcopy(value)
            if isinstance(result.get("required_knowledge"), list):
                result["required_knowledge"] = [self.keys.get(k, k) for k in result["required_knowledge"]]
            if isinstance(result.get("credential_refs"), dict):
                result["credential_refs"] = {k: self.keys.get(v, v) for k, v in result["credential_refs"].items()}
            return {k: self.rewrite(v) for k, v in result.items()}
        if isinstance(value, list):
            return [self.rewrite(v) for v in value]
        return value

    async def capability(self, source_id):
        source = await self.db.get(CapabilityMarketEntry, source_id)
        if not source or source.deleted_at:
            raise ValidationError("clone.asset_missing", "errors.clone.asset_missing", "Private dependency unavailable")
        if source.scope == "system":
            return source.id
        if source_id in self.capabilities:
            return self.capabilities[source_id]
        config = self.rewrite(source.config_template or {})
        config.setdefault("execution_name", source.name)
        row = CapabilityMarketEntry(
            name=fresh(source.name),
            type=source.type,
            **self.ownership(source),
            description=source.description,
            config_template=config,
            required_knowledge=[self.keys.get(k, k) for k in source.required_knowledge or []],
            tags=deepcopy(source.tags),
            created_via="manual",
        )
        self.db.add(row)
        await self.db.flush()
        self.capabilities[source_id] = row.id
        return row.id

    async def gene(self, source_id):
        source = await self.db.get(AiGene, source_id)
        if not source or source.deleted_at:
            raise ValidationError("clone.asset_missing", "errors.clone.asset_missing", "Gene unavailable")
        if source.scope == "system":
            return source.id
        if source_id in self.genes:
            return self.genes[source_id]
        row = AiGene(
            slug=fresh(source.slug),
            name=source.name,
            description=source.description,
            **self.ownership(source),
            tags=deepcopy(source.tags),
            manifest=self.rewrite(source.manifest),
        )
        self.db.add(row)
        await self.db.flush()
        self.genes[source_id] = row.id
        versions = list(
            await self.db.scalars(
                select(GeneVersion).where(GeneVersion.ai_gene_id == source_id, GeneVersion.deleted_at.is_(None))
            )
        )
        for version in sorted(versions, key=lambda v: version_tuple(v.version)):
            clone = await publish_version(
                self.db,
                row,
                manifest=self.rewrite(version.manifest),
                version=version.version,
                migrations=deepcopy(version.migrations),
            )
            self.versions[version.id] = clone.id
        return row.id

    async def knowledge(self, rows, *, same_scope=False):
        dimension_map = {}
        for source in rows:
            if source.scope == "system" or source.instance_id:
                continue
            dimension_id = None
            if source.dimension_id:
                if source.dimension_id not in dimension_map:
                    dimension = await self.db.get(KnowledgeDimension, source.dimension_id)
                    copied = KnowledgeDimension(
                        name=dimension.name, slug=fresh(dimension.slug), **self.ownership(dimension)
                    )
                    self.db.add(copied)
                    await self.db.flush()
                    dimension_map[source.dimension_id] = copied.id
                dimension_id = dimension_map[source.dimension_id]
            key = fresh(source.key) if same_scope else source.key
            self.keys[source.key] = key
            if source.content_kind == "unclassified":
                raise ValidationError(
                    "clone.classification_required",
                    "errors.clone.classification_required",
                    "Classify legacy knowledge before copying it",
                )
            credential = source.content_kind == "credential"
            row = KnowledgeEntry(
                key=key,
                title=source.title,
                body="" if credential else source.body,
                dimension_id=dimension_id,
                **self.ownership(source),
                entity_id=self.entities.get(source.entity_id),
                instance_id=None,
                content_kind=source.content_kind,
                binding_status="unbound" if credential else "bound",
                credential_encrypted=None,
            )
            # Instance-only knowledge has no cloned Instance; do not broaden its audience.
            if source.instance_id:
                continue
            self.db.add(row)
        await self.db.flush()

    async def junctions(self, model, parent, source_id, target_id, reference):
        for link in await self.db.scalars(
            select(model).where(getattr(model, parent) == source_id, model.deleted_at.is_(None))
        ):
            original = getattr(link, reference)
            target = await (self.gene(original) if reference == "ai_gene_id" else self.capability(original))
            values = {parent: target_id, reference: target}
            if hasattr(link, "gene_version_id"):
                values["gene_version_id"] = self.versions.get(link.gene_version_id, link.gene_version_id)
            self.db.add(model(**values))
        await self.db.flush()
