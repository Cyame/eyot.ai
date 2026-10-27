"""Business runs survive restarts and preserve real execution boundaries."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.brainstem_runner import brainstem_tick, coalesce_due, compute_next_run_at
from app.core.config import settings
from app.models.central_hub import BrainstemSchedule, CentralHub
from app.models.collaboration import CollaborationRun
from app.models.inject_queue import InstanceInjectQueue
from app.models.user import User
from app.models.workspace import Membership, Passage
from app.services.collaboration_runs import advance_runs, cancel_due, new_run, refresh_run
from app.services.execution_store import active_execution, claim_owner, create_execution, utcnow
from app.services.runtime_queue import claim_inputs, input_receipt
from app.services.runtime_reports import finalize_execution, save_report


async def setup_run(session, instance_factory, *, independent=True):
    instance = await instance_factory(status="running")
    actor = User(username=uuid4().hex, email=f"{uuid4().hex}@test.invalid",
                 password_hash="synthetic", is_super_admin=True)
    session.add(actor)
    await session.flush()
    source = Membership(workspace_id=instance.workspace_id, user_id=actor.id, posx=0, posy=0)
    target = Membership(workspace_id=instance.workspace_id, instance_id=instance.id, posx=1, posy=0)
    session.add_all([source, target])
    await session.flush()
    a, b = sorted([source.id, target.id])
    edge = Passage(workspace_id=instance.workspace_id, from_membership_id=a, to_membership_id=b)
    session.add(edge)
    run = await new_run(session, workspace_id=instance.workspace_id, entity_id=instance.entity_id,
                        source_membership_id=source.id, request_key=str(uuid4()),
                        payload={"text": "produce an observed result", "delivery_mode": "wake"},
                        independent=independent)
    await session.flush()
    return instance, source, edge, run


def test_coalescing_and_timezone_are_explicit():
    first = datetime(2026, 10, 27, 0, 0, tzinfo=timezone.utc)
    now = first + timedelta(minutes=5, seconds=25)
    latest, count, capped = coalesce_due("* * * * *", first, now, "Asia/Shanghai")
    assert latest == first + timedelta(minutes=5) and count == 5 and not capped
    assert compute_next_run_at("0 9 * * *", first, "Asia/Shanghai") == first + timedelta(hours=1)
    assert compute_next_run_at("0 9 * * *", first, "UTC") == first + timedelta(hours=9)


@pytest.mark.asyncio
async def test_busy_and_pause_wait_without_spawning_or_interruption(session, instance_factory):
    instance, _, _, task = await setup_run(session, instance_factory)
    current = await create_execution(session, instance.id)
    await advance_runs(session)
    assert task.status == "due" and task.error_code == "collaboration.target_busy"
    assert not list(await session.scalars(select(InstanceInjectQueue)))
    current.status = "completed"
    state = await claim_owner(session, instance.id, str(uuid4()), [])
    state.loop_status = "paused"
    await session.flush()
    await advance_runs(session)
    assert task.status == "due" and task.error_code == "collaboration.awaiting_resume"
    state.loop_status = "idle"
    await session.flush()
    await advance_runs(session)
    assert task.status == "dispatched" and task.input_id


@pytest.mark.asyncio
@pytest.mark.parametrize("independent", [True, False])
async def test_real_receipts_and_report_drive_business_completion(session, instance_factory, independent):
    instance, _, _, task = await setup_run(session, instance_factory, independent=independent)
    state = await claim_owner(session, instance.id, str(uuid4()), [])
    state.runtime_ready = True
    instance.active_hash = "1" * 64
    await advance_runs(session)
    assert task.status == "dispatched" and task.applied_at is None
    # An upgrade may apply while this input is still queued. Capture the
    # configuration when the execution actually starts, not at trigger time.
    instance.active_hash = "2" * 64
    await session.flush()
    claim = (await claim_inputs(session, instance.id, state.owner_epoch))[0]
    await input_receipt(session, instance.id, state.owner_epoch, claim["input_id"], "accepted")
    await refresh_run(session, task)
    assert task.status == "dispatched" and task.applied_at is None
    await input_receipt(session, instance.id, state.owner_epoch, claim["input_id"], "applied")
    await refresh_run(session, task)
    assert task.status == "applied"
    execution = await active_execution(session, instance.id)
    await save_report(session, execution, str(uuid4()), {"outcome": "ok", "tldr": "verified",
                                                      "validation": ["observed bytes"]})
    await finalize_execution(session, execution, source_event_id=str(uuid4()), outcome="completed")
    instance.active_hash = "3" * 64
    await session.flush()
    await refresh_run(session, task)
    assert task.status == "completed" and task.result["report"]["validation"] == ["observed bytes"]
    assert not task.result["shared_execution"] and task.review_status == "unreviewed"
    assert task.configuration_hash == "2" * 64


@pytest.mark.asyncio
async def test_missing_target_and_revoked_passage_are_visible(session, instance_factory):
    instance, _, edge, task = await setup_run(session, instance_factory)
    edge.soft_delete()
    await session.flush()
    await advance_runs(session)
    assert task.status == "blocked" and task.error_code == "collaboration.passage_missing"
    other = await new_run(session, workspace_id=instance.workspace_id, entity_id=instance.entity_id,
                         source_membership_id=task.source_membership_id, request_key=str(uuid4()), payload=task.payload)
    instance.soft_delete()
    await session.flush()
    await advance_runs(session)
    assert other.status == "blocked" and other.error_code == "collaboration.target_missing"


@pytest.mark.asyncio
async def test_cancel_only_due_and_restart_does_not_duplicate_input(session, instance_factory):
    instance, source, _, task = await setup_run(session, instance_factory)
    hub = CentralHub(workspace_id=instance.workspace_id)
    session.add(hub)
    await session.flush()
    schedule = BrainstemSchedule(central_hub_id=hub.id, name="test", cron_expr="* * * * *")
    session.add(schedule)
    await session.flush()
    task.schedule_id = schedule.id
    await session.flush()
    await advance_runs(session)
    first_input = task.input_id
    await cancel_due(session, schedule_id=schedule.id)
    assert task.status == "dispatched"
    await session.commit()
    factory = async_sessionmaker(session.bind, expire_on_commit=False)
    async with factory() as restarted:
        await advance_runs(restarted)
        await restarted.commit()
        restored = await restarted.get(CollaborationRun, task.id)
        assert restored.input_id == first_input
        assert len(list(await restarted.scalars(select(InstanceInjectQueue)))) == 1
    task.status = "failed"
    await session.flush()
    due = await new_run(session, workspace_id=instance.workspace_id, entity_id=instance.entity_id,
                        source_membership_id=source.id, request_key=str(uuid4()), payload=task.payload,
                        schedule_id=schedule.id)
    await cancel_due(session, schedule_id=schedule.id)
    assert due.status == "cancelled"


@pytest.mark.asyncio
async def test_concurrent_ticks_coalesce_and_do_not_overlap(session, instance_factory):
    instance, source, _, seed = await setup_run(session, instance_factory)
    seed.status = "cancelled"
    hub = CentralHub(workspace_id=instance.workspace_id)
    session.add(hub)
    await session.flush()
    schedule = BrainstemSchedule(
        central_hub_id=hub.id, name="test", cron_expr="* * * * *", timezone="Asia/Shanghai",
        target_entity_id=instance.entity_id, source_membership_id=source.id,
        action_payload=seed.payload, next_run_at=utcnow().replace(second=0, microsecond=0) - timedelta(minutes=5))
    session.add(schedule)
    await session.commit()
    factory = async_sessionmaker(session.bind, expire_on_commit=False)

    async def tick():
        async with factory() as db:
            return await brainstem_tick(db)

    assert sum(await asyncio.gather(tick(), tick())) == 1
    await session.refresh(schedule)
    assert schedule.skipped_count == 5
    tasks = list(await session.scalars(select(CollaborationRun).where(CollaborationRun.schedule_id == schedule.id)))
    assert len(tasks) == 1 and tasks[0].status == "dispatched"
    schedule.next_run_at = utcnow() - timedelta(minutes=1)
    await session.commit()
    await brainstem_tick(session)
    assert len(list(await session.scalars(select(InstanceInjectQueue)))) == 1
    assert schedule.skipped_count > 5


@pytest.mark.asyncio
async def test_bad_legacy_definition_is_disabled_with_reason(session, instance_factory):
    instance = await instance_factory()
    hub = CentralHub(workspace_id=instance.workspace_id)
    session.add(hub)
    await session.flush()
    schedule = BrainstemSchedule(central_hub_id=hub.id, name="bad", cron_expr="bad",
                                 next_run_at=utcnow() - timedelta(minutes=1))
    session.add(schedule)
    await session.flush()
    await brainstem_tick(session)
    assert not schedule.enabled and schedule.last_error_code == "collaboration.definition_invalid"


@pytest.mark.asyncio
async def test_result_api_rerun_is_explicit_idempotent_and_scoped(client, session, instance_factory):
    from app.core.security import create_access_token

    instance, source, _, task = await setup_run(session, instance_factory)
    hub = CentralHub(workspace_id=instance.workspace_id)
    session.add(hub)
    await session.flush()
    schedule = BrainstemSchedule(central_hub_id=hub.id, name="test", cron_expr="* * * * *")
    session.add(schedule)
    await session.flush()
    task.schedule_id, task.status = schedule.id, "failed"
    await session.commit()
    headers = {"Authorization": "Bearer " + create_access_token(source.user_id, True, settings.JWT_SECRET)}
    path = f"/api/v1/collaboration-runs/{task.id}"
    assert client.post(path + "/review", headers=headers, json={"status": "accepted"}).status_code == 409
    key = str(uuid4())
    first = client.post(path + "/retry", headers=headers, json={"idempotency_key": key})
    assert first.status_code == 201, first.text
    second = client.post(path + "/retry", headers=headers, json={"idempotency_key": key})
    assert second.status_code == 201 and second.json()["id"] == first.json()["id"]
    assert first.json()["retry_of_id"] == task.id
    again = client.post(path + "/retry", headers=headers, json={"idempotency_key": str(uuid4())})
    assert again.status_code == 409
    outsider = User(username=uuid4().hex, email=f"{uuid4().hex}@test.invalid", password_hash="synthetic")
    session.add(outsider)
    await session.commit()
    denied = client.get(path, headers={"Authorization": "Bearer " + create_access_token(
        outsider.id, False, settings.JWT_SECRET)})
    assert denied.status_code == 403
    assert denied.json()["error_code"]


@pytest.mark.asyncio
async def test_task_body_schema_and_foreign_workspace_target_are_rejected(client, session, instance_factory):
    from app.core.security import create_access_token

    instance, source, _, _ = await setup_run(session, instance_factory)
    headers = {"Authorization": "Bearer " + create_access_token(source.user_id, True, settings.JWT_SECRET)}
    await session.commit()
    path = f"/api/v1/central-hubs/{instance.workspace_id}/brainstem/schedules"
    body = {"name": "task", "cron_expr": "* * * * *", "target_entity_id": instance.entity_id,
            "action_payload": {"text": "real work"}}
    for bad in ({**body, "cron_expr": "nonsense"}, {**body, "timezone": "no/such-zone"},
                {**body, "action_payload": {}},
                {**body, "action_payload": {"text": "work", "delivery_mode": "broadcast"}}):
        response = client.post(path, headers=headers, json=bad)
        assert response.status_code == 422, response.text
    missing = client.post(path, headers=headers, json={**body, "target_entity_id": str(uuid4())})
    assert missing.status_code == 404
    valid = client.post(path, headers=headers, json=body)
    assert valid.status_code == 201, valid.text
    assert valid.json()["timezone"] == "Asia/Shanghai"
    invalid_patch = client.patch(path + "/" + valid.json()["id"], headers=headers, json={"enabled": None})
    assert invalid_patch.status_code == 422


@pytest.mark.asyncio
async def test_meeting_end_and_acceptance_do_not_invent_execution_success(client, session, instance_factory):
    from app.core.security import create_access_token

    instance, source, edge, seed = await setup_run(session, instance_factory)
    seed.status = "cancelled"
    edge.soft_delete()
    target = await session.scalar(select(Membership).where(Membership.instance_id == instance.id))
    await session.commit()
    headers = {"Authorization": "Bearer " + create_access_token(source.user_id, True, settings.JWT_SECRET)}
    created = client.post("/api/v1/meetings", headers=headers, json={
        "workspace_id": instance.workspace_id, "title": "observed results", "scheduled_at": utcnow().isoformat(),
        "participant_membership_ids": [source.id, target.id]})
    assert created.status_code == 201, created.text
    path = "/api/v1/meetings/" + created.json()["id"]
    started = client.post(path + "/start", headers=headers).json()
    assert started["execution_status"] == "failed"
    assert started["review_status"] == "unreviewed"
    ended = client.post(path + "/end", headers=headers).json()
    assert ended["status"] == "ended" and ended["execution_status"] == "failed"
    assert client.post(path + "/review", headers=headers, json={"status": "accepted"}).status_code == 409
    rejected = client.post(path + "/review", headers=headers, json={"status": "rejected"})
    assert rejected.status_code == 200 and rejected.json()["review_status"] == "rejected"
    history = client.get(f"/api/v1/collaboration-runs?workspace_id={instance.workspace_id}"
                         f"&meeting_id={created.json()['id']}", headers=headers)
    assert history.status_code == 200 and history.json()["total"] == 1
