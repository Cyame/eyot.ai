"""Independent, resumable SSE cursors over committed execution events."""

import asyncio
import json

from sqlalchemy import func, select

from app.core.db import get_session_factory
from app.core.errors import EyotError, NotFoundError
from app.models.execution import ExecutionEvent, InstanceExecution
from app.models.inject_queue import InstanceInjectQueue
from app.services.execution_store import conflict


async def stream_input(db, workspace_id: str, turn_id: str):
    from app.models.instance import Instance

    item = await db.scalar(select(InstanceInjectQueue).join(
        Instance, Instance.id == InstanceInjectQueue.instance_id,
    ).where(
        InstanceInjectQueue.turn_id == turn_id,
        Instance.workspace_id == workspace_id, Instance.deleted_at.is_(None),
    ))
    if not item:
        raise NotFoundError("composer.turn_not_found", "errors.composer.turn_not_found", "Turn not found")
    if item.deleted_at:
        run = await db.get(InstanceExecution, item.execution_id) if item.execution_id else None
        raise EyotError("runtime.stream_expired", "errors.runtime.stream_expired", "Stream history expired",
                        status_code=410, details={"snapshot": snapshot(run) if run else {"status": item.status}})
    return item


def snapshot(run) -> dict:
    return {"execution_id": run.id, "root_turn_id": run.root_turn_id, "text": run.reply_text,
            "status": run.status, "sequence": run.event_sequence, "error_code": run.error_code}


async def read_events(db, run, after: int, limit=100):
    if after > run.event_sequence:
        raise conflict("cursor_invalid", "Execution cursor is ahead of committed output")
    minimum = await db.scalar(select(func.min(ExecutionEvent.sequence)).where(
        ExecutionEvent.execution_id == run.id, ExecutionEvent.deleted_at.is_(None),
    ))
    if run.event_sequence > after and (minimum is None or after + 1 < minimum):
        raise EyotError("runtime.stream_expired", "errors.runtime.stream_expired", "Stream history expired",
                        status_code=410, details={"snapshot": snapshot(run)})
    return list(await db.scalars(select(ExecutionEvent).where(
        ExecutionEvent.execution_id == run.id, ExecutionEvent.sequence > after,
        ExecutionEvent.deleted_at.is_(None),
    ).order_by(ExecutionEvent.sequence).limit(limit)))


def parse_cursor(value: str | None) -> tuple[str | None, int]:
    if not value:
        return None, 0
    try:
        from uuid import UUID

        run_id, sequence = value.rsplit(":", 1)
        sequence = int(sequence)
        if sequence < 0:
            raise ValueError
        return str(UUID(run_id)), sequence
    except (ValueError, AttributeError) as exc:
        raise conflict("cursor_invalid", "Execution cursor is invalid") from exc


def sse(frame: dict, event_id: str | None = None) -> str:
    prefix = f"id: {event_id}\n" if event_id else ""
    return f"{prefix}event: {frame['type'].replace('.', '_')}\ndata: {json.dumps(frame)}\n\n"


async def durable_stream(workspace_id, turn_id, request, user_id, cursor_run, sequence, token=None):
    from app.core.stream_authorization import stream_access_allowed

    previous = None
    tick = 0
    while not await request.is_disconnected():
        if not await stream_access_allowed(user_id, workspace_id, request.headers.get("X-Organization-Id"), token):
            return
        async with get_session_factory()() as db:
            item = await stream_input(db, workspace_id, turn_id)
            run = await db.get(InstanceExecution, item.execution_id) if item.execution_id else None
            binding = {"type": "composer.turn.status", "turn_id": turn_id, "input_id": item.id,
                       "input_status": item.status, "execution_id": run.id if run else None,
                       "root_turn_id": run.root_turn_id if run else None,
                       "status": run.status if run else "queued"}
            if binding != previous:
                yield sse(binding)
                previous = binding
            if not run and item.status in {"expired", "failed"}:
                yield sse({"type": "chat.response.error", "turn_id": turn_id, "status": "failed",
                           "error_code": item.error_message, "message_key": f"errors.{item.error_message}"})
                return
            if run:
                if cursor_run and cursor_run != run.id:
                    return
                cursor_run = run.id
                try:
                    rows = await read_events(db, run, sequence)
                except EyotError:
                    yield sse({"type": "runtime.stream.expired", **snapshot(run)})
                    return
                for row in rows:
                    if not await stream_access_allowed(user_id, workspace_id,
                                                        request.headers.get("X-Organization-Id"), token):
                        return
                    sequence = row.sequence
                    frame = dict(row.payload) if row.kind.startswith("chat.response.") else {
                        "type": "runtime.fact", "kind": row.kind, "execution_id": run.id,
                    }
                    frame.update(execution_id=run.id, sequence=row.sequence)
                    yield sse(frame, f"{run.id}:{sequence}")
                    if row.kind in {"chat.response.done", "chat.response.error"}:
                        return
                if not rows and run.status in {"completed", "blocked", "failed", "interrupted"}:
                    return
        if tick % 50 == 0:
            yield sse({"type": "ping"})
        tick += 1
        await asyncio.sleep(0.3)
