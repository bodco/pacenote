// @vitest-environment jsdom
// PB-456 (D7): Settings > Outlook calendar and Outlook on Home's Up next, with the shell faked.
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

import { OutlookCalendar } from "../src/Outlook";
import { GoogleCalendar } from "../src/GoogleCalendar";
import { emptyKey } from "../src/UpNext";
import { DayBoard, type Actions } from "../src/dayhome";
import { outlookSigninError, parseUpNext } from "../src/calendar";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const uk = translator("uk");
const ME = "mike@example.com";

function ctx(over: Partial<Ctx> = {}): Ctx {
  return { t, lang: "en", now: Date.now(), recent: [], langs: ["en"], setLangs: vi.fn(), startCall: vi.fn(), report: vi.fn(), ...over } as unknown as Ctx;
}

const outlookAccount = (cals = [{ id: "AAMk/def=", name: "Calendar", primary: true, on: true }, { id: "AAMk/b=", name: "Birthdays", primary: false, on: false }]) =>
  ({ email: ME, status: "ok", provider: "microsoft", calendars: cals });

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("without the Outlook client id", () => {
  it("shows nothing and reads nothing", async () => {
    answers = { pn_outlook_status: { enabled: false, accounts: [] } };
    const { container } = render(<OutlookCalendar c={ctx()} />);
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_outlook_status")).toBe(true));
    expect(container.innerHTML).toBe("");
    expect(calls.map((c) => c.cmd)).toEqual(["pn_outlook_status"]);
  });

  it("is also not there in a shell without the command", async () => {
    const { container } = render(<OutlookCalendar c={ctx()} />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.innerHTML).toBe("");
  });

  it("keeps Home's words about Google", () => {
    const d = parseUpNext({ enabled: true, accounts: [], events: [], empty: "no_account" });
    expect(d.outlook).toBeUndefined();
    expect(emptyKey(d)).toBe("upnext.empty.no_account");
    expect(emptyKey({ ...d, outlook: true })).toBe("upnext.empty.no_account_any");
    expect(emptyKey({ ...d, outlook: true, empty: "all_off" })).toBe("upnext.empty.all_off");
  });
});

describe("Settings > Outlook calendar", () => {
  it("connects an account in the browser and ticks its calendars", async () => {
    answers = { pn_outlook_status: { enabled: true, accounts: [] }, pn_outlook_signin: { email: ME, calendar: true } };
    render(<OutlookCalendar c={ctx()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect Outlook calendar" }));
    answers.pn_outlook_status = { enabled: true, accounts: [{ email: ME, calendar: true }] };
    answers.pn_upnext = { enabled: true, outlook: true, empty: null, events: [], accounts: [outlookAccount()] };
    expect(await screen.findByText(`${ME} is connected.`)).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_outlook_signin")?.args).toEqual({ hint: null });
    const b = await screen.findByRole("checkbox", { name: "Birthdays" });
    answers.pn_outlook_calendar_set = null;
    fireEvent.click(b);
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_outlook_calendar_set")?.args).toEqual({ email: ME, id: "AAMk/b=", on: true }));
    expect(screen.getByRole("button", { name: "Add another Microsoft account" })).toBeTruthy();
  });

  it("a refused sign-in is a plain line; Sign in again carries the address; Disconnect asks first", async () => {
    answers = {
      pn_outlook_status: { enabled: true, accounts: [{ email: ME, calendar: true }] },
      pn_upnext: { enabled: true, outlook: true, events: [], empty: "reconnect", accounts: [{ ...outlookAccount([]), status: "reconnect" }] },
      pn_outlook_signin: new Error("outlook_denied"),
      pn_outlook_remove: null,
    };
    const c = ctx();
    render(<OutlookCalendar c={c} />);
    expect(await screen.findByText("Microsoft ended this access. Sign in again.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Sign in again" }));
    expect(await screen.findByText("Microsoft access was not allowed.")).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_outlook_signin")?.args).toEqual({ hint: ME });
    expect(c.report).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(calls.some((x) => x.cmd === "pn_outlook_remove")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Disconnect" }).at(-1)!);
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_outlook_remove")?.args).toEqual({ email: ME }));
    expect(await screen.findByText(`${ME} is disconnected.`)).toBeTruthy();
  });

  it("holds the team and phone calendar boxes when there is no Google account, with Outlook keys", async () => {
    answers = {
      pn_outlook_status: { enabled: true, accounts: [{ email: ME, calendar: true }] },
      pn_upnext: { enabled: true, outlook: true, events: [], empty: null, accounts: [outlookAccount()] },
      pn_server: { ok: true, email: ME, team: { on: false, ticked: [], notice_seen: true }, phone: { on: false, ticked: [] },
        calendars: [{ key: `m:${ME}|AAMk/def=`, account: ME, name: "Calendar", team: false, phone: false }] },
    };
    render(<OutlookCalendar c={ctx()} />);
    expect(await screen.findByTestId("teamcal-settings")).toBeTruthy();
    const s = calls.find((x) => x.cmd === "pn_server")?.args as { args: { calendars: unknown[] } };
    expect(s.args.calendars[0]).toEqual({ account: ME, id: "AAMk/def=", name: "Calendar", provider: "microsoft" });
  });

  it("leaves the boxes to the Google card when a Google account is there, and that card skips Outlook's", async () => {
    const google = { email: ME, status: "ok", calendars: [{ id: "primary", name: "Mike", primary: true, on: true }] };
    answers = {
      pn_outlook_status: { enabled: true, accounts: [{ email: ME, calendar: true }] },
      pn_google_status: { enabled: true, accounts: [{ email: ME, calendar: true }] },
      pn_upnext: { enabled: true, outlook: true, events: [], empty: null, accounts: [google, outlookAccount()] },
    };
    render(<><GoogleCalendar c={ctx()} /><OutlookCalendar c={ctx()} /></>);
    const card = await screen.findByTestId("outlook-card");
    await waitFor(() => expect(card.textContent).toContain("Birthdays"));
    expect(card.querySelector("[data-testid=teamcal-settings]")).toBeNull();
    const gcard = (await screen.findAllByTestId("google-account"))[0]!;
    await waitFor(() => expect(gcard.textContent).toContain("Mike"));
    expect(gcard.textContent).not.toContain("Birthdays");
  });
});

describe("Outlook on Home", () => {
  const acts = { canStart: true, openNotes: vi.fn(), prepare: vi.fn(), newCall: vi.fn(), planCall: vi.fn(), transcribe: vi.fn(), goSettings: vi.fn() } as Actions;
  it("shows an Outlook event as a Google one and names both calendars when empty", async () => {
    const teams = "https://teams.microsoft.com/l/meetup-join/1";
    answers = { pn_upnext: { enabled: true, outlook: true, accounts: [outlookAccount()], empty: null, events: [
      { key: "0400@1", id: "AAMk1", uid: "0400", account: ME, title: "Planning with Emily", start: new Date(Date.now() + 600000).toISOString(),
        end: new Date(Date.now() + 2400000).toISOString(), link: teams, place: "up_next", people: [], provider: "microsoft" }] },
      pn_day_plan: { ok: true, day: "x", strip: [], hours: [9, 17], dots: {}, opening: "0400@1", rows: [] } };
    render(<DayBoard c={ctx()} a={acts} />);
    expect(await screen.findByRole("button", { name: "Start the call Planning with Emily" })).toBeTruthy();
    cleanup();
    answers = { pn_upnext: { enabled: true, outlook: true, accounts: [], events: [], empty: "no_account" } };
    render(<DayBoard c={ctx()} a={acts} />);
    expect((await screen.findByTestId("upnext-empty")).textContent).toContain("Google or Outlook");
  });

  it("maps the Outlook sign-in errors and has every word in Ukrainian", () => {
    expect(outlookSigninError("outlook_timeout")).toBe("outlook.error.timeout");
    expect(outlookSigninError("google_denied")).toBeNull();
    for (const k of ["outlook.title", "outlook.connect", "outlook.remove", "outlook.confirm", "upnext.empty.no_account_any", "outlook.error.no_client"]) {
      expect(uk(k)).not.toBe(t(k));
      expect(uk(k)).not.toBe(k);
    }
  });
});
