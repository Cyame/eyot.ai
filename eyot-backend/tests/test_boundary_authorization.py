"""HTTP and SQL regression tests for the 0.5.5 tenant boundary."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.gene_atoms import ORG_OWNER_ATOMS
from app.core.org_contract import ensure_org_contract, grant_atoms
from app.core.request_authorization import endpoint_key, route_policies
from app.core.security import create_access_token
from app.models.organization import Namespace, Organization
from app.models.user import User
from app.models.workspace import Workspace


def test_every_registered_endpoint_has_an_explicit_policy():
    from app.api.v1.router import api_router

    policies = route_policies()

    def walk(router):
        for route in router.routes:
            if hasattr(route, "original_router"):
                yield from walk(route.original_router)
            else:
                yield route

    for route in walk(api_router):
        key = endpoint_key(route.endpoint)
        assert key in policies, route.path
        if policies[key]["audience"] in {"tenant", "catalog", "platform"}:
            from app.api.deps import get_current_user

            def dependencies(dependant):
                for dependency in dependant.dependencies:
                    yield dependency.call
                    yield from dependencies(dependency)

            assert get_current_user in set(dependencies(route.dependant)), route.path


@pytest.fixture
async def boundary_fixture(session):
    from app.core.config import settings
    from app.core.gene_atoms import ensure_atom_genes

    await ensure_atom_genes(session)
    orgs, namespaces, workspaces = [], [], []
    for label in ("a", "b"):
        org = Organization(slug=f"boundary-{label}-{uuid.uuid4().hex[:8]}", name=label)
        session.add(org)
        await session.flush()
        ns = Namespace(org_id=org.id, slug="default", name=label)
        session.add(ns)
        await session.flush()
        ws = Workspace(namespace_id=ns.id, slug="habitat", name=label)
        session.add(ws)
        await session.flush()
        orgs.append(org)
        namespaces.append(ns)
        workspaces.append(ws)
    users = {}
    for label, atoms in {
        "owner": ORG_OWNER_ATOMS,
        "reader": ("can_view_workspace",),
        "outsider": (),
        "zero": (),
    }.items():
        user = User(
            username=f"{label}-{uuid.uuid4().hex[:8]}",
            email=f"{uuid.uuid4().hex}@test.invalid",
            password_hash="unused",
            is_super_admin=False,
        )
        session.add(user)
        await session.flush()
        if label != "outsider":
            c = await ensure_org_contract(session, organization_id=orgs[0].id, user_id=user.id)
            await grant_atoms(session, c.id, atoms)
        users[label] = (
            user,
            {
                "Authorization": "Bearer " + create_access_token(user.id, False, settings.JWT_SECRET),
                "X-Organization-Id": orgs[0].id,
            },
        )
    await session.commit()
    return orgs, namespaces, workspaces, users


@pytest.mark.parametrize("role", ["outsider", "zero"])
async def test_no_org_atoms_cannot_read_or_mutate_resources(client, boundary_fixture, role):
    orgs, namespaces, workspaces, users = boundary_fixture
    headers = users[role][1]
    for path in [
        f"/workspaces/{workspaces[0].id}",
        f"/namespaces/{namespaces[0].id}",
        f"/messaging/memberships?workspace_id={workspaces[0].id}",
    ]:
        response = client.get("/api/v1" + path, headers=headers)
        assert response.status_code == 403, response.text
    response = client.patch(f"/api/v1/workspaces/{workspaces[0].id}", headers=headers, json={"name": "intrusion"})
    assert response.status_code == 403


async def test_reader_sees_only_own_org_and_cannot_write(client, boundary_fixture):
    orgs, namespaces, workspaces, users = boundary_fixture
    headers = users["reader"][1]
    response = client.get("/api/v1/workspaces", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert [r["id"] for r in response.json()["items"]] == [workspaces[0].id]
    response = client.get(f"/api/v1/workspaces/{workspaces[1].id}", headers=headers)
    assert response.status_code == 403
    response = client.patch(f"/api/v1/workspaces/{workspaces[0].id}", headers=headers, json={"name": "changed"})
    assert response.status_code == 403
    response = client.get(f"/api/v1/namespaces?org_id={orgs[1].id}", headers=headers)
    assert response.status_code == 403


async def test_owner_can_update_own_workspace(client, boundary_fixture):
    _, _, workspaces, users = boundary_fixture
    response = client.patch(
        f"/api/v1/workspaces/{workspaces[0].id}", headers=users["owner"][1], json={"name": "updated"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "updated"


async def test_namespace_view_grant_filters_lists_before_counting(client, boundary_fixture, session):
    from app.models.namespace_contract import NamespaceContract, NamespaceContractGene
    from app.models.user_gene import UserGene

    orgs, namespaces, workspaces, users = boundary_fixture
    user, headers = users["zero"]
    contract = await ensure_org_contract(session, organization_id=orgs[0].id, user_id=user.id)
    await grant_atoms(session, contract.id, ("can_manage_genes",))
    seal = NamespaceContract(namespace_id=namespaces[0].id, user_id=user.id)
    session.add(seal)
    await session.flush()
    view_gene = await session.scalar(select(UserGene).where(UserGene.slug == "can_view_workspace"))
    session.add(NamespaceContractGene(contract_id=seal.id, user_gene_id=view_gene.id))
    other_ns = Namespace(org_id=orgs[0].id, slug="ungranted", name="Other region")
    session.add(other_ns)
    await session.flush()
    session.add(Workspace(namespace_id=other_ns.id, slug="ungranted", name="Hidden habitat"))
    await session.commit()

    response = client.get("/api/v1/workspaces?limit=1", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert [row["id"] for row in response.json()["items"]] == [workspaces[0].id]
    response = client.get(f"/api/v1/workspaces/{workspaces[0].id}", headers=headers)
    assert response.status_code == 200, response.text


async def test_soft_deleted_gene_does_not_keep_org_access(client, boundary_fixture, session):
    from app.models.organization_contract import OrganizationContract, OrganizationContractGene

    orgs, _, workspaces, users = boundary_fixture
    user, headers = users["reader"]
    link = await session.scalar(
        select(OrganizationContractGene)
        .join(OrganizationContract)
        .where(
            OrganizationContract.organization_id == orgs[0].id,
            OrganizationContract.user_id == user.id,
        )
    )
    link.soft_delete()
    await session.commit()
    response = client.get(f"/api/v1/workspaces/{workspaces[0].id}", headers=headers)
    assert response.status_code == 403


async def test_catalog_memory_and_event_boundaries(client, boundary_fixture, session):
    from app.core.events import emit
    from app.models.ai_gene import AiGene
    from app.models.entity import Entity
    from app.models.event import Event
    from app.models.memory import Memory

    orgs, namespaces, workspaces, users = boundary_fixture
    entities, genes = [], []
    for org, ns in zip(orgs, namespaces, strict=True):
        entity = Entity(namespace_id=ns.id, slug="same-slug", name="Synthetic identity")
        gene = AiGene(
            slug=f"boundary-{uuid.uuid4().hex[:8]}", name="Synthetic gene", scope="org", organization_id=org.id
        )
        session.add_all([entity, gene])
        await session.flush()
        session.add(Memory(entity_id=entity.id, kind="lesson", content="synthetic"))
        await emit("test.owned", actor_type="system", resource_type="entity", resource_id=entity.id, session=session)
        entities.append(entity)
        genes.append(gene)
    session.add(Event(type="test.unresolved", actor_type="system", payload={"synthetic": True}))
    await session.commit()
    headers = users["reader"][1]
    for path in [
        f"/ai-genes/{genes[1].id}",
        f"/entities/{entities[1].id}",
        f"/memory/entries?entity_id={entities[1].id}",
    ]:
        response = client.get("/api/v1" + path, headers=headers)
        assert response.status_code == 403, response.text
    response = client.get("/api/v1/entities", headers=headers)
    assert [item["id"] for item in response.json()["items"]] == [entities[0].id]
    response = client.get("/api/v1/events?type_prefix=test.", headers=headers)
    assert response.status_code == 200, response.text
    assert [item["resource_id"] for item in response.json()["items"]] == [entities[0].id]


async def test_system_association_and_global_atom_are_protected(client, boundary_fixture, session):
    from app.models.ai_gene import AiGene
    from app.models.base_class import BaseClass
    from app.models.user_gene import UserGene

    orgs, _, _, users = boundary_fixture
    gene = AiGene(
        slug=f"association-{uuid.uuid4().hex[:8]}", name="Synthetic gene", scope="org", organization_id=orgs[0].id
    )
    session.add(gene)
    await session.commit()
    system = await session.scalar(select(BaseClass).where(BaseClass.scope == "system").limit(1))
    atom = await session.scalar(select(UserGene).where(UserGene.slug == "can_view_workspace"))
    headers = users["owner"][1]
    response = client.post(
        f"/api/v1/ai-genes/{gene.id}/attach-base-class", headers=headers, json={"base_class_id": system.id}
    )
    assert response.status_code == 403, response.text
    response = client.patch(f"/api/v1/user-genes/{atom.id}", headers=headers, json={"name": "tampered"})
    assert response.status_code == 403


async def test_namespace_grant_requires_nonempty_parent_contract(client, boundary_fixture, session):
    from app.core.namespace_contract import ensure_namespace_contract
    from app.models.namespace_contract import NamespaceContractGene
    from app.models.user_gene import UserGene

    _, namespaces, workspaces, users = boundary_fixture
    user, headers = users["zero"]
    contract = await ensure_namespace_contract(session, namespace_id=namespaces[0].id, user_id=user.id)
    atom = await session.scalar(select(UserGene).where(UserGene.slug == "can_view_workspace"))
    session.add(NamespaceContractGene(contract_id=contract.id, user_gene_id=atom.id))
    await session.commit()
    response = client.get(f"/api/v1/workspaces/{workspaces[0].id}", headers=headers)
    assert response.status_code == 403


async def test_inconsistent_instance_lineage_is_not_exposed(client, boundary_fixture, session):
    from app.models.entity import Entity
    from app.models.instance import Instance

    _, namespaces, workspaces, users = boundary_fixture
    foreign = Entity(namespace_id=namespaces[1].id, slug="foreign-body", name="Foreign body")
    session.add(foreign)
    await session.flush()
    broken = Instance(
        entity_id=foreign.id,
        workspace_id=workspaces[0].id,
        runtime_config={"synthetic_private_marker": "foreign-content"},
    )
    session.add(broken)
    await session.commit()
    headers = users["reader"][1]
    response = client.get(f"/api/v1/instances/{broken.id}", headers=headers)
    assert response.status_code == 403
    response = client.get(f"/api/v1/instances?workspace_id={workspaces[0].id}", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
