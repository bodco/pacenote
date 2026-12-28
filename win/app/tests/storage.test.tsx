// @vitest-environment jsdom
// G8, G9: where a project is kept (the Mac's ProjectStoragePage and StorageSwitchWindow) over pn_sx3.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { op: string; slug: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
let push: ((e: unknown) => void) | null = null;
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_sx3" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_n: string, f: (m: { payload: unknown }) => void) => { push = (p) => f({ payload: p }); return () => {}; } }));

import { ProjectStorage, moveStopWords, planText, size } from "../src/storage";
import { translator, type Lang } from "../src/i18n";

const t = translator("en");
const calls = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === op);
afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); push = null; });

describe("where a project is kept", () => {
  it("PB-438: says why a move stopped in words with counts, never the bare code", () => {
    for (const lang of ["en", "uk"] as Lang[]) {
      const tl = translator(lang);
      const calls = moveStopWords(tl, { reason: "calls_not_synced", calls: ["2026-11-05-weekly-sync"], call_files: 2, upload: 1, fetch: 0 });
      expect(calls).toContain("2026-11-05-weekly-sync");
      expect(calls).not.toContain("storage.migrate");
      expect(calls).not.toMatch(/calls_not_synced|incomplete/);
      for (const reason of ["folder_missing", "folder_unreadable", "incomplete", "bad_op"]) {
        const w = moveStopWords(tl, { reason });
        expect(w).not.toContain("storage.migrate");
        expect(w).not.toContain(reason);
      }
      expect(tl("storage.migrate.keptHere", { n: 2 })).toContain("2");
    }
    expect(moveStopWords(t, { reason: "files_not_fetched", fetch: 3 })).toContain("files from Google Drive that did not arrive: 3");
    expect(moveStopWords(t, { reason: "calls_not_synced", calls: ["a", "b"], call_files: 5, upload: 1 }))
      .toBe("calls Pacenote could not send to the server yet: 2 (a, b); check the connection and that you are signed in; files that did not upload: 1; check the connection");
    expect(moveStopWords(t, { calls: ["a", "b", "c", "d", "e", "f"], call_files: 6 })).toContain("(a, b, c, d, e, ...)");
    expect(moveStopWords(t, { reason: "calls_not_synced", call_files: 3 })).toContain("yet: 3; check");      // no names: no empty brackets
  });

  it("PB-438: the move says the calls go first, shows their progress, and names the calls kept off the server", async () => {
    for (const lang of ["en", "uk"] as Lang[]) {
      const tl = translator(lang);
      let finish: (v: unknown) => void = () => {};
      answer = (a) => (a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", plan: { event: "dry_run", files: 3, bytes: 900 } }
        : new Promise((r) => { finish = r; }));
      render(<ProjectStorage t={tl} slug="nw" mode="local" lang={lang} />);
      fireEvent.click(screen.getAllByRole("radio")[2]!);
      expect(await screen.findByText(tl("storage.migrate.callsFirst"))).toBeTruthy();
      expect(tl("storage.migrate.callsFirst")).not.toContain("storage.migrate");
      fireEvent.click(screen.getByText(tl("storage.migrate.start")));
      await waitFor(() => expect(push).not.toBeNull());
      act(() => push!({ slug: "nw", event: { event: "register_progress", done: 1, total: 4 } }));
      expect(await screen.findByText(tl("storage.migrate.registering", { done: 1, n: 4 }))).toBeTruthy();
      await act(async () => finish({ ok: true, mode: "server_copy", answer: { state: "done", kept_calls: ["2026-11-10-orbit-private"] } }));
      const moved = (await screen.findByTestId("storage-moved")).textContent ?? "";
      expect(moved).toContain("2026-11-10-orbit-private");
      expect(moved).not.toContain("storage.migrate");
      cleanup();
    }
  });

  it("PB-438: a stopped move names the button that is here (Move this project), never Continue, and the files kept here", async () => {
    for (const lang of ["en", "uk"] as Lang[]) {
      const tl = translator(lang);
      answer = (a) => (a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", plan: { event: "dry_run", files: 3, bytes: 900 } }
        : { ok: false, mode: "local", answer: { state: "failed", reason: "files_not_uploaded", upload: 2, kept_here: 1 } });
      render(<ProjectStorage t={tl} slug="nw" mode="local" lang={lang} />);
      fireEvent.click(screen.getAllByRole("radio")[2]!);
      fireEvent.click(await screen.findByText(tl("storage.migrate.start")));
      const line = (await screen.findByText((_, el) => el?.tagName === "P" && el.className === "error")).textContent ?? "";
      expect(line).toContain(tl("storage.migrate.start"));
      expect(line).toContain(tl("storageWin.migrate.then"));
      expect(line).not.toContain(lang === "en" ? "Continue" : "Продовжити");
      expect(line).toContain(tl("storage.migrate.keptHere", { n: 1 }));
      expect(line).not.toMatch(/files_not_uploaded|incomplete/);
      cleanup();
    }
  });

  it("says what a switch does in the Mac's words", () => {
    expect(size(1536)).toBe("1.5 KB");
    expect(planText(t, "m1_to_m3", { event: "dry_run", files: 3, bytes: 2048 })).toContain("uploads 3 files (2.0 KB)");
  });

  it("checks a move to the server with a copy, then moves it with progress and the memory backfill", async () => {
    let finish: (v: unknown) => void = () => {};
    answer = (a) => (a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", plan: { event: "dry_run", files: 3, bytes: 900 } }
      : new Promise((r) => { finish = r; }));
    const changed = vi.fn();
    render(<ProjectStorage t={t} slug="nw" mode="local" onChanged={changed} />);
    expect((screen.getAllByRole("radio")[1] as HTMLInputElement).disabled).toBe(true);     // Pacenote server alone: later
    fireEvent.click(screen.getAllByRole("radio")[2]!);
    expect(await screen.findByText("Check before moving")).toBeTruthy();
    expect(calls("plan")[0]!.args).toEqual({ to: "server_copy" });
    fireEvent.click(screen.getByText("Move this project"));
    await waitFor(() => expect(push).not.toBeNull());
    act(() => { push!({ slug: "nw", event: { event: "progress", files_done: 2, files_total: 3 } }); });
    act(() => { push!({ slug: "nw", event: { event: "graph_progress", calls_done: 1, calls_total: 4 } }); });
    act(() => { push!({ slug: "other", event: { event: "progress", files_done: 9, files_total: 9 } }); });
    expect(screen.getByRole("status").textContent).toContain("Moved 2 of 3 files");
    expect(screen.getByRole("status").textContent).toContain("1 of 4 recent calls");
    await act(async () => { finish({ ok: true, mode: "server_copy", answer: { state: "done" } }); });
    expect(screen.getByRole("status").textContent).toContain("Moved. 3 files are on the Pacenote server.");
    // PB-438: the ended move says so with a check, and the check before moving is gone
    expect(screen.getByTestId("storage-moved").textContent).toContain("✓ Move done");
    expect(screen.queryByText("Check before moving")).toBeNull();
    expect(calls("start")[0]!.args).toEqual({ to: "server_copy" });
    expect(changed).toHaveBeenCalled();
  });

  it("refuses This PC only where the organization keeps projects on the server, and offers Export", async () => {
    answer = (a) => (a.op === "plan" ? { ok: true, mode: "server_copy", kind: "to_m1", refused: "org_no_local" } : { ok: true, state: "complete", missing: 2 });
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    fireEvent.click(screen.getAllByRole("radio")[0]!);
    expect((await screen.findByRole("alert")).textContent).toContain("This PC only is not available here");
    fireEvent.click(screen.getByText("Export your Pacenote data"));
    expect(await screen.findByText("2 recordings expired and are not included.")).toBeTruthy();
    expect(calls("switch")).toEqual([]);
  });
});
