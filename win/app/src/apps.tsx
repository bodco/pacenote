// PB-454 (parity H23): Settings > Account > Apps, the Mac's AppsSettingsSection. "Let apps use my AI routes" is off by
// default; the first open shows the one-time explanation; the plan account switches are shown off and unavailable here
// (the core offers plan routes to apps only on a Mac, rules/apps.yaml); "Apps may use my API keys", the app tokens
// (made and revoked after Windows Hello), each token's routes and ceiling, the asks of the last 24 hours without any
// text, and Clear holds. Everything goes through pn_apps (apps.rs over livetips_m0.apps_shell); no key reaches the page,
// and a new token's string lives in this component's state until Done.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { useAccountChanges } from "./account";
import type { T } from "./i18n";

export const ROUTES = ["code", "codex", "api", "openai", "gemini", "local"] as const;
export const PLAN_ROUTES = ["code", "codex"];
export const KEY_ROUTES = ["api", "openai", "gemini"];

export type TokenSetting = { routes: string[]; appCeiling: number };
export type AppsState = { enabled: boolean; explanationSeen: boolean; planRoutes: Record<string, boolean>; appsMayUseKeys: boolean; tokens: Record<string, TokenSetting> };
export type AskRow = { ask_id: string; token_id: string; at: number; route: string | null; status: string; input_tokens: number | null; output_tokens: number | null; cost_usd: number | null; billed: boolean; switched: boolean };
export type Link = { key: string; seconds?: number };
export type View = { ok: boolean; state: AppsState; plan: Record<string, string>; asks: AskRow[]; executor_id: string; link: Link };
export type TokenItem = { id: string; name: string; executor_id: string; created_at: string | null; last_used_at: string | null };
type Answer = { ok: boolean; error?: string; code?: number; type?: string | null; cancelled?: boolean; unavailable?: boolean };

function apps<R>(op: string, args: Record<string, unknown> = {}): Promise<R> {
  return invoke<R>("pn_apps", { op, args });
}

/** The link line: the Mac's words where they hold here, this computer's where the Mac's name the Mac. */
export function linkText(t: T, l: Link): string {
  if (l.key === "apps.link.connected") return t("apps.win.link.connected");
  if (l.key === "apps.link.stopped.replaced") return t("apps.win.link.stopped.replaced");
  return t(l.key, l.seconds !== undefined ? { seconds: l.seconds } : undefined);
}

export function routeName(t: T, r: string): string {
  return r === "local" ? t("apps.win.route.local") : t(`apps.route.${r}`);
}

/** AppsSettingsSection.message: why a token was not made or revoked, in words. */
export function failText(t: T, a: Answer): string {
  if (a.error === "not_confirmed") return a.unavailable ? t("apps.win.token.err.hello") : t("apps.win.token.err.confirm");
  if (a.error === "bad_name") return t("apps.token.err.name");
  if (a.error === "vault") return t("apps.win.token.err.vault");
  if (a.error === "signed_out" || a.error === "not signed in") return t("apps.token.err.signedOut");
  if (a.error === "offline") return t("apps.token.err.unreachable");
  return t("apps.token.err.server", { why: a.type ?? String(a.code ?? a.error ?? "") });
}

/** A route of a token can be ticked: a plan route only where it is offered (never here), a key route only with a ceiling. */
export function routeBlocked(route: string, cur: TokenSetting, plan: Record<string, string>): boolean {
  if (KEY_ROUTES.includes(route) && cur.appCeiling <= 0) return true;
  return PLAN_ROUTES.includes(route) && plan[route] !== "on";
}

function day(s: string | null, lang: string): string | null {
  if (!s) return null;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d.toLocaleDateString(lang, { day: "numeric", month: "short", year: "numeric" });
}

export function AppsCard({ t, lang }: { t: T; lang: string }) {
  const account = useAccountChanges();
  const [v, setV] = useState<View | null>(null);
  const [link, setLink] = useState<Link | null>(null);
  const [allowedByOrg, setAllowedByOrg] = useState(true);
  const [tokens, setTokens] = useState<TokenItem[] | null>(null);
  const [tokensFailed, setTokensFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const [createError, setCreateError] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [revokeNote, setRevokeNote] = useState<Record<string, string>>({});
  const [holds, setHolds] = useState("");

  const load = async () => {
    const view = await apps<View>("view").catch(() => null);
    if (view?.ok) { setV(view); setLink(view.link); }
    const c = await apps<Answer & { enabled?: boolean; allowed_by_organization?: boolean }>("consent").catch(() => null);
    if (c?.ok) setAllowedByOrg(c.allowed_by_organization !== false);
    const l = await apps<Answer & { items?: TokenItem[] }>("tokens").catch(() => null);
    if (l?.ok && l.items) { setTokens(l.items); setTokensFailed(false); } else setTokensFailed(true);
    const again = await apps<View>("view").catch(() => null);      // the server may have turned the switch off or pruned tokens
    if (again?.ok) setV(again);
  };

  useEffect(() => { void load(); }, [account]);
  useEffect(() => {
    let stop: (() => void) | undefined;
    listen<Link>("pn://apps-link", (e) => setLink(e.payload)).then((u) => { stop = u; }, () => undefined);
    return () => stop?.();
  }, []);

  if (!v) return null;
  const st = v.state;
  const mine = (tokens ?? []).filter((x) => x.executor_id === v.executor_id && v.executor_id !== "");
  const change = async (c: Record<string, unknown>) => {
    const r = await apps<Answer & { state?: AppsState }>("change", { change: c }).catch(() => null);
    if (r?.ok && r.state) setV({ ...v, state: r.state });
    return r;
  };

  const setEnabled = async (on: boolean) => {
    setNote("");
    setBusy(true);
    const r = await change({ what: "enabled", on });
    if (on && !r?.ok) setNote(t("apps.switch.failed"));
    setBusy(false);
  };

  const create = async () => {
    setCreateError("");
    setBusy(true);
    const r = await apps<Answer & { token_id?: string; token_string?: string }>("create", { name }).catch(() => ({ ok: false, error: "offline" } as Answer));
    setBusy(false);
    if (r.ok && "token_string" in r && r.token_string) {
      setName("");
      setShown(r.token_string);
      await load();
    } else if (!r.cancelled) setCreateError(failText(t, r));
  };

  const revoke = async (id: string) => {
    setRevokeNote((n) => ({ ...n, [id]: "" }));
    setBusy(true);
    const r = await apps<Answer>("revoke", { token_id: id }).catch(() => ({ ok: false, error: "offline" } as Answer));
    setBusy(false);
    if (r.ok) await load();
    else if (!r.cancelled) setRevokeNote((n) => ({ ...n, [id]: t("apps.win.token.revoke.failed", { why: failText(t, r) }) }));
  };

  const clearHolds = async () => {
    setHolds("");
    const r = await apps<Answer>("clear_holds").catch(() => null);
    setHolds(t(r?.ok ? "apps.reservations.done" : "apps.reservations.failed"));
  };

  const on = st.enabled && allowedByOrg;
  return (
    <section className="card" aria-labelledby="h-apps" data-testid="apps-card" data-settings="acc.apps">
      <h2 id="h-apps">{t("apps.head")}</h2>
      {!st.explanationSeen && (
        <div role="dialog" aria-labelledby="h-apps-explain" className="note" data-testid="apps-explain">
          <h3 id="h-apps-explain">{t("apps.explain.title")}</h3>
          <p>{t("apps.win.explain.body")}</p>
          <button onClick={() => void change({ what: "explained" })}>{t("apps.explain.ok")}</button>
        </div>
      )}
      <p className="muted">{t("apps.win.sub")}</p>
      <label className="row">
        <input type="checkbox" role="switch" checked={on} disabled={!allowedByOrg || busy || !st.explanationSeen} onChange={(e) => void setEnabled(e.target.checked)} />
        <span>{t("apps.switch")}</span>
      </label>
      <p className="muted">{allowedByOrg ? t("apps.win.switch.note") : t("apps.switch.org")}</p>
      {on && link && <p className="muted" aria-live="polite" data-testid="apps-link">{linkText(t, link)}</p>}
      {note && <p role="alert">{note}</p>}

      <h3>{t("apps.plan.head")}</h3>
      {PLAN_ROUTES.map((r) => (
        <div key={r}>
          <label className="row">
            <input type="checkbox" role="switch" checked={v.plan[r] === "on"} disabled={v.plan[r] === "unavailable"}
              onChange={(e) => void change({ what: "plan", route: r, on: e.target.checked })} />
            <span>{t(`apps.plan.${r}`)}</span>
          </label>
          {v.plan[r] === "unavailable" && <p className="muted">{t("apps.win.plan.unavailable")}</p>}
        </div>
      ))}
      <p className="muted">{t("apps.win.plan.text")}</p>
      <p className="muted">{t("apps.plan.gemini")}</p>

      <label className="row">
        <input type="checkbox" role="switch" checked={st.appsMayUseKeys} onChange={(e) => void change({ what: "keys", on: e.target.checked })} />
        <span>{t("apps.keys")}</span>
      </label>
      <p className="muted">{t("apps.keys.note")}</p>
      <p className="muted">{t("apps.cap.head")}. {t("apps.win.cap.scope")}</p>

      <h3>{t("apps.tokens.head")}</h3>
      {tokens === null && !tokensFailed && <p className="muted">...</p>}
      {tokensFailed && <p role="alert">{t("apps.tokens.loadFailed")}</p>}
      {tokens !== null && mine.length === 0 && <p className="muted">{t("apps.tokens.none")}</p>}
      {mine.map((tk) => {
        const cur = st.tokens[tk.id] ?? { routes: [], appCeiling: 0 };
        const made = day(tk.created_at, lang);
        const used = day(tk.last_used_at, lang);
        return (
          <div key={tk.id} className="card" data-testid="apps-token">
            <div className="row">
              <strong>{tk.name || tk.id}</strong>
              <button disabled={busy} onClick={() => void revoke(tk.id)}>{t("apps.token.revoke")}</button>
            </div>
            <p className="muted">
              {[made ? t("apps.token.created", { date: made }) : null, used ? t("apps.token.lastUsed", { date: used }) : t("apps.token.neverUsed")].filter(Boolean).join(" · ")}
            </p>
            {revokeNote[tk.id] && <p role="alert">{revokeNote[tk.id]}</p>}
            <p className="muted">{t("apps.token.routes")}</p>
            {ROUTES.map((r) => (
              <label key={r} className="row">
                <input type="checkbox" checked={cur.routes.includes(r)} disabled={routeBlocked(r, cur, v.plan) && !cur.routes.includes(r)}
                  onChange={(e) => {
                    const rs = new Set(cur.routes);
                    if (e.target.checked) rs.add(r); else rs.delete(r);
                    void change({ what: "token", id: tk.id, routes: [...rs], appCeiling: cur.appCeiling });
                  }} />
                <span>{routeName(t, r)}</span>
              </label>
            ))}
            <label className="row">
              <span>{t("apps.token.ceiling")}</span>
              <input type="number" min={0} step={0.01} defaultValue={cur.appCeiling} aria-label={t("apps.token.ceiling")}
                onBlur={(e) => void change({ what: "token", id: tk.id, routes: cur.routes, appCeiling: Number(e.target.value) || 0 })} />
            </label>
            <p className="muted">{t("apps.token.ceiling.note")}</p>
          </div>
        );
      })}
      <div className="row">
        <input value={name} placeholder={t("apps.token.name")} aria-label={t("apps.token.name")} maxLength={80} onChange={(e) => setName(e.target.value)} />
        <button disabled={busy || name.trim() === ""} onClick={() => void create()}>{t("apps.token.create")}</button>
      </div>
      {createError && <p role="alert">{createError}</p>}
      {shown && (
        <div role="dialog" aria-labelledby="h-apps-token" className="note" data-testid="apps-token-shown">
          <h3 id="h-apps-token">{t("apps.token.shown.head")}</h3>
          <p>{t("apps.token.shown.note")}</p>
          <code style={{ wordBreak: "break-all" }}>{shown}</code>
          <div className="row">
            <button onClick={() => { void navigator.clipboard?.writeText(shown); setCopied(true); }}>{t(copied ? "apps.token.copied" : "apps.token.copy")}</button>
            <button onClick={() => { setShown(null); setCopied(false); }}>{t("apps.token.done")}</button>
          </div>
        </div>
      )}

      <h3>{t("apps.asks.head")}</h3>
      {v.asks.length === 0 && <p className="muted">{t("apps.asks.none")}</p>}
      <ul>
        {v.asks.slice(0, 20).map((a) => {
          const known = ["answered", "out", "error", "refused", "unfinished"];
          const status = known.includes(a.status) ? t(`apps.asks.status.${a.status}`) : t("apps.asks.status.other", { why: a.status });
          const nm = (tokens ?? []).find((x) => x.id === a.token_id)?.name || a.token_id;
          const parts = [new Date(a.at * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" }), nm, a.route ? routeName(t, a.route) : "", status];
          if (a.input_tokens !== null && a.output_tokens !== null) parts.push(t("apps.asks.row.tokens", { input: a.input_tokens, output: a.output_tokens }));
          if (a.cost_usd !== null && a.billed) parts.push(`$${a.cost_usd.toFixed(2)}`);
          if (a.switched) parts.push(t("apps.asks.switched"));
          return <li key={a.ask_id}>{parts.filter(Boolean).join(" · ")}</li>;
        })}
      </ul>
      <p className="muted">{t("apps.asks.note")}</p>

      {(st.enabled || Object.keys(st.tokens).length > 0) && (
        <>
          <h3>{t("apps.reservations.head")}</h3>
          <p className="muted">{t("apps.reservations.note")}</p>
          <div className="row">
            <button onClick={() => void clearHolds()}>{t("apps.reservations.clear")}</button>
            {holds && <span className="muted">{holds}</span>}
          </div>
        </>
      )}
    </section>
  );
}
