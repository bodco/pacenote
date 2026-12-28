// @vitest-environment jsdom
// C13: the call page's Analysis (delete, the after-call switch, Sales) and the lead's view in the Team tab.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

let answers: Record<string, (a: Record<string, unknown>) => unknown> = {};
const invoke = vi.fn(async (cmd: string, a?: unknown) => {
  const f = answers[cmd];
  if (!f) throw new Error(`no ${cmd}`);
  return f((a ?? {}) as Record<string, unknown>);
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { CallAnalysis } from "../src/callanalysis";
import { AveragesCard, ColleagueAnalysis, chipText, presetName, sortRows, type Averages } from "../src/teamanalysis";
import { TeamScreen } from "../src/team";
import { translator } from "../src/i18n";

const t = translator("en");
const run = { id: "r1", at: "2026-12-20T12:00:00Z", preset: "regular", preset_name: "Regular", for_me_only: false, state: "scored", score: 64,
  summary: "A short sync.", went_well: [], next_time: [], criteria: [] };
const view = (o: Record<string, unknown> = {}) => ({ ok: true, runs: [run], default: "regular", too_short: false, unreadable: false, auto: false, auto_setting: null,
  presets: [{ key: "regular", name: "Regular", needs_method: false }, { key: "sales", name: "Sales", needs_method: true }], ...o });

afterEach(() => { cleanup(); invoke.mockClear(); answers = {}; vi.restoreAllMocks(); });

describe("the call page's analysis", () => {
  it("offers Sales, deletes every run after a confirm and keeps them on a no", async () => {
    answers.pn_call_analysis = (a) => (a.op === "delete" ? view({ runs: [], code: "deleted" }) : view());
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    await screen.findByTestId("analysis-run");
    expect(screen.getByRole("option", { name: "Sales" })).toBeTruthy();
    fireEvent.click(screen.getByTestId("analysis-delete"));
    expect(confirm).toHaveBeenCalledWith(t("analysiswin.delete.confirm"));
    expect(invoke.mock.calls.filter((c) => (c[1] as { op?: string }).op === "delete")).toHaveLength(0);
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByTestId("analysis-delete"));
    await waitFor(() => expect(screen.queryByTestId("analysis-run")).toBeNull());
    expect(invoke).toHaveBeenCalledWith("pn_call_analysis", { id: "c1", op: "delete" });
  });

  it("says a run is under way instead of deleting", async () => {
    answers.pn_call_analysis = (a) => (a.op === "delete" ? view({ code: "running" }) : view());
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    fireEvent.click(await screen.findByTestId("analysis-delete"));
    expect((await screen.findByTestId("analysis-outcome")).textContent).toBe(t("analysiswin.running_wait"));
    expect(screen.getByTestId("analysis-run")).toBeTruthy();
  });

  it("keeps the after-call switch in the settings", async () => {
    answers.pn_call_analysis = () => view();
    answers.pn_settings_set = () => ({ settings: { analysisAuto: true } });
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    const box = (await screen.findByTestId("analysis-auto")) as HTMLInputElement;
    expect(box.checked).toBe(false);
    fireEvent.click(box);
    await waitFor(() => expect((screen.getByTestId("analysis-auto") as HTMLInputElement).checked).toBe(true));
    expect(invoke).toHaveBeenCalledWith("pn_settings_set", { patch: { analysisAuto: true } });
  });
});

// PB-336 (parity C13): the page says which limit stopped an automatic analysis, with its numbers
const lim = (o: Record<string, unknown>) => ({ reason: null, minutes: 8.7, own_lines: 12, min_minutes: 3, min_own_lines: 10, ...o });

describe("the limit that stopped an analysis (PB-336)", () => {
  it("names the own-lines limit with the numbers, offers Analyze anyway and runs it", async () => {
    answers.pn_call_analysis = (a) => (a.op === "run" ? view({ limits: lim({ own_lines: 7 }) }) : view({ runs: [], limits: lim({ reason: "own_lines", own_lines: 7 }) }));
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    expect((await screen.findByTestId("analysis-limit")).textContent).toBe("Too few of your own lines for an automatic analysis: 7 of 10.");
    expect(screen.queryByText("Too little of the call to judge.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: t("analysis.run_anyway") }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_call_analysis", { id: "c1", op: "run", preset: null }));
  });

  it("names the duration limit with the minutes and offers no click", async () => {
    answers.pn_call_analysis = () => view({ runs: [], too_short: true, limits: lim({ reason: "duration", minutes: 1.4, own_lines: 20 }) });
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    expect((await screen.findByTestId("analysis-limit")).textContent).toBe("This call is 1.4 min long; the analysis needs at least 3 min.");
    expect(screen.queryByRole("button", { name: t("analysis.run_anyway") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("analysis.run_with") })).toBeNull();
  });

  it("says nothing of a limit once the call has a run or when none was missed", async () => {
    answers.pn_call_analysis = () => view({ limits: lim({ reason: "own_lines", own_lines: 7 }) });          // has a run
    const { unmount } = render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    await screen.findByTestId("analysis-run");
    expect(screen.queryByTestId("analysis-limit")).toBeNull();
    unmount();
    answers.pn_call_analysis = () => view({ runs: [], limits: lim({}) });
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    await screen.findByText(t("analysis.sees_none"));
    expect(screen.queryByTestId("analysis-limit")).toBeNull();
    expect(screen.getByRole("button", { name: t("analysis.run_with") })).toBeTruthy();
  });

  it("quotes the limit of a run that a click was refused for", async () => {
    answers.pn_call_analysis = (a) => (a.op === "run" ? view({ runs: [], code: "too_short", too_short: true, limits: lim({ reason: "duration", minutes: 2.9 }) })
      : view({ runs: [], limits: lim({}) }));
    render(<CallAnalysis t={t} id="c1" report={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: t("analysis.run_with") }));
    expect((await screen.findByTestId("analysis-limit")).textContent).toBe("This call is 2.9 min long; the analysis needs at least 3 min.");
  });
});

describe("the lead's view", () => {
  it("names a standard and shows numbers only, never for a private call", () => {
    expect(presetName(t, "support")).toBe("Support");
    expect(presetName(t, "custom_one")).toBe("custom_one");
    expect(chipText(t, { preset: "support", state: "scored", score: 78 }, "scores", false)).toBe("Support 78%");
    expect(chipText(t, { preset: "support", state: "too_short", score: null }, "scores", false)).toBe("No score");
    expect(chipText(t, { preset: "support", state: "scored", score: 78 }, "scores", true)).toBeNull();
    expect(chipText(t, { preset: "support", state: "scored", score: 78 }, null, false)).toBeNull();
  });

  it("reads a colleague's analysis only on a click and shows text only when it came", async () => {
    const load = vi.fn(async () => ({ preset: "support", state: "scored", score: 71, with_evidence: false, scores_only: true,
      criteria: [{ criterion: "empathy", name: "Empathy and tone", level: 1 as const, code: "" }] }));
    render(<ColleagueAnalysis t={t} load={load} />);
    expect(load).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: t("team.sec.analysis") }));
    expect(await screen.findByText(t("teamtab.analysis.scores_only"))).toBeTruthy();
    expect(screen.getByText(/Empathy and tone/)).toBeTruthy();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("orders people by name or by one standard, with no rank", () => {
    const a: Averages = { columns: [{ preset: "support", known: true }], rows: [
      { id: "u1", name: "Emily", cells: { support: { average: 60, scored: 3, unscored: 0 } } },
      { id: "u2", name: "Mike", cells: { support: { average: 80, scored: 2, unscored: 1 } } },
      { id: "u3", name: "", cells: {} }] };
    expect(sortRows(a, "").map((r) => r.name)).toEqual(["Emily", "Mike", ""]);
    expect(sortRows(a, "support").map((r) => r.name)).toEqual(["Mike", "Emily", ""]);
    render(<AveragesCard t={t} a={a} />);
    const card = screen.getByTestId("team-averages");
    expect(card.textContent).toContain("80%, 2 calls");
    expect(card.textContent).toContain("1 without a score");
    expect(card.textContent).not.toMatch(/top|best|rank/i);
  });

  it("puts the chip on a row and the averages in the overview at the org's level", async () => {
    answers.pn_server = (a) => {
      const op = a.op as string;
      if (op === "people") return { ok: true, people: [], teams: [] };
      if (op === "calls") return { ok: true, next: null, items: [{ id: "c1", owner_id: "p", owner_name: "Emily", project_name: "", title: "Pricing", start: null,
        duration_s: 600, is_private: false, has_summary: true, has_sheet: false, has_recording: false, series_key: "",
        call_analysis: { preset: "support", state: "scored", score: 78 } }] };
      if (op === "overview") return { ok: true, people: [], team: { calls: 0 }, weeks: [],
        averages: { columns: [{ preset: "support", known: true }], rows: [{ id: "u1", name: "Emily", cells: { support: { average: 74, scored: 9, unscored: 0 } } }] } };
      return { ok: true };
    };
    render(<TeamScreen t={t} lang="en" orgs={[{ id: "org-a", name: "Northwind", allow_local_only: true, analysis_level: "scores" }]} />);
    expect((await screen.findByTestId("team-chip")).textContent).toBe("Support 78%");
    fireEvent.click(screen.getByRole("button", { name: t("team.mode.overview") }));
    expect((await screen.findByTestId("team-averages")).textContent).toContain("74%, 9 calls");
    const ov = invoke.mock.calls.map((c) => c[1] as { op: string; args: Record<string, unknown> }).find((x) => x.op === "overview");
    expect(ov?.args.level).toBe("scores");
  });
});
