"""Identity-bound, runtime-neutral context, tools and execution receipts."""

import base64
import binascii
import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select, tuple_

from app.api.deps import DB
from app.api.v1.internal import InternalIdentity
from app.models.instance import Instance
from app.models.memory import Memory
from app.services.execution_store import conflict, lock_state, require_owner

router = APIRouter(prefix="/internal/runtime", tags=["internal"])


class RuntimeToolRequest(BaseModel):
    execution_id: UUID
    owner_epoch: int = Field(ge=1)
    operation_id: UUID
    name: Literal["hub_read", "hub_write", "topology_status", "report_event", "memory_read", "memory_append",
                  "collab_send"]
    arguments: dict = Field(default_factory=dict)


async def memory_page(db, entity_id: str, cursor: str | None = None) -> dict:
    stmt = select(Memory).where(Memory.entity_id == entity_id, Memory.deleted_at.is_(None))
    if cursor:
        try:
            stamp, row_id = json.loads(base64.urlsafe_b64decode(cursor))
            stmt = stmt.where(tuple_(Memory.created_at, Memory.id) < (datetime.fromisoformat(stamp), row_id))
        except (ValueError, TypeError, KeyError, binascii.Error) as exc:
            raise conflict("cursor_invalid", "Memory cursor is invalid") from exc
    rows = list(await db.scalars(stmt.order_by(Memory.created_at.desc(), Memory.id.desc()).limit(21)))
    items, total = [], 0
    for row in rows[:20]:
        size = len((row.content or "").encode())
        if items and total + size > 16384:
            break
        content = (row.content or "").encode()[:16384 - total].decode("utf-8", errors="ignore")
        items.append({"id": row.id, "kind": row.kind, "key": row.key, "content": content,
                      "source_instance_id": row.source_instance_id})
        total += size
    next_cursor = None
    if items and len(rows) > len(items):
        last = rows[len(items) - 1]
        next_cursor = base64.urlsafe_b64encode(json.dumps([last.created_at.isoformat(), last.id]).encode()).decode()
    return {"items": items, "next_cursor": next_cursor}


@router.get("/context")
async def runtime_context(db: DB, identity: InternalIdentity):
    instance = await db.get(Instance, identity.instance_id)
    return {"instance_id": identity.instance_id, "workspace_id": identity.workspace_id,
            "entity_id": instance.entity_id, "memory": await memory_page(db, instance.entity_id)}


@router.post("/tools")
async def runtime_tool(body: RuntimeToolRequest, db: DB, identity: InternalIdentity):
    from app.api.v1.internal import internal_hub_read, internal_topology
    from app.models.execution import InstanceExecution
    from app.schemas.internal import HubReadRequest, HubWriteRequest
    from app.services.runtime_reports import append_experience, save_report

    if body.name == "collab_send":
        from app.services.peer_messages import send_peer

        result = await send_peer(db, identity.instance_id, body.owner_epoch, str(body.execution_id),
                                 str(body.operation_id), body.arguments)
        await db.commit()
        return result

    if body.name == 'hub_write':
        from app.services.fornix_journal import refresh

        await refresh(db, identity.workspace_id, instance_id=identity.instance_id)
    state = await lock_state(db, identity.instance_id)
    require_owner(state, body.owner_epoch)
    run = await db.get(InstanceExecution, str(body.execution_id))
    if (not run or run.deleted_at or run.instance_id != identity.instance_id
            or run.owner_epoch != body.owner_epoch or run.status not in {"running", "finalizing"}):
        raise conflict("execution_unknown", "Tool call is outside the current execution")
    args = dict(body.arguments)
    # Scope is derived from the authenticated Instance, never model arguments.
    for key, expected in (("workspace_id", identity.workspace_id), ("instance_id", identity.instance_id)):
        if key in args and args.pop(key) != expected:
            raise conflict("scope_mismatch", "Tool scope differs from the authenticated Instance")
    instance = await db.get(Instance, identity.instance_id)
    if body.name == "memory_read":
        return await memory_page(db, instance.entity_id, args.get("cursor"))
    if body.name == "memory_append":
        memory = await append_experience(db, identity.instance_id, run.id, str(body.operation_id), args)
        await db.commit()
        return {"memory_id": memory.id}
    if body.name == "report_event":
        from app.core.events import emit

        await save_report(db, run, str(body.operation_id), args)
        event = await emit("harness.report_received", actor_type="instance", actor_id=identity.instance_id,
                           resource_type="instance", resource_id=identity.instance_id,
                           payload={"execution_id": run.id, "report": run.result["_report"]}, session=db)
        await db.commit()
        return {"report_id": str(body.operation_id), "event_id": event.id}
    if body.name == "hub_read":
        return await internal_hub_read(HubReadRequest(workspace_id=identity.workspace_id, **args), db, identity)
    if body.name == "hub_write":
        from app.services.fornix_operations import write_shared

        request = HubWriteRequest(workspace_id=identity.workspace_id, instance_id=identity.instance_id, **args)
        if request.scope != 'shared':
            raise conflict('operation_unsupported', 'Private work files belong to the executor filesystem')
        return await write_shared(db, request, instance, allow_update=True, operation_id=str(body.operation_id))
    if body.name == "topology_status":
        return await internal_topology(db=db, identity=identity, instance_id=identity.instance_id)
    raise conflict("operation_unsupported", "Tool is unsupported")
