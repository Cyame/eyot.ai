/** Managed pi extension: private hooks and tools, never a public wire protocol. */
import net from 'node:net';
import { registerAssets } from './asset-execution.js';

function request(payload, signal) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(process.env.EYOT_RUNTIME_SOCKET);
    let buffer = '';
    const abort = () => { socket.destroy(); reject(new Error('runtime.aborted')); };
    signal?.addEventListener('abort', abort, { once: true });
    socket.on('connect', () => socket.write(`${JSON.stringify(payload)}\n`));
    socket.on('data', chunk => {
      buffer += chunk.toString();
      const end = buffer.indexOf('\n');
      if (end < 0) return;
      try {
        const response = JSON.parse(buffer.slice(0, end));
        if (response.ok) resolve(response.result); else reject(new Error(response.error));
      } catch (error) { reject(error); }
      socket.end();
    });
    socket.on('error', reject);
    socket.on('close', () => { signal?.removeEventListener('abort', abort); if (!buffer) reject(new Error('runtime.host_unavailable')); });
  });
}
const text = { type: 'string' };
const strings = { type: 'array', items: text };
const ref = { type: 'object', properties: { scope: { type: 'string', enum: ['hub','instance'] }, path: text, label: text }, required: ['scope','path'] };
const toolSchemas = {
  hub_read: { properties: { refs: { type: 'array', items: ref, minItems: 1 } }, required: ['refs'] },
  hub_write: { properties: { scope: { type: 'string', enum: ['shared'] }, path: text, content: text }, required: ['scope','path','content'] },
  topology_status: { properties: {} },
  collab_send: { properties: { target_entity: text, text, tldr: text,
    delivery_mode: { type: 'string', enum: ['notify','soft_inject','wake'] },
    content_refs: { type: 'array', items: ref } }, required: ['target_entity','text','delivery_mode'] },
  report_event: { properties: { tldr: text, outcome: { type: 'string', enum: ['ok','blocked','failed'] },
    changes: strings, validation: strings, blockers: strings, content_refs: { type: 'array', items: ref } }, required: ['outcome'] },
  memory_read: { properties: { cursor: text } },
  memory_append: { properties: { kind: { type: 'string', enum: ['experience','lesson','decision','problem','notepad'] }, key: text, content: text }, required: ['content'] },
  checkpoint: { properties: { todos: { type: 'array', items: { type: 'object', properties: {
    id: text, text: text, status: { type: 'string', enum: ['pending','in_progress','completed','cancelled'] }, completion_note: text,
  }, required: ['status'] } }, plan_ref: text }, required: ['todos'] },
};
export default function managed(pi) {
  if (!process.env.EYOT_RUNTIME_SOCKET) throw new Error('runtime.managed_socket_missing');
  const session = ctx => ({ session_file: ctx.sessionManager.getSessionFile() });
  const snapshot = ctx => [ctx.sessionManager.getHeader(), ...ctx.sessionManager.getEntries()]
    .filter(Boolean).map(entry => JSON.stringify(entry)).join('\n') + '\n';
  const guard = async (payload, ctx) => {
    try { return await request({ ...payload, ...session(ctx) }, ctx.signal); }
    catch (error) {
      console.error('[managed] barrier failed', String(error));
      ctx.abort();
      // pi catches extension exceptions. Exit here so a failed authorization
      // barrier cannot fall through into a provider request or a tool effect.
      process.exit(75);
    }
  };
  let closeAssets;
  pi.on('session_start', async (_event, ctx) => {
    try {
      if (process.env.EYOT_ASSET_DIRECTORY && !closeAssets) {
        closeAssets = await registerAssets(pi, process.env.EYOT_ASSET_DIRECTORY, process.cwd());
      }
      await guard({ kind: 'ready' }, ctx);
    } catch {
      console.error('[managed] executable asset loading failed');
      process.exit(76);
    }
  });
  pi.on('session_shutdown', async () => { await closeAssets?.(); });
  pi.on('before_agent_start', async (_event, ctx) => {
    const context = await guard({ kind: 'memory' }, ctx);
    return { message: { customType: 'eyot_execution_context', display: false,
      content: `Eyot execution context and Entity memory:\n${JSON.stringify(context.memory)}\nUse hub_read for references and hub_write for shared deliverables. Inspect topology_status when collaboration matters. Record only observed experience with memory_append. Before finishing, call report_event with actual outcome, changes, validation, blockers and content_refs; tldr is at most 200 characters and is required for prose above 240 characters. checkpoint records your current todo plan; completed items require completion_note. Never claim that unperformed validation passed.` } };
  });
  pi.on('context', async (event, ctx) => {
    const input_ids = [];
    for (const message of event.messages) {
      if (message.role !== 'user') continue;
      const body = typeof message.content === 'string' ? message.content : (message.content || []).map(p => p.text || '').join('');
      for (const match of body.matchAll(/\[eyot_input:([a-f0-9-]{36})\]/g)) input_ids.push(match[1]);
    }
    await guard({ kind: 'context', input_ids, session_snapshot: snapshot(ctx) }, ctx);
  });
  pi.on('before_provider_request', async (_event, ctx) => { await guard({ kind: 'phase', phase: 'provider' }, ctx); });
  pi.on('tool_call', async (_event, ctx) => { await guard({ kind: 'phase', phase: 'tools' }, ctx); });
  pi.on('turn_end', async (_event, ctx) => { await guard({ kind: 'safe', session_snapshot: snapshot(ctx) }, ctx); });
  for (const [name, schema] of Object.entries(toolSchemas)) {
    pi.registerTool({ name, label: name, description: `Eyot ${name}; authenticated to this Instance and Workspace.`,
      parameters: { type: 'object', ...schema, additionalProperties: false },
      async execute(toolCallId, args, signal) {
        const result = await request({ kind: 'tool', name, operation_id: toolCallId, arguments: args }, signal);
        return { content: [{ type: 'text', text: JSON.stringify(result) }] };
      },
    });
  }
}
