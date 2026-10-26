import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { RuntimeJournal } from '../src/runtime-journal.js';
import { RuntimeSession } from '../src/runtime-session.js';
import type { ExecutorAdapter, ExecutorServices, RuntimeInput, RuntimeControl } from '../src/runtime-contract.js';
import { makeMessage, type TunnelMessage } from '../src/protocol.js';

class IndependentExecutor implements ExecutorAdapter {
  readonly support = ['pause','resume','interrupt'];
  ready = true;
  services!: ExecutorServices;
  inputs: RuntimeInput[] = [];
  controls: RuntimeControl[] = [];
  async initialize(services: ExecutorServices) { this.services = services; }
  async applyInput(input: RuntimeInput) { this.inputs.push(input); }
  async applyControl(control: RuntimeControl) {
    this.controls.push(control);
    await this.services.fact({ kind: 'control.applied', control_request_id: control.control_request_id });
  }
  async close() { this.ready = false; }
}

const delay = () => new Promise(resolve => setTimeout(resolve, 25));
test('a non-pi executor uses the same lease, receipts and durable replay contract', async () => {
  const root = mkdtempSync(join(tmpdir(), 'eyot-contract-'));
  const adapter = new IndependentExecutor();
  const sent: TunnelMessage[] = [];
  const journal = new RuntimeJournal(root);
  let session: RuntimeSession;
  let transport = true;
  session = new RuntimeSession(adapter, journal, message => {
    if (!transport) return false;
    sent.push(message);
    setImmediate(() => { void session.handle({ ...makeMessage('runtime.ack', {
      ok: true, lease_expires_at: new Date(Date.now()+30000).toISOString(),
    }), reply_to: message.id }); });
    return true;
  }, async () => ({}));
  try {
    await session.authenticate({ contract_version: 2, owner_epoch: 1, lease_expires_at: new Date(Date.now()+30000).toISOString() });
    const input: RuntimeInput = { input_id: crypto.randomUUID(), input_sequence: 1, execution_id: crypto.randomUUID(),
      owner_epoch: 1, delivery_mode: 'wake', kind: 'collab_inject', payload: { text: 'task' },
      expires_at: new Date(Date.now()+3600000).toISOString() };
    await session.handle(makeMessage('chat.request', input as unknown as Record<string, unknown>));
    await delay();
    assert.equal(adapter.inputs.length, 1);
    assert.ok(sent.some(m => m.payload.kind === 'input.accepted'));
    assert.ok(!sent.some(m => m.payload.kind === 'input.applied'));
    await adapter.services.fact({ kind: 'input.applied', input_id: input.input_id, execution_id: input.execution_id! });
    await session.handle(makeMessage('chat.request', input as unknown as Record<string, unknown>));
    await delay();
    assert.equal(adapter.inputs.length, 1);
    transport = false;
    const publication = session.output('chat.response.chunk', input.execution_id!, { token: 'persisted' });
    assert.equal(new RuntimeJournal(root).state.outbox.length, 1);
    transport = true;
    await session.authenticate({ contract_version: 2, owner_epoch: 1, lease_expires_at: new Date(Date.now()+30000).toISOString() });
    await publication;
    assert.equal(new RuntimeJournal(root).state.outbox.length, 0);
    const notification = { ...input, input_id: crypto.randomUUID(), execution_id: null, delivery_mode: 'notify' };
    await session.handle(makeMessage('chat.request', notification));
    await delay();
    assert.equal(adapter.inputs.length, 1);
    assert.ok(sent.some(m => m.payload.kind === 'input.recorded'));
    await session.handle(makeMessage('control', { action: 'pause', owner_epoch: 1, control_request_id: crypto.randomUUID() }));
    assert.equal(adapter.controls.length, 1);
  } finally { await session.close(); await delay(); rmSync(root, { recursive: true, force: true }); }
});

test('a rejected acknowledgement never becomes application and lease loss fences the executor', async () => {
  const root = mkdtempSync('/tmp/eyc-');
  const adapter = new IndependentExecutor();
  let session: RuntimeSession;
  const sent: TunnelMessage[] = [];
  let reject = false;
  session = new RuntimeSession(adapter, new RuntimeJournal(root), message => {
    sent.push(message);
    setImmediate(() => { void session.handle({ ...makeMessage('runtime.ack', {
      ok: !reject, error_code: reject ? 'runtime.owner_stale' : undefined,
      lease_expires_at: new Date(Date.now()+30000).toISOString(),
    }), reply_to: message.id }); });
    return true;
  }, async () => ({}));
  try {
    await session.authenticate({ contract_version: 2, owner_epoch: 1, lease_expires_at: new Date(Date.now()+30000).toISOString() });
    reject = true;
    await assert.rejects(session.fact({ kind: 'phase', execution_id: crypto.randomUUID(), data: { phase: 'provider' } }), /owner_stale/);
    await delay();
    assert.equal(adapter.ready, false);
    assert.equal(session.ready, false);
    assert.ok(sent.some(m => m.payload.kind === 'owner.stopped'));
  } finally { await session.close(); await delay(); rmSync(root, { recursive: true, force: true }); }
});

test('offline fencing replays stop proof before initializing a replacement executor', async () => {
  const root = mkdtempSync('/tmp/eyc-');
  const adapter = new IndependentExecutor();
  let starts = 0;
  adapter.initialize = async services => { starts++; adapter.services = services; adapter.ready = true; };
  const journal = new RuntimeJournal(root);
  const sent: TunnelMessage[] = [];
  let session: RuntimeSession;
  let reconnects = 0;
  session = new RuntimeSession(adapter, journal, message => {
    sent.push(message);
    setImmediate(() => void session.handle({ ...makeMessage('runtime.ack', {
      ok: true, lease_expires_at: new Date(Date.now()+30000).toISOString(),
    }), reply_to: message.id }));
    return true;
  }, async () => ({}), () => { reconnects++; });
  const auth = (epoch: number) => session.authenticate({ contract_version: 2, owner_epoch: epoch,
    lease_expires_at: new Date(Date.now()+30000).toISOString() });
  try {
    await auth(1);
    session.disconnect();
    await session.reconcile();
    assert.equal(adapter.ready, false);
    assert.ok(new RuntimeJournal(root).state.outbox.some(m => m.payload.kind === 'owner.stopped'));
    await auth(1);
    assert.equal(starts, 1, 'replacement started before the old stop proof was acknowledged');
    assert.equal(session.ready, false);
    await delay();
    assert.equal(reconnects, 1);
    await auth(2);
    assert.equal(starts, 2);
    assert.equal(session.ready, true);
  } finally { await session.close(); await delay(); rmSync(root, { recursive: true, force: true }); }
});
