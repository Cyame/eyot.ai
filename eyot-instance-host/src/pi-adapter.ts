/** pi-specific implementation of the neutral executor interface. */
import { chmodSync, closeSync, constants, mkdirSync, openSync, readFileSync, realpathSync } from 'node:fs';
import { createHash } from 'node:crypto';
import net from 'node:net';
import { join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { AssetBundle } from './capability-assets.js';
import { PiRpc, type PiEvent } from './pi-rpc.js';
import { durableWrite, RuntimeJournal } from './runtime-journal.js';
import type { ExecutorAdapter, ExecutorServices, RuntimeControl, RuntimeInput } from './runtime-contract.js';

type Active = { id: string; root?: string; busy: boolean; tokens: number; messageText: string; phase: string };

export class PiAdapter implements ExecutorAdapter {
  readonly support = ['pause', 'resume', 'interrupt', 'snapshot', 'status', 'restore', 'memory', 'report', 'hub'] as const;
  private services!: ExecutorServices;
  private pi: PiRpc | null = null;
  private server?: net.Server;
  private active: Active | null = null;
  private modelReady = false;
  private extensionReady = false;
  private sessionFile?: string;
  private nativeSnapshot?: Buffer;
  private boulder: Record<string, unknown> = { todos: [] };
  private pauseRequest?: RuntimeControl;
  private paused = false;
  private stopping = false;
  private releaseBarrier?: () => void;
  private memory: unknown;
  private restoring?: string;
  private readonly directory: string;
  private readonly socketPath: string;
  private readonly journal: RuntimeJournal;

  constructor(private readonly workspace: string, private readonly environment: NodeJS.ProcessEnv = {},
              private readonly piBin?: string, journal?: RuntimeJournal) {
    this.directory = join(workspace, '.eyot');
    this.socketPath = join(this.directory, 'runtime.sock');
    mkdirSync(join(this.directory, 'sessions'), { recursive: true, mode: 0o700 });
    mkdirSync(join(this.directory, 'checkpoints'), { recursive: true, mode: 0o700 });
    this.journal = journal || new RuntimeJournal(this.directory);
  }
  get ready(): boolean { return this.modelReady && this.extensionReady && !this.stopping; }

  async initialize(services: ExecutorServices): Promise<void> {
    this.services = services;
    if (!this.server) {
      // A stale Unix socket from a dead Host is replaced atomically by using a
      // fresh boot-specific socket, avoiding unlink of another live listener.
      const socket = `${this.socketPath}.${process.pid}`;
      this.server = net.createServer(connection => {
        let buffer = '';
        // Fencing kills pi while a hook may still be waiting at a pause
        // barrier. Its reset is local transport closure, not a Host failure;
        // the Host must stay alive to publish the confirmed stop receipt.
        connection.on('error', () => { connection.destroy(); });
        connection.on('data', chunk => {
          buffer += chunk.toString();
          if (buffer.length > 4 * 1024 * 1024) { connection.destroy(); return; }
          const end = buffer.indexOf('\n');
          if (end < 0) return;
          const line = buffer.slice(0, end); buffer = '';
          void (async () => {
            try { const result = await this.hook(JSON.parse(line)); connection.end(`${JSON.stringify({ ok: true, result })}\n`); }
            catch (error) { connection.end(`${JSON.stringify({ ok: false, error: String(error) })}\n`); }
          })();
        });
      });
      await new Promise<void>((yes, no) => { this.server!.once('error', no); this.server!.listen(socket, yes); });
      chmodSync(socket, 0o600);
    }
    await this.start();
  }

  private async start(): Promise<void> {
    if (this.pi?.running) return;
    this.stopping = false;
    this.modelReady = false;
    this.extensionReady = false;
    const assetDir = this.environment.EYOT_ASSET_DIRECTORY || process.env.EYOT_ASSET_DIRECTORY;
    const assetArgs: string[] = [];
    if (assetDir) {
      const bundle = JSON.parse(readFileSync(join(assetDir, 'bundle.json'), 'utf8')) as AssetBundle;
      for (const asset of bundle.assets) {
        if (asset.type === 'skill') assetArgs.push('--skill', join(assetDir, asset.name, 'SKILL.md'));
      }
    }
    this.pi = new PiRpc({ cwd: this.workspace, piBin: this.piBin, persistentSession: true,
      env: { ...this.environment, EYOT_RUNTIME_SOCKET: `${this.socketPath}.${process.pid}` },
      extraArgs: ['--approve', '--session-dir', join(this.directory, 'sessions'),
        '--extension', fileURLToPath(new URL('./managed-extension.mjs', import.meta.url)), ...assetArgs] });
    this.pi.on('event', event => { void this.nativeEvent(event).catch(() => this.abortUnsafe()); });
    this.pi.on('error', () => { void this.services.reconcile().catch(() => {}); });
    this.pi.on('exit', () => {
      this.modelReady = false;
      if (!this.stopping && this.active) {
        void this.pi?.stopGroup().then(() => this.services.reconcile()).catch(() => {});
      }
    });
    this.pi.start();
    const state = await this.pi.request({ type: 'get_state' });
    this.modelReady = Boolean((state.data as Record<string, unknown>)?.model);
    const deadline = Date.now() + 60000;
    while (this.pi.running && !this.extensionReady && Date.now() < deadline) await new Promise(r => setTimeout(r, 20));
    if (!this.ready) throw new Error('runtime.adapter_not_ready');
    if (assetDir) {
      const bundle = JSON.parse(readFileSync(join(assetDir, 'bundle.json'), 'utf8')) as AssetBundle;
      await this.services.fact({ kind: 'configuration.applied', data: {
        configuration_hash: bundle.configuration_hash, asset_hash: bundle.content_hash,
      } });
    }
  }

  async applyInput(input: RuntimeInput): Promise<void> {
    if (!input.execution_id || !this.services.hasLease()) throw new Error('runtime.owner_stale');
    if (!this.ready) await this.start();
    if (this.active && this.active.id !== input.execution_id) throw new Error('runtime.execution_conflict');
    if (!this.active) {
      this.active = { id: input.execution_id, root: input.root_turn_id, busy: false, tokens: 0, messageText: '', phase: 'safe' };
      this.boulder = { todos: [] };
      this.memory = await this.services.context();
      await this.services.fact({ kind: 'execution.started', execution_id: this.active.id });
    }
    const payload = { ...input.payload };
    const assetDirectory = this.environment.EYOT_ASSET_DIRECTORY || process.env.EYOT_ASSET_DIRECTORY;
    if (assetDirectory && typeof payload.cmd === 'string') {
      const bundle = JSON.parse(readFileSync(join(assetDirectory, 'bundle.json'), 'utf8')) as AssetBundle;
      const command = payload.cmd.replace(/^\//, '');
      const asset = bundle.assets.find(a => a.type === 'command' && a.name.replace(/^cmd-/, '') === command);
      if (asset) {
        payload.text = String(asset.config.template).replaceAll('{{args}}', String(payload.text || ''));
      }
    }
    const text = `[eyot_input:${input.input_id}]\n${JSON.stringify(payload)}\n[/eyot_input]`;
    const type = this.active.busy ? 'steer' : 'prompt';
    this.active.busy = true;
    await this.pi!.request({ type, message: text });
  }

  async applyControl(control: RuntimeControl): Promise<void> {
    if (control.expires_at && Date.parse(control.expires_at) <= Date.now()) return;
    if (control.action === 'restore') { await this.restore(control); return; }
    if (!control.control_request_id) throw new Error('runtime.control_invalid');
    const applied = this.journal.state.operations[`control:${control.control_request_id}`] === 'applied';
    if (applied) { await this.receipt(control, 'applied'); return; }
    if (this.pauseRequest?.control_request_id === control.control_request_id) return;
    await this.receipt(control, 'accepted');
    try {
      if (control.action === 'pause') {
        this.pauseRequest = control;
        if (!this.active?.busy) await this.safePoint();
        return;
      }
      if (control.action === 'resume') {
        this.paused = false;
        this.pauseRequest = undefined;
        this.releaseBarrier?.(); this.releaseBarrier = undefined;
      } else if (control.action === 'interrupt') {
        this.stopping = true;
        this.releaseBarrier?.(); this.releaseBarrier = undefined;
        await this.pi?.stopGroup();
        this.active = null;
        this.paused = false;
        this.pauseRequest = undefined;
        await this.receipt(control, 'applied', { stopped: true });
        await this.start();
        return;
      } else if (control.action === 'snapshot') {
        if (this.active?.busy && this.active.phase !== 'safe') {
          // A snapshot request waits for the same genuine safe point as pause.
          this.snapshotRequest = control;
          return;
        }
        await this.capture();
      } else if (control.action !== 'status') {
        throw new Error('runtime.operation_unsupported');
      }
      await this.receipt(control, 'applied', { boulder: this.boulder, ready: this.ready });
    } catch (error) {
      await this.receipt(control, 'failed', { error_code: String(error), confirmed: false });
    }
  }
  private snapshotRequest?: RuntimeControl;

  private async receipt(control: RuntimeControl, status: string, data: Record<string, unknown> = {}): Promise<void> {
    if (status === 'applied') {
      this.journal.state.operations[`control:${control.control_request_id}`] = 'applied';
      this.journal.save();
    }
    await this.services.fact({ kind: `control.${status}`, control_request_id: control.control_request_id, data });
  }

  private async hook(event: Record<string, any>): Promise<unknown> {
    if (event.kind === 'ready') { this.extensionReady = true; this.sessionFile = event.session_file; return {}; }
    if (!this.services.hasLease() || this.stopping) throw new Error('runtime.owner_stale');
    const active = this.active;
    if (event.session_file) this.sessionFile = event.session_file;
    if (typeof event.session_snapshot === 'string') this.nativeSnapshot = Buffer.from(event.session_snapshot);
    if (event.kind === 'context') {
      for (const id of event.input_ids || []) {
        const item = this.journal.state.inputs[id];
        if (item && item.execution_id === active?.id && item.status !== 'applied') {
          await this.services.fact({ kind: 'input.applied', input_id: id, execution_id: active?.id });
        }
      }
      await this.safePoint();
      return {};
    }
    if (event.kind === 'memory') return { memory: this.memory };
    if (!active) throw new Error('runtime.execution_unknown');
    if (event.kind === 'phase') {
      if (event.phase === 'provider') {
        // Pause may have arrived after context assembly but before HTTP.
        await this.safePoint();
      }
      active.phase = event.phase;
      await this.services.fact({ kind: 'phase', execution_id: active.id, data: { phase: event.phase } });
      return {};
    }
    if (event.kind === 'safe') { await this.safePoint(); return {}; }
    if (event.kind === 'tool') {
      if (event.name === 'checkpoint') {
        const todos = event.arguments?.todos;
        if (!Array.isArray(todos) || todos.some(t => !['pending','in_progress','completed','cancelled'].includes(t.status)
            || (t.status === 'completed' && !t.completion_note))
            || todos.filter(t => t.status === 'in_progress').length > 1) throw new Error('runtime.checkpoint_invalid');
        this.boulder = { ...event.arguments };
        durableWrite(join(this.directory, 'boulder.json'), JSON.stringify(this.boulder));
        return { saved: true, capture_pending_safe_point: true };
      }
      return this.services.tool(active.id, String(event.operation_id), event.name, event.arguments || {});
    }
    return {};
  }

  private async safePoint(): Promise<void> {
    const active = this.active;
    if (active) {
      active.phase = 'safe';
      await this.capture();
    }
    if (this.snapshotRequest) {
      await this.receipt(this.snapshotRequest, 'applied', { boulder: this.boulder });
      this.snapshotRequest = undefined;
    }
    if (this.pauseRequest && !this.paused) {
      this.paused = true;
      await this.receipt(this.pauseRequest, 'applied', { boulder: this.boulder });
    }
    if (this.paused && active?.busy) {
      await new Promise<void>(resolve => { this.releaseBarrier = resolve; });
      if (this.stopping || !this.services.hasLease()) throw new Error('runtime.owner_stale');
    }
  }

  private async capture(): Promise<void> {
    if (!this.active || (!this.sessionFile && !this.nativeSnapshot)) return;
    let content: Buffer;
    if (this.nativeSnapshot) content = this.nativeSnapshot;
    else {
      const path = this.safePath(this.sessionFile!, join(this.directory, 'sessions'));
      const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW);
      try { content = readFileSync(fd); } finally { closeSync(fd); }
    }
    const checksum = createHash('sha256').update(content).digest('hex');
    const name = `${crypto.randomUUID()}.jsonl`;
    durableWrite(join(this.directory, 'checkpoints', name), content);
    await this.services.fact({ kind: 'checkpoint', execution_id: this.active.id,
      data: { boulder: this.boulder, phase: 'safe', restore_ref: { session: name }, checksum } });
  }

  private safePath(path: string, root: string): string {
    const actual = realpathSync(resolve(path));
    if (!actual.startsWith(realpathSync(root) + sep)) throw new Error('runtime.checkpoint_path_invalid');
    return actual;
  }

  private async restore(control: RuntimeControl): Promise<void> {
    const key = String(control.checkpoint_id);
    if (this.restoring === key || (this.active?.id === control.execution_id && this.active?.busy)) return;
    this.restoring = key;
    try {
      const ref = control.restore_ref as { session?: string };
      if (!ref?.session || !/^[a-f0-9-]+\.jsonl$/.test(ref.session)) throw new Error('runtime.checkpoint_invalid');
      const path = this.safePath(join(this.directory, 'checkpoints', ref.session), join(this.directory, 'checkpoints'));
      const content = readFileSync(path);
      if (createHash('sha256').update(content).digest('hex') !== control.checksum) throw new Error('runtime.checkpoint_corrupt');
      const restored = join(this.directory, 'sessions', `${crypto.randomUUID()}.jsonl`);
      durableWrite(restored, content);
      if (!this.ready) await this.start();
      await this.pi!.request({ type: 'switch_session', sessionPath: restored });
      this.boulder = control.boulder as Record<string, unknown>;
      this.active = { id: String(control.execution_id), root: String(control.root_turn_id || ''), busy: true,
                      tokens: Number(control.total_tokens || 0), messageText: '', phase: 'safe' };
      this.memory = await this.services.context();
      await this.services.fact({ kind: 'execution.started', execution_id: this.active.id, data: { restored: true } });
      const additions = control.inputs || [];
      await this.pi!.request({ type: 'prompt', message:
        `Continue from the saved checkpoint. Do not repeat completed tool effects. Boulder: ${JSON.stringify(this.boulder)}. Additional applied inputs: ${JSON.stringify(additions)}` });
    } catch {
      await this.services.fact({ kind: 'recovery.required', execution_id: String(control.execution_id),
        data: { error_code: 'runtime.checkpoint_invalid' } });
    } finally { this.restoring = undefined; }
  }

  private async nativeEvent(event: PiEvent): Promise<void> {
    const active = this.active;
    if (!active || this.stopping) return;
    const ame = event.assistantMessageEvent as Record<string, any> | undefined;
    if (event.type === 'message_start' && (event.message as any)?.role === 'assistant') active.messageText = '';
    if (event.type === 'message_update' && ame?.type === 'text_delta' && ame.delta) {
      active.messageText += ame.delta;
      await this.services.output('chat.response.chunk', active.id, { token: ame.delta });
    } else if (event.type === 'message_update' && ame?.type?.startsWith('thinking_')) {
      await this.services.output('chat.response.activity', active.id, { kind: 'thinking',
        status: ame.type.slice(9), delta: ame.delta });
    } else if (String(event.type).startsWith('tool_execution_')) {
      await this.services.output('chat.response.activity', active.id, { kind: 'tool_use',
        status: String(event.type).slice(15), tool_name: event.toolName });
      if (event.type === 'tool_execution_end' && (event.result as any)?.details) {
        let observed = false;
        for (const result of (event.result as any).details.results || []) {
          const usage = result.usage;
          if (usage) {
            const total = (usage.input || 0) + (usage.output || 0) + (usage.cacheRead || 0) + (usage.cacheWrite || 0);
            if (total > 0) { active.tokens += total; observed = true; }
          }
        }
        if (observed) await this.services.fact({ kind: 'usage', execution_id: active.id,
          data: { total_tokens: active.tokens, kind: 'actual' } });
      }
    } else if (event.type === 'message_end' && (event.message as any)?.role === 'assistant') {
      const message = event.message as any;
      const text = (message.content || []).filter((p: any) => p.type === 'text').map((p: any) => p.text).join('');
      if (text.startsWith(active.messageText) && text.length > active.messageText.length) {
        await this.services.output('chat.response.chunk', active.id, { token: text.slice(active.messageText.length) });
      }
      if (message.usage) {
        active.tokens += Number(message.usage.totalTokens ?? ((message.usage.input || 0) + (message.usage.output || 0)
          + (message.usage.cacheRead || 0) + (message.usage.cacheWrite || 0)));
        if (active.tokens > 0) await this.services.fact({ kind: 'usage', execution_id: active.id,
          data: { total_tokens: active.tokens, kind: 'actual' } });
      }
      if (['error', 'aborted'].includes(message.stopReason)) this.nativeFailure = String(message.errorMessage || 'runtime.provider_failed');
    } else if (event.type === 'agent_settled') {
      active.busy = false;
      const result = await this.services.fact({ kind: this.nativeFailure ? 'execution.failed' : 'execution.settled',
        execution_id: active.id, data: this.nativeFailure ? { error_code: 'runtime.provider_failed', diagnostic: this.nativeFailure } : {} });
      this.nativeFailure = undefined;
      if (result.terminal) { this.active = null; return; }
      if (result.needs_report) {
        active.busy = true;
        await this.pi!.request({ type: 'prompt', message:
          'Finish this execution by calling report_event with the actual outcome, changes, validation, blockers and content_refs. Do not invent validation or repeat work.' });
      }
    }
  }
  private nativeFailure?: string;
  private abortUnsafe(): void { this.pi?.abort(); }
  async close(): Promise<void> {
    this.stopping = true;
    this.releaseBarrier?.(); this.releaseBarrier = undefined;
    await this.pi?.stopGroup();
    this.modelReady = false;
    this.active = null;
    if (this.server) { this.server.close(); this.server = undefined; }
  }
}
