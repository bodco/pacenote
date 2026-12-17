// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (a instanceof Error) throw a.message;
  return a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};

beforeEach(() => {
  calls.length = 0;
  localStorage.clear();
  answers = { pn_overview: overview, pn_key_status: false, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null } };
});
afterEach(cleanup);

describe("first run", () => {
  it("opens the guide on a new install and walks to Home, skipping what this build lacks", async () => {
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Welcome to Pacenote" })).toBeTruthy();
    fireEvent.click(screen.getByText("Next")); // engine
    await screen.findByRole("heading", { name: "Speech engine" });
    fireEvent.click(screen.getByText("Next")); // speed
    fireEvent.click(screen.getByText("Next")); // mic
    await screen.findByRole("heading", { name: "Microphone" });
    fireEvent.click(screen.getByText("Check the microphone"));
    expect((await screen.findByTestId("mic-unavailable")).textContent).toBe("Not available in this build");
    fireEvent.click(screen.getByText("Open privacy settings"));
    await waitFor(() => expect(screen.getAllByText("Not available in this build").length).toBe(2));
    fireEvent.click(screen.getByText("Next")); // key
    fireEvent.click(screen.getByText("Skip"));
    fireEvent.click(await screen.findByText("Open Home"));
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
    expect(localStorage.getItem("pn.firstrun.done")).toBe("1");
  });

  it("uses the mic check when this build has it", async () => {
    answers.pn_mic_check = { ok: true };
    localStorage.setItem("pn.firstrun.step", "3");
    render(<App />);
    fireEvent.click(await screen.findByText("Check the microphone"));
    expect((await screen.findByTestId("mic-result")).textContent).toBe("The microphone works.");
  });

  it("resumes where it stopped, and a finished guide opens Home", async () => {
    localStorage.setItem("pn.firstrun.step", "4");
    const first = render(<App />);
    expect(await screen.findByRole("heading", { name: "Claude API key" })).toBeTruthy();
    first.unmount();
    localStorage.setItem("pn.firstrun.done", "1");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
  });
});

describe("Home and Settings", () => {
  beforeEach(() => localStorage.setItem("pn.firstrun.done", "1"));

  it("starts a call with the chosen interface language", async () => {
    localStorage.setItem("pn.lang", "uk");
    render(<App />);
    const input = await screen.findByLabelText("Назва дзвінка");
    fireEvent.change(input, { target: { value: "Weekly sync with Mike" } });
    answers.pn_call_start = null;
    fireEvent.click(screen.getByText("Почати дзвінок", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    const start = calls.find((c) => c.cmd === "pn_call_start");
    expect(start?.args).toEqual({ args: { title: "Weekly sync with Mike", meLang: "uk", uiLang: "uk" } });
    expect(document.documentElement.lang).toBe("uk");
    expect(calls.some((c) => c.cmd === "pn_set_lang")).toBe(true);
  });

  it("lists recent calls and shows the notes as safe text, never as HTML", async () => {
    answers.pn_calls_list = [{ id: "2026-12-16-2121-weekly.app.md", title: "Weekly sync with Mike", date: "2026-12-16", time: "21:21", minutes: 34, hasNotes: true }];
    answers.pn_call_notes = "# Notes\n- <script>window.__x=1</script>\n- <img src=x onerror=\"window.__x=1\">\n- [click](javascript:alert(1))\n- **Emily** sends the plan";
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the notes of Weekly sync with Mike"));
    const body = await screen.findByTestId("notes-body");
    expect(body.querySelector("script, img, a")).toBeNull();
    expect(body.textContent).toContain("<script>window.__x=1</script>");
    expect(body.textContent).toContain("click (javascript:alert(1))");
    expect(body.querySelector("strong")?.textContent).toBe("Emily");
    expect((window as unknown as { __x?: number }).__x).toBeUndefined();
    expect(calls.find((c) => c.cmd === "pn_call_notes")?.args).toEqual({ id: "2026-12-16-2121-weekly.app.md" });
  });

  it("settings: engine controls say 'Not available in this build' when the commands are missing, no error", async () => {
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    expect((await screen.findByTestId("engine-unavailable")).textContent).toBe("Not available in this build");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("C:\\data")).toBeTruthy();
  });

  it("settings: shows the engine and removes it when the commands exist", async () => {
    answers.pn_engine_info = { installed: true, version: "1.2", sizeBytes: 640_000_000 };
    answers.pn_engine_remove = null;
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    expect(await screen.findByText(/Installed\. Version 1\.2\. 640 MB on disk\./)).toBeTruthy();
    fireEvent.click(screen.getByText("Remove the speech engine"));
    fireEvent.click(screen.getByText("Remove", { selector: ".danger" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_engine_remove")).toBe(true));
    expect(await screen.findByText("The speech engine was removed.")).toBeTruthy();
  });
});
