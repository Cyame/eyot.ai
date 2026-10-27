"""Meeting participants use the same durable business and runtime queues."""

from sqlalchemy import select

from app.core.events import emit
from app.models.instance import Instance
from app.models.loop_state import InstanceLoopState
from app.models.workspace import Membership
from app.services.collaboration_runs import dispatch_run, lock_targets, new_run
from app.services.schedule_definitions import user_source


async def wake_meeting_participants(db, meeting, participants, *, actor_user_id=None):
    source_id = await user_source(db, meeting.workspace_id, actor_user_id or meeting.created_by_user_id)
    targets = list(await db.scalars(select(Instance.entity_id).join(
        Membership, Membership.instance_id == Instance.id,
    ).where(Membership.id.in_([p.membership_id for p in participants]),
            Membership.deleted_at.is_(None), Instance.deleted_at.is_(None),
            Instance.workspace_id == meeting.workspace_id)))
    await lock_targets(db, [(meeting.workspace_id, entity_id) for entity_id in targets])
    for participant in participants:
        membership = await db.get(Membership, participant.membership_id)
        instance = await db.get(Instance, membership.instance_id) if membership and membership.instance_id else None
        if membership and membership.user_id:
            await emit("meeting.participant_no_instance", actor_type="system", resource_type="meeting",
                       resource_id=meeting.id, payload={"membership_id": participant.membership_id,
                                                       "reason": "human_participant"}, session=db)
            continue
        state = await db.scalar(select(InstanceLoopState).where(
            InstanceLoopState.instance_id == instance.id, InstanceLoopState.deleted_at.is_(None),
        )) if instance else None
        payload = {"text": f"Meeting: {meeting.title}\nAgenda: {meeting.agenda or ''}",
                   "tldr": meeting.title[:200], "meeting_id": meeting.id, "title": meeting.title,
                   "agenda": meeting.agenda, "delivery_mode": "soft_inject" if state and
                   state.loop_status == "running" else "wake"}
        run = await new_run(
            db, workspace_id=meeting.workspace_id, entity_id=instance.entity_id if instance else None,
            source_membership_id=source_id, request_key=f"meeting:{meeting.id}:{participant.id}",
            payload=payload, meeting_participant_id=participant.id, independent=False,
        )
        await dispatch_run(db, run)
        if run.status in {"blocked", "failed"}:
            await emit("meeting.participant_wake_failed", actor_type="system", resource_type="meeting",
                       resource_id=meeting.id, payload={"instance_id": run.instance_id,
                                                       "membership_id": participant.membership_id,
                                                       "run_id": run.id, "error_code": run.error_code}, session=db)
