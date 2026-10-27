"""Explicit version upgrade preview, application and progress."""
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DB, CurrentUserDep
from app.core.config import settings
from app.core.errors import NotFoundError
from app.core.permissions import require_permission, require_workspace_permission
from app.core.redaction import redact
from app.models.config_upgrade import ConfigUpgrade
from app.models.instance import Instance
from app.schemas.config_upgrade import UpgradeCreate, UpgradePreview
from app.services import config_upgrades as service

router = APIRouter(prefix="/config-upgrades", tags=["Configuration upgrades"])


def public_plan(plan):
    from app.core.gene_versions import content_hash
    result = {k: redact(v) for k, v in plan.items() if k not in {"snapshots", "steps"}}
    result["configuration_hashes"] = {
        iid: content_hash({"agent_config": snapshot["agent_config"], "knowledge": snapshot["knowledge"],
                           "assets": snapshot["assets"]["content_hash"]})
        for iid, snapshot in plan.get("snapshots", {}).items()
    }
    return result


def public(row):
    return {"id": row.id, "entity_id": row.entity_id, "status": row.status, "phase": row.phase,
            "attempt": row.attempt, "error_code": row.error_code, "progress": redact(row.progress),
            "created_at": row.created_at, "deadline": row.deadline,
            "plan": public_plan(row.plan)}


async def authorize(db, user, entity_id):
    from app.models.entity import Entity
    from app.models.organization import Namespace
    if not settings.EYOT_GENE_VERSIONS_ENABLED:
        raise service.reject("disabled", "Versioned configuration is not enabled")
    entity = await db.get(Entity, entity_id)
    if not entity or entity.deleted_at:
        raise NotFoundError("entity.not_found", "errors.entity.not_found", "Entity not found")
    ns = await db.get(Namespace, entity.namespace_id)
    await require_permission(db, user, "can_manage_ai_genes", organization_id=ns.org_id, namespace_id=ns.id)


async def checked_plan(db, user, body):
    await authorize(db, user, str(body.entity_id))
    plan = await service.preview(db, str(body.entity_id), {str(k): str(v) for k, v in body.versions.items()},
                                 str(body.instance_id) if body.instance_id else None)
    for iid in plan["consumers"]:
        inst = await db.get(Instance, iid)
        await require_workspace_permission(db, user, inst.workspace_id, "can_edit_workspace")
    return plan


@router.post("/preview")
async def preview(body: UpgradePreview, db: DB, user: CurrentUserDep):
    plan = await checked_plan(db, user.user_id, body)
    return public_plan(plan)


@router.post("", status_code=201)
async def create(body: UpgradeCreate, db: DB, user: CurrentUserDep):
    plan = await checked_plan(db, user.user_id, body)
    row = await service.create(db, plan, actor=user.user_id, key=body.request_key, expected_hash=body.expected_hash)
    await db.commit()
    return public(row)


@router.get("")
async def list_upgrades(db: DB, user: CurrentUserDep, entity_id: UUID = Query()):
    await authorize(db, user.user_id, str(entity_id))
    rows = await db.scalars(select(ConfigUpgrade).where(ConfigUpgrade.entity_id == str(entity_id),
        ConfigUpgrade.deleted_at.is_(None)).order_by(ConfigUpgrade.created_at.desc()).limit(50))
    return {"items": [public(row) for row in rows]}


async def load(db, user, upgrade_id):
    row = await db.scalar(select(ConfigUpgrade).where(ConfigUpgrade.id == str(upgrade_id),
        ConfigUpgrade.deleted_at.is_(None)).with_for_update())
    if not row:
        raise NotFoundError("upgrade.not_found", "errors.upgrade.not_found", "Upgrade not found")
    await authorize(db, user, row.entity_id)
    for iid in row.plan["consumers"]:
        inst = await db.get(Instance, iid)
        await require_workspace_permission(db, user, inst.workspace_id, "can_edit_workspace")
    return row


@router.get("/{upgrade_id}")
async def get(upgrade_id: UUID, db: DB, user: CurrentUserDep):
    return public(await load(db, user.user_id, upgrade_id))


@router.post("/{upgrade_id}/apply", status_code=202)
@router.post("/{upgrade_id}/retry", status_code=202)
async def apply(upgrade_id: UUID, db: DB, user: CurrentUserDep):
    row = await load(db, user.user_id, upgrade_id)
    await service.apply(db, row)
    await db.commit()
    return public(row)
