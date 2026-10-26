/** Small fsync-backed outbox and input ledger on the Instance PVC. */
import { closeSync, constants, fsyncSync, mkdirSync, openSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { TunnelMessage } from "./protocol.js";

interface JournalState {
  outbox: TunnelMessage[];
  inputs: Record<string, { execution_id: string | null; status: string }>;
  operations: Record<string, string>;
}

export function durableWrite(path: string, content: string | Buffer): void {
  const temporary = `${path}.${crypto.randomUUID()}.tmp`;
  const fd = openSync(temporary, constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL | constants.O_NOFOLLOW, 0o600);
  try { writeFileSync(fd, content); fsyncSync(fd); } finally { closeSync(fd); }
  renameSync(temporary, path);
  const dir = openSync(join(path, ".."), constants.O_RDONLY);
  try { fsyncSync(dir); } finally { closeSync(dir); }
}

export class RuntimeJournal {
  readonly state: JournalState;
  private readonly path: string;
  constructor(directory: string) {
    mkdirSync(directory, { recursive: true, mode: 0o700 });
    this.path = join(directory, "journal.json");
    try {
      const fd = openSync(this.path, constants.O_RDONLY | constants.O_NOFOLLOW);
      try { this.state = JSON.parse(readFileSync(fd, "utf8")); } finally { closeSync(fd); }
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      this.state = { outbox: [], inputs: {}, operations: {} };
      this.save();
    }
  }
  save(): void { durableWrite(this.path, JSON.stringify(this.state)); }
  append(message: TunnelMessage): void { this.state.outbox.push(message); this.save(); }
  acknowledge(id: string): void {
    this.state.outbox = this.state.outbox.filter(m => m.id !== id);
    this.save();
  }
  operation(id: string): string {
    if (!this.state.operations[id]) { this.state.operations[id] = crypto.randomUUID(); this.save(); }
    return this.state.operations[id];
  }
}
