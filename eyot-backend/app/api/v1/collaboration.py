"""Scoped business results, explicit reruns and human review."""

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUserDep, XOrgIdHeader
from app.api.v1.meetings import require_meeting_manage, require_meeting_read
from app.core.errors import NotFoundError
from app.core.events import emit
from app.core.pagination import OffsetPage, paginate_offset
from app.core.permissions import require_workspace_permission
from app.models.central_hub import BrainstemSchedule
from app.models.collaboration import ACTIVE_RUN_STATUSES, CollaborationRun
from app.models.meeting import Meeting, MeetingParticipant
from app.schemas.collaboration import CollaborationRunOut, RetryRequest, ReviewRequest
from app.services.collaboration_runs import retry_run
from app.services.execution_store import conflict
from app.services.schedule_definitions import user_source

router = APIRouter(prefix="/collaboration-runs", tags=["Collaboration"])


async def _get(db, run_id):
    run = await db.get(CollaborationRun, run_id)
    if not run or run.deleted_at:
        raise NotFoundError("collaboration.not_found", "errors.collaboration.not_found", "Business run not found")
    return run


@router.get("", response_model=OffsetPage[CollaborationRunOut])
async def list_runs(db: DB, current_user: CurrentUserDep, workspace_id: str,
                    x_organization_id: XOrgIdHeader = None, schedule_id: str | None = None,
                    meeting_id: str | None = None, limit: int = Query(50, ge=1, le=200),
                    offset: int = Query(0, ge=0)):
    await require_meeting_read(db, current_user.user_id, workspace_id, x_organization_id=x_organization_id)
    stmt = select(CollaborationRun).where(CollaborationRun.workspace_id == workspace_id,
                                         CollaborationRun.deleted_at.is_(None))
    if schedule_id:
        stmt = stmt.where(CollaborationRun.schedule_id == schedule_id)
    if meeting_id:
        stmt = stmt.join(MeetingParticipant, MeetingParticipant.id == CollaborationRun.meeting_participant_id).where(
            MeetingParticipant.meeting_id == meeting_id)
    return await paginate_offset(db, stmt.order_by(CollaborationRun.created_at.desc(), CollaborationRun.id.desc()),
                                 offset, limit)


@router.get("/{run_id}", response_model=CollaborationRunOut)
async def get_run(run_id: str, db: DB, current_user: CurrentUserDep, x_organization_id: XOrgIdHeader = None):
    run = await _get(db, run_id)
    await require_meeting_read(db, current_user.user_id, run.workspace_id, x_organization_id=x_organization_id)
    return run


@router.post("/{run_id}/retry", response_model=CollaborationRunOut, status_code=status.HTTP_201_CREATED)
async def rerun(run_id: str, body: RetryRequest, db: DB, current_user: CurrentUserDep,
                x_organization_id: XOrgIdHeader = None):
    old = await _get(db, run_id)
    if old.meeting_participant_id:
        await require_meeting_manage(db, current_user.user_id, old.workspace_id, x_organization_id=x_organization_id)
        participant = await db.scalar(select(MeetingParticipant).where(
            MeetingParticipant.id == old.meeting_participant_id).with_for_update())
        parent = await db.get(Meeting, participant.meeting_id)
        parent.review_status = "unreviewed"
    else:
        await require_workspace_permission(db, current_user.user_id, old.workspace_id, "can_edit_workspace",
                                           x_organization_id=x_organization_id)
        parent = await db.scalar(select(BrainstemSchedule).where(
            BrainstemSchedule.id == old.schedule_id).with_for_update())
    if not parent or parent.deleted_at:
        raise conflict("task_source_missing", "The original task source no longer exists")
    old = await db.scalar(select(CollaborationRun).where(CollaborationRun.id == run_id).with_for_update()
                          .execution_options(populate_existing=True))
    key = f"retry:{old.id}:{body.idempotency_key}"
    existing = await db.scalar(select(CollaborationRun).where(
        CollaborationRun.request_key == key, CollaborationRun.deleted_at.is_(None)))
    if existing:
        return existing
    scope = (CollaborationRun.schedule_id == old.schedule_id if old.schedule_id
             else CollaborationRun.meeting_participant_id == old.meeting_participant_id)
    if await db.scalar(select(CollaborationRun.id).where(
        scope, CollaborationRun.status.in_(ACTIVE_RUN_STATUSES), CollaborationRun.deleted_at.is_(None),
    ).limit(1)):
        raise conflict("task_still_active", "This task already has an active run")
    run = await retry_run(db, old, str(body.idempotency_key),
                          source_membership_id=await user_source(db, old.workspace_id, current_user.user_id))
    await emit("collaboration.run_retried", actor_type="user", actor_id=current_user.user_id,
               resource_type="collaboration_run", resource_id=run.id,
               payload={"workspace_id": run.workspace_id, "retry_of_id": old.id}, session=db)
    await db.commit()
    return run


@router.post("/{run_id}/review", response_model=CollaborationRunOut)
async def review_run(run_id: str, body: ReviewRequest, db: DB, current_user: CurrentUserDep,
                     x_organization_id: XOrgIdHeader = None):
    run = await _get(db, run_id)
    await require_meeting_manage(db, current_user.user_id, run.workspace_id, x_organization_id=x_organization_id)
    run = await db.scalar(select(CollaborationRun).where(CollaborationRun.id == run_id).with_for_update()
                          .execution_options(populate_existing=True))
    if run.status in ACTIVE_RUN_STATUSES or (body.status == "accepted" and run.status != "completed"):
        raise conflict("review_not_ready", "Only a successful completed execution can be accepted")
    run.review_status = body.status
    await emit("collaboration.run_reviewed", actor_type="user", actor_id=current_user.user_id,
               resource_type="collaboration_run", resource_id=run.id,
               payload={"workspace_id": run.workspace_id, "status": body.status}, session=db)
    await db.commit()
    return run
