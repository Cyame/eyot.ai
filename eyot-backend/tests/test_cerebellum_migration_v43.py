"""v4.3 lane 6 — cerebellum_agents → Entity(is_cerebellum) + Instance.

Covers the §6.3 migration algorithm, §8.8 tiebreak, the workspace-create
hook switch, the central_hubs cerebellum read/write path switch, and the
``is_cerebellum`` entity create/update/list surface.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.testclient import TestClient

from app.core.cerebellum_migration import migrate_cerebellum
from app.models.central_hub import CentralHub, CerebellumAgent
from app.models.entity import Entity
from app.models.event import Event
from app.models.instance import Instance
from app.models.organization import Namespace
from app.models.workspace import Workspace


def _register(client: TestClient, username: str, email: str) -> str:
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": email, "password": "password123"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["access_token"]


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _make_ws_with_agent(
    session: AsyncSession,
    namespace: Namespace,
    *,
    slug: str | None = None,
    loop_status: str = "idle",
    heartbeat_at: datetime | None = None,
    name: str = "cerebellum",
    base_slug: str = "cerebellum-baseclass",
    system_prompt: str | None = None,
    created_at: datetime | None = None,
) -> tuple[Workspace, CerebellumAgent]:
    """Create a Workspace + CentralHub + legacy CerebellumAgent row."""
    ws = Workspace(
        namespace_id=namespace.id,
        name=f"WS {slug or uuid.uuid4().hex[:6]}",
        slug=slug or f"ws-{uuid.uuid4().hex[:8]}",
    )
    session.add(ws)
    await session.flush()
    hub = CentralHub(workspace_id=ws.id)
    session.add(hub)
    await session.flush()
    kwargs = {
        "central_hub_id": hub.id,
        "name": name,
        "base_slug": base_slug,
        "loop_status": loop_status,
        "heartbeat_at": heartbeat_at,
        "system_prompt": system_prompt,
    }
    if created_at is not None:
        kwargs["created_at"] = created_at
    agent = CerebellumAgent(**kwargs)
    session.add(agent)
    await session.flush()
    return ws, agent


async def _run_migration(db_url: str) -> dict:
    engine = create_async_engine(db_url)
    try:
        async with engine.connect() as conn:
            result = await conn.run_sync(migrate_cerebellum)
            await conn.commit()
    finally:
        await engine.dispose()
    return result


# ---------------------------------------------------------------------------
# Baseline characterization (flipped after the workspace-create hook switch).
# ---------------------------------------------------------------------------


class TestWorkspaceCreateBaseline:
    @pytest.mark.asyncio
    async def test_workspace_create_creates_legacy_cerebellum_row(
        self, client: TestClient, session: AsyncSession
    ) -> None:
        token = _register(client, "cb-baseline", "cb-baseline@t.co")
        resp = client.post(
            "/api/v1/workspaces",
            headers=_h(token),
            json={"slug": "cb-baseline-ws", "name": "CB Baseline"},
        )
        assert resp.status_code == 201, resp.text
        # v4.3: the legacy table is no longer written on workspace create.
        agents = (
            (await session.execute(select(CerebellumAgent).where(CerebellumAgent.deleted_at.is_(None)))).scalars().all()
        )
        assert len(agents) == 0


# ---------------------------------------------------------------------------
# §6.3 migration algorithm
# ---------------------------------------------------------------------------


class TestCerebellumMigration:
    @pytest.mark.asyncio
    async def test_migration_creates_entity_and_instance(
        self,
        session: AsyncSession,
        db_url: str,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-1")
        ws, agent = await _make_ws_with_agent(session, ns, system_prompt="Be wise, little brain")
        await session.commit()

        report = await _run_migration(db_url)
        assert report["entities_created"] == 1
        assert report["instances_created"] == 1
        assert report["merged"] == 0

        entity = (
            await session.execute(
                select(Entity).where(
                    Entity.namespace_id == ns.id,
                    Entity.is_cerebellum.is_(True),
                    Entity.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        assert entity.slug == "cerebellum"
        assert entity.name == "cerebellum"
        assert entity.preset_slug == "cerebellum-baseclass"
        assert entity.system_prompt == "Be wise, little brain"

        instance = (
            await session.execute(
                select(Instance).where(
                    Instance.entity_id == entity.id,
                    Instance.workspace_id == ws.id,
                    Instance.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        assert instance.status == "running"  # legacy idle → infra running

        await session.refresh(agent)
        assert agent.deleted_at is not None  # soft-deleted, not removed

    @pytest.mark.asyncio
    async def test_migration_uses_agent_name_and_base_slug(
        self,
        session: AsyncSession,
        db_url: str,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-2")
        await _make_ws_with_agent(session, ns, name="Stratum", base_slug="strategist", loop_status="running")
        await session.commit()
        await _run_migration(db_url)

        entity = (
            await session.execute(
                select(Entity).where(
                    Entity.namespace_id == ns.id,
                    Entity.is_cerebellum.is_(True),
                )
            )
        ).scalar_one()
        assert entity.name == "Stratum"
        assert entity.preset_slug == "strategist"
        instance = (await session.execute(select(Instance).where(Instance.entity_id == entity.id))).scalar_one()
        assert instance.status == "running"

    @pytest.mark.asyncio
    async def test_migration_handles_unique_slug_collision(
        self,
        session: AsyncSession,
        db_url: str,
        entity_factory,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-3")
        await entity_factory(namespace_id=ns.id, slug="cerebellum", name="Occupied")
        ws, _ = await _make_ws_with_agent(session, ns)
        await session.commit()
        await _run_migration(db_url)

        entity = (
            await session.execute(
                select(Entity).where(
                    Entity.namespace_id == ns.id,
                    Entity.is_cerebellum.is_(True),
                )
            )
        ).scalar_one()
        assert entity.slug.startswith("cerebellum-")
        assert entity.slug != "cerebellum"
        instance = (
            await session.execute(
                select(Instance).where(
                    Instance.entity_id == entity.id,
                    Instance.workspace_id == ws.id,
                )
            )
        ).scalar_one()
        assert instance is not None

    @pytest.mark.asyncio
    async def test_migration_is_idempotent(
        self,
        session: AsyncSession,
        db_url: str,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-idem")
        ws, agent = await _make_ws_with_agent(session, ns)
        await session.commit()

        first = await _run_migration(db_url)
        second = await _run_migration(db_url)
        assert first["entities_created"] == 1
        assert second["entities_created"] == 0  # already migrated → no dupes
        assert second["instances_created"] == 0

        entities = (
            (
                await session.execute(
                    select(Entity).where(
                        Entity.namespace_id == ns.id,
                        Entity.is_cerebellum.is_(True),
                        Entity.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entities) == 1
        instances = (
            (
                await session.execute(
                    select(Instance).where(
                        Instance.entity_id == entities[0].id,
                        Instance.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(instances) == 1

    @pytest.mark.asyncio
    async def test_migration_merge_case_does_not_duplicate_entity(
        self,
        session: AsyncSession,
        db_url: str,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-merge")
        ws_a, agent_a = await _make_ws_with_agent(
            session,
            ns,
            slug="ws-a",
            heartbeat_at=datetime.now(timezone.utc) - timedelta(hours=2),
            name="Old",
        )
        ws_b, agent_b = await _make_ws_with_agent(
            session,
            ns,
            slug="ws-b",
            heartbeat_at=datetime.now(timezone.utc),
            name="New",
            system_prompt="newest prompt",
        )
        await session.commit()

        report = await _run_migration(db_url)
        assert report["entities_created"] == 1
        assert report["instances_created"] == 2
        assert report["merged"] == 1

        entities = (
            (
                await session.execute(
                    select(Entity).where(
                        Entity.namespace_id == ns.id,
                        Entity.is_cerebellum.is_(True),
                        Entity.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(entities) == 1
        # winner is the newest heartbeat → its identity wins
        assert entities[0].name == "New"
        assert entities[0].system_prompt == "newest prompt"

        for ws in (ws_a, ws_b):
            inst = (
                await session.execute(
                    select(Instance).where(
                        Instance.entity_id == entities[0].id,
                        Instance.workspace_id == ws.id,
                        Instance.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
            assert inst is not None

        # §6.3: conflict → cerebellum.migration_merged event
        events = (
            (await session.execute(select(Event).where(Event.type == "cerebellum.migration_merged"))).scalars().all()
        )
        assert len(events) == 1
        assert events[0].payload["agent_id"] == agent_a.id

        await session.refresh(agent_a)
        await session.refresh(agent_b)
        assert agent_a.deleted_at is not None
        assert agent_b.deleted_at is not None

    @pytest.mark.asyncio
    async def test_migration_tiebreak_uses_heartbeat_created_id(
        self,
        session: AsyncSession,
        db_url: str,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-tie")
        now = datetime.now(timezone.utc)
        # §8.8: heartbeat_at desc → created_at desc → id desc
        _, agent_old = await _make_ws_with_agent(
            session,
            ns,
            slug="tie-old",
            name="OlderBeat",
            heartbeat_at=now - timedelta(minutes=1),
        )
        _, agent_new = await _make_ws_with_agent(
            session,
            ns,
            slug="tie-new",
            name="NewerBeat",
            heartbeat_at=now,
            system_prompt="winner prompt",
        )
        await session.commit()
        await _run_migration(db_url)

        entity = (
            await session.execute(
                select(Entity).where(
                    Entity.namespace_id == ns.id,
                    Entity.is_cerebellum.is_(True),
                )
            )
        ).scalar_one()
        assert entity.name == "NewerBeat"
        assert entity.system_prompt == "winner prompt"

    @pytest.mark.asyncio
    async def test_migration_backfills_empty_prompt_but_never_overwrites(
        self,
        session: AsyncSession,
        db_url: str,
        entity_factory,
        namespace_factory,
    ) -> None:
        ns = await namespace_factory(slug="mig-prompt")
        # existing cerebellum entity with an EMPTY prompt → backfill
        existing = await entity_factory(
            namespace_id=ns.id,
            slug="cerebellum",
            name="Existing Cerebellum",
            is_cerebellum=True,
            system_prompt=None,
        )
        ws, agent = await _make_ws_with_agent(session, ns, system_prompt="backfilled prompt")
        await session.commit()
        await _run_migration(db_url)

        await session.refresh(existing)
        assert existing.system_prompt == "backfilled prompt"

        # now a NON-empty prompt on a second namespace must not be overwritten
        ns2 = await namespace_factory(slug="mig-prompt2")
        existing2 = await entity_factory(
            namespace_id=ns2.id,
            slug="cerebellum",
            name="Kept",
            is_cerebellum=True,
            system_prompt="hands off",
        )
        await _make_ws_with_agent(session, ns2, system_prompt="agent prompt")
        await session.commit()
        await _run_migration(db_url)
        await session.refresh(existing2)
        assert existing2.system_prompt == "hands off"

    @pytest.mark.asyncio
    async def test_migration_leaves_orphaned_agent_untouched(
        self,
        session: AsyncSession,
        db_url: str,
        namespace_factory,
    ) -> None:
        """Agent whose hub/workspace is soft-deleted is skipped (logged)."""
        ns = await namespace_factory(slug="mig-orphan")
        ws, agent = await _make_ws_with_agent(session, ns, slug="orphan-ws")
        hub = await session.get(CentralHub, agent.central_hub_id)
        assert hub is not None
        hub.soft_delete()
        ws.soft_delete()
        await session.commit()
        report = await _run_migration(db_url)
        assert report["scanned"] == 1
        assert report["instances_created"] == 0
        await session.refresh(agent)
        assert agent.deleted_at is None


# ---------------------------------------------------------------------------
# Workspace-create hook switch + central_hubs read/write path
# ---------------------------------------------------------------------------


class TestWorkspaceCreateSwitch:
    @pytest.mark.asyncio
    async def test_workspace_create_no_legacy_row_and_cerebellum_entity(
        self, client: TestClient, session: AsyncSession
    ) -> None:
        token = _register(client, "cb-switch", "cb-switch@t.co")
        resp = client.post(
            "/api/v1/workspaces",
            headers=_h(token),
            json={"slug": "cb-switch-ws", "name": "CB Switch"},
        )
        assert resp.status_code == 201, resp.text

        # No legacy table writes anymore.
        agents = (
            (await session.execute(select(CerebellumAgent).where(CerebellumAgent.deleted_at.is_(None)))).scalars().all()
        )
        assert len(agents) == 0

        # The cerebellum is now an Entity + Instance.
        entities = (await session.execute(select(Entity).where(Entity.is_cerebellum.is_(True)))).scalars().all()
        assert len(entities) == 1
        assert entities[0].slug == "cerebellum"
        assert entities[0].is_cerebellum is True
        instances = (
            (await session.execute(select(Instance).where(Instance.entity_id == entities[0].id))).scalars().all()
        )
        assert len(instances) == 1


class TestCentralHubsCerebellum:
    @pytest.mark.asyncio
    async def test_get_patch_restart_operate_on_entity_instance(
        self, client: TestClient, session: AsyncSession
    ) -> None:
        token = _register(client, "cb-chub", "cb-chub@t.co")
        wid = client.post(
            "/api/v1/workspaces",
            headers=_h(token),
            json={"slug": "cb-chub-ws", "name": "CB Hub"},
        ).json()["id"]

        get = client.get(f"/api/v1/central-hubs/{wid}/cerebellum", headers=_h(token))
        assert get.status_code == 200, get.text
        body = get.json()
        assert body["slug"] == "cerebellum"
        assert body["status"] == "creating"
        assert body["workspace_id"] == wid
        assert body["entity_id"]
        assert body["instance_id"]

        patch = client.patch(
            f"/api/v1/central-hubs/{wid}/cerebellum",
            headers=_h(token),
            json={"name": "Renamed Cerebellum", "system_prompt": "Think deeper"},
        )
        assert patch.status_code == 200, patch.text
        assert patch.json()["name"] == "Renamed Cerebellum"
        assert patch.json()["system_prompt"] == "Think deeper"

        restart = client.post(
            f"/api/v1/central-hubs/{wid}/cerebellum/restart",
            headers=_h(token),
        )
        assert restart.status_code == 200, restart.text
        # v4.9.1 real restart: response mirrors the re-deploy pipeline.
        restart_body = restart.json()
        assert restart_body["status"] in {"deploying", "failed"}
        assert restart_body["entity_id"] == body["entity_id"]
        assert restart_body["instance_id"] == body["instance_id"]
        assert "restarted_at" in restart_body

        entity = await session.get(Entity, body["entity_id"])
        assert entity is not None
        assert entity.name == "Renamed Cerebellum"
        assert entity.system_prompt == "Think deeper"
        instance = await session.get(Instance, body["instance_id"])
        assert instance is not None
        assert instance.status in {
            "deploying",
            "failed",
            "running",
            "restarting",
        }
        assert instance.active_hash == entity.migration_hash


# ---------------------------------------------------------------------------
# is_cerebellum on the entity API surface
# ---------------------------------------------------------------------------


class TestEntityIsCerebellum:
    def _new_ns(self, client: TestClient, token: str) -> str:
        resp = client.post(
            "/api/v1/namespaces",
            headers=_h(token),
            json={"slug": f"cb-{uuid.uuid4().hex[:8]}", "name": "CB NS"},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["id"]

    def test_public_api_rejects_system_identity_fields(self, client: TestClient):
        token = _register(client, "cb-ent", "cb-ent@t.co")
        ns_id = self._new_ns(client, token)
        body = {"slug": "ordinary", "name": "Ordinary", "namespace_id": ns_id}
        for value in [True, False]:
            response = client.post("/api/v1/entities", headers=_h(token), json={**body, "is_cerebellum": value})
            assert response.status_code == 422
        normal = client.post("/api/v1/entities", headers=_h(token), json=body)
        assert normal.status_code == 201 and not normal.json()["is_cerebellum"]
        response = client.patch(
            "/api/v1/entities/" + normal.json()["id"], headers=_h(token), json={"is_cerebellum": True}
        )
        assert response.status_code == 422
        reserved = client.post(
            "/api/v1/entities",
            headers=_h(token),
            json={**body, "slug": "reserved", "preset_slug": "cerebellum-baseclass"},
        )
        assert reserved.status_code == 422

    def test_system_hook_is_idempotent_and_ordinary_mutators_are_denied(self, client: TestClient):
        token = _register(client, "cb-protected", "cb-protected@t.co")
        ns_id = self._new_ns(client, token)
        headers = _h(token)
        workspace = client.post(
            "/api/v1/workspaces",
            headers=headers,
            json={"namespace_id": ns_id, "name": "Protected", "slug": "protected"},
        ).json()
        path = "/api/v1/central-hubs/" + workspace["id"] + "/cerebellum"
        brain = client.get(path, headers=headers).json()
        assert client.get(path, headers=headers).json()["entity_id"] == brain["entity_id"]
        eid, iid = brain["entity_id"], brain["instance_id"]
        attempts = [
            ("PATCH", "/entities/" + eid, {"name": "hijacked"}),
            ("PATCH", "/entities/" + eid, {"system_prompt": "hijacked"}),
            ("DELETE", "/entities/" + eid, None),
            ("POST", "/entities/" + eid + "/clone", {"name": "copy", "slug": "copy"}),
            ("POST", "/entities/" + eid + "/capabilities", {"capability_id": str(uuid.uuid4())}),
            ("DELETE", "/entities/" + eid + "/ai-genes/" + str(uuid.uuid4()), None),
            ("POST", "/learning/entities/" + eid + "/promote", {}),
            ("POST", "/learning/entities/" + eid + "/transmute", {}),
            ("PATCH", "/instances/" + iid, {"runtime_config": {"model": "hijacked"}}),
            ("DELETE", "/instances/" + iid, None),
        ]
        for method, route, body in attempts:
            result = client.request(method, "/api/v1" + route, headers=headers, json=body)
            assert result.status_code == 403, (route, result.text)
            assert result.json()["error_code"] == "entity.system_managed"
        # The hub remains the authorized configuration surface.
        updated = client.patch(path, headers=headers, json={"system_prompt": "authorized hub configuration"})
        assert updated.status_code == 200, updated.text
        assert updated.json()["system_prompt"] == "authorized hub configuration"

    def test_default_catalog_hides_system_and_explicit_filter_reads_it(self, client: TestClient):
        token = _register(client, "cb-list", "cb-list@t.co")
        ns_id = self._new_ns(client, token)
        headers = _h(token)
        normal = client.post(
            "/api/v1/entities", headers=headers, json={"slug": "plain", "name": "Plain", "namespace_id": ns_id}
        )
        assert normal.status_code == 201
        client.post(
            "/api/v1/workspaces",
            headers=headers,
            json={"namespace_id": ns_id, "slug": "system-owner", "name": "System owner"},
        )
        default = client.get(f"/api/v1/entities?namespace_id={ns_id}", headers=headers).json()
        assert [item["slug"] for item in default["items"]] == ["plain"]
        system = client.get(f"/api/v1/entities?is_cerebellum=true&namespace_id={ns_id}", headers=headers).json()
        assert len(system["items"]) == 1 and system["items"][0]["is_cerebellum"]


@pytest.mark.asyncio
async def test_concurrent_system_hooks_share_identity_and_deny_service_bypass(session, workspace_factory, db_url):
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.cerebellum_migration import ensure_cerebellum_entity_and_instance
    from app.core.errors import ForbiddenError
    from app.core.message_router import route_message
    from app.schemas.slash import Directive
    from app.services.clone import clone_entity
    from app.services.instance_factory import create_introduced_instance

    first = await workspace_factory()
    second = await workspace_factory(namespace_id=first.namespace_id)
    await session.commit()
    engine = create_async_engine(db_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def ensure(workspace_id):
        async with factory() as db:
            entity, instance = await ensure_cerebellum_entity_and_instance(db, workspace_id)
            await db.commit()
            return entity.id, instance.id

    try:
        results = await asyncio.gather(ensure(first.id), ensure(second.id), ensure(first.id))
        assert results[0][0] == results[1][0] == results[2][0]
        assert results[0][1] == results[2][1] != results[1][1]
        async with factory() as db:
            entity = await db.get(Entity, results[0][0])
            with pytest.raises(ForbiddenError):
                await clone_entity(db, source_id=entity.id, actor_user_id=str(uuid.uuid4()))
            with pytest.raises(ForbiddenError):
                await create_introduced_instance(db, entity_id=entity.id, workspace_id=first.id)
            routed = await route_message(db, str(uuid.uuid4()), first.id,
                                         Directive(target_entity=entity.slug, cmd="", args=["hello"]))
            assert routed[0].reason == "system_entity_protected"
            assert not routed[0].delivered
    finally:
        await engine.dispose()
