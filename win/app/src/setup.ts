// W4 step 2b: the speech engine install as the page shows it. The shell streams setup.rs lines: plain text, or
// "PROGRESS <done> <total> <B|pkg>" (the same lines setup.sh prints on the Mac).
// extras (W12): what an install adds that calls do not need (the voice model for speaker names)
export type Status = { ready: boolean; todo: string[]; extras?: string[] };
export type Progress = { done: number; total: number; unit: "B" | "pkg" };

export function parseProgress(line: string): Progress | null {
  const m = /^PROGRESS (\d+) (\d+) (B|pkg)$/.exec(line.trim());
  return m ? { done: Number(m[1]), total: Number(m[2]), unit: m[3] as "B" | "pkg" } : null;
}

export function progressLabel(p: Progress): string {
  const pct = p.total > 0 ? Math.min(100, Math.floor((p.done * 100) / p.total)) : 0;
  if (p.unit === "B") return `${(p.done / 1e6).toFixed(1)} of ${(p.total / 1e6).toFixed(1)} MB (${pct}%)`;
  return `package ${Math.min(p.done, p.total)} of ${p.total}`;
}

/** What the install will do, in one sentence for the button's note. */
export function describeTodo(s: Status): string {
  return s.ready ? "The speech engine is installed." : `To install: ${s.todo.join(", ")}. Nothing needs admin rights.`;
}
