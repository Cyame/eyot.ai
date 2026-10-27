"""Single database-authoritative coordinator, independent of engine adapters."""

import asyncio
import logging
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from app.core.db import get_session_factory
from app.core.events import emit
from app.models.execution import ExecutionEvent, InstanceExecution, RuntimeCheckpoint, RuntimeControlRequest
from app.models.inject_queue import InstanceInjectQueue
from app.models.loop_state import InstanceLoopState
from app.services.execution_store import active_execution, lock_state, utcnow
from app.services.runtime_controls import pending_controls, request_control
from app.services.runtime_queue import claim_inputs, sweep_inputs
from app.services.runtime_reports import finalize_execution
from app.services.tunnel.protocol import TunnelMessage
from app.services.tunnel.tunnel_hub import tunnel_hub

logger = logging.getLogger(__name__)


def breaker_reason(run: InstanceExecution, state: InstanceLoopState) -> str | None:
    if run.status != "running":
        return None
    if run.continuation_count >= state.max_continuations:
        return "max_continuations"
    if run.token_total is not None and run.token_total >= state.max_token_estimate:
        return "token_budget"
    now = utcnow()
    if run.started_at and (now - run.started_at).total_seconds() - run.paused_seconds >= state.max_wall_clock_seconds:
        return "wall_clock"
    if run.last_progress_at and (now - run.last_progress_at).total_seconds() >= state.idle_timeout_seconds:
        return "idle_timeout"
    return None


async def recovery_message(db, run, state) -> dict | None:
    if run.status != "recovering" or state.loop_status == "paused" or state.breaker_reason:
        return None
    if "restore" not in (state.runtime_support or {}).get("operations", []):
        await finalize_execution(db, run, source_event_id=str(uuid4()), outcome="failed",
                                 error_code="runtime.operation_unsupported")
        state.loop_status = "failed"
        return None
    cp = await db.scalar(select(RuntimeCheckpoint).where(
        RuntimeCheckpoint.execution_id == run.id, RuntimeCheckpoint.is_safe.is_(True),
        RuntimeCheckpoint.deleted_at.is_(None),
    ).order_by(RuntimeCheckpoint.created_at.desc()).limit(1))
    if not cp or (run.result or {}).get("_phase") not in {"safe", "provider"}:
        await finalize_execution(db, run, source_event_id=str(uuid4()), outcome="failed",
                                 error_code="runtime.recovery_unsafe")
        state.loop_status = "failed"
        return None
    inputs = list(await db.scalars(select(InstanceInjectQueue).where(
        InstanceInjectQueue.execution_id == run.id, InstanceInjectQueue.status == "acked",
        InstanceInjectQueue.input_sequence > cp.input_sequence, InstanceInjectQueue.deleted_at.is_(None),
    ).order_by(InstanceInjectQueue.input_sequence)))
    return {"action": "restore", "execution_id": run.id, "owner_epoch": state.owner_epoch,
            "root_turn_id": run.root_turn_id, "checkpoint_id": cp.id, "restore_ref": cp.restore_ref,
            "checksum": cp.checksum, "boulder": cp.boulder, "total_tokens": run.token_total,
            "inputs": [{"input_id": r.id, "payload": r.payload} for r in inputs]}


async def coordinate_instance(db, instance_id: str, epoch: int) -> list[TunnelMessage]:
    state = await lock_state(db, instance_id)
    now = utcnow()
    if state.owner_epoch != epoch or not state.owner_expires_at or state.owner_expires_at <= now:
        return []
    run = await active_execution(db, instance_id)
    if run:
        reason = breaker_reason(run, state)
        if reason and not state.breaker_reason:
            state.breaker_reason = reason
            await request_control(db, instance_id, "interrupt", reason=reason,
                                  idempotency_key=f"breaker:{run.id}:{reason}")
            await emit("harness.breaker_tripped", actor_type="system", resource_type="instance",
                       resource_id=instance_id, payload={"reason": reason, "execution_id": run.id}, session=db)
    outgoing = [TunnelMessage(type="control", payload=c) for c in await pending_controls(db, instance_id, epoch)]
    if run and run.status == "recovering" and state.runtime_ready:
        recovery = await recovery_message(db, run, state)
        if recovery:
            outgoing.append(TunnelMessage(type="control", payload=recovery))
    outgoing.extend(TunnelMessage(type="chat.request", turn_id=i.get("turn_id"), payload=i)
                    for i in await claim_inputs(db, instance_id, epoch))
    await db.flush()
    return outgoing


async def reconcile(db) -> None:
    await sweep_inputs(db)
    now = utcnow()
    for row in await db.scalars(select(RuntimeControlRequest).where(
        RuntimeControlRequest.status.in_(["requested", "accepted"]), RuntimeControlRequest.expires_at <= now,
        RuntimeControlRequest.deleted_at.is_(None),
    )):
        await lock_state(db, row.instance_id)
        if row.status == "requested":
            row.status = "failed"
        row.error_code = "runtime.control_unconfirmed"
    for run in await db.scalars(select(InstanceExecution).where(
        InstanceExecution.status == "queued", InstanceExecution.deleted_at.is_(None),
    )):
        state = await lock_state(db, run.instance_id)
        live = await db.scalar(select(InstanceInjectQueue.id).where(
            InstanceInjectQueue.execution_id == run.id,
            InstanceInjectQueue.status.in_(["pending", "delivered", "accepted"]),
            InstanceInjectQueue.deleted_at.is_(None),
        ).limit(1))
        if not live:
            await finalize_execution(db, run, source_event_id=str(uuid4()), outcome="failed",
                                     error_code="runtime.delivery_exhausted")
            state.loop_status = "failed"
    cutoff = now - timedelta(days=7)
    for model in (ExecutionEvent, InstanceInjectQueue):
        stmt = select(model).where(model.created_at < cutoff, model.deleted_at.is_(None))
        if model is InstanceInjectQueue:
            stmt = stmt.where(model.status.in_(["acked", "failed", "expired"]))
        else:
            stmt = stmt.join(InstanceExecution, InstanceExecution.id == ExecutionEvent.execution_id).where(
                InstanceExecution.status.in_(["completed", "blocked", "interrupted", "failed"]))
        for row in await db.scalars(stmt.limit(1000)):
            row.soft_delete()


async def run_coordinator() -> None:
    tick = 0
    while True:
        try:
            for iid in tunnel_hub.connected_instance_ids():
                conn = tunnel_hub.connection(iid)
                if not conn or conn.contract_version != 2:
                    continue
                async with get_session_factory()() as db:
                    messages = await coordinate_instance(db, iid, conn.owner_epoch)
                    await db.commit()
                for message in messages:
                    await tunnel_hub.send(iid, message)
            if tick % 60 == 0:
                async with get_session_factory()() as db:
                    await reconcile(db)
                    await db.commit()
            if tick % 2 == 0:
                from app.services.collaboration_runs import advance_runs

                async with get_session_factory()() as db:
                    await advance_runs(db)
                    await db.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Runtime reconciliation will retry")
        tick += 1
        await asyncio.sleep(1)
