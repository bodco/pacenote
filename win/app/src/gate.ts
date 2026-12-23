// Parity G3 (ModuleGate.swift, Entitlements.Rights.state): what a closed feature shows. A closed feature is never
// hidden: its entry stays, and using it shows why it is closed and what to do. The rights come from the core's
// pn_account (signed records, checked on this PC); without a verified record nothing is closed (spec 6.3).
import { account, type Rights } from "./account";
import { track } from "./screenview";

export type Quota = { limit: number | null; used: number; state: string; period: string | null; resets_at: string | null };
export type GateRights = Rights & {
  ranks?: Record<string, string[]>;
  required_plan?: Record<string, string>;
  can_request_plan?: boolean;
  plan_id?: string | null;
  quotas?: Record<string, Quota>;
  quota_module?: Record<string, string>;
};
export type ModuleState =
  | { kind: "open" }
  | { kind: "plan"; required: string | null; canRequest: boolean }
  | { kind: "warn" | "quota"; id: string; quota: Quota };

/** Rights.can and Rights.state of the Mac: the module is at least at `level` (default: its first level above off),
 * then a quota that ran out closes it and one close to its limit warns. */
export function moduleState(r: GateRights | null | undefined, m: string, level?: string): ModuleState {
  if (!r) return { kind: "open" };
  const ranks = r.ranks?.[m] ?? ["off", "on"];
  const have = r.levels[m] ?? (r.ranks ? "off" : "on");
  const need = level ?? (ranks.length > 1 ? ranks[1]! : "on");
  const rank = (l: string) => Math.max(0, ranks.indexOf(l));
  if (have === "off" || rank(have) < rank(need)) {
    const known = r.basis === "live" || r.basis === "stale";
    return { kind: "plan", required: known ? r.required_plan?.[m] ?? null : null, canRequest: known && !!r.can_request_plan };
  }
  const ids = Object.entries(r.quota_module ?? {}).filter(([, mod]) => mod === m).map(([id]) => id).sort();
  for (const want of ["exhausted", "warn"] as const) {
    for (const id of ids) {
      const q = r.quotas?.[id];
      if (q?.state === want) return { kind: want === "exhausted" ? "quota" : "warn", id, quota: q };
    }
  }
  return { kind: "open" };
}

/** The state's short name in the module_locked event (ModuleGate.key). */
export function stateKey(s: ModuleState): string {
  return s.kind;
}

/** "Team" for "team"; a plan the app does not know reads as it came (ModuleGate.planName). */
export function planName(id: string | null | undefined): string | null {
  return id ? id.charAt(0).toUpperCase() + id.slice(1) : null;
}

/** Words for a quota amount (QuotaText.amount). */
export function quotaAmount(id: string, v: number, t: (k: string, a?: Record<string, string | number>) => string): string {
  if (id === "tip_minutes") {
    const m = Math.round(v), h = Math.floor(m / 60), r = m % 60;
    if (h === 0) return t("quota.min", { m: r });
    return r === 0 ? t("quota.h", { h }) : t("quota.hmin", { h, m: r });
  }
  if (id === "storage_mb") return v >= 1000 ? `${(v / 1000).toFixed(1)} GB` : `${Math.round(v)} MB`;
  return v === Math.round(v) ? String(v) : v.toFixed(1);
}

/** "Storage: 90 MB of 100 MB used this month. Resets Dec 1." (QuotaText.line) */
export function quotaLine(id: string, q: Quota, t: (k: string, a?: Record<string, string | number>) => string, lang: string): string {
  const name = t(`quota.${id}`);
  if (q.limit === null) return t("quota.unlimited", { name, used: quotaAmount(id, q.used, t) });
  let s = t(q.period === "month" ? "quota.usedMonth" : "quota.used", { name, used: quotaAmount(id, q.used, t), limit: quotaAmount(id, q.limit, t) });
  if (q.resets_at) {
    const d = new Date(q.resets_at);
    if (!isNaN(d.getTime())) s += " " + t("quota.resets", { date: d.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { month: "short", day: "numeric" }) });
  }
  return s;
}

// The last rights the window saw. A status answer anywhere in the window refreshes them; a gate older than a minute
// asks the core again (op rights: the cache on this PC, no network).
let last: { r: GateRights | null; at: number } = { r: null, at: 0 };
export function rememberRights(r: GateRights | null | undefined): void {
  if (r) last = { r, at: Date.now() };
}
export function forgetRights(): void {
  last = { r: null, at: 0 };
}

/** The rights a gate decides on: the last ones the window saw, asked again after a minute. */
export async function rights(): Promise<GateRights | null> {
  if (last.r && Date.now() - last.at < 60_000) return last.r;
  try {
    const a = await account({ op: "rights" });
    if (a?.ok && a.rights) rememberRights(a.rights as GateRights);
    return a?.ok ? ((a.rights as GateRights | undefined) ?? null) : last.r;
  } catch {
    return last.r;
  }
}

export type Locked = { module: string; level?: string; state: Exclude<ModuleState, { kind: "open" }>; org: string };
type Listener = (l: Locked | null) => void;
const listeners = new Set<Listener>();
export function onLocked(f: Listener): () => void {
  listeners.add(f);
  return () => listeners.delete(f);
}

/** ModuleGate.allow: true goes on (open, or a quota close to its limit). Otherwise the reason is shown, the
 * module_locked event is sent, and nothing starts. A build without an account never closes anything. */
export async function allow(m: string, level?: string): Promise<boolean> {
  const r = await rights();
  const s = moduleState(r, m, level);
  if (s.kind === "open" || s.kind === "warn") return true;
  track("module_locked", { module: m, state: stateKey(s) });
  const l: Locked = { module: m, level, state: s, org: r?.org ?? "" };
  listeners.forEach((f) => f(l));
  return false;
}

/** Wraps an entry: runs `go` only when the plan opens the module. */
export function gated(m: string, go: () => void, level?: string): () => void {
  return () => { allow(m, level).then((ok) => ok && go(), () => go()); };
}
