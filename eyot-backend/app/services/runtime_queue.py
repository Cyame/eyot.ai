"""One durable input path for all transports and all execution adapters."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import emit
from app.core.inject_queue import enqueue_inject
from app.models.composer_message import ComposerMessage
from app.models.entity import Entity
from app.models.execution import InstanceExecution
from app.models.inject_queue import InstanceInjectQueue
from app.models.instance import Instance
from app.models.workspace import Membership
from app.schemas.runtime import LEASE_SECONDS
from app.services.execution_store import (
    active_execution,
    conflict,
    create_execution,
    lock_state,
    require_owner,
    utcnow,
)


def input_hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def enqueue_user_input(db: AsyncSession, *, instance_id: str, workspace_id: str,
                             target_entity: str, text: str, cmd: str | None,
                             from_membership_id: str, request_key: str | None = None) -> str:
    state = await lock_state(db, instance_id)
    instance = await db.get(Instance, instance_id)
    sender = await db.get(Membership, from_membership_id)
    if (instance.workspace_id != workspace_id or sender is None or sender.deleted_at is not None
            or sender.workspace_id != workspace_id):
        raise conflict("input_scope_invalid", "Input identity does not belong to the workspace")
    body = {"text": text, "cmd": cmd, "target_entity": target_entity,
            "from_membership_id": from_membership_id}
    key = f"{from_membership_id}:{request_key}" if request_key else None
    if key and len(key) > 128:
        raise conflict("idempotency_key_invalid", "Idempotency key is too long")
    row = await enqueue_inject(
        db, instance_id=instance_id, kind="collab_inject",
        delivery_mode="soft_inject" if state.loop_status == "running" else "wake",
        payload=body, tldr=text[:200], turn_id=str(uuid4()),
        from_membership_id=from_membership_id, requires_response=True,
        request_key=key, request_hash=input_hash(body),
    )
    existing = await db.scalar(select(ComposerMessage.id).where(
        ComposerMessage.input_id == row.id, ComposerMessage.role == "user",
        ComposerMessage.deleted_at.is_(None),
    ))
    if not existing:
        from app.services.composer_transcript import append_composer_message

        message = await append_composer_message(
            db, workspace_id=workspace_id, role="user", content=text,
            target_entity=target_entity, instance_id=instance_id, turn_id=row.turn_id,
            status="queued", author_user_id=sender.user_id,
        )
        message.input_id = row.id
        message.execution_id = row.execution_id
        await db.flush()
    return row.turn_id


async def _fail_input(db: AsyncSession, row: InstanceInjectQueue, code: str) -> None:
    if row.status in {"acked", "failed", "expired"}:
        return
    row.status = "expired" if code == "runtime.input_expired" else "failed"
    row.error_message = code
    row.lease_until = None
    await emit("harness.inject_failed", actor_type="system", resource_type="instance",
               resource_id=row.instance_id, payload={"queue_id": row.id, "error_code": code}, session=db)
    messages = await db.scalars(select(ComposerMessage).where(
        ComposerMessage.input_id == row.id, ComposerMessage.deleted_at.is_(None),
    ))
    for message in messages:
        message.status = "failed"


async def claim_inputs(db: AsyncSession, instance_id: str, owner_epoch: int, *, limit: int = 20) -> list[dict]:
    state = await lock_state(db, instance_id)
    require_owner(state, owner_epoch)
    if not state.runtime_ready:
        return []
    now = utcnow()
    rows = list(await db.scalars(select(InstanceInjectQueue).where(
        InstanceInjectQueue.instance_id == instance_id,
        InstanceInjectQueue.deleted_at.is_(None),
        InstanceInjectQueue.status.in_(["pending", "delivered", "accepted"]),
    ).order_by(InstanceInjectQueue.input_sequence, InstanceInjectQueue.created_at, InstanceInjectQueue.id)))
    for row in rows:
        if row.expires_at <= now:
            await _fail_input(db, row, "runtime.input_expired")
    rows = [r for r in rows if r.status in {"pending", "delivered", "accepted"}]
    from app.core.passages import find_active_passage_between

    instance = await db.get(Instance, instance_id)
    target = await db.scalar(select(Membership).where(
        Membership.instance_id == instance_id, Membership.workspace_id == instance.workspace_id,
        Membership.deleted_at.is_(None),
    ))
    for row in rows:
        if row.from_membership_id:
            source = await db.get(Membership, row.from_membership_id, populate_existing=True)
            if (not source or source.deleted_at or source.workspace_id != instance.workspace_id or
                    target is None or not await find_active_passage_between(
                        db, instance.workspace_id, row.from_membership_id, target.id)):
                await _fail_input(db, row, "runtime.passage_revoked")
                continue
            from app.models.collaboration import CollaborationRun
            from app.services.collaboration_runs import _source_valid

            business = await db.scalar(select(CollaborationRun).where(CollaborationRun.input_id == row.id,
                                                                     CollaborationRun.deleted_at.is_(None)))
            if business and not await _source_valid(db, business, source):
                await _fail_input(db, row, "runtime.source_revoked")
    rows = [r for r in rows if r.status in {"pending", "delivered", "accepted"}]
    eligible = [r for r in rows if r.available_at <= now and (
        r.status == "pending" or not r.lease_until or r.lease_until <= now)]
    run = await active_execution(db, instance_id)
    from app.services.config_upgrades import consumer_gate
    gate = await consumer_gate(db, instance_id)
    if gate:
        # Drain only inputs already accepted into the old execution. New inputs
        # remain durable and retain the normal B expiry semantics.
        eligible = [r for r in eligible if r.execution_id == gate.execution_id and
                    gate.execution_id is not None and r.input_sequence <= gate.cutoff_sequence]
    can_start = next((r for r in eligible if r.kind not in {"gene_inject", "capability_inject"}
                      and r.delivery_mode != "notify" and (r.delivery_mode == "wake" or r.requires_response)), None)
    if not gate and not run and can_start and not state.breaker_reason and state.loop_status != "paused":
        run = await create_execution(db, instance_id, root_turn_id=can_start.turn_id)
        if can_start.independent:
            run.result = {**(run.result or {}), "_independent_input_id": can_start.id}
        from app.services.composer_transcript import append_composer_message

        instance = await db.get(Instance, instance_id)
        entity = await db.get(Entity, instance.entity_id)
        assistant = await append_composer_message(
            db, workspace_id=instance.workspace_id, role="assistant", content="",
            target_entity=entity.slug, instance_id=instance_id,
            turn_id=run.root_turn_id, status="queued",
        )
        assistant.execution_id = run.id
    outgoing = []
    for row in eligible:
        if len(outgoing) >= limit:
            break
        if row.kind in {"gene_inject", "capability_inject"}:
            await _fail_input(db, row, "runtime.operation_unsupported")
            continue
        is_notify = row.delivery_mode == "notify"
        if not is_notify and run:
            independent_id = (run.result or {}).get("_independent_input_id")
            if (independent_id and row.id != independent_id) or (row.independent and row.id != independent_id):
                continue
        if not is_notify and (not run or run.status in {"paused", "recovering", "finalizing"}
                              or state.loop_status == "paused" or state.breaker_reason):
            continue
        if row.attempts >= 5:
            await _fail_input(db, row, "runtime.delivery_exhausted")
            continue
        if row.input_sequence == 0:
            state.input_sequence += 1
            row.input_sequence = state.input_sequence
        if not is_notify:
            row.execution_id = run.id
            for message in await db.scalars(select(ComposerMessage).where(
                ComposerMessage.input_id == row.id, ComposerMessage.deleted_at.is_(None),
            )):
                message.execution_id = run.id
        row.status = "delivered"
        row.attempts += 1
        row.lease_owner = state.owner_id
        row.lease_epoch = state.owner_epoch
        row.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        outgoing.append({
            "input_id": row.id, "input_sequence": row.input_sequence,
            "execution_id": row.execution_id, "turn_id": row.turn_id,
            "root_turn_id": run.root_turn_id if run and not is_notify else None,
            "owner_epoch": owner_epoch, "kind": row.kind,
            "delivery_mode": "notify" if is_notify else (
                "wake" if run.status == "queued" else "soft_inject"),
            "requested_mode": row.delivery_mode, "payload": row.payload,
            "expires_at": row.expires_at.isoformat(),
        })
    await db.flush()
    return outgoing


async def input_receipt(db: AsyncSession, instance_id: str, owner_epoch: int,
                        input_id: str, status: str, *, error_code: str | None = None) -> InstanceInjectQueue:
    state = await lock_state(db, instance_id)
    require_owner(state, owner_epoch)
    row = await db.scalar(select(InstanceInjectQueue).where(
        InstanceInjectQueue.id == input_id, InstanceInjectQueue.instance_id == instance_id,
        InstanceInjectQueue.deleted_at.is_(None),
    ))
    if row is None:
        raise conflict("input_unknown", "Input does not belong to this Instance")
    if row.status == "acked":
        return row
    if (row.status not in {"delivered", "accepted"} or row.lease_epoch != owner_epoch
            or row.lease_owner != state.owner_id or not row.lease_until or row.lease_until <= utcnow()):
        raise conflict("input_lease_stale", "Input lease is not current")
    if status == "accepted":
        row.status = "accepted"
        row.lease_until = utcnow() + timedelta(seconds=LEASE_SECONDS)
    elif status in {"applied", "recorded"}:
        if (row.delivery_mode == "notify") != (status == "recorded"):
            raise conflict("receipt_invalid", "Notification recording and context application differ")
        row.status = "acked"
        row.acked_at = utcnow()
        row.lease_until = None
        if status == "applied":
            run = await db.get(InstanceExecution, row.execution_id)
            run.applied_input_sequence = max(run.applied_input_sequence, row.input_sequence)
            await emit("harness.inject_applied", actor_type="instance", actor_id=instance_id,
                       resource_type="instance", resource_id=instance_id,
                       payload={"queue_id": row.id, "execution_id": row.execution_id}, session=db)
    elif status == "failed":
        await _fail_input(db, row, error_code or "runtime.input_failed")
    else:
        raise conflict("receipt_invalid", "Unknown input receipt")
    for message in await db.scalars(select(ComposerMessage).where(
        ComposerMessage.input_id == row.id, ComposerMessage.role == "user", ComposerMessage.deleted_at.is_(None),
    )):
        message.status = status
    await db.flush()
    return row


async def renew_input_leases(db: AsyncSession, instance_id: str, owner_epoch: int) -> None:
    now = utcnow()
    for row in await db.scalars(select(InstanceInjectQueue).where(
        InstanceInjectQueue.instance_id == instance_id, InstanceInjectQueue.lease_epoch == owner_epoch,
        InstanceInjectQueue.status == "accepted", InstanceInjectQueue.expires_at > now,
        InstanceInjectQueue.deleted_at.is_(None),
    )):
        row.lease_until = now + timedelta(seconds=LEASE_SECONDS)


async def sweep_inputs(db: AsyncSession) -> None:
    now = utcnow()
    rows = list(await db.scalars(select(InstanceInjectQueue).where(
        InstanceInjectQueue.status.in_(["pending", "delivered", "accepted"]),
        InstanceInjectQueue.deleted_at.is_(None),
        or_(InstanceInjectQueue.expires_at <= now, InstanceInjectQueue.lease_until <= now),
    ).order_by(InstanceInjectQueue.instance_id, InstanceInjectQueue.input_sequence)))
    for row in rows:
        await lock_state(db, row.instance_id)
        await db.refresh(row)
        if row.expires_at <= now:
            await _fail_input(db, row, "runtime.input_expired")
        elif row.status in {"delivered", "accepted"} and row.lease_until and row.lease_until <= now:
            row.status = "pending"
            row.available_at = now + timedelta(seconds=min(30, 2 ** max(0, row.attempts - 1)))
            row.lease_until = None
