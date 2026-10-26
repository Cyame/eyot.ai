"""System cerebellum identities are owned by workspace lifecycle hooks."""

from app.core.errors import ForbiddenError
from app.models.entity import Entity
from app.models.instance import Instance


def require_user_entity(entity: Entity) -> None:
    if entity.is_cerebellum:
        raise ForbiddenError(
            "entity.system_managed",
            "errors.entity.system_managed",
            "System cerebellum identities are managed through the hub",
        )


async def protect_reference(db, kind, identifier):
    entity_id = None
    if kind == "entity":
        entity_id = identifier
    elif kind == "instance":
        instance = await db.get(Instance, identifier)
        entity_id = instance.entity_id if instance else None
    elif kind == "membership":
        from app.models.workspace import Membership

        member = await db.get(Membership, identifier)
        if member and member.instance_id:
            await protect_reference(db, "instance", member.instance_id)
    elif kind == "passage":
        from app.models.workspace import Passage

        edge = await db.get(Passage, identifier)
        if edge:
            for member_id in (edge.from_membership_id, edge.to_membership_id):
                if member_id:
                    await protect_reference(db, "membership", member_id)
    if entity_id:
        entity = await db.get(Entity, entity_id)
        if entity:
            require_user_entity(entity)
