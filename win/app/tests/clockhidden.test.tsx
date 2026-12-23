// @vitest-environment jsdom
// PB-356 (P-22): the window's clock is a page timer. While the window is hidden nothing re-renders the app (no 1 s
// tick, and the shell's one-a-second call status waits until the window is seen again).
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
const status = (lines: number) => ({ state: "recording", title: "Weekly", file: "", startedAt: new Date().toISOString(), lines, mic: "ok", systemAudio: "ok", queueS: 0, behind: false, errors: [] });

let hidden = false;
function setHidden(h: boolean) {
  hidden = h;
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  hidden = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  answers = { pn_overview: overview, pn_key_status: false, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null } };
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("the clock while the window is hidden", () => {
  it("does not re-render the app every second, and a call status waits for the window to be seen", async () => {
    let commits = 0;
    vi.useFakeTimers({ shouldAdvanceTime: true });   // before render: the timer armed at mount is a fake one
    render(<Profiler id="app" onRender={() => { commits += 1; }}><App /></Profiler>);
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
    act(() => setHidden(true));
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    const before = commits;
    await act(async () => { handlers["pn://call-status"]?.({ payload: status(1) }); });
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    await act(async () => { handlers["pn://call-status"]?.({ payload: status(2) }); });
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(commits - before).toBeLessThanOrEqual(1);   // only the in-call flag may change, never one commit a second
    const hiddenCommits = commits;
    act(() => setHidden(false));
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(commits).toBeGreaterThan(hiddenCommits);    // the clock runs again and the last status is applied
  });
});
