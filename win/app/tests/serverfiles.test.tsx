// @vitest-environment jsdom
// G8 and A20a: a colleague's call page lists its files on the Pacenote server, opens one for this page only and plays a
// recording in the page's own player (the Mac's RemoteOpen in TeamTab, RecordingPlayer).
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { module: string; op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) =>
  cmd === "pn_server" ? answer(a as Args) : cmd === "pn_play_opened" ? { url: "http://pnrec.localhost/o1" } : undefined);
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { ServerFiles } from "../src/team";
import { translator } from "../src/i18n";

const t = translator("en");
const ops = (op: string) => invoke.mock.calls.filter((c) => c[0] === "pn_server").map((c) => c[1] as Args).filter((a) => a.op === op);
const files = [{ id: "obj-1", kind: "transcript_md", name: "weekly.app.md", rel: ".open/c1/weekly.app.md", media: false },
  { id: "obj-2", kind: "recording", name: "weekly.recording.m4a", rel: ".open/c1/weekly.recording.m4a", media: true }];

afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); });

describe("a colleague's files on the server", () => {
  it("plays the recording in Pacenote and opens a text file in its app, and closing the page removes them", async () => {
    answer = (a) => a.op === "list" ? { ok: true, files }
      : a.op === "open" ? { ok: true, files: { [(a.args.ids as string[])[0]!]: `C:\\data\\workspace\\${(a.args.ids as string[])[0]}` }, failed: {} } : { ok: true };
    const { unmount } = render(<ServerFiles t={t} project="proj-1" call="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "weekly.recording.m4a" }));
    const player = await screen.findByTestId("opened-player");
    expect(player.tagName).toBe("AUDIO");
    expect(player.getAttribute("src")).toBe("http://pnrec.localhost/o1");
    expect(invoke).toHaveBeenCalledWith("pn_play_opened", { path: "C:\\data\\workspace\\obj-2" });
    expect(invoke).not.toHaveBeenCalledWith("pn_open_opened", expect.anything());
    // `page`, never `session`: the shell drops a page's `session` and puts the account's there (server.rs request)
    const sid = ops("open")[0]!.args.page;
    expect(typeof sid === "string" && sid.length > 0).toBe(true);
    expect(ops("open")[0]!.args).toEqual({ page: sid, project: "proj-1", call: "c1", ids: ["obj-2"] });
    fireEvent.click(screen.getByRole("button", { name: "weekly.app.md" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_open_opened", { path: "C:\\data\\workspace\\obj-1" }));
    fireEvent.click(screen.getByRole("button", { name: "weekly.recording.m4a" }));      // opened already: no second download
    await waitFor(() => expect(invoke.mock.calls.filter((c) => c[0] === "pn_play_opened")).toHaveLength(2));
    expect(ops("open")).toHaveLength(2);
    unmount();
    await waitFor(() => expect(ops("close")[0]!.args).toEqual({ page: sid }));
  });

  it("says the server is unreachable and shows no file at all", async () => {
    answer = (a) => a.op === "list" ? { ok: true, files } : { ok: true, down: true, files: {}, failed: {} };
    render(<ServerFiles t={t} project="proj-1" call="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "weekly.app.md" }));
    expect(await screen.findByText("Pacenote server unreachable")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "weekly.app.md" })).toBeNull();
    cleanup();
    answer = () => ({ ok: false, error: "offline", offline: true });
    render(<ServerFiles t={t} project="proj-1" call="c1" />);
    expect(await screen.findByText("Pacenote server unreachable")).toBeTruthy();
  });

  it("says why the server refused and lists nothing for a call without a project", async () => {
    answer = (a) => a.op === "list" ? { ok: true, files } : { ok: false, error: "forbidden" };
    render(<ServerFiles t={t} project="proj-1" call="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "weekly.app.md" }));
    expect(await screen.findByText("The server answered: forbidden")).toBeTruthy();
    cleanup();
    invoke.mockClear();
    const { container } = render(<ServerFiles t={t} project="" call="c1" />);
    expect(container.textContent).toBe("");
    expect(ops("list")).toHaveLength(0);
  });
});
