// @vitest-environment jsdom
// D7, D8: Up next on Home and Settings > Google Calendar, with the shell faked.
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
    return a;
  },
}));

import { eventOf } from "../src/UpNext";
import { DayBoard } from "../src/dayhome";
import { LaunchPanel, fromPlan, launchStore, offered, planOf } from "../src/launch";
import { GoogleCalendar } from "../src/GoogleCalendar";
import { groups, parseUpNext, signinError, startsIn, whenText, type UpEvent } from "../src/calendar";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const NOW = new Date(2026, 11, 18, 10, 0);
const at = (h: number, m = 0, day = 18) => new Date(2026, 11, day, h, m).toISOString();
const ev = (key: string, place: UpEvent["place"], h: number, title = `Call ${key}`, day = 18): UpEvent => ({
  key, id: key, account: "mike@example.com", title, start: at(h, 0, day), end: at(h, 30, day), link: null, place, people: [],
});

function ctx(over: Partial<Ctx> = {}): Ctx {
  return { t, lang: "en", now: NOW.getTime(), startCall: vi.fn(), report: vi.fn(), ...over } as unknown as Ctx;
}

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("up next helpers", () => {
  it("orders Now, then Up next, then Missed newest first", () => {
    const g = groups([ev("b", "up_next", 14), ev("m1", "missed", 7), ev("a", "up_next", 11), ev("n", "now", 10), ev("m2", "missed", 8)]);
    expect(g.now.map((e) => e.key)).toEqual(["n"]);
    expect(g.next.map((e) => e.key)).toEqual(["a", "b"]);
    expect(g.missed.map((e) => e.key)).toEqual(["m2", "m1"]);
  });

  it("names the day only when it is not today", () => {
    expect(whenText(t, "en", ev("a", "up_next", 11), NOW)).toMatch(/^11:00\s?(AM)?-11:30\s?(AM)?$/);
    expect(whenText(t, "en", ev("b", "up_next", 9, "x", 19), NOW)).toMatch(/^Tomorrow /);
    expect(startsIn(ev("a", "up_next", 10, "x"), new Date(2026, 11, 18, 9, 45))).toBe(15);
    expect(startsIn(ev("a", "up_next", 14), NOW)).toBeNull();
  });

  it("maps sign-in errors and tolerates odd answers", () => {
    expect(signinError("google_denied")).toBe("google.error.denied");
    expect(signinError("something else")).toBeNull();
    expect(parseUpNext(null)).toEqual({ enabled: false, accounts: [], events: [], empty: null });
  });
});

// PB-403: Up next became Home's day (tests/dayhome.test.tsx): the next call on top starts with its event
describe("the next call on Home", () => {
  const acts = { canStart: true, openNotes: vi.fn(), prepare: vi.fn(), newCall: vi.fn(), planCall: vi.fn(), transcribe: vi.fn(), goSettings: vi.fn() };
  const dayOf = (key: string) => ({ ok: true, day: "2026-12-18", strip: [], hours: [9, 17], dots: {}, opening: key,
    rows: [{ id: key, kind: "event", start: at(10), end: at(10, 30), lane: [0, 1], project: null, slot: null, over: false, standing: ["alone"] }] });

  it("is the day without calendar commands: no calls, nothing read from a calendar", async () => {
    render(<DayBoard c={ctx({ recent: [], langs: ["en"], setLangs: vi.fn() } as Partial<Ctx>)} a={acts} />);
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_upnext")).toBe(true));
    expect(screen.getByTestId("next-call").textContent).toContain("No calls today");
    expect(screen.queryByTestId("upnext-empty")).toBeNull();
  });

  it("opens the meeting where the series opened before, with Wrong place (D11)", async () => {
    const meet = { ...ev("k3@3", "now", 10, "Design review with Mike"), link: "https://meet.google.com/abc-defg-hij" };
    const ways = [{ id: "chrome:Profile 1", kind: "chrome", label: "Chrome, Work (mike@example.com)" }, { id: "browser", kind: "browser", label: "Default browser" }];
    answers = { pn_upnext: { enabled: true, accounts: [], events: [meet], empty: null }, pn_upnext_started: null, pn_day_plan: dayOf("k3@3"),
      pn_open_meeting: { platform: "meet", auto: true, ways, opened: "chrome:Profile 1" } };
    const c = ctx({ recent: [], langs: ["en"], setLangs: vi.fn() } as Partial<Ctx>);
    render(<><LaunchPanel t={t} /><DayBoard c={c} a={acts} /></>);
    fireEvent.click(await screen.findByRole("button", { name: "Start the call Design review with Mike" }));
    expect(c.startCall).toHaveBeenCalledWith(undefined, "Design review with Mike", expect.objectContaining({ id: "k3@3", link: true }));
    expect(await screen.findByText("Opened in Chrome, Work (mike@example.com)")).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_open_meeting")?.args).toEqual({ link: meet.link, series: "Design review with Mike" });
    fireEvent.click(screen.getByRole("button", { name: "Wrong place" }));
    expect(await screen.findByText("Where should it open instead?")).toBeTruthy();
    expect(calls.some((x) => x.cmd === "pn_open_meeting" && (x.args as { wrong?: boolean }).wrong === true)).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Default browser" }));
    expect(await screen.findByText("Opened in Default browser")).toBeTruthy();
    launchStore.set(null);
  });

  it("asks where when nothing is remembered and shows four places first", () => {
    const ways = ["a", "b", "c", "d", "e"].map((id) => ({ id, kind: "chrome", label: id }));
    const l = fromPlan("Weekly sync", "https://meet.google.com/x", planOf({ auto: false, ways }));
    expect([l.opened, l.choosing]).toEqual([null, true]);
    expect(offered(l)).toEqual({ list: ways.slice(0, 4), more: 1 });
    expect(offered({ ...l, all: true }).more).toBe(0);
    expect(eventOf({ ...ev("k9@9", "now", 10), end: "bad" }).endMs).toBeNull();
  });
});

describe("Settings > Google Calendar", () => {
  it("says when this build has no Google sign-in", async () => {
    answers = { pn_google_status: { enabled: false, accounts: [] } };
    render(<GoogleCalendar c={ctx()} />);
    expect((await screen.findByTestId("google-off")).textContent).toContain("off in this build");
  });

  it("connects an account through the browser and shows its calendars to tick", async () => {
    answers = { pn_google_status: { enabled: true, accounts: [] }, pn_google_signin: { email: "mike@example.com", calendar: true } };
    render(<GoogleCalendar c={ctx()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Google Calendar" }));
    answers.pn_google_status = { enabled: true, accounts: [{ email: "mike@example.com", calendar: true }] };
    answers.pn_upnext = { enabled: true, empty: null, events: [], accounts: [{ email: "mike@example.com", status: "ok", calendars: [
      { id: "mike@example.com", name: "Mike", primary: true, on: true }, { id: "team", name: "Team", primary: false, on: false }] }] };
    expect(await screen.findByText("mike@example.com is connected.")).toBeTruthy();
    const team = await screen.findByRole("checkbox", { name: "Team" });
    answers.pn_calendar_set = null;
    fireEvent.click(team);
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_calendar_set")?.args).toEqual({ email: "mike@example.com", id: "team", on: true }));
    expect(calls.find((x) => x.cmd === "pn_google_signin")?.args).toEqual({ hint: null });
  });

  it("offers Sign in again for a lost access, a refused sign-in is a plain line, and Remove asks first", async () => {
    answers = {
      pn_google_status: { enabled: true, accounts: [{ email: "mike@example.com", calendar: true }] },
      pn_upnext: { enabled: true, events: [], empty: "reconnect", accounts: [{ email: "mike@example.com", status: "reconnect", calendars: [] }] },
      pn_google_signin: new Error("google_denied"),
      pn_google_remove: null,
    };
    const c = ctx();
    render(<GoogleCalendar c={c} />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign in again" }));
    expect(await screen.findByText("Google access was not allowed.")).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_google_signin")?.args).toEqual({ hint: "mike@example.com" });
    expect(c.report).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(calls.some((x) => x.cmd === "pn_google_remove")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Remove" }).at(-1)!);
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_google_remove")?.args).toEqual({ email: "mike@example.com" }));
  });
});
