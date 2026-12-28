// @vitest-environment jsdom
// W14, slice 7: recording, Sales and presentation in the window (modes.ts, modesview.tsx).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import modesEn from "../src/i18n/modes.en.json";
import modesUk from "../src/i18n/modes.uk.json";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => {
    handlers[name] = h;
    return () => {};
  },
}));
const emit = (name: string, payload: unknown) => act(() => handlers[name]?.({ payload }));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { mmss, preselect, setupOf, sourcesOf, startArgs, defaultOpts, methodsOf, mineSeconds } from "../src/modes";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const sources = {
  displays: [{ id: "65537", name: "\\\\.\\DISPLAY1", primary: true, width: 1920, height: 1080 }],
  windows: [
    { hwnd: 11, pid: 1, exe: "notepad.exe", app: "Notepad", title: "plan.txt", width: 800, height: 600 },
    { hwnd: 22, pid: 2, exe: "ms-teams.exe", app: "Microsoft Teams", title: "Weekly sync", width: 1600, height: 900 },
  ],
  best: 22,
};

beforeEach(() => {
  calls.length = 0;
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  answers = { pn_overview: overview, pn_key_status: true, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "m", source: "default", wanted: null } };
});
afterEach(cleanup);
// PB-403: the call form opens from Home by one button (Start a call now)
const openForm = async () => fireEvent.click(await screen.findByTestId("start-form"));

describe("the data of slice 7", () => {
  it("adds only what the person chose to the call's start", () => {
    expect(startArgs(defaultOpts())).toEqual({});
    expect(startArgs({ ...defaultOpts("audio") })).toEqual({ recording: "audio" });
    expect(startArgs({ ...defaultOpts(), recording: "video", recSource: "window:22", recLabel: "Teams" })).toEqual({ recording: "video", recSource: "window:22", recLabel: "Teams" });
    // a source is never sent with sound only
    expect(startArgs({ ...defaultOpts(), recording: "audio", recSource: "window:22", recLabel: "Teams" })).toEqual({ recording: "audio" });
    expect(startArgs({ ...defaultOpts(), sales: true, method: "bant", minutes: 900 })).toEqual({ plannedMin: 600, sales: { enabled: true, method: "bant", planned_min: 600 } });
    const deck = { id: "abc", file: "C:\\d\\talk.pptx", format: "pptx", slides: [] };
    expect(startArgs({ ...defaultOpts(), callType: "presentation", minutes: 20, deck })).toEqual({ plannedMin: 20, callType: "presentation", deck: "abc" });
  });

  it("sends the type, the audience and the interview role of Start call, and reads a series' setup (D1)", () => {
    expect(startArgs({ ...defaultOpts(), callType: "interview", audience: "client", hiringRole: "coach" })).toEqual({ callType: "interview", audience: "client", hiringRole: "coach" });
    expect(startArgs({ ...defaultOpts(), callType: "transcript", hiringRole: "coach" })).toEqual({ callType: "transcript" });
    expect(setupOf({ call_type: "interview", audience: "team", hiring_role: "interviewer" })).toEqual({ callType: "interview", audience: "team", hiringRole: "interviewer" });
    expect(setupOf({ call_type: "boss", audience: 5 })).toEqual({ callType: "auto", audience: "auto", hiringRole: "observer" });
    expect(setupOf(null)).toBeNull();
  });

  it("preselects the call's window, else the main screen", () => {
    expect(preselect(sourcesOf(sources))).toBe("window:22");
    expect(preselect(sourcesOf({ ...sources, best: null }))).toBe("display:65537");
    expect(preselect(sourcesOf({ ...sources, best: 99 }))).toBe("display:65537");
  });

  it("writes times and orders methods like the Mac", () => {
    expect(mmss(0)).toBe("0:00");
    expect(mmss(65.7)).toBe("1:05");
    expect(mmss(3725)).toBe("1:02:05");
    const m = methodsOf({ default: "bant", methods: [{ key: "x", tier: "more" }, { key: "bant", tier: "core" }] });
    expect(m.methods.map((x) => x.key)).toEqual(["bant", "x"]);
    expect(mineSeconds({ slides: [{ sec: 60, mine: true, skip: false }, { sec: 30, mine: false, skip: false }, { sec: 40, mine: true, skip: true }] as never })).toBe(60);
  });

  it("has the same words in English and Ukrainian", () => {
    expect(Object.keys(modesUk).sort()).toEqual(Object.keys(modesEn).sort());
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((x) => x[1]).sort();
    for (const k of Object.keys(modesEn) as (keyof typeof modesEn)[]) expect(vars(modesUk[k]), k).toEqual(vars(modesEn[k]));
  });
});

describe("Start call", () => {
  it("records sound and screen of the window chosen in the picker", async () => {
    answers.pn_rec_sources = sources;
    answers.pn_rec_thumb = { ok: true, thumb: "data:image/bmp;base64,AA==" };
    answers.pn_call_start = null;
    render(<App />);
    await openForm();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Weekly sync with Emily" } });
    fireEvent.click(screen.getByRole("button", { name: "Sound and screen" }));
    fireEvent.click(screen.getByRole("button", { name: "Choose" }));
    const teams = await screen.findByText("Microsoft Teams");
    expect((teams.closest("label")!.querySelector("input") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByText("Notepad"));
    fireEvent.click(screen.getByRole("button", { name: "Record" }));
    expect(screen.getByText("Notepad - plan.txt")).toBeTruthy();
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect((calls.find((c) => c.cmd === "pn_call_start")!.args as { args: unknown }).args).toEqual({
      title: "Weekly sync with Emily", meLang: "uk", otherLangs: ["en"], uiLang: "en", standby: true, recording: "video", recSource: "window:11", recLabel: "Notepad - plan.txt",
    });
  });

  it("takes the default of Settings and turns on Sales with its method", async () => {
    answers.pn_rec_ready = { helper: true, default: "audio" };
    answers.pn_sales_methods = { default: "bant", methods: [{ key: "bant", name: "BANT", desc: "Budget", tier: "core", when: "Short deals", recommended: true, criteria: [] }] };
    answers.pn_call_start = null;
    render(<App />);
    await openForm();
    await waitFor(() => expect(screen.getByRole("button", { name: "Sound" }).getAttribute("aria-pressed")).toBe("true"));
    fireEvent.click(screen.getByLabelText("Sales mode"));
    await screen.findByText("Short deals");
    fireEvent.change(screen.getByLabelText("Call title"), { target: { value: "Demo for Mike" } });
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect((calls.find((c) => c.cmd === "pn_call_start")!.args as { args: unknown }).args).toMatchObject({
      recording: "audio", plannedMin: 30, sales: { enabled: true, method: "bant", planned_min: 30 },
    });
  });

  it("a regular meeting starts with its last setup, and the interview role goes with the start (D1)", async () => {
    answers.pn_call_setup = { call_type: "interview", audience: "client", hiring_role: "interviewer" };
    answers.pn_call_start = null;
    render(<App />);
    await openForm();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Interview with Emily" } });
    await waitFor(() => expect((screen.getByLabelText("Meeting") as HTMLSelectElement).value).toBe("interview"));
    expect(calls.find((c) => c.cmd === "pn_call_setup")?.args).toEqual({ title: "Interview with Emily" });
    fireEvent.change(screen.getByLabelText(/My role/), { target: { value: "coach" } });
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect((calls.find((c) => c.cmd === "pn_call_start")!.args as { args: unknown }).args).toMatchObject({ callType: "interview", audience: "client", hiringRole: "coach" });
  });

  it("reads a deck and prepares its talk", async () => {
    answers.pn_deck_pick = { id: "d1", file: "C:\\talks\\q4.pptx", format: "pptx", slides: [{ n: 1, title: "Intro" }, { n: 2, title: "Plan" }], thumbs: true };
    answers.pn_deck_talk = { ok: true };
    render(<App />);
    await openForm();
    fireEvent.change(await screen.findByLabelText("Meeting"), { target: { value: "presentation" } });
    fireEvent.click(screen.getByRole("button", { name: "Choose the deck" }));
    await screen.findByText("q4.pptx");
    expect(screen.getByText("2 slides")).toBeTruthy();
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_deck_talk")?.args).toEqual({ id: "d1", minutes: 30, qa: 0, owners: [], speakers: [] }));
  });
});

describe("during the call", () => {
  it("opens the picker when the shell asks and records the choice", async () => {
    answers.pn_rec_sources = sources;
    answers.pn_rec_thumb = { ok: true, thumb: "" };
    answers.pn_rec_choose = { ok: true };
    render(<App />);
    await screen.findByTestId("start-form");
    emit("pn://rec-pick", { kind: "video" });
    await screen.findByText("Microsoft Teams");
    fireEvent.click(screen.getByRole("button", { name: "Record" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_rec_choose")?.args).toEqual({ kind: "video", source: "window:22", label: "Microsoft Teams - Weekly sync" }));
  });

  it("cancels the shell's choice when the picker is closed", async () => {
    answers.pn_rec_sources = sources;
    answers.pn_rec_cancel = null;
    render(<App />);
    await screen.findByTestId("start-form");
    emit("pn://rec-pick", { kind: "video" });
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_rec_cancel")).toBe(true));
  });
});

describe("the call page", () => {
  const row = { id: "2026-12-16-2121-weekly.app.md", title: "Weekly sync with Mike", date: "2026-12-16", time: "21:21", minutes: 34, hasNotes: false };

  it("plays the recording here, in the page's own player", async () => {
    answers.pn_calls_list = [row];
    answers.pn_call_recording = { parts: [{ file: "C:\\x.recording.mp4", name: "x.recording.mp4", kind: "video", seconds: 125, bytes: 12_500_000, exists: true, started: "", url: "http://pnrec.localhost/1" }] };
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the call Weekly sync with Mike"));
    const line = await screen.findByTestId("call-recording");
    expect(line.textContent).toContain("2:05");
    expect(line.textContent).toContain("12.5 MB");
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(line.querySelector("video")?.getAttribute("src")).toBe("http://pnrec.localhost/1");
  });

  it("moves a Sales criterion on when it is clicked", async () => {
    answers.pn_calls_list = [row];
    const sales = (state: string) => ({ method: "bant", criteria: [{ criterion: "budget", state }], next_step: { what: "" }, scorecard: { known: state === "known" ? 1 : 0, total: 1 }, risks: [{ kind: "no_next_step", what: "" }] });
    answers.pn_call_sales = (a: unknown) => ({ sales: sales((a as { state?: string }).state ?? "partial") });
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the call Weekly sync with Mike"));
    const box = await screen.findByTestId("call-sales");
    expect(box.textContent).toContain("BUDGET: partly");
    expect(box.textContent).toContain("No next step with a date");
    fireEvent.click(screen.getByRole("button", { name: "BUDGET, partly. Click to change." }));
    await waitFor(() => expect(box.textContent).toContain("BUDGET: known"));
    expect(calls.filter((c) => c.cmd === "pn_call_sales").pop()?.args).toEqual({ id: row.id, key: "budget", state: "known" });
  });
});

describe("Settings", () => {
  it("changes the call recording and keeps the consent texts", async () => {
    const s = { auto: false, kind: "video", quality: "standard", codec: "hevc", source: "display", display: "", windowPick: "ask", mic: true, consentSay: false, consentChat: false };
    answers.pn_rec_settings = (a: unknown) => ({
      settings: { ...s, ...((a as { change?: object })?.change ?? {}) },
      presets: [{ id: "light", fps: 10, maxWidth: 1280, mbPerHour: 170 }, { id: "standard", fps: 12, maxWidth: 1920, mbPerHour: 340 }],
      audio_mb_per_hour: 43, mb_per_hour: 340, default_for_call: "off",
      consent: { en: { plain: "Pacenote listens to help me.", recorded: "This call is recorded." }, uk: { plain: "Pacenote слухає.", recorded: "Дзвінок записується." } },
    });
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    fireEvent.click(await screen.findByRole("button", { name: "Call recording" }));
    fireEvent.click(await screen.findByLabelText("Record every call"));
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_rec_settings").pop()?.args).toEqual({ change: { auto: true } }));
    fireEvent.click(screen.getByLabelText("Copy the text for the meeting chat"));
    const box = await screen.findByDisplayValue("This call is recorded.");
    fireEvent.change(box, { target: { value: "We record this call." } });
    fireEvent.blur(box);
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_rec_settings").pop()?.args).toEqual({ change: { consentRecTextEN: "We record this call." } }));
  });
});
