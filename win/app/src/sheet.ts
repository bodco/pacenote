// W13 (parity D5, D6, D12): the Meeting Sheet's and the projects' data as the core gives them (livetips_m0.sheetcall,
// projects, freshness), and the small pure helpers the screens share. No logic of the sheet lives here.
import { useSyncExternalStore } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";

export type Project = { slug: string; name: string; root: string; missing: boolean; language: string; callLanguages?: string; clientLanguage?: string; about: string; serverSync?: boolean; storage_mode?: "local" | "server" | "server_copy" };
export type Projects = { projects: Project[]; current: string; error?: string; values?: Record<string, string>; created?: string };

export type Fact = { id: string; text: string; label?: string; status: string; origin: string; conflict_with?: string[]; diff?: string };
export type Block = { id: string; type: string; title: string; visible: boolean; order: number; only_if_data?: boolean; facts: Fact[] };
export type Gap = { id: string; text: string; action?: string; severity?: string; fact?: string };
export type Readiness = { state?: string; gaps?: Gap[]; dropped?: string[] };
export type Sheet = { title?: string; mode?: string; preset?: string; blocks: Block[]; readiness?: Readiness; diff?: unknown };
export type Fresh = { prepared_at: string | null; age: { n: number; unit: "min" | "h" | "days" } | null; changes: number; files: string[]; stale: boolean };
export type Preset = { id: string; name: string; mode?: string; blocks?: string[] };
export type Source = { path?: string; uri?: string; text?: string; title?: string; type?: string; parent_uri?: string };
export type SourceCheck = { id: string; title?: string; type?: string; access?: string; access_reason?: string; reason?: string; fix_action?: string; size_tokens?: number };
export type SizeReport = { state?: "fits" | "near" | "too_much"; total_tokens?: number; window?: number };
export type SitePage = { url: string; path?: string; kind?: string; planned?: boolean; est_tokens?: number; note?: string };
export type SitePlan = { url?: string; domain?: string; pages?: SitePage[]; error?: string; start?: { status?: string; note?: string } };

/** A finished preparation as the window keeps it (the core's answer of `sheetcall prepare`). */
export type PrepResult = {
  prepared: boolean; title?: string; base?: string; sheet?: string; briefText?: string; cost_usd?: number | null;
  readiness?: Readiness | string | null; reused?: boolean; cause?: string; key?: string; error?: string; project?: string;
};

/** The call's lines of sources: a web link is a link, anything else a file or folder path. Each once. */
export function parseSources(text: string): Source[] {
  const out: Source[] = [];
  const seen = new Set<string>();
  for (const raw of text.split(/\r?\n/)) {
    const s = raw.trim().replace(/^["']|["']$/g, "");
    if (!s || seen.has(s.toLowerCase())) continue;
    seen.add(s.toLowerCase());
    out.push(/^https?:\/\/[^\s/]+\.[^\s/]+/i.test(s) ? { uri: s } : { path: s });
  }
  return out;
}

/** The blocks the sheet shows, in their order (hidden ones are listed apart). */
export function shownBlocks(s: Sheet | null): Block[] {
  return (s?.blocks ?? []).filter((b) => b.visible).slice().sort((a, b) => a.order - b.order);
}

export function hiddenBlocks(s: Sheet | null): Block[] {
  return (s?.blocks ?? []).filter((b) => !b.visible);
}

export function readinessText(t: T, r: Readiness | null | undefined): string {
  const st = r?.state ?? "";
  return ["ready", "almost", "not_ready"].includes(st) ? t(`sheet.ready.${st}`) : t("sheet.ready.unknown");
}

export function ageText(t: T, f: Fresh | null): string | null {
  if (!f?.age) return null;
  const age = t(`fresh.unit.${f.age.unit}`, { n: f.age.n });
  return f.changes > 0 ? t("fresh.lineChanges", { age, n: f.changes }) : t("fresh.line", { age });
}

/** The core's progress line in the window's words. */
export function progressText(t: T, p: { stage?: string; progress?: number } | null): string {
  if (!p?.stage) return t("sheet.stage.start");
  const pct = typeof p.progress === "number" ? ` (${Math.round(p.progress * 100)}%)` : "";
  const known = ["sources", "memory", "size", "reading", "summarize", "model", "merge", "write", "reused", "switch"];
  return (known.includes(p.stage) ? t(`sheet.stage.${p.stage}`) : t("sheet.stage.start")) + pct;
}

/** The checklist lines of a brief (`- [ ]` / `- [x]`), with their line numbers for a toggle. */
export function checklist(brief: string): { line: number; text: string; done: boolean }[] {
  const out: { line: number; text: string; done: boolean }[] = [];
  brief.split("\n").forEach((l, i) => {
    const m = /^\s*[-*] \[( |x|X)\] (.*)$/.exec(l.replace(/\r$/, ""));
    if (m) out.push({ line: i, text: m[2] ?? "", done: m[1] !== " " });
  });
  return out;
}

/** The day of a preparation's base name (prep-YYYY-MM-DD-HHMM-...), for the freshness check. */
export function dayOfBase(base: string): string {
  const m = /prep-(\d{4}-\d\d-\d\d)-\d{4}-/.exec(base.replace(/\\/g, "/").split("/").pop() ?? "");
  return m?.[1] ?? "";
}

// The projects, shared by Home's picker, the wizard and Settings
let projects: Projects | null = null;
const subs = new Set<() => void>();

export function setProjects(p: Projects | null): void {
  projects = p;
  subs.forEach((f) => f());
}

export function useProjects(): Projects | null {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => projects, () => projects);
}

export async function projectsCall(cmd: string, req: Record<string, unknown> = {}): Promise<Projects> {
  const p = await invoke<Projects>("pn_projects", { cmd, req });
  if (!p.error && Array.isArray(p.projects)) setProjects({ projects: p.projects, current: p.current });
  return p;
}
