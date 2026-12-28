// @vitest-environment jsdom
// PB-402 (parity M05): one preparation form. Start a call now, Plan a call and Prepare open the same form (only the main
// button differs); it opens as Quick on the call's page, Expert takes the whole window and keeps what is typed; every
// calendar row has its own Prepare; Prepare stands in the head and again at the very bottom; a failed start is told there.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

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
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { DayBoard, type Actions } from "../src/dayhome";
import { setPrepared } from "../src/prep";
import { resetPrepDraft } from "../src/prepdraft";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";
import type { UpEvent } from "../src/calendar";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};

beforeEach(() => {
  calls.length = 0;
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  setPrepared(null);
  resetPrepDraft();
  answers = { pn_overview: overview, pn_key_status: true, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "m", source: "default", wanted: null } };
});
afterEach(cleanup);

const openCall = async () => fireEvent.click(await screen.findByTestId("start-form"));
const openPlan = async () => fireEvent.click(await screen.findByRole("button", { name: "Plan a call" }));
const FIELDS = "input, textarea, select";

describe("one form for Start, Plan and Prepare", () => {
  it("shows the same fields in all of them; only the main button differs", async () => {
    render(<App />);
    await openCall();
    const call = await screen.findByTestId("prepare");
    const labels = (root: HTMLElement) => [...root.querySelectorAll(FIELDS)].map((e) => e.getAttribute("aria-label") ?? e.getAttribute("data-testid") ?? e.tagName);
    const callFields = labels(call);
    expect(callFields).toContain("Call title");
    expect(callFields).toContain("What you know about the call");
    expect(callFields).toContain("Sources");
    expect(within(call).getByText("Start call", { selector: "button" }).className).toContain("primary");
    expect(within(call).getByTestId("prep-run-head").className).not.toContain("primary");
    fireEvent.click(screen.getByTestId("form-close"));
    cleanup();
    render(<App />);
    await openPlan();
    const plan = await screen.findByTestId("prepare");
    expect(labels(plan)).toEqual(callFields);
    expect(within(plan).getByTestId("prep-run-head").className).toContain("primary");
    expect(within(plan).getByText("Start call", { selector: "button" }).className).not.toContain("primary");
  });

  it("opens as Quick next to the day; Expert takes the whole window and keeps what is typed", async () => {
    const { container } = render(<App />);
    await openPlan();
    await screen.findByTestId("prepare");
    expect(container.querySelector(".col-side")).not.toBeNull();
    expect(screen.queryByTestId("expert")).toBeNull();
    const context = screen.getByLabelText("What you know about the call") as HTMLTextAreaElement;
    fireEvent.change(screen.getByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    fireEvent.change(context, { target: { value: "Mike wants the date" } });
    fireEvent.click(screen.getByRole("radio", { name: "Expert" }));
    expect(await screen.findByTestId("expert")).toBeTruthy();
    expect(container.querySelector(".col-side")).toBeNull();          // no calendar beside it
    expect(screen.getByLabelText("What you know about the call")).toBe(context);   // the same field, not a copy
    expect((screen.getByLabelText("Call title") as HTMLInputElement).value).toBe("Weekly sync with Mike");
    expect(context.value).toBe("Mike wants the date");
    fireEvent.click(screen.getByRole("radio", { name: "Quick" }));
    expect(container.querySelector(".col-side")).not.toBeNull();
    expect(context.value).toBe("Mike wants the date");
  });

  it("keeps every control of today's two forms (the inventory of PB-402)", async () => {
    answers.pn_sheet = { presets: [{ id: "client_sync", name: "Client sync", blocks: ["goal"] }], blocks: { goal: { title: "Goal" } }, default: "client_sync" };
    render(<App />);
    await openPlan();
    const form = await screen.findByTestId("prepare");
    // the call's part: the project, the title, the languages, the start, the standby choice
    for (const name of ["Call title"]) expect(within(form).getByLabelText(name)).toBeTruthy();
    expect(within(form).getByTestId("call-lang")).toBeTruthy();
    expect(within(form).getByTestId("standby")).toBeTruthy();
    expect(within(form).getByText("Start call", { selector: "button" })).toBeTruthy();
    // Quick: what you know, the sources, the pages of a site, Prepare
    expect(within(form).getByLabelText("What you know about the call")).toBeTruthy();
    expect(within(form).getByLabelText("Sources")).toBeTruthy();
    expect(within(form).getByRole("radio", { name: "Quick" })).toBeTruthy();
    // Expert: the kind, the sections, the two checks
    fireEvent.click(within(form).getByRole("radio", { name: "Expert" }));
    const expert = await screen.findByTestId("expert");
    await waitFor(() => expect(within(expert).getByRole("option", { name: "Client sync" })).toBeTruthy());
    expect(within(expert).getByText("Goal")).toBeTruthy();
    expect(within(expert).getByRole("button", { name: "Check sources" })).toBeTruthy();
    expect(within(expert).getByRole("button", { name: "Check size" })).toBeTruthy();
    // a call by hand has the same Expert controls, and the form is the same one
    cleanup();
    resetPrepDraft();
    render(<App />);
    await openCall();
    fireEvent.click(within(await screen.findByTestId("prepare")).getByRole("radio", { name: "Expert" }));
    expect(within(await screen.findByTestId("expert")).getByRole("button", { name: "Check size" })).toBeTruthy();
  });
});

describe("Prepare in the head and at the very bottom", () => {
  it("is one button twice: the same disabled rule, the same action, nothing after the bottom one", async () => {
    answers.pn_prepare = { prepared: false, cause: "not_signed_in", key: "prep.err.notSigned", error: "prep.err.notSigned" };
    render(<App />);
    await openPlan();
    const form = await screen.findByTestId("prepare");
    const head = within(form).getByTestId("prep-run-head") as HTMLButtonElement;
    const bottom = within(form).getByTestId("prep-run-bottom") as HTMLButtonElement;
    expect(head.textContent).toBe(bottom.textContent);
    expect(head.disabled).toBe(true);
    expect(bottom.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    expect(head.disabled).toBe(false);
    expect(bottom.disabled).toBe(false);
    // after every field: no field and no other button follows the bottom Prepare
    const after = [...form.querySelectorAll(`${FIELDS}, button`)].filter((e) => bottom.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(after).toEqual([]);
    fireEvent.click(bottom);
    // the message of a failed preparation stands by the bottom button, after the last field
    const problem = await within(form).findByTestId("prep-problem");
    expect(problem.compareDocumentPosition(bottom) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect([...form.querySelectorAll(FIELDS)].some((f) => f.compareDocumentPosition(problem) & Node.DOCUMENT_POSITION_PRECEDING)).toBe(false);
    const sent = calls.filter((c) => c.cmd === "pn_prepare");
    expect(sent).toHaveLength(1);
    fireEvent.click(head);
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_prepare")).toHaveLength(2));
    expect(calls.filter((c) => c.cmd === "pn_prepare")[1]).toEqual(sent[0]);
  });

  it("tells a failed start at the bottom, and the form keeps what was typed", async () => {
    answers.pn_call_start = new Error("the recorder did not answer");
    render(<App />);
    await openCall();
    const form = await screen.findByTestId("prepare");
    fireEvent.change(screen.getByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    fireEvent.change(screen.getByLabelText("What you know about the call"), { target: { value: "Mike wants the date" } });
    fireEvent.click(within(form).getByText("Start call", { selector: "button" }));
    const message = await screen.findByTestId("start-problem");
    expect(screen.getByTestId("prepare").contains(message)).toBe(true);
    const bottom = screen.getByTestId("prep-run-bottom");
    expect(message.compareDocumentPosition(bottom) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect((screen.getByLabelText("Call title") as HTMLInputElement).value).toBe("Weekly sync with Mike");
    expect((screen.getByLabelText("What you know about the call") as HTMLTextAreaElement).value).toBe("Mike wants the date");
  });
});

// ---- a Prepare on every row of the day

const t = translator("en");
const NOW = new Date(2026, 11, 28, 9, 50);
const at = (h: number, m = 0) => new Date(2026, 11, 28, h, m).toISOString();
const ev = (key: string, title: string, h: number): UpEvent => ({ key, id: key, account: "mike@example.com", title, start: at(h), end: at(h, 30), link: null, place: "up_next", people: [] });
const row = (id: string, h: number, over: Record<string, unknown> = {}) => ({ id, kind: "event", start: at(h), end: at(h, 30), lane: [0, 1], project: null, slot: null, over: false, standing: ["alone"], ...over });

describe("every row of Up next has its own Prepare", () => {
  it("opens Prepare with that call's name and event, so its name is never typed again", async () => {
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [ev("k1", "Weekly sync with Emily", 10), ev("k2", "Pricing review with Mike", 13), ev("k3", "Standup", 8)] },
      pn_day_plan: { ok: true, day: "2026-12-28", strip: ["2026-12-28"], hours: [8, 17], dots: {}, opening: "k1",
        rows: [row("k3", 8, { over: true }), row("k1", 10), row("k2", 13)] },
      pn_sheet: { found: false },
    };
    const prepare = vi.fn();
    const a = { canStart: true, openNotes: vi.fn(), prepare, newCall: vi.fn(), planCall: vi.fn(), transcribe: vi.fn(), goSettings: vi.fn() } as Actions;
    const c = { t, lang: "en", now: NOW.getTime(), recent: [], langs: ["en"], setLangs: vi.fn(), setTitle: vi.fn(), startCall: vi.fn(), report: vi.fn() } as unknown as Ctx;
    render(<DayBoard c={c} a={a} />);
    const line = await screen.findByTestId("day-line");
    const second = await within(line).findByRole("button", { name: "Prepare the call Pricing review with Mike" });
    expect(within(line).getByRole("button", { name: "Prepare the call Weekly sync with Emily" })).toBeTruthy();
    // a call that is over has none
    expect(within(line).queryByRole("button", { name: "Prepare the call Standup" })).toBeNull();
    fireEvent.click(second);
    expect(prepare).toHaveBeenCalledWith("Pricing review with Mike", expect.objectContaining({ key: "k2" }));
  });
});
