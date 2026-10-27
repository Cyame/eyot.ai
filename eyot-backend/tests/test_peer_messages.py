"""Identity, Passage, application receipts and opposite-direction deadlocks."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import ConflictError, EyotError
from app.models.entity import Entity
from app.models.inject_queue import InstanceInjectQueue
from app.models.workspace import Membership, Passage
from app.services.execution_store import claim_owner, create_execution
from app.services.peer_messages import send_peer
from app.services.runtime_queue import claim_inputs, input_receipt


async def peers(session, instance_factory):
    a = await instance_factory(status="running")
    b = await instance_factory(workspace_id=a.workspace_id, status="running")
    sa = Membership(workspace_id=a.workspace_id, instance_id=a.id, posx=0, posy=0)
    sb = Membership(workspace_id=a.workspace_id, instance_id=b.id, posx=1, posy=0)
    session.add_all([sa, sb])
    await session.flush()
    lo, hi = sorted([sa.id, sb.id])
    edge = Passage(workspace_id=a.workspace_id, from_membership_id=lo, to_membership_id=hi)
    session.add(edge)
    owners, executions, slugs = [], [], []
    for instance in (a, b):
        owner = await claim_owner(session, instance.id, str(uuid4()), [])
        owner.runtime_ready = True
        execution = await create_execution(session, instance.id)
        execution.status = "running"
        owners.append(owner)
        executions.append(execution)
        slugs.append((await session.get(Entity, instance.entity_id)).slug)
    await session.flush()
    return a, b, owners, executions, slugs, edge


@pytest.mark.asyncio
async def test_peer_notification_does_not_wake_and_replay_deduplicates(session, instance_factory):
    a, b, states, runs, slugs, _ = await peers(session, instance_factory)
    key = str(uuid4())
    arguments = {"target_entity": slugs[1], "text": "observe only", "delivery_mode": "notify",
                 "content_refs": [{"scope": "hub", "path": "shared/result.txt"}]}
    sent = await send_peer(session, a.id, states[0].owner_epoch, runs[0].id, key, arguments)
    again = await send_peer(session, a.id, states[0].owner_epoch, runs[0].id, key, arguments)
    assert sent["input_id"] == again["input_id"]
    for invalid in ({**arguments, "delivery_mode": "broadcast"}, {**arguments, "workspace_id": str(uuid4())}):
        with pytest.raises(EyotError) as failure:
            await send_peer(session, a.id, states[0].owner_epoch, runs[0].id, str(uuid4()), invalid)
        assert failure.value.status_code == 422
    assert len(list(await session.scalars(select(InstanceInjectQueue)))) == 1
    claims = await claim_inputs(session, b.id, states[1].owner_epoch)
    assert len(claims) == 1 and claims[0]["delivery_mode"] == "notify"
    assert claims[0]["execution_id"] is None
    await input_receipt(session, b.id, states[1].owner_epoch, claims[0]["input_id"], "recorded")
    with pytest.raises(ConflictError):
        await send_peer(session, a.id, states[0].owner_epoch + 1, runs[0].id, str(uuid4()), arguments)
    with pytest.raises(ConflictError):
        await send_peer(session, a.id, states[0].owner_epoch, runs[1].id, str(uuid4()), arguments)


@pytest.mark.asyncio
async def test_peer_passage_is_required_and_rechecked_at_claim(session, instance_factory):
    a, b, states, runs, slugs, edge = await peers(session, instance_factory)
    args = {"target_entity": slugs[1], "text": "work", "delivery_mode": "wake"}
    sent = await send_peer(session, a.id, states[0].owner_epoch, runs[0].id, str(uuid4()), args)
    edge.soft_delete()
    await session.flush()
    assert await claim_inputs(session, b.id, states[1].owner_epoch) == []
    item = await session.get(InstanceInjectQueue, sent["input_id"])
    assert item.error_message == "runtime.passage_revoked"
    with pytest.raises(ConflictError):
        await send_peer(session, a.id, states[0].owner_epoch, runs[0].id, str(uuid4()), args)


@pytest.mark.asyncio
async def test_opposite_peer_sends_serialize_without_deadlock(session, instance_factory):
    a, b, states, runs, slugs, _ = await peers(session, instance_factory)
    await session.commit()
    factory = async_sessionmaker(session.bind, expire_on_commit=False)

    async def send(index):
        async with factory() as db:
            result = await send_peer(db, (a, b)[index].id, states[index].owner_epoch, runs[index].id,
                                     str(uuid4()), {"target_entity": slugs[1-index], "text": "bounded handoff",
                                                  "delivery_mode": "soft_inject"})
            await db.commit()
            return result

    results = await asyncio.wait_for(asyncio.gather(send(0), send(1)), timeout=10)
    assert len({r["input_id"] for r in results}) == 2
    assert len(list(await session.scalars(select(InstanceInjectQueue)))) == 2


@pytest.mark.asyncio
async def test_batch_target_locks_share_peer_order(session, instance_factory):
    from app.services.collaboration_runs import lock_targets

    a, b, states, runs, slugs, _ = await peers(session, instance_factory)
    await session.commit()
    factory = async_sessionmaker(session.bind, expire_on_commit=False)

    async def batch():
        async with factory() as db:
            await lock_targets(db, [(b.workspace_id, b.entity_id), (a.workspace_id, a.entity_id)])
            await asyncio.sleep(0.05)
            await db.commit()

    async def peer():
        async with factory() as db:
            await send_peer(db, a.id, states[0].owner_epoch, runs[0].id, str(uuid4()),
                            {"target_entity": slugs[1], "text": "concurrent batch", "delivery_mode": "notify"})
            await db.commit()

    await asyncio.wait_for(asyncio.gather(batch(), peer()), timeout=10)
    assert len(list(await session.scalars(select(InstanceInjectQueue)))) == 1
