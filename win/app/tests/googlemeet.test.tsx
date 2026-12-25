// @vitest-environment jsdom
// C9: Settings > Google, Allow Meet record per account; the call page's Google Meet record.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: unknown) => {
    calls.push({ cmd, args });
    const a = answers[cmd];
    if (a instanceof Error) throw a.message;
    return a;
  },
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { CallMeet, GoogleMeetRow, meetNote } from "../src/GoogleMeet";
import { eventOf } from "../src/UpNext";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const ctx = () => ({ t: translator("en"), lang: "en", report: vi.fn() }) as unknown as Ctx;
afterEach(() => { cleanup(); calls.length = 0; answers = {}; });

describe("Allow Meet record", () => {
  it("asks for the Meet consent of that account only", async () => {
    answers = { pn_google_allow_meet: { email: "emily@example.com", meet: true } };
    const done = vi.fn();
    render(<GoogleMeetRow c={ctx()} email="emily@example.com" on={false} done={done} />);
    fireEvent.click(screen.getByRole("button", { name: "Allow Meet record" }));
    expect(await screen.findByText("emily@example.com can now read the Google Meet record of a call.")).toBeTruthy();
    expect(calls).toEqual([{ cmd: "pn_google_allow_meet", args: { email: "emily@example.com" } }]);
    expect(done).toHaveBeenCalled();
  });

  it("shows no button once allowed and says when the box was unticked", async () => {
    render(<GoogleMeetRow c={ctx()} email="emily@example.com" on={true} done={() => {}} />);
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();
    answers = { pn_google_allow_meet: { email: "mike@example.com", meet: false } };
    render(<GoogleMeetRow c={ctx()} email="mike@example.com" on={false} done={() => {}} />);
    fireEvent.click(screen.getByRole("button"));
    expect(await screen.findByText("mike@example.com did not allow reading the Google Meet record.")).toBeTruthy();
  });
});

describe("the call page's Google Meet record", () => {
  const google = { enabled: true, accounts: [{ email: "emily@example.com", calendar: true, meet: true }] };

  it("reads on a click and says the Mac's words", async () => {
    answers = { pn_google_status: google, pn_meet_read: { ok: true, found: true, participants: 3, named: 0, transcript: false } };
    render(<CallMeet c={ctx()} id="2026-12-21-1000-weekly-sync.app.md" title="Weekly sync" />);
    fireEvent.click(await screen.findByRole("button", { name: "Google Meet record" }));
    expect(await screen.findByText("Saved 3 participants; Meet had no transcript")).toBeTruthy();
    expect(calls.find((c) => c.cmd === "pn_meet_read")?.args).toEqual({ id: "2026-12-21-1000-weekly-sync.app.md", title: "Weekly sync", lang: "en" });
  });

  it("asks which meeting it was and writes only the answer (MeetPick)", async () => {
    const ask = Array.from({ length: 7 }, (_, i) => ({ conference: `conferenceRecords/r${i}`, label: `10:0${i}-10:30 · Mike Brown` }));
    answers = { pn_google_status: google, pn_meet_read: { ok: true, found: false, reason: "ask", ask },
      pn_meet_pick: { ok: true, found: true, participants: 2, named: 1, transcript: true } };
    render(<CallMeet c={ctx()} id="a.app.md" title="Weekly sync" />);
    fireEvent.click(await screen.findByRole("button", { name: "Google Meet record" }));
    expect(await screen.findByText("Google has no exact match for this call. Which meeting was it?")).toBeTruthy();
    expect(screen.queryByText("Looking for the Google Meet record…")).toBeNull();
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Google Meet record", ...ask.slice(0, 6).map((a) => a.label), "None of these"]);
    expect(calls.some((c) => c.cmd === "pn_meet_pick")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "10:01-10:30 · Mike Brown" }));
    expect(await screen.findByText("Saved the Meet participants and transcript next to the call")).toBeTruthy();
    expect(calls.find((c) => c.cmd === "pn_meet_pick")?.args).toEqual({ id: "a.app.md", conference: "conferenceRecords/r1", title: "Weekly sync", lang: "en" });
    expect(screen.queryByText("None of these")).toBeNull();
  });

  it("None of these writes nothing", async () => {
    answers = { pn_google_status: google, pn_meet_read: { ok: true, found: false, reason: "ask",
      ask: [{ conference: "conferenceRecords/x", label: "09:05-09:55" }] } };
    render(<CallMeet c={ctx()} id="a.app.md" />);
    fireEvent.click(await screen.findByRole("button", { name: "Google Meet record" }));
    fireEvent.click(await screen.findByRole("button", { name: "None of these" }));
    expect(screen.getByText("No Google Meet record for this call")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "09:05-09:55" })).toBeNull();
    expect(calls.some((c) => c.cmd === "pn_meet_pick")).toBe(false);
  });

  it("is not there without a Google account", async () => {
    answers = { pn_google_status: { enabled: true, accounts: [] } };
    render(<CallMeet c={ctx()} id="x.app.md" />);
    await Promise.resolve();
    expect(screen.queryByTestId("call-meet")).toBeNull();
  });

  it("names every outcome", () => {
    const t = translator("en");
    const say = (a: Parameters<typeof meetNote>[0]) => { const n = meetNote(a); return t(n.key, n.vars); };
    expect(say({ ok: true, found: true, participants: 2, transcript: true })).toBe("Saved the Meet participants and transcript next to the call");
    expect(say({ ok: true, found: false, reason: "no_record" })).toBe("No Google Meet record for this call");
    expect(say({ ok: true, found: false, reason: "not_meet" })).toBe("No Google Meet record for this call");
    expect(say({ ok: true, found: false, reason: "no_account" })).toMatch(/^Allow Meet record for a Google account/);
    expect(say({ ok: false, error: "no_scope" })).toMatch(/^Google refused the Meet record/);
    expect(say({ ok: false, error: "offline" })).toMatch(/^No connection to Google/);
    expect(say({ ok: false, error: "google" })).toMatch(/^Google could not give the Meet record/);
    expect(say({ ok: false, error: "reconnect" })).toBe(t("google.reconnect"));
    expect(say({ ok: true, found: false, reason: "unclear" })).toBe("No Google Meet record for this call");
  });
});

describe("a call started from the calendar carries its Meet link", () => {
  const ev = { key: "k", id: "e1", account: "emily@example.com", title: "Weekly sync", start: "2026-12-21T10:00:00Z",
    end: "2026-12-21T10:30:00Z", place: "meet", people: [] } as unknown as Parameters<typeof eventOf>[0];

  it("a Meet link goes to the shell, any other link does not", () => {
    expect(eventOf({ ...ev, link: "https://meet.google.com/abc-defg-hij" })).toEqual({
      id: "e1", endMs: Date.parse("2026-12-21T10:30:00Z"), link: true, startMs: Date.parse("2026-12-21T10:00:00Z"),
      meetLink: "https://meet.google.com/abc-defg-hij", uid: "e1" });
    expect(eventOf({ ...ev, link: "https://zoom.us/j/1" }).meetLink).toBeNull();
    expect(eventOf({ ...ev, link: null }).meetLink).toBeNull();
  });

  it("PB-388: the event's calendar uid goes to the shell (its id without one), as the phone calendar keys it", () => {
    expect(eventOf({ ...ev, link: null, uid: "abc123@google.com" }).uid).toBe("abc123@google.com");
    expect(eventOf({ ...ev, link: null, uid: "" }).uid).toBe("e1");
  });
});
