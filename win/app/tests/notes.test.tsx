// @vitest-environment jsdom
// C3 (notes view: Copy, Save as Markdown) and H12 (the window language, saved, sent to the call) in the window.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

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

const row = { id: "2026-12-16-2121-weekly.app.md", title: "Weekly sync with Mike", date: "2026-12-16", time: "21:21", minutes: 34, hasNotes: true };
const openNotes = async (label = "Open the call Weekly sync with Mike") => {
  answers.pn_calls_list = [row];
  answers.pn_call_page = { title: "Weekly sync with Mike", start: "2026-12-16 21:21", lines: [], tips: [], quality: null };
  answers.pn_call_notes = "# Weekly sync\n- **Emily** sends the plan";
  localStorage.setItem("pn.firstrun.done", "1");
  render(<App />);
  fireEvent.click(await screen.findByLabelText(label));
  await screen.findByTestId("notes-body");
};

describe("notes view (C3)", () => {
  it("copies the Markdown of the notes, not the drawn text", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await openNotes();
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(await within(screen.getByTestId("notes-note")).findByText("Copied")).toBeTruthy();
    expect(writeText).toHaveBeenCalledWith("# Weekly sync\n- **Emily** sends the plan");
  });

  it("a refused clipboard gives a plain lead", async () => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: async () => { throw new Error("denied"); } }, configurable: true });
    document.execCommand = () => false;
    await openNotes();
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect((await within(screen.getByTestId("notes-note")).findByText("Could not copy the notes."))).toBeTruthy();
  });

  it("Save as Markdown asks the shell by id only and says where it went", async () => {
    answers.pn_notes_save = "Weekly notes.md";
    await openNotes();
    fireEvent.click(screen.getByRole("button", { name: "Save as Markdown" }));
    expect(await within(screen.getByTestId("notes-note")).findByText("Saved Weekly notes.md")).toBeTruthy();
    expect(calls.find((c) => c.cmd === "pn_notes_save")?.args).toEqual({ id: row.id });
  });

  it("a cancelled Save dialog says nothing, a failed save gives a plain lead", async () => {
    answers.pn_notes_save = null;
    await openNotes();
    fireEvent.click(screen.getByRole("button", { name: "Save as Markdown" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_notes_save")).toBe(true));
    expect(screen.getByTestId("notes-note").textContent).toBe("");
    answers.pn_notes_save = new Error("Access is denied. (os error 5)");
    fireEvent.click(screen.getByRole("button", { name: "Save as Markdown" }));
    expect(await within(screen.getByTestId("notes-note")).findByText("Could not save the notes.")).toBeTruthy();
  });

  it("the actions speak Ukrainian with the Mac's words", async () => {
    localStorage.setItem("pn.lang", "uk");
    await openNotes("Відкрити дзвінок Weekly sync with Mike");
    expect(screen.getByRole("button", { name: "Копіювати" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Зберегти як Markdown" })).toBeTruthy();
  });
});

describe("window language (H12)", () => {
  it("the picker switches the window, is saved and goes to the call as ui_lang", async () => {
    answers.pn_call_start = null;
    answers.pn_set_lang = null;
    localStorage.setItem("pn.firstrun.done", "1");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Settings" }));
    fireEvent.change(await screen.findByLabelText(/Language of the window/), { target: { value: "uk" } });
    expect(localStorage.getItem("pn.lang")).toBe("uk");
    expect(await screen.findByRole("heading", { name: "Мова інтерфейсу" })).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_set_lang" && (c.args as { lang: string }).lang === "uk")).toBe(true));
    // Home is the Day item of the side menu (PB-449, the Mac's Daybook names).
    fireEvent.click(screen.getByRole("button", { name: "День" }));
    expect(await screen.findByRole("heading", { name: "Останні дзвінки" })).toBeTruthy();
  });
});
