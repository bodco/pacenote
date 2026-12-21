// @vitest-environment jsdom
// A21: Settings > Google Drive and the call page's Drive line, with the shell faked.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: unknown) => {
    calls.push({ cmd, args });
    if (!(cmd in answers)) throw `Command ${cmd} not found`;
    const a = answers[cmd];
    if (a instanceof Error) throw a.message;
    return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
  },
}));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => { handlers[name] = h; return () => { delete handlers[name]; }; },
}));

import { CallDrive, DriveCard, driveAccount, driveError } from "../src/Drive";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
const settings = { drive: "manual", driveAccount: "", transcriptDrive: "off" };
const mike = { email: "mike@example.com", calendar: true, drive: false };

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("Drive helpers", () => {
  it("picks the named account only when it allowed Drive and maps errors to known words", () => {
    const list = [{ ...mike, drive: true }, { email: "emily@example.com", calendar: true, drive: true }, { email: "x@example.com", calendar: true, drive: false }];
    expect(driveAccount(list, "Emily@example.com")).toBe("emily@example.com");
    expect(driveAccount(list, "x@example.com")).toBe("mike@example.com");
    expect(driveAccount([mike], "")).toBeNull();
    expect(driveError("folder_unavailable")).toBe("drive.error.folder_unavailable");
    expect(driveError("weird")).toBe("drive.error.drive");
    expect(t("drive.error.offline")).not.toBe("drive.error.offline");
  });
});

describe("Settings > Google Drive", () => {
  it("is hidden in a build without the Drive commands", async () => {
    const { container } = render(<DriveCard c={ctx()} />);
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(container.textContent).toBe("");
  });

  it("asks Google for Drive on a click, then offers the account, the automatic copy and the transcript", async () => {
    answers = { pn_drive_status: { enabled: true, accounts: [mike] }, pn_rec_settings: { settings }, pn_drive_allow: { ...mike, drive: true },
      pn_drive_roots: { accounts: [{ email: "mike@example.com", name: "", kind: "my_drive", state: "none" }] } };
    render(<DriveCard c={ctx()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow Drive for mike@example.com" }));
    answers.pn_drive_status = { enabled: true, accounts: [{ ...mike, drive: true }] };
    expect(await screen.findByText("Drive is allowed for mike@example.com.")).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_drive_allow")?.args).toEqual({ email: "mike@example.com" });
    expect(await screen.findByText(/No Pacenote folder yet/)).toBeTruthy();
    answers.pn_rec_settings = (a: unknown) => ({ settings: { ...settings, ...(a as { change?: object })?.change } });
    fireEvent.click(screen.getByLabelText("Copy each recording to Drive after the call"));
    await waitFor(() => expect(JSON.stringify(calls.filter((x) => x.cmd === "pn_rec_settings"))).toContain("auto"));
    fireEvent.change(screen.getByLabelText(/Transcript in Drive/), { target: { value: "every_call" } });
    await waitFor(() => expect(calls.some((x) => JSON.stringify(x.args ?? {}).includes("every_call"))).toBe(true));
  });

  it("shows a folder moved to a shared drive and one that is gone, with Use default", async () => {
    answers = { pn_drive_status: { enabled: true, accounts: [{ ...mike, drive: true }] }, pn_rec_settings: { settings }, pn_drive_reset: { ok: true },
      pn_drive_roots: { accounts: [{ email: "mike@example.com", name: "Team calls", kind: "shared_drive", state: "ok", link: "https://drive.google.com/drive/folders/r1" }] } };
    render(<DriveCard c={ctx()} />);
    expect(await screen.findByText("Folder: Team calls, on a shared drive")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use default" }));
    expect(await screen.findByText(/finds or makes My Drive > Pacenote again/)).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_drive_reset")?.args).toEqual({ email: "mike@example.com" });
  });

  it("says Google is off in a build without the client", async () => {
    answers = { pn_drive_status: { enabled: false, accounts: [] }, pn_rec_settings: { settings } };
    render(<DriveCard c={ctx()} />);
    expect(await screen.findByTestId("drive-off")).toBeTruthy();
  });
});

describe("the call page's Drive line", () => {
  it("copies with progress, then opens the copy", async () => {
    let view = { parts: [{ file: "x.recording.mp4", link: "", error: "" }], pending: 1, link: "", transcript_link: "", folder_gone: false, error: "" };
    answers = { pn_drive_call: () => view };
    let finish: (v: unknown) => void = () => {};
    answers.pn_drive_upload = () => new Promise((r) => { finish = r; });
    render(<CallDrive c={ctx()} id="x.md" />);
    fireEvent.click(await screen.findByRole("button", { name: "Copy to Drive" }));
    await act(async () => { handlers["pn://drive-progress"]?.({ payload: { progress: { done: 8, total: 20 } } }); });
    expect(await screen.findByText("Copying to Drive: 8 of 20 MB")).toBeTruthy();
    view = { ...view, parts: [{ file: "x.recording.mp4", link: "https://drive.google.com/file/d/f1/view", error: "" }], pending: 0, link: "https://drive.google.com/file/d/f1/view" };
    answers.pn_drive_open = null;
    await act(async () => { finish({ ok: true, link: view.link }); });
    fireEvent.click(await screen.findByRole("button", { name: "Open in Drive" }));
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_drive_open")?.args).toEqual({ url: "https://drive.google.com/file/d/f1/view" }));
    expect(screen.queryByRole("button", { name: "Copy to Drive" })).toBeNull();
  });

  it("offers Create a new folder when the saved one is gone, and nothing for a call without a recording", async () => {
    answers = { pn_drive_call: { parts: [{ file: "x.recording.mp4", link: "", error: "folder_unavailable" }], pending: 1, link: "", transcript_link: "", folder_gone: true, error: "" },
      pn_drive_upload: { ok: true } };
    render(<CallDrive c={ctx()} id="x.md" />);
    fireEvent.click(await screen.findByRole("button", { name: "Create a new folder" }));
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_drive_upload")?.args).toEqual({ id: "x.md", recreate: true }));
    cleanup();
    answers = { pn_drive_call: { parts: [], pending: 0, link: "", transcript_link: "", folder_gone: false, error: "" } };
    const { container } = render(<CallDrive c={ctx()} id="y.md" />);
    await waitFor(() => expect(calls.filter((x) => x.cmd === "pn_drive_call").length).toBeGreaterThan(1));
    expect(container.textContent).toBe("");
  });
});
