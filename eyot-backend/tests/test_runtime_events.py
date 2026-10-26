"""Database-backed controls, facts, reports and safe recovery without pi."""
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError
from app.core.inject_queue import enqueue_inject
from app.models.execution import ExecutionEvent, RuntimeCheckpoint
from app.models.memory import Memory
from app.schemas.runtime import RuntimeEventIn
from app.services.execution_store import claim_owner, create_execution, utcnow
from app.services.runtime_controls import control_receipt, pending_controls, request_control
from app.services.runtime_coordinator import breaker_reason, recovery_message
from app.services.runtime_events import ingest_event, ingest_output
from app.services.runtime_queue import claim_inputs, input_receipt
from app.services.runtime_reports import append_experience, save_report


async def fixture(session, instance_factory):
    inst = await instance_factory()
    state = await claim_owner(session, inst.id, str(uuid4()), ['pause', 'resume', 'interrupt', 'restore'])
    state.runtime_ready = True
    await session.flush()
    run = await create_execution(session, inst.id, root_turn_id=str(uuid4()))
    await fact(session, inst, state, run, 'execution.started')
    return inst, state, run


async def fact(db, inst, state, run, kind, data=None, event_id=None):
    return await ingest_event(db, inst.id, RuntimeEventIn(event_id=event_id or uuid4(),
        owner_epoch=state.owner_epoch, execution_id=run.id, kind=kind, data=data or {}))


@pytest.mark.asyncio
async def test_control_does_not_mutate_observation_before_application(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    row = await request_control(session, inst.id, 'pause', idempotency_key='once')
    assert state.loop_status == 'running' and not row.confirmed
    assert (await request_control(session, inst.id, 'pause', idempotency_key='once')).id == row.id
    assert len(await pending_controls(session, inst.id, state.owner_epoch)) == 1
    await control_receipt(session, state, row.id, 'control.accepted', {})
    assert state.loop_status == 'running' and row.status == 'accepted'
    await control_receipt(session, state, row.id, 'control.applied', {})
    assert state.loop_status == run.status == 'paused' and row.confirmed
    resume = await request_control(session, inst.id, 'resume')
    await pending_controls(session, inst.id, state.owner_epoch)
    await control_receipt(session, state, resume.id, 'control.applied', {})
    assert run.status == 'running' and run.paused_at is None


@pytest.mark.asyncio
async def test_interrupt_supersedes_pending_pause_and_terminalizes(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    pause = await request_control(session, inst.id, 'pause')
    interrupt = await request_control(session, inst.id, 'interrupt')
    assert pause.status == 'failed'
    await pending_controls(session, inst.id, state.owner_epoch)
    with pytest.raises(ConflictError):
        await control_receipt(session, state, pause.id, 'control.applied', {})
    await control_receipt(session, state, interrupt.id, 'control.applied', {'stopped': True})
    assert run.status == 'interrupted' and state.loop_status == 'interrupted'


@pytest.mark.asyncio
async def test_accepted_control_timeout_stays_unconfirmed(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    row = await request_control(session, inst.id, 'pause')
    await pending_controls(session, inst.id, state.owner_epoch)
    await control_receipt(session, state, row.id, 'control.accepted', {})
    row.expires_at = utcnow() - timedelta(seconds=1)
    await session.flush()
    assert await pending_controls(session, inst.id, state.owner_epoch) == []
    assert row.status == 'accepted' and not row.confirmed and run.status == 'running'
    assert row.error_code == 'runtime.control_unconfirmed'
    await control_receipt(session, state, row.id, 'control.applied', {})
    assert row.confirmed and row.error_code is None and run.status == 'paused'


@pytest.mark.asyncio
async def test_output_and_terminal_are_durable_and_deduplicated(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    event_id = str(uuid4())
    args = dict(event_id=event_id, owner_epoch=state.owner_epoch, execution_id=run.id,
                kind='chat.response.chunk', payload={'token': 'real text'})
    first = await ingest_output(session, inst.id, **args)
    assert await ingest_output(session, inst.id, **args) == first
    assert run.reply_text == 'real text'
    await fact(session, inst, state, run, 'report', {'outcome': 'ok', 'changes': ['observed work']})
    result = await fact(session, inst, state, run, 'execution.settled')
    assert result['terminal'] and run.status == 'completed'
    await ingest_output(session, inst.id, **{**args, 'event_id': str(uuid4())})
    assert run.reply_text == 'real text'
    memories = list(await session.scalars(select(Memory).where(Memory.source_execution_id == run.id)))
    assert len(memories) == 1 and memories[0].content == 'observed work'
    events = list(await session.scalars(select(ExecutionEvent).where(ExecutionEvent.execution_id == run.id)))
    assert [r.sequence for r in events] == list(range(1, len(events) + 1))


@pytest.mark.asyncio
async def test_missing_report_has_one_continuation_then_fails(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    event_id = uuid4()
    first = await fact(session, inst, state, run, 'execution.settled', event_id=event_id)
    assert first['needs_report'] and run.status == 'finalizing'
    replay = await fact(session, inst, state, run, 'execution.settled', event_id=event_id)
    assert replay['needs_report'] and run.report_attempts == 1
    second = await fact(session, inst, state, run, 'execution.settled')
    assert second['terminal'] and run.error_code == 'runtime.report_missing'


@pytest.mark.asyncio
async def test_later_applied_input_invalidates_report(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    await save_report(session, run, str(uuid4()), {'outcome': 'ok', 'changes': ['first']})
    item = await enqueue_inject(session, instance_id=inst.id, kind='collab_inject', delivery_mode='soft_inject',
                                payload={'text': 'second'})
    await claim_inputs(session, inst.id, state.owner_epoch)
    assert (await fact(session, inst, state, run, 'execution.settled'))['waiting_for_inputs']
    await input_receipt(session, inst.id, state.owner_epoch, item.id, 'applied')
    assert (await fact(session, inst, state, run, 'execution.settled'))['needs_report']


@pytest.mark.asyncio
async def test_usage_is_unknown_until_real_fact_and_monotonic(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    assert run.token_total is None and run.usage_kind == 'unknown'
    await fact(session, inst, state, run, 'usage', {'total_tokens': 7, 'kind': 'actual'})
    await fact(session, inst, state, run, 'usage', {'total_tokens': 3, 'kind': 'actual'})
    assert run.token_total == 7
    await fact(session, inst, state, run, 'phase', {'phase': 'provider'})
    await fact(session, inst, state, run, 'phase', {'phase': 'provider'})
    assert run.continuation_count == 1


@pytest.mark.asyncio
async def test_four_breakers_use_running_metrics_and_exclude_pause(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    run.continuation_count = state.max_continuations
    assert breaker_reason(run, state) == 'max_continuations'
    run.continuation_count = 0
    run.token_total = state.max_token_estimate
    assert breaker_reason(run, state) == 'token_budget'
    run.token_total = None
    run.started_at = utcnow() - timedelta(seconds=state.max_wall_clock_seconds + 2)
    assert breaker_reason(run, state) == 'wall_clock'
    run.started_at = utcnow()
    run.last_progress_at = utcnow() - timedelta(seconds=state.idle_timeout_seconds + 2)
    assert breaker_reason(run, state) == 'idle_timeout'
    run.status = 'paused'
    assert breaker_reason(run, state) is None


@pytest.mark.asyncio
async def test_memory_append_is_idempotent_and_shared_by_entity(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    operation = str(uuid4())
    first = await append_experience(session, inst.id, run.id, operation, {'content': 'lesson learned'})
    assert (await append_experience(session, inst.id, run.id, operation, {'content': 'retry'})).id == first.id
    sibling = await instance_factory(entity_id=inst.entity_id)
    from app.api.v1.runtime_internal import memory_page
    assert (await memory_page(session, sibling.entity_id))['items'][0]['content'] == 'lesson learned'


@pytest.mark.asyncio
async def test_recovery_requires_safe_checkpoint_and_no_unknown_tool_phase(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    await fact(session, inst, state, run, 'checkpoint', {'boulder': {'todos': []}, 'phase': 'safe',
        'restore_ref': {'opaque': 'adapter-private'}, 'checksum': 'a' * 64})
    run.status = 'recovering'
    await session.flush()
    recovery = await recovery_message(session, run, state)
    assert recovery['action'] == 'restore' and recovery['checksum'] == 'a' * 64
    run.result = {**run.result, '_phase': 'tools'}
    await session.flush()
    assert await recovery_message(session, run, state) is None
    assert run.status == 'failed' and run.error_code == 'runtime.recovery_unsafe'
    assert len(list(await session.scalars(select(RuntimeCheckpoint)))) == 1


@pytest.mark.asyncio
async def test_unsupported_control_fails_without_claiming_application(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    row = await request_control(session, inst.id, "snapshot")
    assert await pending_controls(session, inst.id, state.owner_epoch) == []
    assert row.status == "failed" and not row.confirmed
    assert row.error_code == "runtime.operation_unsupported"
    assert state.loop_status == "running"


@pytest.mark.asyncio
async def test_recovery_preserves_usage_and_requires_declared_support(session, instance_factory):
    inst, state, run = await fixture(session, instance_factory)
    await fact(session, inst, state, run, "usage", {"total_tokens": 123, "kind": "actual"})
    await fact(session, inst, state, run, "checkpoint", {"boulder": {"todos": []}, "phase": "safe",
        "restore_ref": {"opaque": "adapter-private"}, "checksum": "a" * 64})
    run.status = "recovering"
    await session.flush()
    assert (await recovery_message(session, run, state))["total_tokens"] == 123
    state.runtime_support = {"operations": ["interrupt"]}
    await session.flush()
    assert await recovery_message(session, run, state) is None
    assert run.status == "failed" and run.error_code == "runtime.operation_unsupported"
