"""Timezone-aware, coalescing schedule triggers with durable business runs."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from croniter import croniter
from pydantic import ValidationError
from sqlalchemy import select

from app.core.db import get_session_factory
from app.core.errors import EyotError
from app.core.events import emit
from app.models.central_hub import BrainstemSchedule, CentralHub
from app.models.collaboration import ACTIVE_RUN_STATUSES, CollaborationRun
from app.schemas.collaboration import validate_cron, validate_timezone
from app.services.collaboration_runs import advance_runs, new_run, refresh_run, stop_run
from app.services.execution_store import utcnow
from app.services.schedule_definitions import normalize_action

logger = logging.getLogger(__name__)
BRAINSTEM_TICK_SECONDS = 60.0


def compute_next_run_at(cron_expr: str, base: datetime | None = None, zone: str = "UTC") -> datetime | None:
    try:
        validate_cron(cron_expr)
        validate_timezone(zone)
        local = (base or utcnow()).astimezone(ZoneInfo(zone))
        return croniter(cron_expr, local).get_next(datetime).astimezone(timezone.utc)
    except (ValueError, KeyError):
        return None


def coalesce_due(expression, first, now, zone):
    local_now = now.astimezone(ZoneInfo(zone))
    latest = croniter(expression, local_now + timedelta(microseconds=1)).get_prev(datetime).astimezone(timezone.utc)
    latest = max(first, latest)
    cursor, skipped = first, 0
    iterator = croniter(expression, first.astimezone(ZoneInfo(zone)))
    while cursor < latest and skipped < 10000:
        skipped += 1
        cursor = iterator.get_next(datetime).astimezone(timezone.utc)
    return latest, skipped, cursor < latest


async def _trigger(db, schedule, now):
    try:
        validate_cron(schedule.cron_expr)
        validate_timezone(schedule.timezone)
        hub = await db.get(CentralHub, schedule.central_hub_id)
        if not hub or hub.deleted_at:
            raise ValueError("Schedule hub is unavailable")
        target, action = await normalize_action(
            db, hub.workspace_id, schedule.target_entity_id, schedule.action_payload)
        schedule.target_entity_id, schedule.action_payload = target, action
    except (ValueError, ValidationError, EyotError):
        schedule.enabled, schedule.next_run_at = False, None
        schedule.last_error_code = "collaboration.definition_invalid"
        await emit("schedule.failed", actor_type="system", resource_type="brainstem_schedule",
                   resource_id=schedule.id, payload={"error_code": schedule.last_error_code}, session=db)
        return
    latest, skipped, capped = coalesce_due(schedule.cron_expr, schedule.next_run_at, now, schedule.timezone)
    active = await db.scalar(select(CollaborationRun).where(
        CollaborationRun.schedule_id == schedule.id, CollaborationRun.status.in_(ACTIVE_RUN_STATUSES),
        CollaborationRun.deleted_at.is_(None),
    ).with_for_update())
    if active:
        await refresh_run(db, active)
    if active and active.status in {"dispatched", "applied"}:
        schedule.skipped_count += skipped + 1
        active.skipped_count += skipped + 1
        active.skipped_count_capped = active.skipped_count_capped or capped
        await emit("schedule.skipped", actor_type="system", resource_type="brainstem_schedule",
                   resource_id=schedule.id, payload={"active_run_id": active.id, "skipped_count": skipped + 1,
                                                    "count_capped": capped}, session=db)
    else:
        if active and active.status == "due":
            skipped += 1
            await stop_run(db, active, "cancelled", "collaboration.superseded")
        schedule.skipped_count += skipped
        run = await new_run(
            db, workspace_id=hub.workspace_id, entity_id=target,
            source_membership_id=schedule.source_membership_id,
            request_key=f"schedule:{schedule.id}:{latest.isoformat()}", payload=action,
            due_at=latest, schedule_id=schedule.id, skipped_count=skipped, skipped_count_capped=capped,
        )
        await emit("schedule.fired", actor_type="system", resource_type="brainstem_schedule",
                   resource_id=schedule.id, payload={"run_id": run.id, "status": "due",
                                                    "due_at": latest.isoformat(), "skipped_count": skipped}, session=db)
    schedule.last_run_at = now
    schedule.next_run_at = compute_next_run_at(schedule.cron_expr, now, schedule.timezone)
    schedule.last_error_code = None


async def brainstem_tick(db=None) -> int:
    if db is None:
        async with get_session_factory()() as session:
            return await brainstem_tick(session)
    now = utcnow()
    due = list(await db.scalars(select(BrainstemSchedule).where(
        BrainstemSchedule.enabled.is_(True), BrainstemSchedule.next_run_at.is_not(None),
        BrainstemSchedule.next_run_at <= now, BrainstemSchedule.deleted_at.is_(None),
    ).order_by(BrainstemSchedule.next_run_at, BrainstemSchedule.id).limit(100).with_for_update(skip_locked=True)))
    for schedule in due:
        await _trigger(db, schedule, now)
    await advance_runs(db)
    await db.commit()
    return len(due)


async def brainstem_runner_loop():
    while True:
        try:
            await brainstem_tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Brainstem reconciliation will retry")
        await asyncio.sleep(BRAINSTEM_TICK_SECONDS)
