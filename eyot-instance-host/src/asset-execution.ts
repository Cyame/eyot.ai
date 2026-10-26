/** Concrete process/MCP/LSP adapters; never part of Eyot's public protocol. */
import { spawn, spawnSync, type ChildProcessWithoutNullStreams } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { OwnedProcesses } from './owned-processes.js';
import { type Asset, type AssetBundle, safePath } from './capability-assets.js';

const MAX_OUTPUT = 1024 * 1024;
const TIMEOUT = 30000;
function processEnv(asset: Asset): Record<string, string> {
  const env: Record<string,string> = { PATH: process.env.PATH || '', HOME: process.env.HOME || '', LANG: 'C.UTF-8' };
  for (const [key, value] of Object.entries(asset.config.env || {})) {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key) || typeof value !== 'string' || key.startsWith('EYOT_')) throw new Error('asset.env_invalid');
    env[key] = value;
  }
  const credentials = JSON.parse(process.env.EYOT_CAPABILITY_CREDENTIALS || '{}');
  for (const [key, reference] of Object.entries(asset.config.credential_refs || {})) {
    if (typeof reference !== 'string' || typeof credentials[reference] !== 'string') throw new Error('asset.credential_missing');
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key) || key.startsWith('EYOT_')) throw new Error('asset.env_invalid');
    env[key] = credentials[reference];
  }
  return env;
}
function httpHeaders(asset: Asset): Record<string,string> {
  const headers = { ...(asset.config.headers || {}) };
  const credentials = JSON.parse(process.env.EYOT_CAPABILITY_CREDENTIALS || '{}');
  for (const [header, reference] of Object.entries(asset.config.credential_refs || {})) {
    if (typeof reference !== 'string' || typeof credentials[reference] !== 'string') throw new Error('asset.credential_missing');
    headers[header] = credentials[reference];
  }
  return headers;
}
function requireExecutable(command: string): void {
  const candidates = path.isAbsolute(command) ? [command] : (process.env.PATH || '').split(path.delimiter).map(dir => path.join(dir,command));
  if (!command || command.includes('\0') || !candidates.some(file => {
    try { fs.accessSync(file, fs.constants.X_OK); return fs.statSync(file).isFile(); } catch { return false; }
  })) throw new Error('asset.dependency_missing');
}
function checkDependencies(asset: Asset): void {
  if (asset.type === 'tool' || asset.type === 'lsp' || (asset.type === 'mcp' && asset.config.transport !== 'streamable-http')) requireExecutable(asset.config.command);
  for (const dependency of asset.config.dependencies || []) {
    requireExecutable(dependency.command);
    const probe = spawnSync(dependency.command, ['--version'], { env: processEnv(asset), timeout: 5000, maxBuffer: 65536, encoding: 'utf8' });
    if (probe.status !== 0 || probe.stdout.trim() !== dependency.version) throw new Error('asset.dependency_version_mismatch');
  }
}
function processArgs(asset: Asset, directory: string, workspace: string): string[] {
  return (asset.config.args || []).map((value: string) => value.replaceAll('${asset_dir}', path.join(directory, asset.name)).replaceAll('${workspace}', workspace));
}
export async function runAssetTool(asset: Asset, directory: string, workspace: string, args: unknown, signal?: AbortSignal): Promise<unknown> {
  if (signal?.aborted) throw new Error('asset.cancelled');
  return new Promise((resolve, reject) => {
    const child = spawn(asset.config.command, processArgs(asset, directory, workspace),
      { cwd: workspace, env: processEnv(asset), shell: false, detached: true, stdio: ['pipe','pipe','pipe'] });
    const owned = child.pid ? new OwnedProcesses(child.pid) : undefined;
    let output = '', failed = false;
    const fail = (code: string) => { if (failed) return; failed = true; owned?.signal('SIGKILL'); child.kill('SIGKILL'); reject(new Error(code)); };
    const abort = () => fail('asset.cancelled');
    const timer = setTimeout(() => fail('asset.timeout'), TIMEOUT);
    signal?.addEventListener('abort', abort, { once: true });
    child.stdout.on('data', data => { output += data.toString(); if (Buffer.byteLength(output) > MAX_OUTPUT) fail('asset.output_too_large'); });
    child.stderr.on('data', () => {}); // Tool stderr can contain credentials; never expose it.
    child.once('error', () => fail('asset.process_failed'));
    child.once('close', code => {
      clearTimeout(timer); owned?.signal('SIGKILL'); owned?.close(); signal?.removeEventListener('abort', abort);
      if (failed) return;
      if (code !== 0) { reject(new Error('asset.process_failed')); return; }
      try { resolve(JSON.parse(output)); } catch { reject(new Error('asset.output_invalid')); }
    });
    child.stdin.on('error', () => fail('asset.process_failed'));
    child.stdin.end(JSON.stringify(args)+'\n');
  });
}

export class LspProcess {
  private child: ChildProcessWithoutNullStreams;
  private pending = new Map<number, { resolve: (value: any) => void; reject: (error: Error) => void }>();
  private owned?: OwnedProcesses;
  private sequence = 0;
  private buffer = Buffer.alloc(0);
  private documents = new Map<string, number>();
  constructor(asset: Asset, directory: string, private workspace: string) {
    this.child = spawn(asset.config.command, processArgs(asset, directory, workspace),
      { cwd: workspace, env: processEnv(asset), shell: false, detached: true, stdio: ['pipe','pipe','pipe'] });
    this.owned = this.child.pid ? new OwnedProcesses(this.child.pid) : undefined;
    this.child.stdout.on('data', data => this.receive(data));
    this.child.stderr.on('data', () => {});
    const failed = () => { for (const waiter of this.pending.values()) waiter.reject(new Error('asset.lsp_unavailable')); this.pending.clear(); };
    this.child.on('error', failed); this.child.on('exit', failed);
    this.child.stdin.on('error', failed);
  }
  private send(value: any): void {
    const body = JSON.stringify({ jsonrpc: '2.0', ...value });
    this.child.stdin.write(`Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`);
  }
  private receive(data: Buffer): void {
    this.buffer = Buffer.concat([this.buffer, data]);
    if (this.buffer.length > MAX_OUTPUT) { this.close(); return; }
    for (;;) {
      const end = this.buffer.indexOf('\r\n\r\n'); if (end < 0) return;
      const length = Number(/Content-Length:\s*(\d+)/i.exec(this.buffer.subarray(0,end).toString())?.[1]);
      if (!Number.isSafeInteger(length) || length < 0 || length > MAX_OUTPUT) { this.close(); return; }
      if (this.buffer.length < end+4+length) return;
      let message: any;
      try { message = JSON.parse(this.buffer.subarray(end+4,end+4+length).toString()); }
      catch { this.close(); return; }
      this.buffer = this.buffer.subarray(end+4+length);
      if (message.method && message.id !== undefined) { this.send({ id: message.id, result: null }); continue; }
      const waiter = this.pending.get(message.id);
      if (waiter) { this.pending.delete(message.id); message.error ? waiter.reject(new Error('asset.lsp_request_failed')) : waiter.resolve(message.result); }
    }
  }
  async request(method: string, params: unknown, signal?: AbortSignal): Promise<any> {
    if (signal?.aborted) throw new Error('asset.cancelled');
    const id = ++this.sequence;
    return new Promise((resolve, reject) => {
      const done = (error?: Error, result?: any) => {
        clearTimeout(timer); signal?.removeEventListener('abort', abort); this.pending.delete(id);
        error ? reject(error) : resolve(result);
      };
      const abort = () => { this.send({ method: '$/cancelRequest', params: { id } }); done(new Error('asset.cancelled')); };
      const timer = setTimeout(() => { abort(); }, TIMEOUT);
      signal?.addEventListener('abort', abort, { once: true });
      this.pending.set(id, { resolve: result => done(undefined, result), reject: error => done(error) });
      this.send({ id, method, params });
    });
  }
  async initialize(): Promise<void> {
    const result = await this.request('initialize', { processId: process.pid, rootUri: pathToFileURL(this.workspace).href,
      capabilities: { textDocument: { diagnostic: {}, definition: {}, references: {} } } });
    if (!result?.capabilities?.diagnosticProvider || !result.capabilities.definitionProvider || !result.capabilities.referencesProvider) {
      this.close(); throw new Error('asset.lsp_capabilities_missing');
    }
    this.send({ method: 'initialized', params: {} });
  }
  async query(args: { operation: string; path: string; line?: number; character?: number }, signal?: AbortSignal): Promise<any> {
    const file = safePath(this.workspace, args.path);
    const real = fs.realpathSync(file);
    if (!real.startsWith(fs.realpathSync(this.workspace)+path.sep)) throw new Error('asset.path_invalid');
    const uri = pathToFileURL(real).href, text = fs.readFileSync(real,'utf8');
    if (Buffer.byteLength(text) > MAX_OUTPUT) throw new Error('asset.document_too_large');
    const version = (this.documents.get(uri) || 0)+1;
    this.documents.set(uri,version);
    this.send(version === 1 ? { method: 'textDocument/didOpen', params: { textDocument: { uri, languageId: path.extname(file).slice(1), version, text } } }
      : { method: 'textDocument/didChange', params: { textDocument: { uri, version }, contentChanges: [{ text }] } });
    const methods: Record<string,string> = { diagnostics: 'textDocument/diagnostic', definition: 'textDocument/definition', references: 'textDocument/references' };
    if (!methods[args.operation]) throw new Error('asset.lsp_operation_invalid');
    return this.request(methods[args.operation], { textDocument: { uri }, position: { line: args.line || 0, character: args.character || 0 }, context: { includeDeclaration: true } }, signal);
  }
  close(): void { this.owned?.signal('SIGKILL'); this.child.kill('SIGKILL'); this.owned?.close(); }
}

export async function registerAssets(pi: any, directory: string, workspace: string): Promise<() => Promise<void>> {
  const bundle: AssetBundle = JSON.parse(fs.readFileSync(path.join(directory,'bundle.json'),'utf8'));
  const closers: Array<() => Promise<void> | void> = [];
  const result = (value: unknown) => ({ content: [{ type: 'text', text: JSON.stringify(value) }] });
  const register = (name: string, description: string, parameters: any, execute: (args: any, signal?: AbortSignal) => Promise<any>) => {
    if (pi.getAllTools().some((tool: any) => tool.name === name)) throw new Error('asset.tool_conflict');
    pi.registerTool({ name, label: name, description, parameters,
      async execute(_id: string, args: any, signal: AbortSignal) { return result(await execute(args, signal)); } });
  };
  try {
    for (const asset of bundle.assets) {
      checkDependencies(asset);
      if (asset.type === 'tool') {
        register(asset.name, asset.description, asset.config.input_schema, (args, signal) => runAssetTool(asset,directory,workspace,args,signal));
      } else if (asset.type === 'mcp') {
        const client = new Client({ name: 'eyot-assets', version: '1.0.0' });
        const transport = asset.config.transport === 'streamable-http'
          ? new StreamableHTTPClientTransport(new URL(asset.config.url), { requestInit: { headers: httpHeaders(asset) } })
          : new StdioClientTransport({ command: asset.config.command, args: processArgs(asset,directory,workspace), env: processEnv(asset), cwd: workspace, stderr: 'pipe' });
        closers.push(() => client.close());
        await client.connect(transport, { timeout: TIMEOUT });
        let cursor: string | undefined;
        let count = 0;
        do {
          const page = await client.listTools(cursor ? { cursor } : {}, { timeout: TIMEOUT });
          for (const tool of page.tools) {
            if (++count > 256) throw new Error('asset.too_many_tools');
            register(`${asset.name}__${tool.name}`, tool.description || tool.name, tool.inputSchema,
              (args, signal) => client.callTool({ name: tool.name, arguments: args }, undefined, { signal, timeout: TIMEOUT }));
          }
          cursor = page.nextCursor;
        } while (cursor);
      } else if (asset.type === 'lsp') {
        const lsp = new LspProcess(asset,directory,workspace); closers.push(() => lsp.close());
        await lsp.initialize();
        register(`${asset.name}__query`, asset.description, { type: 'object', properties: {
          operation: { type: 'string', enum: ['diagnostics','definition','references'] }, path: { type: 'string' },
          line: { type: 'integer', minimum: 0 }, character: { type: 'integer', minimum: 0 },
        }, required: ['operation','path'], additionalProperties: false }, (args, signal) => lsp.query(args,signal));
      } else if (asset.type !== 'skill' && asset.type !== 'command') throw new Error('asset.type_unsupported');
    }
  } catch (error) { await Promise.allSettled(closers.map(close => Promise.resolve(close()))); throw error; }
  return async () => { await Promise.allSettled(closers.map(close => Promise.resolve(close()))); };
}
