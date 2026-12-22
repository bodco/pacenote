// @vitest-environment jsdom
// W15 (parity H10): Settings > Data folder: the folder now, a move asked for the next start, Restart now, the result.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const base = { current: "C:\\Users\\Mike\\AppData\\Roaming\\LiveTips", default: "C:\\Users\\Mike\\AppData\\Roaming\\LiveTips", isDefault: true, missing: null, pending: null, last: null };
let state: Record<string, unknown> = { ...base };
const calls: { op: string; path?: string }[] = [];
const invoke = vi.fn(async (cmd: string, args: { op: string; path?: string }) => {
  if (cmd !== "pn_data_folder") throw new Error(`Command ${cmd} not found`);
  calls.push(args);
  if (args.op === "move" && args.path === "D:\\Data\\in") throw "inside";
  if (args.op === "move") state = { ...state, pending: args.path || base.default };
  if (args.op === "cancel") state = { ...state, pending: null };
  if (args.op === "restart") throw "call_running";
  return state;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a: never) => invoke(c, a) }));

import { DataFolderCard } from "../src/datafolder";
import { translator } from "../src/i18n";

const t = translator("en");
afterEach(() => { cleanup(); calls.length = 0; state = { ...base }; });

describe("Data folder", () => {
  it("says why a move did not happen and that the data stayed", async () => {
    state = { ...base, last: { from: base.default, to: "E:\\Pacenote", moved: [], skipped: [], error: "conflict: state, settings.json" } };
    render(<DataFolderCard t={t} />);
    const e = await screen.findByTestId("data-error");
    expect(e.textContent).toContain("The data was not moved to E:\\Pacenote and stays where it was.");
    expect(e.textContent).toContain("already holds state, settings.json");
    cleanup();
    state = { ...base, last: { from: base.default, to: "D:\\Pacenote", moved: [], skipped: [], error: "no_space: evidence" } };
    render(<DataFolderCard t={t} />);
    expect((await screen.findByTestId("data-error")).textContent).toContain("does not have room");
  });

  it("asks for a move at the next start, can drop it, and says why a path is refused", async () => {
    render(<DataFolderCard t={t} />);
    await screen.findByText(base.current);
    const input = screen.getByLabelText("New data folder");
    fireEvent.change(input, { target: { value: "D:\\Data\\in" } });
    fireEvent.click(screen.getByText("Move here"));
    await screen.findByText("Choose a folder outside the data folder.");
    fireEvent.change(input, { target: { value: "D:\\Pacenote" } });
    fireEvent.click(screen.getByText("Move here"));
    const pending = await screen.findByTestId("data-pending");
    expect(pending.textContent).toContain("Pacenote moves the data to D:\\Pacenote when it starts again.");
    fireEvent.click(screen.getByText("Restart now"));
    await screen.findByText("End the call first.");
    fireEvent.click(screen.getByText("Do not move"));
    await waitFor(() => expect(screen.queryByTestId("data-pending")).toBeNull());
    expect(calls.map((c) => c.op)).toEqual(["view", "move", "move", "restart", "cancel"]);
  });

  it("names what stayed behind after a move and offers the way back", async () => {
    state = { ...base, current: "D:\\Pacenote", isDefault: false, last: { from: base.default, to: "D:\\Pacenote", moved: ["venv"], skipped: ["state (copied, the old copy stays: busy)"], error: null } };
    render(<DataFolderCard t={t} />);
    expect((await screen.findByTestId("data-left")).textContent).toContain("could not be deleted from C:\\Users\\Mike\\AppData\\Roaming\\LiveTips: state");
    fireEvent.click(screen.getByText("Move back to the default folder"));
    await screen.findByTestId("data-pending");
    expect(calls.at(-1)).toEqual({ op: "move", path: "" });
  });
});
