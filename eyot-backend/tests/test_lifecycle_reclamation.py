"""Durable failure/restart/retry, UID safety and deletion/deployment fencing."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import get_current_user, get_db
from app.api.v1.lifecycle import router
from app.core.errors import EyotError, error_response
from app.models.deploy_record import DeployRecord
from app.models.lifecycle import RuntimeCleanup
from app.schemas.auth import CurrentUser
from app.services import deploy_service
from app.services.lifecycle import delete_tree, request_cleanup
from app.services.lifecycle_coordinator import reconcile_cleanup
from app.services.runtime_reclaimer import CleanupBlocked, RuntimeReclaimer
from tests.test_lifecycle_deletion import graph


def resource(kind, name, uid, owners=()):
    return {"kind": kind, "name": name, "uid": uid, "labels": {}, "owners": list(owners), "retained": False}


def fake_namespace(iid, uid="ns-uid"):
    return SimpleNamespace(metadata=SimpleNamespace(uid=uid,
        labels={"eyot/instance-id": iid, "app.kubernetes.io/managed-by": "eyot"}))


def reclaimer_with(iid, current, *, namespace_uid="ns-uid"):
    obj = RuntimeReclaimer.__new__(RuntimeReclaimer)
    obj.namespace = AsyncMock(return_value=fake_namespace(iid, namespace_uid))
    obj.current = AsyncMock(side_effect=current)
    api = SimpleNamespace(delete_namespaced_deployment=AsyncMock(), delete_namespaced_pod=AsyncMock())
    obj.types = {"Deployment": (api, "deployment", True), "Pod": (api, "pod", True)}
    return obj, api


@pytest.mark.asyncio
async def test_deletes_only_frozen_uids_and_confirms_disappearance():
    iid = str(uuid4())
    dep, pod = resource("Deployment", "worker", "dep-uid"), resource("Pod", "worker-a", "pod-uid", ["dep-uid"])
    obj, api = reclaimer_with(iid, [[dep, pod], []])
    inventory = [{**resource("Namespace", "ns", "ns-uid"), "retained": True}, dep, pod,
                 {**resource("PersistentVolumeClaim", "data", "pvc-uid"), "retained": True}]
    assert await obj.step(iid, inventory)
    assert api.delete_namespaced_deployment.await_args.kwargs["body"].preconditions.uid == "dep-uid"
    assert api.delete_namespaced_pod.await_args.kwargs["body"].preconditions.uid == "pod-uid"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["namespace", "resource", "unplanned"])
async def test_changed_identity_blocks_without_deleting(change):
    iid = str(uuid4())
    dep = resource("Deployment", "worker", "dep-uid")
    current = [{**dep, "uid": "replacement"}] if change == "resource" else [dep]
    if change == "unplanned":
        current.append(resource("Pod", "foreign", "new-pod"))
    obj, api = reclaimer_with(iid, [current], namespace_uid="replacement" if change == "namespace" else "ns-uid")
    inventory = [{**resource("Namespace", "ns", "ns-uid"), "retained": True}, dep]
    with pytest.raises(CleanupBlocked):
        await obj.step(iid, inventory)
    api.delete_namespaced_deployment.assert_not_awaited()
    api.delete_namespaced_pod.assert_not_awaited()


@pytest.mark.asyncio
async def test_new_controller_descendant_waits_for_gc_without_adoption():
    iid = str(uuid4())
    dep = resource("Deployment", "worker", "dep-uid")
    child = resource("Pod", "new-child", "child-uid", ["dep-uid"])
    obj, api = reclaimer_with(iid, [[dep, child], [child]])
    assert not await obj.step(iid, [{**resource("Namespace", "ns", "ns-uid"), "retained": True}, dep])
    api.delete_namespaced_pod.assert_not_awaited()


@pytest.mark.asyncio
async def test_foreign_workload_is_a_conflict():
    obj = RuntimeReclaimer.__new__(RuntimeReclaimer)
    foreign = SimpleNamespace(metadata=SimpleNamespace(labels={"app.kubernetes.io/managed-by": "other"}))
    obj.types = {"Pod": (SimpleNamespace(list_namespaced_pod=AsyncMock(
        return_value=SimpleNamespace(items=[foreign]))), "pod", True)}
    with pytest.raises(CleanupBlocked, match="ownership_conflict"):
        await obj.current(str(uuid4()))


@pytest.mark.asyncio
async def test_failure_and_restart_reuse_persisted_inventory_and_explicit_retry(session):
    ids = await graph(session)
    rows = await delete_tree(session, "organization", ids["org"], actor=ids["actor"])
    await session.commit()
    identifier = rows[0].id
    factory = async_sessionmaker(session.bind, expire_on_commit=False)
    inventory = [{**resource("Namespace", "ns", "frozen"), "retained": True}]
    broken = SimpleNamespace(snapshot=AsyncMock(return_value=inventory), step=AsyncMock(side_effect=OSError("offline")))
    await reconcile_cleanup(identifier, broken, factory)
    session.expire_all()
    row = await session.get(RuntimeCleanup, identifier)
    assert (row.status, row.attempt, row.stopped_confirmed) == ("failed", 1, False)
    assert row.resources == inventory
    row.status = "pending"
    await session.commit()
    waiting = SimpleNamespace(snapshot=AsyncMock(), step=AsyncMock(return_value=False))
    await reconcile_cleanup(identifier, waiting, factory)
    session.expire_all()
    row = await session.get(RuntimeCleanup, identifier)
    assert (row.status, row.attempt) == ("running", 2)
    waiting.snapshot.assert_not_awaited()
    # New factory/reclaimer simulates a restarted process; no lost plan or new attempt.
    resumed = SimpleNamespace(snapshot=AsyncMock(), step=AsyncMock(return_value=True))
    await reconcile_cleanup(identifier, resumed, async_sessionmaker(session.bind, expire_on_commit=False))
    session.expire_all()
    row = await session.get(RuntimeCleanup, identifier)
    assert (row.status, row.attempt, row.stopped_confirmed) == ("completed", 2, True)
    resumed.snapshot.assert_not_awaited()


@pytest.mark.asyncio
async def test_own_receipts_remain_accessible_after_org_deletion_and_hide_other_users(session):
    ids = await graph(session)
    records = await delete_tree(session, "organization", ids["org"], actor=ids["actor"])
    identifier = records[0].id
    records[0].status, records[0].resources = "blocked", [{"uid": "frozen"}]
    await session.commit()
    from app.models.instance import Instance
    repeated = await request_cleanup(session, await session.get(Instance, records[0].instance_id),
                                     actor=str(uuid4()))
    assert repeated.requested_by == ids["actor"]  # idempotency cannot transfer the original receipt
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    async def db():
        yield session
    user = CurrentUser(user_id=ids["actor"], is_super_admin=False, token="synthetic")
    async def current():
        return user
    app.dependency_overrides[get_db], app.dependency_overrides[get_current_user] = db, current
    app.add_exception_handler(EyotError, lambda request, exc: error_response(exc))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/runtime-cleanups")).json()["items"]
        reply = await client.post(f"/api/v1/runtime-cleanups/{identifier}/retry")
        assert reply.status_code == 202 and reply.json()["resources"] == [{"uid": "frozen"}]
        user = CurrentUser(user_id=str(uuid4()), is_super_admin=False, token="other")
        assert (await client.get("/api/v1/runtime-cleanups")).json()["items"] == []
        assert (await client.get(f"/api/v1/runtime-cleanups/{identifier}")).status_code == 404
        assert (await client.post(f"/api/v1/runtime-cleanups/{identifier}/retry")).status_code == 404
        assert (await client.get("/api/v1/runtime-orphans")).status_code == 403


@pytest.mark.asyncio
async def test_delete_waits_for_inflight_deploy_and_prevents_all_later_effects(session, monkeypatch):
    ids = await graph(session)
    iid = ids["instances"][0]
    record = DeployRecord(instance_id=iid, revision=1, action="deploy", status="running", image_version="test")
    session.add(record)
    await session.commit()
    ctx = SimpleNamespace(instance_id=iid, record_id=record.id, proxy_token="synthetic-0")
    factory = async_sessionmaker(session.bind, expire_on_commit=False)
    monkeypatch.setattr(deploy_service, "get_session_factory", lambda: factory)
    entered, release = asyncio.Event(), asyncio.Event()
    async def create_pod():
        entered.set()
        await release.wait()
    creating = asyncio.create_task(deploy_service._guarded_deploy_call(ctx, create_pod))
    await entered.wait()
    async def delete():
        async with factory() as db:
            await delete_tree(db, "instance", iid, actor=ids["actor"])
            await db.commit()
    deleting = asyncio.create_task(delete())
    try:
        await asyncio.sleep(0.1)
        assert not deleting.done()
    finally:
        release.set()
    await creating
    await deleting
    effect = AsyncMock()
    with pytest.raises(deploy_service.StaleDeployment):
        await deploy_service._guarded_deploy_call(ctx, effect)
    effect.assert_not_awaited()
    assert await session.scalar(select(RuntimeCleanup.id).where(RuntimeCleanup.instance_id == iid))
