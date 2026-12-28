// @vitest-environment jsdom
// PB-455 (parity C13, PB-15 A19): Settings > Team over livetips_m0.team_settings (the Mac's TeamSettingsPane).
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Args = { module?: string; op: string; args: Record<string, unknown> };
let server: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? server(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { TeamSettings, nextStep, problemText, toggled, type Controls } from "../src/teamsettings";
import { translator } from "../src/i18n";

const t = translator("en");
const ACME = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const T1 = "11111111-1111-1111-1111-111111111111";
const owner: Controls = { all_teams: true, led_teams: [], org_default: true, lead_view: true, any: true };
const lead: Controls = { all_teams: false, led_teams: [T1], org_default: false, lead_view: false, any: true };
const presets = [{ key: "regular", name: "Regular", when: "Any call." }, { key: "sales", name: "Sales", when: "Sales calls." }];
const calls = (op: string) => invoke.mock.calls.filter((c) => c[0] === "pn_server").map((c) => c[1] as Args).filter((a) => a.op === op);

function rig(controls: Controls, policy = "off", write: (a: Args) => unknown = () => ({ ok: true })) {
  server = (a) => a.op === "orgs" ? { ok: true, orgs: [{ id: ACME, name: "Acme", controls }] }
    : a.op === "view" ? { ok: true, controls, presets, state: { policy, default_preset: "regular", evidence_since: null, epoch: 1 },
      teams: [{ id: T1, name: "Field", team_type: null }] }
    : write(a);
}

afterEach(() => { cleanup(); invoke.mockClear(); server = () => ({ ok: true }); });

describe("the rules the Mac checks", () => {
  it("steps and the switch", () => {
    expect(nextStep("off", "scores")).toBe("send");
    expect(nextStep("scores", "evidence")).toBe("confirm");
    expect(nextStep("evidence", "evidence")).toBe("nothing");
    expect(nextStep("evidence", "off")).toBe("send");
    expect(toggled(true, "off")).toBe("scores");
    expect(toggled(true, "evidence")).toBe("evidence");
    expect(toggled(false, "scores")).toBe("off");
  });
  it("words a refused write from the core's key", () => {
    expect(problemText(t, { ok: false, problem: "team.err.plan", code: 403 })).toBe(t("team.err.plan"));
    expect(problemText(t, { ok: false, problem: "team.only_leads", code: 403 })).toBe(t("team.only_leads"));
    expect(problemText(t, { ok: false, problem: "team.err.server", code: 500 })).toContain("500");
    expect(problemText(t, { ok: false, offline: true })).toBe(t("team.err.network"));
  });
});

describe("Settings > Team", () => {
  it("is hidden when the person has no control", async () => {
    server = (a) => (a.op === "orgs" ? { ok: true, orgs: [] } : { ok: true });
    const { container } = render(<TeamSettings t={t} lang="en" />);
    await waitFor(() => expect(calls("orgs")).toHaveLength(1));
    expect(container.querySelector("[data-testid=team-settings]")).toBeNull();
  });

  it("an owner turns the lead's view on at scores and sets the default and a team's type", async () => {
    rig(owner, "off", (a) => ({ ok: true, state: { policy: String(a.args.level ?? "off"), default_preset: String(a.args.preset ?? "regular"), evidence_since: null, epoch: 2 } }));
    render(<TeamSettings t={t} lang="en" />);
    await screen.findByTestId("team-lead-view");
    fireEvent.click(screen.getByRole("switch"));
    await waitFor(() => expect(calls("set_level")).toHaveLength(1));
    expect(calls("set_level")[0]!.args).toEqual({ org: ACME, level: "scores", confirmed: false });
    fireEvent.change(screen.getByLabelText("Organization default"), { target: { value: "sales" } });
    await waitFor(() => expect(calls("set_default")).toHaveLength(1));
    expect(calls("set_default")[0]!.args).toEqual({ org: ACME, preset: "sales" });
    fireEvent.change(screen.getByLabelText("Team type: Field"), { target: { value: "sales" } });
    await waitFor(() => expect(calls("set_team")).toHaveLength(1));
    expect(calls("set_team")[0]!.args).toEqual({ org: ACME, team: T1, preset: "sales" });
    fireEvent.change(screen.getByLabelText("Team type: Field"), { target: { value: "" } });
    await waitFor(() => expect(calls("set_team")).toHaveLength(2));
    expect(calls("set_team")[1]!.args.preset).toBeNull();
  });

  it("evidence waits for the tick and Cancel sends nothing", async () => {
    rig(owner, "scores");
    render(<TeamSettings t={t} lang="en" />);
    await screen.findByTestId("team-lead-view");
    const evidence = screen.getAllByRole("radio")[2]!;
    fireEvent.click(evidence);
    const dialog = await screen.findByTestId("team-evidence-confirm");
    const share = screen.getByRole("button", { name: "Share evidence" }) as HTMLButtonElement;
    expect(share.disabled).toBe(true);
    expect(calls("set_level")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByTestId("team-evidence-confirm")).toBeNull();
    expect(calls("set_level")).toHaveLength(0);
    fireEvent.click(evidence);
    await screen.findByTestId("team-evidence-confirm");
    fireEvent.click(dialog.ownerDocument.querySelector("[data-testid=team-evidence-confirm] input[type=checkbox]")!);
    fireEvent.click(screen.getByRole("button", { name: "Share evidence" }));
    await waitFor(() => expect(calls("set_level")).toHaveLength(1));
    expect(calls("set_level")[0]!.args).toEqual({ org: ACME, level: "evidence", confirmed: true });
  });

  it("a team lead sees only the team types, and a plan refusal is worded", async () => {
    rig(lead, "off", () => ({ ok: false, problem: "team.err.plan", code: 403 }));
    render(<TeamSettings t={t} lang="en" />);
    await screen.findByTestId("team-types");
    expect(screen.queryByTestId("team-lead-view")).toBeNull();
    expect(screen.queryByTestId("team-org-default")).toBeNull();
    fireEvent.change(screen.getByLabelText("Team type: Field"), { target: { value: "sales" } });
    expect((await screen.findByTestId("team-error")).textContent).toBe(t("team.err.plan"));
  });
});
