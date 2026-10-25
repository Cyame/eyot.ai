/**
 * Spawn `pi --mode rpc` and speak JSONL over stdin/stdout.
 * Framing: split ONLY on `\n` (do not use Node readline).
 */

import { type ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { EventEmitter } from "node:events";
import { buildPiEnvironment, materializeProvider, safeDiagnostic, sanitizeEvent } from "./provider-runtime.js";

export type PiEvent = Record<string, unknown> & { type?: string };

export interface PiRpcOptions {
  piBin?: string;
  cwd?: string;
  env?: NodeJS.ProcessEnv;
  extraArgs?: string[];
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
    const args = ["--mode", "rpc", "--no-session", ...(this.opts.extraArgs ?? [])];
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
    });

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
      this.child.kill("SIGTERM");
    } catch {
      /* ignore */
    }
    this.child = null;
    this.started = false;
  }

  get running(): boolean {
    return this.child !== null;
  }
}
