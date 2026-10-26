/** Lease, delivery and durable transport shared by all executor adapters. */
import type { ExecutorAdapter, ExecutorFact, ExecutorServices, RuntimeControl, RuntimeInput } from "./runtime-contract.js";
import { RuntimeJournal } from "./runtime-journal.js";
import { makeMessage, type TunnelMessage } from "./protocol.js";

export class RuntimeSession implements ExecutorServices {
  private epoch = 0;
  private leaseUntil = 0;
  private authenticated = false;
  private initialized = false;
  private stopped = false;
  private timer?: ReturnType<typeof setInterval>;
  private readonly waiting = new Map<string, { resolve: (v: Record<string, unknown>) => void; reject: (e: Error) => void }>();
  private readonly sent = new Map<string, number>();
  private inputChain = Promise.resolve();
  constructor(private readonly adapter: ExecutorAdapter, readonly journal: RuntimeJournal,
              private readonly send: (message: TunnelMessage) => boolean,
              private readonly api: (path: string, body?: unknown) => Promise<unknown>,
              private readonly reconnect: () => void = () => {}) {}

  get ready(): boolean { return this.initialized && this.adapter.ready && this.hasLease(); }
  hasLease(): boolean { return this.authenticated && !this.stopped && Date.now() < this.leaseUntil; }

  async authenticate(payload: Record<string, unknown>): Promise<void> {
    if (payload.contract_version !== 2) throw new Error("runtime_contract_unsupported");
    const nextEpoch = Number(payload.owner_epoch);
    if (this.epoch !== nextEpoch) {
      for (const [id, item] of Object.entries(this.journal.state.inputs)) {
        if (item.status === "accepted") delete this.journal.state.inputs[id];
      }
      this.journal.save();
    }
    this.epoch = nextEpoch;
    this.leaseUntil = Date.parse(String(payload.lease_expires_at));
    this.authenticated = true;
    // A disconnected executor may have fenced itself after lease expiry.
    // Replay its durable stop proof before initializing a replacement loop.
    const pendingStop = this.journal.state.outbox.some(message =>
      message.payload.kind === "owner.stopped" && message.payload.owner_epoch === nextEpoch);
    if (pendingStop) {
      this.stopped = true;
      this.sent.clear();
      this.flush();
      return;
    }
    this.stopped = false;
    this.sent.clear();
    // A new owner never replays old commands. Recovery is coordinated from
    // committed checkpoints; unsent facts from its predecessor are fenced.
    for (const message of [...this.journal.state.outbox]) {
      if (message.payload.owner_epoch !== this.epoch) this.journal.acknowledge(message.id);
    }
    if (!this.timer) this.timer = setInterval(() => { void this.tick().catch(() => {}); }, 1000);
    if (!this.initialized) {
      await this.adapter.initialize(this);
      this.initialized = true;
    }

    await this.fact({ kind: "heartbeat", data: { ready: this.ready } });
  }

  disconnect(): void { this.authenticated = false; }

  async handle(message: TunnelMessage): Promise<void> {
    if (message.type === "runtime.ack") {
      const id = String(message.reply_to || message.payload.event_id || "");
      const pending = this.waiting.get(id);
      const original = this.journal.state.outbox.find(m => m.id === id);
      if (message.payload.ok) {
        if (original?.payload.kind === "heartbeat") {
          this.leaseUntil = Date.parse(String(message.payload.lease_expires_at));
        }
        this.journal.acknowledge(id);
        pending?.resolve(message.payload);
        if (original?.payload.kind === "owner.stopped") this.reconnect();
      } else {
        // A rejected frame is not a receipt of application.
        this.journal.acknowledge(id);
        pending?.reject(new Error(String(message.payload.error_code || "runtime.frame_rejected")));
        if (message.payload.error_code === "runtime.owner_stale") await this.fence();
      }
      this.waiting.delete(id);
      this.sent.delete(id);
      return;
    }
    if (!this.hasLease()) return;
    if (message.type === "control") {
      // Control must run independently of a paused task's barrier.
      await this.adapter.applyControl(message.payload as unknown as RuntimeControl);
    } else if (message.type === "chat.request") {
      const input = message.payload as unknown as RuntimeInput;
      this.inputChain = this.inputChain.then(() => this.deliver(input)).catch(async () => {
        await this.fact({ kind: "input.failed", input_id: input.input_id,
                          data: { error_code: "runtime.input_failed" } }).catch(() => {});
      });
    }
  }

  private async deliver(input: RuntimeInput): Promise<void> {
    if (input.owner_epoch !== this.epoch || !this.hasLease()) return;
    if (Date.parse(input.expires_at) <= Date.now()) return;
    const old = this.journal.state.inputs[input.input_id];
    if (old?.status === "applied" || old?.status === "recorded") {
      await this.fact({ kind: `input.${old.status}`, input_id: input.input_id });
      return;
    }
    if (old?.status === "accepted" && old.execution_id === input.execution_id) {
      // Native context observation, not command acceptance, decides applied.
      await this.fact({ kind: "input.accepted", input_id: input.input_id });
      return;
    }
    this.journal.state.inputs[input.input_id] = { execution_id: input.execution_id, status: "accepted" };
    this.journal.save();
    await this.fact({ kind: "input.accepted", input_id: input.input_id });
    if (input.delivery_mode === "notify") {
      await this.fact({ kind: "input.recorded", input_id: input.input_id });
    } else {
      await this.adapter.applyInput(input);
    }
  }

  fact(event: ExecutorFact): Promise<Record<string, unknown>> {
    if (event.input_id && ["input.applied", "input.recorded"].includes(event.kind)) {
      const input = this.journal.state.inputs[event.input_id];
      if (input) { input.status = event.kind.split(".")[1]; this.journal.save(); }
    }
    return this.publish(makeMessage("runtime.event", {
      ...event, event_id: crypto.randomUUID(), owner_epoch: this.epoch,
    }));
  }
  output(kind: string, executionId: string, data: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.publish(makeMessage(kind, { ...data, execution_id: executionId, owner_epoch: this.epoch }));
  }
  context(): Promise<unknown> { return this.api("/internal/runtime/context"); }
  tool(executionId: string, operationId: string, name: string, args: Record<string, unknown>): Promise<unknown> {
    if (!this.hasLease()) return Promise.reject(new Error("runtime.owner_stale"));
    return this.api("/internal/runtime/tools", { execution_id: executionId, owner_epoch: this.epoch,
      operation_id: this.journal.operation(`${executionId}:${operationId}`), name, arguments: args });
  }
  private publish(message: TunnelMessage): Promise<Record<string, unknown>> {
    this.journal.append(message);
    const promise = new Promise<Record<string, unknown>>((resolve, reject) => {
      this.waiting.set(message.id, { resolve, reject });
    });
    this.flush();
    return promise;
  }
  private flush(): void {
    if (!this.authenticated) return;
    for (const message of this.journal.state.outbox) {
      const previous = this.sent.get(message.id) || 0;
      if (Date.now() - previous >= 3000 && this.send(message)) this.sent.set(message.id, Date.now());
    }
  }
  private async tick(): Promise<void> {
    if (Date.now() >= this.leaseUntil && !this.stopped) await this.fence();
    this.flush();
    if (this.authenticated && !this.stopped && !this.journal.state.outbox.some(m => m.payload.kind === "heartbeat")) {
      if (Math.floor(Date.now() / 1000) % 5 === 0) {
        void this.fact({ kind: "heartbeat", data: { ready: this.ready } }).catch(() => {});
      }
    }
  }
  private async fence(): Promise<void> {
    if (this.stopped) return;
    this.stopped = true;
    await this.adapter.close();
    this.initialized = false;
    for (const pending of this.waiting.values()) pending.reject(new Error("runtime.owner_stale"));
    this.waiting.clear();
    // Persist even while disconnected; takeover needs proof, not lease expiry.
    void this.fact({ kind: "owner.stopped" }).catch(() => this.reconnect());
  }
  reconcile(): Promise<void> { return this.fence(); }
  async close(): Promise<void> {
    if (this.timer) clearInterval(this.timer);
    this.timer = undefined;
    await this.fence();
  }
}
