"""Apply authenticated execution facts in one commit before acknowledging."""

import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.todo_enforcer import validate_boulder_snapshot
from app.models.composer_message import ComposerMessage
from app.models.execution import ExecutionEvent, InstanceExecution, RuntimeCheckpoint
from app.schemas.runtime import LEASE_SECONDS, TERMINAL_STATUSES, RuntimeEventIn
from app.services.execution_store import append_event, conflict, lock_state, require_owner, utcnow
from app.services.runtime_controls import control_receipt
from app.services.runtime_queue import input_receipt, renew_input_leases
from app.services.runtime_reports import finalize_execution, save_report


async def ingest_event(db: AsyncSession, instance_id: str, event: RuntimeEventIn) -> dict:
    state = await lock_state(db, instance_id)
    if event.kind == "owner.stopped":
        if state.owner_epoch != event.owner_epoch or not state.owner_id:
            raise conflict("owner_stale", "Stop confirmation belongs to a superseded executor")
    else:
        require_owner(state, event.owner_epoch)
    now = utcnow()
    if event.kind == "configuration.applied":
        from app.models.instance import Instance

        instance = await db.get(Instance, instance_id)
        runtime = dict(instance.runtime_config or {})
        if (not runtime.get("desired_hash") or event.data.get("configuration_hash") != runtime["desired_hash"]
                or event.data.get("asset_hash") != runtime.get("asset_hash")):
            raise conflict("configuration_mismatch", "Asset receipt does not match the desired configuration")
        instance.active_hash = runtime["desired_hash"]
        runtime["applied_hash"] = instance.active_hash
        runtime["applied_upgrade_id"] = runtime.get("upgrade_id")
        runtime["configuration_status"] = "applied"
        runtime["applied_owner_epoch"] = event.owner_epoch
        runtime["applied_at"] = now.isoformat()
        instance.runtime_config = runtime
        await db.flush()
        return {"event_id": str(event.event_id), "configuration_hash": instance.active_hash}
    if event.kind == "heartbeat":
        state.owner_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        state.observed_at = now
        state.runtime_ready = bool(event.data.get("ready", False))
        await renew_input_leases(db, instance_id, state.owner_epoch)
        await db.flush()
        return {"event_id": str(event.event_id), "lease_expires_at": state.owner_expires_at.isoformat()}
    if event.kind == "owner.stopped":
        state.runtime_ready = False
        state.owner_expires_at = now
        state.runtime_support = {**(state.runtime_support or {}), "stopped": True}
        await db.flush()
        return {"event_id": str(event.event_id)}
    if event.kind.startswith("control."):
        if not event.control_request_id:
            raise conflict("receipt_invalid", "Control receipt needs its request ID")
        row = await control_receipt(db, state, str(event.control_request_id), event.kind, event.data)
        return {"event_id": str(event.event_id), "control_status": row.status}
    if event.kind.startswith("input."):
        if not event.input_id:
            raise conflict("receipt_invalid", "Input receipt needs its input ID")
        row = await input_receipt(db, instance_id, event.owner_epoch, str(event.input_id),
                                  event.kind.split(".", 1)[1], error_code=event.data.get("error_code"))
        return {"event_id": str(event.event_id), "input_status": row.status}
    if not event.execution_id:
        raise conflict("execution_unknown", "Execution event needs its execution ID")
    run = await db.scalar(select(InstanceExecution).where(
        InstanceExecution.id == str(event.execution_id), InstanceExecution.instance_id == instance_id,
        InstanceExecution.deleted_at.is_(None),
    ))
    if not run:
        raise conflict("execution_unknown", "Execution does not belong to this Instance")
    duplicate = await db.scalar(select(ExecutionEvent).where(
        ExecutionEvent.instance_id == instance_id, ExecutionEvent.source_event_id == str(event.event_id),
        ExecutionEvent.deleted_at.is_(None),
    ))
    if duplicate:
        if duplicate.execution_id != run.id:
            raise conflict("event_conflict", "Source event belongs to another execution")
        return {"event_id": str(event.event_id), "terminal": run.status in TERMINAL_STATUSES,
                "status": run.status, "sequence": duplicate.sequence, "needs_report": run.status == "finalizing"}
    if run.owner_epoch != event.owner_epoch:
        raise conflict("owner_stale", "Execution belongs to another owner epoch")
    if run.status in TERMINAL_STATUSES:
        return {"event_id": str(event.event_id), "terminal": True, "status": run.status, "ignored": True}
    stored, _ = await append_event(db, run, source_event_id=str(event.event_id),
                                   kind=f"runtime.{event.kind}", payload=event.data)
    result = {"event_id": str(event.event_id), "sequence": stored.sequence}
    if event.kind == "execution.started":
        run.started_at = run.started_at or now
        run.last_progress_at = now
        run.status = "running"
        run.result = {**(run.result or {}), "_recovery_required": False}
        state.loop_status = "running"
        state.observed_at = now
    elif event.kind == "phase":
        phase = event.data.get("phase")
        if phase not in {"safe", "provider", "tools", "unknown"}:
            raise conflict("phase_invalid", "Unknown execution phase")
        run.result = {**(run.result or {}), "_phase": phase}
        if phase == "provider":
            run.continuation_count += 1 if run.result.get("_provider_started") else 0
            run.result = {**run.result, "_provider_started": True}
        run.last_progress_at = now
    elif event.kind == "usage":
        total = event.data.get("total_tokens")
        if total is not None and (isinstance(total, bool) or not isinstance(total, int) or total < 0):
            raise conflict("usage_invalid", "Token usage must be non-negative or unknown")
        if total is not None:
            run.token_total = max(run.token_total or 0, total)
            run.usage_kind = "actual" if event.data.get("kind") == "actual" else "estimate"
        run.last_progress_at = now
        state.total_token_estimate = run.token_total or 0
        state.continuation_count = run.continuation_count
    elif event.kind == "report":
        await save_report(db, run, str(event.event_id), event.data)
    elif event.kind == "checkpoint":
        validate_boulder_snapshot(event.data.get("boulder", {}))
        checksum = event.data.get("checksum", "")
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise conflict("checkpoint_invalid", "Checkpoint requires a content checksum")
        ref = event.data.get("restore_ref")
        if not isinstance(ref, dict) or not ref:
            raise conflict("checkpoint_invalid", "Checkpoint requires an adapter restore reference")
        checkpoint = RuntimeCheckpoint(
            instance_id=instance_id, execution_id=run.id, source_event_id=str(event.event_id),
            owner_epoch=state.owner_epoch, input_sequence=run.applied_input_sequence,
            is_safe=event.data.get("phase") == "safe", phase=event.data.get("phase", "unknown"),
            boulder=event.data["boulder"], restore_ref=ref, checksum=checksum,
        )
        db.add(checkpoint)
        state.boulder_snapshot = checkpoint.boulder
        state.last_checkpoint_at = now
        run.result = {**(run.result or {}), "_phase": checkpoint.phase}
        run.last_progress_at = now
    elif event.kind in {"execution.settled", "execution.failed"}:
        outcome = event.data.get("status", "completed" if event.kind == "execution.settled" else "failed")
        if outcome not in TERMINAL_STATUSES:
            raise conflict("outcome_invalid", "Unknown terminal execution outcome")
        result.update(await finalize_execution(db, run, source_event_id=str(event.event_id),
                                               outcome=outcome, error_code=event.data.get("error_code")))
        if result.get("terminal"):
            state.loop_status = "completed" if run.status in {"completed", "blocked"} else run.status
            state.observed_at = now
    elif event.kind == "recovery.required":
        run.status = "failed"
        run.error_code = "runtime.recovery_unsafe"
        state.loop_status = "failed"
        result.update(await finalize_execution(db, run, source_event_id=str(event.event_id),
                                               outcome="failed", error_code=run.error_code))
    await db.flush()
    return result


async def ingest_output(db: AsyncSession, instance_id: str, *, event_id: str, owner_epoch: int,
                         execution_id: str, kind: str, payload: dict) -> dict:
    state = await lock_state(db, instance_id)
    require_owner(state, owner_epoch)
    run = await db.get(InstanceExecution, execution_id)
    if not run or run.deleted_at or run.instance_id != instance_id or run.owner_epoch != owner_epoch:
        raise conflict("execution_unknown", "Output does not belong to this executor")
    if kind not in {"chat.response.chunk", "chat.response.activity"}:
        raise conflict("event_invalid", "Execution terminal outcomes use runtime events")
    if run.status in TERMINAL_STATUSES:
        return {"event_id": event_id, "ignored": True, "terminal": True}
    frame = {**payload, "type": kind, "execution_id": run.id, "turn_id": run.root_turn_id,
             "instance_id": instance_id}
    row, created = await append_event(db, run, source_event_id=event_id, kind=kind, payload=frame)
    if created:
        if kind == "chat.response.chunk":
            token = payload.get("token")
            if not isinstance(token, str):
                raise conflict("output_invalid", "Text output must be a string")
            run.reply_text += token
            for message in await db.scalars(select(ComposerMessage).where(
                ComposerMessage.execution_id == run.id, ComposerMessage.role == "assistant",
                ComposerMessage.deleted_at.is_(None),
            )):
                message.content = run.reply_text
                message.status = "responding"
        run.last_progress_at = utcnow()
        await db.flush()
    return {"event_id": event_id, "sequence": row.sequence}
