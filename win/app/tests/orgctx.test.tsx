// @vitest-environment jsdom
// G4, the rest: Move to another organization, Copy from this PC, "changed since your last prep", the shared context
// of a linked project, the call page's "Update the project state?" and Settings > AI > Company playbook.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { module: string; op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { ProjectOrgSection, SharedCard } from "../src/orgs";
import { MoveProject, OrgCardChangedLine, OrgSources, OrgStateUpdateLine, PlaybookCard, dayLabel, pbStatus } from "../src/orgctx";
import { translator } from "../src/i18n";

const t = translator("en");
const calls = (op: string) => invoke.mock.calls.filter((c) => c[0] === "pn_server").map((c) => c[1] as Args).filter((a) => a.op === op);
const orgs = [{ id: "org-p", name: "Mike", personal: true }, { id: "org-a", name: "Northwind", personal: false }, { id: "org-b", name: "Contoso", personal: false }];
const empty = { description: "", goal: "", client_name: "", client_site: "", people: [], glossary: [], rules: [], languages: [], audience: "" };

afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); vi.restoreAllMocks(); });

describe("the rest of an organization project", () => {
  it("moves a project only after the question and sends its moved calls again", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    answer = () => ({ ok: true, outcome: "moved", org: "org-b", resync: ["2026-12-01-1000-nw.md"] });
    const moved = vi.fn();
    render(<MoveProject t={t} slug="nw" projectName="Northwind" orgs={orgs} target="org-a" moved={moved} />);
    const pick = screen.getByTestId("org-move-nw") as HTMLSelectElement;
    expect([...pick.options].map((o) => o.textContent)).toEqual(["Move...", "Mike", "Contoso"]);
    fireEvent.change(pick, { target: { value: "org-b" } });
    expect(calls("move")).toHaveLength(0);                   // the first question was answered No
    fireEvent.change(pick, { target: { value: "org-b" } });
    await screen.findByText("Moved to Contoso. Its calls sync there now.");
    expect(confirm.mock.calls[1]![0]).toContain("Move Northwind to Contoso?");
    expect(confirm.mock.calls[1]![0]).toContain("The files on this PC do not change.");
    expect(calls("move")[0]!.args).toEqual({ slug: "nw", org: "org-b" });
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_sync", { id: "2026-12-01-1000-nw.md", op: "sync" }));
    expect(moved).toHaveBeenCalled();
  });

  it("says why a move was refused and changes nothing", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    answer = () => ({ ok: true, outcome: "failed", code: 403, error: "Only an owner can move it" });
    const moved = vi.fn();
    render(<MoveProject t={t} slug="nw" projectName="Northwind" orgs={orgs} target="org-a" moved={moved} />);
    fireEvent.change(screen.getByTestId("org-move-nw"), { target: { value: "org-b" } });
    await screen.findByText("Could not move the project (HTTP 403). Only an owner can move it");
    expect(moved).not.toHaveBeenCalled();
    expect(invoke).not.toHaveBeenCalledWith("pn_call_sync", expect.anything());
  });

  it("offers the move in the project's organization part", async () => {
    answer = () => ({ ok: true, has_orgs: true, private: false, server_sync: false, link: null, linkable: [], orgs,
      target: { id: "org-a", name: "Northwind", personal: false, allow_private: true } });
    render(<ProjectOrgSection t={t} slug="nw" projectName="Northwind" />);
    expect(await screen.findByTestId("org-move-nw")).toBeTruthy();
  });

  it("copies this PC's card into an empty shared card and says who changed it since my last prep", async () => {
    answer = (a) => a.op === "card"
      ? { ok: true, shared: { id: "op-1", name: "Website", card: empty, version: "0", updated_by_id: "", updated_by_name: "", updated_at: "", members: [] }, changed_by: "Emily" }
      : { ok: true, card: { ...empty, description: "A booking page", languages: ["en"] } };
    render(<SharedCard t={t} slug="nw" projectName="Northwind" />);
    fireEvent.click(screen.getByTestId("orgcard-nw").querySelector("summary")!);
    fireEvent.click(await screen.findByRole("button", { name: "Copy from this PC" }));
    await screen.findByText("Copied from this PC. Check it, then Save.");
    expect((screen.getByDisplayValue("A booking page") as HTMLTextAreaElement)).toBeTruthy();
    expect(screen.getByTestId("orgcard-changed-nw").textContent).toBe("Project card changed by Emily since your last prep");
    expect(screen.queryByRole("button", { name: "Copy from this PC" })).toBeNull();   // the draft is edited now
  });

  it("shows the card's line on the Meeting Sheet only when someone else changed it", async () => {
    answer = () => ({ ok: true, shared: {}, changed_by: "Emily" });
    render(<OrgCardChangedLine t={t} root={"C:\\work\\nw"} />);
    expect((await screen.findByTestId("orgcard-changed")).textContent).toContain("Project card changed by Emily since your last prep");
    expect(calls("card")[0]!.args).toEqual({ root: "C:\\work\\nw" });
    cleanup();
    answer = () => ({ ok: false, error: "not_linked" });
    render(<OrgCardChangedLine t={t} root={"C:\\work\\solo"} />);
    await waitFor(() => expect(calls("card")).toHaveLength(2));
    expect(screen.queryByTestId("orgcard-changed")).toBeNull();
  });

  it("adds a source and says when the link is not one", async () => {
    let list: unknown[] = [];
    answer = (a) => a.op === "sources" ? { ok: true, sources: list }
      : a.args.input === "notes" ? { ok: true, outcome: "bad" } : (list = [{ id: "s1", kind: "drive_folder", ref: "F1", title: "Specs", note: "",
        added_by_name: "Emily", added_at: "", link: "https://drive.google.com/drive/folders/F1" }], { ok: true, outcome: "added" });
    render(<OrgSources t={t} slug="nw" lang="en" />);
    const box = screen.getByLabelText("Link");
    fireEvent.change(box, { target: { value: "notes" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await screen.findByText("Paste an https link: a Drive folder or file, a Notion page, or another page.");
    fireEvent.change(box, { target: { value: "https://drive.google.com/drive/folders/F1" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await screen.findByRole("button", { name: "Specs" });
  });

  it("offers to update the state after a call with decisions, shows the diff and sends only on Send", async () => {
    answer = (a) => a.op === "section" ? { ok: true, link: { id: "op-1" }, project: "Northwind" }
      : a.op === "state_suggest" ? { ok: true, changes: true, state: { body: "", version: "0" }, body: "## Recent\n- Dec 16: Decision: Go\n",
        diff: [["added", "## Recent"], ["added", "- Dec 16: Decision: Go"]] }
      : { ok: true, outcome: "saved", state: { body: "x", version: "1" } };
    render(<OrgStateUpdateLine t={t} where={{}} day="Dec 16" decisions={["Go"]} risks={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: /^Review/ }));
    expect((await screen.findByTestId("org-diff")).textContent).toContain("+ - Dec 16: Decision: Go");
    expect(calls("state_save")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.queryByTestId("org-state-offer")).toBeNull());
    expect(calls("state_save")[0]!.args).toMatchObject({ body: "## Recent\n- Dec 16: Decision: Go\n", base: { version: "0" } });
    expect(dayLabel("2026-12-16T10:00:00", "uk")).toBe("Dec 16");
  });

  it("does not offer the update for a call without decisions or in an unlinked project", async () => {
    render(<OrgStateUpdateLine t={t} where={{}} day="Dec 16" decisions={[]} risks={[]} />);
    expect(calls("section")).toHaveLength(0);
    cleanup();
    answer = () => ({ ok: true, link: null });
    render(<OrgStateUpdateLine t={t} where={{}} day="Dec 16" decisions={["Go"]} risks={[]} />);
    await waitFor(() => expect(calls("section")).toHaveLength(1));
    expect(screen.queryByTestId("org-state-offer")).toBeNull();
  });

  it("lists each team organization's playbook copy and does not sync during a call", async () => {
    answer = () => ({ ok: true, in_call: true, orgs: [
      { id: "org-a", name: "Northwind", manage: true, synced: "2026-12-23T10:00:00Z", files: 3, unreadable: 1, empty: false, outcome: "" },
      { id: "org-b", name: "Contoso", manage: false, synced: "", files: 0, unreadable: 0, empty: false, outcome: "" }] });
    render(<PlaybookCard t={t} lang="en" />);
    expect(await screen.findByText("Not on this PC yet.")).toBeTruthy();
    expect(screen.getByText(/3 files on this PC\. 1 without readable text\./)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Sync now" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("A call is being recorded: the playbook is not synced during a call.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Manage in the console" }));
    expect(invoke).toHaveBeenCalledWith("pn_console_open", { next: "/org/org-a/playbook" });
    expect(pbStatus(t, { id: "x", name: "", manage: false, synced: "2026-12-23T10:00:00Z", files: 0, unreadable: 0, empty: true, outcome: "" }, "en"))
      .toContain("The playbook is empty.");
  });

  it("shows nothing for the playbook when signed out", async () => {
    answer = () => ({ ok: false, signed_in: false });
    const { container } = render(<PlaybookCard t={t} lang="en" />);
    await waitFor(() => expect(calls("status")).toHaveLength(1));
    expect(container.textContent).toBe("");
  });
});
