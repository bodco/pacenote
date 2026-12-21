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

// PB-291: the installed engine as the card shows it. Commands: pn_engine_info -> EngineInfo, and pn_engine_remove
// (refused with "End the call first" while a call runs; keeps config.json, calls, logs and asr_model.json).
export type EngineInfo = {
  /** installed Python version, "" when none */
  python: string;
  /** SHA-256 of the core.lock the venv was built from, "" when none */
  lock: string;
  /** disk taken by Python, the venv, the downloaded models and any install leftovers, in MB */
  sizeMb: number;
  /** downloaded speech models, "Systran/faster-whisper-small" */
  models: string[];
  /** Python and the venv are both there (the Settings card reads it through flow.ts engineInfo) */
  installed?: boolean;
  /** the same as python, under the name the Settings card reads */
  version?: string;
};

/** One line for the card: "Python 3.13.18, 812 MB, models: Systran/faster-whisper-small". */
export function describeEngine(i: EngineInfo): string {
  if (!i.python) return "The speech engine is not installed.";
  const models = i.models.length ? `models: ${i.models.join(", ")}` : "no speech models yet";
  return `Python ${i.python}, ${i.sizeMb} MB, ${models}`;
}

/** What the install will do, in one sentence for the button's note. */
export function describeTodo(s: Status): string {
  return s.ready ? "The speech engine is installed." : `To install: ${s.todo.join(", ")}. Nothing needs admin rights.`;
}
