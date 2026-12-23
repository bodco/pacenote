// Parity E4: the shapes and the pure helpers of the PM's Notion and HubSpot tasks in On you (the Mac's NotionTasks and
// HubSpotTasks, rules/notion-tasks.yaml, rules/hubspot-tasks.yaml). The core reads and writes; this file only orders
// the rows and names what an answer means.
import type { T } from "./i18n";
import { moduleState, type GateRights } from "./gate";

export type Source = "notion" | "hubspot";
export type TaskLink = { id: string; call: string; live: string } | null;
export type NTask = { id: string; title: string; url: string; status: string; due: string; project: string; projects: string[];
  tickBefore: string; linked: TaskLink };
export type HTask = { id: string; title: string; status: string; due: string; owner: string; url: string; linked: TaskLink };
export type Condition = { property: string; type: string; values: string[] };
export type NotionPart = { enabled: boolean; ready: boolean; database: string; tickValue: string; tickProperty: string;
  dueProperty: string; projectProperty: string; mapped: number; conditions: Condition[]; tasks: NTask[]; synced: number;
  error: string; waiting: number; settings?: import("./taskflow").NSettings };
export type HubSpotPart = { enabled: boolean; whose: string; tasks: HTask[]; synced: number; portal: string; error: string;
  waiting: number; refused: { title: string; reason: string }[]; note: string; settings?: import("./taskflow").HSettings };
export type TasksView = { ok: boolean; notion: NotionPart; hubspot: HubSpotPart; error?: string };
export type Undo = { op: string; id: string; value?: string; portal?: string };
export type ActAnswer = { ok: boolean; note?: string; title?: string; value?: string; undo?: Undo | null; queued?: boolean;
  error?: string; reason?: string; url?: string };
export type Row = { source: Source; id: string; title: string; status: string; project: string; due: string; url: string;
  linked: TaskLink; before: string; portal: string };

/** Parity G3: writing tasks to Notion needs the plan's `notion` at `write`: a tick (NotionTasks.tick on the Mac) and
 * Add to Notion tasks. The Mac asks only for the tick; its add and automatic add have no gate of their own. Remove and
 * the HubSpot writes are not gated, as there. The automatic add after a call is gated in the shell: tasksrc::after_call. */
export function writeAllowed(source: Source, op: string, rights: GateRights | null): boolean {
  if (source !== "notion" || (op !== "tick" && op !== "add")) return true;
  return moduleState(rights, "notion", "write").kind !== "plan";
}

/** The commitments order (rules/commitments.yaml, the Mac's On you): late first, then by due date, then without one. */
export function rows(v: TasksView | null): Row[] {
  if (!v) return [];
  const n: Row[] = v.notion.ready ? v.notion.tasks.map((x) => ({ source: "notion", id: x.id, title: x.title, status: x.status,
    project: x.project, due: x.due, url: x.url, linked: x.linked, before: x.tickBefore, portal: "" })) : [];
  const h: Row[] = v.hubspot.enabled ? v.hubspot.tasks.map((x) => ({ source: "hubspot", id: x.id, title: x.title, status: x.status,
    project: "", due: x.due, url: x.url, linked: x.linked, before: x.status, portal: v.hubspot.portal })) : [];
  return [...n, ...h].sort((a, b) => (a.due || "9999").localeCompare(b.due || "9999"));
}

export function late(due: string, today: string): boolean {
  return !!due && due < today;
}

/** A register item linked to a shown task is shown once, as the task. */
export function shownLinks(r: Row[]): Set<string> {
  return new Set(r.filter((x) => x.linked).map((x) => x.linked!.id));
}

/** The second line: project, status, "from a call", due. */
export function second(t: T, r: Row): string[] {
  const status = r.source === "hubspot" ? t(`htask.st.${r.status}`) : r.status;
  return [r.project, status, r.linked ? t("ntask.fromACall") : ""].filter(Boolean);
}

export type Note = { text: string; error?: boolean; open?: string };

/** The toast of an action: the Mac's ntask.* and htask.* lines. */
export function note(t: T, source: Source, op: string, title: string, a: ActAnswer): Note | null {
  if (a.queued) return { text: t("tasks.queued") };
  if (!a.ok) {
    if (a.error === "account_changed") return { text: t("htask.accountChanged"), error: true };
    if (a.error === "remove_refused") {
      return source === "notion" ? { text: t("ntask.removeRefused"), error: true, open: a.url || undefined }
        : { text: t("htask.removeRefused", { reason: a.reason ?? "" }), error: true, open: a.url || undefined };
    }
    return { text: t(source === "notion" ? "ntask.refused" : "htask.refused", { reason: a.reason || a.error || "" }), error: true };
  }
  if (op === "tick") {
    return source === "notion" ? { text: t("ntask.setTo", { title: a.title || title, value: a.value ?? "" }) }
      : { text: t("htask.setDone", { title: a.title || title }) };
  }
  if (op === "remove") return { text: t(source === "notion" ? "ntask.removed" : "htask.removed") };
  return null;
}

/** "synced 3 min ago" for the status line. */
export function ago(t: T, ts: number, now: number): string {
  if (!ts) return t("htask.notChecked");
  const min = Math.max(0, Math.round((now / 1000 - ts) / 60));
  if (min < 1) return t("tasks.ago.now");
  return min < 60 ? t("tasks.ago.min", { n: min }) : t("tasks.ago.h", { n: Math.round(min / 60) });
}

/** The error line of a source, never a modal. */
export function errorLine(t: T, source: Source, e: string): string | null {
  if (!e) return null;
  if (["offline", "no_access", "notion", "hubspot", "no_owner"].includes(e)) return t(`tasks.error.${e}`);
  return source === "hubspot" ? e : t("tasks.error.notion");
}
