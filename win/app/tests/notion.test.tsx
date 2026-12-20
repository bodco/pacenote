// @vitest-environment jsdom
// F2, C8: Settings > Notion and the after-call line, with the shell faked.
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
    return a;
  },
}));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => { handlers[name] = h; return () => { delete handlers[name]; }; },
}));

import { NotionAfterCall, NotionCard, notionError, type NotionStatus } from "../src/Notion";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const ctx = (over: Partial<Ctx> = {}) => ({ t, lang: "en", report: vi.fn(), ...over }) as unknown as Ctx;
const none: NotionStatus = { server: true, signed_in: true, source: "none", choice: { workspace: "", meetings_db: "", meetings_name: "", after_call: true } };
const DB = "0123456789abcdef0123456789abcdef";

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("Settings > Notion", () => {
  it("is hidden in a build without the Notion commands", async () => {
    const { container } = render(<NotionCard c={ctx()} />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.textContent).toBe("");
  });

  it("connects through the browser and then shows the workspace and its Meetings database", async () => {
    answers = { pn_notion_status: none, pn_notion_connect: { ok: true, workspace: "Acme" } };
    render(<NotionCard c={ctx()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect with Notion" }));
    answers.pn_notion_status = { ...none, source: "oauth", choice: { workspace: "Acme", meetings_db: DB, meetings_name: "Meetings", after_call: true } };
    expect(await screen.findByText(/Acme is connected/)).toBeTruthy();
    expect(await screen.findByText("Call pages go to Meetings.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeTruthy();
  });

  it("asks for the Pacenote sign-in before Connect", async () => {
    answers = { pn_notion_status: { ...none, signed_in: false } };
    render(<NotionCard c={ctx()} />);
    const b = await screen.findByRole("button", { name: "Connect with Notion" });
    expect((b as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Sign in with your Pacenote account first/)).toBeTruthy();
  });

  it("saves a pasted key, says when Notion refuses it, and never shows the key back", async () => {
    answers = { pn_notion_status: none, pn_notion_key: new Error("notion_bad_key") };
    render(<NotionCard c={ctx()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Advanced/ }));
    fireEvent.change(screen.getByTestId("notion-key"), { target: { value: "ntn_" + "a".repeat(30) } });
    fireEvent.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByText("Notion did not accept this key.")).toBeTruthy();
    answers.pn_notion_key = { ok: true, workspace: "Acme" };
    fireEvent.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByText(/The key works with Acme/)).toBeTruthy();
    expect(calls.filter((c) => c.cmd === "pn_notion_key").at(-1)?.args).toEqual({ key: "ntn_" + "a".repeat(30) });
    expect((screen.getByTestId("notion-key") as HTMLInputElement).value).toBe("");
  });

  it("picks the Meetings database, turns the after-call write off and disconnects after a confirm", async () => {
    answers = { pn_notion_status: { ...none, source: "manual", choice: { workspace: "Acme", meetings_db: "", meetings_name: "", after_call: true } },
      pn_notion_databases: [{ id: DB, title: "Calls" }], pn_notion_set: null, pn_notion_disconnect: null };
    render(<NotionCard c={ctx()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Choose" }));
    fireEvent.change(await screen.findByTestId("notion-dbs"), { target: { value: DB } });
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_notion_set")?.args).toEqual({ meetingsDb: DB, meetingsName: "Calls" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Write the call's page/ }));
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_notion_set").at(-1)?.args).toEqual({ afterCall: false }));
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(calls.some((c) => c.cmd === "pn_notion_disconnect")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Disconnect" })[0]!);
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_notion_disconnect")).toBe(true));
  });

  it("maps the shell's errors to words, and only known ones", () => {
    expect(notionError("notion_timeout")).toBe("notion.error.timeout");
    expect(notionError(new Error("notion_reconnect"))).toBe("notion.error.reconnect");
    expect(notionError("notion_whatever")).toBeNull();
    expect(notionError("boom")).toBeNull();
  });
});

describe("after the call", () => {
  it("offers to open the page, or says why it was not written", async () => {
    answers = { pn_notion_open: null };
    render(<NotionAfterCall c={ctx()} />);
    await waitFor(() => expect(handlers["pn://call-notion"]).toBeTruthy());
    act(() => handlers["pn://call-notion"]!({ payload: { ok: true, url: "https://www.notion.so/acme/x", error: null } }));
    fireEvent.click(await screen.findByRole("button", { name: "Open in Notion" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_notion_open")?.args).toEqual({ url: "https://www.notion.so/acme/x" }));
    act(() => handlers["pn://call-notion"]!({ payload: { ok: false, url: null, error: "notion_reconnect" } }));
    expect((await screen.findByTestId("notion-after")).textContent).toContain("Notion ended this access. Reconnect.");
  });
});
