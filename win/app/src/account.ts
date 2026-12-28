// W12 (slice 5, parity G1 and G3): the Pacenote account in the window. The logic is the core's livetips_m0.pn_account,
// reached through the shell's pn_account; this file holds the answer types and the few pure rules the page needs.
import { useEffect, useState } from "react";
import { optional } from "./optional";

export type AccountError = { key: string; args: Record<string, string | number>; type: string; status: number };
export type Org = { id: string; name: string; kind: string; role: string; plan: string; manages?: boolean };
export type Account = { email: string; name: string; orgs: Org[]; default_org?: string; pending_invites?: number };
export type Rights = {
  basis: "signedOut" | "live" | "stale" | "soloFallback";
  stale_days: number;
  org: string;
  plan: string;
  trial_days_left: number | null;
  levels: Record<string, string>;
  locked: string[];
  quotas_exhausted: string[];
  all_plans_free: boolean;
};
export type Answer = {
  ok: boolean;
  error?: AccountError;
  signed_in?: boolean;
  ended?: boolean;
  offline?: boolean;
  account?: Account;
  rights?: Rights;
  two_factor?: { challenge_id: string; expires: string };
  signup_id?: string;
  reset_id?: string;
  expires_in?: number;
  resend_in?: number;
  google?: boolean;
  email?: boolean;
  /** G1: Continue with Google met an account with a password: its password joins the two (op google_link). */
  link?: { id: string; email: string; expires_in: number };
  /** G1: Cancel ended the wait for Google. */
  cancelled?: boolean;
};
export type AiWay = { key: boolean; claudeCode: boolean; route: "api" | "code" | "none" };

/** No AI for this call: no Claude key and no Claude Code (ctx.aiReady, from `pn_ai_way`). Nothing is said while the
 * key is not known yet. */
export function noAi(c: { hasKey: boolean | null; aiReady?: boolean | null }): boolean {
  return c.hasKey === false && c.aiReady !== true;
}

// The account card tells the rest of the window that the person signed in, signed out or changed: a card that asked
// before keeps a "signed out" answer (or the last account's data) until Settings is opened again.
const changed = new Set<() => void>();
export function accountChanged(): void {
  changed.forEach((f) => f());
}

/** A number that grows with every account change: put it in the deps of an effect that asks something of the account. */
export function useAccountChanges(): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    const f = () => setN((x) => x + 1);
    changed.add(f);
    return () => { changed.delete(f); };
  }, []);
  return n;
}

/** One request to the account. `null`: this build has no account (the command is missing). */
export async function account(req: Record<string, unknown>): Promise<Answer | null> {
  const r = await optional<Answer>("pn_account", { req });
  return r.available ? r.value : null;
}

/** G1: Continue with Google (the browser, then the server). `null`: this build has no Google sign-in command. */
export async function googleSignIn(hint: string | null): Promise<Answer | null> {
  const r = await optional<Answer>("pn_account_google", { hint });
  return r.available ? r.value : null;
}

/** G1: whether this build has the Google client (pn_google_status.enabled), so the Google button is shown. PB-445:
 * signed out pn_google_status (it lists the calendar accounts) is closed; the sign-in gate says it instead. */
export async function googleInBuild(): Promise<boolean> {
  const g = await optional<{ google?: boolean }>("pn_signin_gate").catch(() => ({ available: false as const }));
  const told = g.available ? g.value?.google : undefined;
  if (typeof told === "boolean") return told;
  const r = await optional<{ enabled?: boolean }>("pn_google_status");
  return r.available && r.value?.enabled === true;
}

/** An answer carries a new sign-in: the account and its rights came with it. */
export function signedIn(a: Answer | null): boolean {
  return !!a?.ok && !!a.account && !!a.rights && a.signed_in !== false;
}

/** The modules the window names when the plan keeps them closed (the rest are not on Windows yet). */
export const SHOWN_MODULES = ["live_tips", "meeting_sheet", "transcribe", "search", "followup", "server_sync"];

export function lockedShown(r: Rights | undefined): string[] {
  return (r?.locked ?? []).filter((m) => SHOWN_MODULES.includes(m));
}

/** Live tips need the plan's live_tips; signed out, or without a verified record, nothing is closed (spec 6.3). */
export function tipsLocked(r: Rights | undefined): boolean {
  return !!r && (r.basis === "live" || r.basis === "stale") && r.levels.live_tips === "off";
}

/** The 8-digit email code as typed or pasted, shown as "1234 5678". */
export function formatCode(s: string, n = 8): string {
  const d = s.replace(/\D/g, "").slice(0, n);
  const half = n / 2;
  return d.length > half ? `${d.slice(0, half)} ${d.slice(half)}` : d;
}
