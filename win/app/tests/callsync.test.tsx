// @vitest-environment jsdom
// W15 (parity C10): the call page's Server line (the Mac's ServerSyncRow) over pn_call_sync.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  const a = answers[cmd];
  return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { ServerSyncRow, syncText } from "../src/callsync";
import { translator } from "../src/i18n";

const t = translator("en");
const report = vi.fn();

afterEach(() => { cleanup(); invoke.mockClear(); for (const k of Object.keys(answers)) delete answers[k]; });

describe("the Server line", () => {
  it("is not shown when the call's project does not sync", async () => {
    answers.pn_call_sync = { ok: true, status: { kind: "waiting" }, syncs: false };
    render(<ServerSyncRow t={t} lang="en" id="a.app.md" report={report} />);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_sync", { id: "a.app.md", op: "status" }));
    expect(screen.queryByTestId("server-sync")).toBeNull();
  });

  it("tells the call page where the call is on the server, and nothing when it is not there", async () => {
    const at = vi.fn();
    answers.pn_call_sync = { ok: true, status: { kind: "synced" }, syncs: true, can_delete: true, state: { callID: "c-1", orgID: "org-a" } };
    render(<ServerSyncRow t={t} lang="en" id="a.app.md" report={report} onServer={at} />);
    await waitFor(() => expect(at).toHaveBeenCalledWith({ id: "c-1", org: "org-a" }));
    cleanup();
    answers.pn_call_sync = { ok: true, status: { kind: "deletedElsewhere" }, syncs: true, can_delete: false, state: { callID: "c-1", orgID: "org-a" } };
    render(<ServerSyncRow t={t} lang="en" id="a.app.md" report={report} onServer={at} />);
    await waitFor(() => expect(at).toHaveBeenLastCalledWith(null));
  });

  it("sends what changed when the page opens, and says so only by its state", async () => {
    answers.pn_call_sync = (a: unknown) => (a as { op: string }).op === "status"
      ? { ok: true, status: { kind: "waiting" }, syncs: true } : { ok: true, status: { kind: "synced", at: "2026-12-04T10:30:00Z" } };
    render(<ServerSyncRow t={t} lang="en" id="a.app.md" report={report} />);
    expect(await screen.findByText(/Pacenote server: synced/)).toBeTruthy();
    cleanup();
    invoke.mockClear();
    answers.pn_call_sync = { ok: true, status: { kind: "skipped" }, syncs: true };      // Don't sync this call stays so
    render(<ServerSyncRow t={t} lang="en" id="a.app.md" report={report} />);
    await screen.findByTestId("server-sync");
    expect(invoke.mock.calls.map((c) => (c[1] as { op: string }).op)).toEqual(["status"]);
  });

  it("says waiting with Sync now, then synced with Don't sync this call", async () => {
    let sent = 0;
    answers.pn_call_sync = (a: unknown) => (a as { op: string }).op === "status" || !sent++
      ? { ok: true, status: { kind: "waiting" }, syncs: true }
      : { ok: true, status: { kind: "synced", at: "2026-12-04T10:30:00Z" }, sent: ["call", "summary"] };
    render(<ServerSyncRow t={t} lang="en" id="a.app.md" report={report} />);
    expect((await screen.findByTestId("server-sync")).textContent).toContain("Not synced yet");
    await waitFor(() => expect(sent).toBe(1));
    fireEvent.click(screen.getByText("Sync now"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_sync", { id: "a.app.md", op: "sync" }));
    expect((await screen.findByText(/Pacenote server: synced/))).toBeTruthy();
    fireEvent.click(screen.getByText("Don't sync this call"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_sync", { id: "a.app.md", op: "skip" }));
  });

  it("names a missing sign-in and the other states as the Mac", () => {
    expect(syncText(t, { kind: "failed", error: "not_signed_in" }, "en")).toBe("Not synced, Sign in under Account first.");
    expect(syncText(t, { kind: "deletedElsewhere" }, "en")).toBe("Deleted on another device");
    expect(syncText(t, { kind: "skipped" }, "en")).toBe("This call is not synced");
    expect(syncText(t, { kind: "synced" }, "en")).toBe("Synced");
  });
});
