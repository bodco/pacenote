// @vitest-environment jsdom
// G8, G9: where a project is kept (the Mac's ProjectStoragePage and StorageSwitchWindow) over pn_sx3.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { readFileSync } from "node:fs";

type Args = { op: string; slug: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
let push: ((e: unknown) => void) | null = null;
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_sx3" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_n: string, f: (m: { payload: unknown }) => void) => { push = (p) => f({ payload: p }); return () => {}; } }));

import { ProjectStorage, callLeftText, moveStopWords, planText, size } from "../src/storage";
import { translator, type Lang } from "../src/i18n";

const t = translator("en");
const tUk = translator("uk");
const calls = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === op);
afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); push = null; });

describe("where a project is kept", () => {
  it("G8: What the server keeps lists the calls that still have files there, and asks nothing else", async () => {
    answer = (a) => (a.op === "server_objects" ? { ok: true, objects: 3, others: 1,
      calls: { "2026-12-23-1000-delete-test-a": [{ id: "01efa014", kind: "work_archive" }, { id: "0aa", kind: "notes" }] } } : { ok: true });
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    fireEvent.click(screen.getByRole("button", { name: "What the server keeps" }));
    expect(await screen.findByText("2026-12-23-1000-delete-test-a: 2 files")).toBeTruthy();
    expect(screen.getByText("Other files of the project: 1")).toBeTruthy();
    expect(calls("server_objects")[0]!.args).toEqual({});
    answer = () => ({ ok: true, objects: 0, others: 0, calls: {} });
    fireEvent.click(screen.getByRole("button", { name: "What the server keeps" }));
    expect(await screen.findByText("No call of this project is on the server.")).toBeTruthy();
    answer = () => ({ ok: false, error: "not_on_server" });
    fireEvent.click(screen.getByRole("button", { name: "What the server keeps" }));
    expect(await screen.findByText("The server has no copy of this project.")).toBeTruthy();
  });

  it("G8 (QA 2026-12-23): each storage choice is a line of its own, never a section with a line across the text", () => {
    render(<ProjectStorage t={t} slug="nw" mode="local" />);
    for (const m of ["local", "server", "server_copy"]) {
      const row = screen.getByTestId(`storage-option-${m}`);
      expect(row.className).toBe("option");
      expect(row.querySelector("input[type=radio]")).toBeTruthy();
    }
    const css = readFileSync("src/app.css", "utf8");
    expect(css).toMatch(/label\.option \{ display: block;/);
    expect(css).not.toMatch(/label\.option[^}]*border/);
  });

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

  it("QA live (53ddc1eb): names expired recordings only when there are any, never the count of all files", () => {
    expect(planText(t, "to_m1", { event: "switch_plan", files: 4, bytes: 2048, expired: 0 })).not.toContain("expired");
    expect(planText(t, "to_m1", { event: "switch_plan", files: 4, bytes: 2048, expired: 1 })).toContain("cannot be downloaded: 1.");
  });

  it("QA live (53ddc1eb): a move the app's exit cut is offered again, and the files that wait are named", async () => {
    answer = (a) => (a.op === "status" ? { ok: true, move_to: "server_copy", waiting: 3 } : a.op === "plan" ? { ok: true, kind: "m1_to_m3", plan: { event: "dry_run", files: 3, bytes: 9 } } : { ok: true });
    const { unmount } = render(<ProjectStorage t={t} slug="nw" mode="local" />);
    expect((await screen.findByTestId("storage-move-left")).textContent).toContain("nothing was deleted");
    expect(screen.queryByTestId("storage-waiting")).toBeNull();
    fireEvent.click(screen.getByText("Continue"));
    expect(await screen.findByText("Check before moving")).toBeTruthy();
    expect(calls("plan")[0]!.args).toEqual({ to: "server_copy" });
    unmount();
    render(<ProjectStorage t={t} slug="nw" mode="server" />);
    expect((await screen.findByTestId("storage-waiting")).textContent).toContain("3");
    fireEvent.click(await screen.findByText("Not now"));
    expect(screen.queryByTestId("storage-move-left")).toBeNull();
    expect(calls("move_drop").length).toBe(1);
  });

  it("checks a move to the server with a copy, then moves it with progress and the memory backfill", async () => {
    let finish: (v: unknown) => void = () => {};
    answer = (a) => (a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", plan: { event: "dry_run", files: 3, bytes: 900 } }
      : new Promise((r) => { finish = r; }));
    const changed = vi.fn();
    render(<ProjectStorage t={t} slug="nw" mode="local" onChanged={changed} />);
    expect((screen.getAllByRole("radio")[1] as HTMLInputElement).disabled).toBe(false);    // Pacenote server alone, as on the Mac
    expect(screen.queryByText(t("storageWin.m2Later"))).toBeNull();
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
    // PB-438 review: every reason in words with what to do, never the bare code
    expect(screen.getByText(/2026-12-22-0930-orbit-review: the server could not be reached, check the connection and press Continue/)).toBeTruthy();
    expect(screen.getAllByRole("status").map((e) => e.textContent).join(" ")).toContain("Nothing was removed from this PC");
  });

  it("names a refused, a too large and an unknown call reason with what to do, in English and Ukrainian", () => {
    for (const tl of [t, tUk]) {
      for (const why of ["refused", "too_large", "quota", "call", "state_unreadable", "update_required", "not_registered", "some_new_code"]) {
        const text = callLeftText(tl, { call: "2026-12-21-1015-orbit-kickoff.app.md", why });
        expect(text.startsWith("2026-12-21-1015-orbit-kickoff: ")).toBe(true);
        expect(text).not.toContain("storageWin.");
        expect(text).not.toBe(`2026-12-21-1015-orbit-kickoff: ${why}`);
      }
    }
    expect(callLeftText(t, { call: "a.app.md", why: "refused" })).toContain("Don't sync");
    expect(callLeftText(t, { call: "a.app.md", why: "too_large" })).toContain("Don't sync");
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

  it("PB-331: a project the organization keeps in its mode says so, offers only that mode, and a refused move says why", async () => {
    answer = (a) => a.op === "org_mode" ? { ok: true, org_mode: "server_copy", may_set: false, org_name: "Northwind" }
      : a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", refused: "org_mode", org_mode: "server_copy" } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="local" />);
    expect((await screen.findByTestId("storage-org-line")).textContent).toBe("Northwind keeps this project in Pacenote server and a copy on this PC for everyone.");
    const [m1, m2, m3] = screen.getAllByRole("radio") as HTMLInputElement[];
    expect([m1!.disabled, m2!.disabled, m3!.disabled]).toEqual([false, true, false]);
    fireEvent.click(m3!);
    expect((await screen.findByRole("alert")).textContent).toBe("Northwind keeps this project in Pacenote server and a copy on this PC for everyone.");
    expect(calls("start")).toEqual([]);
  });

  it("PB-455: a person who may set the organization's mode gets every mode, and choosing the current one sets it for everyone", async () => {
    answer = (a) => a.op === "org_mode" ? { ok: true, org_mode: "server", may_set: true, org_name: "Northwind" }
      : a.op === "set_org_mode" ? { ok: true, org_mode: a.args.to, mode: a.args.to } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    expect((await screen.findByTestId("storage-org-line")).textContent).toBe("Your choice here applies to everyone in Northwind.");
    expect((screen.getAllByRole("radio") as HTMLInputElement[]).map((r) => r.disabled)).toEqual([false, false, false]);
    fireEvent.click(screen.getAllByRole("radio")[2]!);                 // the project's own mode: no move, the organization's mode
    await waitFor(() => expect(calls("set_org_mode")).toHaveLength(1));
    expect(calls("set_org_mode")[0]!.args).toEqual({ to: "server_copy" });
    expect(calls("plan")).toEqual([]);
    expect((await screen.findByTestId("storage-org-saved")).textContent).toBe(t("storageWin.orgModeSaved"));
    fireEvent.click(screen.getAllByRole("radio")[2]!);                 // already the organization's: nothing to send again
    expect(calls("set_org_mode")).toHaveLength(1);
  });

  it("PB-455: a refused write of the organization's mode says so and can be chosen again", async () => {
    let ok = false;
    answer = (a) => a.op === "org_mode" ? { ok: true, org_mode: null, may_set: true, org_name: "Northwind" }
      : a.op === "set_org_mode" ? (ok ? { ok: true, org_mode: "server_copy" } : { ok: false, error: "org_mode_not_saved" }) : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    await screen.findByTestId("storage-org-line");
    fireEvent.click(screen.getAllByRole("radio")[2]!);
    expect((await screen.findByRole("alert")).textContent).toBe(t("storageWin.orgModeNotSaved"));
    ok = true;
    fireEvent.click(screen.getAllByRole("radio")[2]!);
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(calls("set_org_mode")).toHaveLength(2);
  });

  it("PB-455: a done switch by that person sets it for everyone; the move stays done when the server did not take it", async () => {
    const plan = { ok: true, mode: "server_copy", kind: "m3_to_m2", plan: { plan_id: "p1", blockers: [], files: 0 } };
    answer = (a) => a.op === "org_mode" ? { ok: true, org_mode: "server_copy", may_set: true, org_name: "Northwind" }
      : a.op === "plan" ? plan : a.op === "switch" ? { ok: true, org_set: false, answer: { state: "done" } } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    await screen.findByTestId("storage-org-line");
    fireEvent.click(screen.getAllByRole("radio")[1]!);
    fireEvent.click(await screen.findByRole("button", { name: t("storage.switch.confirm") }));
    await waitFor(() => expect(calls("switch")).toHaveLength(1));
    expect((await screen.findByTestId("storage-org-unsaved")).textContent).toBe(t("storageWin.orgModeNotSaved"));
    expect(screen.queryByTestId("storage-org-saved")).toBeNull();
  });

  it("PB-331: without an organization mode nothing is limited or said", async () => {
    answer = (a) => a.op === "org_mode" ? { ok: true, org_mode: null, may_set: false, org_name: "" } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    await waitFor(() => expect(calls("org_mode")).toHaveLength(1));
    expect(screen.queryByTestId("storage-org-line")).toBeNull();
    expect((screen.getAllByRole("radio")[0] as HTMLInputElement).disabled).toBe(false);
  });

  it("PB-331: when the organization's mode cannot be read, nothing moves and the card says to try again", async () => {
    answer = (a) => a.op === "org_mode" ? { ok: true, org_mode: null, unknown: true, may_set: false, org_name: "Northwind" }
      : a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", refused: "org_mode_unknown" } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="local" />);
    await waitFor(() => expect(calls("org_mode")).toHaveLength(1));
    fireEvent.click(screen.getAllByRole("radio")[2]!);
    expect((await screen.findByRole("alert")).textContent).toBe(t("storageWin.orgModeUnknown"));
    expect(calls("start")).toEqual([]);
  });

  it("QA live (0.36.1): a refused check says why: calls still waiting here, or not knowable now", async () => {
    let blockers = ["pending_here"];
    answer = (a) => a.op === "plan" ? { ok: true, mode: "server_copy", kind: "to_m1", plan: { plan_id: "p", blockers } } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    fireEvent.click(screen.getAllByRole("radio")[0]!);
    expect((await screen.findByRole("alert")).textContent).toContain("calls of this project still wait on this PC");
    cleanup();
    blockers = ["pending_unknown"];
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    fireEvent.click(screen.getAllByRole("radio")[0]!);
    expect((await screen.findByRole("alert")).textContent).toContain("could not tell whether files of this project still wait");
    cleanup();
    blockers = ["call_unfinished", "pending_here"];                     // review of 18e09be9: a call not done here yet
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    fireEvent.click(screen.getAllByRole("radio")[0]!);
    expect((await screen.findByRole("alert")).textContent).toContain("a call of this project is not finished on this PC yet");
    expect(calls("switch")).toEqual([]);
  });

  it("QA live (0.36.1): a switch that waits for the server's backup copy says so", async () => {
    answer = (a) => a.op === "plan" ? { ok: true, mode: "server_copy", kind: "m3_to_m2", plan: { plan_id: "p", blockers: [], files: 3 } }
      : a.op === "switch" ? { ok: false, mode: "server_copy", answer: { state: "waiting", reason: "no_backup_copy" } } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="server_copy" />);
    fireEvent.click(screen.getAllByRole("radio")[1]!);
    fireEvent.click(await screen.findByRole("button", { name: /Switch|Move|Change/ }));
    expect(await screen.findByText(/waits for the Pacenote server's backup copy/)).toBeTruthy();
  });

  it("QA live (0.36.1): a move that stops says why in words, never a raw code", async () => {
    let reason = "incomplete";
    answer = (a) => a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m3", plan: { event: "dry_run", files: 2, bytes: 400 } }
      : a.op === "start" ? { ok: false, mode: "local", answer: { state: "failed", reason, pending: 2, flagged: 0 } } : { ok: true };
    const stop = async () => {
      render(<ProjectStorage t={t} slug="nw" mode="local" />);
      fireEvent.click(screen.getAllByRole("radio")[2]!);
      fireEvent.click(await screen.findByText("Move this project"));
      return (await screen.findByText(/The move stopped|Not now/)).textContent!;
    };
    expect(await stop()).toContain("files not sent to the Pacenote server: 2");
    cleanup();
    reason = "quota";
    expect(await stop()).toContain("storage on the Pacenote server is full");
    cleanup();
    reason = "graph_ingest_mismatch";
    expect(await stop()).toContain("an unexpected error (graph_ingest_mismatch)");
    cleanup();
    reason = "busy";
    expect(await stop()).toContain("another change of this project is still running");
  });

  it("G8: a project moves to Pacenote server alone after its check, as on the Mac", async () => {
    answer = (a) => a.op === "plan" ? { ok: true, mode: "local", kind: "m1_to_m2", plan: { event: "dry_run", files: 2, bytes: 400 } }
      : a.op === "start" ? { ok: true, mode: "server", answer: { state: "done" } } : { ok: true };
    render(<ProjectStorage t={t} slug="nw" mode="local" />);
    fireEvent.click(screen.getAllByRole("radio")[1]!);
    expect(await screen.findByText("Check before moving")).toBeTruthy();
    expect(calls("plan")[0]!.args).toEqual({ to: "server" });
    fireEvent.click(screen.getByText("Move this project"));
    await waitFor(() => expect(calls("start")[0]!.args).toEqual({ to: "server" }));
  });
});
