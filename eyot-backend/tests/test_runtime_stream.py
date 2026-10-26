"""Committed output replay, independent readers and stable transcript pagination."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import EyotError
from app.core.inject_queue import enqueue_inject
from app.models.composer_message import ComposerMessage
from app.services.composer_transcript import list_composer_messages, message_cursor
from app.services.execution_store import append_event, create_execution
from app.services.runtime_stream import durable_stream, read_events, stream_input


@pytest.mark.asyncio
async def test_two_subscribers_replay_same_committed_output_after_restart(session, instance_factory, monkeypatch):
    inst = await instance_factory()
    turn = str(uuid4())
    item = await enqueue_inject(session, instance_id=inst.id, kind='collab_inject', delivery_mode='wake',
                                payload={'text': 'task'}, turn_id=turn)
    run = await create_execution(session, inst.id, root_turn_id=turn)
    item.execution_id = run.id
    for kind, payload in [('chat.response.chunk', {'token': 'a'}), ('chat.response.chunk', {'token': 'b'}),
                          ('chat.response.done', {'text': 'ab', 'status': 'completed'})]:
        await append_event(session, run, source_event_id=str(uuid4()), kind=kind,
                           payload={'type': kind, 'turn_id': turn, **payload})
    run.status = 'completed'
    await session.commit()
    monkeypatch.setattr('app.services.runtime_stream.get_session_factory',
                        lambda: async_sessionmaker(session.bind, expire_on_commit=False))
    async def allowed(*args):
        return True
    monkeypatch.setattr('app.core.stream_authorization.stream_access_allowed', allowed)
    async def disconnected():
        return False
    request = SimpleNamespace(headers={}, is_disconnected=disconnected)
    async def collect(after=0):
        return [part async for part in durable_stream(inst.workspace_id, turn, request, 'synthetic',
                                                      run.id if after else None, after)]
    first, second = await collect(), await collect()
    assert first == second
    assert 'id: '+run.id+':1' in first[1]
    replay = await collect(1)
    assert '"token": "a"' not in ''.join(replay)
    assert '"token": "b"' in ''.join(replay) and 'chat_response_done' in ''.join(replay)
    # An Instance from another workspace cannot resolve this turn.
    sibling = await instance_factory()
    with pytest.raises(EyotError):
        await stream_input(session, sibling.workspace_id, turn)


@pytest.mark.asyncio
async def test_expired_history_returns_snapshot_and_ahead_cursor_is_rejected(session, instance_factory):
    inst = await instance_factory()
    run = await create_execution(session, inst.id)
    row, _ = await append_event(session, run, source_event_id=str(uuid4()), kind='chat.response.chunk',
                                 payload={'token':'saved'})
    run.reply_text = 'saved'
    row.soft_delete()
    await session.flush()
    with pytest.raises(EyotError) as raised:
        await read_events(session, run, 0)
    assert raised.value.status_code == 410
    assert raised.value.details['snapshot']['text'] == 'saved'
    with pytest.raises(EyotError):
        await read_events(session, run, 200)


@pytest.mark.asyncio
async def test_authorization_is_rechecked_between_replay_frames(session, instance_factory, monkeypatch):
    inst = await instance_factory()
    turn = str(uuid4())
    item = await enqueue_inject(session, instance_id=inst.id, kind='collab_inject', delivery_mode='wake',
                                payload={}, turn_id=turn)
    run = await create_execution(session, inst.id, root_turn_id=turn)
    item.execution_id = run.id
    for token in ['first','must not leak']:
        await append_event(session, run, source_event_id=str(uuid4()), kind='chat.response.chunk',
                           payload={'type':'chat.response.chunk','token': token})
    await session.commit()
    monkeypatch.setattr('app.services.runtime_stream.get_session_factory',
                        lambda: async_sessionmaker(session.bind, expire_on_commit=False))
    calls = 0
    async def allowed(*args):
        nonlocal calls
        calls += 1
        return calls < 3
    monkeypatch.setattr('app.core.stream_authorization.stream_access_allowed', allowed)
    async def disconnected():
        return False
    chunks = [part async for part in durable_stream(inst.workspace_id, turn,
        SimpleNamespace(headers={}, is_disconnected=disconnected), 'synthetic', None, 0)]
    assert 'first' in ''.join(chunks) and 'must not leak' not in ''.join(chunks)


@pytest.mark.asyncio
async def test_transcript_beyond_500_uses_latest_page_and_stable_ties(session, workspace_factory):
    from app.services.execution_store import utcnow
    workspace = await workspace_factory()
    stamp = utcnow()
    session.add_all([ComposerMessage(namespace_id=workspace.namespace_id, workspace_id=workspace.id,
        role='user', content=str(index), created_at=stamp) for index in range(607)])
    await session.flush()
    expected = list(await session.scalars(select(ComposerMessage.id).order_by(ComposerMessage.created_at,
                                                                             ComposerMessage.id)))
    cursor, ids = None, []
    while True:
        page = await list_composer_messages(session, workspace.id, limit=200, before=cursor)
        if not page:
            break
        ids = [row.id for row in page] + ids
        cursor = message_cursor(page[0])
    assert ids == expected and len(set(ids)) == 607
