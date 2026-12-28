/// <reference types="vite/client" />
// PB-445: sign-in is required, as on the Mac (PB-443). The shell decides (src-tauri/src/signin.rs, the Mac's
// WindowGate.decide) and refuses every command with calls, tasks, search, projects or settings while it is closed; the
// page only follows it: open, the whole window; closed, the sign-in screen and nothing else.
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { optional } from "./optional";
import { useAccountChanges } from "./account";

export type Decision = "open" | "wait" | "signIn";
export type GateView = { decision: Decision; google?: boolean };

/** The refusal of a command the gate closed (signin::SIGNED_OUT). */
export const SIGNED_OUT = "account.signedOut";

/** Until the shell's first answer the window is empty (a signed-in start never flashes the sign-in screen); a shell
 * that does not answer in this time gets the waiting screen. */
export const FIRST_ANSWER_MS = 3_000;

// The decision the window starts with before the shell's first answer: none in the app. Screen tests whose subject is
// not the gate start open (tests/rtl-setup.ts), so their window mounts inside render() as before PB-445; the shell is
// still asked and its answer still rules. Only in a test build (vitest's mode): a real build always starts with none.
function startWith(): Decision | undefined {
  if (import.meta.env.MODE !== "test") return undefined;
  return (globalThis as { __pnGateStartsOpen?: boolean }).__pnGateStartsOpen === true ? "open" : undefined;
}

export function isDecision(v: unknown): v is Decision {
  return v === "open" || v === "wait" || v === "signIn";
}

/** The gate now. A build without the command (a test, an older shell) is open, as a build with no account server. */
export async function askGate(): Promise<GateView> {
  const r = await optional<GateView>("pn_signin_gate");
  if (!r.available) return { decision: "open" };
  return isDecision(r.value?.decision) ? r.value : { decision: "wait" };
}

/** The decision for the window: asked at start, after every account change (a sign-in on the sign-in screen), at
 * the end of a call, and told by the shell (`pn://signin-gate`) on a sign-out or a session the server ended.
 * `undefined` until the first answer. A failed question keeps the window waiting, never open. */
export function useSignInGate(): Decision | undefined {
  const [d, setD] = useState<Decision | undefined>(startWith);
  const changes = useAccountChanges();
  useEffect(() => {
    let live = true;
    askGate().then((g) => { if (live) setD(g.decision); }, () => { if (live) setD((x) => x ?? "wait"); });
    return () => { live = false; };
  }, [changes]);
  useEffect(() => {
    const subs = [
      listen<{ decision: string }>("pn://signin-gate", (e) => {
        const v = e.payload?.decision;
        if (isDecision(v)) setD(v);
      }),
      // the gate applies after a live call: the call's end asks again
      listen("pn://call-done", () => { askGate().then((g) => setD(g.decision), () => {}); }),
    ];
    return () => { subs.forEach((s) => s.then((f) => f())); };
  }, []);
  // Not answered at all: after a short while the window says it waits (and asks again), never a blank forever
  useEffect(() => {
    if (d !== undefined) return;
    const h = setTimeout(() => setD((x) => x ?? "wait"), FIRST_ANSWER_MS);
    return () => clearTimeout(h);
  }, [d]);
  // Wait: Credential Manager did not answer yet; ask again shortly
  useEffect(() => {
    if (d !== "wait") return;
    const h = setTimeout(() => { askGate().then((g) => setD(g.decision), () => {}); }, 2000);
    return () => clearTimeout(h);
  }, [d]);
  return d;
}
