// Parity B2, B3, F6, F7, F9: Settings > AI. The jobs' AIs, the switch and its order, the connections (the OpenAI and
// Gemini keys in Credential Manager, the Claude and ChatGPT accounts through their CLIs, the local model), the health
// icon with its alerts (key rejected, no credit, a limit, signed out, a job with no AI) and the model lists. The rules
// are the core's (livetips_m0.ai_setup); the shell only passes the request on (pn_ai) and keeps the keys.
import { useEffect, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import { optional } from "./optional";
import type { T } from "./i18n";

export type Route = "api" | "code" | "codex" | "openai" | "gemini" | "local";
export const ROUTES: Route[] = ["code", "codex", "api", "openai", "gemini", "local"];
export const JOBS = ["prep", "tips", "after"] as const;
export type Job = (typeof JOBS)[number];

export type AiSettings = {
  prep: Route; tips: Route; after: Route; autoSwitch: boolean; localFallback: boolean; geminiFallback: boolean;
  chain: { route: Route; on: boolean }[];
  openaiPrep: string; openaiTips: string; openaiAfter: string; geminiPrep: string; geminiTips: string; geminiAfter: string;
};
export type Way = {
  route: Route; connected: boolean; kind: "key" | "account" | "local"; down: boolean; reason: string | null;
  has_key?: boolean; installed?: boolean; signed_in?: boolean; models?: string[];
  usage?: { windows?: { name: string; used_percent: number }[] };
};
export type HealthItem = { route: Route | null; reason: string; until?: number | null; job?: Job; used: boolean };
export type AiStatus = { ok: boolean; settings: AiSettings; ways: Way[]; connected: Route[]; health: { level: "ok" | "warn" | "bad"; items: HealthItem[] } };
export type ModelEntry = { id: string; label: string; known: boolean };

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const modelKey = (p: "openai" | "gemini", j: Job) => `${p}${cap(j)}` as keyof AiSettings;

/** The alert line of one health item. */
export function itemText(t: T, i: HealthItem, lang: string): string {
  if (i.reason === "no_ai") return t("winai.item.no_ai", { job: t(`winai.job.${i.job ?? "prep"}`) });
  const route = t(`winai.route.${i.route ?? "api"}`);
  if (i.reason === "limit") {
    return i.until ? t("winai.item.limit", { route, until: new Date(i.until * 1000).toLocaleString(lang) }) : t("winai.item.limitNoTime", { route });
  }
  return t(`winai.item.${["key_rejected", "no_credit", "signed_out", "spend_alert", "spend_capped"].includes(i.reason) ? i.reason : "out"}`, { route });
}

/** The AIs a job may be set to: every route but the local model for live tips. */
export function choicesFor(job: Job): Route[] {
  return ROUTES.filter((r) => !(job === "tips" && r === "local"));
}

/** The chain with one route moved up or down (the order the switch tries). */
export function moved(chain: AiSettings["chain"], i: number, by: -1 | 1): AiSettings["chain"] {
  const j = i + by;
  if (j < 0 || j >= chain.length) return chain;
  const out = chain.slice();
  [out[i], out[j]] = [out[j]!, out[i]!];
  return out;
}

const ADV_KEY = "pn.settings.advanced.ai";

/** PB-404: Settings > AI is one page. On top what is connected (health and the ways); `keyCard` (the Claude key) follows it;
 *  under Advanced: the AI of each job, the switch and its order, the models, and `extra` (the call agent, the spending
 *  limits, Local AI). Advanced stays mounted when it is closed, so the search and the links reach what is in it. */
export function AiCard({ t, lang, keyCard, extra }: { t: T; lang: string; keyCard?: ReactNode; extra?: ReactNode }) {
  const [adv, setAdv] = useState(() => { try { return localStorage.getItem(ADV_KEY) === "1"; } catch { return false; } });
  const [st, setSt] = useState<AiStatus | null | undefined>(undefined);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [paste, setPaste] = useState<Record<string, string>>({});
  const [models, setModels] = useState<Record<string, ModelEntry[]>>({});
  const run = (req: object) =>
    optional<AiStatus>("pn_ai", { req }).then((r) => { if (!r.available) setSt(null); else { setErr(null); setSt(r.value); } }, (e) => setErr(String(e)));
  const catalog = (force: boolean) => {
    for (const provider of ["openai", "gemini"]) {
      invoke<{ entries: ModelEntry[] }>("pn_ai", { req: { op: "catalog", provider, force } })
        .then((r) => setModels((m) => ({ ...m, [provider]: r.entries })), () => {});
    }
  };
  useEffect(() => { run({ op: "status" }); }, []);
  useEffect(() => { if (st) catalog(false); }, [st === undefined || st === null]);
  const advanced = (inner: ReactNode) => (
    <details className="advanced" id="ai-advanced" open={adv} onToggle={(e) => { const o = (e.currentTarget as HTMLDetailsElement).open; setAdv(o); try { localStorage.setItem(ADV_KEY, o ? "1" : "0"); } catch { /* not saved */ } }}>
      <summary>{t("set.advanced")}</summary>
      {inner}
    </details>
  );
  // a build without the switch (no pn_ai): the page still has the Claude key and what sits under Advanced
  if (st === null && !err) return <>{keyCard}{extra && advanced(extra)}</>;
  const set = (patch: Partial<AiSettings>) => run({ op: "set", patch });
  const name = (r: Route) => t(`winai.route.${r}`);
  const conn = new Set(st?.connected ?? []);
  const key = (provider: string, save: boolean) => {
    const p = save
      ? invoke<AiStatus>("pn_ai_key_set", { provider, key: paste[provider] ?? "" })
      : invoke<AiStatus>("pn_ai_key_clear", { provider });
    p.then((s) => { setSt(s); setErr(null); setPaste((x) => ({ ...x, [provider]: "" })); }, (e) => setErr(String(e)));
  };
  const ping = (route: Route) => {
    setNote("");
    invoke<{ answered: boolean; reason: string | null }>("pn_ai", { req: { op: "ping", route } }).then(
      (r) => { setNote(r.answered ? t("winai.checked.ok", { name: name(route) }) : t("winai.checked.down", { name: name(route), reason: t(`winai.reason.${r.reason ?? "other"}`) })); run({ op: "status" }); },
      (e) => setErr(String(e)),
    );
  };
  const signin = (kind: "code" | "codex") => invoke("pn_ai_signin", { kind }).then(() => setNote(t("winai.account.signinHelp")), (e) => setErr(String(e)));
  const s = st?.settings;
  return (
    <>
    <section className="card" aria-labelledby="h-ai" data-testid="ai-card">
      <h2 id="h-ai">
        {st && <span className={`dot dot-${st.health.level}`} role="img" aria-label={t(`winai.health.${st.health.level}`)} data-testid="ai-health" />}{" "}
        {t("winai.title")}
      </h2>
      <p className="muted">{t("winai.intro")}</p>
      {st === undefined && !err && <p className="muted">{t("winai.loading")}</p>}
      {err && <p className="error">{t("winai.error", { why: err })}</p>}
      {st && (
        <>
          <p data-testid="ai-health-text">{t(`winai.health.${st.health.level}`)}</p>
          {st.health.items.length > 0 && (
            <ul data-testid="ai-alerts">
              {st.health.items.map((i, n) => <li key={n} className={i.used ? "error" : "muted"}>{itemText(t, i, lang)}</li>)}
            </ul>
          )}
          <h3>{t("winai.ways")}</h3>
          {st.ways.map((w) => (
            <div key={w.route} className="way" data-testid={`ai-way-${w.route}`}>
              <p className="row"><strong>{name(w.route)}</strong> <span className="muted">{w.connected ? t("winai.connected") : t("winai.off")}</span>
                {w.connected && <button type="button" onClick={() => ping(w.route)}>{t("winai.check")}</button>}
              </p>
              {w.route === "api" && <p className="muted">{t("winai.key.claude")}</p>}
              {(w.route === "openai" || w.route === "gemini") && (
                w.has_key ? (
                  <p className="row"><span className="muted">{t("winai.key.saved")}</span> <button type="button" onClick={() => key(w.route, false)}>{t("winai.key.remove")}</button></p>
                ) : (
                  <p className="row">
                    <input type="password" autoComplete="off" aria-label={t("winai.key.paste", { name: name(w.route) })} placeholder={t("winai.key.paste", { name: name(w.route) })}
                      value={paste[w.route] ?? ""} onChange={(e) => setPaste((x) => ({ ...x, [w.route]: e.target.value }))} />
                    <button type="button" disabled={!(paste[w.route] ?? "").trim()} onClick={() => key(w.route, true)}>{t("winai.key.save")}</button>
                  </p>
                )
              )}
              {w.kind === "account" && (
                <p className="row">
                  <span className="muted">{!w.installed ? t("winai.account.missing") : w.signed_in ? t("winai.account.signedIn") : t("winai.account.signedOut")}</span>
                  {w.installed && !w.signed_in && <button type="button" onClick={() => signin(w.route as "code" | "codex")}>{t("winai.account.signin")}</button>}
                </p>
              )}
              {w.usage?.windows?.map((u) => <p key={u.name} className="muted">{t("winai.account.usage", { name: u.name.replace("_", " "), pct: u.used_percent })}</p>)}
              {w.kind === "local" && <p className="muted">{w.models?.length ? t("winai.local.models", { models: w.models.join(", ") }) : t("winai.local.none")}</p>}
            </div>
          ))}
          {note && <p aria-live="polite" data-testid="ai-note">{note}</p>}
        </>
      )}
    </section>
    {keyCard}
    {advanced(<>
      {st && (
        <section className="card" id="h-ai-advanced" aria-label={t("winai.jobs")} data-testid="ai-advanced">
          <h3>{t("winai.jobs")}</h3>
          {JOBS.map((j) => (
            <p className="row" key={j}>
              <label>
                {t(`winai.job.${j}`)}{" "}
                <select value={s![j]} onChange={(e) => set({ [j]: e.target.value } as Partial<AiSettings>)} data-testid={`ai-job-${j}`}>
                  {choicesFor(j).map((r) => <option key={r} value={r}>{conn.has(r) ? name(r) : t("winai.notConnected", { name: name(r) })}</option>)}
                </select>
              </label>
            </p>
          ))}
          <p className="muted">{t("winai.tipsNoLocal")}</p>
          <h3>{t("winai.switch")}</h3>
          <label className="row"><input type="checkbox" checked={s!.autoSwitch} onChange={(e) => set({ autoSwitch: e.target.checked })} data-testid="ai-auto" /> {t("winai.auto")}</label>
          <p className="muted">{t("winai.auto.help")}</p>
          <label className="row"><input type="checkbox" checked={s!.localFallback} onChange={(e) => set({ localFallback: e.target.checked })} /> {t("winai.localFallback")}</label>
          <label className="row"><input type="checkbox" checked={s!.geminiFallback} onChange={(e) => set({ geminiFallback: e.target.checked })} /> {t("winai.geminiFallback")}</label>
          {s!.autoSwitch && (
            <>
              <h4>{t("winai.chain")}</h4>
              <ol data-testid="ai-chain">
                {s!.chain.map((c, i) => (
                  <li key={c.route} className="row">
                    <label><input type="checkbox" checked={c.on} onChange={(e) => set({ chain: s!.chain.map((x, k) => (k === i ? { ...x, on: e.target.checked } : x)) })} /> {name(c.route)}</label>
                    <button type="button" disabled={i === 0} onClick={() => set({ chain: moved(s!.chain, i, -1) })}>{t("winai.up")}</button>
                    <button type="button" disabled={i === s!.chain.length - 1} onClick={() => set({ chain: moved(s!.chain, i, 1) })}>{t("winai.down")}</button>
                  </li>
                ))}
              </ol>
            </>
          )}
          <h3>{t("winai.models")}</h3>
          {(["openai", "gemini"] as const).map((p) => (
            <div key={p}>
              {JOBS.map((j) => {
                const sel = String(s![modelKey(p, j)]);
                const list = models[p] ?? [];
                return (
                  <p className="row" key={j}>
                    <label>
                      {t(`winai.models.${p}`)} - {t(`winai.job.${j}`)}{" "}
                      <select value={sel} onChange={(e) => set({ [modelKey(p, j)]: e.target.value } as Partial<AiSettings>)} data-testid={`ai-model-${p}-${j}`}>
                        {(list.some((m) => m.id === sel) ? list : [...list, { id: sel, label: sel, known: true }]).map((m) => (
                          <option key={m.id} value={m.id}>{m.known ? m.label : t("winai.models.unpriced", { label: m.label })}</option>
                        ))}
                      </select>
                    </label>
                  </p>
                );
              })}
            </div>
          ))}
          <button type="button" onClick={() => catalog(true)}>{t("winai.models.refresh")}</button>
        </section>
      )}
      {extra}
    </>)}
    </>
  );
}
