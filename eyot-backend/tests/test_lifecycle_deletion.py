"""Deletion revokes immediately, cascades by ownership, and preserves bytes."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import NotFoundError, UnauthorizedError
from app.core.instance_identity import authenticate_instance
from app.models.ai_gene import AiGene
from app.models.base_class import BaseClass
from app.models.central_hub import BrainstemSchedule, CentralHub
from app.models.entity import Entity
from app.models.gene_version import GeneVersion
from app.models.instance import Instance
from app.models.lifecycle import RuntimeCleanup
from app.models.organization import Namespace, Organization
from app.models.user import User
from app.models.workspace import Membership, Passage, Workspace
from app.services.instance_factory import create_introduced_instance
from app.services.lifecycle import delete_tree, mutation_mutex, request_cleanup


async def graph(db):
    user = User(username=uuid4().hex, email=f"{uuid4().hex}@test.invalid", password_hash="synthetic-unused")
    orgs = [Organization(slug=uuid4().hex, name="Synthetic tenant") for _ in range(2)]
    db.add_all([user, *orgs])
    await db.flush()
    namespaces = [Namespace(org_id=o.id, slug="work", name="Work") for o in orgs]
    db.add_all(namespaces)
    await db.flush()
    workspaces = [Workspace(namespace_id=namespaces[0].id, slug=uuid4().hex, name="Work") for _ in range(2)]
    workspaces.append(Workspace(namespace_id=namespaces[1].id, slug=uuid4().hex, name="Other tenant"))
    entities = [Entity(namespace_id=ns.id, name="Worker", slug="worker", preset_slug="fox") for ns in namespaces]
    db.add_all([*workspaces, *entities])
    await db.flush()
    instances = [Instance(workspace_id=ws.id, entity_id=entities[0 if n < 2 else 1].id,
                          status="running", proxy_token=f"synthetic-{n}") for n, ws in enumerate(workspaces)]
    private_base = BaseClass(slug=uuid4().hex, name="Private", scope="org", organization_id=orgs[0].id)
    private_gene = AiGene(slug=uuid4().hex, name="Private", scope="org", organization_id=orgs[0].id, manifest={})
    db.add_all([*instances, private_base, private_gene])
    await db.flush()
    release = GeneVersion(ai_gene_id=private_gene.id, version="1", content_hash="a" * 64, manifest={}, migrations=[])
    hubs = [CentralHub(workspace_id=ws.id) for ws in workspaces]
    seats = [Membership(workspace_id=ws.id, instance_id=inst.id, posx=1, posy=0)
             for ws, inst in zip(workspaces, instances, strict=True)]
    human = Membership(workspace_id=workspaces[0].id, user_id=user.id, posx=0, posy=0)
    db.add_all([release, *hubs, *seats, human])
    await db.flush()
    left, right = sorted([human.id, seats[0].id])
    passage = Passage(workspace_id=workspaces[0].id, from_membership_id=left, to_membership_id=right)
    schedule = BrainstemSchedule(central_hub_id=hubs[0].id, name="Future work", cron_expr="* * * * *",
                                 action_payload={"text": "work"}, enabled=True)
    db.add_all([passage, schedule])
    await db.commit()
    return {"actor": user.id, "org": orgs[0].id, "other_org": orgs[1].id, "ns": namespaces[0].id,
            "ws": workspaces[0].id, "shared_ws": workspaces[1].id, "entity": entities[0].id,
            "instances": [row.id for row in instances], "hubs": [row.id for row in hubs],
            "private_base": private_base.id, "private_gene": private_gene.id, "release": release.id,
            "passage": passage.id, "schedule": schedule.id}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["instance", "workspace", "namespace", "organization"])
async def test_hierarchy_deletion_retains_ownership_boundaries_and_cleanup_facts(session, tmp_path, kind):
    ids = await graph(session)
    source = ids["instances"][0] if kind == "instance" else ids[{"workspace": "ws", "namespace": "ns",
                                                                             "organization": "org"}[kind]]
    payload = tmp_path / "retained-shared.txt"
    payload.write_text("observed shared bytes")
    await authenticate_instance(session, ids["instances"][0], "synthetic-0")
    records = await delete_tree(session, kind, source, actor=ids["actor"])
    await session.commit()
    removed = ids["instances"][:2] if kind in {"organization", "namespace"} else ids["instances"][:1]
    assert {record.instance_id for record in records} == set(removed)
    for identifier in removed:
        row = await session.get(Instance, identifier)
        assert row.deleted_at and row.proxy_token is None and row.status == "deleting"
    assert (await session.get(Instance, ids["instances"][2])).deleted_at is None
    assert (await session.get(Organization, ids["other_org"])).deleted_at is None
    with pytest.raises(UnauthorizedError):
        await authenticate_instance(session, ids["instances"][0], "synthetic-0")
    assert (await session.get(Passage, ids["passage"])).deleted_at
    if kind != "instance":
        schedule = await session.get(BrainstemSchedule, ids["schedule"])
        assert schedule.deleted_at and not schedule.enabled
    if kind in {"workspace", "instance"}:
        assert (await session.get(Entity, ids["entity"])).deleted_at is None
        assert (await session.get(Instance, ids["instances"][1])).deleted_at is None
    if kind == "organization":
        for model, key in ((BaseClass, "private_base"), (AiGene, "private_gene"), (GeneVersion, "release")):
            assert (await session.get(model, ids[key])).deleted_at
    else:
        assert (await session.get(BaseClass, ids["private_base"])).deleted_at is None
    assert await session.scalar(select(BaseClass.id).where(BaseClass.scope == "system",
                                                          BaseClass.deleted_at.is_(None)).limit(1))
    assert payload.read_text() == "observed shared bytes"
    for record in records:
        assert record.deleted_at is None and record.status == "pending" and not record.stopped_confirmed
        assert record.organization_id == ids["org"] and "pvc" in record.retained
        repeated = await request_cleanup(session, await session.get(Instance, record.instance_id), actor=ids["actor"])
        assert repeated.id == record.id
    assert len(list(await session.scalars(select(RuntimeCleanup)))) == len(removed)


@pytest.mark.asyncio
async def test_delete_waits_for_a_concurrent_child_creation_then_cascades_it(session):
    ids = await graph(session)
    factory = async_sessionmaker(session.bind, expire_on_commit=False)
    acquired, release = asyncio.Event(), asyncio.Event()

    async def create_child():
        async with factory() as db:
            await mutation_mutex(db, ids["org"])
            child = Workspace(namespace_id=ids["ns"], slug=uuid4().hex, name="Concurrent child")
            db.add(child)
            await db.flush()
            identifier = child.id
            acquired.set()
            await release.wait()
            await db.commit()
            return identifier

    async def delete_parent():
        async with factory() as db:
            await delete_tree(db, "namespace", ids["ns"], actor=ids["actor"])
            await db.commit()

    creating = asyncio.create_task(create_child())
    await acquired.wait()
    deleting = asyncio.create_task(delete_parent())
    try:
        await asyncio.sleep(0.1)
        assert not deleting.done()
    finally:
        release.set()
    child = await creating
    await deleting
    assert (await session.get(Workspace, child)).deleted_at


@pytest.mark.asyncio
async def test_creation_waiting_on_deletion_rechecks_real_parent_rows(session):
    ids = await graph(session)
    factory = async_sessionmaker(session.bind, expire_on_commit=False)
    async with factory() as deleting:
        await delete_tree(deleting, "workspace", ids["ws"], actor=ids["actor"])

        async def create():
            async with factory() as db:
                return await create_introduced_instance(db, entity_id=ids["entity"], workspace_id=ids["ws"])

        creating = asyncio.create_task(create())
        await asyncio.sleep(0.1)
        assert not creating.done()
        await deleting.commit()
    with pytest.raises(NotFoundError):
        await creating
