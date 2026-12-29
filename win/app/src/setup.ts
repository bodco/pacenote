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

/** PB-452 (QA 27.12, findings 1 and 2): what the install shows in plain words. setup.rs prints English step lines and
 * pip's own lines with long paths; the page turns the known ones into the window's language and keeps every raw line
 * for Details. A line that is not known is raw (never shown as a step). */
export type PlainLine = { key: string; args?: Record<string, string | number> } | null;

/** A todo item of `Status.todo` ("Python 3.13.18, about 22 MB", "42 packages", "the recorder") as a key and its numbers. */
export function todoItem(item: string): PlainLine {
  const py = /^Python (\S+), about (\d+) MB$/.exec(item.trim());
  if (py) return { key: "setup.todo.python", args: { version: py[1]!, mb: Number(py[2]) } };
  const pk = /^(\d+) packages$/.exec(item.trim());
  if (pk) return { key: "setup.todo.packages", args: { n: Number(pk[1]) } };
  if (item.trim() === "the recorder") return { key: "setup.todo.recorder" };
  return null;
}

/** A line of setup.rs as a plain step; null for pip's lines, paths and anything else (those go under Details). */
export function stepLine(line: string): PlainLine {
  const l = line.trim();
  let m: RegExpExecArray | null;
  if ((m = /^Downloading Python (\S+)\.\.\.$/.exec(l))) return { key: "setup.step.python", args: { version: m[1]! } };
  if (l === "Unpacking Python...") return { key: "setup.step.unpack" };
  if (l === "Making the Python environment...") return { key: "setup.step.venv" };
  if ((m = /^Installing (\d+) packages\.\.\.$/.exec(l))) return { key: "setup.step.packages", args: { n: Number(m[1]) } };
  if (/^Python \S+ and \d+ packages are installed$/.test(l)) return { key: "setup.step.packagesDone" };
  if (l === "The speech engine is ready") return { key: "setup.step.ready" };
  if (/^Recorder files placed: \d+$/.test(l)) return { key: "setup.step.recorder" };
  if (/^Downloading .+\.\.\.$/.test(l)) return { key: "setup.step.download" };
  return null;
}

/** The raw lines kept for Details: the newest 200, each cut to 400 characters. */
export function addRawLine(lines: string[], line: string): string[] {
  const l = line.trim().slice(0, 400);
  if (!l) return lines;
  const next = [...lines, l];
  return next.length > 200 ? next.slice(next.length - 200) : next;
}

/** What the install will do, in one sentence for the button's note. */
export function describeTodo(s: Status): string {
  return s.ready ? "The speech engine is installed." : `To install: ${s.todo.join(", ")}. Nothing needs admin rights.`;
}
