"""Execution uniqueness, causal ordering and owner fencing on real PostgreSQL."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import ConflictError
from app.models.execution import ExecutionEvent, InstanceExecution
from app.schemas.runtime import RuntimeEventIn
from app.services.execution_store import (
    append_event,
    claim_owner,
    create_execution,
    lock_state,
    require_owner,
    utcnow,
)


def test_contract_rejects_native_events_and_unknown_fields():
    base = {"event_id": str(uuid4()), "owner_epoch": 1, "kind": "heartbeat"}
    assert RuntimeEventIn(**base).kind == "heartbeat"
    for bad in ({**base, "kind": "agent_end"}, {**base, "command": "abort"},
                {**base, "owner_epoch": 0}):
        with pytest.raises(ValidationError):
            RuntimeEventIn(**bad)


@pytest.mark.asyncio
async def test_shared_execution_and_terminal_new_execution(session, instance_factory):
    inst = await instance_factory()
    a = await create_execution(session, inst.id, root_turn_id=str(uuid4()))
    b = await create_execution(session, inst.id, root_turn_id=str(uuid4()))
    assert a.id == b.id
    a.status = "completed"
    await session.flush()
    c = await create_execution(session, inst.id)
    assert c.id != a.id
    assert len(list((await session.scalars(select(InstanceExecution))).all())) == 2


@pytest.mark.asyncio
async def test_event_order_replay_and_redaction(session, instance_factory):
    inst = await instance_factory()
    run = await create_execution(session, inst.id)
    event_id = str(uuid4())
    first, created = await append_event(session, run, source_event_id=event_id,
                                       kind="chat.response.chunk", payload={"token": "hello", "api_key": "hidden"})
    assert created and first.sequence == 1
    replay, created = await append_event(session, run, source_event_id=event_id,
                                        kind="chat.response.chunk", payload={"token": "ignored"})
    assert not created and replay.id == first.id
    second, _ = await append_event(session, run, source_event_id=str(uuid4()), kind="runtime.usage", payload={})
    assert second.sequence == 2
    assert first.payload == {"token": "hello", "api_key": "***"}
    assert len(list((await session.scalars(select(ExecutionEvent))).all())) == 2


@pytest.mark.asyncio
async def test_live_owner_cannot_be_replaced(session, instance_factory):
    inst = await instance_factory()
    owner = str(uuid4())
    state = await claim_owner(session, inst.id, owner, ["pause", "interrupt"])
    assert state.owner_epoch == 1
    require_owner(state, 1, owner_id=owner)
    with pytest.raises(ConflictError):
        await claim_owner(session, inst.id, str(uuid4()), [])
    state = await claim_owner(session, inst.id, owner, [])
    assert state.owner_epoch == 1


@pytest.mark.asyncio
async def test_expired_lease_does_not_allow_blind_reexecution(session, instance_factory):
    inst = await instance_factory()
    state = await claim_owner(session, inst.id, str(uuid4()), [])
    run = await create_execution(session, inst.id)
    state.owner_expires_at = utcnow() - timedelta(seconds=1)
    await session.flush()
    with pytest.raises(ConflictError):
        require_owner(state, 1)
    with pytest.raises(ConflictError):
        await claim_owner(session, inst.id, str(uuid4()), [])
    state = await claim_owner(session, inst.id, str(uuid4()), [], previous_owner_stopped=True)
    assert state.owner_epoch == 2
    await session.refresh(run)
    assert run.status == "recovering"
    with pytest.raises(ConflictError):
        require_owner(state, 1)


@pytest.mark.asyncio
async def test_deleted_state_is_not_reused(session, instance_factory):
    inst = await instance_factory()
    state = await lock_state(session, inst.id)
    state.soft_delete()
    await session.flush()
    replacement = await lock_state(session, inst.id)
    assert replacement.id != state.id


@pytest.mark.asyncio
async def test_competing_transactions_share_one_execution(session, instance_factory):
    inst = await instance_factory()
    await session.commit()
    factory = async_sessionmaker(session.bind, expire_on_commit=False)

    async def submit():
        async with factory() as db:
            run = await create_execution(db, inst.id, root_turn_id=str(uuid4()))
            await db.commit()
            return run.id

    ids = await asyncio.gather(submit(), submit())
    assert ids[0] == ids[1]


@pytest.mark.asyncio
async def test_status_first_read_and_owner_claim_share_creation_mutex(session, instance_factory, db_url):
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.api.v1.harness import _ensure_loop_state

    inst = await instance_factory()
    await session.commit()
    engine = create_async_engine(db_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def status():
        async with factory() as db:
            row = await _ensure_loop_state(inst.id, db)
            await db.commit()
            return row.id

    async def claim():
        async with factory() as db:
            row = await claim_owner(db, inst.id, str(uuid4()), ['interrupt'])
            await db.commit()
            return row.id

    try:
        results = await asyncio.gather(status(), claim(), status())
        assert len(set(results)) == 1
    finally:
        await engine.dispose()
