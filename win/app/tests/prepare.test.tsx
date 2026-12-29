// @vitest-environment jsdom
// W8 + W13 (parity D3/D5/D6): Prepare in Start call is the Meeting Sheet, the brief in the window, and its base
// handed to the call's start.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (a instanceof Error) throw a.message;
  if (typeof a === "function") return (a as () => unknown)();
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
import { earlierCalls, prepBaseFor, setPrepared, stepText } from "../src/prep";
import { translator } from "../src/i18n";
import { dayKey } from "../src/dayhome";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const BASE = "C:\\Users\\Mike\\Documents\\Pacenote Dev\\live\\2026-12-18-weekly-sync-with-mike\\prep-2026-12-18-0905-weekly-sync-with-mike";
const RESULT = { prepared: true, title: "Weekly sync with Mike", base: BASE, briefText: "# Live Brief: Weekly sync with Mike\n\n## 1. Goal\n- Agree the **release date**\n- <img src=x onerror=\"window.__p=1\">", cost_usd: 0.21 };
const PREPARED = { title: "Weekly sync with Mike", base: BASE, brief: "# Live Brief: Weekly sync with Mike\n\n## 1. Goal\n- Agree the **release date**\n- <img src=x onerror=\"window.__p=1\">", costUsd: 0.21 };

beforeEach(() => {
  calls.length = 0;
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  setPrepared(null);
  answers = { pn_overview: overview, pn_key_status: true, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "m", source: "default", wanted: null } };
});
afterEach(cleanup);
// PB-403: Plan a call opens the call form with the preparation under it (the day has no call in these tests)
const openPlan = async () => fireEvent.click(await screen.findByRole("button", { name: "Plan a call" }));

describe("Prepare in Start call", () => {
  it("prepares the titled call, shows the brief as safe text and starts the call with its base", async () => {
    let release: (v: unknown) => void = () => {};
    answers.pn_prepare = () => new Promise((r) => { release = r; });
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.change(screen.getByLabelText("What you know about the call"), { target: { value: "Mike wants the date" } });
    fireEvent.change(screen.getByLabelText("Sources"), { target: { value: "https://acme.com\nC:\\Users\\Mike\\Documents\\Acme\\notes.md" } });
    fireEvent.click(screen.getByTestId("prep-run-bottom"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_prepare")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_prepare")?.args).toEqual({ args: { title: "Weekly sync with Mike", languages: ["uk", "en"], context: "Mike wants the date", mode: "quick",
      sources: [{ uri: "https://acme.com" }, { path: "C:\\Users\\Mike\\Documents\\Acme\\notes.md" }] } });
    await act(async () => handlers["pn://prep-line"]?.({ payload: { stage: "model", progress: 0.5 } }));
    expect(screen.getByTestId("prep-step").textContent).toBe("Writing the Meeting Sheet (50%)");
    await act(async () => release(RESULT));
    const brief = await screen.findByTestId("prep-brief");
    expect(brief.querySelector("strong")?.textContent).toBe("release date");
    expect(brief.querySelector("img, script")).toBeNull();
    expect((window as unknown as { __p?: number }).__p).toBeUndefined();
    expect(screen.getByTestId("prep-joins").textContent).toContain("It joins the call");
    expect(screen.getByTestId("prep-joins").textContent).toContain("$0.21");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByTestId("prepare-entry").textContent).toContain("A Meeting Sheet is ready for Weekly sync with Mike.");
    answers.pn_call_start = null;
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_call_start")?.args).toEqual({ args: { title: "Weekly sync with Mike", meLang: "uk", otherLangs: ["en"], uiLang: "en", prepBase: BASE, standby: true } });
  });

  it("never hands another call's brief to the call", async () => {
    setPrepared(PREPARED);
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Pricing review with Emily" } });
    expect(screen.getByTestId("prepare-entry").textContent).not.toContain("is ready");
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    expect(screen.getByTestId("prep-joins").textContent).toContain("This Meeting Sheet is for Weekly sync with Mike");
    expect(screen.getByTestId("prep-run-bottom").textContent).toBe("Prepare again");
    expect(screen.getByTestId("prep-run-head").textContent).toBe("Prepare again");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    answers.pn_call_start = null;
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_call_start")?.args).toEqual({ args: { title: "Pricing review with Emily", meLang: "uk", otherLangs: ["en"], uiLang: "en", standby: true } });
  });

  it("needs the key and a title, and a failed preparation shows a problem", async () => {
    answers.pn_key_status = false;
    const first = render(<App />);
    await openPlan();
    // PB-400: the page opens only for a titled call
    expect((await screen.findByText("Open the Meeting Sheet") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    expect((screen.getByTestId("prep-run-bottom") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("prep-run-head") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Preparing needs a Claude key (Settings) or Claude Code signed in on this computer.")).toBeTruthy();
    first.unmount();
    answers.pn_key_status = true;
    answers.pn_prepare = { prepared: false, cause: "not_signed_in", key: "prep.err.notSigned", error: "prep.err.notSigned" };
    render(<App />);
    await openPlan();
    expect((await screen.findByText("Open the Meeting Sheet") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Call title"), { target: { value: "Sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.click(screen.getByTestId("prep-run-bottom"));
    expect((await screen.findByTestId("prep-problem")).textContent).toBe("Claude Code is not signed in. Run claude in a terminal and sign in.");
    cleanup();
    answers.pn_prepare = new Error("the core stopped");
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Sync" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.click(screen.getByTestId("prep-run-head"));
    expect((await screen.findByTestId("prep-problem")).textContent).toContain("Could not prepare the call.");
  });
});

describe("PB-400: the call's own page before the call", () => {
  it("Plan a call holds only the entry; the sheet opens on the call's page with Back at the top left", async () => {
    setPrepared(PREPARED);
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    // nothing of the sheet in the middle of Home
    expect(screen.queryByTestId("sheet-view")).toBeNull();
    expect(screen.queryByTestId("prepare")).toBeNull();
    expect(screen.getByTestId("prepare-entry").textContent).toContain("A Meeting Sheet is ready for Weekly sync with Mike.");
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    const page = await screen.findByTestId("meeting-page");
    expect(page.querySelector("button")?.textContent).toBe("Back");
    expect(screen.getByRole("heading", { name: "Weekly sync with Mike", level: 1 })).toBeTruthy();
    expect(screen.getAllByRole("tab").slice(0, 3).map((x) => x.textContent)).toEqual(["Preparation", "Tasks", "Earlier calls"]);
    expect(page.contains(screen.getByTestId("sheet-view"))).toBe(true);
    expect(page.contains(screen.getByTestId("prepare"))).toBe(true);
    expect(screen.queryByLabelText("Call title")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByLabelText("Call title")).toBeTruthy();
    expect(screen.queryByTestId("meeting-page")).toBeNull();
  });

  it("Earlier calls lists the calls with the same title, newest first; one opens and Back returns to the page", async () => {
    answers.pn_calls_list = [
      { id: "2026-12-01-0900-weekly.app.md", title: "Weekly sync with Mike", date: "2026-12-01", time: "09:00", minutes: 30, hasNotes: true },
      { id: "2026-12-08-0900-weekly.app.md", title: "weekly  sync with Mike", date: "2026-12-08", time: "09:00", minutes: 30, hasNotes: false },
      { id: "2026-12-09-0900-other.app.md", title: "Pricing review with Emily", date: "2026-12-09", time: "09:00", minutes: 30, hasNotes: true },
    ];
    answers.pn_call_page = { ok: true, title: "Weekly sync with Mike", start: "", cut: false, lines: [], tips: [], quality: null };
    answers.pn_call_notes = "# Notes";
    render(<App />);
    await openPlan();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    fireEvent.click(screen.getByText("Open the Meeting Sheet"));
    fireEvent.click(await screen.findByRole("tab", { name: "Earlier calls (2)" }));
    const box = screen.getByTestId("earlier-calls");
    expect([...box.querySelectorAll("button")].map((b) => b.getAttribute("aria-label"))).toEqual(["Open the call weekly  sync with Mike", "Open the call Weekly sync with Mike"]);
    fireEvent.click(box.querySelectorAll("button")[1]!);
    expect(await screen.findByRole("tab", { name: "Summary" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByTestId("meeting-page")).toBeTruthy();
  });

  it("Prepare on the next call, the sheet's page and Back: Start still carries the calendar event", async () => {
    const at = (min: number) => new Date(Date.now() + min * 60_000).toISOString();
    const event = { key: "k1", id: "ev1", account: "mike@example.com", title: "Weekly sync with Emily", start: at(10), end: at(40), link: null, place: "up_next", people: [] };
    const day = dayKey(new Date());
    answers.pn_upnext = { enabled: true, accounts: [], empty: null, events: [event] };
    answers.pn_day_plan = { ok: true, day, strip: [day], hours: [0, 23], dots: { [day]: [null] }, opening: "k1",
      rows: [{ id: "k1", kind: "event", start: at(10), end: at(40), lane: [0, 1], project: null, slot: null, over: false, standing: ["alone"] }] };
    answers.pn_sheet = { found: false };
    answers.pn_call_start = null;
    answers.pn_upnext_started = null;
    render(<App />);
    const hero = await screen.findByTestId("next-call");
    fireEvent.click(await within(hero).findByRole("button", { name: "Prepare" }));
    fireEvent.click(await screen.findByText("Open the Meeting Sheet"));
    expect(await screen.findByTestId("meeting-page")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect((await screen.findByLabelText("Call title") as HTMLInputElement).value).toBe("Weekly sync with Emily");
    fireEvent.click(within(screen.getByTestId("home-form")).getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect((calls.find((c) => c.cmd === "pn_call_start")?.args as { args: Record<string, unknown> }).args.eventId).toBe("ev1");
  });

  it("an earlier-calls list is empty for a new meeting", () => {
    expect(earlierCalls([{ id: "a", title: "Sync", date: "2026-12-01", time: null }], "")).toEqual([]);
    expect(earlierCalls([{ id: "a", title: "Sync", date: "2026-12-01", time: null }], "Pricing")).toEqual([]);
  });
});

describe("the brief's helpers", () => {
  it("matches the title loosely and names each step", () => {
    expect(prepBaseFor("  weekly SYNC   with mike ", PREPARED)).toBe(BASE);
    expect(prepBaseFor("", PREPARED)).toBeNull();
    expect(prepBaseFor("Weekly sync", null)).toBeNull();
    const t = translator("uk");
    expect(stepText(t, { stage: "pack", pass: null, step: null, steps: null })).toBe("Читаємо попередні дзвінки й нотатки");
    expect(stepText(t, { stage: "model", pass: "facts", step: 4, steps: 4 })).toBe("Пишемо книгу фактів, крок 4 з 4");
    expect(stepText(t, null)).toBe("Готуємо...");
  });
});
