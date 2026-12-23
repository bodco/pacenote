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

import { ProjectStorage, planText, size } from "../src/storage";
import { translator } from "../src/i18n";

const t = translator("en");
const calls = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === op);
afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); push = null; });

describe("where a project is kept", () => {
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
    expect(calls("start")[0]!.args).toEqual({ to: "server_copy" });
    expect(changed).toHaveBeenCalled();
  });

  it("says the project's calls are sent with the move, and names a call the move left", async () => {
    answer = (a) => (a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", unsynced_calls: 2, plan: { event: "dry_run", files: 3, bytes: 900 } }
      : { ok: false, mode: "local", answer: { state: "incomplete" },
        calls_left: [{ call: "2026-12-21-1015-orbit-kickoff.app.md", why: "skipped" }, { call: "2026-12-22-0930-orbit-review.app.md", why: "offline" }] });
    render(<ProjectStorage t={t} slug="nw" mode="local" />);
    fireEvent.click(screen.getAllByRole("radio")[2]!);
    expect(await screen.findByText(/2 calls of this project are not on the Pacenote server yet/)).toBeTruthy();
    expect(screen.getByText(/Sync to Pacenote server stays off/)).toBeTruthy();
    fireEvent.click(screen.getByText("Move this project"));
    expect(await screen.findByText(/2026-12-21-1015-orbit-kickoff: marked not to sync/)).toBeTruthy();
    expect(screen.getByText(/2026-12-22-0930-orbit-review: offline/)).toBeTruthy();
    expect(screen.getAllByRole("status").map((e) => e.textContent).join(" ")).toContain("Nothing was removed from this PC");
  });

  it("says nothing about calls when every call is on the server already", async () => {
    answer = () => ({ ok: true, mode: "local", kind: "m1_to_m3", unsynced_calls: 0, plan: { event: "dry_run", files: 3, bytes: 900 } });
    render(<ProjectStorage t={t} slug="nw" mode="local" />);
    fireEvent.click(screen.getAllByRole("radio")[2]!);
    expect(await screen.findByText("Check before moving")).toBeTruthy();
    expect(screen.queryByText(/not on the Pacenote server yet/)).toBeNull();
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
