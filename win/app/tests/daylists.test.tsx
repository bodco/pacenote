// @vitest-environment jsdom
// PB-450: Calls by day (search, filters, the project's colour), Tasks (open, Done, All; done days; groups by due day),
// Statistics (minutes by project, scope) and the page of a series: the Mac's DayCalls, DayTasks, DayStats, DaySeries.
// Fixtures only: the core's answers are faked, nothing is read from a disk.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: Record<string, unknown> }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: Record<string, unknown>) => {
    calls.push({ cmd, args: args ?? {} });
    const a = answers[cmd];
    return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
  },
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { CallsScreen } from "../src/callsscreen";
import { dayName, localView, parseCalls } from "../src/callsview";
import { SeriesPage, ageText, nextOf, parsePage } from "../src/seriespage";
import { StatsScreen, type Stats } from "../src/stats";
import { TrackerScreen } from "../src/tracker";
import { DEFAULT_FILTERS, dayDue, filterName, groups, type TRow } from "../src/trackerrows";
import { translator } from "../src/i18n";
import type { CallRow, Ctx } from "../src/ctx";

const t = translator("en");
const recent: CallRow[] = [
  { id: "2026-12-17-1400-standup.app.md", title: "Standup", date: "2026-12-17", time: "14:00", minutes: 15, hasNotes: false },
  { id: "2026-12-17-1000-orbit.app.md", title: "Orbit Launch weekly", date: "2026-12-17", time: "10:00", minutes: 30, hasNotes: true },
  { id: "2026-12-10-1000-old.app.md", title: "Old call", date: "2026-12-10", time: "10:00", minutes: null, hasNotes: true },
];
const ctx = (extra: Partial<Ctx> = {}) => ({ t, lang: "en", report: vi.fn(), recent, reload: vi.fn(), ...extra }) as unknown as Ctx;
afterEach(() => { cleanup(); calls.length = 0; answers = {}; localStorage.clear(); });

// ---------------------------------------------------------------- Calls

const item = (c: CallRow, slot: number | null, project: string | null, name = "") =>
  ({ ...c, project, slot, projectName: name, onServer: false });
const CORE = {
  ok: true, total: 3, shown: 3,
  projects: [{ key: "project:northwind", name: "Northwind Studio" }, { key: "project:orbit", name: "Orbit Launch" }],
  days: [
    { day: "2026-12-17", kind: "today", calls: [item(recent[0]!, 0, "project:orbit", "Orbit Launch"), item(recent[1]!, 0, "project:orbit", "Orbit Launch")] },
    { day: "2026-12-10", kind: "date", calls: [item(recent[2]!, null, null)] },
  ],
};

describe("Calls by day", () => {
  it("reads the core's answer and words the days", () => {
    const v = parseCalls(CORE)!;
    expect(v.days.map((d) => d.kind)).toEqual(["today", "date"]);
    expect(v.days[0]!.calls[0]!.slot).toBe(0);
    expect(parseCalls({ ok: false })).toBeNull();
    expect(parseCalls("junk")).toBeNull();
    const now = new Date(2026, 11, 17, 15, 0);
    expect(dayName(v.days[0]!, t, "en", now)).toBe("Today");
    expect(dayName({ day: "2026-12-16", kind: "yesterday", calls: [] }, t, "en", now)).toBe("Yesterday");
    expect(dayName(v.days[1]!, t, "en", now)).toBe("Thursday, December 10");
    expect(dayName({ day: "2025-12-10", kind: "date", calls: [] }, t, "en", now)).toBe("Wednesday, December 10, 2025");
  });

  it("groups without the core as it does with it: newest first, today and yesterday named, the search by name", () => {
    const now = new Date(2026, 11, 17, 15, 0);
    const v = localView(recent, "", now);
    expect(v.days.map((d) => [d.day, d.kind, d.calls.map((c) => c.time)])).toEqual([["2026-12-17", "today", ["14:00", "10:00"]], ["2026-12-10", "date", ["10:00"]]]);
    expect(localView(recent, " ORBIT ", now).days[0]!.calls.map((c) => c.title)).toEqual(["Orbit Launch weekly"]);
    expect(localView(recent, "nothing", now)).toMatchObject({ days: [], total: 3, shown: 0 });
  });

  it("lists the calls by day, each in its project's colour, and the project filter and search go to the core", async () => {
    answers = { pn_day_plan: CORE, pn_memory: null };
    const open = vi.fn();
    const c = ctx();
    render(<CallsScreen c={c} open={open} goStats={vi.fn()} />);
    const row = await screen.findByTestId("call-2026-12-17-1000-orbit.app.md");
    await waitFor(() => expect(row.getAttribute("style") ?? "").toContain("--proj-fill"));      // after the core's answer
    expect(row.textContent).toContain("Orbit Launch weekly");
    expect(within(screen.getByTestId("day-2026-12-17")).getByRole("heading", { level: 2 }).textContent).toBe("Today");
    expect(screen.getByTestId("call-2026-12-10-1000-old.app.md").getAttribute("style") ?? "").not.toContain("--proj-fill");
    // a call without notes says so in its row; the length is in the hint
    expect(screen.getByTestId("call-2026-12-17-1400-standup.app.md").textContent).toContain(t("home.recent.noNotes"));
    expect(row.getAttribute("title")).toContain("30 min");
    fireEvent.click(row);
    expect(open).toHaveBeenCalledWith("2026-12-17-1000-orbit.app.md");
    // the filter lists the projects that have calls and goes to the core
    fireEvent.change(screen.getByRole("combobox", { name: t("proj.filter.help") }), { target: { value: "project:northwind" } });
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_day_plan").at(-1)?.args).toMatchObject({ op: "calls", body: { project: "project:northwind", q: "" } }));
    fireEvent.change(screen.getByTestId("calls-find"), { target: { value: "orbit" } });
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_day_plan").at(-1)?.args).toMatchObject({ body: { q: "orbit" } }));
    expect(screen.getAllByRole("button", { name: t("past.clear") }).length).toBeGreaterThan(0);
  });

  it("keeps Hide, the text search, Ask and Statistics of today's list", async () => {
    answers = { pn_day_plan: CORE, pn_memory: null };
    const goStats = vi.fn();
    const c = ctx();
    render(<CallsScreen c={c} open={vi.fn()} goStats={goStats} />);
    fireEvent.click(await screen.findByTestId("hide-2026-12-10-1000-old.app.md"));
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_memory")?.args).toEqual({ op: "hide", args: { id: "2026-12-10-1000-old.app.md", hidden: true } }));
    expect(c.reload).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: t("memory.ask") })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: t("day.stats.open") }));
    expect(goStats).toHaveBeenCalled();
  });

  it("says no calls yet or no call matches, and still lists the calls when the core is not there", async () => {
    answers = { pn_day_plan: { ok: true, days: [], projects: [], total: 3, shown: 0 } };
    render(<CallsScreen c={ctx()} open={vi.fn()} goStats={vi.fn()} />);
    expect((await screen.findByTestId("recent-empty")).textContent).toBe(t("past.none"));
    cleanup();
    answers = {};      // the command answers nothing: the grouping without colours
    render(<CallsScreen c={ctx()} open={vi.fn()} goStats={vi.fn()} />);
    expect(await screen.findByTestId("call-2026-12-10-1000-old.app.md")).toBeTruthy();
    cleanup();
    render(<CallsScreen c={ctx({ recent: [] })} open={vi.fn()} goStats={vi.fn()} />);
    expect((await screen.findByTestId("recent-empty")).textContent).toBe(t("home.recent.empty"));
  });
});

// ---------------------------------------------------------------- Tasks

const row = (o: Partial<TRow>): TRow => ({ id: "c:1", kind: "task", title: "Book the venue", project: "Atlas", workspace: "", owner: "me",
  due: "", dueDay: "", status: "Open", done: false, url: "", callTitle: "Weekly sync", local: true, item: "1", ...o });

describe("Tasks by the day they are due", () => {
  const today = "2026-12-23";      // a Wednesday
  it("DayDue: overdue, today, up to Sunday, later, no date; a done task is never overdue", () => {
    expect([["2026-12-22", false], ["2026-12-23", false], ["2026-12-27", false], ["2026-12-28", false], ["", false], ["2026-12-01", true]]
      .map(([d, done]) => dayDue(d as string, done as boolean, today))).toEqual(["overdue", "today", "week", "later", "none", "done"]);
    expect(dayDue("2026-12-27", false, "2026-12-27")).toBe("today");      // Sunday: the week ends today
    expect(dayDue("2026-12-28", false, "2026-12-27")).toBe("later");      // and Monday is the next week's
  });

  it("puts a done task under Done, in the Mac's order, and Done and All show it", () => {
    const rows = [row({ id: "c:1", dueDay: "2026-12-20" }), row({ id: "c:2", dueDay: today }), row({ id: "c:3", done: true, status: "done", doneDay: "2026-12-22" }), row({ id: "c:4" })];
    const g = (f = DEFAULT_FILTERS) => groups(rows, f, [], today).filter((x) => x.rows.length).map((x) => [x.key, x.rows.map((r) => r.id)]);
    expect(g()).toEqual([["day.tasks.g.overdue", ["c:1"]], ["day.tasks.g.today", ["c:2"]], ["day.tasks.g.none", ["c:4"]]]);
    expect(g({ ...DEFAULT_FILTERS, status: "done" })).toEqual([["day.tasks.g.done", ["c:3"]]]);
    expect(g({ ...DEFAULT_FILTERS, status: "all" }).map((x) => x[0])).toEqual(["day.tasks.g.overdue", "day.tasks.g.today", "day.tasks.g.none", "day.tasks.g.done"]);
  });

  it("names the filter in words", () => {
    expect(filterName(DEFAULT_FILTERS, t)).toBe("My tasks");
    expect(filterName({ ...DEFAULT_FILTERS, owner: "anyone", status: "all", project: "Atlas", call: "Weekly sync" }, t)).toBe("All tasks, Open and done, Atlas, Weekly sync");
    expect(filterName({ ...DEFAULT_FILTERS, tab: "risks" }, t)).toBe("All projects");
  });

  const view = (items: TRow[]) => ({ ok: true, items, notionOn: false, mirrorAt: 0, aliases: [], projects: [{ slug: "atlas", name: "Atlas", workspace: "" }] });

  it("shows a ticked task kept here under Done and All with its done day, its call and its project's colour", async () => {
    answers = {
      pn_tracker: view([row({ id: "c:1", title: "Open one" }), row({ id: "c:2", title: "Finished one", done: true, status: "done", doneDay: "2026-12-22", doneSource: "manual", item: "2" })]),
      pn_project_colours: { ok: true, colours: { "project:atlas": 2 }, chosen: [], offered: [0, 1, 2] },
      pn_server: { ok: true, link: null },
    };
    render(<TrackerScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    expect(await screen.findByTestId("row-c:1")).toBeTruthy();
    expect(screen.queryByTestId("row-c:2")).toBeNull();           // Open: only the open ones
    const filters = screen.getByTestId("tracker-filters");
    fireEvent.change(within(filters).getByRole("combobox", { name: "Status" }), { target: { value: "all" } });
    const done = await screen.findByTestId("row-c:2");
    expect(within(screen.getByTestId("group-day.tasks.g.done")).getByTestId("row-c:2")).toBe(done);
    expect(done.textContent).toContain("Dec 22");                  // the day it was done
    expect(done.textContent).toContain("Weekly sync");             // its source: the call
    expect((within(done).getByRole("checkbox") as HTMLInputElement).checked).toBe(true);
    expect(done.querySelector(".day-sq")?.getAttribute("style")).toContain("--proj-fill");
    fireEvent.change(within(filters).getByRole("combobox", { name: "Status" }), { target: { value: "done" } });
    await waitFor(() => expect(screen.queryByTestId("row-c:1")).toBeNull());
    expect(screen.getByTestId("row-c:2")).toBeTruthy();
    expect(filters.querySelector("summary")?.textContent).toBe("My tasks, Done");
  });

  it("says what is empty in the Mac's words", async () => {
    answers = { pn_tracker: view([]), pn_server: { ok: true, link: null } };
    render(<TrackerScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    expect(await screen.findByText(t("day.tasks.none"))).toBeTruthy();
    fireEvent.change(within(screen.getByTestId("tracker-filters")).getByRole("combobox", { name: "Status" }), { target: { value: "done" } });
    expect(await screen.findByText(t("day.tasks.noneDone"))).toBeTruthy();
  });
});

// ---------------------------------------------------------------- Statistics

const STATS: Stats = {
  range: { start: "2026-12-14", end: "2026-12-21" }, period: { start: "2026-12-14", end: "2026-12-21", kind: "week" },
  this: { calls: 14, minutes: 400, prepared: 1 }, prev: { calls: 1, minutes: 30 }, busiest: { date: "2026-12-15", minutes: 60, calls: 1 },
  bars: [{ date: "2026-12-14", minutes: 0, calls: 0, parts: [] },
    { date: "2026-12-15", minutes: 90, calls: 2, parts: [{ key: "project:orbit", minutes: 60 }, { key: "", minutes: 30 }] }],
  legend: [{ key: "project:orbit", name: "Orbit Launch" }, { key: "", name: "" }],
  scopes: { projects: [{ slug: "orbit", name: "Orbit Launch" }], workspaces: ["Client A"] },
  calls: Array.from({ length: 14 }, (_, i) => ({ id: `c${i}.md`, title: `Call ${i}`, date: "2026-12-15", time: `${String(8 + i % 10).padStart(2, "0")}:00`, minutes: 20,
    prepared: false, sales: false, project: i === 0 ? "project:orbit" : "" })),
  quality: { talk_share: 0.42, no_decision: 1, unanswered: 2, per_call_prepared: 1.5, per_call_unprepared: 0 },
  short: { average: 37.5, longest: { title: "Call 0", minutes: 60 }, sales: 0, sales_known: null },
  ai: { spent: 3.5, cap: 100 },
};

describe("Statistics", () => {
  it("draws the day's minutes by project in the projects' colours with a legend, and shows the blocks of the Mac's page", async () => {
    answers = { pn_stats: STATS, pn_project_colours: { ok: true, colours: { "project:orbit": 1 }, chosen: [], offered: [0, 1] } };
    render(<StatsScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    const st = await screen.findByTestId("stats");
    await waitFor(() => expect(within(screen.getByTestId("stats-legend")).getByText("Orbit Launch")).toBeTruthy());
    const bar = within(st).getAllByRole("listitem")[1]!;
    const segs = bar.querySelectorAll(".seg");
    expect(segs.length).toBe(2);
    expect((segs[0] as HTMLElement).getAttribute("style")).toContain("--proj-fill");        // orbit: a project colour
    expect((segs[1] as HTMLElement).getAttribute("style") ?? "").not.toContain("--proj-fill"); // the rest: grey
    expect(bar.getAttribute("title")).toContain("Orbit Launch: 60 min");
    // three numbers, the details as plain facts, the AI month
    expect(within(screen.getByTestId("stats-numbers")).getAllByText(/./).length).toBeGreaterThan(3);
    const details = screen.getByTestId("stats-details");
    expect(within(details).getByText("42%")).toBeTruthy();
    expect(within(details).getByText("$3.50 of $100")).toBeTruthy();
  });

  it("shows the first twelve calls and Show all; a scope goes to the core", async () => {
    answers = { pn_stats: STATS };
    render(<StatsScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    const st = await screen.findByTestId("stats");
    expect(st.querySelectorAll(".day-rows .day-row").length).toBe(12);
    fireEvent.click(within(st).getByRole("button", { name: "Show all 14" }));
    expect(st.querySelectorAll(".day-rows .day-row").length).toBe(14);
    fireEvent.change(within(st).getByRole("combobox", { name: t("stats.scope") }), { target: { value: "p:orbit" } });
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_stats").at(-1)?.args).toMatchObject({ scope: "p:orbit", period: "week" }));
    fireEvent.change(within(st).getByRole("combobox", { name: t("stats.scope") }), { target: { value: "w:Client A" } });
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_stats").at(-1)?.args).toMatchObject({ scope: "w:Client A" }));
  });
});

// ---------------------------------------------------------------- the page of a series

const PAGE = {
  ok: true, id: "s1", name: "Weekly sync", project: "Atlas", titles: ["weeklysync"],
  calls: [{ id: "2026-12-17-1000-weekly-sync.app.md", title: "Weekly sync", date: "2026-12-17", time: "10:00", minutes: 30, decisions: ["Ship on Friday", "Cut the scope"] },
    { id: "2026-12-10-1000-weekly-sync.app.md", title: "Weekly sync", date: "2026-12-10", time: "10:00", minutes: 25, decisions: [] }],
  left: [{ id: "cp2", text: "Draft the plan", who: "me", due: "Friday", n: 3, since: "2026-12-03", call: "2026-12-03-1000-weekly-sync.app.md" },
    { id: "qBudget?", text: "Budget?", who: "", due: "", n: 2, since: "2026-12-10", call: "2026-12-17-1000-weekly-sync.app.md", question: true }],
  changed: [{ id: "dShip", text: "Ship on Friday", who: "", kind: "decided", call: "2026-12-17-1000-weekly-sync.app.md" },
    { id: "xp3", text: "Book the room", who: "Mike", kind: "closed", call: "" }],
  force: [{ title: "Ship in May", date: "2026-12-01" }],
};

describe("The page of a series", () => {
  it("reads the core's page and words the age of an open item", () => {
    const p = parsePage(PAGE)!;
    expect(p.left.map((l) => l.question === true)).toEqual([false, true]);
    expect(parsePage({ ok: false })).toBeNull();
    expect(ageText(t, 3, "2026-12-03", "en")).toBe("open for 3 calls, since Dec 3");
    expect(ageText(t, 1, "2026-12-17", "en")).toBe("new on Dec 17");
  });

  it("finds the next call of the series in the calendar by its title", () => {
    const ev = (title: string, start: string) => ({ key: title + start, id: "", account: "", title, start, end: start, link: null, place: "ahead", people: [] }) as never;
    const now = Date.parse("2026-12-20T09:00:00");
    expect(nextOf([ev("Weekly Sync", "2026-12-24T10:00:00"), ev("Weekly sync", "2026-12-22T10:00:00"), ev("Other", "2026-12-21T10:00:00"), ev("Weekly sync", "2026-12-19T10:00:00")],
      ["weeklysync"], now)?.start).toBe("2026-12-22T10:00:00");
  });

  it("shows what is left, what changed, the past calls and the decisions in force, and a row opens its call", async () => {
    answers = { pn_series: PAGE, pn_upnext: { enabled: true, accounts: [], events: [{ key: "e1", id: "e1", account: "a", title: "Weekly sync", start: "2099-01-05T10:00:00", end: "2099-01-05T10:30:00", link: null, place: "ahead", people: [] }] },
      pn_day_plan: { ok: true, days: [{ day: "2026-12-17", kind: "date", calls: [{ id: "x", title: "Weekly sync", date: "2026-12-17", slot: 3 }] }], projects: [], total: 1, shown: 1 } };
    const open = vi.fn();
    const goTasks = vi.fn();
    render(<SeriesPage c={ctx({ recent: [{ id: "2026-12-17-1000-weekly-sync.app.md", title: "Weekly sync", date: "2026-12-17", time: "10:00", minutes: 30, hasNotes: true }] })}
      id="2026-12-17-1000-weekly-sync.app.md" back={vi.fn()} open={open} goTasks={goTasks} />);
    const page = await screen.findByTestId("series-page");
    expect(calls.find((x) => x.cmd === "pn_series")?.args).toEqual({ op: "page", id: "2026-12-17-1000-weekly-sync.app.md" });
    const left = within(screen.getByTestId("series-left"));
    expect(left.getByText("Draft the plan").closest("li")?.textContent).toContain("You");
    expect(left.getByText("Draft the plan").closest("[title]")?.getAttribute("title")).toContain("open for 3 calls, since Dec 3");
    expect(left.getByText("Budget?").closest("[title]")?.getAttribute("title")).toContain(t("series.lingering"));
    const since = within(screen.getByTestId("series-since"));
    expect(since.getByText("Book the room").className).toContain("struck");
    expect(within(screen.getByTestId("series-calls")).getByText("2 decisions")).toBeTruthy();
    expect(within(screen.getByTestId("series-force")).getByText("Ship in May")).toBeTruthy();
    await waitFor(() => expect(page.textContent).toContain("Next call:"));
    await waitFor(() => expect(page.querySelector(".day-hero")?.getAttribute("style")).toContain("--proj-fill"));
    fireEvent.click(left.getByText("Draft the plan"));
    expect(open).toHaveBeenCalledWith("2026-12-03-1000-weekly-sync.app.md");
    fireEvent.click(within(page).getByRole("button", { name: t("day.tasks.series.last") }));
    expect(open).toHaveBeenLastCalledWith("2026-12-17-1000-weekly-sync.app.md");
    fireEvent.click(within(page).getByRole("button", { name: t("page.tasks.openTracker") }));
    expect(goTasks).toHaveBeenCalled();
  });

  it("says nothing is left open when it is not", async () => {
    answers = { pn_series: { ...PAGE, left: [], changed: [], force: [] } };
    render(<SeriesPage c={ctx()} id="x" back={vi.fn()} open={vi.fn()} />);
    expect(await screen.findByText(t("day.tasks.series.none"))).toBeTruthy();
    expect(screen.queryByText(t("day.tasks.series.since"))).toBeNull();
  });
});
