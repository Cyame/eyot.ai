"""Content-addressed immutable releases; publishing never upgrades bindings."""

import hashlib
import json
import re
from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.ai_gene import AiGene
from app.models.gene_version import GeneVersion

_VERSION = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z")


def version_tuple(value: str) -> tuple[int, int, int]:
    match = _VERSION.fullmatch(value)
    if not match:
        raise ValidationError("gene.version_invalid", "errors.gene.version_invalid", "Use vMAJOR.MINOR.PATCH")
    return tuple(int(part) for part in match.groups())


def content_hash(value: object) -> str:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(serialized.encode()).hexdigest()


def release_hash(manifest: dict, migrations: list) -> str:
    return content_hash({"manifest": manifest, "migrations": migrations})


def normalize_manifest(manifest: dict | None) -> dict:
    """Snapshot all fields, with deterministic ordering of set-like collections."""
    result = deepcopy(manifest or {})
    caps = result.get("capabilities", [])
    if not isinstance(caps, list) or any(not isinstance(c, dict) or not c.get("name") for c in caps):
        raise ValidationError("gene.capabilities_invalid", "errors.gene.capabilities_invalid", "Invalid capabilities")
    seen = {}
    for cap in caps:
        name = cap["name"]
        normalized = deepcopy(cap)
        for field in ("required_knowledge",):
            if field in normalized:
                normalized[field] = sorted(set(normalized[field] or []))
        if name in seen and seen[name] != normalized:
            raise ConflictError("gene.capability_conflict", "errors.gene.capability_conflict", "Conflicting capability",
                                details={"name": name})
        seen[name] = normalized
    result["capabilities"] = [seen[name] for name in sorted(seen)]
    if "required_knowledge" in result:
        result["required_knowledge"] = sorted(set(result["required_knowledge"] or []))
    return result


async def latest_version(db: AsyncSession, gene_id: str) -> GeneVersion | None:
    rows = (await db.scalars(select(GeneVersion).where(
        GeneVersion.ai_gene_id == gene_id, GeneVersion.deleted_at.is_(None),
    ))).all()
    return max(rows, key=lambda row: version_tuple(row.version), default=None)


async def publish_version(
    db: AsyncSession, gene: AiGene, *, manifest: dict | None,
    version: str | None = None, migrations: list | None = None,
) -> GeneVersion:
    """Serialize publishers on the parent row; same version/content is idempotent."""
    locked = await db.scalar(select(AiGene).where(
        AiGene.id == gene.id, AiGene.deleted_at.is_(None),
    ).with_for_update())
    if locked is None:
        raise NotFoundError("ai_gene.not_found", "errors.ai_gene.not_found", "Gene not found")
    snapshot = normalize_manifest(manifest)
    migrations = deepcopy(migrations or [])
    digest = release_hash(snapshot, migrations)
    latest = await latest_version(db, gene.id)
    if version is None:
        if latest and latest.content_hash == digest:
            return latest
        major, minor, patch = version_tuple(latest.version) if latest else (0, 1, -1)
        version = f"v{major}.{minor}.{patch + 1}"
    requested = version_tuple(version)
    existing = await db.scalar(select(GeneVersion).where(
        GeneVersion.ai_gene_id == gene.id, GeneVersion.version == version, GeneVersion.deleted_at.is_(None),
    ))
    if existing:
        if existing.content_hash != digest:
            raise ConflictError(
                "gene.version_immutable", "errors.gene.version_immutable", "Version content is immutable",
            )
        return existing
    if latest and requested <= version_tuple(latest.version):
        raise ConflictError("gene.version_not_newer", "errors.gene.version_not_newer", "Version must increase")
    row = GeneVersion(ai_gene_id=gene.id, version=version, content_hash=digest,
                      manifest=snapshot, migrations=migrations)
    db.add(row)
    await db.flush()
    return row


async def require_version(db: AsyncSession, gene_id: str, version_id: str) -> GeneVersion:
    row = await db.scalar(select(GeneVersion).where(
        GeneVersion.id == version_id, GeneVersion.ai_gene_id == gene_id, GeneVersion.deleted_at.is_(None),
    ))
    if row is None:
        raise NotFoundError("gene.version_not_found", "errors.gene.version_not_found", "Gene version not found")
    if release_hash(row.manifest, row.migrations) != row.content_hash:
        raise ConflictError("gene.version_corrupt", "errors.gene.version_corrupt", "Gene version checksum mismatch")
    return row
