"""Validate scoped schedule targets and normalize legacy Instance references."""

from pydantic import ValidationError
from sqlalchemy import select

from app.core.errors import EyotError
from app.models.entity import Entity
from app.models.instance import Instance
from app.models.workspace import Membership, Workspace
from app.schemas.collaboration import ScheduleAction


def invalid(code: str, message: str) -> EyotError:
    return EyotError(f"collaboration.{code}", f"errors.collaboration.{code}", message, status_code=422)


async def normalize_action(db, workspace_id: str, target_entity_id: str | None, value) -> tuple[str, dict]:
    try:
        action = value if isinstance(value, ScheduleAction) else ScheduleAction.model_validate(value)
    except ValidationError as exc:
        raise invalid("definition_invalid", "A valid task action is required") from exc
    workspace = await db.get(Workspace, workspace_id)
    candidates = {str(i) for i in (target_entity_id, action.entity_id) if i}
    if action.instance_id:
        instance = await db.get(Instance, str(action.instance_id))
        if not instance or instance.deleted_at or instance.workspace_id != workspace_id:
            raise invalid("target_invalid", "Target does not belong to this workspace")
        candidates.add(instance.entity_id)
    if len(candidates) != 1:
        raise invalid("target_invalid", "Exactly one consistent target Entity is required")
    entity = await db.get(Entity, candidates.pop())
    if (not workspace or workspace.deleted_at or not entity or entity.deleted_at or entity.is_cerebellum
            or entity.namespace_id != workspace.namespace_id):
        raise invalid("target_invalid", "Target does not belong to this workspace namespace")
    if not action.text.strip():
        raise invalid("action_invalid", "Task text cannot be blank")
    return entity.id, action.model_dump(mode="json", exclude={"instance_id", "entity_id"})


async def user_source(db, workspace_id: str, user_id: str) -> str | None:
    return await db.scalar(select(Membership.id).where(
        Membership.workspace_id == workspace_id, Membership.user_id == user_id,
        Membership.deleted_at.is_(None),
    ))
