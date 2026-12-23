// @vitest-environment jsdom
// Parity G7: the sign-in events of the account card (PacenoteAccount: sign_in, signin_failed, signup_started,
// password_reset_done, sign_out) and the line under Help improve Pacenote for an organization whose signed policy
// shares usage (D45, AnalyticsOrgLine). Never an address in an event. Example people: Mike, Emily.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { translator } from "../src/i18n";

const sent: { cmd: string; args?: Record<string, unknown> }[] = [];
let reply: (req: Record<string, unknown>) => unknown = () => ({ ok: true, signed_in: false });
let googleReply: () => unknown = () => ({ ok: true, two_factor: { challenge_id: "ch-g", expires: "x" } });

vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: Record<string, unknown>) => {
    sent.push({ cmd, args });
    if (cmd === "pn_analytics") return args?.op === "consent" ? { ok: true, on: false } : { ok: true };
    if (cmd === "pn_ai_way") return { key: false, claudeCode: true, route: "code" };
    if (cmd === "pn_google_status") return { enabled: true, accounts: [] };
    if (cmd === "pn_account_google") return googleReply();
    if (cmd !== "pn_account") throw `Command ${cmd} not found`;
    const req = args!.req as Record<string, unknown>;
    if (req.op === "methods") return { ok: true, google: true, email: true };
    return reply(req);
  },
}));

import { AccountCard, failureReason } from "../src/accountview";
import { PrivacyCard } from "../src/w15settings";

const t = translator("en");
const me = { email: "mike@example.com", name: "Mike", orgs: [] };
const rights = { basis: "live", stale_days: 0, org: "o", plan: "Solo", trial_days_left: null, levels: { live_tips: "on" },
  locked: [], quotas_exhausted: [], all_plans_free: true };
const events = () => sent.filter((s) => s.cmd === "pn_analytics" && s.args?.op === "track").map((s) => [s.args!.event, s.args!.props]);

beforeEach(() => { sent.length = 0; reply = () => ({ ok: true, signed_in: false }); });
afterEach(cleanup);

describe("sign-in events (G7)", () => {
  it("a failed then a good sign-in send signin_failed with the server's type and sign_in with the method", async () => {
    reply = (req) => {
      if (req.op === "login") return req.password === "correct horse battery"
        ? { ok: true, signed_in: true, account: me, rights }
        : { ok: false, error: { key: "account.err.credentials", args: {}, type: "invalid_credentials", status: 401 } };
      return { ok: true, signed_in: false };
    };
    render(<AccountCard t={t} lang="en" />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "mike@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong password!" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(events()).toEqual([["signin_failed", { reason: "invalid_credentials" }]]));
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(events()).toContainEqual(["sign_in", { method: "password" }]));
    expect(JSON.stringify(events())).not.toContain("example.com");
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(events()).toContainEqual(["sign_out", {}]));
  });

  it("a two-step code after Continue with Google still counts as a Google sign-in", async () => {
    reply = (req) => req.op === "two_factor" ? { ok: true, signed_in: true, account: me, rights } : { ok: true, signed_in: false };
    render(<AccountCard t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(events()).toContainEqual(["sign_in", { method: "google" }]));
    expect(events().filter(([e]) => e === "sign_in")).toHaveLength(1);
  });

  it("maps a failure to the catalog's closed list, and a check on this PC to nothing", () => {
    expect(failureReason({ key: "x", args: {}, type: "code_expired", status: 410 })).toBe("code_expired");
    expect(failureReason({ key: "x", args: {}, type: "something_new", status: 422 })).toBe("server_4xx");
    expect(failureReason({ key: "x", args: {}, type: "", status: 502 })).toBe("server_5xx");
    expect(failureReason({ key: "account.err.network", args: {}, type: "", status: 0 })).toBe("network");
    expect(failureReason({ key: "account.err.emailFormat", args: {}, type: "", status: 0 })).toBeNull();
  });
});

describe("Help improve Pacenote and the organization's policy (D45)", () => {
  it("names each organization whose signed policy shares usage", async () => {
    reply = (req) => req.op === "rights" ? { ok: true, rights: { ...rights, analytics_orgs: ["Acme"] } } : { ok: true };
    render(<PrivacyCard t={t} />);
    expect((await screen.findByTestId("telemetry-org")).textContent).toBe(t("telemetry.orgOn", { org: "Acme" }));
  });

  it("says nothing without such a policy", async () => {
    reply = (req) => req.op === "rights" ? { ok: true, rights } : { ok: true };
    render(<PrivacyCard t={t} />);
    await screen.findByText(t("telemetry.toggle"));
    await waitFor(() => expect(sent.some((s) => s.cmd === "pn_account")).toBe(true));
    expect(screen.queryByTestId("telemetry-org")).toBeNull();
  });
});
