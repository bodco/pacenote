// @vitest-environment jsdom
// W12 (slice 5): Settings > Pacenote account and the Home note, over a fake pn_account. Example people: Mike, Emily.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import accountEn from "../src/i18n/account.en.json";
import accountUk from "../src/i18n/account.uk.json";
import { formatCode, lockedShown, signedIn, tipsLocked, type Rights } from "../src/account";
import { translator } from "../src/i18n";

const sent: Record<string, unknown>[] = [];
let reply: (req: Record<string, unknown>) => unknown = () => ({ ok: true, signed_in: false });
let aiWay: unknown = { key: false, claudeCode: true, route: "code" };
let localAi: unknown = null;
let consoleAnswer: unknown = { ok: true, opened: true };
const heard: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, f: (e: { payload: unknown }) => void) => { heard[name] = f; return () => {}; },
}));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: { req: Record<string, unknown> }) => {
    if (cmd === "pn_ai_way") return aiWay;
    if (cmd === "pn_local_ai") return localAi;
    if (cmd === "pn_console_open") { sent.push({ cmd, ...(args as object) }); return consoleAnswer; }
    if (cmd === "pn_analytics") { sent.push({ cmd, ...(args as object) }); return { ok: true }; }
    if (cmd === "pn_local_ai_install") { sent.push({ cmd }); return null; }
    if (cmd !== "pn_account") throw `Command ${cmd} not found`;
    sent.push(args!.req);
    return reply(args!.req);
  },
}));

import { AccountCard, AccountNote } from "../src/accountview";

const t = translator("en");
const rights = (over: Partial<Rights> = {}): Rights => ({
  basis: "live", stale_days: 0, org: "o", plan: "Solo", trial_days_left: null, levels: { live_tips: "on" }, locked: [],
  quotas_exhausted: [], all_plans_free: true, ...over,
});
const me = { email: "mike@example.com", name: "Mike", orgs: [] };

beforeEach(() => {
  sent.length = 0;
  reply = () => ({ ok: true, signed_in: false });
  aiWay = { key: false, claudeCode: true, route: "code" };
});
afterEach(cleanup);

describe("account words", () => {
  it("en and uk have the same keys and placeholders, no em dash", () => {
    expect(Object.keys(accountUk).sort()).toEqual(Object.keys(accountEn).sort());
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const k of Object.keys(accountEn) as (keyof typeof accountEn)[]) {
      expect(vars(accountUk[k]), k).toEqual(vars(accountEn[k]));
      expect(accountEn[k] + accountUk[k]).not.toContain(String.fromCharCode(0x2014));
    }
  });

  it("every error key the core can name has words", async () => {
    const { readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const src = readFileSync(join(__dirname, "..", "..", "..", "spikes", "m0", "livetips_m0", "pn_account.py"), "utf8");
    const keys = [...new Set([...src.matchAll(/"(account\.err\.\w+)"/g)].map((m) => m[1]))];
    expect(keys.length).toBeGreaterThan(15);
    for (const k of keys) expect(accountEn, k).toHaveProperty(k!);
  });
});

describe("rules", () => {
  it("closes live tips only on a verified record", () => {
    expect(tipsLocked(rights({ levels: { live_tips: "off" } }))).toBe(true);
    expect(tipsLocked(rights({ basis: "stale", levels: { live_tips: "off" } }))).toBe(true);
    expect(tipsLocked(rights({ basis: "soloFallback", levels: { live_tips: "off" } }))).toBe(false);
    expect(tipsLocked(undefined)).toBe(false);
    expect(lockedShown(rights({ locked: ["live_tips", "c_level"] }))).toEqual(["live_tips"]);
    expect(signedIn({ ok: true, account: me, rights: rights() })).toBe(true);
    expect(signedIn({ ok: true, signed_in: false })).toBe(false);
    expect(formatCode("Your code: 1234-5678")).toBe("1234 5678");
  });
});

describe("Settings > Pacenote account", () => {
  it("signs in with email and password and shows the plan, then signs out", async () => {
    reply = (r) => (r.op === "login" ? { ok: true, account: me, rights: rights({ trial_days_left: 5 }) } : r.op === "logout" ? { ok: true, signed_in: false, ended: true } : { ok: true, signed_in: false });
    render(<AccountCard t={t} lang="en" />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "mike@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Signed in as Mike (mike@example.com).")).toBeTruthy();
    expect(screen.getByText("Plan: Solo. Trial, 5 days left.")).toBeTruthy();
    expect((await screen.findByTestId("ai-way")).textContent).toContain("Claude Code");
    expect(sent.find((r) => r.op === "login")).toEqual({ op: "login", email: "mike@example.com", password: "correct horse battery" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeTruthy();
    expect((screen.getByLabelText("Password") as HTMLInputElement).value).toBe("");
  });

  it("opens the console in its own window and says why it did not (G6)", async () => {
    reply = () => ({ ok: true, signed_in: true, account: { ...me, orgs: [{ id: "t1", name: "Acme", kind: "team", role: "admin", plan: "team", manages: true }] }, rights: rights() });
    render(<AccountCard t={t} lang="en" />);
    const box = await screen.findByTestId("console");
    expect(box.textContent).toContain("Your organization's people, teams and projects.");
    expect(box.textContent).toContain("Signed in with this PC."); // QA live (0.36.1): never "this Mac" on Windows
    expect(box.textContent).not.toContain("Mac");
    fireEvent.click(screen.getByRole("button", { name: "Console" }));
    await waitFor(() => expect(sent).toContainEqual({ cmd: "pn_console_open", next: null }));
    expect(sent).toContainEqual({ cmd: "pn_analytics", op: "track", event: "action", props: { name: "open_console" }, scr: expect.any(String) }); // G7
    consoleAnswer = { ok: true, console_error: { key: "console.err.server", args: { code: "503" } } };
    fireEvent.click(await screen.findByRole("button", { name: "Console" }));
    expect((await screen.findByTestId("console-error")).textContent).toBe("The server answered 503. Try again in a minute.");
    consoleAnswer = { ok: true, opened: true };
  });

  it("shows the server's problem in words", async () => {
    reply = (r) => (r.op === "login" ? { ok: false, error: { key: "account.err.locked", args: { time: "1:15" }, type: "locked", status: 429 } } : { ok: true, signed_in: false });
    render(<AccountCard t={t} lang="en" />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "mike@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByTestId("account-error")).textContent).toBe("Too many tries. Try again in 1:15.");
  });

  it("asks for the two-step code after a right password", async () => {
    reply = (r) => r.op === "login" ? { ok: true, two_factor: { challenge_id: "ch-1", expires: "x" } }
      : r.op === "two_factor" ? { ok: true, account: me, rights: rights() } : { ok: true, signed_in: false };
    render(<AccountCard t={t} lang="en" />);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "mike@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    fireEvent.change(await screen.findByLabelText("Code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await screen.findByText("Signed in as Mike (mike@example.com).");
    expect(sent.find((r) => r.op === "two_factor")).toMatchObject({ challenge_id: "ch-1", code: "123456" });
  });

  it("creates an account with the emailed code", async () => {
    reply = (r) => r.op === "register" ? { ok: true, signup_id: "su-1", expires_in: 900, resend_in: 60 }
      : r.op === "verify" ? { ok: true, account: { ...me, email: "emily@example.com", name: "Emily" }, rights: rights() } : { ok: true, signed_in: false };
    render(<AccountCard t={t} lang="uk" />);
    fireEvent.click(await screen.findByRole("button", { name: "Create an account" }));
    fireEvent.change(screen.getByLabelText("Name (optional)"), { target: { value: "Emily" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "emily@example.com" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "a long enough phrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("We sent a code to emily@example.com.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Code"), { target: { value: "12345678" } });
    expect((screen.getByLabelText("Code") as HTMLInputElement).value).toBe("1234 5678");
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await screen.findByText("Signed in as Emily (emily@example.com).");
    expect(sent.find((r) => r.op === "register")).toMatchObject({ locale: "uk", name: "Emily" });
    expect(sent.find((r) => r.op === "verify")).toMatchObject({ signup_id: "su-1", code: "12345678" });
  });

  it("names a closed module and the stale plan", async () => {
    reply = () => ({ ok: true, signed_in: true, account: me, rights: rights({ basis: "stale", stale_days: 3, locked: ["live_tips"], levels: { live_tips: "off" } }) });
    render(<AccountCard t={t} lang="en" />);
    expect(await screen.findByText("Your plan does not include: live tips.")).toBeTruthy();
    expect(screen.getByText(/last updated 3 days ago/)).toBeTruthy();
  });

  it("is absent in a build without the account", async () => {
    const mod = await import("@tauri-apps/api/core");
    const spy = vi.spyOn(mod, "invoke").mockImplementation(async (c: string) => { throw `Command ${c} not found`; });
    const { container } = render(<AccountCard t={t} lang="en" />);
    await waitFor(() => expect(container.textContent).toBe(""));
    spy.mockRestore();
  });
});

describe("Home note", () => {
  it("asks to sign in when signed out, and names closed live tips", async () => {
    reply = () => ({ ok: true, rights: rights({ basis: "signedOut" }) });
    const go = vi.fn();
    render(<AccountNote t={t} goSettings={go} />);
    expect((await screen.findByTestId("account-note")).textContent).toContain("Sign in to your Pacenote account.");
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect(go).toHaveBeenCalled();
    cleanup();
    reply = () => ({ ok: true, rights: rights({ levels: { live_tips: "off" } }) });
    render(<AccountNote t={t} goSettings={go} />);
    expect((await screen.findByTestId("account-note")).textContent).toContain("does not include live tips");
    cleanup();
    reply = () => ({ ok: true, rights: rights() });
    const { container } = render(<AccountNote t={t} goSettings={go} />);
    await waitFor(() => expect(sent.length).toBeGreaterThan(0));
    expect(container.textContent).toBe("");
  });
});

describe("Local AI install (B16)", () => {
  it("offers the model while it is missing, shows the download and checks again when it is done", async () => {
    const { LocalAiCard } = await import("../src/localai");
    const row = (state: string) => ({ hardware: { cores: 8, ram_gb: 16, providers: ["CPUExecutionProvider"] }, rows: [{ id: "embed", state, backend: "cpu", best: "cpu", threads: 2 }] });
    localAi = row("model_missing");
    render(<LocalAiCard t={t} />);
    fireEvent.click(await screen.findByTestId("localai-install"));
    await waitFor(() => expect(sent).toContainEqual({ cmd: "pn_local_ai_install" }));
    heard["pn://localai-line"]!({ payload: { text: "PROGRESS 285000000 570000000 B" } });
    expect(await screen.findByText("Downloading the model: 50%")).toBeTruthy();
    localAi = row("ready");
    heard["pn://localai-done"]!({ payload: { ok: true, error: null } });
    await waitFor(() => expect(screen.queryByTestId("localai-install")).toBeNull());
    expect(screen.getByTestId("localai-embed").textContent).toContain("ready");
  });
});

describe("Local AI rows", () => {
  it("names the backend, a better one the computer has, Ollama and the tips rule", async () => {
    const { rowText } = await import("../src/localai");
    expect(rowText(t, { id: "embed", state: "ready", backend: "cpu", best: "directml", threads: 2 }))
      .toBe("Search by meaning (bge-m3): ready, runs on the CPU with 2 threads. This computer also has DirectML; Pacenote does not use it yet.");
    expect(rowText(t, { id: "embed", state: "model_missing", backend: "cpu", best: "cpu" })).toContain("not installed yet");
    expect(rowText(t, { id: "llm", state: "running", models: ["qwen3:8b"] })).toBe("Local model (Ollama): running, models: qwen3:8b.");
    expect(rowText(t, { id: "llm", state: "running", models: [] })).toContain("none pulled yet");
    expect(rowText(t, { id: "llm", state: "missing" })).toContain("not installed");
    expect(rowText(t, { id: "tips", state: "cloud_only" })).toContain("never a local model");
    expect(translator("uk")("localai.title")).toBe("Локальний AI");
  });
});

describe("the no-AI notes (win-qa-live bug: Claude Code without a key was told it needs a key)", () => {
  it("say nothing when Claude Code carries the AI, and fall back to the key in a build without pn_ai_way", async () => {
    const { noAi } = await import("../src/account");
    expect(noAi({ hasKey: false, aiReady: true })).toBe(false);
    expect(noAi({ hasKey: false, aiReady: false })).toBe(true);
    expect(noAi({ hasKey: false, aiReady: null })).toBe(true);
    expect(noAi({ hasKey: false })).toBe(true);
    expect(noAi({ hasKey: true, aiReady: null })).toBe(false);
    expect(noAi({ hasKey: null, aiReady: null })).toBe(false);
  });
});
