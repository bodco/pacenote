// @vitest-environment jsdom
// C12: Meeting Sheet > Export, and Google Doc in the call notes export (C3), with the shell faked.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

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
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { SheetExport, exportError } from "../src/sheetexport";
import { ExportPanel } from "../src/w15callpage";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";
import type { Sheet } from "../src/sheet";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
const sheet: Sheet = { title: "Meeting Sheet: Emily Parker", blocks: [
  { id: "b-overview", type: "overview", title: "Overview", visible: true, order: 1, facts: [] },
  { id: "b-my_focus", type: "my_focus", title: "My focus", visible: true, order: 0, facts: [] },
  { id: "b-hidden", type: "company", title: "Hidden", visible: false, order: 2, facts: [] },
] };
const path = "C:\\Projects\\acme\\live\\prep-x.sheet.json";
const req = () => (calls.find((x) => x.cmd === "pn_sheet_export")?.args as { req: Record<string, unknown> }).req;

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("Meeting Sheet > Export", () => {
  it("saves a PDF of all blocks with footnotes by default and says where", async () => {
    answers = { pn_sheet_export: { ok: true, path: "C:\\Users\\mike\\Documents\\Meeting Sheet Emily Parker.pdf" } };
    render(<SheetExport c={ctx()} path={path} sheet={sheet} />);
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(await screen.findByText("Saved Meeting Sheet Emily Parker.pdf")).toBeTruthy();
    expect(req()).toMatchObject({ sheet: path, format: "pdf", sources: "footnotes", template: "all", title: "Meeting Sheet: Emily Parker" });
  });

  it("chooses blocks among the shown ones, marks the internal one, and sends the choice", async () => {
    answers = { pn_sheet_export: { ok: true, cancelled: true } };
    render(<SheetExport c={ctx()} path={path} sheet={sheet} />);
    fireEvent.click(screen.getByLabelText("Choose"));
    expect(screen.getByLabelText(/My focus \(internal\)/)).toBeTruthy();
    expect(screen.queryByLabelText(/Hidden/)).toBeNull();
    fireEvent.click(screen.getByLabelText(/My focus/));
    fireEvent.click(screen.getByLabelText("A link next to each fact"));
    fireEvent.click(screen.getByLabelText("Markdown"));
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    await waitFor(() => expect(req()).toMatchObject({ format: "md", sources: "inline", template: "pick", blocks: ["b-overview"] }));
    expect(screen.queryByText(/Saved/)).toBeNull();
  });

  it("makes a Google Doc in the Drive account and says which, or why not", async () => {
    answers = { pn_sheet_export: { ok: true, account: "mike@example.com", link: "https://docs.google.com/document/d/d1/edit" } };
    render(<SheetExport c={ctx()} path={path} sheet={sheet} />);
    fireEvent.click(screen.getByLabelText("Google Doc"));
    fireEvent.click(screen.getByLabelText("For a colleague"));
    expect(screen.getByText(/Without My focus and Red lines/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(await screen.findByText("Created in Google Docs (mike@example.com).")).toBeTruthy();
    answers.pn_sheet_export = { ok: false, error: "no_account" };
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(await screen.findByText(/No Google account allowed Drive/)).toBeTruthy();
  });

  it("copies as rich text and names a missing Edge", async () => {
    const write = vi.fn(async () => {});
    Object.assign(navigator, { clipboard: { write, writeText: write } });
    answers = { pn_sheet_export: { ok: true, text: "# Sheet", html: "<h1>Sheet</h1>" } };
    render(<SheetExport c={ctx()} path={path} sheet={sheet} />);
    fireEvent.click(screen.getByLabelText("Copy as rich text"));
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(await screen.findByText(/Copied/)).toBeTruthy();
    expect(write).toHaveBeenCalled();
    expect(exportError("sheet_export_no_edge")).toBe("sheet.export.error.no_edge");
    expect(exportError("boom")).toBeNull();
    answers.pn_sheet_export = new Error("sheet_export_no_edge");
    fireEvent.click(screen.getByLabelText("PDF"));
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(await screen.findByText(/PDF needs Microsoft Edge/)).toBeTruthy();
  });
});

describe("the call's export to a Google Doc", () => {
  it("sends the edited text and title and says where it went", async () => {
    answers = { pn_call_export: { ok: true, title: "Weekly sync", sections: ["Summary"], text: "## Summary\nDone.", notes: true },
      pn_google_doc: { ok: true, account: "emily@example.com", link: "https://docs.google.com/document/d/x/edit" } };
    render(<ExportPanel c={ctx()} id="x.md" close={() => {}} />);
    fireEvent.click(await screen.findByLabelText("Google Doc"));
    fireEvent.click(screen.getByRole("button", { name: "Make a Google Doc" }));
    expect(await screen.findByText(/Created in Google Docs \(emily@example.com\)/)).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_google_doc")?.args).toEqual({ text: "## Summary\nDone.", title: "Weekly sync" });
  });
});
