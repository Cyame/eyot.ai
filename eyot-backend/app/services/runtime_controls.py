"""Durable control requests; observed loop state changes only on receipts."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import emit
from app.models.execution import RuntimeControlRequest
from app.models.loop_state import InstanceLoopState
from app.services.execution_store import active_execution, conflict, lock_state, require_owner, utcnow
from app.services.runtime_queue import input_hash

CONTROL_ACTIONS = {"pause", "resume", "interrupt", "snapshot", "status"}


async def request_control(db: AsyncSession, instance_id: str, action: str, *,
                          requested_by: str | None = None, idempotency_key: str | None = None,
                          reason: str | None = None) -> RuntimeControlRequest:
    if action not in CONTROL_ACTIONS:
        raise conflict("operation_unsupported", "Control action is unsupported")
    await lock_state(db, instance_id)
    key = f"{requested_by or 'system'}:{idempotency_key}" if idempotency_key else None
    if key and len(key) > 128:
        raise conflict("idempotency_key_invalid", "Idempotency key is too long")
    digest = input_hash({"action": action, "reason": reason})
    if key:
        old = await db.scalar(select(RuntimeControlRequest).where(
            RuntimeControlRequest.instance_id == instance_id,
            RuntimeControlRequest.idempotency_key == key, RuntimeControlRequest.deleted_at.is_(None),
        ))
        if old:
            if old.request_hash != digest:
                raise conflict("idempotency_conflict", "Control key was used with different content")
            return old
    run = await active_execution(db, instance_id)
    row = RuntimeControlRequest(
        instance_id=instance_id, execution_id=run.id if run else None,
        action=action, requested_by=requested_by, idempotency_key=key, request_hash=digest,
        expires_at=utcnow() + timedelta(seconds=30), result={"reason": reason} if reason else {},
    )
    db.add(row)
    if action == "interrupt":
        for other in await db.scalars(select(RuntimeControlRequest).where(
            RuntimeControlRequest.instance_id == instance_id,
            RuntimeControlRequest.status.in_(["requested", "accepted"]),
            RuntimeControlRequest.action.in_(["pause", "resume"]),
            RuntimeControlRequest.deleted_at.is_(None),
        )):
            other.status = "failed"
            other.error_code = "runtime.control_superseded"
    await db.flush()
    await emit("harness.control_requested", actor_type="user" if requested_by else "system",
               actor_id=requested_by, resource_type="instance", resource_id=instance_id,
               payload={"control_request_id": row.id, "action": action, "execution_id": row.execution_id}, session=db)
    return row


async def pending_controls(db: AsyncSession, instance_id: str, owner_epoch: int) -> list[dict]:
    state = await lock_state(db, instance_id)
    require_owner(state, owner_epoch)
    rows = list(await db.scalars(select(RuntimeControlRequest).where(
        RuntimeControlRequest.instance_id == instance_id,
        RuntimeControlRequest.status.in_(["requested", "accepted"]),
        RuntimeControlRequest.deleted_at.is_(None),
    ).order_by(RuntimeControlRequest.created_at, RuntimeControlRequest.id)))
    rows.sort(key=lambda r: (0 if r.action == "interrupt" else 1, r.created_at, r.id))
    now = utcnow()
    outgoing = []
    for row in rows:
        if row.status == "requested" and row.action not in (state.runtime_support or {}).get("operations", []):
            row.status = "failed"
            row.error_code = "runtime.operation_unsupported"
            continue
        if row.expires_at <= now:
            if row.status == "requested":
                row.status = "failed"
            row.error_code = "runtime.control_unconfirmed"
            continue
        if row.delivered_at and (now - row.delivered_at).total_seconds() < 5:
            continue
        row.owner_epoch = owner_epoch
        row.delivered_at = now
        outgoing.append({"control_request_id": row.id, "action": row.action,
                         "execution_id": row.execution_id, "owner_epoch": owner_epoch,
                         "expires_at": row.expires_at.isoformat(), **row.result})
    await db.flush()
    return outgoing


async def control_receipt(db: AsyncSession, state: InstanceLoopState, request_id: str,
                          kind: str, data: dict) -> RuntimeControlRequest:
    row = await db.scalar(select(RuntimeControlRequest).where(
        RuntimeControlRequest.id == request_id, RuntimeControlRequest.instance_id == state.instance_id,
        RuntimeControlRequest.deleted_at.is_(None),
    ))
    if row is None or row.owner_epoch != state.owner_epoch:
        raise conflict("control_unknown", "Control does not belong to the current executor")
    if row.status == "applied":
        return row
    if row.status == "failed" or (row.status == "requested" and row.expires_at <= utcnow()):
        raise conflict("control_expired", "Control is expired or superseded")
    now = utcnow()
    if kind == "control.accepted":
        row.status = "accepted"
        row.accepted_at = row.accepted_at or now
    elif kind == "control.failed":
        row.status = "failed"
        row.error_code = str(data.get("error_code") or "runtime.control_failed")[:100]
        row.confirmed = bool(data.get("confirmed", False))
    elif kind == "control.applied":
        row.status = "applied"
        row.applied_at = now
        row.confirmed = True
        row.error_code = None
        row.result = {**row.result, **data}
        run = await active_execution(db, state.instance_id)
        if row.execution_id and (not run or run.id != row.execution_id):
            # interrupt may have already settled that same execution.
            if row.action != "interrupt":
                raise conflict("control_target_changed", "Control targeted a different execution")
        if row.action == "pause":
            state.loop_status = "paused"
            if run:
                run.status = "paused"
                run.paused_at = now
        elif row.action == "resume":
            state.breaker_reason = None
            state.loop_status = "running" if run else "idle"
            if run:
                if run.paused_at:
                    run.paused_seconds += (now - run.paused_at).total_seconds()
                    run.paused_at = None
                run.last_progress_at = now
                run.status = "recovering" if (run.result or {}).get("_recovery_required") else "running"
        elif row.action == "interrupt":
            state.loop_status = "interrupted"
            if run:
                from app.services.runtime_reports import finalize_execution

                await finalize_execution(db, run, source_event_id=row.id, outcome="interrupted",
                                         error_code="runtime.interrupted")
        state.observed_at = now
    await db.flush()
    return row


def control_payload(row: RuntimeControlRequest) -> dict:
    return {"control_request_id": row.id, "instance_id": row.instance_id,
            "action": row.action, "control_status": row.status,
            "execution_id": row.execution_id, "confirmed": row.confirmed,
            "error_code": row.error_code, "result": row.result,
            "accepted_at": row.accepted_at, "applied_at": row.applied_at}
