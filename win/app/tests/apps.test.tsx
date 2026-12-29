// @vitest-environment jsdom
// PB-454 (parity H23): Settings > Account > Apps over pn_apps (apps.rs, livetips_m0.apps_shell), the Mac's AppsSettingsSection.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import en from "../src/i18n/apps.en.json";
import uk from "../src/i18n/apps.uk.json";

type Args = { op: string; args: Record<string, unknown> };
let answer: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_apps" ? answer(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { AppsCard, failText, linkText, routeBlocked } from "../src/apps";
import { translator } from "../src/i18n";

const t = translator("en");
const OFF = { enabled: false, explanationSeen: false, planRoutes: { code: false, codex: false }, appsMayUseKeys: false, tokens: {} };
const calls = (op: string) => invoke.mock.calls.filter((c) => c[0] === "pn_apps").map((c) => c[1] as Args).filter((a) => a.op === op);

function rig(state: Record<string, unknown>, more: (a: Args) => unknown = () => ({ ok: true })) {
  let s = { ...OFF, ...state };
  answer = (a) => {
    if (a.op === "view") return { ok: true, state: s, plan: { code: "unavailable", codex: "unavailable" }, asks: [], executor_id: "ex_01", link: { key: "apps.link.connected" } };
    if (a.op === "consent") return { ok: true, enabled: s.enabled, allowed_by_organization: true };
    if (a.op === "tokens") return { ok: true, items: [{ id: "tok_mike", name: "Mike's phone", executor_id: "ex_01", created_at: "2026-12-01T10:00:00Z", last_used_at: null },
      { id: "tok_other", name: "Elsewhere", executor_id: "ex_99", created_at: null, last_used_at: null }] };
    if (a.op === "change") {
      const c = a.args.change as Record<string, unknown>;
      if (c.what === "explained") s = { ...s, explanationSeen: true };
      if (c.what === "enabled") s = { ...s, enabled: c.on === true };
      return { ok: true, state: s };
    }
    return more(a);
  };
}

afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({ ok: true }); });

describe("Settings > Account > Apps", () => {
  it("is off by default and explains itself once before the switch can be turned on", async () => {
    rig({});
    render(<AppsCard t={t} lang="en" />);
    await screen.findByTestId("apps-explain");
    const sw = screen.getByRole("switch", { name: t("apps.switch") }) as HTMLInputElement;
    expect(sw.checked).toBe(false);
    expect(sw.disabled).toBe(true);
    fireEvent.click(screen.getByText(t("apps.explain.ok")));
    await waitFor(() => expect(screen.queryByTestId("apps-explain")).toBeNull());
    expect(calls("change")[0]?.args).toEqual({ change: { what: "explained" } });
    fireEvent.click(screen.getByRole("switch", { name: t("apps.switch") }));
    await waitFor(() => expect(calls("change").some((c) => (c.args.change as { what: string }).what === "enabled")).toBe(true));
    await screen.findByTestId("apps-link");
    expect(screen.getByTestId("apps-link").textContent).toBe(t("apps.win.link.connected"));
  });

  it("shows one switch per plan account, unavailable on this computer, and only this computer's tokens", async () => {
    rig({ explanationSeen: true, tokens: { tok_mike: { routes: ["local"], appCeiling: 0 } } });
    render(<AppsCard t={t} lang="en" />);
    await screen.findAllByTestId("apps-token");
    for (const r of ["code", "codex"]) {
      const s = screen.getByRole("switch", { name: t(`apps.plan.${r}`) }) as HTMLInputElement;
      expect(s.disabled && !s.checked).toBe(true);
    }
    expect(screen.getAllByText(t("apps.win.plan.unavailable"))).toHaveLength(2);
    expect(screen.getAllByTestId("apps-token")).toHaveLength(1);
    expect(screen.getByText("Mike's phone")).toBeTruthy();
    expect(screen.queryByText("Elsewhere")).toBeNull();
  });

  it("shows a new token's string once and keeps no copy after Done", async () => {
    rig({ explanationSeen: true }, (a) => a.op === "create" ? { ok: true, token_id: "tok_new", token_string: "pnat1.canary" } : { ok: true });
    render(<AppsCard t={t} lang="en" />);
    await screen.findByText(t("apps.token.create"));
    fireEvent.change(screen.getByLabelText(t("apps.token.name")), { target: { value: "Emily's laptop" } });
    fireEvent.click(screen.getByText(t("apps.token.create")));
    await screen.findByTestId("apps-token-shown");
    expect(calls("create")[0]?.args).toEqual({ name: "Emily's laptop" });
    expect(screen.getByText("pnat1.canary")).toBeTruthy();
    fireEvent.click(screen.getByText(t("apps.token.done")));
    await waitFor(() => expect(screen.queryByText("pnat1.canary")).toBeNull());
  });

  it("says why a token was not made, in words", () => {
    expect(failText(t, { ok: false, error: "not_confirmed", unavailable: true })).toBe(t("apps.win.token.err.hello"));
    expect(failText(t, { ok: false, error: "vault" })).toBe(t("apps.win.token.err.vault"));
    expect(failText(t, { ok: false, error: "server", code: 403, type: "consent_off" })).toBe(t("apps.token.err.server", { why: "consent_off" }));
    expect(linkText(t, { key: "apps.link.reconnecting", seconds: 4 })).toContain("4");
  });

  it("a key route needs a ceiling and a plan route is never offered here", () => {
    expect(routeBlocked("api", { routes: [], appCeiling: 0 }, {})).toBe(true);
    expect(routeBlocked("api", { routes: [], appCeiling: 5 }, {})).toBe(false);
    expect(routeBlocked("code", { routes: [], appCeiling: 5 }, { code: "unavailable" })).toBe(true);
    expect(routeBlocked("local", { routes: [], appCeiling: 0 }, {})).toBe(false);
  });

  it("calls this PC this computer, never this Mac, and has the same keys in both languages", () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
    for (const s of [...Object.values(en), ...Object.values(uk)]) expect(s).not.toMatch(/this Mac|цьому Mac|цей Mac|цього Mac|Touch ID/);
  });
});
