// @vitest-environment jsdom
// Parity G1: Continue with Google in Settings > Pacenote account, over a fake shell (pn_account, pn_account_google,
// pn_google_status). A password account joins Google with its password, as on the Mac. Example people: Mike, Emily.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { translator } from "../src/i18n";

const sent: { cmd: string; args?: unknown }[] = [];
let googleEnabled = true;
let methods: unknown = { ok: true, google: true, email: true };
let googleReply: () => unknown = () => ({ ok: true, signed_in: true, account: me, rights });
let release: (() => void) | null = null;
let reply: (req: Record<string, unknown>) => unknown = () => ({ ok: true, signed_in: false });

vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: { req?: Record<string, unknown>; hint?: string | null }) => {
    sent.push({ cmd, args });
    if (cmd === "pn_google_status") return { enabled: googleEnabled, accounts: [] };
    if (cmd === "pn_account_google") {
      if (release === null) return googleReply();
      await new Promise<void>((r) => { release = r; });
      return googleReply();
    }
    if (cmd === "pn_account_google_cancel") { release?.(); return null; }
    if (cmd === "pn_account") {
      if (args?.req?.op === "methods") return methods;
      return reply(args!.req!);
    }
    throw `Command ${cmd} not found`;
  },
}));

import { AccountCard } from "../src/accountview";

const t = translator("en");
const me = { email: "mike@example.com", name: "Mike", orgs: [] };
const rights = { basis: "live", stale_days: 0, org: "o", plan: "Solo", trial_days_left: null, levels: { live_tips: "on" },
  locked: [], quotas_exhausted: [], all_plans_free: true };

beforeEach(() => {
  sent.length = 0;
  googleEnabled = true;
  methods = { ok: true, google: true, email: true };
  release = null;
  reply = () => ({ ok: true, signed_in: false });
  googleReply = () => ({ ok: true, signed_in: true, account: me, rights });
});
afterEach(cleanup);

describe("Continue with Google (G1)", () => {
  it("signs in through the shell and shows the account", async () => {
    render(<AccountCard t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByText(/Signed in as|Mike/)).toBeTruthy();
    const g = sent.find((s) => s.cmd === "pn_account_google");
    expect(g?.args).toEqual({ hint: null });
    // the page never sends op google or an ID token itself
    expect(sent.some((s) => s.cmd === "pn_account" && (s.args as { req: { op: string } }).req.op === "google")).toBe(false);
  });

  it("is not offered without the build's Google client or when the server has Google off", async () => {
    googleEnabled = false;
    render(<AccountCard t={t} lang="en" />);
    await screen.findByText("Sign in");
    await waitFor(() => expect(sent.some((s) => s.cmd === "pn_google_status")).toBe(true));
    expect(screen.queryByRole("button", { name: "Continue with Google" })).toBeNull();
    cleanup();
    googleEnabled = true;
    methods = { ok: true, google: false, email: true };
    render(<AccountCard t={t} lang="en" />);
    await screen.findByText("Sign in");
    await waitFor(() => expect(sent.filter((s) => s.cmd === "pn_google_status").length).toBe(2));
    expect(screen.queryByRole("button", { name: "Continue with Google" })).toBeNull();
  });

  it("waits for the browser with Cancel, and Cancel says nothing", async () => {
    release = () => {};
    googleReply = () => ({ ok: false, cancelled: true });
    render(<AccountCard t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("button", { name: "Continue with Google" })).toBeTruthy();
    expect(sent.some((s) => s.cmd === "pn_account_google_cancel")).toBe(true);
    expect(screen.queryByTestId("account-error")).toBeNull();
  });

  it("asks a password account for its password and joins Google with it", async () => {
    googleReply = () => ({ ok: true, link: { id: "lk-1", email: "emily@example.com", expires_in: 600 } });
    reply = (req) => req.op === "google_link" && req.password === "correct horse battery"
      ? { ok: true, signed_in: true, account: { ...me, email: "emily@example.com", name: "Emily" }, rights }
      : { ok: false, error: { key: "account.err.credentials", args: {}, type: "invalid_credentials", status: 401 } };
    render(<AccountCard t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByText("This email already has a Pacenote account")).toBeTruthy();
    expect(screen.getByText(/emily@example.com signs in with a password/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect Google and sign in" }));
    await screen.findByText(/Emily/);
    const l = sent.find((s) => s.cmd === "pn_account" && (s.args as { req: { op: string } }).req.op === "google_link");
    expect((l!.args as { req: unknown }).req).toEqual({ op: "google_link", link_id: "lk-1", email: "emily@example.com", password: "correct horse battery" });
  });

  it("names a Google error in words", async () => {
    googleReply = () => ({ ok: false, error: { key: "google.error.denied", args: {}, type: "", status: 0 } });
    render(<AccountCard t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    expect((await screen.findByTestId("account-error")).textContent).toBe(t("google.error.denied"));
  });
});
