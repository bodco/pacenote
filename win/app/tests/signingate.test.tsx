// @vitest-environment jsdom
// PB-445: sign-in is required, as on the Mac. Signed out the window is the sign-in screen and nothing else; a sign-out
// or a session the server ended covers whatever was open; the sign-in opens the app; a live call is never cut.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (typeof a === "function") return (a as (x: unknown) => unknown)(args);
  if (a instanceof Error) throw a.message;
  return a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
// every listener of an event hears it (the gate and the app both listen to pn://call-done)
const handlers: Record<string, Set<(e: { payload: unknown }) => void>> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => {
    (handlers[name] ??= new Set()).add(h);
    return () => { handlers[name]?.delete(h); };
  },
}));
const emit = (name: string, payload: unknown) => act(() => { handlers[name]?.forEach((h) => h({ payload })); });
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { forgetRights } from "../src/gate";
import { googleInBuild } from "../src/account";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "https://api.example.com", badge: "Dev" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const signedOut = { ok: true, signed_in: false, rights: { basis: "signedOut", stale_days: 0, org: "", plan: "", trial_days_left: null, levels: {}, locked: [], quotas_exhausted: [], all_plans_free: false } };
const signedIn = {
  ok: true, signed_in: true, account: { email: "mike@example.com", name: "Mike", orgs: [] },
  rights: { basis: "live", stale_days: 0, org: "", plan: "Solo", trial_days_left: null, levels: { live_tips: "full" }, locked: [], quotas_exhausted: [], all_plans_free: false },
};
// what lists or opens calls, tasks, search, projects or settings
const CLOSED = ["pn_calls_list", "pn_settings_get", "pn_take_link", "pn_meeting_offer", "pn_key_status", "pn_notices", "pn_register", "pn_tracker", "pn_upnext", "pn_google_status", "pn_ai_way"];

let gate: { decision: string; google?: boolean };

beforeEach(() => {
  // the gate's own tests start as the app does: no decision until the shell answers (tests/rtl-setup.ts)
  (globalThis as { __pnGateStartsOpen?: boolean }).__pnGateStartsOpen = false;
  calls.length = 0;
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  forgetRights();
  gate = { decision: "signIn", google: false };
  answers = {
    pn_signin_gate: () => gate,
    pn_overview: overview,
    pn_set_lang: null,
    pn_account: (a: unknown) => {
      const op = (a as { req: { op: string } }).req.op;
      if (op === "methods") return { ok: true, google: true, email: true };
      if (op === "login") { gate = { decision: "open" }; return signedIn; }
      return gate.decision === "open" ? signedIn : signedOut;
    },
    pn_key_status: false, pn_call_state: null, pn_calls_list: [],
    pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null },
  };
});
afterEach(cleanup);

describe("PB-445: the sign-in gate of the Windows window", () => {
  it("signed out shows only the sign-in screen and asks for nothing with calls or settings", async () => {
    render(<App />);
    expect(await screen.findByTestId("signin-screen")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Sign in to Pacenote" })).toBeTruthy();
    expect(await screen.findByTestId("account-card")).toBeTruthy();
    expect(screen.getByLabelText("Email")).toBeTruthy();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Start a call" })).toBeNull();
    expect(screen.getByTestId("variant-badge").textContent).toBe("Dev");
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_account")).toBe(true));
    const asked = calls.map((c) => c.cmd).filter((c) => CLOSED.includes(c));
    expect(asked).toEqual([]);
  });

  it("the forgotten password and a new account work from that screen", async () => {
    render(<App />);
    fireEvent.click(await screen.findByText("Forgot password"));
    expect(await screen.findByText("Send a code")).toBeTruthy();
    fireEvent.click(screen.getByText("Back to sign in"));
    fireEvent.click(await screen.findByText("Create an account"));
    expect(await screen.findByText("Create account")).toBeTruthy();
  });

  it("the sign-in opens the app at Home", async () => {
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "mike@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
    expect(screen.queryByTestId("signin-screen")).toBeNull();
    expect(screen.getByRole("navigation")).toBeTruthy();
  });

  it("a sign-out or a session the server ended covers whatever was open", async () => {
    gate = { decision: "open" };
    render(<App />);
    fireEvent.click(within(await screen.findByRole("navigation")).getByText("Settings"));
    gate = { decision: "signIn" };
    emit("pn://signin-gate", { decision: "signIn" });
    expect(await screen.findByTestId("signin-screen")).toBeTruthy();
    expect(screen.queryByRole("navigation")).toBeNull();
    // the next sign-in starts at Home, not at the screen left open
    gate = { decision: "open" };
    emit("pn://signin-gate", { decision: "open" });
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
  });

  it("the end of a live call asks the gate again (it applies after the call)", async () => {
    gate = { decision: "open" }; // the shell keeps it open while the call runs
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    gate = { decision: "signIn" };
    emit("pn://call-done", { ok: true, file: "", error: null });
    expect(await screen.findByTestId("signin-screen")).toBeTruthy();
  });

  it("before the shell's first answer the window shows nothing and asks nothing else (no sign-in flash when signed in)", async () => {
    let answer: (g: unknown) => void = () => {};
    answers.pn_signin_gate = () => new Promise((r) => { answer = r; });
    render(<App />);
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_signin_gate")).toBe(true));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByTestId("signin-screen")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(calls.map((c) => c.cmd).filter((c) => c !== "pn_signin_gate")).toEqual([]);
    await act(async () => { answer({ decision: "open" }); });
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
    expect(screen.queryByTestId("signin-screen")).toBeNull();
  });

  it("a shell that does not answer at all still shows the waiting screen, never the app", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      answers.pn_signin_gate = () => new Promise(() => {});
      render(<App />);
      expect(screen.queryByTestId("signin-screen")).toBeNull();
      await act(async () => { vi.advanceTimersByTime(3_100); });
      expect(screen.getByTestId("signin-wait")).toBeTruthy();
      expect(screen.queryByRole("navigation")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("while the session is read nothing opens", async () => {
    gate = { decision: "wait" };
    render(<App />);
    expect(await screen.findByTestId("signin-wait")).toBeTruthy();
    expect(screen.queryByTestId("account-card")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("a first run with no speech engine installs it from the sign-in screen, then the account card comes", async () => {
    // the account steps run on the engine's Python: before it is there the screen offers to install it
    let ov: unknown = { ...overview, core: null, coreError: "The speech engine is not installed yet", setup: { ready: false, todo: ["python"] } };
    answers.pn_overview = () => ov;
    answers.pn_setup = null;
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Install the speech engine" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_setup")).toBe(true));
    expect(screen.queryByTestId("account-card")).toBeNull();
    emit("pn://setup-line", { text: "Installing packages" });
    expect(await screen.findByTestId("setup-step")).toBeTruthy();
    ov = overview;
    emit("pn://setup-done", { ok: true, error: null });
    expect(await screen.findByTestId("account-card")).toBeTruthy();
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("a failed engine install says why and offers it again", async () => {
    answers.pn_overview = { ...overview, core: null, coreError: "x", setup: { ready: false, todo: ["python"] } };
    answers.pn_setup = null;
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Install the speech engine" }));
    emit("pn://setup-done", { ok: false, error: "no network" });
    expect(await screen.findByTestId("signin-install-error")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Install the speech engine" })).toBeTruthy();
  });

  it("an overview that fails keeps the account card (nobody is locked out by it)", async () => {
    answers.pn_overview = new Error("boom");
    render(<App />);
    expect(await screen.findByTestId("account-card")).toBeTruthy();
  });

  it("a build without the gate (no account server) opens as before", async () => {
    delete answers.pn_signin_gate;
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
  });

  it("the Google button follows the gate's answer, not the closed calendar list", async () => {
    gate = { decision: "signIn", google: true };
    expect(await googleInBuild()).toBe(true);
    gate = { decision: "signIn", google: false };
    answers.pn_google_status = { enabled: true, accounts: [] };
    expect(await googleInBuild()).toBe(false);
    delete answers.pn_signin_gate;
    expect(await googleInBuild()).toBe(true);
  });
});
