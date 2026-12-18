// The first-run guide (PB-295): which steps there are, where the person stopped, and that it is finished.
// The position is saved so a closed window resumes; later starts open Home.
export const STEPS = ["welcome", "engine", "speed", "mic", "key", "ready"] as const;
export type StepName = (typeof STEPS)[number];
export type Flow = { done: boolean; step: number };

const DONE_KEY = "pn.firstrun.done";
const STEP_KEY = "pn.firstrun.step";

function store(): Storage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

export function loadFlow(): Flow {
  const s = store();
  const n = Number(s?.getItem(STEP_KEY));
  return { done: s?.getItem(DONE_KEY) === "1", step: Number.isInteger(n) && n >= 0 && n < STEPS.length ? n : 0 };
}

export function saveStep(step: number): void {
  store()?.setItem(STEP_KEY, String(Math.max(0, Math.min(STEPS.length - 1, step))));
}

export function markDone(): void {
  store()?.setItem(DONE_KEY, "1");
}

/** What the mic check command answered, in the one shape the page needs. The command's exact shape belongs to PB-293. */
export type Mic = { ok: boolean; detail: string | null };

export function micResult(v: unknown): Mic {
  if (typeof v === "boolean") return { ok: v, detail: null };
  if (typeof v === "string") return { ok: /^(ok|true|working)$/i.test(v), detail: null };
  const o = (v ?? {}) as Record<string, unknown>;
  const ok = typeof o.ok === "boolean" ? o.ok : o.status === "ok";
  const detail = [o.message, o.detail, o.error].find((x): x is string => typeof x === "string" && x.length > 0) ?? null;
  return { ok, detail };
}

/** What `pn_engine_info` answered (PB-291), tolerant: a version and a size when they are there. */
export type EngineInfo = { installed: boolean; version: string | null; mb: number | null };

export function engineInfo(v: unknown): EngineInfo {
  const o = (v ?? {}) as Record<string, unknown>;
  const installed = typeof o.installed === "boolean" ? o.installed : typeof o.ready === "boolean" ? o.ready : true;
  const version = typeof o.version === "string" && o.version ? o.version : null;
  const bytes = [o.sizeBytes, o.bytes, o.size].find((x): x is number => typeof x === "number");
  const mb = typeof o.sizeMb === "number" ? o.sizeMb : bytes !== undefined ? bytes / 1e6 : null;
  return { installed, version, mb: mb === null ? null : Math.round(mb) };
}
