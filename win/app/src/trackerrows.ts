// Parity E4 part 2: the Tracker's rows and filters, as the Mac's TrackerScreen orders them (Tracker.swift): the kinds,
// the filters (workspace, project, call, owner, status, find), the groups (overdue, this week, later; waiting and
// confirmed decisions; open and closed risks) and the order inside a group (due day, then title). The core gives the
// rows (`pn_tracker`, livetips_m0.task_flow tracker); colleagues' items of organization projects come from G4.

export type Kind = "task" | "decision" | "risk";
export type TRow = {
  id: string; kind: Kind; title: string; project: string; workspace: string; owner: string; due: string; dueDay: string;
  date?: string; status: string; impact?: string; done: boolean; url: string; callFile?: string; callTitle: string;
  crmTask?: string; local?: boolean; item?: string; live?: string;
  /** PB-450: a task ticked on this computer: the day it was done (YYYY-MM-DD) and who ticked it (manual, a call, ...) */
  doneDay?: string; doneSource?: string;
  /** G4: a colleague's item of an organization project, its slug and whether I may edit it */
  org?: { slug: string; can_edit: boolean; raw: unknown; changedBy?: string };
};
export type Filters = { tab: "tasks" | "decisions" | "risks"; ws: string; project: string; call: string;
  owner: "me" | "anyone" | "others"; status: "open" | "done" | "all"; find: string };
export const DEFAULT_FILTERS: Filters = { tab: "tasks", ws: "", project: "", call: "", owner: "me", status: "open", find: "" };

const WAITING = ["proposed", "draft", "pending", "waiting"];

/** TrackerScreen.isMine: "me", or an owner that holds one of my names. */
export function isMine(owner: string, aliases: string[]): boolean {
  const o = owner.toLowerCase();
  return o === "me" || (!!o && aliases.some((a) => !!a && o.includes(a)));
}

export const kindOf = (tab: Filters["tab"]): Kind => (tab === "decisions" ? "decision" : tab === "risks" ? "risk" : "task");

/** TrackerScreen.list: the rows of one kind under the filters. */
export function list(rows: TRow[], f: Filters, k: Kind, aliases: string[]): TRow[] {
  const q = f.find.toLowerCase();
  return rows.filter((i) => i.kind === k
    && (!f.ws || i.workspace.includes(f.ws))
    && (!f.project || i.project === f.project)
    && (!f.call || i.callTitle === f.call)
    && (f.owner === "anyone" || k !== "task" || (f.owner === "me" ? isMine(i.owner, aliases) : !isMine(i.owner, aliases)))
    && (f.status === "all" || (f.status === "done" ? i.done : !i.done))
    && (!q || i.title.toLowerCase().includes(q) || i.project.toLowerCase().includes(q)));
}

export type Group = { key: string; rows: TRow[]; kind: "plain" | "danger" | "waiting" | "quiet" };

const plusDays = (day: string, n: number) => {
  const d = new Date(`${day}T00:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** DayDue (LiveTipsCore): overdue, today, up to Sunday of this week, later, no date; a finished task is never overdue,
 * it has its own group. */
export type DayDue = "overdue" | "today" | "week" | "later" | "none" | "done";
export const DAY_DUES: DayDue[] = ["overdue", "today", "week", "later", "none", "done"];
export function dayDue(dueDay: string, done: boolean, today: string): DayDue {
  if (done) return "done";
  if (!dueDay) return "none";
  if (dueDay < today) return "overdue";
  if (dueDay === today) return "today";
  const toMonday = 7 - ((new Date(`${today}T00:00:00`).getDay() + 6) % 7);
  return dueDay < plusDays(today, toMonday) ? "week" : "later";
}

/** TrackerScreen.dayGroups (Daybook): tasks by the day they are due, then no date and done, each named by the Mac's key
 * (day.tasks.g.*); decisions waiting / confirmed, risks open / closed as on the other layouts. */
export function groups(rows: TRow[], f: Filters, aliases: string[], today: string): Group[] {
  const all = list(rows, f, kindOf(f.tab), aliases);
  if (f.tab === "decisions") {
    const waiting = all.filter((r) => WAITING.includes(r.status.toLowerCase()));
    return [{ key: "tracker.g.waiting", rows: waiting, kind: "waiting" }, { key: "tracker.g.confirmed", rows: all.filter((r) => !waiting.includes(r)), kind: "plain" }];
  }
  if (f.tab === "risks") {
    return [{ key: "tracker.g.open", rows: all.filter((r) => !r.done), kind: "plain" }, { key: "tracker.g.closed", rows: all.filter((r) => r.done), kind: "quiet" }];
  }
  return DAY_DUES.map((d): Group => ({ key: "day.tasks.g." + d, rows: all.filter((r) => dayDue(r.dueDay, r.done, today) === d),
    kind: d === "overdue" ? "danger" : d === "done" ? "quiet" : "plain" }));
}

/** The name of the filter now, in words (TrackerScreen.dayFilterName). */
export function filterName(f: Filters, t: (k: string) => string): string {
  const out: string[] = [];
  if (f.tab === "tasks") out.push(t(f.owner === "me" ? "day.tasks.mine" : f.owner === "others" ? "day.tasks.others" : "day.tasks.all"));
  if (f.status !== "open") out.push(t(f.status === "done" ? "page.tasks.done" : "day.tasks.anyState"));
  if (f.project) out.push(f.project);
  else if (f.ws) out.push(f.ws);
  else if (f.tab !== "tasks") out.push(t("proj.filter.all"));
  if (f.call) out.push(f.call);
  return out.join(", ");
}

/** TrackerScreen.sorted: due day (none last), then title. */
export function sorted(rows: TRow[]): TRow[] {
  return [...rows].sort((a, b) => (a.dueDay || "9999").localeCompare(b.dueDay || "9999") || a.title.localeCompare(b.title));
}

/** The filter menus' values: projects, workspaces, calls of all rows. */
export function choices(rows: TRow[]) {
  const uniq = (xs: string[]) => [...new Set(xs.filter(Boolean))].sort();
  return {
    projects: uniq(rows.map((r) => r.project)),
    workspaces: uniq(rows.flatMap((r) => r.workspace.split(",").map((w) => w.trim()))),
    calls: uniq(rows.map((r) => r.callTitle)),
  };
}

/** G4: a colleague's item of an organization project as a Tracker row (OrgRegisterStore.trackerItems). */
export type OrgItem = { kind: Kind; id: string; text: string; who: string; status: string; due: string; call_date: string;
  author_name: string; can_edit: boolean; owner_user_id: string; edited_by?: string };
export function orgRow(i: OrgItem, slug: string, project: string, me: string, from: (who: string, day: string) => string): TRow {
  return { id: `o:${i.id}`, kind: i.kind, title: i.text, project, workspace: "", owner: me && i.owner_user_id === me ? "me" : i.who,
    due: i.due, dueDay: /^\d{4}-\d{2}-\d{2}/.test(i.due) ? i.due.slice(0, 10) : "", date: i.call_date, status: i.status,
    done: ["done", "dropped", "reverted", "closed"].includes(i.status), url: "", callTitle: from(i.author_name || "?", i.call_date),
    org: { slug, can_edit: i.can_edit, raw: i } };
}

/** Hide here (the Mac's onYouHidden): the ids On you does not show, kept by this window. */
const HIDDEN_KEY = "onYouHidden";
export function hiddenIds(): Set<string> {
  try {
    return new Set((localStorage.getItem(HIDDEN_KEY) ?? "").split(",").filter(Boolean));
  } catch {
    return new Set();
  }
}
export function hideHere(id: string): Set<string> {
  const s = hiddenIds();
  s.add(id);
  try { localStorage.setItem(HIDDEN_KEY, [...s].join(",")); } catch { /* the list stays for this window */ }
  return s;
}

/** The Tracker's filters, remembered as the Mac's @AppStorage keeps them. */
const FILTERS_KEY = "trackerFilters";
export function loadFilters(): Filters {
  try {
    return { ...DEFAULT_FILTERS, ...(JSON.parse(localStorage.getItem(FILTERS_KEY) ?? "{}") as Partial<Filters>), find: "" };
  } catch {
    return DEFAULT_FILTERS;
  }
}
export function saveFilters(f: Filters): void {
  try { localStorage.setItem(FILTERS_KEY, JSON.stringify({ ...f, find: "" })); } catch { /* not kept */ }
}
