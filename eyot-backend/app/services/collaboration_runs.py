"""Durable business state projected from existing input and execution facts.

Lock order: schedule (when applicable), business run, Instance, LoopState.
Runtime event ingestion never acquires a business-run or schedule lock.
"""

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, select, tuple_

from app.core.errors import EyotError
from app.core.events import emit
from app.core.inject_queue import enqueue_inject
from app.core.passages import find_active_passage_between
from app.core.permissions import require_workspace_permission
from app.models.collaboration import ACTIVE_RUN_STATUSES, CollaborationRun
from app.models.entity import Entity
from app.models.execution import InstanceExecution
from app.models.inject_queue import InstanceInjectQueue
from app.models.instance import Instance
from app.models.meeting import MeetingParticipant
from app.models.organization import Namespace, Organization
from app.models.workspace import Membership, Workspace
from app.services.execution_store import active_execution, conflict, lock_state, utcnow
from app.services.runtime_queue import input_hash


async def new_run(db, *, workspace_id, entity_id, source_membership_id, request_key, payload,
                  due_at=None, schedule_id=None, meeting_participant_id=None, independent=True,
                  retry_of_id=None, skipped_count=0, skipped_count_capped=False):
    old = await db.scalar(select(CollaborationRun).where(
        CollaborationRun.request_key == request_key, CollaborationRun.deleted_at.is_(None),
    ))
    if old:
        return old
    now = due_at or utcnow()
    run = CollaborationRun(
        workspace_id=workspace_id, entity_id=entity_id, source_membership_id=source_membership_id,
        request_key=request_key, payload=payload, due_at=now, expires_at=utcnow() + timedelta(hours=1),
        schedule_id=schedule_id, meeting_participant_id=meeting_participant_id, independent=independent,
        retry_of_id=retry_of_id, skipped_count=skipped_count, skipped_count_capped=skipped_count_capped,
    )
    db.add(run)
    await db.flush()
    return run


async def stop_run(db, run, status, code):
    run.status, run.error_code, run.ended_at = status, code, utcnow()
    await emit("collaboration.run_settled", actor_type="system", resource_type="collaboration_run",
               resource_id=run.id, payload={"workspace_id": run.workspace_id, "status": status,
                                            "error_code": code}, session=db)
    await db.flush()


async def lock_targets(db, pairs):
    """Use one Instance order for batch dispatch and opposite peer sends."""
    targets = [(workspace, entity) for workspace, entity in pairs if entity]
    if targets:
        list(await db.scalars(select(Instance).where(
            tuple_(Instance.workspace_id, Instance.entity_id).in_(targets), Instance.deleted_at.is_(None),
        ).order_by(Instance.id).with_for_update()))


async def cancel_due(db, *, schedule_id=None, meeting_id=None, code="collaboration.cancelled"):
    stmt = select(CollaborationRun).where(
        CollaborationRun.status == "due", CollaborationRun.deleted_at.is_(None),
    )
    if schedule_id:
        stmt = stmt.where(CollaborationRun.schedule_id == schedule_id)
    elif meeting_id:
        stmt = stmt.join(MeetingParticipant, MeetingParticipant.id == CollaborationRun.meeting_participant_id).where(
            MeetingParticipant.meeting_id == meeting_id)
    else:
        raise ValueError("Cancellation requires a source")
    for run in await db.scalars(stmt.with_for_update(of=CollaborationRun)):
        await stop_run(db, run, "cancelled", code)


async def _source_valid(db, run, source):
    if not source or source.deleted_at or source.workspace_id != run.workspace_id or not source.user_id:
        return False
    atoms = ("can_manage_meetings", "can_edit_workspace") if run.meeting_participant_id else ("can_edit_workspace",)
    for atom in atoms:
        try:
            await require_workspace_permission(db, source.user_id, run.workspace_id, atom)
            return True
        except EyotError:
            pass
    return False


async def dispatch_run(db, run):
    if run.status != "due":
        return
    if run.expires_at <= utcnow():
        await stop_run(db, run, "blocked", "collaboration.dispatch_expired")
        return
    workspace = await db.get(Workspace, run.workspace_id)
    namespace = await db.get(Namespace, workspace.namespace_id) if workspace and not workspace.deleted_at else None
    org = await db.get(Organization, namespace.org_id) if namespace and not namespace.deleted_at else None
    entity = await db.get(Entity, run.entity_id) if run.entity_id else None
    if (not org or org.deleted_at or not entity or entity.deleted_at or entity.is_cerebellum
            or entity.namespace_id != namespace.id):
        await stop_run(db, run, "blocked", "collaboration.target_missing")
        return
    source = await db.get(Membership, run.source_membership_id) if run.source_membership_id else None
    if not await _source_valid(db, run, source):
        await stop_run(db, run, "blocked", "collaboration.source_revoked")
        return
    instance = await db.scalar(select(Instance).where(
        Instance.workspace_id == run.workspace_id, Instance.entity_id == run.entity_id,
        Instance.deleted_at.is_(None),
    ))
    if not instance:
        await stop_run(db, run, "blocked", "collaboration.target_missing")
        return
    state = await lock_state(db, instance.id)
    target = await db.scalar(select(Membership).where(
        Membership.instance_id == instance.id, Membership.workspace_id == run.workspace_id,
        Membership.deleted_at.is_(None),
    ))
    if not target or not await find_active_passage_between(db, run.workspace_id, source.id, target.id):
        await stop_run(db, run, "blocked", "collaboration.passage_missing")
        return
    run.instance_id = instance.id
    mode = run.payload.get("delivery_mode", "wake")
    current = await active_execution(db, instance.id)
    from app.services.config_upgrades import consumer_gate

    if mode != "notify":
        if state.breaker_reason or state.loop_status in {"paused", "interrupted", "failed"}:
            run.error_code = "collaboration.awaiting_resume"
            return
        if await consumer_gate(db, instance.id):
            run.error_code = "collaboration.configuration_busy"
            return
        if run.independent and current:
            run.error_code = "collaboration.target_busy"
            return
    # An offline Host may reconnect: both due and the input queue are durable.
    # The queue's one-hour expiry and real application receipts remain authoritative.
    payload = {**run.payload, "collaboration_run_id": run.id}
    item = await enqueue_inject(
        db, instance_id=instance.id, kind="collab_inject", delivery_mode=mode, payload=payload,
        tldr=payload.get("tldr") or payload.get("text", "")[:200], turn_id=str(uuid4()),
        from_membership_id=source.id, requires_response=mode != "notify", independent=run.independent,
        request_key=f"business:{run.id}", request_hash=input_hash(payload),
    )
    run.input_id, run.execution_id = item.id, item.execution_id
    run.configuration_hash, run.status, run.error_code = instance.active_hash, "dispatched", None
    await emit("collaboration.run_dispatched", actor_type="system", resource_type="collaboration_run",
               resource_id=run.id, payload={"workspace_id": run.workspace_id, "input_id": item.id,
                                            "instance_id": instance.id}, session=db)
    await db.flush()


async def refresh_run(db, run):
    if not run.input_id or run.status not in {"dispatched", "applied"}:
        return
    item = await db.get(InstanceInjectQueue, run.input_id, populate_existing=True)
    if not item:
        await stop_run(db, run, "failed", "collaboration.input_missing")
        return
    run.execution_id = item.execution_id
    execution = (await db.get(InstanceExecution, item.execution_id, populate_existing=True)
                 if item.execution_id else None)
    if execution:
        run.configuration_hash = (execution.result or {}).get("_configuration_hash")
    # A terminal execution remains the authority even if a lease/transport expired.
    if execution and execution.status in {"completed", "blocked", "failed", "interrupted"}:
        if not item.acked_at:
            await stop_run(db, run, "failed", item.error_message or "collaboration.input_not_applied")
            return
        run.applied_at = item.acked_at
        input_count = await db.scalar(select(func.count()).select_from(InstanceInjectQueue).where(
            InstanceInjectQueue.execution_id == execution.id, InstanceInjectQueue.status == "acked",
            InstanceInjectQueue.delivery_mode != "notify", InstanceInjectQueue.deleted_at.is_(None),
        ))
        run.result = {"report": (execution.result or {}).get("_report"), "reply_text": execution.reply_text,
                      "shared_execution": input_count > 1 or execution.root_turn_id != item.turn_id}
        await stop_run(db, run, "failed" if execution.status == "interrupted" else execution.status,
                       execution.error_code)
    elif item.status == "acked":
        run.applied_at = item.acked_at
        if item.delivery_mode == "notify":
            run.result = {"recorded": True, "model_read": False}
            await stop_run(db, run, "recorded", None)
        else:
            run.status = "applied"
    elif item.status in {"failed", "expired"}:
        await stop_run(db, run, "failed", item.error_message or "collaboration.delivery_failed")
    await db.flush()


async def advance_runs(db, *, limit=100):
    rows = list(await db.scalars(select(CollaborationRun).where(
        CollaborationRun.status.in_(ACTIVE_RUN_STATUSES), CollaborationRun.deleted_at.is_(None),
    ).order_by(CollaborationRun.updated_at, CollaborationRun.id).limit(limit)
        .with_for_update(skip_locked=True)))
    await lock_targets(db, [(run.workspace_id, run.entity_id) for run in rows])
    for run in rows:
        await refresh_run(db, run)
        await dispatch_run(db, run)
        run.updated_at = utcnow()
    await db.flush()


async def retry_run(db, old, key, *, source_membership_id):
    if old.status in ACTIVE_RUN_STATUSES:
        raise conflict("task_still_active", "An active business run cannot be restarted")
    if old.execution_id:
        execution = await db.get(InstanceExecution, old.execution_id)
        if execution and execution.status not in {"completed", "blocked", "failed", "interrupted"}:
            raise conflict("task_still_active", "The previous execution has not stopped")
    run = await new_run(
        db, workspace_id=old.workspace_id, entity_id=old.entity_id,
        source_membership_id=source_membership_id, request_key=f"retry:{old.id}:{key}",
        payload=old.payload, schedule_id=old.schedule_id, meeting_participant_id=old.meeting_participant_id,
        independent=old.independent, retry_of_id=old.id,
    )
    await dispatch_run(db, run)
    return run
