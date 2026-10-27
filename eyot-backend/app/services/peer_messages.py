"""Execution-bound peer delivery through Passage and the existing queue."""

from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select

from app.core.errors import EyotError
from app.core.events import emit
from app.core.inject_queue import enqueue_inject
from app.core.passages import find_active_passage_between
from app.models.entity import Entity
from app.models.execution import InstanceExecution
from app.models.instance import Instance
from app.models.workspace import Membership, Workspace
from app.schemas.collaboration import PeerMessage
from app.services.execution_store import conflict, lock_state, require_owner
from app.services.runtime_queue import input_hash


async def send_peer(db, sender_id, owner_epoch, execution_id, operation_id, arguments):
    try:
        action = PeerMessage.model_validate(arguments)
    except ValidationError as exc:
        raise EyotError("collaboration.action_invalid", "errors.collaboration.action_invalid",
                        "Invalid collaboration action fields", status_code=422) from exc
    sender = await db.get(Instance, sender_id)
    workspace = await db.get(Workspace, sender.workspace_id) if sender and not sender.deleted_at else None
    if not workspace or workspace.deleted_at:
        raise conflict("scope_mismatch", "Sender workspace is unavailable")
    target = await db.scalar(select(Instance).join(Entity, Entity.id == Instance.entity_id).where(
        Instance.workspace_id == workspace.id, Instance.deleted_at.is_(None),
        Entity.namespace_id == workspace.namespace_id, Entity.slug == action.target_entity,
        Entity.deleted_at.is_(None), Entity.is_cerebellum.is_(False),
    ))
    if not target or target.id == sender.id:
        raise conflict("target_invalid", "Target must be another active peer in this workspace")
    # Lock both peers in one order before validating the sender's execution.
    # Simultaneous A→B and B→A tools must not deadlock on their own Instance.
    list(await db.scalars(select(Instance).where(Instance.id.in_([sender.id, target.id]))
                          .order_by(Instance.id).with_for_update()))
    state = await lock_state(db, sender.id)
    require_owner(state, owner_epoch)
    execution = await db.get(InstanceExecution, execution_id, populate_existing=True)
    if (not execution or execution.deleted_at or execution.instance_id != sender.id or
            execution.owner_epoch != owner_epoch or execution.status not in {"running", "finalizing"}):
        raise conflict("execution_unknown", "Peer send requires the sender's current execution")
    seats = list(await db.scalars(select(Membership).where(
        Membership.instance_id.in_([sender.id, target.id]), Membership.workspace_id == workspace.id,
        Membership.deleted_at.is_(None))))
    by_instance = {s.instance_id: s for s in seats}
    source, destination = by_instance.get(sender.id), by_instance.get(target.id)
    if not source or not destination or not await find_active_passage_between(
        db, workspace.id, source.id, destination.id,
    ):
        raise conflict("passage_missing", "Peer delivery requires an active Passage")
    payload = {**action.model_dump(mode="json", exclude={"target_entity"}), "source_execution_id": execution_id}
    item = await enqueue_inject(
        db, instance_id=target.id, kind="collab_inject", delivery_mode=action.delivery_mode, payload=payload,
        tldr=action.tldr or action.text[:200], from_membership_id=source.id,
        requires_response=action.delivery_mode != "notify", turn_id=str(uuid4()),
        request_key=f"peer:{sender.id}:{operation_id}", request_hash=input_hash(payload),
    )
    await emit("messaging.agent_delivery", actor_type="instance", actor_id=sender.id,
               resource_type="instance", resource_id=sender.id,
               payload={"target_instance_id": target.id, "input_id": item.id,
                        "source_execution_id": execution_id, "delivery_mode": action.delivery_mode}, session=db)
    return {"input_id": item.id, "execution_id": item.execution_id, "status": item.status,
            "delivery_mode": item.delivery_mode, "target_entity": action.target_entity}
