"""Transaction primitives shared by dispatch, receipts and recovery.

Lock order is Instance -> LoopState -> Execution. Callers own commit. The
Instance row is the durable mutex even before a LoopState has been created.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.redaction import redact
from app.models.execution import ACTIVE_EXECUTION_STATUSES, ExecutionEvent, InstanceExecution
from app.models.instance import Instance
from app.models.loop_state import InstanceLoopState
from app.schemas.runtime import LEASE_SECONDS


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def conflict(code: str, message: str) -> ConflictError:
    return ConflictError(f"runtime.{code}", f"errors.runtime.{code}", message)


async def lock_state(db: AsyncSession, instance_id: str) -> InstanceLoopState:
    instance = await db.scalar(select(Instance).where(
        Instance.id == instance_id, Instance.deleted_at.is_(None),
    ).with_for_update())
    if instance is None:
        raise NotFoundError("instance.not_found", "errors.instance.not_found", "Instance not found")
    state = await db.scalar(select(InstanceLoopState).where(
        InstanceLoopState.instance_id == instance_id, InstanceLoopState.deleted_at.is_(None),
    ).execution_options(populate_existing=True))
    if state is None:
        state = InstanceLoopState(instance_id=instance_id)
        db.add(state)
        await db.flush()
    return state


async def active_execution(db: AsyncSession, instance_id: str) -> InstanceExecution | None:
    return await db.scalar(select(InstanceExecution).where(
        InstanceExecution.instance_id == instance_id,
        InstanceExecution.status.in_(ACTIVE_EXECUTION_STATUSES),
        InstanceExecution.deleted_at.is_(None),
    ).execution_options(populate_existing=True))


async def claim_owner(db: AsyncSession, instance_id: str, owner_id: str, support: list[str], *,
                      previous_owner_stopped: bool = False) -> InstanceLoopState:
    """Claim a runtime lease; takeover of active work needs server-side proof.

    previous_owner_stopped is a trusted coordinator input, never taken from
    the claimant's HTTP/WS payload. Expiry alone does not prove tools stopped.
    """
    state = await lock_state(db, instance_id)
    now = utcnow()
    if state.owner_id and state.owner_id != owner_id:
        if state.owner_expires_at and state.owner_expires_at > now:
            raise conflict("owner_busy", "Another executor still holds the lease")
        execution = await active_execution(db, instance_id)
        if execution and not previous_owner_stopped:
            raise conflict("recovery_unconfirmed", "Previous executor has not been fenced")
        state.owner_epoch += 1
        if execution:
            execution.status = "recovering"
            execution.owner_epoch = state.owner_epoch
            execution.result = {**(execution.result or {}), "_recovery_required": True}
    elif state.owner_id and (state.runtime_support or {}).get("stopped"):
        state.owner_epoch += 1
        execution = await active_execution(db, instance_id)
        if execution:
            execution.status = "recovering"
            execution.owner_epoch = state.owner_epoch
            execution.result = {**(execution.result or {}), "_recovery_required": True}
    elif not state.owner_id:
        state.owner_epoch += 1
    state.owner_id = owner_id
    state.contract_version = 2
    state.runtime_support = {"operations": sorted(set(support))}
    state.runtime_ready = False
    state.owner_expires_at = now + timedelta(seconds=LEASE_SECONDS)
    await db.flush()
    return state


def require_owner(state: InstanceLoopState, owner_epoch: int, *, owner_id: str | None = None) -> None:
    if (state.owner_epoch != owner_epoch or not state.owner_id
            or (owner_id is not None and state.owner_id != owner_id)
            or not state.owner_expires_at or state.owner_expires_at <= utcnow()):
        raise conflict("owner_stale", "Executor lease is expired or superseded")


async def create_execution(db: AsyncSession, instance_id: str, *, root_turn_id: str | None = None) -> InstanceExecution:
    state = await lock_state(db, instance_id)
    current = await active_execution(db, instance_id)
    if current:
        if current.status == "finalizing":
            raise conflict("execution_finalizing", "Execution is already finalizing")
        return current
    instance = await db.get(Instance, instance_id)
    execution = InstanceExecution(
        instance_id=instance_id, workspace_id=instance.workspace_id,
        root_turn_id=root_turn_id, owner_epoch=state.owner_epoch,
        result={"_configuration_hash": instance.active_hash},
    )
    db.add(execution)
    await db.flush()
    return execution


async def append_event(db: AsyncSession, execution: InstanceExecution, *, source_event_id: str,
                       kind: str, payload: dict) -> tuple[ExecutionEvent, bool]:
    """Allocate commit-ordered sequence under the same execution mutex."""
    await lock_state(db, execution.instance_id)
    await db.refresh(execution)
    existing = await db.scalar(select(ExecutionEvent).where(
        ExecutionEvent.instance_id == execution.instance_id,
        ExecutionEvent.source_event_id == source_event_id,
        ExecutionEvent.deleted_at.is_(None),
    ))
    if existing:
        if existing.execution_id != execution.id or existing.kind != kind:
            raise conflict("event_conflict", "Source event belongs to another execution or kind")
        return existing, False
    execution.event_sequence += 1
    row = ExecutionEvent(
        instance_id=execution.instance_id, execution_id=execution.id,
        sequence=execution.event_sequence, source_event_id=source_event_id, kind=kind,
        payload=redact(payload, keep_text_token=True),
    )
    db.add(row)
    await db.flush()
    return row, True
