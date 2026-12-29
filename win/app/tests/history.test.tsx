// @vitest-environment jsdom
// Slice 3 (W10): the call page, the search across calls, the follow-up draft and This week on Home.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (a instanceof Error) throw a.message;
  return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
const emitted = vi.fn();
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {}, emit: (e: string, p?: unknown) => emitted(e, p) }));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { forgetRights } from "../src/gate";
import { extraNames, notionDeletes, serverCopy, type NotionExtra } from "../src/w15callpage";
import { day, filterLines, followupOf, hitsOf, pageOf, qualityOf, weekStats } from "../src/history";
import type { CallRow } from "../src/ctx";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const today = day(new Date());
const ROW = { id: "2026-12-16-2121-weekly.app.md", title: "Weekly sync with Mike", date: today, time: "21:21", minutes: 34, tips: 3, hasNotes: true };
const OLD = { id: "2026-01-02-0900-old.app.md", title: "Old call with Emily", date: "2026-01-02", time: "09:00", minutes: 10, tips: 1, hasNotes: false };
const PAGE = {
  ok: true, title: "Weekly sync with Mike", start: "", cut: false,
  lines: [{ t: "21:21:05", who: "Me", text: "Hi Mike" }, { t: "21:21:09", who: "Mike", text: "The budget moved to March" }],
  tips: [{ t: "21:21:10", kind: "tip", gist: "Ask for the new date", detail: "", phrase: "When in March?" }],
  quality: { call: { minutes: 34, lines: 2 }, local: { tips_shown: 1, help_now: 0 } },
};

beforeEach(() => {
  calls.length = 0;
  forgetRights();
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  localStorage.setItem("pn.lang", "en");
  answers = {
    pn_overview: overview, pn_key_status: true, pn_call_state: null, pn_calls_list: [ROW, OLD],
    pn_speech_model: { model: "m", source: "default", wanted: null }, pn_call_notes: "# Notes\n- Mike sends the plan", pn_call_page: PAGE,
  };
  Object.assign(navigator, { clipboard: { writeText: vi.fn(async () => {}) } });
});
afterEach(cleanup);
// PB-403: This week and Insights are on Calls, On you on Tasks, Transcribe a recording in New of the side menu
const menu = async (name: string) => fireEvent.click(within(await screen.findByRole("navigation", { name: "Main" })).getByRole("button", { name }));
// PB-403: the search is in the header (it opens Calls with the box), no longer on Home
const openSearch = async () => fireEvent.click(await screen.findByTestId("head-search"));
const openNew = async (item: string) => {
  await menu("New call");
  fireEvent.click(await screen.findByRole("menuitem", { name: item }));
};

describe("the shapes of the core's answers", () => {
  it("reads a page, hits and a draft defensively", () => {
    const p = pageOf(PAGE);
    expect(p.lines.length).toBe(2);
    expect(p.quality).toEqual({ minutes: 34, lines: 2, tips: 1, help_now: 0 });
    expect(pageOf(null)).toEqual({ title: "", start: "", lines: [], tips: [], quality: null, cut: false, lists: { decisions: [], risks: [], agenda: [] }, tasks: [], notesShown: null });
    // PB-400: the call's tasks and the notes the page shows (without the lists) come with the page
    const withTasks = pageOf({ lists: { tasks: [{ owner: "Emily", text: "send the plan", due: "Friday", mine: false, t: "10:00:00" }, { text: "" }] }, notes_shown: "# Notes" });
    expect(withTasks.tasks).toEqual([{ owner: "Emily", text: "send the plan", due: "Friday", mine: false, t: "10:00:00" }]);
    expect(withTasks.notesShown).toBe("# Notes");
    expect(pageOf({ lists: { decisions: [{ text: "Ship" }, { text: "" }, 5], risks: "x" } }).lists).toEqual({ decisions: [{ t: "", text: "Ship", by: "" }], risks: [], agenda: [] });
    expect(pageOf({ lines: "x", tips: [{ gist: 5 }] }).tips[0]?.gist).toBe("");
    expect(qualityOf({})).toBeNull();
    expect(hitsOf({ hits: [{ id: "a.md", t: "1" }, { title: "no id" }] }).map((h) => h.id)).toEqual(["a.md"]);
    expect(followupOf({ subject: "", body: "" })).toBeNull();
    expect(followupOf({ subject: "Next steps", body: 3 })).toEqual({ subject: "Next steps", body: "" });
  });

  it("counts the last 7 days with today", () => {
    const rows = [
      { ...ROW, date: "2026-12-18", minutes: 30, tips: 2 },
      { ...ROW, date: "2026-12-12", minutes: 10, tips: null },
      { ...ROW, date: "2026-12-11", minutes: 99, tips: 9 },
      { ...ROW, date: "2026-12-19", minutes: 99, tips: 9 },
      { ...ROW, date: "2026-12-15", minutes: null },
    ] as CallRow[];
    expect(weekStats(rows, new Date(2026, 11, 18, 23, 0))).toEqual({ calls: 3, minutes: 40, tips: 2 + 0 + 3 });
    expect(weekStats([], new Date())).toEqual({ calls: 0, minutes: 0, tips: 0 });
  });

  it("filters transcript lines by every word", () => {
    const ls = pageOf(PAGE).lines;
    expect(filterLines(ls, "  ")).toHaveLength(2);
    expect(filterLines(ls, "MIKE budget")).toEqual([ls[1]]);
    expect(filterLines(ls, "zebra")).toEqual([]);
  });
});

describe("Home and the screens its cards moved to (PB-403)", () => {
  it("shows This week from the recent calls", async () => {
    render(<App />);
    await menu("Calls");
    const week = await screen.findByTestId("week");
    const dd = within(week).getAllByRole("definition").map((d) => d.textContent);
    expect(dd).toEqual(["1", "34", "3"]);
  });

  it("This week opens the Statistics screen, a day of the bars selects its calls and a call opens its page", async () => {
    const STATS = {
      ok: true, range: { start: "2026-12-14", end: "2026-12-21" }, period: { start: "2026-12-14", end: "2026-12-21", kind: "week" },
      this: { calls: 2, minutes: 75, prepared: 1 }, prev: { calls: 1, minutes: 30 }, busiest: { date: "2026-12-15", minutes: 60, calls: 1 },
      bars: [{ date: "2026-12-14", minutes: 0, calls: 0 }, { date: "2026-12-15", minutes: 60, calls: 1 }, { date: "2026-12-16", minutes: 15, calls: 1 }],
      calls: [{ id: ROW.id, title: "Weekly sync with Mike", date: "2026-12-15", time: "10:00", minutes: 60, prepared: true, sales: false }],
      quality: { talk_share: 0.42, no_decision: 1, unanswered: 2, per_call_prepared: 1.5, per_call_unprepared: 0 },
      short: { average: 37.5, longest: { title: "Weekly sync with Mike", minutes: 60 }, sales: 0, sales_known: null },
      ai: { spent: 3.5, cap: 100 },
    };
    answers.pn_stats = STATS;
    render(<App />);
    await menu("Calls");
    fireEvent.click(await screen.findByRole("button", { name: "Insights" }));
    const st = await screen.findByTestId("stats");
    expect(calls.find((x) => x.cmd === "pn_stats")?.args).toMatchObject({ period: "week", day: null, sales: false });
    expect(within(st).getByText("1:15")).toBeTruthy();
    expect(within(st).getByText("+1 vs last week")).toBeTruthy();
    expect(within(st).getByText("42%")).toBeTruthy();
    expect(within(st).getByText("$3.50 of $100")).toBeTruthy();
    fireEvent.click(within(st).getAllByRole("listitem")[1] as HTMLElement);
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_stats").at(-1)?.args).toMatchObject({ day: "2026-12-15" }));
    fireEvent.click(within(st).getByRole("button", { name: "Last 30 days" }));
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_stats").at(-1)?.args).toMatchObject({ period: "30", day: null }));
    fireEvent.click(within(st).getByRole("button", { name: /Weekly sync with Mike/ }));      // its row: the time and the name
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_call_page")).toBe(true));
  });

  it("shows On you and their promises from the register and ticks one done (B14, E4)", async () => {
    const item = { id: "c-1", text: "send the deck", owner: "me", due: "Friday", call: ROW.id, created: "2026-12-20T10:00:00Z", status: "open", proposal: false };
    const theirs = { ...item, id: "c-2", text: "review the plan", owner: "Emily", due: "", proposal: true };
    answers.pn_register = (a: unknown) => {
      const { op } = a as { op: string };
      return op === "done" ? { ok: true, mine: [], theirs: [theirs], done: [{ ...item, status: "done" }] } : { ok: true, mine: [item], theirs: [theirs], done: [] };
    };
    render(<App />);
    await menu("Tasks");
    const card = await screen.findByTestId("on-you");
    expect(card.textContent).toContain("send the deck");
    expect(card.textContent).toContain("due Friday");
    expect(within(screen.getByTestId("on-them")).getByText("Emily:")).toBeTruthy();
    fireEvent.click(within(card).getByLabelText("Mark done: send the deck"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_register" && (c.args as { op: string }).op === "done")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_register" && (c.args as { op: string }).op === "done")?.args).toEqual({ op: "done", id: "c-1" });
    expect(await within(card).findByText("Nothing open from recent calls.")).toBeTruthy();
    fireEvent.click(within(screen.getByTestId("on-them")).getByRole("button", { name: "Open the call" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_page")).toBe(true));
  });

  it("transcribes a link once the Link downloader is installed, and says why one failed (A17)", async () => {
    const url = "https://www.youtube.com/watch?v=abc";
    answers.pn_linkdl = { state: "missing", version: "2026.12.12", sizeMb: 24 };
    answers.pn_linkdl_change = "installed";
    answers.pn_transcribe_start = { stage: "error", error: "getaddrinfo failed", code: "network" };
    render(<App />);
    await openNew("Transcribe a recording");
    const card = await screen.findByTestId("transcribe");
    const field = (await within(card).findByLabelText("Link")) as HTMLInputElement;
    expect(field.disabled).toBe(true);
    fireEvent.click(within(card).getByRole("button", { name: "Install" }));
    await waitFor(() => expect(field.disabled).toBe(false));
    expect(calls.find((x) => x.cmd === "pn_linkdl_change")?.args).toEqual({ remove: false });
    expect(within(card).getByTestId("linkdl").textContent).toContain("Installed, 2026.12.12");
    fireEvent.change(field, { target: { value: "not a link" } });
    expect(within(card).queryByRole("button", { name: "Transcribe" })).toBeNull();
    fireEvent.change(field, { target: { value: url } });
    expect(within(card).getByTestId("tr-src").textContent).toContain("YouTube");
    fireEvent.click(within(card).getByRole("button", { name: "Transcribe" }));
    expect((await within(card).findByRole("alert")).textContent).toContain("The link could not be reached");
    expect(calls.find((x) => x.cmd === "pn_transcribe_start")?.args).toEqual({ path: "", link: url, title: "", langs: ["uk", "en"], speakers: null });
    answers.pn_transcribe_start = { stage: "stopped" };
    fireEvent.click(within(card).getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(within(card).queryByRole("alert")).toBeNull());
    expect((within(card).getByLabelText("Link") as HTMLInputElement).value).toBe(url);
  });

  it("a plan without Transcribe closes a link too: nothing is downloaded (A17 with G3)", async () => {
    let level = "off";
    answers.pn_linkdl = { state: "installed", version: "2026.12.12", sizeMb: 24 };
    answers.pn_transcribe_start = { stage: "stopped" };
    answers.pn_account = () => ({ ok: true, rights: { basis: "live", stale_days: 0, org: "o1", plan: "Solo", trial_days_left: null, locked: [],
      quotas_exhausted: [], all_plans_free: true, plan_id: "solo", can_request_plan: true, levels: { live_tips: "on", transcribe: level },
      ranks: { live_tips: ["off", "on"], transcribe: ["off", "on"] }, required_plan: { transcribe: "team" }, quotas: {}, quota_module: {} } });
    render(<App />);
    await openNew("Transcribe a recording");
    const card = await screen.findByTestId("transcribe");
    const field = (await within(card).findByLabelText("Link")) as HTMLInputElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    fireEvent.change(field, { target: { value: "https://www.youtube.com/watch?v=abc" } });
    fireEvent.click(within(card).getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_analytics" && JSON.stringify(x.args).includes("module_locked"))).toBe(true));
    expect(calls.some((x) => x.cmd === "pn_transcribe_start")).toBe(false);
    level = "on";
    forgetRights();
    fireEvent.click(within(card).getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_transcribe_start")).toBe(true));
  });

  it("transcribes a chosen recording into a call and opens its page (A17)", async () => {
    answers.pn_transcribe_pick = "C:\\Users\\Mike\\Music\\Interview with Emily.m4a";
    answers.pn_transcribe_start = { stage: "done", id: ROW.id, md: "x" };
    render(<App />);
    await openNew("Transcribe a recording");
    const card = await screen.findByTestId("transcribe");
    fireEvent.click(within(card).getByRole("button", { name: /Choose file/ }));
    expect((await within(card).findByTestId("tr-file")).textContent).toBe("Interview with Emily.m4a");
    expect((within(card).getByLabelText("Title") as HTMLInputElement).value).toBe("Interview with Emily");
    fireEvent.click(within(card).getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_transcribe_start")).toBe(true));
    expect(calls.find((x) => x.cmd === "pn_transcribe_start")?.args).toEqual({ path: "C:\\Users\\Mike\\Music\\Interview with Emily.m4a", link: null, title: "Interview with Emily", langs: ["uk", "en"], speakers: null });
    fireEvent.click(await within(card).findByRole("button", { name: "Open the call" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_call_page")).toBe(true));
  });

  it("a plan without search closes Ask too, as on the Mac (G3)", async () => {
    answers.pn_account = { ok: true, rights: { basis: "live", stale_days: 0, org: "o1", plan: "Solo", trial_days_left: null, locked: [],
      quotas_exhausted: [], all_plans_free: true, plan_id: "solo", can_request_plan: true, levels: { live_tips: "on", search: "off" },
      ranks: { live_tips: ["off", "on"], search: ["off", "on"] }, required_plan: {}, quotas: {}, quota_module: {} } };
    answers.pn_calls_ask = { ok: true, found: false };
    render(<App />);
    await openSearch();
    fireEvent.change(await screen.findByRole("searchbox", { name: "Words to find in the calls" }), { target: { value: "who sends the invoice?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_analytics" && JSON.stringify(x.args).includes("module_locked"))).toBe(true));
    expect(calls.some((x) => x.cmd === "pn_calls_ask")).toBe(false);
  });

  it("asks the calls in plain words and opens the call of the answer (C6)", async () => {
    answers.pn_calls_ask = { ok: true, found: true, answer: "Emily sends the invoice on Friday.", quote: "I will send the invoice on Friday",
      id: OLD.id, t: "10:06:29", title: "Old call with Emily", date: "2026-01-02" };
    render(<App />);
    await openSearch();
    fireEvent.change(await screen.findByLabelText("Words to find in the calls"), { target: { value: "who sends the invoice?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    const card = await screen.findByTestId("memory-answer");
    expect(card.textContent).toContain("Emily sends the invoice on Friday.");
    expect(within(card).getByText("I will send the invoice on Friday")).toBeTruthy();
    expect(calls.find((c) => c.cmd === "pn_calls_ask")?.args).toEqual({ q: "who sends the invoice?", lang: "en" });
    fireEvent.click(within(card).getByRole("button", { name: /Old call with Emily, 2026-01-02 10:06:29/ }));
    expect(await screen.findByRole("heading", { name: "Old call with Emily" })).toBeTruthy();
  });

  it("says when the calls do not answer the question (C6)", async () => {
    answers.pn_calls_ask = { ok: true, found: false, answer: "", quote: "", id: "", t: "", title: "", date: "" };
    render(<App />);
    await openSearch();
    fireEvent.change(await screen.findByLabelText("Words to find in the calls"), { target: { value: "the budget" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect((await screen.findByTestId("memory-answer")).textContent).toContain("Nothing about this in the calls of this project.");
  });

  it("searches the calls through the core and opens a hit", async () => {
    answers.pn_calls_search = { ok: true, hits: [{ id: OLD.id, title: "Old call with Emily", date: "2026-01-02", t: "", text: "- Emily sends the invoice" }] };
    render(<App />);
    await openSearch();
    const box = await screen.findByLabelText("Words to find in the calls");
    const go = screen.getByRole("button", { name: "Search" });
    fireEvent.change(box, { target: { value: "in" } });
    expect((go as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(box, { target: { value: "invoice" } });
    fireEvent.click(go);
    const hits = await screen.findByTestId("search-hits");
    expect(hits.textContent).toContain("in the notes");
    expect(calls.find((c) => c.cmd === "pn_calls_search")?.args).toEqual({ q: "invoice" });
    fireEvent.click(within(hits).getByLabelText("Open the call Old call with Emily"));
    expect(await screen.findByRole("heading", { name: "Old call with Emily" })).toBeTruthy();
  });

  it("says when nothing is found, and when the search fails", async () => {
    answers.pn_calls_search = { ok: true, hits: [] };
    render(<App />);
    await openSearch();
    fireEvent.change(await screen.findByLabelText("Words to find in the calls"), { target: { value: "zebra" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect((await screen.findByTestId("search-none")).textContent).toBe("No call has these words.");
    answers.pn_calls_search = new Error("ModuleNotFoundError: livetips_m0.call_history");
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect((await screen.findByTestId("search-error")).textContent).toContain("The search did not finish.");
  });

  it("a build without search says so, no error", async () => {
    render(<App />);
    await openSearch();
    fireEvent.change(await screen.findByLabelText("Words to find in the calls"), { target: { value: "budget" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("Not available in this build")).toBeTruthy();
  });
});

describe("the call page", () => {
  const open = async () => {
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the call Weekly sync with Mike"));
    await screen.findByRole("heading", { name: "Weekly sync with Mike" });
  };
  // PB-400: Tips shown, Open folder, Export, Change project and Delete are in the three dots menu; a choice runs after
  // the menu closed (Menu's setTimeout)
  const more = async (item: string) => {
    fireEvent.click(screen.getByRole("button", { name: "More about this call" }));
    fireEvent.click(screen.getByRole("menuitem", { name: item }));
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  };

  it("owed notes (QA live, 0.36.1): a call without notes offers Make meeting notes in the Mac's words", async () => {
    answers.pn_calls_list = [{ ...ROW, hasNotes: false }, OLD];
    answers.pn_notes_owed = { ok: true, owed: true, tries: 1, last_error: "offline", stopped: false, waits: false };
    await open();
    const box = await screen.findByTestId("make-notes");
    expect(box.textContent).toContain("This call has no notes yet.");
    expect(box.textContent).toContain("The last try did not work: offline");
    expect(screen.queryByTestId("notes-wait")).toBeNull();                       // not a call on the server alone
    fireEvent.click(screen.getByRole("button", { name: "Make meeting notes" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_notes_make", { id: ROW.id }));
  });

  it("owed notes: a call on the server alone says why it stays here and can be sent without notes", async () => {
    answers.pn_calls_list = [{ ...ROW, hasNotes: false }, OLD];
    answers.pn_notes_owed = (a: unknown) => (a as { op: string }).op === "status"
      ? { ok: true, owed: true, tries: 0, last_error: null, stopped: false, waits: true } : { ok: true, cleared: true };
    await open();
    expect((await screen.findByTestId("notes-wait")).textContent).toContain("stays on this PC until its notes are written");
    fireEvent.click(screen.getByRole("button", { name: "Send without notes" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_notes_owed", { id: ROW.id, op: "declined" }));
    expect(await screen.findByText(/goes to the Pacenote server without notes/)).toBeTruthy();
  });

  it("opens on the summary: the numbers and the notes", async () => {
    await open();
    expect((await screen.findByTestId("quality")).textContent).toContain("34 min");
    expect((await screen.findByTestId("notes-body")).textContent).toContain("Mike sends the plan");
    expect(calls.find((c) => c.cmd === "pn_call_page")?.args).toEqual({ id: ROW.id });
  });

  it("edits the decisions row by row through the core, the risks stay (E2)", async () => {
    answers.pn_call_page = { ...PAGE, lists: { decisions: [{ t: "", text: "Ship on Friday", by: "Mike" }], risks: [], decisions_from: "live", risks_from: "none" } };
    answers.pn_call_lists_edit = (a: unknown) => ({ ok: true, lists: { decisions: (a as { items: unknown[] }).items, risks: [] } });
    await open();
    const box = await screen.findByTestId("list-decisions");
    expect(within(screen.getByTestId("list-risks")).getByText(/No risks recorded/)).toBeTruthy();
    const add = within(box).getByLabelText("Decisions: Type and press Return");
    fireEvent.change(add, { target: { value: "Move the demo to May" } });
    fireEvent.keyDown(add, { key: "Enter" });
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_lists_edit")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_call_lists_edit")?.args).toEqual({ id: ROW.id, list: "decisions",
      items: [{ t: "", text: "Ship on Friday", by: "Mike" }, { t: "", text: "Move the demo to May", by: "" }] });
    await waitFor(() => expect(within(screen.getByTestId("list-decisions")).getAllByRole("button", { name: "Remove" }).length).toBe(2));
    fireEvent.click(within(screen.getByTestId("list-decisions")).getAllByRole("button", { name: "Remove" })[0]!);
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_call_lists_edit").length).toBe(2));
    expect((calls.filter((c) => c.cmd === "pn_call_lists_edit")[1]?.args as { items: unknown[] }).items).toEqual([{ t: "", text: "Move the demo to May", by: "" }]);
  });

  it("moves an agenda item through its states and adds one, through the core (E2)", async () => {
    answers.pn_call_page = { ...PAGE, lists: { decisions: [], risks: [], agenda: [{ text: "Budget", state: "todo" }, { text: "Hiring", state: "done" }] } };
    answers.pn_call_lists_edit = (a: unknown) => ({ ok: true, lists: { decisions: [], risks: [], agenda: (a as { items: unknown[] }).items } });
    await open();
    const box = await screen.findByTestId("list-agenda");
    expect(within(box).getByText("1 of 2 discussed")).toBeTruthy();
    fireEvent.click(within(box).getByRole("button", { name: "Budget: not raised" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_lists_edit")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_call_lists_edit")?.args).toEqual({ id: ROW.id, list: "agenda",
      items: [{ text: "Budget", state: "now" }, { text: "Hiring", state: "done" }] });
    const add = within(await screen.findByTestId("list-agenda")).getByLabelText("Agenda: Type and press Return");
    fireEvent.change(add, { target: { value: "Roadmap" } });
    fireEvent.keyDown(add, { key: "Enter" });
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_call_lists_edit").length).toBe(2));
    expect((calls.filter((c) => c.cmd === "pn_call_lists_edit")[1]?.args as { items: unknown[] }).items).toEqual(
      [{ text: "Budget", state: "now" }, { text: "Hiring", state: "done" }, { text: "Roadmap", state: "todo" }]);
  });

  it("shows the call's series, picks a call into it and opens another call of it (D13)", async () => {
    const row = (id: string, title: string, date: string) => ({ id, title, date, time: "10:00" });
    const base = { ok: true, id: "", name: "Weekly sync", manual: false, project: "Pacenote",
      members: [row(ROW.id, "Weekly sync", "2026-12-08"), row("2026-12-01-1000-weekly-sync.app.md", "Weekly sync", "2026-12-01")],
      suggested: [], earlier: [row(OLD.id, "Old call with Emily", "2026-01-02")] };
    answers.pn_series = (a: unknown) => {
      const x = a as { op: string; call?: string };
      if (x.op === "add") return { ...base, id: "s-1", manual: true, members: [...base.members, row(x.call!, "Old call with Emily", "2026-01-02")], earlier: [] };
      return base;
    };
    await open();
    const box = await screen.findByTestId("series");
    expect(within(box).getByRole("heading").textContent).toBe("Series: 2 calls");
    fireEvent.click(within(box).getByRole("button", { name: "Series" }));
    const picker = await screen.findByTestId("series-picker");
    fireEvent.click(within(picker).getByRole("button", { name: "Add: Old call with Emily, 2026-01-02 10:00" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_series" && (c.args as { op: string }).op === "add")?.args)
      .toEqual({ op: "add", id: ROW.id, call: OLD.id }));
    expect((await screen.findByRole("heading", { name: "Series: Weekly sync" }))).toBeTruthy();
    fireEvent.click(within(screen.getByTestId("series-picker")).getByRole("button", { name: "Done" }));
    fireEvent.click(within(screen.getByTestId("series")).getByRole("button", { name: "Old call with Emily, 2026-01-02 10:00" }));
    expect(await screen.findByRole("heading", { name: "Old call with Emily" })).toBeTruthy();
  });

  it("opens the page of the series from the call page's side column, and Back leads to the call (PB-450 on PB-400's page)", async () => {
    const row = (id: string, title: string, date: string) => ({ id, title, date, time: "10:00" });
    answers.pn_series = (a: unknown) => (a as { op: string }).op === "page"
      ? { ok: true, id: "s-1", name: "Weekly sync", project: "Pacenote", titles: ["weeklysync"],
        calls: [{ id: ROW.id, title: "Weekly sync", date: "2026-12-08", time: "10:00", minutes: 30, decisions: [] }], left: [], changed: [], force: [] }
      : { ok: true, id: "", name: "Weekly sync", manual: false, project: "Pacenote", members: [row(ROW.id, "Weekly sync", "2026-12-08")], suggested: [], earlier: [] };
    await open();
    const side = await screen.findByTestId("call-side");
    fireEvent.click(await within(side).findByTestId("series-open"));
    const page = await screen.findByTestId("series-page");
    expect(within(page).getByRole("heading", { level: 1 }).textContent).toBe("Weekly sync");
    expect(calls.find((c) => c.cmd === "pn_series" && (c.args as { op: string }).op === "page")?.args).toEqual({ op: "page", id: ROW.id });
    fireEvent.click(within(page).getByRole("button", { name: /^Back/ }));
    expect(await screen.findByTestId("call-side")).toBeTruthy();
    expect(screen.queryByTestId("series-page")).toBeNull();
  });

  it("analyzes the call against a standard on a click and shows the run (C13)", async () => {
    const presets = [{ key: "regular", name: "Regular", needs_method: false }, { key: "sales", name: "Sales", needs_method: true }, { key: "project", name: "Project", needs_method: false }];
    const run = { id: "r1", at: "2026-12-20T12:00:00Z", preset: "regular", preset_name: "Regular", for_me_only: false, state: "scored", score: 64,
      summary: "A short sync.", went_well: ["Clear goal at the start"], next_time: ["Tasks with an owner"],
      criteria: [{ criterion: "goal", name: "Clear goal at the start", level: 2, explanation: "The goal was said first.", evidence: [{ quote: "Our goal today", t: "10:00:00" }], better: "" },
        { criterion: "tasks", name: "Tasks with an owner", level: 0, explanation: "No owner.", evidence: [], better: "Who sends it by Friday?" }] };
    answers.pn_call_analysis = (a: unknown) => (a as { op: string }).op === "run"
      ? { ok: true, runs: [run], presets, default: "regular", too_short: false, unreadable: false, code: "ok" }
      : { ok: true, runs: [], presets, default: "regular", too_short: false, unreadable: false };
    await open();
    const box = await screen.findByTestId("analysis");
    expect(within(box).getByRole("option", { name: "Sales" })).toBeTruthy(); // C13: Sales takes the call's method now
    fireEvent.click(within(box).getByRole("button", { name: "Analyse with..." }));
    const r = await within(box).findByTestId("analysis-run");
    expect(calls.find((c) => c.cmd === "pn_call_analysis" && (c.args as { op: string }).op === "run")?.args).toEqual({ id: ROW.id, op: "run", preset: null });
    expect(r.textContent).toContain("64% of the standard");
    expect(r.textContent).toContain("You could say: Who sends it by Friday?");
    expect(within(box).getByRole("button", { name: "Analyse again with..." })).toBeTruthy();
  });

  it("says why a run was not written (C13)", async () => {
    answers.pn_call_analysis = { ok: true, runs: [], presets: [], default: "regular", too_short: false, unreadable: false, code: "route_failed", why: "overloaded" };
    await open();
    expect((await screen.findByTestId("analysis-outcome")).textContent).toBe("The analysis did not finish. Your AI said: overloaded.");
  });

  it("a call without notes says so and offers to write them (the Mac's CallPage.noNotes), no error and no read", async () => {
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the call Old call with Emily"));
    expect(await screen.findByText("This call has no notes yet. Pacenote can write its full notes and the meeting notes from the transcript.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Make meeting notes" })).toBeTruthy();
    expect(screen.queryByTestId("notes-error")).toBeNull();
    expect(calls.some((c) => c.cmd === "pn_call_notes")).toBe(false);
  });

  it("W15 (A14): names, sides, merges and Said by go to the core by the call's id, and the lines follow", async () => {
    const view = (name: string | null) => ({ ok: true, editable: true, voices: true, editedAt: null,
      speakers: [{ id: "S1", name, display: name ?? "Speaker 1", seconds: 120, side: null, remember: true, lines: 1, suggestions: ["Mike"] },
                 { id: "S2", name: "Emily", display: "Emily", seconds: 30, side: "client", remember: false, lines: 1, suggestions: [] }],
      lines: [{ t: "10:00:05", who: name ?? "Speaker 1", sid: "S1", me: false, text: "We need the budget" },
              { t: "10:00:09", who: "Me", sid: null, me: true, text: "Sure" }] });
    answers.pn_call_speakers = (a: unknown) => ((a as { op: string }).op === "view" ? view(null) : view("Mike"));
    await open();
    fireEvent.click(screen.getByRole("tab", { name: "Transcript" }));
    expect((await screen.findAllByTestId("speaker")).map((x) => x.getAttribute("data-sid"))).toEqual(["S1", "S2"]);
    expect(screen.getByTestId("transcript").textContent).toContain("Speaker 1");
    // The rows' mount effects (SpeakerRow takes the saved name) may still be pending when findAll returns: let them
    // land first, or they reset the typed name, Rename stays disabled and the click is lost (a flake on a loaded gate)
    await act(async () => {});
    fireEvent.change(screen.getByLabelText("Name: Speaker 1"), { target: { value: "Mike " } });
    expect((screen.getAllByRole("button", { name: "Rename" })[0] as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Rename" })[0]!);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_speakers", { id: expect.any(String), op: "edit", step: { rename: "S1=Mike" } }));
    await waitFor(() => expect(screen.getByTestId("transcript").textContent).toContain("Mike"), { timeout: 5_000 });
    fireEvent.change(screen.getByLabelText("Side: Mike"), { target: { value: "team" } });
    expect(invoke).toHaveBeenCalledWith("pn_call_speakers", { id: expect.any(String), op: "edit", step: { side: "S1=team" } });
    await waitFor(() => expect(screen.getByLabelText("Same person as… Emily")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Same person as… Emily"), { target: { value: "S1" } });
    expect(invoke).toHaveBeenCalledWith("pn_call_speakers", { id: expect.any(String), op: "edit", step: { merge: "S2=S1" } });
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Said by…" })).toHaveLength(1));    // the PM's own line has none
    fireEvent.click(screen.getByRole("button", { name: "Said by…" }));
    fireEvent.change(screen.getByLabelText("Who said this? 10:00:05"), { target: { value: "Emily" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(invoke).toHaveBeenCalledWith("pn_call_speakers", { id: expect.any(String), op: "edit", step: { line: "10:00:05=Emily" } });
    answers.pn_call_speakers = new Error("A call is running: change the speakers after the call");
    fireEvent.click(screen.getAllByRole("checkbox", { name: "Remember this voice" })[0]!);
    expect((await screen.findByRole("alert")).textContent).toContain("Could not change the speakers: A call is running");
  });

  it("shows the transcript with a filter and the tips shown", async () => {
    await open();
    fireEvent.click(screen.getByRole("tab", { name: "Transcript" }));
    const tr = await screen.findByTestId("transcript");
    expect(tr.querySelectorAll("li")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Find in the transcript"), { target: { value: "budget" } });
    expect(screen.getByTestId("transcript").querySelectorAll("li")).toHaveLength(1);
    expect(screen.getByText("1 of 2 lines")).toBeTruthy();
    await more("Tips shown (1)");
    expect(screen.getByRole("tab", { name: "Tips (1)", selected: true })).toBeTruthy();
    const tips = await screen.findByTestId("tips");
    expect(tips.textContent).toContain("Ask for the new date");
    expect(tips.textContent).toContain("Say: When in March?");
  });

  it("opens this call's folder by its id", async () => {
    answers.pn_open_call = null;
    await open();
    await more("Open folder");
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_open_call")?.args).toEqual({ what: "folder", id: ROW.id }));
  });

  it("G8 (M2): a call kept on the server alone brings its text back first, then opens; offline it opens nothing", async () => {
    answers.pn_calls_list = [{ ...ROW, onServer: true }, OLD];
    let ok = true;
    answers.pn_m2_open = () => (ok ? { ok: true, down: false } : { ok: false, down: true });
    await open();
    expect((await screen.findByTestId("notes-body")).textContent).toContain("Mike sends the plan");
    const order = calls.map((c) => c.cmd).filter((c) => c === "pn_m2_open" || c === "pn_call_page");
    expect(order[0]).toBe("pn_m2_open");
    expect(calls.find((c) => c.cmd === "pn_m2_open")?.args).toEqual({ id: ROW.id });
    // read only there: the lists show without edits, no Delete, Change project or rewrite
    expect(screen.getByTestId("m2-readonly").textContent).toContain("read it here");
    // QA live (0.36.1): Delete is hidden here, so the note names the way to delete it
    expect(screen.getByTestId("m2-readonly").textContent).toContain("Pacenote server and a copy on this PC");
    expect(await screen.findByTestId("lists-readonly")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "More about this call" }));
    expect(screen.getByRole("menuitem", { name: "Export..." })).toBeTruthy();
    expect(screen.queryByRole("menuitem", { name: "Delete call..." })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Change project…" })).toBeNull();
    expect(screen.queryByText("Delete call...")).toBeNull();
    expect(calls.some((c) => c.cmd === "pn_call_sync")).toBe(false);
    cleanup();
    calls.length = 0;
    ok = false;
    await open();
    expect((await screen.findByTestId("m2-down")).textContent).toBe("Pacenote server unreachable");
    expect(calls.some((c) => c.cmd === "pn_call_page" || c.cmd === "pn_call_notes")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await screen.findByLabelText("Open the call Weekly sync with Mike");
  });

  it("a call on this PC opens without the server", async () => {
    await open();
    await screen.findByTestId("notes-body");
    expect(calls.some((c) => c.cmd === "pn_m2_open")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "More about this call" }));
    expect(screen.getByRole("menuitem", { name: "Delete call..." }).className).toContain("danger");
    expect(screen.queryByTestId("m2-readonly")).toBeNull();
  });

  it("a call page the core cannot read gets a plain lead", async () => {
    answers.pn_call_page = new Error("transcript_missing");
    await open();
    fireEvent.click(screen.getByRole("tab", { name: "Transcript" }));
    expect((await screen.findByTestId("callpage-error")).textContent).toContain("Could not open the call.");
  });

  it("writes a follow-up draft to edit, copy and open in mail; nothing is sent", async () => {
    answers.pn_call_followup = { ok: true, subject: "Next steps", body: "Hi Mike,\nthe plan by Friday." };
    answers.pn_open_mail = false;
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Follow-up" }));
    fireEvent.click(screen.getByText("Write a follow-up email"));
    const box = await screen.findByTestId("followup");
    const subject = within(box).getByLabelText("Subject") as HTMLInputElement;
    expect(subject.value).toBe("Next steps");
    fireEvent.change(subject, { target: { value: "Next steps for March" } });
    fireEvent.click(within(box).getByText("Copy"));
    await screen.findByText("Copied.");
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("Next steps for March\n\nHi Mike,\nthe plan by Friday.");
    fireEvent.click(within(box).getByText("Open in mail"));
    await screen.findByText(/paste the text/);
    expect(calls.find((c) => c.cmd === "pn_open_mail")?.args).toEqual({ subject: "Next steps for March", body: "Hi Mike,\nthe plan by Friday." });
    expect(calls.find((c) => c.cmd === "pn_call_followup")?.args).toEqual({ id: ROW.id });
  });

  it("W15 (C5): the draft says how many recurring corrections it used; Copy and a revision log the hand edits", async () => {
    answers.pn_call_followup = { ok: true, subject: "Next steps", body: "Hi Mike,\nPricing is attached.", lessons: 2 };
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Follow-up" }));
    fireEvent.click(screen.getByText("Write a follow-up email"));
    expect((await screen.findByTestId("followup-lessons")).textContent).toBe("Uses 2 of your recurring corrections");
    const box = screen.getByTestId("followup");
    fireEvent.click(within(box).getByText("Copy"));      // no change by hand: nothing to log
    await screen.findByText("Copied.");
    expect(calls.filter((c) => c.cmd === "pn_call_followup")).toHaveLength(1);
    fireEvent.change(within(box).getByLabelText("Text"), { target: { value: "Hi Mike," } });
    fireEvent.click(within(box).getByText("Copy"));
    const written = { subject: "Next steps", body: "Hi Mike,\nPricing is attached." };
    await waitFor(() => expect(calls.map((c) => c.args)).toContainEqual({ id: ROW.id, op: "edits", draft: { subject: "Next steps", body: "Hi Mike," }, written }));
  });

  it("the follow-up works without a key (Claude Code stands in, W15), and a failed draft gets a plain lead", async () => {
    answers.pn_key_status = false;
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Follow-up" }));
    expect(screen.getByText("A follow-up email needs a Claude API key or Claude Code (Settings).")).toBeTruthy();
    cleanup();
    answers.pn_ai_way = { key: false, claudeCode: true, route: "code" };   // win-qa-live: no key, Claude Code on PATH
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Follow-up" }));
    expect(await screen.findByText("Write a follow-up email")).toBeTruthy();
    expect(screen.queryByText("A follow-up email needs a Claude API key or Claude Code (Settings).")).toBeNull();
    cleanup();
    delete answers.pn_ai_way;
    answers.pn_key_status = true;
    answers.pn_call_followup = new Error("claude: 401 invalid x-api-key");
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Follow-up" }));
    fireEvent.click(screen.getByText("Write a follow-up email"));
    expect((await screen.findByTestId("followup-error")).textContent).toContain("Could not write the follow-up email.");
  });

  it("W15: a pacenote://call link the app started with opens that call's page", async () => {
    let given = false;
    answers.pn_take_link = () => (given ? null : ((given = true), { kind: "call", id: ROW.id }));
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Weekly sync with Mike" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Summary" })).toBeTruthy();
  });

  it("W15: a pacenote://start link fills the title on Home and never starts a call", async () => {
    answers.pn_take_link = { kind: "start", title: "Pricing review" };
    render(<App />);
    expect(await screen.findByDisplayValue("Pricing review")).toBeTruthy();
    expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(false);
  });

  it("W15 (C11): after Delete call, Home's recent calls no longer list the call", async () => {
    answers.pn_call_delete = { key: "k", files: ["a"], folder: "", bytes: 1000, state: "deleted" };
    await open();
    await more("Delete call...");
    await screen.findByText(/1 files of this call|1 file/);
    answers.pn_calls_list = [];
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" }));
    await screen.findByRole("heading", { name: "Start a call" });           // back on Home
    await waitFor(() => expect(screen.queryByLabelText("Open the call Weekly sync with Mike")).toBeNull());
  });

  it("W15: Delete call says what goes and sends the call's id only", async () => {
    answers.pn_call_delete = { key: "k", files: ["a", "b"], folder: "f", bytes: 1_400_000, state: "deleted" };
    await open();
    await more("Delete call...");
    expect(await screen.findByText(/2 files of this call \(1.4 MB\)/)).toBeTruthy();
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" }));
  });

  it("G8 (SX3Delete): in a project kept on the Pacenote server, Export first is the default and deletes nothing", async () => {
    answers.pn_call_delete = { key: "k", files: ["a"], folder: "", bytes: 1000, mode: "server", state: "deleted" };
    await open();
    await more("Delete call...");
    expect(await screen.findByText("Choose what to do. Nothing is deleted until you choose.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    const first = screen.getByRole("button", { name: "Export first (recommended)" });
    expect(document.activeElement).toBe(first);
    fireEvent.click(first);
    expect(emitted).toHaveBeenCalledWith("pn://goto", "settings:storage.where");
    expect(invoke).not.toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" });
    await more("Delete call...");
    fireEvent.click(await screen.findByRole("button", { name: "Delete everywhere" }));
    // G8 (M2, sweep): a call still here in a project on the server alone takes the server's delete, never the plain one
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "copy_delete" }));
    expect(invoke).not.toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" });
  });

  it("W15 (C11): a call on the Pacenote server loses its copy first, and a refused server step deletes nothing", async () => {
    answers.pn_call_delete = { key: "k", files: ["a"], folder: "", bytes: 1000, state: "deleted" };
    answers.pn_call_sync = { status: { kind: "synced", at: 1 } };
    await open();
    await more("Delete call...");
    const box = (await screen.findByTestId("delete-server")).querySelector("input")!;
    expect(box.checked).toBe(true);
    answers.pn_call_sync = { ok: false, error: "signed_out" };
    fireEvent.click(screen.getByText("Delete"));
    expect(await screen.findByText(/was not deleted \(signed_out\), so nothing was deleted/)).toBeTruthy();
    expect(invoke).not.toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" });
    answers.pn_call_sync = { ok: true, status: { kind: "removed" } };
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" }));
    expect(invoke).toHaveBeenCalledWith("pn_call_sync", { id: expect.any(String), op: "remove" });
    expect(serverCopy("waiting")).toBe(false);
  });

  it("G8 (M3): Delete everywhere in a copy on this PC runs the copy's delete, and a refusal says why and keeps the call", async () => {
    let copy: unknown = { ok: false, error: "offline" };
    answers.pn_call_delete = (a: unknown) => (a as { op: string }).op === "copy_delete" ? copy
      : { key: "k", files: ["a"], folder: "", bytes: 1000, mode: "server_copy", state: "deleted" };
    await open();
    await more("Delete call...");
    fireEvent.click(await screen.findByRole("button", { name: "Delete everywhere" }));
    expect(await screen.findByText(/nothing was deleted on this PC \(no connection to the Pacenote server\)/)).toBeTruthy();
    expect(invoke).not.toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" });
    copy = { ok: false, stage: "files", error: "cannot move to the Recycle Bin", objects: 3 };
    fireEvent.click(screen.getByRole("button", { name: "Delete everywhere" }));
    expect(await screen.findByText(/deleted on the Pacenote server, but some of its files on this PC .*\(cannot move to the Recycle Bin\)/)).toBeTruthy();
    copy = { ok: true, state: "deleted", objects: 3 };
    answers.pn_calls_list = [];
    fireEvent.click(screen.getByRole("button", { name: "Delete everywhere" }));
    await screen.findByRole("heading", { name: "Start a call" });
    expect(invoke).not.toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" });
  });

  it("G8 (M2): the refusal for a call whose files left this PC names the way to delete it", async () => {
    answers.pn_call_delete = () => { throw "This call is kept on the Pacenote server: to delete or move it on Windows, first keep the project on Pacenote server and a copy on this PC, then choose Delete everywhere"; };
    await open();
    await more("Delete call...");
    expect(await screen.findByText(/To delete it, choose Pacenote server and a copy on this PC under Where this project is kept/)).toBeTruthy();
  });

  it("W15 (C11): the call's own Notion page goes to Notion's trash before the files, and a refusal deletes nothing", async () => {
    let notionAnswer: unknown = "no_access";
    answers.pn_call_delete = (a: unknown) => {
      const op = (a as { op: string }).op;
      if (op === "notion_plan") return { ok: true, exists: true, kind: "own_page", url: "https://www.notion.so/x" };
      if (op === "notion") { if (typeof notionAnswer === "string") throw notionAnswer; return notionAnswer; }
      return { key: "k", files: ["a"], folder: "", bytes: 1000, state: "deleted" };
    };
    await open();
    await more("Delete call...");
    const box = (await screen.findByTestId("delete-notion")).querySelector("input")!;
    expect(box.checked).toBe(true);
    fireEvent.click(screen.getByText("Delete"));
    expect(await screen.findByText(/The Notion page was not deleted/)).toBeTruthy();
    expect(invoke).not.toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" });
    notionAnswer = { ok: true, state: "deleted" };
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "delete" }));
    expect(invoke).toHaveBeenCalledWith("pn_call_delete", { id: expect.any(String), op: "notion" });
    expect(notionDeletes({ exists: true, kind: "unconfirmed", url: "u" })).toBe(false);
    expect(notionDeletes({ exists: true, kind: "section", url: "u" })).toBe(true);
  });

  it("W15 (C11 extras): the decision and risk pages made from the call are kept unless ticked, then go before the page", async () => {
    const order: string[] = [];
    const extras: NotionExtra[] = [
      { type: "decisions", id: "4".repeat(32), name: "use plan b", url: "", ok: true },
      { type: "risks", id: "", name: "a damaged one", url: "", ok: false },
    ];
    answers.pn_call_delete = (a: unknown) => {
      const op = (a as { op: string }).op;
      order.push(op);
      if (op === "notion_plan") return { ok: true, exists: false, kind: null, url: null, extras };
      if (op === "notion_extras") return { ok: true, state: "deleted" };
      return { key: "k", files: ["a"], folder: "", bytes: 1000, state: "deleted" };
    };
    await open();
    await more("Delete call...");
    const block = await screen.findByTestId("delete-extras");
    expect(block.textContent).toContain("Made from this call");
    expect(block.textContent).toContain("use plan b, a damaged one");
    expect(block.textContent).toContain("These stay in Notion.");
    expect(screen.queryByTestId("delete-notion")).toBeNull();          // no page of the call itself
    const box = block.querySelector("input")!;
    expect(box.checked).toBe(false);                                     // default keep (D2)
    fireEvent.click(box);
    await screen.findByText(/1 files of this call|1 file/);
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(order).toContain("delete"));
    expect(order.filter((o) => !["select", "notion_plan", "hubspot_plan"].includes(o))).toEqual(["notion_extras", "delete"]);
    expect(extraNames((k, v) => (k === "call.delete.extras.more" ? `and ${v?.n} more` : k),
      Array.from({ length: 7 }, (_, i): NotionExtra => ({ ...extras[0]!, name: `d${i}` })))).toBe("d0, d1, d2, d3, d4 and 2 more");
  });

  it("W15 (C11 HubSpot): the Call goes (ticked), the notes and tasks only when ticked, both before Notion and the files", async () => {
    const order: string[] = [];
    let callAnswer: unknown = "HubSpot did not accept the key (401). Check the service key.";
    answers.pn_call_delete = (a: unknown) => {
      const op = (a as { op: string }).op;
      order.push(op);
      if (op === "hubspot_plan") return { ok: true, connected: true, linked: true, call: true, portal: "4242", extras: [
        { type: "tasks", id: "12", name: "Send the plan", url: "", ok: true, why: null },
        { type: "notes", id: "16", name: "", url: "", ok: false, why: "by_hand" },
      ] };
      if (op === "notion_plan") return { ok: true, exists: true, kind: "own_page", url: "https://www.notion.so/x", extras: [] };
      if (op === "hubspot") { if (typeof callAnswer === "string") throw callAnswer; return callAnswer; }
      if (op === "hubspot_extras" || op === "notion") return { ok: true, state: "deleted" };
      return { key: "k", files: ["a"], folder: "", bytes: 1000, state: "deleted" };
    };
    await open();
    await more("Delete call...");
    const call = (await screen.findByTestId("delete-hubspot")).querySelector("input")!;
    expect(call.checked).toBe(true);
    const block = screen.getByTestId("delete-hubspot-extras");
    expect(block.textContent).toContain("Send the plan, Note");
    expect(block.textContent).toContain("Delete it by hand in HubSpot");
    expect(block.textContent).toContain("These stay in HubSpot.");
    await screen.findByText(/1 files of this call|1 file/);
    fireEvent.click(screen.getByText("Delete"));
    expect(await screen.findByText(/The HubSpot step was not done/)).toBeTruthy();
    expect(order).not.toContain("delete");
    expect(order).not.toContain("hubspot_extras");                 // default keep
    order.length = 0;
    callAnswer = { ok: true, state: "deleted" };
    fireEvent.click(block.querySelector("input")!);
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(order).toContain("delete"));
    expect(order).toEqual(["hubspot_extras", "hubspot", "notion", "delete"]);
  });

  it("W15: Change project moves the call to the project picked, by its slug, and goes back", async () => {
    answers.pn_projects = { projects: [
      { slug: "acme", name: "Acme", root: "C:/p/acme", missing: false, language: "", about: "" },
      { slug: "globex", name: "Globex", root: "C:/p/globex", missing: false, language: "", about: "" },
      { slug: "gone", name: "Gone", root: "C:/p/gone", missing: true, language: "", about: "" },
    ], current: "acme" };
    answers.pn_call_move = { ok: true, project: "Globex", moved: 4 };
    await open();
    await more("Change project\u2026");
    const to = (await screen.findByTestId("move-to")) as HTMLSelectElement;
    expect([...to.options].map((o) => o.value)).toEqual(["globex"]);
    fireEvent.click(screen.getByText("Change"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_move", { id: expect.any(String), slug: "globex", title: expect.any(String) }));
    await waitFor(() => expect(screen.queryByTestId("move")).toBeNull());
  });

  it("W15: a refused move says why and keeps the call", async () => {
    answers.pn_projects = { projects: [{ slug: "globex", name: "Globex", root: "C:/p/globex", missing: false, language: "", about: "" }], current: "" };
    answers.pn_call_move = { ok: false, code: "collision", error: "already in the new project: a.md" };
    await open();
    await more("Change project\u2026");
    fireEvent.click(await screen.findByText("Change"));
    expect((await screen.findByTestId("move-error")).textContent).toBe("The call was not moved: already in the new project: a.md. Nothing changed.");
  });

  it("PB-400: Back is at the top left, the tabs are Summary, Tasks and Transcript, Delete is red in the three dots", async () => {
    await open();
    await screen.findByTestId("quality");             // the page is read: the menu names the tips with their number
    const main = screen.getByRole("main");
    const back = screen.getByRole("button", { name: "Back" });
    expect(back.closest(".pagebar")).toBeTruthy();
    // Back comes before the title and everything else of the page
    expect(main.querySelector("button")).toBe(back);
    expect(back.compareDocumentPosition(screen.getByRole("heading", { name: "Weekly sync with Mike" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByRole("tab").map((x) => x.textContent)).toEqual(["Summary", "Tasks", "Transcript"]);
    // no button of its own for the actions the Mac keeps behind "..."
    for (const gone of ["Delete call...", "Open folder", "Export...", "Change project…"]) expect(screen.queryByRole("button", { name: gone })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More about this call" }));
    const items = screen.getAllByRole("menuitem");
    expect(items.map((x) => x.textContent)).toEqual(["Tips shown (1)", "Open folder", "Export...", "Change project…", "Delete call..."]);
    expect(items[items.length - 1]!.className).toContain("danger");
    fireEvent.click(back);
    await screen.findByLabelText("Open the call Weekly sync with Mike");
  });

  it("PB-400: the summary is the main column's first part; recording, analysis and the rest stand in the side column", async () => {
    answers.pn_call_analysis = { ok: true, runs: [], presets: [], default: "regular", too_short: false, unreadable: false };
    await open();
    const notes = await screen.findByTestId("notes-body");
    const mainCol = screen.getByTestId("call-main");
    const side = screen.getByTestId("call-side");
    expect(mainCol.closest(".col-main")).toBeTruthy();
    expect(side.closest("aside.col-side")).toBeTruthy();
    expect(mainCol.contains(notes)).toBe(true);
    expect(side.contains(notes)).toBe(false);
    expect(side.contains(await screen.findByTestId("analysis"))).toBe(true);
    // the quality line and the notes lead the main column, before the lists
    await waitFor(() => expect(mainCol.firstElementChild?.getAttribute("data-testid")).toBe("quality"));
    // the side stays while another tab is open (the server row feeds the phone preparation and the sharing)
    fireEvent.click(screen.getByRole("tab", { name: "Transcript" }));
    expect(screen.getByTestId("call-side").contains(screen.getByTestId("analysis"))).toBe(true);
  });

  it("PB-400: decisions and risks show once, in the lists edited in place; Copy keeps the full notes", async () => {
    answers.pn_call_notes = "# Notes\n## Summary\nThe budget moved.\n## Decisions\n- Ship the beta in March\n## Risks\n- The vendor may be late";
    answers.pn_call_page = { ...PAGE, notes_shown: "# Notes\n## Summary\nThe budget moved.",
      lists: { decisions: [{ t: "", text: "Ship the beta in March", by: "" }], risks: [{ t: "", text: "The vendor may be late" }], agenda: [] } };
    answers.pn_call_lists_edit = { ok: true, lists: { decisions: [{ t: "", text: "Ship the beta in April", by: "" }], risks: [{ t: "", text: "The vendor may be late" }], agenda: [] } };
    await open();
    const notes = await screen.findByTestId("notes-body");
    await waitFor(() => expect(screen.getByTestId("notes-body").textContent).not.toContain("Ship the beta"));
    expect(notes.textContent).toContain("The budget moved.");
    expect(notes.textContent).not.toContain("vendor");
    expect(screen.getAllByDisplayValue("Ship the beta in March")).toHaveLength(1);
    expect(screen.getAllByDisplayValue("The vendor may be late")).toHaveLength(1);
    expect(screen.getByRole("main").textContent?.split("Ship the beta in March").length).toBe(1);   // only in the field
    const field = screen.getByDisplayValue("Ship the beta in March");
    fireEvent.change(field, { target: { value: "Ship the beta in April" } });
    fireEvent.blur(field);
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_call_lists_edit")?.args).toEqual({ id: ROW.id, list: "decisions", items: [{ t: "", text: "Ship the beta in April", by: "" }] }));
    fireEvent.click(within(screen.getByTestId("notes-actions")).getByText("Copy"));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith(answers.pn_call_notes));
  });

  it("PB-400: the Tasks tab lists the call's tasks with who and when", async () => {
    answers.pn_call_page = { ...PAGE, lists: { decisions: [], risks: [], agenda: [],
      tasks: [{ owner: "Emily", text: "send the plan", due: "Friday", mine: false, t: "" }, { owner: "", text: "book the room", due: "", mine: true, t: "" }] } };
    await open();
    fireEvent.click(screen.getByRole("tab", { name: "Tasks" }));
    const box = await screen.findByTestId("call-tasks");
    expect([...box.querySelectorAll("li")].map((x) => x.textContent)).toEqual(["Emily: send the plan (due Friday)", "You: book the room"]);
    cleanup();
    answers.pn_call_page = PAGE;
    await open();
    fireEvent.click(screen.getByRole("tab", { name: "Tasks" }));
    expect((await screen.findByTestId("call-tasks-none")).textContent).toBe("Nothing here.");
  });

  it("speaks Ukrainian", async () => {
    localStorage.setItem("pn.lang", "uk");
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Відкрити дзвінок Weekly sync with Mike"));
    expect(await screen.findByRole("tab", { name: "Розшифровка" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Задачі" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Лист після дзвінка" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Більше про цей дзвінок" })).toBeTruthy();
  });
});
