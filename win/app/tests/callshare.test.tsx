// @vitest-environment jsdom
// Team calls (contract v1): people, Day, Week and Month in the Team tab, comments, Who can open it and Shared with me.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

type Args = { module: string; op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? answer(a as Args) : cmd === "pn_call_sync" ? { ok: true } : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { ColleagueCall, TeamScreen, type Detail, type Org, type TeamCall } from "../src/team";
import { OwnSharing } from "../src/callshare";
import { afterTick, canTick, dirty, grantsOf, moment, clock, threads, ticked, type Access, type AccessRow, type Comment } from "../src/sharing";
import { translator } from "../src/i18n";

const t = translator("en");
const at = (d: number, h: number) => new Date(2026, 11, d, h).toISOString();
const call = (o: Partial<TeamCall>): TeamCall => ({ id: "c1", owner_id: "p1", owner_name: "Emily", project_name: "", title: "Pricing", start: at(18, 10),
  duration_s: 1800, is_private: false, has_summary: true, has_sheet: false, has_recording: false, series_key: "", ...o });
const LEAD: Org = { id: "org-a", name: "Northwind", allow_local_only: true, lead: true, sharing: true, me: "u-me" };
const detail = (o: Partial<Detail> = {}): Detail => ({ id: "c1", title: "Pricing", is_private: false, start: at(18, 10), duration_s: 1800, summary: "We agreed.",
  decisions: [], tasks: [{ id: "t1", text: "Send the fix", who: "Emily", status: "open", due: "", rev: 4 }], risks: [], recording: null, transcript: null, owner_id: "p1",
  access: { level: "comment", can_comment: true, can_edit: false, can_set: true }, ...o });
const comment = (o: Partial<Comment> = {}): Comment => ({ id: "k1", author_id: "u-me", author: "Mike", text: "Good question", visible_to: "author", anchor: { kind: "moment", at_s: 754 },
  parent_id: null, created_at: at(18, 12), edited_at: null, mine: true, ...o });
const row = (o: Partial<AccessRow>): AccessRow => ({ id: "p2", name: "James", level: "open", reason: "granted", locked: false, ...o });
const access = (o: Partial<Access> = {}): Access => ({ rev: 3, can_set: true, is_private: false, team_level: "none", people: [
  row({ id: "p1", name: "Emily", level: "edit", reason: "author", locked: true }), row({ id: "u-me", name: "Mike", level: "comment", reason: "lead", locked: true }), row({})],
  candidates: [{ id: "p3", name: "Sarah" }], ...o });
const sent = (op: string) => invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a?.op === op).map((a) => a.args);
const share = { org: "org-a", me: "u-me" };
const colleague = (d: Detail, s: typeof share | undefined = share) => render(<ColleagueCall t={t} lang="en" d={d} back={() => {}} share={s} author="Emily" />);

afterEach(() => { cleanup(); vi.useRealTimers(); invoke.mockClear(); answer = () => ({ ok: true }); });

describe("the ticks are one level", () => {
  it("a tick gives the level, an untick the one under it", () => {
    expect([ticked("edit", "open"), ticked("comment", "edit"), ticked("none", "open")]).toEqual([true, false, false]);
    expect([afterTick("edit", true), afterTick("edit", false), afterTick("comment", false), afterTick("open", false)]).toEqual(["edit", "comment", "open", "none"]);
  });
  it("the author is locked whole, a lead can only be raised to Edit", () => {
    const [a, l, g] = access().people as [AccessRow, AccessRow, AccessRow];
    expect((["open", "comment", "edit"] as const).map((k) => canTick(a, k))).toEqual([false, false, false]);
    expect((["open", "comment", "edit"] as const).map((k) => canTick(l, k))).toEqual([false, false, true]);
    expect((["open", "comment", "edit"] as const).map((k) => canTick(g, k))).toEqual([true, true, true]);
  });
  it("a save sends only what is given on top, a lead only with Edit", () => {
    expect(grantsOf(access().people)).toEqual([{ id: "p2", level: "open" }]);
    expect(grantsOf([row({ id: "l", reason: "lead", level: "edit" }), row({ level: "none" })])).toEqual([{ id: "l", level: "edit" }]);
    expect(dirty(access(), access())).toBe(false);
    expect(dirty(access(), access({ team_level: "open" }))).toBe(true);
  });
  it("reads a moment and keeps it inside the call", () => {
    expect([moment("12:34"), moment("1:02:03"), moment("0:05"), moment("12"), moment("1:75"), moment("40:00", 1800)]).toEqual([754, 3723, 5, null, null, null]);
    expect([clock(754), clock(3723)]).toEqual(["12:34", "1:02:03"]);
  });
  it("a reply to a comment I do not see stands alone", () => {
    const r = comment({ id: "r", parent_id: "hidden" });
    expect(threads([comment(), comment({ id: "r1", parent_id: "k1" }), r]).map((x) => [x.top.id, x.replies.length])).toEqual([["k1", 1], ["r", 0]]);
  });
});

describe("the Team tab's people and views", () => {
  const people = [{ id: "p1", name: "Emily", email: "" }, { id: "p2", name: "James", email: "" }];
  const base = (items: TeamCall[], more: object = {}) => (a: Args) => (a.op === "people" ? { ok: true, people } : a.op === "calls" ? { ok: true, items, next: null, ...more } : a.op === "call" ? { ok: true, call: detail() } : { ok: true });
  const now = () => vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 18, 12) });

  it("one or several people are asked for, none is everyone", async () => {
    answer = base([call({})]);
    render(<TeamScreen t={t} lang="en" orgs={[LEAD]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Emily" }));
    fireEvent.click(screen.getByRole("button", { name: "James" }));
    await waitFor(() => expect(sent("calls").at(-1)).toEqual({ org: "org-a", filter: { period: "days30", people: ["p1", "p2"] } }));
    expect(screen.getByRole("button", { name: "James" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Everyone" }));
    await waitFor(() => expect(sent("calls").at(-1)).toEqual({ org: "org-a", filter: { period: "days30", people: [] } }));
  });

  it("Day has a column per person, a private call without its title, and opens a call", async () => {
    now();
    answer = base([call({}), call({ id: "c2", title: "Other" }), call({ id: "c3", owner_id: "p2", owner_name: "James", is_private: true, title: null })], { capped: true });
    render(<TeamScreen t={t} lang="en" orgs={[LEAD]} />);
    fireEvent.click(screen.getByRole("button", { name: "Day" }));
    const col = await screen.findByTestId("day-p1");
    expect(sent("calls").at(-1)).toEqual({ org: "org-a", all: true,
      filter: { period: "exact", from: new Date(2026, 11, 18).toISOString(), to: new Date(2026, 11, 19).toISOString(), people: [] } });
    expect(within(col).getAllByRole("button").map((b) => (b as HTMLElement).style.width)).toEqual(["calc(50% - 4px)", "calc(50% - 4px)"]);
    const priv = screen.getByTestId("day-p2");
    expect(within(priv).queryAllByRole("button")).toHaveLength(0);
    expect(priv.textContent).toContain("Private call");
    expect(screen.getByTestId("team-capped").textContent).toContain("latest 3 calls");
    fireEvent.click(within(col).getByRole("button", { name: /Pricing/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(document.activeElement?.getAttribute("data-call")).toBe("c1"));
  });

  it("Month counts calls and people, and a day opens Day", async () => {
    now();
    answer = base([call({}), call({ id: "c2", owner_id: "p2", owner_name: "James", start: at(18, 11) })]);
    render(<TeamScreen t={t} lang="en" orgs={[LEAD]} />);
    fireEvent.click(screen.getByRole("button", { name: "Month" }));
    const day = await screen.findByRole("button", { name: /December 18. 2 calls. Emily, James/ });
    fireEvent.click(day);
    expect(await screen.findByTestId("team-day")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Week" }));
    expect(within(await screen.findByTestId("team-week")).getAllByRole("button", { name: /call|Pricing/i }).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect((sent("calls").at(-1)?.filter as { from: string }).from).toBe(new Date(2026, 11, 21).toISOString()));
  });

  it("an answer for a period already left is dropped", async () => {
    now();
    let slow: (v: unknown) => void = () => {};
    answer = (a) => (a.op === "people" ? { ok: true, people } : (a.args.filter as { from?: string }).from === new Date(2026, 11, 18).toISOString()
      ? new Promise((r) => { slow = r; }) : { ok: true, items: [call({ id: "new", title: "New", start: at(19, 10) })], next: null });
    render(<TeamScreen t={t} lang="en" orgs={[LEAD]} />);
    fireEvent.click(screen.getByRole("button", { name: "Day" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByRole("button", { name: /^New/ });
    slow({ ok: true, items: [call({ start: at(19, 11) })], next: null });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("button", { name: /Pricing/ })).toBeNull();
  });

  it("someone who leads nobody sees Shared with me only, and it asks nothing of a manager", async () => {
    answer = base([call({ shared: true, comment_count: 2 })]);
    render(<TeamScreen t={t} lang="en" orgs={[{ ...LEAD, lead: false }]} />);
    expect(await screen.findByRole("heading", { name: "Shared with me" })).toBeTruthy();
    expect((await screen.findByTestId("team-calls")).textContent).toContain("comments: 2");
    expect(sent("calls")).toEqual([{ org: "org-a", filter: { period: "days30", scope: "shared" } }]);
    expect(sent("people")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: "Overview" })).toBeNull();
  });

  it("without call_sharing there is no Shared with me, and people and Day stay", async () => {
    answer = base([]);
    render(<TeamScreen t={t} lang="en" orgs={[{ id: "org-a", name: "Northwind", allow_local_only: true }]} />);
    await screen.findByRole("button", { name: "Emily" });
    expect(screen.queryByRole("button", { name: "Shared with me" })).toBeNull();
    expect(screen.getByRole("button", { name: "Day" })).toBeTruthy();
  });
});

describe("comments", () => {
  it("are hidden and never asked for when the organization has no call_sharing", async () => {
    const { container } = render(<ColleagueCall t={t} lang="en" d={detail()} back={() => {}} author="Emily" />);
    expect(container.querySelector("[data-testid=comments]")).toBeNull();
    expect(screen.queryByText("Who can open it")).toBeNull();
    expect(screen.getByText("Read only", { exact: false })).toBeTruthy();
    expect(invoke).not.toHaveBeenCalled();
  });

  it("are hidden without an error on an older server", async () => {
    answer = (a) => (a.op === "comments" ? { ok: true, off: true } : { ok: true });
    colleague(detail());
    await waitFor(() => expect(sent("comments")).toHaveLength(1));
    expect(screen.queryByTestId("comments")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("are written on a moment or a task, for me or the author, and a repeat keeps its id", async () => {
    let fail = true;
    answer = (a) => (a.op === "comments" ? { ok: true, comments: [comment()] } : fail ? { ok: false, offline: true }
      : { ok: true, comment: comment({ id: "k2", text: String(a.args.text), anchor: { kind: "task", ref: "t1" } }) });
    colleague(detail());
    const box = await screen.findByTestId("comments");
    expect(box.textContent).toContain("12:34");
    expect(box.textContent).toContain("You and Emily");
    const see = within(box).getByLabelText("Who sees it") as HTMLSelectElement;
    expect([...see.options].map((o) => o.value)).toEqual(["author", "me"]);
    fireEvent.click(screen.getByRole("button", { name: "Comment: Send the fix" }));
    const write = screen.getByLabelText("Write a comment");
    await waitFor(() => expect(document.activeElement).toBe(write));
    fireEvent.change(write, { target: { value: "Name a date" } });
    fireEvent.click(within(box).getByRole("button", { name: "Send" }));
    expect((await screen.findByRole("alert")).textContent).toContain("No connection");
    fail = false;
    fireEvent.click(within(box).getByRole("button", { name: "Send" }));
    await screen.findByTestId("comment-k2");
    const [one, two] = sent("comment_add");
    expect(one).toEqual(two);
    expect(one).toMatchObject({ id: "c1", text: "Name a date", visible_to: "author", anchor: { kind: "task", ref: "t1" } });
    expect(String(one?.client_id)).toMatch(/^[0-9a-f-]{36}$/);
    expect(screen.getByRole("button", { name: "Comment: Send the fix" }).textContent).toBe("Comment (1)");
  });

  it("a moment outside the call cannot be sent", async () => {
    answer = (a) => (a.op === "comments" ? { ok: true, comments: [] } : { ok: true });
    colleague(detail());
    const box = await screen.findByTestId("comments");
    fireEvent.change(screen.getByLabelText("Write a comment"), { target: { value: "Here" } });
    fireEvent.change(screen.getByLabelText("What the comment is about"), { target: { value: "moment" } });
    fireEvent.change(screen.getByLabelText("Time in the call"), { target: { value: "45:00" } });
    expect((within(box).getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Time in the call"), { target: { value: "12:34" } });
    fireEvent.click(within(box).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(sent("comment_add")[0]).toMatchObject({ anchor: { kind: "moment", at_s: 754 } }));
  });

  it("only my own are edited, a reply follows its comment, and delete asks first", async () => {
    answer = (a) => (a.op === "comments" ? { ok: true, comments: [comment(), comment({ id: "k5", mine: false, author: "Emily", author_id: "p1", text: "Done" })] }
      : a.op === "comment_add" ? { ok: true, comment: comment({ id: "r1", parent_id: "k1", text: "Yes" }) }
      : a.op === "comment_edit" ? { ok: true, comment: comment({ text: "Better", edited_at: at(18, 13) }) } : { ok: true });
    colleague(detail());
    const mine = await screen.findByTestId("comment-k1");
    const hers = screen.getByTestId("comment-k5");
    expect(within(hers).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(hers).queryByRole("button", { name: "Delete" })).toBeNull();
    fireEvent.click(within(mine).getByRole("button", { name: "Reply" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Reply" }), { target: { value: "Yes" } });
    fireEvent.submit(screen.getByRole("textbox", { name: "Reply" }));
    await screen.findByTestId("comment-r1");
    expect(sent("comment_add")[0]).toMatchObject({ parent_id: "k1", visible_to: "author", text: "Yes" });
    fireEvent.click(within(screen.getByTestId("comment-k1")).getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Edit" }), { target: { value: "Better" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Better");
    expect(sent("comment_edit")[0]).toEqual({ org: "org-a", id: "c1", comment_id: "k1", text: "Better", visible_to: "author" });
    fireEvent.click(within(screen.getByTestId("comment-k1")).getByRole("button", { name: "Delete" }));
    expect(sent("comment_delete")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete with the replies" }));
    await waitFor(() => expect(screen.queryByTestId("comment-r1")).toBeNull());
    expect(screen.queryByTestId("comment-k1")).toBeNull();
  });
});

describe("items of an editor", () => {
  const may = { level: "edit" as const, can_comment: true, can_edit: true, can_set: false };
  it("send only what changed, and a stale one reads the call again", async () => {
    let n = 0;
    answer = (a) => (a.op === "comments" ? { ok: true, comments: [] } : a.op === "item_edit" ? (n++ ? { ok: true, item: { id: "t1", text: "Send it", who: "Mike", status: "done", due: "", rev: 7 } }
      : { ok: false, code: 409, conflict: true, current: { id: "t1", text: "", who: "", status: "open", due: "", rev: 6 } })
      : a.op === "call" ? { ok: true, call: detail({ access: may, tasks: [{ id: "t1", text: "Send the fix now", who: "Mike", status: "open", due: "", rev: 6 }] }) } : { ok: true });
    colleague(detail({ access: may }));
    expect(screen.queryByText("Who can open it")).toBeNull();
    expect(screen.queryByText("Read only", { exact: false })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Edit: Send the fix" }));
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "done" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Someone changed this first");
    expect(sent("item_edit")[0]).toEqual({ org: "org-a", id: "c1", item: "t1", rev: 4, changes: { status: "done" } });
    fireEvent.click(screen.getByRole("button", { name: "Show the current version" }));
    await screen.findByDisplayValue("Send the fix now");
    fireEvent.change(screen.getByLabelText("Task"), { target: { value: "Send it" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Send it (Mike)");
    expect(sent("item_edit")[1]).toMatchObject({ rev: 6, changes: { text: "Send it" } });
  });
  it("a call full of items says so and offers no reload", async () => {
    answer = (a) => (a.op === "item_add" ? { ok: false, code: 409, error: "items_full", refused: "items_full" } : { ok: true, comments: [] });
    colleague(detail({ access: may }));
    fireEvent.click(within(screen.getByTestId("items-risk")).getByRole("button", { name: "Add" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Risk" }), { target: { value: "Late" } });
    fireEvent.submit(screen.getByRole("textbox", { name: "Risk" }));
    expect((await screen.findByRole("alert")).textContent).toContain("no room for more items");
    expect(screen.queryByRole("button", { name: "Show the current version" })).toBeNull();
  });
  it("adds one", async () => {
    answer = (a) => (a.op === "item_add" ? { ok: true, item: { id: "r9", text: "Late", who: "", status: "open", due: "", rev: 1 } } : { ok: true, comments: [] });
    colleague(detail({ access: may }));
    fireEvent.click(within(screen.getByTestId("items-risk")).getByRole("button", { name: "Add" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Risk" }), { target: { value: "Late" } });
    fireEvent.submit(screen.getByRole("textbox", { name: "Risk" }));
    await screen.findByRole("button", { name: "Edit: Late" });
    expect(sent("item_add")[0]).toMatchObject({ kind: "risk", text: "Late" });
  });
});

describe("Who can open it", () => {
  const open = async (set: (a: Args) => unknown) => {
    answer = (a) => (a.op === "access" ? { ok: true, access: access() } : a.op === "access_set" ? set(a) : { ok: true, comments: [] });
    colleague(detail());
    fireEvent.click(screen.getByRole("button", { name: "Who can open it" }));
    await screen.findByTestId("access-p2");
  };
  const box = (n: string) => screen.getByRole("checkbox", { name: n }) as HTMLInputElement;

  it("shows locked rows as locked and saves ticks, an added person and the team at the read revision", async () => {
    await open(() => ({ ok: true, access: access({ rev: 4, team_level: "open" }) }));
    expect([box("Emily: Open").disabled, box("Emily: Edit").checked, box("You: Comment").disabled, box("You: Edit").disabled]).toEqual([true, true, true, false]);
    const save = screen.getByRole("button", { name: "Save" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(box("James: Edit"));
    expect(box("James: Comment").checked).toBe(true);
    fireEvent.click(box("James: Comment"));
    expect([box("James: Open").checked, box("James: Edit").checked]).toEqual([true, false]);
    fireEvent.change(screen.getByLabelText("Add a person"), { target: { value: "p3" } });
    fireEvent.click(box("Sarah: Comment"));
    fireEvent.click(box("Rest of the team: Open"));
    fireEvent.click(save);
    await screen.findByText("Saved");
    expect(sent("access_set")).toEqual([{ org: "org-a", id: "c1", rev: 3, team_level: "open", people: [{ id: "p2", level: "open" }, { id: "p3", level: "comment" }] }]);
  });

  it("a stale save says so, keeps nothing half saved and shows the current list on a click", async () => {
    await open(() => ({ ok: false, code: 409, conflict: true, current: access({ rev: 9, people: [row({ name: "James", level: "edit" })] }) }));
    fireEvent.click(box("Rest of the team: Open"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Someone changed this list");
    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Show the current version" }));
    expect([box("James: Edit").checked, box("Rest of the team: Open").checked]).toEqual([true, false]);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("my own call page", () => {
  it("shows nothing when sharing is off, the server is older or there is no network", async () => {
    for (const a of [{ ok: true, off: true }, { ok: false, offline: true }, { ok: true, call: detail({ access: null }) }]) {
      answer = () => a;
      const { container } = render(<OwnSharing t={t} lang="en" org="org-a" id="c1" />);
      await new Promise((r) => setTimeout(r, 5));
      expect(container.textContent).toBe("");
      cleanup();
    }
  });
  it("the person who held the call writes to everyone or to themselves and may delete a colleague's comment", async () => {
    answer = (a) => (a.op === "sharing" ? { ok: true, me: "p1", call: detail({ access: { level: "edit", can_comment: true, can_edit: true, can_set: true } }) }
      : { ok: true, comments: [comment({ mine: false })] });
    render(<OwnSharing t={t} lang="en" org="org-a" id="c1" />);
    const box = await screen.findByTestId("comments");
    expect([...(within(box).getByLabelText("Who sees it") as HTMLSelectElement).options].map((o) => o.value)).toEqual(["all", "me"]);
    expect(within(box).getByRole("button", { name: "Delete" })).toBeTruthy();
    expect(within(box).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(box.textContent).toContain("You and Mike");
    expect(screen.getByRole("button", { name: "Who can open it" })).toBeTruthy();
  });
});
