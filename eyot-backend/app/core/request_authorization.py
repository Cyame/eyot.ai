"""Deny-by-default resource authorization for every authenticated API route.

The checked-in manifest is the reviewable endpoint matrix. List SQL filters
remain in the route layer; this gate validates context, primary resources,
references, and the requested action before any business side effects.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import EyotError, ForbiddenError
from app.core.org_scope import resolve_current_org_id
from app.core.permissions import require_org_access, require_permission, require_super_admin
from app.core.resource_scope import ResourceScope, load_resource_scope
from app.schemas.auth import CurrentUser


@lru_cache
def route_policies() -> dict:
    return json.loads(Path(__file__).with_name("route_permissions.json").read_text())


def endpoint_key(endpoint) -> str:
    return f"{endpoint.__module__.rsplit('.', 1)[-1]}.{endpoint.__name__}"


REFERENCE_KINDS = {
    "run_id": "collaboration_run",
    "target_entity_id": "entity",
    "upgrade_id": "config_upgrade",
    "organization_id": "organization",
    "org_id": "organization",
    "namespace_id": "namespace",
    "workspace_id": "workspace",
    "entity_id": "entity",
    "assignee_entity_id": "entity",
    "instance_id": "instance",
    "source_instance_id": "instance",
    "from_instance_id": "instance",
    "membership_id": "membership",
    "from_membership_id": "membership",
    "to_membership_id": "membership",
    "passage_id": "passage",
    "record_id": "deploy_record",
    "file_id": "fornix_file",
    "kanban_id": "kanban",
    "schedule_id": "brainstem_schedule",
    "meeting_id": "meeting",
    "provider_id": "organization_provider",
    "system_hub_provider_id": "organization_provider",
    "cerebellum_default_provider_id": "organization_provider",
    "dimension_id": "knowledge_dimension",
    "preset_id": "base_class",
    "base_class_id": "base_class",
    "capability_id": "capability_market",
    "ai_gene_id": "ai_gene",
}


async def authorize_request(request: Request, db: AsyncSession, user: CurrentUser) -> ResourceScope | None:
    endpoint = request.scope.get("endpoint")
    if endpoint is None:
        return None  # direct authentication primitive calls have no business route
    key = endpoint_key(endpoint)
    policy = route_policies().get(key)
    if policy is None:
        raise ForbiddenError("auth.route_unclassified", "errors.auth.route_unclassified", "Endpoint policy missing")
    audience = policy["audience"]
    if audience == "authenticated":
        return None
    if audience == "platform":
        require_super_admin(user)
        return None
    if audience == "instance":
        raise ForbiddenError("auth.identity_required", "errors.auth.identity_required", "Instance identity required")

    module = key.split(".", 1)[0]
    body = {}
    if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
        try:
            raw = await request.json()
            if isinstance(raw, dict):
                body = raw
        except (ValueError, UnicodeError):
            pass  # Pydantic will return the standard validation error
    header_org = request.headers.get("X-Organization-Id")
    if module == "knowledge" and request.method == "POST" and "scope" in body:
        from app.core.org_scope import validate_scope_fks
        inferred_org = await resolve_current_org_id(db, user.user_id, header_org)
        if "organization_id" in body and body["organization_id"] is None:
            inferred_org = None
        validate_scope_fks(body["scope"], body.get("organization_id"), body.get("namespace_id"),
                           workspace_id=body.get("workspace_id"), current_org_id=inferred_org)
    params = dict(request.path_params)
    scopes: list[tuple[ResourceScope, str]] = []
    references: list[tuple[str, str]] = []

    async def add(kind: str, identifier) -> None:
        if isinstance(identifier, str) and identifier:
            scope = await load_resource_scope(db, kind, identifier)
            if scope.organization_id:
                await require_org_access(db, user.user_id, scope.organization_id)
            if header_org and scope.organization_id and scope.organization_id != header_org:
                raise ForbiddenError(
                    "organization.mismatch", "errors.organization.mismatch", "Organization context mismatch"
                )
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                from app.core.system_identity import protect_reference

                await protect_reference(db, kind, identifier)
            scopes.append((scope, kind))
            references.append((kind, identifier))

    special_ids = {
        "gene_id": "ai_gene" if module == "ai_genes" else None,
        "entry_id": "vault_entry"
        if module == "central_hubs"
        else "capability_market"
        if module == "capability_market"
        else "knowledge_entry",
        "contract_id": "namespace_contract" if module == "namespace_contracts" else "organization_contract",
    }
    path_scopes = []
    for field, identifier in params.items():
        kind = special_ids.get(field, REFERENCE_KINDS.get(field))
        if kind:
            if field == "org_id" and identifier == "default":
                from app.models.organization import Organization

                identifier = await db.scalar(
                    select(Organization.id).where(
                        Organization.slug == "default",
                        Organization.deleted_at.is_(None),
                    )
                )
            await add(kind, identifier)
            if scopes:
                path_scopes.append(scopes[-1][0])

    # Slug detail routes must resolve visibility too; a global slug lookup is
    # never sufficient authorization for a tenant-owned catalog resource.
    if "slug" in params and module in {"base_classes", "ai_genes"}:
        from app.core.resource_scope import resource_models

        kind = "base_class" if module == "base_classes" else "ai_gene"
        model = resource_models()[kind]
        row_id = await db.scalar(select(model.id).where(model.slug == params["slug"], model.deleted_at.is_(None)))
        if row_id:
            await add(kind, row_id)

    for mapping in (dict(request.query_params), body):
        for field, kind in REFERENCE_KINDS.items():
            if field not in params:
                await add(kind, mapping.get(field))
        for field, kind in {
            "instance_ids": "instance",
            "base_class_ids": "base_class",
            "capability_ids": "capability_market",
            "gene_ids": "ai_gene",
            "participant_membership_ids": "membership",
        }.items():
            if field == "gene_ids" and module == "namespace_contracts":
                continue  # Contract genes are global UserGene atoms, not AiGene resources.
            if isinstance(mapping.get(field), list):
                for identifier in mapping[field]:
                    await add(kind, identifier)
    if key == "learning.combine_capabilities" and any(s.system and kind == "base_class" for s, kind in scopes):
        raise ForbiddenError("scope.system_readonly", "errors.scope.system_readonly", "System resource is read-only")
    if key in {"entities.create_entity", "workspaces.create_workspace"} and not body.get("namespace_id"):
        from app.core.tenant import get_default_namespace

        ctx = await resolve_current_org_id(db, user.user_id, header_org)
        if ctx is None:
            raise EyotError(
                "organization.context_required",
                "errors.organization.context_required",
                "Select an organization",
                status_code=400,
            )
        ns = await get_default_namespace(db, organization_id=ctx)
        await add("namespace", ns.id)
    if module == "entities" and isinstance(body.get("preset_slug"), str):
        from app.core.preset_aliases import candidate_slugs
        from app.models.base_class import BaseClass

        preset_id = await db.scalar(
            select(BaseClass.id).where(
                BaseClass.slug.in_(candidate_slugs(body["preset_slug"])),
                BaseClass.deleted_at.is_(None),
            )
        )
        if preset_id:
            await add("base_class", preset_id)
    # Scheduled actions and meeting participants are executable references.
    payload = body.get("action_payload")
    if isinstance(payload, dict):
        for field in ("instance_id", "entity_id", "workspace_id"):
            await add(REFERENCE_KINDS[field], payload.get(field))
    for participant in body.get("participants", []) if isinstance(body.get("participants"), list) else []:
        if isinstance(participant, dict):
            await add("membership", participant.get("membership_id"))

    primary = next((s for s, _ in scopes if not s.system), None)
    if primary is None:
        # Legacy /organizations/default paths have no org path parameter.
        if module == "organizations" and "/default" in request.url.path:
            from app.models.organization import Organization

            org_id = await db.scalar(
                select(Organization.id).where(
                    Organization.slug == "default",
                    Organization.deleted_at.is_(None),
                )
            )
            if org_id:
                await add("organization", org_id)
                primary = scopes[-1][0]
        if primary is None:
            org_id = await resolve_current_org_id(db, user.user_id, header_org)
            if org_id:
                primary = ResourceScope(organization_id=org_id)
            elif audience != "catalog" and not (scopes and all(s.system for s, _ in scopes)):
                raise EyotError(
                    "organization.context_required",
                    "errors.organization.context_required",
                    "Set X-Organization-Id to select an organization",
                    status_code=400,
                )

    if primary and request.method in {"POST", "PATCH", "PUT", "DELETE"} and primary.organization_id:
        from app.services.lifecycle import mutation_mutex

        await mutation_mutex(db, primary.organization_id)
        # A delete may have committed while this request was waiting. Recheck
        # real rows and permissions, rather than retaining the pre-lock cache.
        await db.flush()
        db.expire_all()
        await load_resource_scope(db, "organization", primary.organization_id)
        original_references = references.copy()
        references.clear()
        scopes.clear()
        for kind, identifier in original_references:
            await add(kind, identifier)

    if primary:
        for scope, _ in scopes:
            if key == "instances.batch_restart_instances" or module == "organizations":
                if scope.organization_id and scope.organization_id != primary.organization_id:
                    raise ForbiddenError(
                        "organization.mismatch", "errors.organization.mismatch", "Organization mismatch"
                    )
            else:
                primary.require_compatible(scope)
        await require_org_access(db, user.user_id, primary.organization_id)
        if key == "messaging.create_membership" and isinstance(body.get("user_id"), str):
            await require_org_access(db, body["user_id"], primary.organization_id)
        if request.method == "GET":
            for scope, kind in scopes:
                if scope.workspace_id and kind in {"knowledge_entry", "knowledge_dimension"}:
                    await require_permission(db, user.user_id, "can_view_workspace", workspace_id=scope.workspace_id)
    if primary and not primary.namespace_id and key in {"entities.create_entity", "workspaces.create_workspace"}:
        from app.core.tenant import get_default_namespace

        ns = await get_default_namespace(db, organization_id=primary.organization_id)
        primary = ResourceScope(primary.organization_id, ns.id)
    write = request.method != "GET"
    if write and module != "clone":
        # Reading a system reference is allowed; mutating a system primary is
        # not. Association endpoints additionally mutate their target.
        system_write = bool(path_scopes and path_scopes[0].system)
        if module == "base_classes" and "provider_default" in key:
            system_write = False  # binding belongs to the org, not the system preset
        if module == "ai_genes" and "base_class" in key:
            system_write = any(s.system and kind == "base_class" for s, kind in scopes)
        if body.get("scope") == "system":
            raise ForbiddenError(
                "scope.system_create_forbidden", "errors.scope.system_create_forbidden", "System scope is preset-only"
            )
        if system_write:
            raise ForbiddenError(
                "scope.system_readonly", "errors.scope.system_readonly", "System resource is read-only"
            )
    permission = policy["permission"]
    if key == "clone.clone_base_class_route" and path_scopes and path_scopes[0].system:
        permission = "can_manage_organization"
    if permission and primary:
        await require_permission(
            db,
            user.user_id,
            permission,
            organization_id=primary.organization_id,
            namespace_id=primary.namespace_id,
            workspace_id=primary.workspace_id,
        )
        if key == "instances.batch_restart_instances":
            for scope, _ in scopes:
                await require_permission(db, user.user_id, permission, workspace_id=scope.workspace_id)
    request.state.resource_scope = primary
    return primary
