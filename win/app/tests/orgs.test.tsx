// @vitest-environment jsdom
// G4: a project's organization part (the Mac's ProjectOrgSection, OrgCardViews, OrgRegisterViews) over pn_server.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { module: string; op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { ProjectOrgSection, SharedCard, SharedRegisters, fromDraft, glossary, languages, people, peopleText } from "../src/orgs";
import { translator } from "../src/i18n";

const t = translator("en");
const calls = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === op);
const section = (o: Record<string, unknown> = {}) => ({ ok: true, has_orgs: true, private: false, server_sync: false,
  target: { id: "org-p", name: "Mike", personal: true, allow_private: true },
  linkable: [{ id: "org-a", name: "Northwind", loaded: true, projects: [{ id: "op-1", name: "Website" }] }], link: null, ...o });
const card = { description: "A site", goal: "Launch", client_name: "Contoso", client_site: "", people: [{ name: "Emily", role: "CTO", side: "client", note: "" }],
  glossary: [{ term: "SLA", note: "" }], rules: [], languages: ["en"], audience: "" };
const shared = { id: "op-1", name: "Website", card, version: "3", updated_by_id: "u-1", updated_by_name: "Emily", updated_at: "", members: [{ id: "u-1", name: "Emily" }] };

afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); });

describe("an organization project", () => {
  it("reads and writes the card's text forms as the Mac does", () => {
    expect(people("Emily | CTO | client | decides\nMike | PM | team")).toEqual([
      { name: "Emily", role: "CTO", side: "client", note: "decides" }, { name: "Mike", role: "PM", side: "team", note: "" }]);
    expect(peopleText([{ name: "Emily", role: "", side: "client", note: "" }])).toBe("Emily |  | client");
    expect(glossary("SLA: service level\nKPI")).toEqual([{ term: "SLA", note: "service level" }, { term: "KPI", note: "" }]);
    expect(languages("en, UK uk xx-1 english")).toEqual(["en", "uk"]);
    expect(fromDraft({ description: "", goal: "", client_name: "", client_site: "", people: "", glossary: "", rules: "a\n\nb", languages: "", audience: " c " }).rules).toEqual(["a", "b"]);
  });

  it("links a project to an organization project chosen from the server's list", async () => {
    answer = (a) => (a.op === "link" ? section({ link: { id: "op-1", org: "org-a", name: "Website", known: true },
      target: { id: "org-a", name: "Northwind", personal: false, allow_private: false } }) : section());
    render(<ProjectOrgSection t={t} slug="northwind" projectName="Northwind" />);
    fireEvent.change(await screen.findByTestId("org-link-northwind"), { target: { value: "org-a|op-1" } });
    await waitFor(() => expect(screen.getByText("Northwind", { selector: "b" })).toBeTruthy());
    expect(calls("link")[0]!.args).toEqual({ slug: "northwind", org: "org-a", id: "op-1" });
    expect((screen.getByRole("checkbox") as HTMLInputElement).disabled).toBe(true);    // private calls off in that org
    expect(screen.getByTestId("orgcard-northwind")).toBeTruthy();
  });

  it("saves the card and keeps my edits on a newer one, naming the field both changed", async () => {
    answer = (a) => (a.op === "card" ? { ok: true, shared } : { ok: true, outcome: "newer", shared: { ...shared, version: "4", updated_by_name: "Emily" },
      draft: { ...card, goal: "Launch in May" }, conflicts: ["goal"] });
    render(<SharedCard t={t} slug="northwind" projectName="Northwind" />);
    fireEvent.click(screen.getByText("Organization project card"));
    const goal = await screen.findByDisplayValue("Launch");
    fireEvent.change(goal, { target: { value: "Launch in May" } });
    fireEvent.click(screen.getByText("Save"));
    expect((await screen.findByRole("status")).textContent).toContain("Emily saved the card meanwhile and also changed Goal");
    expect((screen.getByDisplayValue("Launch in May") as HTMLTextAreaElement)).toBeTruthy();
    expect(calls("card_save")[0]!.args.base).toEqual(shared);
  });

  it("changes a colleague's task where the server allows and asks before deleting", async () => {
    const item = { kind: "task", id: "t1", text: "Send the deck", who: "Emily", status: "open", rev: 2, edited_by: "", call_date: "2026-12-20T10:00:00Z",
      author_id: "u-1", author_name: "Emily", can_edit: true, can_delete: true, due: "", owner_user_id: "" };
    answer = (a) => (a.op === "registers" ? { ok: true, items: [item], members: [{ id: "u-1", name: "Emily" }], me: "u-me" }
      : a.op === "register_change" ? { ok: true, outcome: "saved", item: { ...item, status: "done", rev: 3 } } : { ok: true, outcome: "saved" });
    render(<SharedRegisters t={t} slug="northwind" />);
    fireEvent.click(screen.getByText("Colleagues' decisions, tasks and risks"));
    expect(await screen.findByText(/from Emily's call/)).toBeTruthy();
    fireEvent.change(screen.getByDisplayValue("Open"), { target: { value: "done" } });
    await waitFor(() => expect(screen.getByDisplayValue("Done")).toBeTruthy());
    expect(calls("register_change")[0]!.args).toMatchObject({ slug: "northwind", change: { status: "done" }, me: "u-me" });
    fireEvent.click(screen.getByText("Delete for everyone"));
    expect(screen.getByText(/It disappears from the project registers and from Emily's call/)).toBeTruthy();
  });
});
