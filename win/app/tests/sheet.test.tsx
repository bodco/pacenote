// @vitest-environment jsdom
// W13 (parity D5, D6, D12, B15, D2): the Meeting Sheet in Start call, projects, live preparation and the meeting lock.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (a instanceof Error) throw a.message;
  if (typeof a === "function") return (a as (x: unknown) => unknown)(args);
  return a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => {
    handlers[name] = h;
    return () => {};
  },
}));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { fromResult, setPrepared } from "../src/prep";
import { setProjects } from "../src/sheet";
import { ageText, checklist, dayOfBase, parseSources, readinessText, shownBlocks } from "../src/sheet";
import { translator } from "../src/i18n";
import en from "../src/i18n/sheet.en.json";
import uk from "../src/i18n/sheet.uk.json";
import baseEn from "../src/i18n/en.json";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const BASE = "C:\\Users\\Mike\\work\\Acme\\live\\2026-12-18-acme-sync\\prep-2026-12-18-0905-acme-sync";
const SHEET = BASE + ".sheet.json";
const PROJECTS = { projects: [
  { slug: "acme", name: "Acme", root: "C:\\Users\\Mike\\work\\Acme", missing: false, language: "en", about: "" },
  { slug: "globex", name: "Globex", root: "C:\\Users\\Mike\\work\\Globex", missing: true, language: "en", about: "" },
], current: "acme" };
const VIEW = {
  sheet: { title: "Acme sync", blocks: [
    { id: "b1", type: "goal", title: "Goal", visible: true, order: 0, facts: [{ id: "f1", text: "Agree the release date", status: "found", origin: "ai" }] },
    { id: "b2", type: "risks", title: "Risks", visible: true, order: 1, facts: [{ id: "f2", text: "Budget is 10k", status: "conflict", origin: "ai", conflict_with: ["f3"] }] },
    { id: "b3", type: "team", title: "Team", visible: false, order: 2, facts: [] },
  ], readiness: { state: "almost", gaps: [{ id: "g1", text: "Who signs off?", severity: "major" }] } },
  versions: [1, 2],
  brief: "# Brief\n\n- [ ] Ask about the date\n- [x] Send the deck",
};

beforeEach(() => {
  calls.length = 0;
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  setPrepared(null);
  setProjects(null);
  answers = {
    pn_overview: overview, pn_key_status: true, pn_call_state: null, pn_calls_list: [],
    pn_speech_model: { model: "m", source: "default", wanted: null },
    pn_projects: (a: unknown) => {
      const { cmd } = a as { cmd: string };
      if (cmd === "default") return { root: "C:\\Users\\Mike\\work", created: false, error: null };
      if (cmd === "create") return { ...PROJECTS, created: "acme" };
      return PROJECTS;
    },
    pn_sheet: (a: unknown) => {
      const { cmd } = a as { cmd: string };
      if (cmd === "find") return { found: false };
      if (cmd === "view") return VIEW;
      if (cmd === "edit") return { changed: true, sheet: VIEW.sheet };
      if (cmd === "presets") return { presets: [{ id: "client_sync", name: "Client sync", blocks: ["goal", "risks"] }], blocks: { goal: { title: "Goal" }, risks: { title: "Risks" } }, default: "client_sync" };
      if (cmd === "draft") return { state: "too_much", total_tokens: 250000, window: 180000 };
      return {};
    },
    pn_brief: (a: unknown) => {
      const { cmd } = a as { cmd: string };
      if (cmd === "check") return { prepared_at: "2026-12-18T09:05:00", age: { n: 2, unit: "h" }, changes: 3, files: ["a.md"], stale: true };
      return { saved: true };
    },
  };
});
afterEach(cleanup);
// PB-403: Plan a call opens the call form with the preparation under it (the day has no call in these tests)
const openPlan = async () => fireEvent.click(await screen.findByRole("button", { name: "Plan a call" }));

describe("the sheet's helpers", () => {
  it("reads sources one per line, links apart from paths, each once", () => {
    expect(parseSources("https://acme.com\n  \nC:\\work\\Acme\\notes.md\n\"C:\\work\\Acme\\notes.md\"\nhttps://ACME.com")).toEqual([
      { uri: "https://acme.com" }, { path: "C:\\work\\Acme\\notes.md" },
    ]);
  });

  it("names the readiness, the age and the changes, and finds the checklist and the day", () => {
    const t = translator("en");
    expect(readinessText(t, { state: "almost" })).toBe("Almost ready");
    expect(readinessText(t, null)).toBe("Readiness not checked");
    expect(ageText(t, { prepared_at: null, age: { n: 2, unit: "h" }, changes: 3, files: [], stale: true })).toBe("Made 2 h ago, 3 files changed since");
    expect(ageText(translator("uk"), { prepared_at: null, age: { n: 5, unit: "min" }, changes: 0, files: [], stale: false })).toBe("Зроблено 5 хв тому");
    expect(checklist("# B\n- [ ] one\ntext\n* [x] two")).toEqual([{ line: 1, text: "one", done: false }, { line: 3, text: "two", done: true }]);
    expect(dayOfBase(BASE)).toBe("2026-12-18");
    expect(shownBlocks(VIEW.sheet as never).map((b) => b.id)).toEqual(["b1", "b2"]);
    // the core's prepare answers the readiness as its state word, the sheet as an object: both read the same
    expect(readinessText(t, fromResult({ prepared: true, readiness: "not_ready" }, "Sync").readiness)).toBe("Not ready yet");
    expect(readinessText(t, fromResult({ prepared: true, readiness: { state: "ready" } }, "Sync").readiness)).toBe("Ready");
  });

  it("has the same keys and placeholders in both languages, and none clashes with the main table", () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const k of Object.keys(en) as (keyof typeof en)[]) expect(vars(uk[k]), k).toEqual(vars(en[k]));
    expect(Object.keys(en).filter((k) => k in baseEn)).toEqual([]);
  });
});

describe("Prepare with projects", () => {
  it("shows the current project and switches it", async () => {
    render(<App />);
    await openPlan();
    const pick = (await screen.findByLabelText("Project")) as HTMLSelectElement;
    expect(pick.value).toBe("acme");
    expect(screen.getByText("Globex (folder not found)")).toBeTruthy();
    fireEvent.change(pick, { target: { value: "globex" } });
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_projects" && (c.args as { cmd: string }).cmd === "use")).toBe(true));
    expect(calls.find((c) => (c.args as { cmd?: string })?.cmd === "use")?.args).toEqual({ cmd: "use", req: { slug: "globex" } });
  });

  it("offers a project when there is none, and the wizard creates it and prepares", async () => {
    let n = 0;
    answers.pn_prepare = () => (n++ === 0 ? { prepared: false, cause: "no_project", key: "sheet.noProject.offer" } : { prepared: true, title: "Acme sync", base: BASE, briefText: "# Brief", sheet: SHEET });
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Acme sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.click(screen.getByText("Prepare Meeting Sheet"));
    expect((await screen.findByTestId("no-project")).textContent).toContain("Create a project for this call first.");
    fireEvent.click(screen.getAllByText("New project").find((b) => b.closest("[data-testid=no-project]"))!);
    const wiz = await screen.findByTestId("project-wizard");
    expect(wiz.textContent).toContain("Step 1 of 4");
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "Acme" } });
    fireEvent.click(screen.getByText("Next"));
    await waitFor(() => expect(screen.getByTestId("project-wizard").textContent).toContain("C:\\Users\\Mike\\work\\My workspace\\Acme"));
    // QA live (0.36.1): each folder choice is a line of its own, and the path example has single backslashes
    expect(screen.getAllByRole("radio").map((r) => r.closest("label")?.className)).toEqual(["option", "option"]);
    fireEvent.click(screen.getByText("Use a folder I already have"));
    expect(screen.getByLabelText("Folder path").getAttribute("placeholder")).toBe("C:\\Users\\Mike\\Documents\\Acme");
    fireEvent.click(screen.getAllByRole("radio")[0]!);
    fireEvent.click(screen.getByText("Next"));
    fireEvent.click(screen.getByText("Next"));
    fireEvent.click(screen.getByText("Create project"));
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_prepare").length).toBe(2));
    const created = calls.find((c) => (c.args as { cmd?: string })?.cmd === "create")?.args as { req: Record<string, unknown> };
    expect(created.req.name).toBe("Acme");
    expect(created.req.folderMode).toBe("new");
    expect(await screen.findByTestId("sheet-view")).toBeTruthy();
  });

  it("shows a wizard refusal in the window's words", async () => {
    const list = answers.pn_projects as (a: unknown) => unknown;
    answers.pn_projects = (a: unknown) => ((a as { cmd: string }).cmd === "create" ? { error: "projects.err.known", values: { name: "Acme" } } : list(a));
    render(<App />);
    await openPlan();
    fireEvent.click(await screen.findByText("New project"));
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "Acme 2" } });
    for (let i = 0; i < 3; i++) fireEvent.click(screen.getByText("Next"));
    fireEvent.click(screen.getByText("Create project"));
    expect((await screen.findByTestId("wizard-error")).textContent).toBe("This folder already belongs to the project Acme.");
  });
});

describe("the Meeting Sheet", () => {
  it("expert mode sends the preset and blocks and offers a plan when the sources do not fit", async () => {
    answers.pn_prepare = { prepared: true, base: BASE, briefText: "# B", sheet: SHEET };
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Acme sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.click(screen.getByText("Expert"));
    await screen.findByText("Client sync");
    fireEvent.click(screen.getByLabelText("Risks"));
    fireEvent.click(screen.getByText("Check size"));
    expect((await screen.findByTestId("size")).textContent).toContain("do not fit one pass");
    fireEvent.click(screen.getByText("Shorten each source first"));
    fireEvent.click(screen.getByText("Prepare Meeting Sheet"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_prepare")).toBe(true));
    const args = (calls.find((c) => c.cmd === "pn_prepare")?.args as { args: Record<string, unknown> }).args;
    expect(args.mode).toBe("expert");
    expect(args.preset).toBe("client_sync");
    expect(args.blocks).toEqual([{ type: "goal", visible: true, order: 0 }]);
    expect(args.plan).toBe("compress");
  });

  it("shows the blocks, edits a fact, settles the readiness and the brief, with the freshness line", async () => {
    setPrepared({ title: "Acme sync", base: BASE, brief: VIEW.brief, costUsd: null, sheet: SHEET, readiness: { state: "almost" } });
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Acme sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    expect(await screen.findByText("Agree the release date")).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("prep-joins").textContent).toContain("Made 2 h ago, 3 files changed since"));
    expect(screen.getByTestId("prep-joins").textContent).toContain("Almost ready");
    expect(screen.getByText("sources disagree")).toBeTruthy();
    fireEvent.click(screen.getByText("Agree the release date"));
    fireEvent.change(screen.getByLabelText("Correct this fact"), { target: { value: "Agree the date: May 5" } });
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.some((c) => (c.args as { cmd?: string })?.cmd === "edit")).toBe(true));
    expect((calls.find((c) => (c.args as { cmd?: string })?.cmd === "edit")?.args as { req: unknown }).req).toEqual({ sheet: SHEET, op: { op: "edit_fact", fact: "f1", text: "Agree the date: May 5" } });
    fireEvent.click(screen.getAllByText("Team").find((e) => e.tagName !== "OPTION")!);
    await waitFor(() => expect(calls.some((c) => String(JSON.stringify(c.args)).includes("\"action\":\"show\""))).toBe(true));

    fireEvent.click(screen.getByRole("tab", { name: "Readiness" }));
    fireEvent.click(screen.getByText("Ask on the call"));
    await waitFor(() => expect(calls.some((c) => String(JSON.stringify(c.args)).includes("add_question"))).toBe(true));

    fireEvent.click(screen.getByRole("tab", { name: "Meeting Sheet" }));
    fireEvent.click(screen.getByLabelText("Ask about the date"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_brief" && (c.args as { cmd: string }).cmd === "toggle")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_brief" && (c.args as { cmd: string }).cmd === "toggle")?.args).toEqual({ cmd: "toggle", base: BASE, line: 2 });
    fireEvent.click(screen.getByText("Correct the Meeting Sheet"));
    fireEvent.change(screen.getByLabelText("Meeting Sheet text"), { target: { value: "# My brief" } });
    fireEvent.click(screen.getByText("Save"));
    expect(await screen.findByText("Saved. The call uses your text.")).toBeTruthy();
    expect(calls.find((c) => c.cmd === "pn_brief" && (c.args as { cmd: string }).cmd === "save")?.args).toEqual({ cmd: "save", base: BASE, text: "# My brief" });
  });

  it("Refresh rebuilds the same sheet with its base", async () => {
    setPrepared({ title: "Acme sync", base: BASE, brief: "# B", costUsd: null, sheet: SHEET });
    answers.pn_prepare = { prepared: true, base: BASE, briefText: "# B2", sheet: SHEET };
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Acme sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.click(await screen.findByTestId("refresh"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_prepare")).toBe(true));
    const args = (calls.find((c) => c.cmd === "pn_prepare")?.args as { args: Record<string, unknown> }).args;
    expect(args.refresh).toBe(true);
    expect(args.base).toBe(BASE);
  });
});

describe("during the call", () => {
  it("Prepare now runs on the call so far, and a failure keeps the previous sheet", async () => {
    answers.pn_call_state = { title: "Acme sync", state: "recording", startedAt: Date.now(), lines: 3, errors: [], audio: null };
    answers.pn_prepare = { prepared: false, cause: "network", key: "prep.err.network" };
    render(<App />);
    const card = await screen.findByTestId("live-prep");
    expect(card.textContent).toContain("No Meeting Sheet. Tips use only the call so far.");
    fireEvent.change(screen.getByLabelText("Correction"), { target: { value: "The date moved to June" } });
    fireEvent.click(screen.getByText("Prepare now"));
    expect((await screen.findByTestId("live-prep-failed")).textContent).toBe(
      "Prepare again failed, the call keeps the previous Meeting Sheet: No connection to the AI. Check the internet.");
    const args = (calls.find((c) => c.cmd === "pn_prepare")?.args as { args: Record<string, unknown> }).args;
    expect(args).toEqual({ title: "Acme sync", languages: ["uk", "en"], context: "", live: true, mode: "quick", correction: "The date moved to June" });
    answers.pn_prepare = { prepared: true, title: "Acme sync", base: BASE, briefText: "# B", sheet: SHEET };
    fireEvent.click(screen.getByText("Prepare now"));
    await waitFor(() => expect(screen.getByText("Prepare again")).toBeTruthy());
    expect(screen.getByTestId("live-prep").textContent).toMatch(/Meeting Sheet made at/);
  });

  it("a meeting held in another window says so in plain words", async () => {
    answers.pn_call_start = new Error("call.heldElsewhere:Pacenote Dev (pid 4120)");
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Acme sync" } });
    await act(async () => fireEvent.click(screen.getByText("Start call", { selector: "button" })));
    expect((await screen.findByTestId("problem-banner")).textContent).toContain("This meeting is already being recorded in another window (Pacenote Dev (pid 4120)).");
  });
});
