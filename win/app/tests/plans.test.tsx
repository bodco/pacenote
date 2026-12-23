// @vitest-environment jsdom
// Parity G3: the per-feature gates (ModuleGate.swift, Entitlements.Rights.state) and Compare plans (PlansView.swift,
// SelfServe.swift) over a fake pn_account. Example people: Mike, Emily.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { translator } from "../src/i18n";

const sent: { cmd: string; args?: Record<string, unknown> }[] = [];
let rightsNow: Record<string, unknown> | null = null;
let reply: (req: Record<string, unknown>) => unknown = () => ({ ok: true });

const heard: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({ listen: async (n: string, f: (e: { payload: unknown }) => void) => { heard[n] = f; return () => {}; } }));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: Record<string, unknown>) => {
    sent.push({ cmd, args });
    if (cmd === "pn_analytics") return { ok: true };
    if (cmd === "pn_console_open") return { ok: true, opened: true };
    if (cmd !== "pn_account") throw `Command ${cmd} not found`;
    const req = args!.req as Record<string, unknown>;
    if (req.op === "rights") return { ok: true, rights: rightsNow };
    return reply(req);
  },
}));

import { allow, forgetRights, moduleState, quotaLine, type GateRights } from "../src/gate";
import { changes, GateHost, planAction, priceText, type Plan } from "../src/plans";

const t = translator("en");
const base = (over: Partial<GateRights> = {}): GateRights => ({
  basis: "live", stale_days: 0, org: "o1", plan: "Solo", trial_days_left: null, locked: [], quotas_exhausted: [],
  all_plans_free: true, plan_id: "solo", can_request_plan: true,
  levels: { live_tips: "on", recording: "audio", meeting_sheet: "quick", transcribe: "off", server_sync: "on" },
  ranks: { live_tips: ["off", "on"], recording: ["off", "audio", "video"], meeting_sheet: ["off", "quick", "expert"], transcribe: ["off", "on"], server_sync: ["off", "on"] },
  required_plan: { recording: "team", transcribe: "team", meeting_sheet: "team" },
  quotas: {}, quota_module: { storage_mb: "server_sync" }, ...over,
});
const plan = (id: string, over: Partial<Plan> = {}): Plan => ({
  id, name: id.charAt(0).toUpperCase() + id.slice(1), description: "", price: null, trial_days: 0, teams: false,
  included: [{ id: "live_tips", label: "Live tips", level: "" }], missing: [], quotas: [], ...over,
});
const me = { email: "mike@example.com", name: "Mike", default_org: "o1",
  orgs: [{ id: "o1", name: "Mike", kind: "personal", role: "owner", plan: "solo" }, { id: "o2", name: "Acme", kind: "team", role: "member", plan: "team" }] };

beforeEach(() => { sent.length = 0; rightsNow = null; forgetRights(); reply = () => ({ ok: true }); });
afterEach(cleanup);

describe("moduleState (Rights.state)", () => {
  it("opens without a verified record, closes below the level with the plan to name", () => {
    expect(moduleState(null, "live_tips")).toEqual({ kind: "open" });
    expect(moduleState(base(), "live_tips")).toEqual({ kind: "open" });
    expect(moduleState(base(), "recording", "audio")).toEqual({ kind: "open" });
    expect(moduleState(base(), "recording", "video")).toEqual({ kind: "plan", required: "team", canRequest: true });
    expect(moduleState(base(), "meeting_sheet", "expert").kind).toBe("plan");
    expect(moduleState(base(), "meeting_sheet").kind).toBe("open");
    expect(moduleState(base(), "transcribe")).toEqual({ kind: "plan", required: "team", canRequest: true });
    // the Solo fallback closes by its levels but names no plan and offers no request
    expect(moduleState(base({ basis: "soloFallback" }), "transcribe")).toEqual({ kind: "plan", required: null, canRequest: false });
  });

  it("a quota that ran out closes its module, one close to its limit warns", () => {
    const q = { limit: 100, used: 100, state: "exhausted", period: "month", resets_at: "2026-12-01T00:00:00Z" };
    expect(moduleState(base({ quotas: { storage_mb: q } }), "server_sync")).toEqual({ kind: "quota", id: "storage_mb", quota: q });
    expect(moduleState(base({ quotas: { storage_mb: { ...q, state: "warn", used: 90 } } }), "server_sync").kind).toBe("warn");
    expect(quotaLine("storage_mb", { ...q, used: 90 }, t, "en")).toBe("Storage: 90 MB of 100 MB used this month. Resets Dec 1.");
    expect(quotaLine("tip_minutes", { limit: null, used: 125, state: "ok", period: null, resets_at: null }, t, "en")).toBe("Tip time: 2 h 5 min, no plan limit.");
  });
});

describe("SelfServe rules", () => {
  it("names what a switch adds and turns off", () => {
    const solo = plan("solo", { included: [{ id: "live_tips", label: "Live tips", level: "" }, { id: "org_policy", label: "Policy", level: "full" }] });
    const team = plan("team", { included: [{ id: "live_tips", label: "Live tips", level: "" }, { id: "teams", label: "Teams", level: "" }, { id: "org_policy", label: "Policy", level: "basic" }] });
    expect(changes(solo, team)).toEqual({ gained: ["Teams"], lost: ["Policy"] });
    expect(changes(null, team).gained).toEqual(["Live tips", "Teams", "Policy"]);
  });

  it("decides the card's action as the server does", () => {
    const [personal, member] = me.orgs;
    expect(planAction(personal, "solo", false, plan("solo"))).toBe("current");
    expect(planAction(personal, "solo", false, plan("team", { teams: true }))).toBe("startTeam");
    expect(planAction(personal, "solo", false, plan("pro"))).toBe("choose");
    expect(planAction(member, "team", false, plan("enterprise"))).toBe("askOwner");
    expect(planAction({ ...member!, role: "admin" }, "team", true, plan("team"))).toBe("custom");
    expect(priceText({ amount_cents: 1200, currency: "USD", per: "seat_month", min_seats: 1 })).toBe("$12");
  });
});

describe("the gate in the window", () => {
  it("lets an open module go on and stops a closed one with its panel and module_locked", async () => {
    rightsNow = base();
    render(<GateHost t={t} lang="en" goSettings={() => {}} />);
    await expect(allow("live_tips")).resolves.toBe(true);
    let ok: boolean | undefined;
    await act(async () => { ok = await allow("transcribe"); });
    expect(ok).toBe(false);
    const panel = await screen.findByTestId("module-locked");
    expect(panel.textContent).toContain("Transcribe a file");
    expect(panel.textContent).toContain("on this PC");
    expect(panel.textContent).toContain("Included in the Team plan");
    const ev = sent.find((s) => s.cmd === "pn_analytics" && s.args?.event === "module_locked");
    expect(ev?.args?.props).toEqual({ module: "transcribe", state: "plan" });
    // Request Team plan opens Compare plans for the organization
    reply = (req) => req.op === "plans" ? { ok: true, beta: true, plans: [plan("solo"), plan("team", { teams: true })] }
      : { ok: true, signed_in: true, account: me, rights: base() };
    fireEvent.click(screen.getByRole("button", { name: "Request Team plan" }));
    expect(await screen.findByTestId("plans")).toBeTruthy();
    expect(screen.queryByTestId("module-locked")).toBeNull();
    expect(sent.some((s) => s.cmd === "pn_analytics" && s.args?.event === "plans_opened" && (s.args.props as { from: string }).from === "lock")).toBe(true);
  });

  it("a Notion tick in the call window the plan keeps closed opens the same panel here", async () => {
    rightsNow = base({ levels: { ...base().levels, notion: "read" }, ranks: { ...base().ranks, notion: ["off", "read", "write"] } });
    render(<GateHost t={t} lang="en" goSettings={() => {}} />);
    await act(async () => { heard["pn://module-locked"]!({ payload: { module: "notion", level: "write" } }); });
    expect(await screen.findByTestId("module-locked")).toBeTruthy();
    expect(sent.find((s) => s.args?.event === "module_locked")?.args?.props).toEqual({ module: "notion", state: "plan" });
  });

  it("a build or a person without rights never closes anything", async () => {
    rightsNow = null;
    await expect(allow("transcribe")).resolves.toBe(true);
  });
});

describe("Compare plans", () => {
  const open = async () => {
    rightsNow = base();
    render(<GateHost t={t} lang="en" goSettings={() => {}} />);
    await act(async () => { await allow("transcribe"); });
    fireEvent.click(await screen.findByRole("button", { name: "Request Team plan" }));
    return screen.findByTestId("plans");
  };

  it("switches after the confirm step and names a misfit", async () => {
    const pro = plan("pro", { price: { amount_cents: 1200, currency: "USD", per: "seat_month", min_seats: 1 }, trial_days: 14,
      included: [{ id: "live_tips", label: "Live tips", level: "" }, { id: "transcribe", label: "Transcribe", level: "" }] });
    let fits = true;
    reply = (req) => {
      if (req.op === "plans") return { ok: true, beta: true, plans: [plan("solo"), pro] };
      if (req.op === "choose_plan") return fits ? { ok: true, done: true } : { ok: false, misfit: ["Seats: 3 / 1"], error: { key: "account.err.misfit", args: {}, type: "misfit", status: 409 } };
      return { ok: true, signed_in: true, account: me, rights: base() };
    };
    await open();
    const card = await screen.findByTestId("plan-pro");
    expect(card.textContent).toContain("$12 per seat a month");
    expect(card.textContent).toContain("14-day trial");
    expect(screen.getByTestId("plan-solo").textContent).toContain("Your current plan");
    fireEvent.click(screen.getByRole("button", { name: "Switch to Pro" }));
    const confirm = await screen.findByTestId("plans-confirm");
    expect(confirm.textContent).toContain("Switch Personal space to Pro?");
    expect(confirm.textContent).toContain("Adds: Transcribe a file.");
    fireEvent.click(screen.getByRole("button", { name: "Switch" }));
    expect((await screen.findByTestId("plans-note")).textContent).toBe("Personal space is on Pro now.");
    const chose = sent.find((s) => (s.args?.req as { op?: string })?.op === "choose_plan");
    expect(chose?.args?.req).toEqual({ op: "choose_plan", org: "o1", plan: "pro" });
    expect(sent.some((s) => s.args?.event === "plan_chosen")).toBe(true);
    fits = false;
    fireEvent.click(screen.getByRole("button", { name: "Switch to Pro" }));
    fireEvent.click(await screen.findByRole("button", { name: "Switch" }));
    const err = await screen.findByTestId("plans-error");
    expect(err.textContent).toContain("Pro does not fit yet");
    expect(err.textContent).toContain("Seats: 3 / 1");
  });

  it("starts a team from the personal space", async () => {
    reply = (req) => {
      if (req.op === "plans") return { ok: true, beta: true, plans: [plan("solo"), plan("team", { teams: true })] };
      if (req.op === "start_team") return { ok: true, done: true, org: "o3" };
      return { ok: true, signed_in: true, account: me, rights: base() };
    };
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Start a team on Team" }));
    const form = await screen.findByTestId("plans-team");
    fireEvent.change(form.querySelector("input")!, { target: { value: "Emily's team" } });
    fireEvent.click(screen.getByRole("button", { name: "Create organization" }));
    await waitFor(() => expect(sent.some((s) => (s.args?.req as { op?: string })?.op === "start_team")).toBe(true));
    expect(sent.find((s) => (s.args?.req as { op?: string })?.op === "start_team")?.args?.req).toEqual({ op: "start_team", name: "Emily's team", plan: "team" });
    expect((await screen.findByTestId("plans-note")).textContent).toBe(t("plans.team.done"));
  });
});

describe("the panels over the window", () => {
  it("a modal lies over the page, not below the last card", async () => {
    const { readFileSync } = await import("node:fs");
    const css = readFileSync("src/app.css", "utf8");
    const rule = /\.modal \{([^}]*)\}/.exec(css)?.[1] ?? "";
    expect(rule).toMatch(/position: fixed/);
    expect(rule).toMatch(/inset: 0/);
    expect(rule).toMatch(/overflow: auto/);
  });

  it("names every feature of the Mac's plans in both languages", async () => {
    const { readFileSync } = await import("node:fs");
    const shared: string[] = JSON.parse(readFileSync("src/i18n/shared.json", "utf8")).flat();
    const mac = Object.keys(JSON.parse(readFileSync("../../app/Resources/i18n/uk.json", "utf8")));
    expect(mac.filter((k) => /^module\.[a-z_]+(\.what)?$/.test(k) && !shared.includes(k))).toEqual([]);
  });
});
