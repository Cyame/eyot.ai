"""Own cleanup receipts remain reachable after the tenant tree is deleted."""

from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DB, CurrentUserDep
from app.core.errors import ConflictError, NotFoundError
from app.core.permissions import require_super_admin
from app.models.lifecycle import RuntimeCleanup, RuntimeOrphan

router = APIRouter(tags=["lifecycle"])


def public(row):
    return {key: getattr(row, key) for key in (
        "id", "instance_id", "organization_id", "namespace_id", "workspace_id", "source_kind", "source_id",
        "status", "attempt", "error_code", "resources", "retained", "stopped_confirmed", "created_at", "completed_at")}


def visible(user):
    return True if user.is_super_admin else RuntimeCleanup.requested_by == user.user_id


async def load(db, user, identifier, *, lock=False):
    query = select(RuntimeCleanup).where(RuntimeCleanup.id == str(identifier),
        RuntimeCleanup.deleted_at.is_(None), visible(user))
    row = await db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise NotFoundError("cleanup.not_found", "errors.cleanup.not_found", "Cleanup not found")
    return row


@router.get("/runtime-cleanups")
async def list_cleanups(db: DB, user: CurrentUserDep, limit: int = Query(50, ge=1, le=200)):
    rows = await db.scalars(select(RuntimeCleanup).where(RuntimeCleanup.deleted_at.is_(None), visible(user))
        .order_by(RuntimeCleanup.created_at.desc()).limit(limit))
    return {"items": [public(row) for row in rows]}


@router.get("/runtime-cleanups/{cleanup_id}")
async def get_cleanup(cleanup_id: UUID, db: DB, user: CurrentUserDep):
    return public(await load(db, user, cleanup_id))


@router.post("/runtime-cleanups/{cleanup_id}/retry", status_code=202)
async def retry_cleanup(cleanup_id: UUID, db: DB, user: CurrentUserDep):
    row = await load(db, user, cleanup_id, lock=True)
    if row.status == "completed":
        return public(row)
    if row.status not in {"failed", "blocked"}:
        raise ConflictError("cleanup.in_progress", "errors.cleanup.in_progress", "Cleanup is already in progress")
    row.status, row.error_code = "pending", None
    row.lease_owner, row.lease_until = None, None
    # The frozen inventory is deliberately retained. Retry cannot adopt a new UID.
    await db.commit()
    return public(row)


@router.get("/runtime-orphans")
async def list_orphans(db: DB, user: CurrentUserDep):
    require_super_admin(user)
    rows = await db.scalars(select(RuntimeOrphan).where(RuntimeOrphan.deleted_at.is_(None),
        RuntimeOrphan.resolved.is_(False)).order_by(RuntimeOrphan.observed_at.desc()).limit(200))
    return {"items": [{key: getattr(row, key) for key in ("id", "namespace_name", "namespace_uid", "instance_id",
        "classification", "observed_at")} for row in rows]}


@router.post("/runtime-orphans/scan")
async def scan(user: CurrentUserDep):
    require_super_admin(user)
    from app.core.errors import EyotError
    from app.services.lifecycle_coordinator import scan_orphans
    try:
        return {"observed": await scan_orphans()}
    except Exception as exc:
        raise EyotError("cleanup.scan_failed", "errors.cleanup.scan_failed", "Orphan scan failed", 503) from exc
