// @vitest-environment jsdom
// PB-356 (P-22): the window's clock is a page timer. While the window is hidden nothing re-renders the app: no 1 s
// tick, and the shell's one-a-second call status waits until the window is seen again. The checks measure the steady
// state (an idle window, and a call that is already on screen); entering a call may commit a few times once (the call
// screen and its languages load), which is not a re-render every second.
import { Profiler } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";

let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, _args?: unknown) => {
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  return answers[cmd];
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a as never) }));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => { handlers[name] = h; return () => {}; },
}));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const status = (lines: number) => ({ state: "recording", title: `Weekly ${lines}`, file: "", startedAt: new Date().toISOString(), lines, mic: "ok", systemAudio: "ok", queueS: 0, behind: false, errors: [] });

let hidden = false;
function setHidden(h: boolean) {
  hidden = h;
  document.dispatchEvent(new Event("visibilitychange"));
}

let commits = 0;
async function mount() {
  vi.useFakeTimers({ shouldAdvanceTime: true });   // before render: the timer armed at mount is a fake one
  render(<Profiler id="app" onRender={() => { commits += 1; }}><App /></Profiler>);
  expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
  await act(async () => { await vi.advanceTimersByTimeAsync(1500); });   // the start's loads settle
}
async function statusEverySecond(from: number, n: number) {
  for (let i = 0; i < n; i++) {
    await act(async () => { handlers["pn://call-status"]?.({ payload: status(from + i) }); });
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  }
}

beforeEach(() => {
  hidden = false;
  commits = 0;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  answers = { pn_overview: overview, pn_key_status: false, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null } };
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("the clock while the window is hidden", () => {
  it("an idle hidden window does not commit for 10 seconds, and the clock runs again when it is seen", async () => {
    await mount();
    act(() => setHidden(true));
    const before = commits;
    for (let i = 0; i < 10; i++) await act(async () => { await vi.advanceTimersByTimeAsync(1000); });   // one act a second: a tick would be its own commit
    expect(commits - before).toBe(0);
    act(() => setHidden(false));
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(commits).toBeGreaterThan(before);
  });

  it("in a call, a hidden window ignores the status a second until it is seen, then shows the last one", async () => {
    await mount();
    await statusEverySecond(1, 3);   // the call is on screen and settled while the window is seen
    act(() => setHidden(true));
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    const before = commits;
    await statusEverySecond(4, 10);
    expect(commits - before).toBe(0);
    expect(screen.getByRole("heading", { name: "Weekly 3" })).toBeTruthy();   // nothing was applied while hidden
    act(() => setHidden(false));
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(commits).toBeGreaterThan(before);
    expect(screen.getByRole("heading", { name: "Weekly 13" })).toBeTruthy();  // the last status, at once
  });

  it("a call that starts while the window is hidden settles, then commits nothing a second", async () => {
    await mount();
    act(() => setHidden(true));
    await act(async () => { handlers["pn://call-status"]?.({ payload: status(1) }); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });   // entering the call: its screen and languages load once
    const before = commits;
    await statusEverySecond(2, 10);
    expect(commits - before).toBe(0);
    act(() => setHidden(false));
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(screen.getByRole("heading", { name: "Weekly 11" })).toBeTruthy();
  });
});
