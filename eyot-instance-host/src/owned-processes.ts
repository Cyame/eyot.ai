/** Linux ownership tracking also covers tools that create a new session/group. */
import { readdirSync, readFileSync } from 'node:fs';

type Process = { pid: number; parent: number; group: number; birth: string; state: string };
function snapshot(): Process[] {
  if (process.platform !== 'linux') return [];
  const result: Process[] = [];
  for (const name of readdirSync('/proc')) {
    if (!/^\d+$/.test(name)) continue;
    try {
      const stat = readFileSync(`/proc/${name}/stat`, 'utf8');
      const fields = stat.slice(stat.lastIndexOf(')') + 2).split(' ');
      result.push({ pid: Number(name), parent: Number(fields[1]), group: Number(fields[2]),
        birth: fields[19], state: fields[0] });
    } catch { /* process exited during the scan */ }
  }
  return result;
}

export class OwnedProcesses {
  private readonly owned = new Map<number, string>();
  private readonly baseline = new Set(snapshot().map(p => `${p.pid}:${p.birth}`));
  private timer?: ReturnType<typeof setInterval>;
  constructor(private readonly group: number) {
    this.scan();
    if (process.platform === 'linux') this.timer = setInterval(() => this.scan(), 25);
    this.timer?.unref();
  }
  private scan(): Process[] {
    const processes = snapshot();
    let changed = true;
    while (changed) {
      changed = false;
      for (const p of processes) {
        if (this.owned.get(p.pid) === p.birth) continue;
        // In the dedicated Linux container Host is PID 1. Double-forked tools
        // are adopted by Host; pre-existing children are never claimed.
        const adopted = process.pid === 1 && p.parent === 1 && !this.baseline.has(`${p.pid}:${p.birth}`);
        const parent = processes.find(candidate => candidate.pid === p.parent);
        if (p.group === this.group || adopted || (parent && this.owned.get(parent.pid) === parent.birth)) {
          this.owned.set(p.pid, p.birth); changed = true;
        }
      }
    }
    return processes.filter(p => this.owned.get(p.pid) === p.birth && !['Z', 'X'].includes(p.state));
  }
  alive(): boolean {
    if (process.platform === 'linux') return this.scan().length > 0;
    try { process.kill(-this.group, 0); return true; } catch { return false; }
  }
  signal(signal: NodeJS.Signals): void {
    const processes = this.scan();
    try { process.kill(-this.group, signal); } catch { /* group exited */ }
    for (const p of processes) {
      try { process.kill(p.pid, signal); } catch { /* descendant exited */ }
    }
  }
  close(): void { clearInterval(this.timer); this.timer = undefined; }
}
