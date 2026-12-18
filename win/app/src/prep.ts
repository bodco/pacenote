// W8 (parity D3/D6): the brief made in Start call, kept outside the screens so Home can be left and opened again, and
// so the call's start can hand its base to the shell (the brief joins the call only when the title is the same).
import { useSyncExternalStore } from "react";
import type { T } from "./i18n";

export type Prepared = { title: string; base: string; brief: string; costUsd: number | null };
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
