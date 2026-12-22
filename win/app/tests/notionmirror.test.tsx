// @vitest-environment jsdom
// F3: Settings > Notion > Local copy, with the shell faked.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: { op?: string }) => {
    calls.push({ cmd, args });
    const a = answers[args?.op ?? ""];
    if (a instanceof Error) throw a.message;
    return a;
  },
}));

import { NotionMirrorRow, mirrorLine, type MirrorView } from "../src/NotionMirror";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
const off: MirrorView = { set_up: false, on: false, folder: "", health: "none", errors: [], last: null };
const ok: MirrorView = { set_up: true, on: true, folder: "C:\\Users\\mike\\work\\_notion", health: "ok", errors: [],
  last: { result: "OK", finished_at: 1_800_000_000, pages: 42 } };
afterEach(() => { cleanup(); calls.length = 0; });

describe("Notion local copy", () => {
  it("turns on: finds the databases and makes the first copy", async () => {
    answers = { status: off, setup: ok };
    render(<NotionMirrorRow c={ctx()} connected={true} />);
    fireEvent.click(await screen.findByRole("button", { name: "Turn on the local copy" }));
    expect(await screen.findByText(/42 pages/)).toBeTruthy();
    expect(screen.getByText(/C:\\Users\\mike\\work\\_notion/)).toBeTruthy();
    expect(calls.map((x) => (x.args as { op: string }).op)).toEqual(["status", "setup"]);
  });

  it("names the problems of the last run in plain words and waits during a call", async () => {
    answers = { status: { ...ok, health: "partial", last: { result: "PARTIAL", finished_at: 1_800_000_000 },
      errors: [{ key: "nmb.err.noAccess", args: { db: "meetings" } }] }, run: new Error("notion_mirror_busy") };
    render(<NotionMirrorRow c={ctx()} connected={true} />);
    expect(await screen.findByText(/cannot see the meetings database/)).toBeTruthy();
    expect(screen.getByTestId("mirror-line").textContent).toMatch(/1 problems in the last run/);
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText("The copy waits for the call to end.")).toBeTruthy();
  });

  it("needs Notion connected and reads a missing work folder", async () => {
    answers = { status: off, setup: { ...off, error: "no_work_folder" } };
    const { unmount } = render(<NotionMirrorRow c={ctx()} connected={false} />);
    expect((await screen.findByRole("button", { name: "Turn on the local copy" }) as HTMLButtonElement).disabled).toBe(true);
    unmount();
    render(<NotionMirrorRow c={ctx()} connected={true} />);
    fireEvent.click(await screen.findByRole("button", { name: "Turn on the local copy" }));
    expect(await screen.findByText(/no work folder yet/)).toBeTruthy();
    expect(mirrorLine(t, { ...off, last: { result: "SKIPPED" }, health: "skipped" })).toMatch(/did not start/);
    expect(mirrorLine(t, off)).toBe(t("nmb.notRunYet"));
  });
});
