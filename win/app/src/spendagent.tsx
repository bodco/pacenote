// F8 and the call agent (W16), inside W15's Spending and Call agent cards (w15settings.tsx): the monthly limit per AI
// provider with a key, this month's spend and its level (livetips_m0.ai_setup spending, the Mac's SpendingSettings),
// and the call agent's optional component, the Claude Agent SDK pinned with hashes (agent.rs, pn_agent_*).
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";
import { optional } from "./optional";
import { amount, type Settings } from "./settingsmodel";

export type Provider = "claude" | "openai" | "gemini";
export type SpendRow = { provider: Provider; spent: number; monthlyUSD: number; alertPercent: number; level: "ok" | "alert" | "capped" };
type BudgetPatch = { providerBudgets: Partial<Record<Provider, Partial<{ monthlyUSD: number; alertPercent: number }>>> };

const NAMES: Record<Provider, string> = { claude: "Claude", openai: "OpenAI", gemini: "Gemini" };

/** The line under a provider's limit: what was spent and where it stands. */
export function spendLine(t: T, r: SpendRow): string {
  const vars = { name: NAMES[r.provider], spent: r.spent.toFixed(2), cap: r.monthlyUSD.toFixed(0), pct: r.alertPercent.toFixed(0) };
  if (r.monthlyUSD <= 0) return t("winai.spend.noLimit", vars);
  return t(`winai.spend.${r.level}`, vars);
}

export function ProviderLimits({ t, s, save }: { t: T; s: Settings; save: (p: BudgetPatch) => unknown }) {
  const [rows, setRows] = useState<SpendRow[] | null>(null);
  useEffect(() => {
    optional<{ spending?: SpendRow[] }>("pn_ai", { req: { op: "status" } }).then((r) => setRows(r.available ? r.value.spending ?? [] : null), () => setRows(null));
  }, []);
  if (rows === null) return null;
  return (
    <div data-testid="spend-providers">
      <h3>{t("winai.spend.title")}</h3>
      <p className="muted">{t("winai.spend.hint")}</p>
      {rows.length === 0 && <p className="muted">{t("winai.spend.none")}</p>}
      {rows.map((r) => {
        const b = s.providerBudgets?.[r.provider] ?? { monthlyUSD: r.monthlyUSD, alertPercent: r.alertPercent };
        return (
          <div key={r.provider} data-testid={`spend-${r.provider}`}>
            <p className="row">
              <label>
                {t("winai.spend.limit", { name: NAMES[r.provider] })}{" "}
                <input type="number" step="1" min={0} max={5000} defaultValue={b.monthlyUSD}
                  onBlur={(e) => save({ providerBudgets: { [r.provider]: { monthlyUSD: amount(e.target.value, b.monthlyUSD, 0, 5000) } } })} />
              </label>{" "}
              <label>
                {t("winai.spend.alertAt")}{" "}
                <input type="number" step="5" min={1} max={100} defaultValue={b.alertPercent}
                  onBlur={(e) => save({ providerBudgets: { [r.provider]: { alertPercent: amount(e.target.value, b.alertPercent, 1, 100) } } })} />
              </label>
            </p>
            <p className={r.level === "ok" ? "muted" : "error"}>{spendLine(t, r)}</p>
          </div>
        );
      })}
    </div>
  );
}

type Component = { pinned: boolean; installed: boolean; version: string | null };

export function AgentComponent({ t }: { t: T }) {
  const [c, setC] = useState<Component | null>(null);
  const [busy, setBusy] = useState(false);
  const [line, setLine] = useState("");
  const load = () => optional<Component>("pn_agent_component").then((r) => setC(r.available ? r.value : null), () => setC(null));
  useEffect(() => {
    load();
    const offs = [
      listen<{ text: string }>("pn://agent-line", (e) => setLine(e.payload.text)),
      listen<{ ok: boolean; error: string | null }>("pn://agent-done", (e) => {
        setBusy(false);
        setLine(e.payload.ok ? "" : t("winai.agent.failed", { why: e.payload.error ?? "" }));
        load();
      }),
    ];
    return () => offs.forEach((p) => p.then((off) => off(), () => {}));
  }, []);
  if (!c || !c.pinned) return null;
  const run = (remove: boolean) => {
    setBusy(true);
    setLine(t(remove ? "winai.agent.removing" : "winai.agent.installing"));
    invoke("pn_agent_install", { remove }).catch((e) => { setBusy(false); setLine(String(e)); });
  };
  return (
    <div data-testid="agent-component">
      <p className="row">
        <span className="muted">{c.installed ? t("winai.agent.installed", { version: c.version ?? "" }) : t("winai.agent.missing")}</span>{" "}
        {!c.installed && <button type="button" disabled={busy} onClick={() => run(false)}>{t("winai.agent.install")}</button>}
        {c.installed && <button type="button" disabled={busy} onClick={() => run(true)}>{t("winai.agent.remove")}</button>}
      </p>
      <p className="muted">{t("winai.agent.needs")}</p>
      {line && <p aria-live="polite" className={busy ? "muted" : "error"}>{line}</p>}
    </div>
  );
}
