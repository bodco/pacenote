// W15 (parity H3, B9, B13, H9, H13): the Settings cards past slice 1, over the shared settings (settingsmodel.ts).
import { useEffect, useState, type ReactNode } from "react";
import type { T } from "./i18n";
import { useAccountChanges } from "./account";
import { optional } from "./optional";
import { action } from "./screenview";
import { aliases, amount, AGENT_MODELS, FREQUENCIES, type Settings, type SettingsView } from "./settingsmodel";
import "./w15.css";
import { AgentComponent, ProviderLimits } from "./spendagent";

type Patch = Partial<Omit<Settings, "budget" | "callAgent" | "providerBudgets">> & {
  budget?: Partial<Settings["budget"]>;
  providerBudgets?: Partial<Record<"claude" | "openai" | "gemini", Partial<{ monthlyUSD: number; alertPercent: number }>>>;
  callAgent?: Partial<Settings["callAgent"]>;
};

export function useSettings() {
  const [view, setView] = useState<SettingsView | null>(null);
  const [available, setAvailable] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    optional<SettingsView>("pn_settings_get").then((r) => (r.available ? setView(r.value) : setAvailable(false)), (e) => setError(String(e)));
  }, []);
  const save = (patch: Patch) =>
    optional<SettingsView & { rejected?: string[] }>("pn_settings_set", { patch }).then(
      (r) => {
        if (!r.available) return setAvailable(false);
        setView({ settings: r.value.settings, startAtLogin: r.value.startAtLogin });
        setError(r.value.rejected?.length ? r.value.rejected.join(", ") : null);
      },
      (e) => setError(String(e)),
    );
  return { view, available, error, save };
}

/** The look of the window: the saved mode, or the system's. */
/** H13: the styles Settings offers (the Mac's PNStyle.pickable, Daybook last, PB-449); Classic stays readable, not offered. */
export const STYLES = ["roadbook", "broadsheet", "volya", "daybook"] as const;

/** PB-449: the line's own default style (app/variants > defaultStyle through the overview: Daybook for Dev). */
let lineStyle = "broadsheet";
export function setLineStyle(style: string | undefined) {
  lineStyle = (STYLES as readonly string[]).includes(style ?? "") ? style! : "broadsheet";
}
export function lineDefaultStyle(): string {
  return lineStyle;
}

/** W15 (H13): the style (data-style) and the mode (data-theme) of tokens.css, as the Mac's tips page sets them: Classic
 * is the :root (no attribute); the other styles have a block per mode, so the mode is explicit, "system" following
 * Windows. An unknown style is the line's default. */
export function applyAppearance(mode: string | undefined, style: string | undefined = currentStyle()) {
  const root = globalThis.document?.documentElement;
  if (!root) return;
  const st = style === "classic" || (STYLES as readonly string[]).includes(style ?? "") ? style! : lineStyle;
  if (st === "classic") delete root.dataset.style;
  else root.dataset.style = st;
  root.dataset.mode = mode === "light" || mode === "dark" ? mode : "system";
  if (mode === "light" || mode === "dark") root.dataset.theme = mode;
  else if (st === "classic") delete root.dataset.theme;
  else root.dataset.theme = globalThis.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function currentStyle(): string {
  return globalThis.document?.documentElement.dataset.style ?? "classic";
}

/** "As Windows" follows a change of the Windows mode while the window is open. */
export function followSystemMode() {
  globalThis.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
    const root = globalThis.document?.documentElement;
    if (root?.dataset.mode === "system") applyAppearance("system", currentStyle());
  });
}

function Card({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className="card" aria-labelledby={id} data-search={title.toLowerCase()}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

function Check({ label, on, set, hint }: { label: string; on: boolean; set: (v: boolean) => void; hint?: string }) {
  return (
    <p>
      <label><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} /> {label}</label>
      {hint && <><br /><span className="muted">{hint}</span></>}
    </p>
  );
}

/** W15 (C4, PB-93): Rate tips on some calls (shareQuality in settings.json, on by default): with Help improve Pacenote
 *  the quality judge scores a call's tips after it. Turning it off stops a running judge at once (the shell). */
function RateTips({ t, analytics }: { t: T; analytics: boolean }) {
  const { view, save } = useSettings();
  if (!view) return null;
  const on = view.settings.shareQuality !== false;
  return (
    <>
      <Check label={t("quality.toggle")} hint={t("w15.quality.sub")} on={on} set={(v) => save({ shareQuality: v })} />
      {on && !analytics && <p className="muted" data-testid="rate-needs-analytics">{t("w15.quality.needsAnalytics")}</p>}
    </>
  );
}

/** W15 (G7): Settings > Privacy > Help improve Pacenote (the Mac's switch, on by default, D15) over the core's
 *  analytics consent, and Show what is sent. */
export function PrivacyCard({ t }: { t: T }) {
  const [on, setOn] = useState<boolean | null>(null);
  const [shown, setShown] = useState<number | null>(null);
  // G7 (D45, AnalyticsOrgLine): organizations whose signed policy shares usage for work there, whatever the switch says
  const [orgs, setOrgs] = useState<string[]>([]);
  const account = useAccountChanges();
  useEffect(() => {
    optional<{ ok: boolean; on: boolean }>("pn_analytics", { op: "consent" }).then((r) => r.available && r.value.ok && setOn(r.value.on), () => {});
  }, []);
  useEffect(() => {
    optional<{ ok: boolean; rights?: { analytics_orgs?: string[] } }>("pn_account", { req: { op: "rights" } })
      .then((r) => r.available && r.value.ok && setOrgs(r.value.rights?.analytics_orgs ?? []), () => {});
  }, [account]);
  if (on === null) return null;
  const set = (v: boolean) => optional<{ ok: boolean; on: boolean }>("pn_analytics", { op: "consent", on: v }).then((r) => r.available && r.value.ok && setOn(r.value.on), () => {});
  const preview = () => (action("show_what_is_sent", "settings"), optional<{ ok: boolean; batches: number }>("pn_analytics", { op: "preview" }).then((r) => r.available && r.value.ok && setShown(r.value.batches), () => {}));
  return (
    <Card id="h-privacy" title={t("usage.privacy")}>
      <Check label={t("telemetry.toggle")} hint={t("telemetry.toggle.sub")} on={on} set={set} />
      {orgs.map((name) => <p key={name} className="muted" data-testid="telemetry-org">{t("telemetry.orgOn", { org: name })}</p>)}
      <RateTips t={t} analytics={on} />
      <p>
        <button type="button" onClick={preview} title={t("w15.telemetry.previewHelp")}>{t("telemetry.preview")}</button>
        {shown !== null && <span className="muted" data-testid="telemetry-shown"> {t("w15.telemetry.shown", { n: shown })}</span>}
      </p>
    </Card>
  );
}

/** PB-354 (rules/asr.yaml > load_mode): Settings > Load mode, Automatic / Full / Light, kept in
 *  `<data>\asr_model.json` > load_mode by the shell (`pn_power` with `load`). The recorder applies it at the start of a
 *  call; Windows keeps its one speech model in Light too (owner rule W3). */
export const LOAD_MODES = ["auto", "full", "light"] as const;

export function LoadModeCard({ t }: { t: T }) {
  const [mode, setMode] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    optional<{ loadMode?: string | null }>("pn_power").then((r) => r.available && setMode(r.value?.loadMode ?? null), () => {});
  }, []);
  if (!mode) return null;
  const set = (m: string) =>
    optional<{ loadMode?: string | null }>("pn_power", { load: m }).then(
      (r) => { if (r.available && r.value?.loadMode) { setMode(r.value.loadMode); setErr(null); } },
      (e) => setErr(String(e)),
    );
  return (
    <Card id="h-load" title={t("w15.load.title")}>
      <p>
        <label>
          {t("w15.load.choice")}{" "}
          <select value={mode} onChange={(e) => set(e.target.value)}>
            {LOAD_MODES.map((m) => <option key={m} value={m}>{t(`w15.load.${m}`)}</option>)}
          </select>
        </label>
      </p>
      <p className="muted">{t("w15.load.hint")}</p>
      {err && <p className="bad" role="alert">{t("w15.settings.notSaved", { what: err })}</p>}
    </Card>
  );
}

/** The settings the cards of several pages share: one read, one save (a card that saved leaves no stale copy in another). */
export type SettingsStore = ReturnType<typeof useSettings>;

/** The line over a page's cards when the settings did not load or a save was refused (PB-404: once, not per card). */
export function SettingsNotice({ t, st }: { t: T; st: SettingsStore }) {
  if (!st.available) return null;
  return (
    <>
      {st.error && <p className="bad" role="alert">{t("w15.settings.notSaved", { what: st.error })}</p>}
      {!st.view && !st.error && <p className="muted">{t("w15.settings.loading")}</p>}
    </>
  );
}

// PB-404: the cards of the old W15SettingsCards, one component each, so a page of Settings can place them.
export function TipsCard({ t, st }: { t: T; st: SettingsStore }) {
  const s = st.view?.settings;
  if (!st.available || !s) return null;
  const { save } = st;
  return (
      <Card id="h-tips" title={t("w15.tips.title")}>
        <p>
          <label>
            {t("w15.tips.frequency")}{" "}
            <select value={s.tipFrequency} onChange={(e) => save({ tipFrequency: e.target.value as Settings["tipFrequency"] })}>
              {FREQUENCIES.map((f) => <option key={f} value={f}>{t(`w15.tips.freq.${f}`)}</option>)}
            </select>
          </label>
        </p>
        <p>
          <label>
            {t("set.tipsMode")}{" "}
            <select value={s.tipsWindowMode} onChange={(e) => save({ tipsWindowMode: e.target.value as Settings["tipsWindowMode"] })}>
              <option value="window">{t("set.tipsMode.window")}</option>
              <option value="card">{t("set.tipsMode.card")}</option>
            </select>
          </label>
          <br /><span className="muted">{t("set.tipsMode.help")}</span>
        </p>
        <Check label={t("w15.tips.agreement")} hint={t("w15.tips.agreementHint")} on={s.agreementCheck} set={(v) => save({ agreementCheck: v })} />
        <Check label={t("w15.tips.hedge")} on={s.hedgeEnabled} set={(v) => save({ hedgeEnabled: v })} />
        <Check label={t("w15.tips.answerAny")} on={s.answerAny} set={(v) => save({ answerAny: v })} />
        <Check label={t("w15.tips.web")} on={s.threadWeb} set={(v) => save({ threadWeb: v })} />
        <Check label={t("w15.tips.stealth")} hint={t("w15.tips.stealthHint")} on={s.stealthDefault} set={(v) => save({ stealthDefault: v })} />
        <Check label={t("w15.tips.speakers")} on={s.speakersEnabled} set={(v) => save({ speakersEnabled: v })} />
      </Card>
  );
}

export function NamesCard({ t, st }: { t: T; st: SettingsStore }) {
  const [names, setNames] = useState<string | null>(null);
  const s = st.view?.settings;
  if (!st.available || !s) return null;
  const { save } = st;
  return (
      <Card id="h-names" title={t("w15.names.title")}>
        <label>
          {t("w15.names.label")}
          <input
            value={names ?? s.nameAliases.join(", ")}
            onChange={(e) => setNames(e.target.value)}
            onBlur={() => { if (names !== null) save({ nameAliases: aliases(names) }); setNames(null); }}
            placeholder="Mike, Mikey"
          />
        </label>
        <p className="muted">{t("w15.names.hint")}</p>
      </Card>
  );
}

export function AgentCard({ t, st }: { t: T; st: SettingsStore }) {
  const s = st.view?.settings;
  if (!st.available || !s) return null;
  const { save } = st;
  return (
      <Card id="h-agent" title={t("w15.agent.title")}>
        <p className="muted">{t("w15.agent.hint")}</p>
        <Check label={t("w15.agent.on")} on={s.callAgent.enabled} set={(v) => save({ callAgent: { enabled: v } })} />
        <AgentComponent t={t} />
        {s.callAgent.enabled && (
          <>
            <p>
              <label>
                {t("w15.agent.model")}{" "}
                <select value={s.callAgent.model} onChange={(e) => save({ callAgent: { model: e.target.value } })}>
                  {AGENT_MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
              </label>
            </p>
            <p>
              <label>
                {t("w15.agent.max")}{" "}
                <input type="number" step="0.05" min={0.05} max={20} defaultValue={s.callAgent.maxUSDPerCall}
                  onBlur={(e) => save({ callAgent: { maxUSDPerCall: amount(e.target.value, s.callAgent.maxUSDPerCall, 0.05, 20) } })} />
              </label>
            </p>
            <Check label={t("w15.agent.proactive")} on={s.callAgent.proactive} set={(v) => save({ callAgent: { proactive: v } })} />
          </>
        )}
      </Card>
  );
}

export function SpendCard({ t, st }: { t: T; st: SettingsStore }) {
  const s = st.view?.settings;
  if (!st.available || !s) return null;
  const { save } = st;
  return (
      <Card id="h-spend" title={t("w15.spend.title")}>
        {(["callSoftUSD", "callHardUSD", "monthlyHardUSD"] as const).map((k) => (
          <p key={k}>
            <label>
              {t(`w15.spend.${k}`)}{" "}
              <input type="number" step="0.5" defaultValue={s.budget[k]}
                onBlur={(e) => save({ budget: { [k]: amount(e.target.value, s.budget[k], k === "monthlyHardUSD" ? 1 : 0.1, k === "monthlyHardUSD" ? 5000 : 200) } })} />
            </label>
          </p>
        ))}
        <ProviderLimits t={t} s={s} save={save} />
      </Card>
  );
}

export function GeneralCard({ t, st, onAppearance }: { t: T; st: SettingsStore; onAppearance?: (mode: string) => void }) {
  const view = st.view;
  if (!st.available || !view) return null;
  const s = view.settings;
  const { save } = st;
  return (
      <Card id="h-general" title={t("w15.general.title")}>
        <Check label={t("w15.general.login")} hint={t("w15.general.loginHint")} on={view.startAtLogin} set={(v) => save({ startAtLogin: v })} />
        <p>
          <label>
            {t("w15.general.appearance")}{" "}
            <select value={s.appearance} onChange={(e) => { save({ appearance: e.target.value as Settings["appearance"] }); applyAppearance(e.target.value, s.appearanceStyle); onAppearance?.(e.target.value); }}>
              {(["system", "light", "dark"] as const).map((m) => <option key={m} value={m}>{t(`w15.general.look.${m}`)}</option>)}
            </select>
          </label>
        </p>
        <p>
          <label>
            {t("set.appearance.style")}{" "}
            <select value={s.appearanceStyle} onChange={(e) => { save({ appearanceStyle: e.target.value as Settings["appearanceStyle"] }); applyAppearance(s.appearance, e.target.value); }}>
              {s.appearanceStyle === "classic" && <option value="classic">{t("set.appearance.classic")}</option>}
              {STYLES.map((st) => <option key={st} value={st}>{t(`set.appearance.${st}`)}{st === lineDefaultStyle() ? ` (${t("set.appearance.default")})` : ""}</option>)}
            </select>
          </label>
        </p>
        <p className="muted">{t(`set.appearance.${s.appearanceStyle}Desc`)} {t("set.appearance.hint")}</p>
      </Card>
  );
}
