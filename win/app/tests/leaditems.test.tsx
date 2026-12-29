// @vitest-environment jsdom
// PB-451 (parity E7, M20, M21; the Mac's PB-330 and PB-329): a lead's tasks and comments on a member's call, the member's
// own page with "Added by", the owner's switch in Settings > Team, and a colleague's call in blocks.
// Synthetic data: Mike and Emily.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

type Args = { module?: string; op: string; args: Record<string, unknown> };
let server: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? server(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { ColleagueCall, type Detail } from "../src/team";
import { LeadMember, leadTaskId, type LeadItem, type LeadList } from "../src/leaditems";
import { TeamSettings } from "../src/teamsettings";
import { translator } from "../src/i18n";

const t = translator("en");
const rights = (o: Partial<LeadItem["rights"]> = {}) => ({ text: false, fields: false, tick: false, decline: false, ...o });
const item = (o: Partial<LeadItem> = {}): LeadItem => ({ id: "li-1", kind: "task", task_id: null, text: "Book the pilot kickoff", assignee: "Mike", due_date: "2026-12-30",
  status: "open", state: "active", author: { user_id: "u-emily", name: "Emily" }, created_at: "2026-12-23T09:00:00Z", rev: 2, can_edit: true, can_decline: false,
  rights: rights({ text: true, fields: true }), ...o });
const list = (items: LeadItem[] = [], o: Partial<LeadList> = {}): LeadList => ({ enabled: true, can_add: true, offers_add: true, items, ...o });
const detail = (o: Partial<Detail> = {}): Detail => ({ id: "c1", title: "Pricing", is_private: false, start: null, duration_s: 1800, summary: "We agreed.",
  decisions: [], tasks: [{ id: "t1", text: "Send the fix", who: "Emily", status: "open", due: "", rev: 1 }, { id: "tasks-1", text: "Own notes task", who: "", status: "open", due: "" }],
  risks: [], recording: null, transcript: null, owner_id: "p1", access: null, ...o });
const sent = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a?.op === op).map((a) => a.args);
const lead = (l: LeadList | null, write: (a: Args) => unknown = () => ({ ok: true })) => {
  server = (a) => (a.op === "lead_list" ? (l ? { ok: true, list: l, me: "u-me" } : { ok: true, off: true }) : write(a));
};
const open = (d: Detail = detail()) => render(<ColleagueCall t={t} lang="en" d={d} back={() => {}} author="Emily" lead={{ org: "org-a" }} />);

afterEach(() => { cleanup(); invoke.mockClear(); server = () => ({ ok: true }); });

describe("a lead on a member's call (criterion 2, 4)", () => {
  it("offers Add task where the server says enabled and can_add, and adds one with its own id", async () => {
    lead(list(), (a) => ({ ok: true, item: item({ id: String(a.args.client_id), text: String(a.args.text), author: { user_id: "u-me", name: "Mike" } }) }));
    open();
    fireEvent.click(await screen.findByRole("button", { name: t("lead.addTask") }));
    fireEvent.change(screen.getByLabelText(t("lead.add.text")), { target: { value: "  Send the deck " } });
    fireEvent.change(screen.getByLabelText(t("lead.add.owner")), { target: { value: "Emily" } });
    fireEvent.click(screen.getByRole("button", { name: t("lead.add.send") }));
    expect(await screen.findByText(/Send the deck/)).toBeTruthy();
    const [body] = sent("lead_add");
    expect(body).toMatchObject({ org: "org-a", id: "c1", kind: "task", text: "Send the deck", assignee: "Emily" });
    expect(String(body?.client_id)).toMatch(/^[0-9a-f-]{36}$/);
    expect(screen.getByText(new RegExp(t("lead.addedBy", { name: "Mike" })))).toBeTruthy();
  });

  it("shows no control and no error when the server has no such thing, the right is off or the call is not seen", async () => {
    lead(null);
    open();
    await waitFor(() => expect(sent("lead_list")).toHaveLength(1));
    expect(screen.queryByRole("button", { name: t("lead.addTask") })).toBeNull();
    expect(screen.queryByRole("button", { name: new RegExp(`^${t("lead.comment")}:`) })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("lead-tasks")).toBeNull();
  });

  it("a switched-off right stops adding but keeps what was added before", async () => {
    lead(list([item()], { enabled: false, can_add: false, offers_add: false }));
    open();
    expect(await screen.findByText(/Book the pilot kickoff/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("lead.addTask") })).toBeNull();
    expect(screen.queryByRole("button", { name: new RegExp(`^${t("lead.comment")}:`) })).toBeNull();
  });

  it("Comment is on a task with a server id only, never on a fallback row", async () => {
    lead(list(), (a) => ({ ok: true, item: item({ id: "k1", kind: "comment", task_id: String(a.args.task_id), text: String(a.args.text), rights: rights({ text: true }) }) }));
    open();
    const btn = await screen.findByRole("button", { name: `${t("lead.comment")}: Send the fix` });
    expect(screen.queryByRole("button", { name: `${t("lead.comment")}: Own notes task` })).toBeNull();
    fireEvent.click(btn);
    fireEvent.change(screen.getByLabelText(t("lead.comment")), { target: { value: "Please add the date" } });
    fireEvent.click(screen.getByRole("button", { name: t("lead.add.send") }));
    expect(await screen.findByText("Please add the date")).toBeTruthy();
    expect(sent("lead_add")[0]).toMatchObject({ kind: "comment", task_id: "t1", text: "Please add the date" });
    expect(leadTaskId({ id: "tasks-1", text: "", who: "", status: "", due: "" }, 1)).toBeNull();
    expect(leadTaskId({ id: "t1", text: "", who: "", status: "", due: "" }, 0)).toBe("t1");
  });

  it("keeps the text and the id when the server did not take it, and says why", async () => {
    let n = 0;
    lead(list(), () => (++n === 1 ? { ok: false, later: true, error: "later" } : { ok: true, item: item({ id: "x" }) }));
    open();
    fireEvent.click(await screen.findByRole("button", { name: t("lead.addTask") }));
    fireEvent.change(screen.getByLabelText(t("lead.add.text")), { target: { value: "Send the deck" } });
    fireEvent.click(screen.getByRole("button", { name: t("lead.add.send") }));
    expect((await screen.findByRole("alert")).textContent).toBe(t("lead.win.later"));
    expect((screen.getByLabelText(t("lead.add.text")) as HTMLInputElement).value).toBe("Send the deck");
    fireEvent.click(screen.getByRole("button", { name: t("lead.add.send") }));
    await waitFor(() => expect(sent("lead_add")).toHaveLength(2));
    expect(sent("lead_add")[1]?.client_id).toBe(sent("lead_add")[0]?.client_id);
  });

  it("an off answer to a write closes Add task and keeps the text", async () => {
    lead(list(), () => ({ ok: false, off: true, error: "lead_items_off" }));
    open();
    fireEvent.click(await screen.findByRole("button", { name: t("lead.addTask") }));
    fireEvent.change(screen.getByLabelText(t("lead.add.text")), { target: { value: "Send the deck" } });
    fireEvent.click(screen.getByRole("button", { name: t("lead.add.send") }));
    expect((await screen.findByRole("alert")).textContent).toBe(t("lead.err.off"));
    expect((screen.getByLabelText(t("lead.add.text")) as HTMLInputElement).value).toBe("Send the deck");
  });

  it("asks nothing for a private call, and says the page is read only except tasks", async () => {
    lead(list());
    open(detail({ is_private: true, title: null }));
    await new Promise((r) => setTimeout(r, 20));
    expect(sent("lead_list")).toHaveLength(0);
    cleanup();
    lead(list());
    const { container } = open();
    await screen.findByRole("button", { name: t("lead.addTask") });
    expect(container.textContent).toContain(t("lead.readonlyExceptTasks"));
  });

  it("a lead edits only what the server's rights allow", async () => {
    lead(list([item({ rights: rights({ text: true, fields: false }) })]), (a) => ({ ok: true, item: item({ text: String(a.args.changes && (a.args.changes as Record<string, string>).text), rev: 3 }) }));
    open();
    fireEvent.click(await screen.findByRole("button", { name: t("lead.edit") }));
    expect(screen.queryByLabelText(t("lead.add.owner"))).toBeNull();
    fireEvent.change(screen.getByLabelText(t("lead.add.text")), { target: { value: "Book the kickoff" } });
    fireEvent.click(screen.getByRole("button", { name: t("lead.save") }));
    await waitFor(() => expect(sent("lead_edit")).toHaveLength(1));
    expect(sent("lead_edit")[0]).toMatchObject({ item: "li-1", changes: { text: "Book the kickoff" } });
  });
});

describe("the member's own page", () => {
  const mine = () => list([item({ rights: rights({ tick: true, decline: true }), can_decline: true }),
    item({ id: "li-2", kind: "comment", task_id: "gone", text: "Old comment", rights: rights() })], { offers_add: false, can_add: false });

  it("shows what the lead added with Added by, and a comment on a task the page lacks stays visible", async () => {
    lead(mine());
    render(<LeadMember t={t} org="org-a" id="c1" />);
    expect(await screen.findByText(t("lead.member.head"))).toBeTruthy();
    expect(screen.getByText(/Book the pilot kickoff/)).toBeTruthy();
    expect(screen.getByText(new RegExp(t("lead.addedBy", { name: "Emily" })))).toBeTruthy();
    expect(screen.getByText(t("lead.otherComments"))).toBeTruthy();
    expect(screen.getByText("Old comment")).toBeTruthy();
  });

  it("names the task a loose comment is on, from the call itself", async () => {
    server = (a) => (a.op === "lead_list" ? { ok: true, list: mine(), me: "u-me" } : a.op === "call" ? { ok: true, call: { tasks: [{ id: "gone", text: "Send the fix" }] } } : { ok: true });
    render(<LeadMember t={t} org="org-a" id="c1" />);
    expect(await screen.findByText("Send the fix:")).toBeTruthy();
  });

  it("ticks a task done and declines it, as the server's rights say", async () => {
    lead(mine(), (a) => ({ ok: true, item: item({ ...(a.args.changes as object), rev: 3, rights: rights({ tick: true, decline: true }) } as Partial<LeadItem>) }));
    render(<LeadMember t={t} org="org-a" id="c1" />);
    fireEvent.click(await screen.findByRole("checkbox", { name: t("lead.win.done", { text: "Book the pilot kickoff" }) }));
    await waitFor(() => expect(sent("lead_edit")).toHaveLength(1));
    expect(sent("lead_edit")[0]).toMatchObject({ item: "li-1", changes: { status: "done" } });
    fireEvent.click(screen.getByRole("button", { name: t("lead.decline") }));
    await waitFor(() => expect(sent("lead_edit")).toHaveLength(2));
    expect(sent("lead_edit")[1]).toMatchObject({ changes: { state: "declined" } });
  });

  it("shows nothing when the lead added nothing, or the server has no such thing", async () => {
    lead(list([]));
    const { container } = render(<LeadMember t={t} org="org-a" id="c1" />);
    await waitFor(() => expect(sent("lead_list")).toHaveLength(1));
    expect(container.textContent).toBe("");
    cleanup();
    lead(null);
    const again = render(<LeadMember t={t} org="org-a" id="c1" />);
    await new Promise((r) => setTimeout(r, 20));
    expect(again.container.textContent).toBe("");
  });
});

describe("the owner's switch in Settings > Team", () => {
  const ACME = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
  const controls = { all_teams: true, led_teams: [], org_default: true, lead_view: true, any: true };
  const rig = (shown: boolean, on: boolean) => {
    server = (a) => a.op === "orgs" ? { ok: true, orgs: [{ id: ACME, name: "Acme", controls }] }
      : a.op === "view" ? { ok: true, controls, presets: [], state: { policy: "off", default_preset: "regular", evidence_since: null, epoch: 1 }, teams: [] }
      : a.op === "lead_items" ? { ok: true, shown, on }
      : a.op === "set_lead_items" ? { ok: true, shown: true, on: a.args.on } : { ok: true };
  };

  it("shows it to the owner, reads the servers value and sends a change", async () => {
    rig(true, true);
    render(<TeamSettings t={t} lang="en" />);
    const sw = (await screen.findByRole("switch", { name: t("lead.policy") })) as HTMLInputElement;
    expect(sw.checked).toBe(true);
    expect(screen.getByText(t("lead.policy.sub"))).toBeTruthy();
    fireEvent.click(sw);
    await waitFor(() => expect(sent("set_lead_items")).toHaveLength(1));
    expect(sent("set_lead_items")[0]).toMatchObject({ org: ACME, on: false });
    await waitFor(() => expect((screen.getByRole("switch", { name: t("lead.policy") }) as HTMLInputElement).checked).toBe(false));
  });

  it("does not move the switch when the server refused", async () => {
    rig(true, true);
    const base = server;
    server = (a) => (a.op === "set_lead_items" ? { ok: false, code: 403, problem: "team.only_leads" } : base(a));
    render(<TeamSettings t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("switch", { name: t("lead.policy") }));
    await waitFor(() => expect(sent("set_lead_items")).toHaveLength(1));
    expect((await screen.findByTestId("team-error")).textContent).toBe(t("team.only_leads"));
    expect((screen.getByRole("switch", { name: t("lead.policy") }) as HTMLInputElement).checked).toBe(true);
  });

  it("shows no row to anyone but the owner, or where the server has no such key", async () => {
    rig(false, false);
    render(<TeamSettings t={t} lang="en" />);
    await screen.findByTestId("team-settings");
    await waitFor(() => expect(sent("lead_items")).toHaveLength(1));
    expect(screen.queryByRole("switch", { name: t("lead.policy") })).toBeNull();
  });
});

describe("a colleague's call in blocks (criterion 3)", () => {
  const page = {
    notes: { tldr: "We agreed on the pilot price.", recap: ["First they asked", "Then we answered"], recap_note: "", decisions: [], actions: [], risks: [], changed: [], client_recap: [],
      open: [{ t: "10:06:29", text: "Who signs for the client?" }], threads: [{ t: "", text: "Can we move the date?" }], unclear: [{ t: "", text: "The budget owner" }],
      topics: [{ title: "Discount terms", t: "10:05", outcome: "the price is fixed", points: [{ t: "10:06", text: "They asked about a discount" }] }] },
    lists: { decision_items: [], tasks: [], risk_items: [], decisions_from: "none", tasks_from: "none", risks_from: "none" }, task_done: [],
    rest: [{ kind: "heading", t: "", text: "Discussed" }, { kind: "item", t: "10:06:29", text: "Price talk" }],
    people: { ours: ["Mike"], theirs: ["Emily", "David"], other: [] }, minutes: 30 };

  it("shows the summary, next questions, topics, the discussion and the people by side", async () => {
    lead(null);
    const { container } = open(detail({ page } as Partial<Detail>));
    expect(screen.getByText("We agreed on the pilot price.")).toBeTruthy();
    expect(screen.getByText(t("page.mn.open"))).toBeTruthy();
    expect(screen.getByText("Who signs for the client?")).toBeTruthy();
    expect(screen.getByText(t("page.mn.threads"))).toBeTruthy();
    expect(screen.getByText(t("page.mn.unclear"), { exact: false })).toBeTruthy();
    expect(screen.getByText(/Discount terms/)).toBeTruthy();
    expect(screen.getByText(/the price is fixed/)).toBeTruthy();
    expect(screen.getByText(/They asked about a discount/)).toBeTruthy();
    expect(screen.getByText("Price talk")).toBeTruthy();
    expect(container.textContent).toContain(t("team.page.ours", { names: "Mike" }));
    expect(container.textContent).toContain(t("team.page.theirs", { names: "Emily, David" }));
    await waitFor(() => expect(sent("lead_list")).toHaveLength(1));
  });

  it("keeps every control of the page: Who can open it, edit, comments, the one Analysis, the Drive buttons", async () => {
    lead(null);
    const analysis = vi.fn(async () => null);
    const d = detail({ page, recording: "https://drive.google.com/x", access: { level: "edit", can_comment: true, can_edit: true, can_set: true } } as Partial<Detail>);
    server = (a) => (a.op === "lead_list" ? { ok: true, off: true } : a.op === "comments" ? { ok: true, comments: [] } : { ok: true });
    render(<ColleagueCall t={t} lang="en" d={d} back={() => {}} analysis={analysis} share={{ org: "org-a", me: "u-me" }} lead={{ org: "org-a" }} author="Emily" />);
    expect(screen.getByRole("button", { name: t("share.who") })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: new RegExp(`^${t("share.edit")}:`) }).length).toBeGreaterThan(0);
    expect(screen.getAllByText(t("team.sec.analysis"))).toHaveLength(1 + 1);    // the heading and the button that loads it: one section
    expect(screen.getByRole("button", { name: t("team.drive.rec") })).toBeTruthy();
    await waitFor(() => expect(within(document.body).queryByTestId("comments")).toBeTruthy());
  });

  it("draws the call's numbers in the one Analysis section, with or without the organization's level", () => {
    lead(null);
    const numbers = { tips_shown: 7, useful_share: 0.5, ask_now: 2, talk_median: 0.4, topics_hit: 3, topics_total: 5 };
    open(detail({ page, analysis: numbers } as Partial<Detail>));
    expect(screen.getByTestId("call-numbers").textContent).toContain("7 / 50% / 2");
    expect(screen.getAllByText(t("team.sec.analysis"))).toHaveLength(1);
  });

  it("falls back to the plain summary where the call came without a page", () => {
    lead(null);
    open(detail({ summary: "We agreed." }));
    expect(screen.getByText("We agreed.")).toBeTruthy();
  });
});
