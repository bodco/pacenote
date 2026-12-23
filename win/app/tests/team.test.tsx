// @vitest-environment jsdom
// E7: the Team tab for a lead (the Mac's TeamTab.swift) over pn_server and livetips_m0.team_calls.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { module: string; op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { TeamScreen, ViewsCard, errorText, length, percent, rowTitle, teamOrgs, type TeamCall, readable } from "../src/team";
import { translator } from "../src/i18n";

const t = translator("en");
const call = (o: Partial<TeamCall>): TeamCall => ({ id: "c1", owner_id: "p1", owner_name: "Emily", project_name: "Northwind", title: "Pricing",
  start: "2026-12-15T10:00:00Z", duration_s: 1800, is_private: false, has_summary: true, has_sheet: false, has_recording: false, series_key: "", ...o });

afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); });

describe("the Team tab", () => {
  it("formats as the Mac does", () => {
    expect(percent(0.42)).toBe("42%");
    expect(percent(null)).toBe("-");
    expect(length(1800)).toBe("30 min");
    expect(length(5400)).toBe("1 h 30 min");
    expect(rowTitle(t, call({ is_private: true, title: null }))).toBe("Private call");
    expect(errorText(t, { ok: false, code: 403 })).toBe("Your organization's plan does not include the team view.");
    expect(errorText(t, { ok: false, offline: true })).toBe("No connection to the Pacenote server. Try again later.");
  });

  it("is offered only for the orgs the core lists", async () => {
    answer = () => ({ ok: false, signed_in: false });
    expect(await teamOrgs()).toEqual([]);
    answer = () => ({ ok: true, orgs: [{ id: "org-a", name: "Northwind", allow_local_only: true }] });
    expect((await teamOrgs()).map((o) => o.id)).toEqual(["org-a"]);
  });

  it("lists the team's calls, opens one read only, and a private one does not open", async () => {
    answer = (a) => {
      if (a.op === "people") return { ok: true, people: [{ id: "p1", name: "Emily", email: "" }], teams: [] };
      if (a.op === "calls") return { ok: true, items: [call({}), call({ id: "c2", is_private: true, title: null })], next: null };
      if (a.op === "call") return { ok: true, call: { id: "c1", title: "Pricing", is_private: false, start: null, duration_s: 1800, summary: "We agreed.",
        decisions: [{ id: "d", text: "Go", who: "Emily", status: "", due: "" }], tasks: [], risks: [], recording: null, transcript: null } };
      return { ok: true };
    };
    render(<TeamScreen t={t} lang="en" orgs={[{ id: "org-a", name: "Northwind", allow_local_only: true }]} />);
    expect((await screen.findByTestId("team-calls")).textContent).toContain("Private call");
    const calls = invoke.mock.calls.map((c) => c[1] as Args).filter((a) => a.op === "calls");
    expect(calls[0]).toEqual({ module: "livetips_m0.team_calls", op: "calls", args: { org: "org-a", filter: { period: "days30", people: [] } } });
    expect(screen.queryAllByRole("button", { name: "Private call" })).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Pricing" }));
    expect(await screen.findByText("We agreed.")).toBeTruthy();
    expect(screen.getByText("Read only", { exact: false })).toBeTruthy();
    expect(screen.getByText("Go (Emily)")).toBeTruthy();
  });

  it("says the plan does not include the team view", async () => {
    answer = (a) => (a.op === "people" ? { ok: true, people: [] } : { ok: false, code: 403, error: "plan" });
    render(<TeamScreen t={t} lang="en" orgs={[{ id: "org-a", name: "Northwind", allow_local_only: true }]} />);
    expect((await screen.findByRole("alert")).textContent).toBe("Your organization's plan does not include the team view.");
  });

  it("shows who viewed my calls, and nothing when signed out", async () => {
    answer = () => ({ ok: true, views: [{ call_id: "c1", title: "Pricing", viewer: "Emily", at: null, reason_key: "views.reason.lead" }] });
    render(<ViewsCard t={t} lang="en" />);
    fireEvent.click(screen.getByText("Show who viewed my calls"));
    expect(await screen.findByText(/Pricing · Emily/)).toBeTruthy();
    cleanup();
    answer = () => ({ ok: false, signed_in: false });
    const { container } = render(<ViewsCard t={t} lang="en" />);
    fireEvent.click(screen.getByText("Show who viewed my calls"));
    await waitFor(() => expect(container.querySelector("#h-views")).toBeNull());
  });
});

describe("a colleague's notes", () => {
  it("are shown without the file's head, the time after the line", () => {
    const notes = "# Call notes: orbit weekly\nDate and time: 2026-12-22\nParticipants: theirs: Emily\n\n## Meeting notes\n\n### TL;DR\nThe pilot starts on Monday.\n\n### Decisions\n- [14:05:16] Emily: option 2\n- Mike: no time here";
    expect(readable(notes)).toBe("### TL;DR\nThe pilot starts on Monday.\n\n### Decisions\n- Emily: option 2 (14:05)\n- Mike: no time here");
    expect(readable("Plain words\n## Next")).toBe("Plain words\n## Next");
    expect(readable("# Only a title")).toBe("");
    expect(readable(notes + '\n\n### Evidence\n{"list": "decisions", "n": 1}\n\n## Summary\nWords\n\nCoverage: transcript 10:00-10:09.'))
      .toBe(readable(notes) + "\n\n## Summary\nWords");
  });
});
