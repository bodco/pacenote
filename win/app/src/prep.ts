// W8 (parity D3/D6): the brief made in Start call, kept outside the screens so Home can be left and opened again, and
// so the call's start can hand its base to the shell (the brief joins the call only when the title is the same).
import { useSyncExternalStore } from "react";
import type { T } from "./i18n";
import type { PrepResult, Readiness } from "./sheet";

export type Prepared = {
  title: string; base: string; brief: string; costUsd: number | null;
  /** W13: the Meeting Sheet the brief is derived from, its readiness, and a build the core skipped (nothing changed) */
  sheet?: string; readiness?: Readiness | null; reused?: boolean;
};

/** W13: the core's answer of a finished preparation (sheetcall prepare, or a found sheet) as the window keeps it. */
export function fromResult(r: PrepResult, title: string): Prepared {
  return { title: r.title || title, base: r.base ?? "", brief: r.briefText ?? "", costUsd: r.cost_usd ?? null,
    sheet: r.sheet, readiness: typeof r.readiness === "string" ? { state: r.readiness } : r.readiness ?? null, reused: !!r.reused };
}
export type PrepStep = { stage: string; pass: string | null; step: number | null; steps: number | null };

let current: Prepared | null = null;
const subs = new Set<() => void>();

export function setPrepared(p: Prepared | null): void {
  current = p;
  subs.forEach((f) => f());
}

export function getPrepared(): Prepared | null {
  return current;
}

export function usePrepared(): Prepared | null {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, getPrepared, getPrepared);
}

const norm = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();

/** The base the call adopts: only a brief made for this call's title (another call's brief never joins). */
export function prepBaseFor(title: string, p: Prepared | null = current): string | null {
  return p && norm(title) !== "" && norm(p.title) === norm(title) ? p.base : null;
}

/** PB-400: the earlier calls of a meeting on its page before the call, the calls with the same title (the loose match
 * of prepBaseFor), newest first. */
export function earlierCalls<R extends { id: string; title: string; date: string; time?: string | null }>(rows: R[], title: string): R[] {
  if (!norm(title)) return [];
  return rows.filter((r) => norm(r.title) === norm(title))
    .sort((a, b) => `${b.date} ${b.time ?? ""}`.localeCompare(`${a.date} ${a.time ?? ""}`));
}

/** The progress line of the core (localprep.say stages), in the window's words. */
export function stepText(t: T, s: PrepStep | null): string {
  if (!s) return t("prep.running");
  if (s.stage === "pack") return t("prep.step.pack");
  if (s.stage === "model" && s.pass) {
    const what = t(`prep.pass.${s.pass}`);
    return s.step && s.steps ? t("prep.step.model", { what, n: s.step, total: s.steps }) : t("prep.step.modelOne", { what });
  }
  return t("prep.running");
}
