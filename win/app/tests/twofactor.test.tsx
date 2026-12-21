// @vitest-environment jsdom
// W15 (parity G2): two-factor sign-in in Settings > Pacenote account, and the Windows Hello lock of the saved session.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type Req = { op: string; [k: string]: unknown };
let accountAnswer: (r: Req) => unknown = () => ({ ok: false });
const lock = vi.fn(async (_a: unknown): Promise<unknown> => ({ ok: true, on: false, unlocked: false }));
const invoke = vi.fn(async (cmd: string, args?: { req?: Req; [k: string]: unknown }) => {
  if (cmd === "pn_account") return accountAnswer(args!.req!);
  if (cmd === "pn_account_lock") return lock(args);
  if (cmd === "pn_recovery_codes_save") return "pacenote-recovery-codes.txt";
  throw new Error(`Command ${cmd} not found`);
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: never) => invoke(c, a) }));

import { LockRow, TwoFactorSection, UnlockPanel, codesFile, statusLine, type TwoFactorState } from "../src/twofactor";
import { translator } from "../src/i18n";

const t = translator("en");
const off: TwoFactorState = { enabled: false, required: false, offer: false, recovery_left: null, enabled_at: null, prompt: "none" };
const on: TwoFactorState = { ...off, enabled: true, recovery_left: 10, enabled_at: "2026-12-01T09:00:00Z" };
const codes = Array.from({ length: 10 }, (_, i) => `k7m2p9xq${i}d`);

afterEach(() => { cleanup(); invoke.mockClear(); lock.mockClear(); });

describe("two-factor sign-in", () => {
  it("turns on: the key to type, the first code, then the recovery codes once with Close after they are saved", async () => {
    const seen: Req[] = [];
    accountAnswer = (r) => {
      seen.push(r);
      if (r.op === "two_factor_status") return { ok: true, two_factor: off };
      if (r.op === "two_factor_setup") return { ok: true, setup: { setup_id: "s1", otpauth_uri: "otpauth://totp/Pacenote:mike%40example.com?secret=JBSWY3DPEHPK3PXP", secret: "JBSWY3DPEHPK3PXP", secret_grouped: "JBSW Y3DP EHPK 3PXP" } };
      if (r.op === "two_factor_confirm") return { ok: true, recovery_codes: codes, two_factor: on };
      return { ok: false };
    };
    render(<TwoFactorSection t={t} lang="en" email="mike@example.com" />);
    fireEvent.click(await screen.findByText("Turn on two-factor sign-in"));
    expect((await screen.findByTestId("tf-secret")).textContent).toBe("JBSW Y3DP EHPK 3PXP");
    const confirm = screen.getByText("Confirm") as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Code from the app"), { target: { value: "123 456" } });
    fireEvent.click(confirm);
    await screen.findByTestId("tf-codes");
    expect(seen.find((r) => r.op === "two_factor_confirm")).toMatchObject({ setup_id: "s1", code: "123 456" });
    expect(screen.getAllByRole("listitem")).toHaveLength(10);
    const close = screen.getByText("Close") as HTMLButtonElement;
    expect(close.disabled).toBe(true);
    fireEvent.click(screen.getByText("Download"));
    await waitFor(() => expect(close.disabled).toBe(false));
    expect(invoke).toHaveBeenCalledWith("pn_recovery_codes_save", { text: codesFile(t, "mike@example.com", codes) });
    fireEvent.click(close);
    expect(screen.queryByTestId("tf-codes")).toBeNull();
    expect(screen.getByText(/On since/)).toBeTruthy();
  });

  it("turns off with a proof and shows the server's refusal", async () => {
    accountAnswer = (r) => {
      if (r.op === "two_factor_status") return { ok: true, two_factor: on };
      if (r.op === "two_factor_off") return r.proof === "654321" ? { ok: true, two_factor: off } : { ok: false, error: { key: "account.2fa.err.code", args: {}, type: "invalid_code", status: 403 } };
      return { ok: false };
    };
    render(<TwoFactorSection t={t} lang="en" email="mike@example.com" />);
    expect(await screen.findByText("Recovery codes left: 10")).toBeTruthy();
    fireEvent.click(screen.getByText("Turn off"));
    const box = screen.getByLabelText("Code or recovery code");
    fireEvent.change(box, { target: { value: "111111" } });
    fireEvent.click(screen.getAllByText("Turn off").find((b) => b.tagName === "BUTTON")!);
    expect((await screen.findByTestId("tf-error")).textContent).toBe("That code is not right. Enter the current code from the app.");
    fireEvent.change(box, { target: { value: "654321" } });
    fireEvent.click(screen.getAllByText("Turn off").find((b) => b.tagName === "BUTTON")!);
    expect((await screen.findByTestId("tf-done")).textContent).toBe("Two-factor sign-in is off. Your recovery codes no longer work.");
  });

  it("is hidden when the server has no two-factor sign-in, and names the organization's rule", async () => {
    accountAnswer = () => ({ ok: true, two_factor: null });
    render(<TwoFactorSection t={t} lang="en" email="mike@example.com" />);
    await waitFor(() => expect(invoke).toHaveBeenCalled());
    expect(screen.queryByTestId("two-factor")).toBeNull();
    expect(statusLine(t, { ...off, prompt: "required" }, "en")).toBe("Your organization requires two-factor sign-in. Turn it on to keep using Pacenote.");
  });
});

describe("the Windows Hello lock", () => {
  it("turns on through pn_account_lock and keeps the switch off when Windows Hello is cancelled", async () => {
    lock.mockImplementation(async (a) => ((a as { op: string }).op === "get" ? { ok: true, on: false } : { ok: false, cancelled: true }));
    render(<LockRow t={t} />);
    const box = (await screen.findByRole("checkbox")) as HTMLInputElement;
    fireEvent.click(box);
    await waitFor(() => expect(lock).toHaveBeenCalledWith({ op: "set", on: true }));
    expect(box.checked).toBe(false);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("unlocks the saved sign-in", async () => {
    lock.mockImplementation(async () => ({ ok: true, on: true, unlocked: true }));
    const done = vi.fn();
    render(<UnlockPanel t={t} email="mike@example.com" onUnlocked={done} />);
    fireEvent.click(screen.getByText("Unlock as mike@example.com"));
    await waitFor(() => expect(done).toHaveBeenCalled());
  });
});
