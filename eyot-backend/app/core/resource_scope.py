"""Resolve ownership from database resources, never from caller assertions."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.core.permissions import _resolve_org_ns


@dataclass(frozen=True)
class ResourceScope:
    organization_id: str | None = None
    namespace_id: str | None = None
    workspace_id: str | None = None
    system: bool = False

    def require_compatible(self, other: ResourceScope) -> None:
        if self.system or other.system:
            return
        for key in ("organization_id", "namespace_id", "workspace_id"):
            left, right = getattr(self, key), getattr(other, key)
            if left is not None and right is not None and left != right:
                raise ForbiddenError(
                    "resource.scope_mismatch", "errors.resource.scope_mismatch", "Resource scopes differ"
                )


def resource_models():
    from app.models.ai_gene import AiGene
    from app.models.base_class import BaseClass
    from app.models.capability_market import CapabilityMarketEntry
    from app.models.central_hub import BrainstemSchedule, CentralHub, FornixFile, FrontalLobeKanban, Vault, VaultEntry
    from app.models.collaboration import CollaborationRun
    from app.models.config_upgrade import ConfigUpgrade
    from app.models.deploy_record import DeployRecord
    from app.models.entity import Entity
    from app.models.instance import Instance
    from app.models.knowledge import KnowledgeDimension, KnowledgeEntry
    from app.models.meeting import Meeting
    from app.models.memory import Memory
    from app.models.namespace_contract import NamespaceContract
    from app.models.organization import Namespace, Organization
    from app.models.organization_contract import OrganizationContract
    from app.models.organization_provider import OrganizationProvider
    from app.models.workspace import Membership, Passage, Workspace

    return {
        "collaboration_run": CollaborationRun,
        "config_upgrade": ConfigUpgrade,
        "organization": Organization,
        "namespace": Namespace,
        "workspace": Workspace,
        "entity": Entity,
        "instance": Instance,
        "membership": Membership,
        "passage": Passage,
        "base_class": BaseClass,
        "ai_gene": AiGene,
        "capability_market": CapabilityMarketEntry,
        "knowledge_entry": KnowledgeEntry,
        "knowledge_dimension": KnowledgeDimension,
        "organization_provider": OrganizationProvider,
        "organization_contract": OrganizationContract,
        "namespace_contract": NamespaceContract,
        "central_hub": CentralHub,
        "fornix_file": FornixFile,
        "vault": Vault,
        "vault_entry": VaultEntry,
        "kanban": FrontalLobeKanban,
        "brainstem_schedule": BrainstemSchedule,
        "meeting": Meeting,
        "memory": Memory,
        "memory_entry": Memory,
        "deploy_record": DeployRecord,
    }


async def load_resource_scope(
    db: AsyncSession,
    kind: str,
    resource_id: str,
    *,
    include_deleted: bool = False,
) -> ResourceScope:
    model = resource_models()[kind]
    row = await db.get(model, resource_id)
    if row is None or (not include_deleted and row.deleted_at is not None):
        raise NotFoundError(f"{kind}.not_found", f"errors.{kind}.not_found", "Resource not found")
    if kind == "organization":
        return ResourceScope(organization_id=row.id)
    if kind == "namespace":
        if include_deleted:
            return ResourceScope(row.org_id, row.id)
        org_id, ns_id = await _resolve_org_ns(db, organization_id=None, namespace_id=row.id, workspace_id=None)
        return ResourceScope(org_id, ns_id)
    if kind == "workspace":
        if include_deleted:
            parent = await load_resource_scope(db, "namespace", row.namespace_id, include_deleted=True)
            return ResourceScope(parent.organization_id, row.namespace_id, row.id)
        org_id, ns_id = await _resolve_org_ns(db, organization_id=None, namespace_id=None, workspace_id=row.id)
        return ResourceScope(org_id, ns_id, row.id)
    if kind == "vault_entry":
        return await load_resource_scope(db, "vault", row.vault_id, include_deleted=include_deleted)
    if kind in {"kanban", "brainstem_schedule"}:
        return await load_resource_scope(db, "central_hub", row.central_hub_id, include_deleted=include_deleted)
    if kind == "deploy_record":
        return await load_resource_scope(db, "instance", row.instance_id, include_deleted=include_deleted)
    if kind in {"memory", "memory_entry", "config_upgrade"}:
        return await load_resource_scope(db, "entity", row.entity_id, include_deleted=include_deleted)
    if kind == "instance" and not include_deleted:
        habitat = await load_resource_scope(db, "workspace", row.workspace_id)
        identity = await load_resource_scope(db, "entity", row.entity_id)
        habitat.require_compatible(identity)
        return habitat
    if kind == "membership" and row.instance_id and not include_deleted:
        habitat = await load_resource_scope(db, "workspace", row.workspace_id)
        habitat.require_compatible(await load_resource_scope(db, "instance", row.instance_id))
        return habitat
    if kind == "passage" and not include_deleted:
        habitat = await load_resource_scope(db, "workspace", row.workspace_id)
        for endpoint in (row.from_membership_id, row.to_membership_id):
            habitat.require_compatible(await load_resource_scope(db, "membership", endpoint))
        return habitat
    if getattr(row, "scope", None) == "system":
        return ResourceScope(system=True)
    org = getattr(row, "organization_id", None)
    ns = getattr(row, "namespace_id", None)
    ws = getattr(row, "workspace_id", None)
    if include_deleted and ws:
        return await load_resource_scope(db, "workspace", ws, include_deleted=True)
    if include_deleted and ns:
        return await load_resource_scope(db, "namespace", ns, include_deleted=True)
    if not include_deleted:
        org, ns = await _resolve_org_ns(db, organization_id=org, namespace_id=ns, workspace_id=ws)
    if org is None:
        raise ForbiddenError("resource.scope_missing", "errors.resource.scope_missing", "Resource ownership missing")
    return ResourceScope(org, ns, ws)
