"""Real queue claims and receipts; no transport success is treated as application."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError
from app.core.inject_queue import enqueue_inject
from app.models.composer_message import ComposerMessage
from app.models.execution import InstanceExecution
from app.models.inject_queue import InstanceInjectQueue
from app.models.workspace import Membership, Passage
from app.services.execution_store import active_execution, claim_owner, utcnow
from app.services.runtime_queue import (
    claim_inputs,
    enqueue_user_input,
    input_receipt,
    renew_input_leases,
    sweep_inputs,
)


async def ready(session, instance):
    state = await claim_owner(session, instance.id, str(uuid4()), ["pause", "resume", "interrupt"])
    state.runtime_ready = True
    await session.flush()
    return state


@pytest.mark.asyncio
async def test_notify_is_recorded_without_creating_execution(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    item = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                delivery_mode="notify", payload={"text": "note"})
    messages = await claim_inputs(session, inst.id, state.owner_epoch)
    assert messages[0]["execution_id"] is None
    assert await active_execution(session, inst.id) is None
    with pytest.raises(ConflictError):
        await input_receipt(session, inst.id, state.owner_epoch, item.id, "applied")
    await input_receipt(session, inst.id, state.owner_epoch, item.id, "recorded")
    assert item.status == "acked"


@pytest.mark.asyncio
async def test_claim_accepted_is_not_applied_and_replay_is_idempotent(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    item = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                delivery_mode="wake", payload={"text": "work"}, turn_id=str(uuid4()))
    first = await claim_inputs(session, inst.id, state.owner_epoch)
    assert len(first) == 1
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    await input_receipt(session, inst.id, state.owner_epoch, item.id, "accepted")
    assert item.status == "accepted" and item.acked_at is None
    await input_receipt(session, inst.id, state.owner_epoch, item.id, "applied")
    acked = item.acked_at
    await input_receipt(session, inst.id, state.owner_epoch, item.id, "applied")
    assert item.acked_at == acked
    run = await session.get(InstanceExecution, item.execution_id)
    assert run.applied_input_sequence == item.input_sequence


@pytest.mark.asyncio
async def test_inputs_share_execution_and_one_assistant(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    for n in range(2):
        await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                             delivery_mode="wake", payload={"text": str(n)}, turn_id=str(uuid4()))
    claims = await claim_inputs(session, inst.id, state.owner_epoch)
    assert len(claims) == 2 and claims[0]["execution_id"] == claims[1]["execution_id"]
    assert claims[0]["input_sequence"] < claims[1]["input_sequence"]
    assistants = list(await session.scalars(select(ComposerMessage).where(ComposerMessage.role == "assistant")))
    assert len(assistants) == 1


@pytest.mark.asyncio
async def test_independent_inputs_wait_and_never_share_results(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    first = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                 delivery_mode="wake", payload={"text": "current"})
    await claim_inputs(session, inst.id, state.owner_epoch)
    await input_receipt(session, inst.id, state.owner_epoch, first.id, "applied")
    current = await active_execution(session, inst.id)
    scheduled = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                     delivery_mode="wake", payload={"text": "independent"}, independent=True)
    assert scheduled.execution_id is None
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    current.status = "completed"
    await session.flush()
    claims = await claim_inputs(session, inst.id, state.owner_epoch)
    assert len(claims) == 1 and claims[0]["input_id"] == scheduled.id
    assert claims[0]["execution_id"] != current.id
    await input_receipt(session, inst.id, state.owner_epoch, scheduled.id, "applied")
    extra = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                 delivery_mode="wake", payload={"text": "human followup"})
    assert extra.execution_id is None
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    independent = await active_execution(session, inst.id)
    independent.status = "completed"
    await session.flush()
    claims = await claim_inputs(session, inst.id, state.owner_epoch)
    assert claims[0]["input_id"] == extra.id
    assert claims[0]["execution_id"] not in {current.id, independent.id}


@pytest.mark.asyncio
async def test_paused_and_breaker_latched_do_not_wake(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    await enqueue_inject(session, instance_id=inst.id, kind="collab_inject", delivery_mode="wake", payload={})
    state.loop_status = "paused"
    await session.flush()
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    state.loop_status = "idle"
    state.breaker_reason = "token_budget"
    await session.flush()
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    assert await active_execution(session, inst.id) is None


@pytest.mark.asyncio
async def test_ack_loss_redelivers_same_identity_and_backoff(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    item = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject", delivery_mode="wake", payload={})
    first = (await claim_inputs(session, inst.id, state.owner_epoch))[0]
    item.lease_until = utcnow() - timedelta(seconds=1)
    await session.flush()
    await sweep_inputs(session)
    assert item.status == "pending" and item.available_at > utcnow()
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    item.available_at = utcnow() - timedelta(seconds=1)
    await session.flush()
    again = (await claim_inputs(session, inst.id, state.owner_epoch))[0]
    assert again["input_id"] == first["input_id"] and again["execution_id"] == first["execution_id"]


@pytest.mark.asyncio
async def test_expiry_covers_delivered_and_accepted(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    item = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject", delivery_mode="wake", payload={})
    await claim_inputs(session, inst.id, state.owner_epoch)
    await input_receipt(session, inst.id, state.owner_epoch, item.id, "accepted")
    item.expires_at = utcnow() - timedelta(seconds=1)
    await session.flush()
    await sweep_inputs(session)
    assert item.status == "expired"


@pytest.mark.asyncio
async def test_unsupported_asset_never_creates_or_applies_execution(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    item = await enqueue_inject(session, instance_id=inst.id, kind="gene_inject", delivery_mode="wake", payload={})
    assert await claim_inputs(session, inst.id, state.owner_epoch) == []
    assert item.status == "failed" and "unsupported" in item.error_message
    assert await active_execution(session, inst.id) is None


@pytest.mark.asyncio
async def test_keys_are_atomic_and_content_bound(session, instance_factory):
    inst = await instance_factory()
    kw = dict(instance_id=inst.id, kind="collab_inject", delivery_mode="wake", payload={}, request_key="same")
    a = await enqueue_inject(session, **kw, request_hash="a")
    assert (await enqueue_inject(session, **kw, request_hash="a")).id == a.id
    with pytest.raises(ConflictError):
        await enqueue_inject(session, **kw, request_hash="b")
    assert len(list(await session.scalars(select(InstanceInjectQueue)))) == 1


@pytest.mark.asyncio
async def test_accepted_lease_is_renewed_only_for_current_owner(session, instance_factory):
    inst = await instance_factory()
    state = await ready(session, inst)
    item = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject", delivery_mode="wake", payload={})
    await claim_inputs(session, inst.id, state.owner_epoch)
    await input_receipt(session, inst.id, state.owner_epoch, item.id, "accepted")
    old = item.lease_until
    await renew_input_leases(session, inst.id, state.owner_epoch)
    assert item.lease_until >= old
    with pytest.raises(ConflictError):
        await input_receipt(session, inst.id, state.owner_epoch + 1, item.id, "applied")


@pytest.mark.asyncio
async def test_user_input_is_durable_idempotent_and_rechecks_passage(session, instance_factory):
    target = await instance_factory()
    sender = await instance_factory(workspace_id=target.workspace_id)
    source = Membership(workspace_id=target.workspace_id, instance_id=sender.id, posx=0, posy=0)
    destination = Membership(workspace_id=target.workspace_id, instance_id=target.id, posx=1, posy=0)
    session.add_all([source, destination])
    await session.flush()
    a, b = sorted([source.id, destination.id])
    edge = Passage(workspace_id=target.workspace_id, from_membership_id=a, to_membership_id=b)
    session.add(edge)
    await session.flush()
    kwargs = dict(instance_id=target.id, workspace_id=target.workspace_id, target_entity="target",
                  text="real task", cmd=None, from_membership_id=source.id, request_key="request-1")
    turn = await enqueue_user_input(session, **kwargs)
    assert await enqueue_user_input(session, **kwargs) == turn
    inputs = list(await session.scalars(select(InstanceInjectQueue)))
    assert len(inputs) == 1
    assert len(list(await session.scalars(select(ComposerMessage)))) == 1
    edge.soft_delete()
    await session.flush()
    state = await ready(session, target)
    assert await claim_inputs(session, target.id, state.owner_epoch) == []
    assert inputs[0].error_message == "runtime.passage_revoked"


@pytest.mark.asyncio
async def test_legacy_executor_is_disabled_for_managed_instances(monkeypatch):
    from app.agent_runtime import start_runtime_for
    from app.core.activation_consumer import on_activation_triggered
    from app.core.config import settings

    monkeypatch.setattr(settings, "EYOT_RUNTIME_V2_ENABLED", True)
    with pytest.raises(ConflictError, match="bound Host"):
        await start_runtime_for(str(uuid4()))
    # No DB session / second runtime may be started for the existing input.
    await on_activation_triggered(
        resource_id=str(uuid4()), payload={"trigger": "on_mention", "workspace_id": str(uuid4())},
    )


@pytest.mark.asyncio
async def test_input_enqueued_while_paused_prevents_early_settlement(session, instance_factory):
    from app.services.runtime_reports import finalize_execution

    inst = await instance_factory()
    state = await ready(session, inst)
    first = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                 delivery_mode="wake", payload={"text": "first"})
    await claim_inputs(session, inst.id, state.owner_epoch)
    await input_receipt(session, inst.id, state.owner_epoch, first.id, "applied")
    run = await active_execution(session, inst.id)
    state.loop_status = "paused"
    run.status = "paused"
    await session.flush()
    second = await enqueue_inject(session, instance_id=inst.id, kind="collab_inject",
                                  delivery_mode="soft_inject", payload={"text": "second"})
    assert second.execution_id == run.id
    state.loop_status = "running"
    run.status = "running"
    await session.flush()
    # Native settlement can reach us before the next coordinator claim.
    result = await finalize_execution(session, run, source_event_id=str(uuid4()), outcome="completed")
    assert result == {"terminal": False, "waiting_for_inputs": True}
    claims = await claim_inputs(session, inst.id, state.owner_epoch)
    assert claims[0]["input_id"] == second.id and claims[0]["execution_id"] == run.id
