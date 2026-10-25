"""SQL authorization predicates, applied before pagination and counts."""

from sqlalchemy import and_, false, or_, select

from app.core.errors import EyotError
from app.core.org_scope import resolve_current_org_id
from app.core.permissions import namespace_permission_ids, require_org_access
from app.core.resource_scope import load_resource_scope
from app.models.organization import Namespace
from app.models.workspace import Workspace


def valid_instance_ids():
    from app.models.entity import Entity
    from app.models.instance import Instance
    return (select(Instance.id).join(Workspace, Workspace.id == Instance.workspace_id)
            .join(Entity, Entity.id == Instance.entity_id)
            .where(Instance.deleted_at.is_(None), Entity.deleted_at.is_(None),
                   Workspace.deleted_at.is_(None), Entity.namespace_id == Workspace.namespace_id))


async def list_namespace_ids(db, user, header_org=None, *, namespace_id=None, workspace_id=None, permission=None):
    if workspace_id or namespace_id:
        scope = await load_resource_scope(
            db, "workspace" if workspace_id else "namespace", workspace_id or namespace_id
        )
        org_id = scope.organization_id
        if header_org and header_org != org_id:
            from app.core.errors import ForbiddenError

            raise ForbiddenError(
                "organization.mismatch", "errors.organization.mismatch", "Organization context mismatch"
            )
        await require_org_access(db, user.user_id, org_id)
    else:
        org_id = await resolve_current_org_id(db, user.user_id, header_org)
    if org_id is None:
        raise EyotError(
            "organization.context_required",
            "errors.organization.context_required",
            "Set X-Organization-Id to select an organization",
            status_code=400,
        )
    ids = select(Namespace.id).where(Namespace.org_id == org_id, Namespace.deleted_at.is_(None))
    if permission and not user.is_super_admin:
        ids = ids.where(Namespace.id.in_(namespace_permission_ids(user.user_id, permission)))
    return ids


async def list_workspace_ids(db, user, header_org=None, *, namespace_id=None, workspace_id=None):
    ns_ids = await list_namespace_ids(
        db, user, header_org, namespace_id=namespace_id, workspace_id=workspace_id, permission="can_view_workspace"
    )
    return select(Workspace.id).where(Workspace.namespace_id.in_(ns_ids), Workspace.deleted_at.is_(None))


def legacy_event_visibility(org_id, namespace_ids):
    """Resolve historical ownership with SQL, without rewriting audit rows."""
    from app.core.resource_scope import resource_models
    from app.models.central_hub import CentralHub, Vault
    from app.models.entity import Entity
    from app.models.event import Event
    from app.models.instance import Instance

    models = resource_models()
    workspaces = select(Workspace.id).where(Workspace.namespace_id.in_(namespace_ids))
    entities = select(Entity.id).where(Entity.namespace_id.in_(namespace_ids))
    hubs = select(CentralHub.id).where(CentralHub.workspace_id.in_(workspaces))
    vaults = select(Vault.id).where(Vault.workspace_id.in_(workspaces))
    instances = select(Instance.id).where(Instance.workspace_id.in_(workspaces))
    predicates = []
    for kind, model in models.items():
        if kind == "organization":
            ids = select(model.id).where(model.id == org_id)
        elif kind == "namespace":
            ids = select(model.id).where(model.org_id == org_id)
        elif kind == "workspace":
            ids = workspaces
        elif kind in {"memory", "memory_entry"}:
            ids = select(model.id).where(model.entity_id.in_(entities))
        elif kind == "deploy_record":
            ids = select(model.id).where(model.instance_id.in_(instances))
        elif kind == "vault_entry":
            ids = select(model.id).where(model.vault_id.in_(vaults))
        elif kind in {"kanban", "brainstem_schedule"}:
            ids = select(model.id).where(model.central_hub_id.in_(hubs))
        elif hasattr(model, "workspace_id"):
            conditions = [model.workspace_id.in_(workspaces)]
            if hasattr(model, "organization_id"):
                conditions.append(and_(model.workspace_id.is_(None), model.organization_id == org_id))
            ids = select(model.id).where(or_(*conditions))
        elif hasattr(model, "organization_id"):
            ids = select(model.id).where(model.organization_id == org_id)
        elif hasattr(model, "namespace_id"):
            ids = select(model.id).where(model.namespace_id.in_(namespace_ids))
        else:
            continue
        predicates.append(and_(Event.resource_type == kind, Event.resource_id.in_(ids)))
    return or_(*predicates) if predicates else false()
