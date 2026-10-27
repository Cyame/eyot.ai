/**
 * Spawn `pi --mode rpc` and speak JSONL over stdin/stdout.
 * Framing: split ONLY on `\n` (do not use Node readline).
 */

import { type ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { EventEmitter } from "node:events";
import { OwnedProcesses } from "./owned-processes.js";
import { buildPiEnvironment, materializeProvider, safeDiagnostic, sanitizeEvent } from "./provider-runtime.js";

export type PiEvent = Record<string, unknown> & { type?: string };

export interface PiRpcOptions {
  piBin?: string;
  cwd?: string;
  env?: NodeJS.ProcessEnv;
  extraArgs?: string[];
  persistentSession?: boolean;
  log?: (msg: string, ...args: unknown[]) => void;
}

export class PiRpc extends EventEmitter {
  private child: ChildProcessWithoutNullStreams | null = null;
  private buffer = "";
  private stderrBuffer = "";
  private environment: NodeJS.ProcessEnv = {};
  private readonly opts: PiRpcOptions;
  private readonly log: (msg: string, ...args: unknown[]) => void;
  private started = false;
  private groupId: number | undefined;
  private owned?: OwnedProcesses;
  private pending = new Map<string, { resolve: (v: PiEvent) => void; reject: (e: Error) => void }>();

  constructor(opts: PiRpcOptions = {}) {
    super();
    this.opts = opts;
    this.log = opts.log ?? ((m, ...a) => console.log(`[pi-rpc] ${m}`, ...a));
  }

  start(): void {
    if (this.started) return;
    const environment = buildPiEnvironment({ ...process.env, ...this.opts.env });
    this.environment = environment;
    materializeProvider(environment);
    this.started = true;
    const bin = this.opts.piBin ?? process.env.PI_BIN ?? "pi";
    const args = ["--mode", "rpc", ...(this.opts.persistentSession ? [] : ["--no-session"]),
      ...(this.opts.extraArgs ?? [])];
    const model = environment.PI_MODEL?.trim();
    if (model) {
      args.push("--model", model);
    }
    const provider = environment.PI_PROVIDER?.trim();
    if (provider) {
      args.push("--provider", provider);
    }

    this.log("spawn", bin, args.join(" "));
    this.child = spawn(bin, args, {
      cwd: this.opts.cwd,
      env: environment,
      stdio: ["pipe", "pipe", "pipe"],
      detached: true,
    });
    const child = this.child;
    for (const stream of [child.stdin, child.stdout, child.stderr]) {
      stream.on("error", () => {
        if (this.child !== child) return;
        const error = new Error("runtime.engine_transport_failed");
        for (const waiting of this.pending.values()) waiting.reject(error);
        this.pending.clear();
        this.emit("error", error);
      });
    }
    this.groupId = this.child.pid;
    if (this.groupId) this.owned = new OwnedProcesses(this.groupId);

    this.child.stdout.on("data", (chunk: Buffer) => {
      this.buffer += chunk.toString("utf8");
      this.drain();
    });
    this.child.stderr.on("data", (chunk: Buffer) => {
      this.stderrBuffer += chunk.toString("utf8");
      const lines = this.stderrBuffer.split("\n");
      this.stderrBuffer = lines.pop() || "";
      for (const line of lines) this.log("stderr", safeDiagnostic(line, environment));
      if (this.stderrBuffer.length > 65536) this.stderrBuffer = "stderr_line_too_long";
    });
    this.child.on("exit", (code, signal) => {
      if (this.stderrBuffer) this.log("stderr", safeDiagnostic(this.stderrBuffer, environment));
      this.stderrBuffer = "";
      this.log("exit", code, signal);
      this.child = null;
      this.started = false;
      for (const waiting of this.pending.values()) waiting.reject(new Error("runtime.engine_exited"));
      this.pending.clear();
      this.emit("exit", code, signal);
    });
    this.child.on("error", (err) => {
      this.log("spawn error", err.message);
      this.emit("error", err);
    });
  }

  private drain(): void {
    while (true) {
      const idx = this.buffer.indexOf("\n");
      if (idx < 0) break;
      let line = this.buffer.slice(0, idx);
      this.buffer = this.buffer.slice(idx + 1);
      if (line.endsWith("\r")) line = line.slice(0, -1);
      if (!line.trim()) continue;
      try {
        const evt = JSON.parse(line) as PiEvent;
        if (evt.type === "response" && typeof evt.id === "string") {
          const waiting = this.pending.get(evt.id);
          this.pending.delete(evt.id);
          if (evt.success) waiting?.resolve(evt);
          else waiting?.reject(new Error(safeDiagnostic(String(evt.error || "runtime.command_rejected"), this.environment)));
        }
        this.emit("event", sanitizeEvent(evt, this.environment));
      } catch (err) {
        this.log("bad jsonl", safeDiagnostic(String(err)));
      }
    }
  }

  send(cmd: Record<string, unknown>): boolean {
    if (!this.child?.stdin.writable) return false;
    this.child.stdin.write(`${JSON.stringify(cmd)}\n`);
    return true;
  }

  request(cmd: Record<string, unknown>, timeoutMs = 10000): Promise<PiEvent> {
    const id = crypto.randomUUID();
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => { this.pending.delete(id); reject(new Error("runtime.command_timeout")); }, timeoutMs);
      this.pending.set(id, { resolve: value => { clearTimeout(timeout); resolve(value); },
        reject: error => { clearTimeout(timeout); reject(error); } });
      if (!this.send({ ...cmd, id })) {
        this.pending.delete(id); clearTimeout(timeout); reject(new Error("runtime.engine_unavailable"));
      }
    });
  }

  prompt(message: string, id?: string): boolean {
    return this.send({
      id: id ?? crypto.randomUUID(),
      type: "prompt",
      message,
    });
  }

  abort(): boolean {
    return this.send({ type: "abort" });
  }

  kill(): void {
    if (!this.child) return;
    try {
      this.owned?.signal("SIGTERM");
    } catch {
      /* ignore */
    }
    this.child = null;
    this.started = false;
  }

  async stopGroup(): Promise<void> {
    this.abort();
    const group = this.groupId;
    if (!group) return;
    const alive = () => this.owned?.alive() ?? false;
    for (const signal of [null, "SIGTERM", "SIGKILL"] as const) {
      if (!alive()) break;
      if (signal) this.owned?.signal(signal);
      const until = Date.now() + (signal === "SIGKILL" ? 2000 : 5000);
      while (alive() && Date.now() < until) await new Promise(resolve => setTimeout(resolve, 25));
    }
    if (alive()) throw new Error("runtime.stop_unconfirmed");
    this.owned?.close();
    this.owned = undefined;
    this.groupId = undefined;
  }

  get running(): boolean {
    return this.child !== null;
  }
}
