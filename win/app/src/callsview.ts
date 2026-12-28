// PB-450 (parity E9, DayCalls.swift): the shapes of the Calls screen. The core (`pn_day_plan` op calls,
// livetips_m0.day_plan.calls_view) groups the PM's calls by day, gives each its project's colour and applies the search and
// the project filter; this file reads its answer defensively and words the days. `localView` is the same grouping without
// colours, for the moment before the core answers and for a shell without the command: a call is never lost from the list.
import type { CallRow } from "./ctx";
import type { T } from "./i18n";

export type CallItem = {
  id: string; title: string; date: string; time: string | null; minutes: number | null; hasNotes: boolean; onServer: boolean;
  project: string | null; slot: number | null; projectName: string;
};
export type CallDay = { day: string; kind: "today" | "yesterday" | "date"; calls: CallItem[] };
export type CallsView = { days: CallDay[]; projects: { key: string; name: string }[]; total: number; shown: number };

const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const str = (v: unknown) => (typeof v === "string" ? v : "");
const slotOf = (v: unknown) => (typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null);

function item(v: unknown): CallItem {
  const o = obj(v);
  return { id: str(o.id), title: str(o.title), date: str(o.date), time: str(o.time) || null,
    minutes: typeof o.minutes === "number" ? o.minutes : null, hasNotes: o.hasNotes === true, onServer: o.onServer === true,
    project: str(o.project) || null, slot: slotOf(o.slot), projectName: str(o.projectName) };
}

/** The core's answer, or null when it is not one. */
export function parseCalls(v: unknown): CallsView | null {
  const o = obj(v);
  if (o.ok !== true || !Array.isArray(o.days)) return null;
  const days = o.days.map((d): CallDay => {
    const x = obj(d);
    const kind = x.kind === "today" || x.kind === "yesterday" ? x.kind : "date";
    return { day: str(x.day), kind, calls: (Array.isArray(x.calls) ? x.calls : []).map(item).filter((c) => c.id) };
  }).filter((d) => d.day);
  const projects = (Array.isArray(o.projects) ? o.projects : []).map((p) => ({ key: str(obj(p).key), name: str(obj(p).name) })).filter((p) => p.key);
  return { days, projects, total: typeof o.total === "number" ? o.total : 0, shown: typeof o.shown === "number" ? o.shown : 0 };
}

const pad = (n: number) => String(n).padStart(2, "0");
export const dayOf = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** What the core sends for each call. */
export function callsBody(recent: CallRow[]) {
  return recent.map((r) => ({ id: r.id, title: r.title, date: r.date, time: r.time, minutes: r.minutes, hasNotes: r.hasNotes, onServer: r.onServer === true }));
}

/** The same days and order without colours and filters of projects (a title search only). */
export function localView(recent: CallRow[], q: string, now: Date): CallsView {
  const word = q.trim().toLowerCase();
  const rows = recent.filter((r) => /^\d{4}-\d{2}-\d{2}$/.test(r.date) && (!word || r.title.toLowerCase().includes(word) || r.date.includes(word)))
    .map((r): CallItem => ({ id: r.id, title: r.title, date: r.date, time: r.time, minutes: r.minutes, hasNotes: r.hasNotes, onServer: r.onServer === true,
      project: null, slot: null, projectName: "" }));
  const today = dayOf(now);
  const yesterday = dayOf(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
  const byDay = new Map<string, CallItem[]>();
  for (const r of [...rows].sort((a, b) => (b.date + (b.time ?? "")).localeCompare(a.date + (a.time ?? "")))) byDay.set(r.date, [...(byDay.get(r.date) ?? []), r]);
  const days = [...byDay].map(([day, calls]): CallDay => ({ day, kind: day === today ? "today" : day === yesterday ? "yesterday" : "date", calls }));
  return { days, projects: [], total: recent.length, shown: rows.length };
}

/** "Today", "Yesterday", else the weekday and date with a capital (PastCallsView.dayName); the year only when it is not this one. */
export function dayName(d: CallDay, t: T, lang: string, now: Date): string {
  if (d.kind === "today") return t("home.today");
  if (d.kind === "yesterday") return t("home.yesterday");
  const when = new Date(`${d.day}T12:00:00`);
  const s = when.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US",
    { weekday: "long", day: "numeric", month: "long", ...(when.getFullYear() === now.getFullYear() ? {} : { year: "numeric" as const }) });
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** The hover hint of a row: the length, the project and whether the notes are ready. */
export function callHint(c: CallItem, t: T): string {
  return [c.projectName, c.minutes !== null ? t("call.page.minutes", { n: Math.max(1, c.minutes) }) : "", t(c.hasNotes ? "home.tag.notesReady" : "home.recent.noNotes")]
    .filter(Boolean).join("\n");
}
