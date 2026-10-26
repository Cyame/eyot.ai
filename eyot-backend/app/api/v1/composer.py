"""Composer streaming + mention candidates + transcript history."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import DB, CurrentUserDep
from app.core.composer_turns import get_turn
from app.core.errors import NotFoundError
from app.core.openapi import add_error_responses
from app.core.passages import neighbor_membership_ids
from app.models.entity import Entity
from app.models.instance import Instance
from app.models.workspace import Membership, Workspace
from app.services.composer_transcript import (
    enrich_composer_message_items,
    list_composer_messages,
)

router = APIRouter(tags=["Composer"])
add_error_responses(router)


@router.get("/workspaces/{workspace_id}/mention-candidates")
async def list_mention_candidates(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
) -> dict:
    """Passage-neighbor Lost Ones for Composer ``@`` autocomplete.

    Neighbors are duplex: an active Passage in either orientation counts.
    Typing ``@`` a non-neighbor is still parsed; delivery then routes through
    ``message_router._route_to_cerebellum`` — notify-only (persists the
    utterance + template reply, emits ``messaging.delivery_blocked``), never
    proxied to the Lost One Host.
    """
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None or workspace.deleted_at is not None:
        raise NotFoundError(
            "workspace.not_found",
            "errors.workspace.not_found",
            f"Workspace '{workspace_id}' not found",
        )

    sender = (
        await db.execute(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == current_user.user_id,
                Membership.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if sender is None:
        return {"items": [], "total": 0}

    to_ids = await neighbor_membership_ids(db, workspace_id, sender.id)
    if not to_ids:
        return {"items": [], "total": 0}

    mems = (
        await db.execute(
            select(Membership).where(
                Membership.id.in_(to_ids),
                Membership.instance_id.is_not(None),
                Membership.deleted_at.is_(None),
            )
        )
    ).scalars().all()

    items: list[dict] = []
    for mem in mems:
        inst = await db.get(Instance, mem.instance_id)
        if inst is None or inst.deleted_at is not None:
            continue
        entity = await db.get(Entity, inst.entity_id)
        if entity is None or entity.deleted_at is not None:
            continue
        items.append(
            {
                "entity_id": entity.id,
                "slug": entity.slug,
                "name": entity.display_name or entity.name,
                "preset_slug": entity.preset_slug,
                "instance_id": inst.id,
                "membership_id": mem.id,
                "instance_status": inst.status,
                "connected": True,
                "mentionable": inst.status == "running",
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/workspaces/{workspace_id}/composer/messages")
async def list_composer_transcript(
    workspace_id: str,
    db: DB,
    current_user: CurrentUserDep,
    limit: int = Query(200, ge=1, le=500),
    instance_id: str | None = Query(
        None,
        description="When set, only messages for this Instance (Lost One scope).",
    ),
    role: str | None = Query(
        None,
        description="Filter by role: user | assistant | system",
    ),
    target_entity: str | None = Query(
        None,
        description="Legacy: filter by target_entity slug (any role)",
    ),
    author_username: str | None = Query(
        None,
        description="Legacy: filter by speaker username (user messages)",
    ),
    speaker: str | None = Query(
        None,
        description="Speaker party: user:<username> | entity:<slug> | system",
    ),
    recipient: str | None = Query(
        None,
        description="Recipient party: user:<username> | entity:<slug>",
    ),
    before: str | None = Query(None),
) -> dict:
    """Server-persisted Composer transcript (inbound + outbound).

    Composer UI omits ``instance_id`` for the global workspace view.
    Instance Host / Lost One scoped readers should pass ``instance_id``.
    Speaker/recipient filters are applied in the DB query (not client-only).
    """
    _ = current_user
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None or workspace.deleted_at is not None:
        raise NotFoundError(
            "workspace.not_found",
            "errors.workspace.not_found",
            f"Workspace '{workspace_id}' not found",
        )
    rows = await list_composer_messages(
        db,
        workspace_id,
        limit=limit + 1,
        before=before,
        instance_id=instance_id,
        role=role,
        target_entity=target_entity,
        author_username=author_username,
        speaker=speaker,
        recipient=recipient,
    )
    from app.services.composer_transcript import message_cursor

    more = len(rows) > limit
    rows = rows[-limit:]
    items = await enrich_composer_message_items(db, rows)
    return {"items": items, "total": len(items), "next_cursor": message_cursor(rows[0]) if more else None}


@router.get("/workspaces/{workspace_id}/composer/stream")
async def composer_stream(
    workspace_id: str,
    request: Request,
    turn_id: str = Query(...),
    db: DB = None,
    current_user: CurrentUserDep = None,
):
    """SSE token stream for one Composer turn (Tunnel-shaped frames)."""
    from app.core.config import settings

    if settings.EYOT_RUNTIME_V2_ENABLED:
        from app.models.execution import InstanceExecution
        from app.services.runtime_stream import durable_stream, parse_cursor, read_events, stream_input

        item = await stream_input(db, workspace_id, turn_id)
        cursor_run, sequence = parse_cursor(request.headers.get("Last-Event-ID"))
        if item.execution_id:
            run = await db.get(InstanceExecution, item.execution_id)
            if cursor_run and cursor_run != run.id:
                from app.services.execution_store import conflict

                raise conflict("cursor_invalid", "Cursor belongs to another execution")
            await read_events(db, run, sequence)
        elif cursor_run:
            from app.services.execution_store import conflict

            raise conflict("cursor_invalid", "Unbound input cannot have an execution cursor")
        await db.rollback()
        return StreamingResponse(durable_stream(workspace_id, turn_id, request, current_user.user_id,
                                                cursor_run, sequence, current_user.token),
                                 media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    state = get_turn(turn_id)
    if state is None or state.workspace_id != workspace_id:
        raise NotFoundError(
            "composer.turn_not_found",
            "errors.composer.turn_not_found",
            f"Turn '{turn_id}' not found",
        )

    async def event_gen():
        from app.core.stream_authorization import stream_access_allowed

        async def allowed():
            return await stream_access_allowed(
                current_user.user_id, workspace_id, request.headers.get("X-Organization-Id")
            )

        terminal_seen = False
        for frame in list(state.history):
            if not await allowed():
                return
            event_name = str(frame.get("type", "message")).replace(".", "_")
            yield f"event: {event_name}\ndata: {json.dumps(frame)}\n\n"
            if frame.get("type") in ("chat.response.done", "chat.response.error"):
                terminal_seen = True
        if terminal_seen:
            return

        yield (
            "event: status\n"
            f"data: {json.dumps({'type': 'composer.turn.status', 'status': state.status, 'turn_id': turn_id})}\n\n"
        )
        while True:
            try:
                frame = await asyncio.wait_for(state.queue.get(), timeout=30.0)
            except TimeoutError:
                if not await allowed():
                    return
                yield f"event: ping\ndata: {json.dumps({'type': 'ping'})}\n\n"
                if state.status in ("completed", "failed"):
                    break
                continue
            if frame is None:
                break
            if not await allowed():
                return
            event_name = str(frame.get("type", "message")).replace(".", "_")
            yield f"event: {event_name}\ndata: {json.dumps(frame)}\n\n"
            if frame.get("type") in (
                "chat.response.done",
                "chat.response.error",
            ):
                break

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
