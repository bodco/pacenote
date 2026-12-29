// @vitest-environment jsdom
// PB-403 (parity E9, M02): Home as the Mac's Day screen, with the shell faked. The next call on top (name, time, the
// state of its preparation, one main action), the week's time line in project colours, two calls at one time ask
// which one is joined (the core's answer, day_plan.day_op, decides; the page never picks one).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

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

import { DayBoard, dayKey, laneGroups, parseDay, recordingsOf, weekAhead, type Actions, type DayRow } from "../src/dayhome";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";
import type { UpEvent } from "../src/calendar";
import { PROJECT_FILL } from "../src/palette";

const t = translator("en");
const NOW = new Date(2026, 11, 28, 9, 50);           // a Monday
const at = (h: number, m = 0, day = 28) => new Date(2026, 11, day, h, m).toISOString();
const ev = (key: string, title: string, h: number, place: UpEvent["place"] = "up_next"): UpEvent => ({
  key, id: key, account: "mike@example.com", title, start: at(h), end: at(h, 30), link: null, place, people: [],
});
const row = (id: string, h: number, over: Partial<DayRow> = {}): DayRow => ({
  id, kind: "event", start: at(h), end: at(h, 30), lane: [0, 1], project: null, slot: null, over: false, standing: ["alone"], ...over,
});
const plan = (rows: DayRow[], opening: string | null) => ({
  ok: true, day: "2026-12-28", strip: ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"], hours: [9, 17],
  rows, dots: { "2026-12-28": rows.map((r) => r.slot) }, opening,
});

function ctx(over: Partial<Ctx> = {}): Ctx {
  return { t, lang: "en", now: NOW.getTime(), recent: [], langs: ["en"], setLangs: vi.fn(), setTitle: vi.fn(), startCall: vi.fn(), report: vi.fn(), ...over } as unknown as Ctx;
}
function acts(over: Partial<Actions> = {}): Actions {
  return { canStart: true, openNotes: vi.fn(), prepare: vi.fn(), newCall: vi.fn(), planCall: vi.fn(), transcribe: vi.fn(), goSettings: vi.fn(), ...over };
}
const lastPlan = () => [...calls].reverse().find((x) => x.cmd === "pn_day_plan")?.args as { op: string; body: Record<string, unknown> } | undefined;

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("the day's helpers", () => {
  it("reads the calendar to the end of the week, names days in the computer's calendar, keeps recordings apart", () => {
    expect(weekAhead(NOW)).toBe(Math.ceil((new Date(2027, 0, 4).getTime() - NOW.getTime()) / 3_600_000));
    expect(weekAhead(new Date(2027, 0, 3, 23, 30))).toBe(1);
    expect(weekAhead(new Date(2026, 11, 28, 0, 0))).toBe(168);
    expect(dayKey(NOW)).toBe("2026-12-28");
    expect(recordingsOf([{ id: "c1", title: "Standup", date: "2026-12-28", time: "09:00", minutes: 15, hasNotes: true },
      { id: "c2", title: "No time", date: "2026-12-28", time: null, minutes: null, hasNotes: false }]))
      .toEqual([{ id: "rec:c1", title: "Standup", start: "2026-12-28T09:00:00", minutes: 15 }]);
    expect(parseDay({ ok: false })).toBeNull();
    expect(parseDay(plan([], null))?.opening).toBeNull();
  });

  it("puts calls at one time side by side in their lanes' order, and the others alone", () => {
    const a = row("a", 10, { lane: [0, 2], end: at(11) });
    const b = row("b", 10, { lane: [1, 2], start: at(10, 30) });
    const c = row("c", 12);
    expect(laneGroups([c, b, a]).map((g) => g.map((r) => r.id))).toEqual([["a", "b"], ["c"]]);
  });
});

describe("the next call on top", () => {
  it("shows its name, time, the state of its preparation and one main action: Prepare before, Start once ready", async () => {
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [ev("k1", "Weekly sync with Emily", 10)] },
      pn_day_plan: plan([row("k1", 10)], "k1"),
      pn_sheet: { found: false },
    };
    const a = acts();
    render(<DayBoard c={ctx()} a={a} />);
    const hero = await screen.findByTestId("next-call");
    // the card waits for the calendar and the core's plan, then fills in (never a flash of No calls today)
    expect(await within(hero).findByRole("heading", { name: "Weekly sync with Emily" })).toBeTruthy();
    expect(within(hero).getByTestId("next-when").textContent).toMatch(/^10:00/);
    expect(hero.textContent).toContain("in 10 min");
    await waitFor(() => expect(within(hero).getByTestId("next-prep").textContent).toBe("Not ready"));
    const main = hero.querySelectorAll("button.primary");
    expect(main).toHaveLength(1);
    expect(main[0]!.textContent).toBe("Prepare");
    fireEvent.click(main[0]!);
    expect(a.prepare).toHaveBeenCalledWith("Weekly sync with Emily", expect.objectContaining({ key: "k1" }));
    // the call's languages are a button before the start
    expect(within(hero).getByTestId("call-lang")).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_upnext")?.args).toEqual({ aheadH: weekAhead(NOW) });
    expect(calls.find((x) => x.cmd === "pn_sheet")?.args).toEqual({ cmd: "find", req: { title: "Weekly sync with Emily" } });
    cleanup();
    answers.pn_sheet = { found: true, base: "b" };
    render(<DayBoard c={ctx()} a={acts()} />);
    const ready = await screen.findByTestId("next-call");
    await waitFor(() => expect(within(ready).getByTestId("next-prep").textContent).toBe("Ready"));
    expect([...ready.querySelectorAll("button.primary")].map((b) => b.textContent)).toEqual(["Start call"]);
  });

  it("starts the call with its event, and keeps Start off while the call cannot start", async () => {
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [ev("k1@1", "Weekly sync with Emily", 10)] },
      pn_day_plan: plan([row("k1@1", 10)], "k1@1"), pn_sheet: { found: true }, pn_upnext_started: null,
    };
    const c = ctx();
    render(<DayBoard c={c} a={acts()} />);
    await waitFor(() => expect(screen.getByTestId("next-prep").textContent).toBe("Ready"));
    fireEvent.click(screen.getByRole("button", { name: "Start the call Weekly sync with Emily" }));
    expect(c.startCall).toHaveBeenCalledWith(undefined, "Weekly sync with Emily", expect.objectContaining({ id: "k1@1", link: false }));
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_upnext_started")?.args).toEqual({ key: "k1@1" }));
    cleanup();
    render(<DayBoard c={ctx()} a={acts({ canStart: false })} />);
    expect(await screen.findByRole("button", { name: "Start the call Weekly sync with Emily" })).toHaveProperty("disabled", true);
  });

  it("keeps Start itself when the preparation's state arrives and the buttons swap places", async () => {
    let found: (v: unknown) => void = () => {};
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [ev("k1", "Weekly sync with Emily", 10)] },
      pn_day_plan: plan([row("k1", 10)], "k1"), pn_upnext_started: null,
      pn_sheet: () => new Promise((r) => { found = r; }),
    };
    const c = ctx();
    const a = acts();
    render(<DayBoard c={c} a={a} />);
    const start = await screen.findByRole("button", { name: "Start the call Weekly sync with Emily" });
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_sheet")).toBe(true));
    found({ found: true });
    await waitFor(() => expect(screen.getByTestId("next-prep").textContent).toBe("Ready"));
    expect(start.className).toBe("primary");
    fireEvent.click(start);
    expect(c.startCall).toHaveBeenCalled();
    expect(a.prepare).not.toHaveBeenCalled();
  });

  it("asks which of two calls at the same time is joined, and a join goes to the core", async () => {
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [ev("a", "Orbit review", 10), ev("b", "Northwind call", 10)] },
      pn_day_plan: (x: unknown) => {
        const { op, body } = x as { op: string; body: { id?: string } };
        if (op === "join") return plan([row("a", 10, { lane: [0, 2], standing: body.id === "a" ? ["joined", ["b"]] : ["left", "b"] }),
          row("b", 10, { lane: [1, 2], standing: body.id === "b" ? ["joined", ["a"]] : ["left", "a"] })], body.id ?? null);
        return plan([row("a", 10, { lane: [0, 2], standing: ["ask", ["b"]] }), row("b", 10, { lane: [1, 2], standing: ["ask", ["a"]] })], "a");
      },
    };
    render(<DayBoard c={ctx()} a={acts()} />);
    const hero = await screen.findByTestId("next-call");
    await waitFor(() => expect(within(hero).getByRole("heading").textContent).toBe("Two calls at the same time. Which one are you joining?"));
    fireEvent.click(within(hero).getByRole("button", { name: "Join this one: Northwind call" }));
    await waitFor(() => expect(lastPlan()?.op).toBe("join"));
    expect(lastPlan()?.body.id).toBe("b");
    expect((lastPlan()?.body.events as { id: string }[]).map((e) => e.id)).toEqual(["a", "b"]);
    const joined = await screen.findByRole("heading", { name: "Northwind call" });
    const card = joined.closest("section")!;
    expect(card.textContent).toContain("At the same time: Orbit review");
    fireEvent.click(within(card).getByRole("button", { name: "Swap" }));
    await waitFor(() => expect(lastPlan()?.body.id).toBe("a"));
  });

  it("with no call left says so, offers Plan a call and why the calendar is empty", async () => {
    answers = { pn_upnext: { enabled: true, accounts: [], events: [], empty: "no_account" } };
    const a = acts();
    render(<DayBoard c={ctx()} a={a} />);
    const hero = await screen.findByTestId("next-call");
    expect((await within(hero).findByRole("heading")).textContent).toBe("No calls today");
    expect((await screen.findByTestId("upnext-empty")).textContent).toContain("Connect your Google Calendar");
    fireEvent.click(within(hero).getByRole("button", { name: "Open Settings" }));
    expect(a.goSettings).toHaveBeenCalled();
    fireEvent.click(within(hero).getByRole("button", { name: "Plan a call" }));
    expect(a.planCall).toHaveBeenCalled();
  });
});

describe("a call that is over", () => {
  it("opens a recorded event's call, and a missed one offers Transcribe a recording", async () => {
    const past = { ...ev("k0", "Planning with Mike", 8), end: at(8, 30) };
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [past] },
      pn_day_plan: plan([row("k0", 8, { over: true, record: "rec:c1" })], null),
    };
    const a = acts();
    const c = ctx({ recent: [{ id: "c1", title: "Planning with Mike", date: "2026-12-28", time: "08:00", minutes: 30, hasNotes: true }] });
    render(<DayBoard c={c} a={a} />);
    const line = await screen.findByTestId("day-line");
    const item = await within(line).findByRole("button", { name: /Planning with Mike$/ });
    expect(item.getAttribute("data-look")).toBe("over");
    fireEvent.click(item);
    fireEvent.click(await within(screen.getByTestId("next-call")).findByRole("button", { name: "Open call" }));
    expect(a.openNotes).toHaveBeenCalledWith("c1");
    cleanup();
    answers.pn_day_plan = plan([row("k0", 8, { over: true })], null);
    const b = acts();
    render(<DayBoard c={ctx()} a={b} />);
    const line2 = await screen.findByTestId("day-line");
    fireEvent.click(await within(line2).findByRole("button", { name: /Planning with Mike$/ }));
    fireEvent.click(await within(screen.getByTestId("next-call")).findByRole("button", { name: "Transcribe a recording" }));
    expect(b.transcribe).toHaveBeenCalled();
  });
});

describe("the week's time line", () => {
  it("draws the open day's calls in their projects' colours, a recording quieter, and a day of the strip opens that day", async () => {
    answers = {
      pn_upnext: { enabled: true, accounts: [], empty: null, events: [ev("k1", "Orbit Launch weekly", 10)] },
      pn_day_plan: plan([row("rec:c1", 9, { kind: "recording", over: true }), row("k1", 10, { slot: 2, project: "project:orbit" })], "k1"),
    };
    const c = ctx({ recent: [{ id: "c1", title: "Standup", date: "2026-12-28", time: "09:00", minutes: 15, hasNotes: true }] });
    render(<DayBoard c={c} a={acts()} />);
    const line = await screen.findByTestId("day-line");
    const item = await within(line).findByRole("button", { name: /, Orbit Launch weekly$/ });   // the row; its Prepare is named "Prepare the call ..." (PB-402)
    expect(item.style.getPropertyValue("--proj-fill")).toBe(PROJECT_FILL[2]);
    expect(item.getAttribute("aria-current")).toBe("true");             // the open call
    const rec = within(line).getByRole("button", { name: /Standup$/ });
    expect(rec.getAttribute("data-look")).toBe("over");
    expect((lastPlan()?.body.recordings as { id: string }[]).map((r) => r.id)).toEqual(["rec:c1"]);
    fireEvent.click(rec);                                                // a recorded call opens on top
    expect(await within(screen.getByTestId("next-call")).findByRole("button", { name: "Open call" })).toBeTruthy();
    const days = within(line).getByRole("group", { name: "This week" });
    expect(within(days).getAllByRole("button")).toHaveLength(5);
    fireEvent.click(within(days).getAllByRole("button")[1]!);
    await waitFor(() => expect(lastPlan()?.body.day).toBe("2026-12-29"));
  });
});
