// @vitest-environment jsdom
// E4 part 2: the Tracker screen, the Mac's task pickers in Settings, On you's Add to Tracker, Add to HubSpot tasks,
// Hide here and the linked tick, and the after-call toast with Undo. Fixtures only: no Notion or HubSpot is reached.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: Record<string, unknown> }[] = [];
let answers: Record<string, unknown> = {};
let emit: ((p: unknown) => void) | null = null;
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: Record<string, unknown>) => {
    calls.push({ cmd, args: args ?? {} });
    const a = answers[cmd];
    if (typeof a === "function") return (a as (x: unknown) => unknown)(args);
    return a;
  },
}));
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, cb: (e: { payload: unknown }) => void) => {
    if (name === "pn://tasks-added") emit = (p) => cb({ payload: p });
    return () => {};
  },
}));

import { TrackerScreen } from "../src/tracker";
import { DEFAULT_FILTERS, groups, hiddenIds, isMine, list, orgRow, type OrgItem, type TRow } from "../src/trackerrows";
import { HubSpotTasksMore, NotionTasksMore, TasksAddedToast, canAdd, type HSettings, type NSettings } from "../src/taskflow";
import { OnYouCard } from "../src/onyou";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";
import type { TasksView } from "../src/taskrows";
import { forgetRights, onLocked } from "../src/gate";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
afterEach(() => { cleanup(); calls.length = 0; answers = {}; emit = null; localStorage.clear(); });

const row = (o: Partial<TRow>): TRow => ({ id: "c:1", kind: "task", title: "Book the venue", project: "Atlas", workspace: "Client A",
  owner: "me", due: "", dueDay: "", status: "Open", done: false, url: "", callTitle: "Weekly sync", local: true, item: "1", ...o });

describe("the Tracker's rows", () => {
  const today = "2026-12-23";
  const rows = [
    row({ id: "c:1", dueDay: "2026-12-20", title: "Late one" }),
    row({ id: "c:2", dueDay: "2026-12-26", title: "This week" }),
    row({ id: "c:3", dueDay: "", title: "Some day" }),
    row({ id: "c:4", owner: "Mike", title: "Mike's" }),
    row({ id: "c:5", owner: "Emily Stone", title: "Emily's" }),
    row({ id: "c:6", done: true, title: "Done one" }),
    row({ id: "d:1", kind: "decision", status: "proposed", title: "Go with plan B" }),
    row({ id: "d:2", kind: "decision", status: "made", title: "Ship in May" }),
    row({ id: "r:1", kind: "risk", status: "open", title: "Late supplier" }),
  ];

  it("groups tasks as the Mac does: overdue, this week, later, mine by default", () => {
    const g = groups(rows, DEFAULT_FILTERS, [], today);
    expect(g.map((x) => [x.key, x.rows.map((r) => r.id)])).toEqual([
      ["tracker.g.overdue", ["c:1"]], ["tracker.g.week", ["c:2"]], ["tracker.g.later", ["c:3"]]]);
    expect(list(rows, { ...DEFAULT_FILTERS, owner: "others" }, "task", []).map((r) => r.id)).toEqual(["c:4", "c:5"]);
    expect(list(rows, { ...DEFAULT_FILTERS, status: "done" }, "task", []).map((r) => r.id)).toEqual(["c:6"]);
    expect(isMine("Emily Stone", ["emily"])).toBe(true);
    expect(list(rows, DEFAULT_FILTERS, "task", ["emily"]).map((r) => r.id)).toContain("c:5");
  });

  it("splits decisions into waiting and confirmed, risks into open and closed", () => {
    const d = groups(rows, { ...DEFAULT_FILTERS, tab: "decisions", status: "all" }, [], today);
    expect(d.map((x) => x.rows.map((r) => r.id))).toEqual([["d:1"], ["d:2"]]);
    const r = groups(rows, { ...DEFAULT_FILTERS, tab: "risks" }, [], today);
    expect(r[0]!.rows.map((x) => x.id)).toEqual(["r:1"]);
  });

  it("names a colleague's item by its call and makes mine my own", () => {
    const from = (who: string, day: string) => t("orgreg.from", { who, day });
    const o = orgRow({ kind: "task", id: "x1", text: "Send the deck", who: "Mike", status: "open", due: "2026-12-24", call_date: "2026-12-22",
      author_name: "Mike", can_edit: true, owner_user_id: "u2" }, "atlas", "Atlas", "u1", from);
    expect([o.owner, o.callTitle, o.dueDay]).toEqual(["Mike", "from Mike's call, 2026-12-22", "2026-12-24"]);
    expect(orgRow({ ...(o.org!.raw as OrgItem), owner_user_id: "u1" }, "atlas", "Atlas", "u1", from).owner).toBe("me");
  });
});

const view = (items: TRow[], notionOn = false) => ({ ok: true, items, notionOn, mirrorAt: 0, aliases: [],
  projects: [{ slug: "atlas", name: "Atlas", workspace: "" }] });

describe("the Tracker screen", () => {
  it("shows the local banner without Notion and ticks each row where the Mac writes it", async () => {
    answers = {
      pn_tracker: view([row({ id: "c:1", item: "1" }), row({ id: "hs:77", item: undefined, local: false, crmTask: "77", title: "Call Emily",
        url: "https://app.hubspot.com/tasks/1/view/all/task/77" })]),
      pn_task_item: { ok: true }, pn_task_act: { ok: true },
      pn_server: (a: { op: string }) => (a.op === "section" ? { ok: true, link: null } : { ok: true }),
    };
    render(<TrackerScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    expect(await screen.findByTestId("tracker-local")).toBeTruthy();
    fireEvent.click(within(await screen.findByTestId("row-c:1")).getByRole("checkbox"));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_task_item")?.args).toEqual({ id: "1", op: "done" }));
    fireEvent.click(within(screen.getByTestId("row-hs:77")).getByRole("checkbox"));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_task_act")?.args).toEqual(
      { source: "hubspot", op: "tick", id: "77", value: null, portal: null }));
  });

  it("adds a task of mine to the chosen project", async () => {
    answers = { pn_tracker: view([]), pn_tracker_new: { ok: true }, pn_server: { ok: true, link: null } };
    render(<TrackerScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "New task" }));
    const box = screen.getByTestId("tracker-new");
    fireEvent.change(within(box).getByRole("textbox"), { target: { value: "Book the venue" } });
    fireEvent.change(within(box).getByRole("combobox"), { target: { value: "atlas" } });
    fireEvent.click(within(box).getByRole("button"));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_tracker_new")?.args).toEqual({ project: "atlas", text: "Book the venue" }));
  });

  it("brings colleagues' items of a linked project and ticks them in the organization", async () => {
    const item = { kind: "task", id: "x1", text: "Send the deck", who: "Mike", status: "open", due: "", call_date: "2026-12-22",
      author_name: "Mike", can_edit: true, owner_user_id: "u2", rev: 3 };
    answers = {
      pn_tracker: view([]),
      pn_server: (a: { op: string }) => a.op === "section" ? { ok: true, link: { id: "p", org: "o", name: "Atlas", known: true } }
        : a.op === "registers" ? { ok: true, items: [item], members: [], me: "u1" } : { ok: true, outcome: "saved" },
    };
    render(<TrackerScreen c={ctx()} back={vi.fn()} open={vi.fn()} />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Owner" }), { target: { value: "anyone" } });
    const r = await screen.findByTestId("row-o:x1");
    expect(r.textContent).toContain("from Mike's call");
    fireEvent.click(within(r).getByRole("checkbox"));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_server" && (c.args.op === "register_change"))?.args).toEqual(
      { module: "livetips_m0.org_projects", op: "register_change", args: { slug: "atlas", item, change: { status: "done" } } }));
  });
});

const ns: NSettings = { personProperty: "Assignee", personId: "", personName: "", conditions: [{ property: "Status", type: "status", values: ["Open"] }],
  tickProperty: "Status", tickType: "status", tickValue: "Done", dueProperty: "Due", projectProperty: "Project", projectType: "relation",
  projectMap: {}, autoAdd: false };
const hs: HSettings = { queueId: "", queueName: "", type: "TODO", priority: "NONE", dueDays: 1, autoAdd: false, destination: "notion" };

describe("the Mac's task pickers", () => {
  it("chooses the person, a condition value and a project value", async () => {
    answers = { pn_task_choices: { ok: true, properties: [{ name: "Assignee", type: "people" }, { name: "Status", type: "status" },
      { name: "Project", type: "relation" }, { name: "Due", type: "date" }], options: { Status: ["Open", "Doing", "Done"] }, complete: { Status: ["Done"] },
      related: { Project: [{ value: "rel-1", name: "Atlas page" }] }, users: [{ id: "u-1", name: "Mike" }], projects: [{ key: "atlas", name: "Atlas" }] } };
    const setup = vi.fn();
    render(<NotionTasksMore c={ctx()} s={ns} setup={setup} />);
    fireEvent.change(await screen.findByRole("combobox", { name: t("ntset.onMeMeans") }), { target: { value: "u-1" } });
    expect(setup).toHaveBeenLastCalledWith({ personId: "u-1", personName: "Mike" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Doing" }));
    expect(setup).toHaveBeenLastCalledWith({ conditions: [{ property: "Status", type: "status", values: ["Open", "Doing"] }] });
    fireEvent.click(screen.getByRole("checkbox", { name: "Atlas page" }));
    expect(setup).toHaveBeenLastCalledWith({ projectMap: { atlas: ["rel-1"] } });
    expect((screen.getByTestId("notion-auto-add") as HTMLInputElement).checked).toBe(false);
  });

  it("keeps the automatic add off until it is turned on, and the destination only with Notion ready", async () => {
    answers = { pn_task_choices: { ok: true, queues: [{ value: "12", label: "Follow-ups" }], types: [], priorities: [] } };
    const setup = vi.fn();
    const { rerender } = render(<HubSpotTasksMore c={ctx()} s={hs} notionReady={false} setup={setup} />);
    expect((screen.getByTestId("hubspot-auto-add") as HTMLInputElement).checked).toBe(false);
    expect(screen.queryByTestId("tasks-destination")).toBeNull();
    fireEvent.click(screen.getByTestId("hubspot-auto-add"));
    expect(setup).toHaveBeenLastCalledWith({ autoAdd: true });
    fireEvent.change(await screen.findByRole("combobox", { name: t("htask.queue") }), { target: { value: "12" } });
    expect(setup).toHaveBeenLastCalledWith({ queueId: "12", queueName: "Follow-ups" });
    rerender(<HubSpotTasksMore c={ctx()} s={hs} notionReady setup={setup} />);
    fireEvent.change(screen.getByTestId("tasks-destination"), { target: { value: "hubspot" } });
    expect(setup).toHaveBeenLastCalledWith({ destination: "hubspot" });
  });
});

const tasks = (notionReady: boolean, hubspot: boolean) => ({ ok: true,
  notion: { enabled: notionReady, ready: notionReady, database: "", tickValue: "", tickProperty: "", dueProperty: "", projectProperty: "",
    mapped: 0, conditions: [], tasks: [], synced: 0, error: "", waiting: 0 },
  hubspot: { enabled: hubspot, whose: "me", tasks: [], synced: 0, portal: "", error: "", waiting: 0, refused: [], note: "" } }) as TasksView;

describe("On you's menus", () => {
  const reg = { ok: true, mine: [
    { id: "c1", text: "Book the venue", owner: "me", due: "", call: "", created: "", status: "open", proposal: false },
    { id: "c2", text: "Call Emily", owner: "me", due: "", call: "", created: "", status: "open", proposal: false, crm_task: "77" }],
    theirs: [], done: [] };

  it("adds an item to the Tracker, hides one here and ticks a linked one through the core", async () => {
    answers = { pn_register: reg, pn_tasks: tasks(true, true), pn_task_add: { ok: true, id: "p1" }, pn_task_item: { ok: true } };
    render(<OnYouCard t={t} report={vi.fn()} />);
    const add = await screen.findAllByRole("button", { name: "Add to Tracker" });
    expect(add).toHaveLength(1);   // the linked one is in HubSpot already
    expect(screen.getAllByRole("button", { name: "Add to HubSpot tasks" })).toHaveLength(1);
    fireEvent.click(add[0]!);
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_task_add")?.args).toEqual({ source: "notion", id: "c1" }));
    expect(await screen.findByText("1 commitments added to Notion")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: /Call Emily/ }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_task_item")?.args).toEqual({ id: "c2", op: "done" }));
    expect(calls.some((c) => c.cmd === "pn_register" && c.args.op === "done")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Hide here" })[0]!);
    await waitFor(() => expect(screen.queryByText("Book the venue")).toBeNull());
    expect([...hiddenIds()]).toEqual(["c1"]);
  });

  it("a plan without writing to Notion adds nothing there and shows why; HubSpot still works", async () => {
    forgetRights();
    const locked = vi.fn();
    const off = onLocked(locked);
    const rights = { basis: "live", levels: { notion: "read" }, ranks: { notion: ["off", "read", "write"] } };
    answers = { pn_register: reg, pn_tasks: tasks(true, true), pn_task_add: { ok: true, id: "p1" }, pn_account: { ok: true, rights } };
    render(<OnYouCard t={t} report={vi.fn()} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Add to Tracker" }))[0]!);
    await waitFor(() => expect(locked).toHaveBeenCalled());
    expect(calls.some((c) => c.cmd === "pn_task_add")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Add to HubSpot tasks" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_task_add")?.args).toEqual({ source: "hubspot", id: "c1" }));
    off();
    forgetRights();
  });

  it("hides a task row here and keeps its linked commitment out, but never offers Hide here on Promised to you", async () => {
    const v = tasks(true, false);
    v.notion.tasks = [{ id: "p1", title: "Send the plan to Emily", url: "", status: "In progress", due: "", project: "", projects: [],
      tickBefore: "", linked: { id: "c1", call: "", live: "" } }];
    answers = { pn_tasks: v, pn_register: { ok: true, mine: [
      { id: "c1", text: "Send the plan to Emily", owner: "me", due: "", call: "", created: "", status: "open", proposal: false, notion_page: "p1" }],
      theirs: [{ id: "t1", text: "Mike sends the budget", owner: "Mike", due: "", call: "", created: "", status: "open", proposal: false }], done: [] } };
    render(<OnYouCard t={t} report={vi.fn()} />);
    const row = await screen.findByTestId("task-notion-p1");
    expect(within(screen.getByTestId("on-them")).queryByRole("button", { name: "Hide here" })).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Hide here" }));
    await waitFor(() => expect(screen.queryByTestId("task-notion-p1")).toBeNull());
    expect(screen.queryByText("Send the plan to Emily")).toBeNull();
    expect([...hiddenIds()]).toEqual(["p1"]);
  });

  it("offers no add while Notion and HubSpot tasks are off", () => {
    expect(canAdd(tasks(false, false), { owner: "me" })).toEqual({ notion: false, hubspot: false });
    expect(canAdd(tasks(true, false), { owner: "Mike" })).toEqual({ notion: false, hubspot: false });
    expect(canAdd(tasks(true, true), { owner: "me", notion_page: "p" })).toEqual({ notion: false, hubspot: false });
  });
});

describe("after a call", () => {
  it("names what the automatic add made and undoes it", async () => {
    answers = { pn_task_undo_adds: { ok: true } };
    render(<TasksAddedToast t={t} report={vi.fn()} />);
    await waitFor(() => expect(emit).not.toBeNull());
    emit!({ file: "C:/p/live/a.md", result: { notion: [], hubspot: ["901", "902"], relink: false, mapNotice: "", portal: "4711" } });
    expect(await screen.findByText("2 commitments added to HubSpot tasks")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_task_undo_adds")?.args).toEqual(
      { source: "hubspot", file: "C:/p/live/a.md", ids: ["901", "902"], portal: "4711" }));
  });
});
