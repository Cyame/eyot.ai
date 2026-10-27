import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import { once } from 'node:events';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { assetHash, materializeAssets, type AssetBundle } from '../src/capability-assets.js';
import { PiAdapter } from '../src/pi-adapter.js';
import { RuntimeJournal } from '../src/runtime-journal.js';
import { RuntimeSession } from '../src/runtime-session.js';
import { makeMessage, type TunnelMessage } from '../src/protocol.js';

async function until(check: () => unknown, message: string) {
  const end = Date.now() + 20000;
  while (!check()) { if (Date.now() > end) throw new Error(message); await new Promise(r => setTimeout(r, 20)); }
}

test('real pi observes inputs, pauses after tools, resumes and reports in one execution', { timeout: 45000 }, async () => {
  const root = mkdtempSync('/tmp/eyp-');
  const bodies: any[] = [];
  const facts: TunnelMessage[] = [];
  const tools: string[] = [];
  let releaseWrite!: () => void;
  const writeBarrier = new Promise<void>(resolve => { releaseWrite = resolve; });
  let requestNumber = 0;
  const upstream = http.createServer((req, res) => {
    let body = '';
    req.on('data', data => { body += data; });
    req.on('end', () => {
      bodies.push(JSON.parse(body));
      requestNumber++;
      const calls = requestNumber === 1 ? [
        ['asset-echo', { value: 'real asset invocation' }],
        ['asset-mcp__echo', { value: 'real mcp invocation' }],
        ['asset-lsp__query', { operation: 'diagnostics', path: 'sample.ts' }],
        ['hub_read', { refs: [{ scope: 'hub', path: 'shared/input.md' }] }],
        ['hub_write', { scope: 'shared', path: 'result.md', content: 'observed output' }],
      ] : requestNumber === 2 ? [
        ['memory_read', {}], ['topology_status', {}],
        ['checkpoint', { todos: [{ text: 'actual write', status: 'completed', completion_note: 'wrote result.md' }] }],
        ['report_event', { outcome: 'ok', tldr: '实际完成', changes: ['wrote result.md'], validation: ['read back bytes'] }],
      ] : requestNumber === 5 ? [['bash', { command: `node -e "require('fs').writeFileSync('${join(root,'child.pid')}',String(process.pid));setInterval(()=>{},1000)"` }]] : [];
      res.writeHead(200, { 'Content-Type': 'text/event-stream' });
      const send = (data: unknown) => res.write(`data: ${JSON.stringify(data)}\n\n`);
      const tool_calls = calls.map(([name, args], index) => ({ index, id: `call_${requestNumber}_${index}`, type: 'function',
        function: { name, arguments: JSON.stringify(args) } }));
      send({ id: `message_${requestNumber}`, object: 'chat.completion.chunk', created: 1, model: 'fixture',
        choices: [{ index: 0, delta: { role: 'assistant', ...(calls.length ? { tool_calls } : { content: 'real result' }) }, finish_reason: null }] });
      send({ id: `message_${requestNumber}`, object: 'chat.completion.chunk', created: 1, model: 'fixture',
        choices: [{ index: 0, delta: {}, finish_reason: calls.length ? 'tool_calls' : 'stop' }],
        usage: { prompt_tokens: 5, completion_tokens: 3, total_tokens: 8 } });
      res.end('data: [DONE]\n\n');
    });
  });
  upstream.listen(0, '127.0.0.1'); await once(upstream, 'listening');
  const port = (upstream.address() as any).port;
  writeFileSync(join(root, 'sample.ts'), 'const value = 1');
  const bundle: AssetBundle = {schema_version: 1, content_hash: '', configuration_hash: 'test-config', assets: [
    {name:'guide',type:'skill',description:'Use the fixture guide',required_knowledge:[],config:{body:'Read references/guide.md',files:{'references/guide.md':'real skill resource'}}},
    {name:'asset-echo',type:'tool',description:'Echo a value',required_knowledge:[],config:{command:process.execPath,args:['-e',"process.stdin.on('data',d=>process.stdout.write(d))"],input_schema:{type:'object',properties:{value:{type:'string'}},required:['value']}}},
    {name:'asset-mcp',type:'mcp',description:'MCP fixture',required_knowledge:[],config:{command:process.execPath,args:[fileURLToPath(new URL('./fixtures/asset-mcp.mjs',import.meta.url))]}},
    {name:'asset-lsp',type:'lsp',description:'LSP fixture',required_knowledge:[],config:{command:process.execPath,args:[fileURLToPath(new URL('./fixtures/asset-lsp.mjs',import.meta.url))]}},
  ]};
  bundle.content_hash = assetHash(bundle);
  const assetDirectory = materializeAssets(root,bundle);
  const environment = {
    EYOT_ASSET_DIRECTORY: assetDirectory,
    PI_CODING_AGENT_DIR: join(root, 'agent'), PI_SKIP_VERSION_CHECK: '1', PI_PROVIDER: 'fixture', PI_MODEL: 'fixture',
    EYOT_PROVIDER_API_KEY: 'synthetic-key', EYOT_PI_PROXY_JSON: '{}', EYOT_PI_VERIFY_SSL: 'true',
    EYOT_PI_MODELS_JSON: JSON.stringify({ providers: { fixture: { baseUrl: `http://127.0.0.1:${port}/v1`,
      api: 'openai-completions', apiKey: '$EYOT_PROVIDER_API_KEY', authHeader: true,
      models: [{ id: 'fixture', input: ['text'], maxTokens: 1024, contextWindow: 16384 }] } } }),
  };
  const journal = new RuntimeJournal(join(root, '.eyot'));
  const adapter = new PiAdapter(root, environment,
    fileURLToPath(new URL('../node_modules/.bin/pi', import.meta.url)), journal);
  let session: RuntimeSession;
  session = new RuntimeSession(adapter, journal, message => {
    facts.push(message);
    const result = message.payload.kind === 'execution.settled' ? { terminal: true, status: 'completed' } : {};
    setImmediate(() => { void session.handle({ ...makeMessage('runtime.ack', {
      ok: true, lease_expires_at: new Date(Date.now()+30000).toISOString(), ...result,
    }), reply_to: message.id }); });
    return true;
  }, async (path, body) => {
    if (path.endsWith('/context')) return { memory: { items: [{ content: 'prior observed lesson' }] } };
    const tool = body as any;
    tools.push(tool.name);
    if (tool.name === 'hub_write') { await writeBarrier; writeFileSync(join(root, 'result.md'), tool.arguments.content); }
    return tool.name === 'hub_read' ? { files: [{ content: 'source bytes' }] } : { ok: true };
  });
  const execution_id = crypto.randomUUID();
  const firstId = crypto.randomUUID();
  const secondId = crypto.randomUUID();
  const input = (id: string, sequence: number) => makeMessage('chat.request', { input_id: id, input_sequence: sequence,
    execution_id, root_turn_id: crypto.randomUUID(), owner_epoch: 1, delivery_mode: sequence === 1 ? 'wake' : 'soft_inject',
    kind: 'collab_inject', payload: { text: sequence === 1 ? 'perform observed work' : 'additional instruction' },
    expires_at: new Date(Date.now()+3600000).toISOString() });
  const receipt = (id: string, status: string) => facts.some(m => m.payload.control_request_id === id && m.payload.kind === `control.${status}`);
  try {
    await session.authenticate({ contract_version: 2, owner_epoch: 1, lease_expires_at: new Date(Date.now()+30000).toISOString() });
    assert.ok(session.ready);
    await session.handle(input(firstId, 1));
    await until(() => tools.includes('hub_write'), 'tool did not start');
    assert.ok(facts.some(m => m.payload.kind === 'input.applied' && m.payload.input_id === firstId));
    const pause = crypto.randomUUID();
    await session.handle(makeMessage('control', { action: 'pause', owner_epoch: 1, execution_id, control_request_id: pause }));
    assert.ok(receipt(pause, 'accepted') && !receipt(pause, 'applied'));
    await session.handle(input(secondId, 2));
    releaseWrite();
    await until(() => receipt(pause, 'applied'), 'pause was not applied at tool batch boundary');
    assert.equal(readFileSync(join(root, 'result.md'), 'utf8'), 'observed output');
    assert.ok(facts.some(m => m.payload.kind === 'configuration.applied'));
    assert.ok(bodies[0].tools.some((tool: any) => tool.function.name === 'asset-echo'));
    assert.ok(bodies[0].tools.some((tool: any) => tool.function.name === 'asset-mcp__echo'));
    assert.ok(bodies[0].tools.some((tool: any) => tool.function.name === 'asset-lsp__query'));
    const beforeResume = requestNumber;
    await new Promise(r => setTimeout(r, 200));
    assert.equal(requestNumber, beforeResume, 'provider request escaped the pause barrier');
    const resume = crypto.randomUUID();
    await session.handle(makeMessage('control', { action: 'resume', owner_epoch: 1, execution_id, control_request_id: resume }));
    await until(() => facts.some(m => m.payload.kind === 'execution.settled'), 'execution did not settle');
    assert.ok(receipt(resume, 'applied'));
    assert.ok(tools.includes('report_event') && tools.includes('memory_read') && tools.includes('topology_status'));
    assert.ok(facts.some(m => m.payload.kind === 'input.applied' && m.payload.input_id === secondId));
    assert.ok(JSON.stringify(bodies[0]).includes('prior observed lesson'));
    assert.ok(bodies.slice(1).some(b => JSON.stringify(b).includes(secondId)));
    assert.equal(new Set(facts.filter(m => m.payload.execution_id).map(m => m.payload.execution_id)).size, 1);
    assert.ok(facts.some(m => m.payload.kind === 'checkpoint'));
    assert.ok(facts.some(m => m.type === 'chat.response.chunk' && m.payload.token === 'real result'));
    const checkpoint = facts.filter(m => m.payload.kind === 'checkpoint').at(-1)!.payload.data as any;
    await session.close();
    await session.authenticate({ contract_version: 2, owner_epoch: 2, lease_expires_at: new Date(Date.now()+30000).toISOString() });
    const previousSettled = facts.filter(m => m.payload.kind === 'execution.settled').length;
    await session.handle(makeMessage('control', { action: 'restore', owner_epoch: 2, execution_id,
      checkpoint_id: crypto.randomUUID(), ...checkpoint, total_tokens: 100 }));
    await until(() => facts.filter(m => m.payload.kind === 'execution.settled').length > previousSettled, 'native checkpoint did not continue');
    assert.equal(tools.filter(name => name === 'hub_write').length, 1, 'restoring repeated a completed effect');
    assert.ok(Number((facts.filter(m => m.payload.kind === 'usage').at(-1)!.payload.data as any).total_tokens) > 100);
    assert.ok(JSON.stringify(bodies.at(-1)).includes('wrote result.md'));
    await session.handle(makeMessage('chat.request', { ...input(crypto.randomUUID(), 3).payload,
      execution_id: crypto.randomUUID(), owner_epoch: 2 }));
    await until(() => existsSync(join(root, 'child.pid')), 'owned tool process did not start');
    const childPid = Number(readFileSync(join(root, 'child.pid'), 'utf8'));
    const interrupt = crypto.randomUUID();
    await session.handle(makeMessage('control', { action: 'interrupt', owner_epoch: 2, control_request_id: interrupt }));
    assert.ok(receipt(interrupt, 'applied'));
    assert.throws(() => process.kill(childPid, 0), /ESRCH/, 'interrupt left the owned tool running');
    const pausedExecution = crypto.randomUUID();
    const secondPause = crypto.randomUUID();
    await session.handle(makeMessage('control', { action: 'pause', owner_epoch: 2,
      control_request_id: secondPause }));
    await session.handle(makeMessage('chat.request', { ...input(crypto.randomUUID(), 4).payload,
      execution_id: pausedExecution, owner_epoch: 2 }));
    await until(() => facts.some(m => m.payload.kind === 'checkpoint'
      && m.payload.execution_id === pausedExecution), 'paused execution did not reach its native barrier');
    // Backend downtime expires the lease while a native hook is waiting. The
    // disconnected pi socket must not crash the Host before it journals proof.
    session.disconnect();
    await session.reconcile();
    assert.ok(new RuntimeJournal(join(root, '.eyot')).state.outbox.some(m =>
      m.payload.kind === 'owner.stopped' && m.payload.owner_epoch === 2));
    await session.authenticate({ contract_version: 2, owner_epoch: 2,
      lease_expires_at: new Date(Date.now()+30000).toISOString() });
    await new Promise(r => setTimeout(r, 100));
    assert.equal(session.ready, false, 'new pi started before stop proof was acknowledged');
    await session.authenticate({ contract_version: 2, owner_epoch: 3,
      lease_expires_at: new Date(Date.now()+30000).toISOString() });
    assert.ok(session.ready);
  } finally {
    releaseWrite(); await session.close(); await new Promise(r => setTimeout(r, 100));
    upstream.closeAllConnections(); upstream.close(); rmSync(root, { recursive: true, force: true });
  }
});
