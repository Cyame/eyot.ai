"""Reports and append-only experience commit with the execution outcome."""

from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.composer_message import ComposerMessage
from app.models.execution import InstanceExecution
from app.models.inject_queue import InstanceInjectQueue
from app.models.instance import Instance
from app.models.memory import Memory
from app.schemas.internal import ReportRequest
from app.services.execution_store import append_event, conflict, utcnow


def report_data(value: dict) -> dict:
    parsed = ReportRequest.model_validate(value)
    return parsed.model_dump(mode="json")


async def save_report(db: AsyncSession, run: InstanceExecution, event_id: str, data: dict) -> None:
    report = report_data(data.get("report", data))
    run.result = {**(run.result or {}), "_report": report, "_report_event_id": event_id,
                  "_report_input_sequence": run.applied_input_sequence}
    await db.flush()


async def finalize_execution(db: AsyncSession, run: InstanceExecution, *, source_event_id: str,
                              outcome: str, error_code: str | None = None) -> dict:
    pending = await db.scalar(select(InstanceInjectQueue.id).where(
        InstanceInjectQueue.execution_id == run.id,
        InstanceInjectQueue.status.in_(["pending", "delivered", "accepted"]),
        InstanceInjectQueue.deleted_at.is_(None),
    ).limit(1))
    if pending and outcome == "completed":
        return {"terminal": False, "waiting_for_inputs": True}
    result = dict(run.result or {})
    report = result.get("_report")
    if outcome == "completed" and (not report or result.get("_report_input_sequence") != run.applied_input_sequence):
        if run.report_attempts == 0:
            run.report_attempts = 1
            run.status = "finalizing"
            await db.flush()
            return {"terminal": False, "needs_report": True}
        outcome, error_code = "failed", "runtime.report_missing"
    instance = await db.get(Instance, run.instance_id)
    if report:
        outcome = {"ok": "completed", "blocked": "blocked", "failed": "failed"}[report["outcome"]] \
            if outcome == "completed" else outcome
        report_id = result["_report_event_id"]
        old = await db.scalar(select(Memory.id).where(
            Memory.entity_id == instance.entity_id, Memory.source_report_id == report_id,
            Memory.source_entry_index == 0, Memory.deleted_at.is_(None),
        ))
        if not old:
            # This is the actual structured report, not a synthetic periodic
            # checkpoint or a second model's invented account of the work.
            content = "\n".join(filter(None, [report.get("tldr"),
                *report["changes"], *report["validation"], *report["blockers"],
                *(f"{ref['scope']}:{ref['path']}" for ref in report["content_refs"])]))
            if content:
                db.add(Memory(entity_id=instance.entity_id, kind="experience" if outcome == "completed" else "problem",
                              key=f"execution:{run.id}", content=content, source_instance_id=instance.id,
                              source_execution_id=run.id, source_report_id=report_id, source_entry_index=0))
    event_kind = "chat.response.done" if outcome in {"completed", "blocked"} else "chat.response.error"
    frame = {"type": event_kind, "execution_id": run.id, "turn_id": run.root_turn_id,
             "instance_id": run.instance_id, "status": outcome, "text": run.reply_text,
             "error_code": error_code, "message_key": f"errors.{error_code}" if error_code else None}
    if report:
        frame["report"] = report
    await append_event(db, run, source_event_id=str(uuid5(NAMESPACE_URL, f"{source_event_id}:terminal")),
                       kind=event_kind, payload=frame)
    run.status = outcome
    run.error_code = error_code
    run.ended_at = utcnow()
    if outcome in {"failed", "interrupted"}:
        from app.services.runtime_queue import _fail_input

        for item in await db.scalars(select(InstanceInjectQueue).where(
            InstanceInjectQueue.execution_id == run.id,
            InstanceInjectQueue.status.in_(["pending", "delivered", "accepted"]),
            InstanceInjectQueue.deleted_at.is_(None),
        )):
            await _fail_input(db, item, error_code or "runtime.execution_failed")
    for message in await db.scalars(select(ComposerMessage).where(
        ComposerMessage.execution_id == run.id, ComposerMessage.deleted_at.is_(None),
    )):
        message.status = outcome if message.role == "assistant" else "completed"
        if message.role == "assistant":
            message.content = run.reply_text
    await db.flush()
    return {"terminal": True, "status": outcome}


async def append_experience(db: AsyncSession, instance_id: str, execution_id: str,
                             operation_id: str, entry: dict) -> Memory:
    instance = await db.get(Instance, instance_id)
    run = await db.get(InstanceExecution, execution_id)
    if not run or run.deleted_at or run.instance_id != instance_id:
        raise conflict("execution_unknown", "Execution does not belong to this Instance")
    kind = entry.get("kind", "experience")
    if kind not in {"experience", "lesson", "decision", "problem", "notepad"}:
        raise conflict("memory_kind_invalid", "Unknown experience kind")
    content = entry.get("content")
    if not isinstance(content, str) or not content.strip() or len(content) > 16000:
        raise conflict("memory_content_invalid", "Experience must contain bounded text")
    old = await db.scalar(select(Memory).where(
        Memory.entity_id == instance.entity_id, Memory.source_report_id == operation_id,
        Memory.source_entry_index == 0, Memory.deleted_at.is_(None),
    ))
    if old:
        return old
    row = Memory(entity_id=instance.entity_id, kind=kind, content=content,
                 key=str(entry.get("key") or f"execution:{run.id}")[:255], source_instance_id=instance_id,
                 source_execution_id=run.id, source_report_id=operation_id, source_entry_index=0)
    db.add(row)
    await db.flush()
    return row
