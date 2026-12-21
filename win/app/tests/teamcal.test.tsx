// @vitest-environment jsdom
// G5: the team calendar's window parts (the Mac's TeamCalendarSync.swift Home and Settings parts) over pn_server.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";

type Args = { module: string; op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { HomeTeam, TeamCalendarLine, TeamCalendarSettings, emptyNote, peopleKey, storedFilter, useTeamHome } from "../src/teamcal";
import { translator } from "../src/i18n";

const t = translator("en");
const settings = (o: Record<string, unknown> = {}) => ({ ok: true, email: "mike@example.com",
  team: { on: true, ticked: [], notice_seen: false }, phone: { on: false, ticked: [] },
  calendars: [{ key: "g:mike@example.com|primary", account: "mike@example.com", name: "Mike", team: false, phone: false }], ...o });
const accounts = [{ email: "mike@example.com", status: "ok" as const, calendars: [{ id: "primary", name: "Mike", primary: true, on: true }] }];

afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); localStorage.clear(); });

describe("the team calendar", () => {
  it("has the Mac's small rules", () => {
    expect(peopleKey(1)).toBe("teamcal.people.one");
    expect(peopleKey(3)).toBe("teamcal.people");
    expect(emptyNote(0, false, false)).toBe("teamcal.home.loading");
    expect(emptyNote(0, true, false)).toBe("teamcal.home.empty");
    expect(emptyNote(0, true, true)).toBe("teamcal.home.failed");
    expect(emptyNote(2, true, true)).toBeNull();
    expect(storedFilter()).toBe("mine");
  });

  it("ticks a calendar for the team lead in Settings, the calendars passed with their accounts", async () => {
    answer = (a) => (a.op === "set" ? settings({ team: { on: true, ticked: ["g:mike@example.com|primary"], notice_seen: false },
      calendars: [{ key: "g:mike@example.com|primary", account: "mike@example.com", name: "Mike", team: true, phone: false }] }) : settings());
    render(<TeamCalendarSettings t={t} accounts={accounts} />);
    const box = await screen.findByLabelText("Show Mike to my team lead");
    fireEvent.click(box);
    await waitFor(() => expect((screen.getByLabelText("Show Mike to my team lead") as HTMLInputElement).checked).toBe(true));
    const set = invoke.mock.calls.map((c) => c[1] as Args).find((a) => a.op === "set")!;
    expect(set.args).toEqual({ ticked: ["g:mike@example.com|primary"], calendars: [{ account: "mike@example.com", id: "primary", name: "Mike" }] });
  });

  it("keeps the phone off until turned on, then ticks a calendar for the phone", async () => {
    answer = (a) => (a.op === "set" && (a.args.phone as { on?: boolean })?.on ? settings({ phone: { on: true, ticked: [] } }) : settings());
    render(<TeamCalendarSettings t={t} accounts={accounts} />);
    const box = await screen.findByLabelText("Show Mike on my phone");
    expect((box as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("Show my calls on the phone"));
    await waitFor(() => expect((screen.getByLabelText("Show Mike on my phone") as HTMLInputElement).disabled).toBe(false));
    fireEvent.click(screen.getByLabelText("Show Mike on my phone"));
    const sets = invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === "set");
    expect(sets.map((a) => a.args.phone)).toEqual([{ on: true }, { ticked: ["g:mike@example.com|primary"] }]);
  });

  it("is hidden in Settings when signed out", async () => {
    answer = () => ({ ok: false, signed_in: false });
    const { container } = render(<TeamCalendarSettings t={t} accounts={accounts} />);
    await waitFor(() => expect(invoke).toHaveBeenCalled());
    expect(container.querySelector("[data-testid=teamcal-settings]")).toBeNull();
  });

  it("tells a person once that a lead may see calendars; OK shares nothing", async () => {
    answer = (a) => (a.op === "settings" ? settings({ lead_org: true }) : settings({ team: { on: true, ticked: [], notice_seen: true } }));
    render(<TeamCalendarLine t={t} goSettings={() => {}} />);
    fireEvent.click(await screen.findByText("OK"));
    await waitFor(() => expect(screen.queryByTestId("teamcal-line")).toBeNull());
    const set = invoke.mock.calls.map((c) => c[1] as Args).find((a) => a.op === "set")!;
    expect(set.args).toEqual({ notice: true });
  });

  it("shows a lead the team's calls and calendar when the filter shows the team", async () => {
    answer = () => ({ ok: true, lead: true, failed: false, calls_failed: false,
      calls: [{ id: "c1", org_id: "org-a", owner_id: "u1", owner_name: "Emily", project_name: "Northwind", title: "Pricing", start: null,
        duration_s: 1800, is_private: false, has_summary: true, has_sheet: false, has_recording: false, series_key: "" }],
      shared: [{ org_id: "org-a", owner_id: "u1", owner_name: "Emily", title: "Review", start: "2026-12-21T15:00:00Z", end: "2026-12-21T16:00:00Z",
        attendees: 3, link: "https://meet.google.com/abc" }] });
    const { result } = renderHook(() => useTeamHome());
    await waitFor(() => expect(result.current.lead).toBe(true));
    expect(result.current.filter).toBe("mine");
    const { rerender } = render(<HomeTeam t={t} lang="en" team={result.current} />);
    expect(screen.queryByTestId("teamcal-rows")).toBeNull();
    result.current.setFilter("all");
    await waitFor(() => expect(result.current.showsTeam).toBe(true));
    rerender(<HomeTeam t={t} lang="en" team={result.current} />);
    expect(screen.getByTestId("team-recent").textContent).toContain("Emily · Northwind · 30 min");
    expect(screen.getByTestId("teamcal-rows").textContent).toContain("Emily · 3 people");
    fireEvent.click(screen.getByText("Join"));
    expect(invoke).toHaveBeenCalledWith("pn_open_call_link", { url: "https://meet.google.com/abc" });
    expect(localStorage.getItem("pn.teamcal.filter")).toBe("all");
  });
});
