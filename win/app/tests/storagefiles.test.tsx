// @vitest-environment jsdom
// G8: "Not uploaded" (the project's sync exclusions) and the copy's removed list in Settings > Projects (the Mac's
// ProjectStoragePage and OwnFilesView), over pn_sx3's local ops.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { op: string; slug: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const heard: Record<string, (p: unknown) => void> = {};
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_sx3" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (n: string, f: (m: { payload: unknown }) => void) => { heard[n] = (p) => f({ payload: p }); return () => {}; } }));

import { CopyFiles, Exclusions, type Excl } from "../src/storagefiles";
import { translator } from "../src/i18n";

const t = translator("en");
const ops = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === op);
const DEF: Excl = { patterns: [".git/", "node_modules/"], archive_exts: [".zip"], exclude_archive_mb: 50, exclude_file_mb: 200 };
afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); });

describe("Not uploaded", () => {
  it("lists the patterns and sends each change to the core, saying when the server keeps what already matches", async () => {
    let cur: Excl = { ...DEF };
    answer = (a) => {
      const x = a.args;
      if (x.action === "get") return { ok: true, exclusions: cur, defaults: true, folders: ["exports", "aws-logs"] };
      if (x.action === "add") cur = { ...cur, patterns: [...cur.patterns, String(x.pattern)] };
      if (x.action === "remove") cur = { ...cur, patterns: cur.patterns.filter((p) => p !== x.pattern) };
      if (x.action === "folder") cur = { ...cur, patterns: [...cur.patterns, `/${String(x.folder)}/`] };
      if (x.action === "limit") cur = { ...cur, [x.which === "file" ? "exclude_file_mb" : "exclude_archive_mb"]: x.mb as number | null };
      return { ok: true, exclusions: cur, defaults: false, changed: true, uncounted: x.action === "add" };
    };
    render(<Exclusions t={t} slug="acme" />);
    expect(await screen.findByText("node_modules/")).toBeTruthy();
    expect(screen.getByText(/stay on this PC/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Restore defaults" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox", { name: "Add pattern" }), { target: { value: " *.csv " } });
    fireEvent.click(screen.getByRole("button", { name: "Add pattern" }));
    expect(await screen.findByText("*.csv")).toBeTruthy();
    expect(ops("exclusions")[1]!.args).toEqual({ action: "add", pattern: "*.csv" });
    expect(screen.getByRole("status").textContent).toContain("Pacenote removes nothing from the server here");
    fireEvent.change(screen.getByRole("combobox", { name: "Add folder" }), { target: { value: "exports" } });
    expect(await screen.findByText("/exports/")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove *.csv" }));
    await waitFor(() => expect(screen.queryByText("*.csv")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "file +10" }));
    expect(await screen.findByText(/Skip files larger than 210 MB/)).toBeTruthy();
    fireEvent.click(screen.getAllByRole("checkbox")[1]!);                 // the archive limit off
    await waitFor(() => expect(ops("exclusions").at(-1)!.args).toEqual({ action: "limit", which: "archive", mb: null }));
    expect(await screen.findByText(/Skip archives larger than - MB/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Restore defaults" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("a list that could not be saved says so and keeps what was shown", async () => {
    answer = (a) => a.args.action === "get" ? { ok: true, exclusions: DEF, defaults: true, folders: [] } : { ok: false, error: "not_saved", exclusions: DEF };
    render(<Exclusions t={t} slug="acme" />);
    fireEvent.change(await screen.findByRole("textbox", { name: "Add pattern" }), { target: { value: "x/" } });
    fireEvent.click(screen.getByRole("button", { name: "Add pattern" }));
    expect((await screen.findByRole("status")).textContent).toBe("The list could not be saved. Nothing changed.");
    expect(screen.queryByText("x/")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();                    // no folders, no Add folder
  });
});

describe("the copy's removed files", () => {
  it("shows the restore notice and the removed files, Keep takes one off, and the watcher's pass updates the list", async () => {
    let removed = ["b.txt", "notes/a.txt"];
    let notices = [{ file: "brief.md", days: 30 }];
    answer = (a) => {
      if (a.op === "own_keep") removed = removed.filter((r) => r !== a.args.rel);
      if (a.op === "notice_dismiss") notices = [];
      return { ok: true, removed, notices };
    };
    render(<CopyFiles t={t} slug="acme" />);
    expect(await screen.findByText(/brief\.md was changed outside Pacenote/)).toBeTruthy();
    expect(screen.getByText("Removed from your folder, still on the server")).toBeTruthy();
    expect(screen.queryByText("Delete from server")).toBeNull();          // nothing here deletes from the server
    fireEvent.click(screen.getAllByRole("button", { name: "Keep" })[0]!);
    await waitFor(() => expect(screen.queryByText("b.txt")).toBeNull());
    expect(ops("own_keep")[0]!.args).toEqual({ rel: "b.txt" });
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    await waitFor(() => expect(screen.queryByText(/brief\.md was changed/)).toBeNull());
    act(() => heard["pn://sx3-copy"]!({ slug: "other", copy: { removed: ["z.txt"], notices: [] } }));
    expect(screen.queryByText("z.txt")).toBeNull();
    act(() => heard["pn://sx3-copy"]!({ slug: "acme", copy: { removed: [], notices: [] } }));
    await waitFor(() => expect(screen.queryByText("notes/a.txt")).toBeNull());
    expect(screen.queryByText("Removed from your folder, still on the server")).toBeNull();
  });
});
