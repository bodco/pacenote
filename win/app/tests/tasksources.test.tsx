// @vitest-environment jsdom
// E4: the PM's Notion and HubSpot tasks in On you and their Settings rows (the Mac's NotionTasks and HubSpotTasks).
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: Record<string, unknown> }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: Record<string, unknown>) => {
    calls.push({ cmd, args: args ?? {} });
    const a = answers[cmd];
    if (typeof a === "function") return (a as (x: unknown) => unknown)(args);
    if (a instanceof Error) throw a.message;
    return a;
  },
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { HubSpotTasksRow, NotionTasksRow, TaskRows } from "../src/tasksources";
import { OnYouCard } from "../src/onyou";
import { note, rows, shownLinks, writeAllowed, type TasksView } from "../src/taskrows";
import { translator } from "../src/i18n";
import { forgetRights, type GateRights } from "../src/gate";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
afterEach(() => { cleanup(); forgetRights(); calls.length = 0; answers = {}; vi.useRealTimers(); });

const readOnly = { basis: "live", stale_days: 0, org: "o1", plan: "Solo", trial_days_left: null, locked: [], quotas_exhausted: [],
  all_plans_free: true, levels: { notion: "read" }, ranks: { notion: ["off", "read", "write"] } } as unknown as GateRights;
const view = (over: Partial<{ n: unknown[]; h: unknown[] }> = {}): TasksView => ({
  ok: true,
  notion: { enabled: true, ready: true, database: "Tasks", tickValue: "Done", tickProperty: "Status", dueProperty: "Due",
    projectProperty: "Project", mapped: 1, conditions: [{ property: "Status", type: "status", values: ["Not started", "In progress"] }],
    tasks: (over.n ?? [{ id: "p1", title: "Send the plan to Emily", url: "https://www.notion.so/p1", status: "In progress", due: "2026-12-20",
      project: "Atlas", projects: ["atlas"], tickBefore: "In progress", linked: { id: "c1", call: "x.md", live: "" } }]) as never,
    synced: 0, error: "", waiting: 0 },
  hubspot: { enabled: true, whose: "me", portal: "4711", synced: 0, error: "", waiting: 0, refused: [], note: "",
    tasks: (over.h ?? [{ id: "5", title: "Call Mike", status: "NOT_STARTED", due: "", owner: "me",
      url: "https://app.hubspot.com/tasks/4711/view/all/task/5", linked: null }]) as never },
});

describe("the pure parts", () => {
  it("orders by due date, late first, tasks without a date last", () => {
    const r = rows(view({ n: [
      { id: "a", title: "A", url: "", status: "", due: "", project: "", projects: [], tickBefore: "", linked: null },
      { id: "b", title: "B", url: "", status: "", due: "2026-12-01", project: "", projects: [], tickBefore: "", linked: null }] }));
    expect(r.map((x) => x.id)).toEqual(["b", "a", "5"]);
    expect([...shownLinks(rows(view()))]).toEqual(["c1"]);
    expect(rows({ ...view(), notion: { ...view().notion, ready: false } }).map((x) => x.source)).toEqual(["hubspot"]);
  });

  it("names every answer with the Mac's lines", () => {
    expect(note(t, "notion", "tick", "X", { ok: true, value: "Done" })!.text).toMatch(/X.*set to Done in Notion/);
    expect(note(t, "hubspot", "tick", "X", { ok: true })!.text).toMatch(/X.*set to Completed in HubSpot/);
    expect(note(t, "hubspot", "tick", "X", { ok: false, error: "account_changed" })!.error).toBe(true);
    expect(note(t, "notion", "tick", "X", { ok: false, error: "refused", reason: "no" })!.text).toBe("Notion refused: no");
    expect(note(t, "notion", "tick", "X", { ok: true, queued: true })!.text).toMatch(/Waiting for an answer/);
    expect(writeAllowed("notion", "tick", null)).toBe(true); // no checked plan closes nothing
    expect(writeAllowed("notion", "tick", readOnly)).toBe(false);
    expect(writeAllowed("notion", "tick", { ...readOnly, levels: { notion: "write" } })).toBe(true);
    expect(writeAllowed("notion", "remove", readOnly) && writeAllowed("hubspot", "tick", readOnly)).toBe(true); // as on the Mac
  });
});

describe("On you", () => {
  it("a plan that only reads Notion closes the tick and says so; HubSpot still ticks (E4 with G3)", async () => {
    answers = { pn_tasks: view(), pn_register: { ok: true, mine: [], theirs: [], done: [] }, pn_account: { ok: true, rights: readOnly },
      pn_task_act: { ok: true, title: "Call Mike", value: "", undo: null } };
    render(<OnYouCard t={t} report={vi.fn()} />);
    const row = await screen.findByTestId("task-notion-p1");
    fireEvent.click(row.querySelector("input")!);
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_analytics" && JSON.stringify(c.args).includes("module_locked"))).toBe(true));
    expect(calls.some((c) => c.cmd === "pn_task_act")).toBe(false);
    expect(screen.getByTestId("task-notion-p1")).toBeTruthy();
    fireEvent.click(screen.getByTestId("task-hubspot-5").querySelector("input")!);
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_task_act")).toHaveLength(1));
  });

  it("shows the tasks with their badges and a linked commitment once", async () => {
    answers = {
      pn_tasks: view(),
      pn_register: { ok: true, mine: [
        { id: "c1", text: "Send the plan to Emily", owner: "me", due: "", call: "x.md", created: "", status: "open", proposal: false, notion_page: "p1" },
        { id: "c2", text: "Book the room", owner: "me", due: "", call: "", created: "", status: "open", proposal: false }],
        theirs: [], done: [] },
    };
    render(<OnYouCard t={t} report={vi.fn()} />);
    expect(await screen.findByTestId("task-notion-p1")).toBeTruthy();
    expect(screen.getByTestId("task-hubspot-5").textContent).toContain("HS");
    expect(screen.getByTestId("task-notion-p1").textContent).toMatch(/Atlas · In progress · from a call/);
    await waitFor(() => expect(screen.getAllByText("Send the plan to Emily")).toHaveLength(1));
    expect(screen.getByText("Book the room")).toBeTruthy();
    expect(calls.filter((c) => c.cmd === "pn_tasks").map((c) => c.args.op).slice(0, 2)).toEqual(["view", "sync"]);
  });

  it("ticks a Notion task with Undo that writes the value before", async () => {
    answers = {
      pn_tasks: view(),
      pn_task_act: (a: { op: string }) => a.op === "tick"
        ? { ok: true, note: "set_to", title: "Send the plan to Emily", value: "Done", undo: { op: "untick", id: "p1", value: "In progress" } }
        : { ok: true },
    };
    render(<TaskRows t={t} report={vi.fn()} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: /Send the plan to Emily/ }));
    expect(await screen.findByText(/set to Done in Notion/)).toBeTruthy();
    expect(calls.find((c) => c.cmd === "pn_task_act")!.args).toEqual({ source: "notion", op: "tick", id: "p1", value: null, portal: null });
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_task_act").map((c) => c.args.op)).toEqual(["tick", "untick"]));
    expect(calls.filter((c) => c.cmd === "pn_task_act")[1]!.args.value).toBe("In progress");
  });

  it("gives a refused tick back with the reason", async () => {
    answers = { pn_tasks: view(), pn_task_act: { ok: false, error: "refused", reason: "Validation failed" } };
    render(<TaskRows t={t} report={vi.fn()} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: /Call Mike/ }));
    expect(await screen.findByText("HubSpot refused: Validation failed")).toBeTruthy();
    expect(screen.getByTestId("task-hubspot-5")).toBeTruthy();
  });

  it("asks before removing a task Pacenote did not make, then trashes it with Undo", async () => {
    answers = { pn_tasks: view({ n: [{ id: "p9", title: "Made in Notion", url: "", status: "In progress", due: "", project: "",
      projects: [], tickBefore: "", linked: null }], h: [] }), pn_task_act: { ok: true, note: "removed", undo: { op: "restore", id: "p9" } } };
    render(<TaskRows t={t} report={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    expect(calls.some((c) => c.cmd === "pn_task_act")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Move to trash" }));
    expect(await screen.findByText("Removed, and moved to the Notion trash")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_task_act").map((c) => c.args.op)).toEqual(["remove", "restore"]));
  });

  it("deletes a HubSpot task only after the 8 s Undo", async () => {
    answers = { pn_tasks: view({ n: [], h: [{ id: "5", title: "Call Mike", status: "NOT_STARTED", due: "", owner: "me", url: "",
      linked: { id: "c3", call: "", live: "" } }] }), pn_task_act: { ok: true, note: "removed" } };
    render(<TaskRows t={t} report={vi.fn()} />);
    const remove = await screen.findByRole("button", { name: "Remove" });
    vi.useFakeTimers();
    fireEvent.click(remove);
    expect(screen.getByText(/the HubSpot task is deleted in 8 seconds/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await act(async () => { vi.advanceTimersByTime(9000); });
    expect(calls.some((c) => c.cmd === "pn_task_act")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await act(async () => { vi.advanceTimersByTime(8100); });
    expect(calls.filter((c) => c.cmd === "pn_task_act").map((c) => c.args)).toEqual([
      { source: "hubspot", op: "remove", id: "5", value: null, portal: null }]);
  });

  it("shows nothing while both sources are off", async () => {
    answers = { pn_tasks: { ...view(), notion: { ...view().notion, ready: false, enabled: false }, hubspot: { ...view().hubspot, enabled: false } } };
    render(<TaskRows t={t} report={vi.fn()} />);
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(screen.queryByTestId("task-rows")).toBeNull();
  });
});

describe("Settings", () => {
  it("chooses the Notion tasks database and shows what Pacenote took from it", async () => {
    let chosen = false;
    answers = { pn_tasks: () => (chosen ? view() : { ...view(), notion: { ...view().notion, ready: false, database: "" } }),
      pn_notion_databases: [{ id: "db-1", title: "Tasks" }], pn_tasks_setup: () => { chosen = true; return view(); } };
    render(<NotionTasksRow c={ctx()} connected={true} />);
    fireEvent.click(await screen.findByRole("button", { name: /Choose/ }));
    fireEvent.change(await screen.findByTestId("tasks-dbs"), { target: { value: "db-1" } });
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_tasks_setup")!.args).toEqual(
      { source: "notion", patch: { database: "db-1", databaseName: "Tasks" } }));
    expect((await screen.findByTestId("tasks-summary")).textContent).toMatch(/Status = Done/);
    expect(screen.getByTestId("tasks-status").textContent).toMatch(/1 tasks match now/);
  });

  it("sets whose HubSpot tasks are shown", async () => {
    answers = { pn_tasks: view(), pn_tasks_setup: view() };
    render(<HubSpotTasksRow c={ctx()} connected={true} />);
    fireEvent.change(await screen.findByRole("combobox"), { target: { value: "anyone" } });
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_tasks_setup")!.args).toEqual({ source: "hubspot", patch: { whose: "anyone" } }));
  });

  it("hides both rows while the service is not connected", () => {
    render(<><NotionTasksRow c={ctx()} connected={false} /><HubSpotTasksRow c={ctx()} connected={false} /></>);
    expect(screen.queryByTestId("notion-tasks")).toBeNull();
    expect(screen.queryByTestId("hubspot-tasks")).toBeNull();
  });
});
