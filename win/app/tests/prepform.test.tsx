// @vitest-environment jsdom
// PB-402 (parity M05): one preparation form. Start a call now, Plan a call and Prepare open the same form (only the main
// button differs); its preparation opens as Quick on the call's own page (PB-400), Expert is the same form on the whole
// window and keeps what is typed; every calendar row has its own Prepare; Prepare stands in the head and again at the
// very bottom; a failed start is told at the bottom of the form.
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
const openPage = async (title: string) => {
  fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: title } });
  fireEvent.click(screen.getByText("Open the Meeting Sheet"));
  return screen.findByTestId("prepare");
};
const FIELDS = "input, textarea, select";
const following = (root: Element, el: Element) =>
  [...root.querySelectorAll(`${FIELDS}, button`)].filter((e) => el.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("one form for Start, Plan and Prepare", () => {
  it("shows the same fields in all of them; only the main button differs", async () => {
    render(<App />);
    await openCall();
    const call = await screen.findByTestId("home-form");
    const labels = (root: HTMLElement) => [...root.querySelectorAll(FIELDS)].map((e) => e.getAttribute("aria-label") ?? e.getAttribute("data-testid") ?? e.tagName);
    const callFields = labels(call);
    expect(callFields).toContain("Call title");
    expect(within(call).getByText("Start call", { selector: "button" }).className).toContain("primary");
    expect(within(call).getByText("Open the Meeting Sheet").className).not.toContain("primary");
    fireEvent.click(screen.getByTestId("form-close"));
    cleanup();
    render(<App />);
    await openPlan();
    const plan = await screen.findByTestId("home-form");
    expect(labels(plan)).toEqual(callFields);
    expect(within(plan).getByText("Open the Meeting Sheet").className).toContain("primary");
    expect(within(plan).getByText("Start call", { selector: "button" }).className).not.toContain("primary");
  });

  it("opens as Quick on the call's page; Expert is the same form on the whole window and keeps what is typed", async () => {
    const { container } = render(<App />);
    await openPlan();
    const prep = await openPage("Weekly sync with Mike");
    expect(screen.getByTestId("meeting-page").contains(prep)).toBe(true);
    expect(screen.queryByTestId("expert")).toBeNull();
    expect(container.querySelector(".col-side")).toBeNull();          // the call's page: no calendar beside the form
    expect(screen.getByTestId("meeting-page").className).not.toContain("wide");
    const context = screen.getByLabelText("What you know about the call") as HTMLTextAreaElement;
    fireEvent.change(context, { target: { value: "Mike wants the date" } });
    fireEvent.click(screen.getByRole("radio", { name: "Expert" }));
    expect(await screen.findByTestId("expert")).toBeTruthy();
    expect(screen.getByTestId("meeting-page").className).toContain("wide");   // the whole window
    expect(screen.getByLabelText("What you know about the call")).toBe(context);   // the same field, not a copy
    expect(context.value).toBe("Mike wants the date");
    fireEvent.click(screen.getByRole("radio", { name: "Quick" }));
    expect(context.value).toBe("Mike wants the date");
    expect(screen.getByTestId("meeting-page").className).not.toContain("wide");
    // Back to Home and the page again: what was typed is still there
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect((await screen.findByLabelText("Call title") as HTMLInputElement).value).toBe("Weekly sync with Mike");
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    expect((await screen.findByLabelText("What you know about the call") as HTMLTextAreaElement).value).toBe("Mike wants the date");
  });

  it("keeps every control of today's two forms (the inventory of PB-402)", async () => {
    answers.pn_sheet = { presets: [{ id: "client_sync", name: "Client sync", blocks: ["goal"] }], blocks: { goal: { title: "Goal" } }, default: "client_sync" };
    render(<App />);
    await openPlan();
    const form = await screen.findByTestId("home-form");
    // the call's part: the project, the title, the languages, the start, the standby choice, the entry to the page
    expect(within(form).getByLabelText("Call title")).toBeTruthy();
    expect(within(form).getByTestId("call-lang")).toBeTruthy();
    expect(within(form).getByTestId("standby")).toBeTruthy();
    expect(within(form).getByText("Start call", { selector: "button" })).toBeTruthy();
    const prep = await openPage("Weekly sync with Mike");
    // Quick: what you know, the sources, Prepare
    expect(within(prep).getByLabelText("What you know about the call")).toBeTruthy();
    expect(within(prep).getByLabelText("Sources")).toBeTruthy();
    expect(within(prep).getByRole("radio", { name: "Quick" })).toBeTruthy();
    // Expert: the kind, the sections, the two checks
    fireEvent.click(within(prep).getByRole("radio", { name: "Expert" }));
    const expert = await screen.findByTestId("expert");
    await waitFor(() => expect(within(expert).getByRole("option", { name: "Client sync" })).toBeTruthy());
    expect(within(expert).getByText("Goal")).toBeTruthy();
    expect(within(expert).getByRole("button", { name: "Check sources" })).toBeTruthy();
    expect(within(expert).getByRole("button", { name: "Check size" })).toBeTruthy();
    // a call by hand opens the same page with the same form
    cleanup();
    resetPrepDraft();
    render(<App />);
    await openCall();
    fireEvent.click(within(await openPage("Pricing review with Emily")).getByRole("radio", { name: "Expert" }));
    expect(within(await screen.findByTestId("expert")).getByRole("button", { name: "Check size" })).toBeTruthy();
  });
});

describe("Prepare in the head and at the very bottom", () => {
  it("is one button twice: the same disabled rule, the same action, nothing after the bottom one", async () => {
    answers.pn_key_status = false;
    const first = render(<App />);
    await openPlan();
    let form = await openPage("Weekly sync with Mike");
    expect((within(form).getByTestId("prep-run-head") as HTMLButtonElement).disabled).toBe(true);
    expect((within(form).getByTestId("prep-run-bottom") as HTMLButtonElement).disabled).toBe(true);
    first.unmount();
    resetPrepDraft();
    answers.pn_key_status = true;
    answers.pn_prepare = { prepared: false, cause: "not_signed_in", key: "prep.err.notSigned", error: "prep.err.notSigned" };
    render(<App />);
    await openPlan();
    form = await openPage("Weekly sync with Mike");
    const head = within(form).getByTestId("prep-run-head") as HTMLButtonElement;
    const bottom = within(form).getByTestId("prep-run-bottom") as HTMLButtonElement;
    expect(head.textContent).toBe(bottom.textContent);
    await waitFor(() => expect(head.disabled).toBe(false));
    expect(bottom.disabled).toBe(false);
    // after every field: no field and no other button follows the bottom Prepare
    expect(following(form, bottom)).toEqual([]);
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

  it("tells a failed start at the bottom of the form, and the form and its preparation keep what was typed", async () => {
    answers.pn_call_start = new Error("the recorder did not answer");
    render(<App />);
    await openCall();
    await openPage("Weekly sync with Mike");
    fireEvent.change(screen.getByLabelText("What you know about the call"), { target: { value: "Mike wants the date" } });
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(within(await screen.findByTestId("home-form")).getByText("Start call", { selector: "button" }));
    const message = await screen.findByTestId("start-problem");
    const form = screen.getByTestId("home-form");
    expect(form.contains(message)).toBe(true);
    // at the very bottom: no field and no button of the form follows it
    expect(following(form, message)).toEqual([]);
    expect((screen.getByLabelText("Call title") as HTMLInputElement).value).toBe("Weekly sync with Mike");
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    expect((await screen.findByLabelText("What you know about the call") as HTMLTextAreaElement).value).toBe("Mike wants the date");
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
