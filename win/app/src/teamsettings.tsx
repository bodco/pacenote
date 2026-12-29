// PB-455 (parity C13, PB-15 A19): Settings > Team, the Mac's TeamSettingsPane. An owner, an admin or a C-level person sets
// the level of the lead's view of call analysis (nothing, scores and criteria, plus evidence), the organization's default
// type of call and the type of every team; a team lead sets the type of their own teams only. The core decides and asks
// the server (livetips_m0.team_settings through pn_server). Nothing is kept on the PC. Evidence is sent only after the
// confirmation with its tick. The card is hidden for a member, a personal space, signed out and offline.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useAccountChanges } from "./account";
import type { T } from "./i18n";

const MOD = "livetips_m0.team_settings";
export const LEVELS = ["off", "scores", "evidence"] as const;
export type Level = (typeof LEVELS)[number];
export type Controls = { all_teams: boolean; led_teams: string[]; org_default: boolean; lead_view: boolean; any: boolean };
export type OrgRow = { id: string; name: string; controls: Controls };
export type PresetRow = { key: string; name: string; when: string };
export type TeamRow = { id: string; name: string; team_type: string | null };
export type View = { policy: Level; default_preset: string; evidence_since: string | null; epoch: number };
type Answer = { ok: boolean; error?: string; code?: number; problem?: string; offline?: boolean; signed_in?: boolean };
type Orgs = Answer & { orgs?: OrgRow[] };
type Viewed = Answer & { state?: View; teams?: TeamRow[]; controls?: Controls; presets?: PresetRow[] };
type Written = Answer & { state?: View };
type LeadSwitch = Answer & { shown?: boolean; on?: boolean };

function step<R>(op: string, args: Record<string, unknown> = {}): Promise<R> {
  return invoke<R>("pn_server", { module: MOD, op, args });
}

/** The Mac's `step(from:to:)` with the plan unknown here: the server's 403 `plan` answer says it in words. */
export function nextStep(current: Level, to: Level): "nothing" | "confirm" | "send" {
  if (to === current) return "nothing";
  return to === "evidence" ? "confirm" : "send";
}

/** The Mac's `toggled`: the switch turns the view on at scores, never at evidence. */
export function toggled(on: boolean, current: Level): Level {
  return !on ? "off" : current === "off" ? "scores" : current;
}

/** What the page says about a refused write: the core names the line, the page words it. */
export function problemText(t: T, a: Answer): string {
  if (a.offline) return t("team.err.network");
  if (a.problem === "team.err.plan") return t("team.err.plan");
  if (a.problem === "team.only_leads") return t("team.only_leads");
  return t("team.err.server", { text: a.code ? String(a.code) : a.error ?? "" });
}

/** PB-404: Settings > Team is in the menu exactly when its card has something to show: the server lists an organization
 *  whose call analysis standard or lead's view this person may set (an owner, admin, C-level person or team lead). */
export async function hasTeamSettings(): Promise<boolean> {
  try {
    const r = await step<Orgs>("orgs");
    return !!(r?.ok && r.orgs && r.orgs.length > 0);
  } catch {
    return false;
  }
}

export function TeamSettings({ t, lang }: { t: T; lang: string }) {
  const account = useAccountChanges();
  const [orgs, setOrgs] = useState<OrgRow[]>([]);
  const [org, setOrg] = useState("");
  const [v, setV] = useState<Viewed | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [ticked, setTicked] = useState(false);
  const [busy, setBusy] = useState(false);
  // PB-451 (the Mac's PB-330): the owner's switch; null where the person is not the owner or the server has no such key
  const [leadItems, setLeadItems] = useState<boolean | null>(null);

  useEffect(() => {
    let live = true;
    step<Orgs>("orgs").then((r) => {
      if (!live) return;
      const list = r?.ok && r.orgs ? r.orgs : [];
      setOrgs(list);
      setOrg((cur) => (list.some((o) => o.id === cur) ? cur : list[0]?.id ?? ""));
    }, () => live && setOrgs([]));
    return () => { live = false; };
  }, [account]);

  useEffect(() => {
    if (!org) { setV(null); return; }
    let live = true;
    setErr(null);
    step<Viewed>("view", { org, lang }).then((r) => {
      if (!live) return;
      if (r?.ok) setV(r); else { setV(null); if (r) setErr(problemText(t, r)); }
    }, (e) => live && setErr(String(e)));
    return () => { live = false; };
  }, [org, lang]);

  useEffect(() => {
    setLeadItems(null);
    if (!org) return;
    let live = true;
    step<LeadSwitch>("lead_items", { org }).then((r) => { if (live && r?.ok && r.shown) setLeadItems(r.on === true); }, () => {});
    return () => { live = false; };
  }, [org]);

  const row = orgs.find((o) => o.id === org) ?? orgs[0];
  if (!row) return null;
  const c = v?.controls ?? row.controls;
  const state = v?.state;

  const write = async (op: string, args: Record<string, unknown>, then: (r: Written) => void) => {
    setBusy(true);
    setErr(null);
    try {
      const r = await step<Written>(op, { org: row.id, ...args });
      if (r.ok) then(r); else setErr(problemText(t, r));
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };
  const setLevel = (level: Level, confirmed = false) =>
    write("set_level", { level, confirmed }, (r) => {
      setConfirm(false);
      setTicked(false);
      if (r.state) setV((o) => (o ? { ...o, state: r.state } : o));
    });
  const pick = (level: Level) => {
    if (!state) return;
    const s = nextStep(state.policy, level);
    if (s === "confirm") { setTicked(false); setConfirm(true); } else if (s === "send") void setLevel(level);
  };
  const setDefault = (preset: string) =>
    write("set_default", { preset }, (r) => r.state && setV((o) => (o ? { ...o, state: r.state } : o)));
  const setTeam = (team: string, preset: string) =>
    write("set_team", { team, preset: preset || null }, () =>
      setV((o) => (o ? { ...o, teams: (o.teams ?? []).map((x) => (x.id === team ? { ...x, team_type: preset || null } : x)) } : o)));

  const setLead = (on: boolean) => write("set_lead_items", { on }, (r: LeadSwitch) => setLeadItems(r.on === true));

  const presets = v?.presets ?? [];
  const defaultName = presets.find((p) => p.key === state?.default_preset)?.name ?? state?.default_preset ?? "";
  const levelWord = (l: Level) => t(`team.lead_view.${l}`);

  return (
    <section className="card" aria-labelledby="h-team-settings" data-testid="team-settings">
      <h2 id="h-team-settings">{t("team.title")}</h2>
      {orgs.length > 1 && (
        <label>
          {t("team.org")}{" "}
          <select value={row.id} onChange={(e) => setOrg(e.target.value)} aria-label={t("team.org")}>
            {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
      )}
      {c.lead_view && state && (
        <fieldset data-testid="team-lead-view">
          <legend>{t("team.lead_view")}</legend>
          <label className="check">
            <input type="checkbox" role="switch" disabled={busy} checked={state.policy !== "off"} aria-label={t("team.lead_view")}
              onChange={(e) => pick(toggled(e.target.checked, state.policy))} />
            {levelWord(state.policy)}
          </label>
          {LEVELS.map((l) => (
            <label key={l} className="check">
              <input type="radio" name="team-lead-level" disabled={busy} checked={state.policy === l} onChange={() => pick(l)} />
              {levelWord(l)}
            </label>
          ))}
          <p className="muted">{t("team.lead_view_note")}</p>
        </fieldset>
      )}
      {c.org_default && state && presets.length > 0 && (
        <label data-testid="team-org-default">
          {t("team.org_default")}{" "}
          <select value={state.default_preset} disabled={busy} onChange={(e) => void setDefault(e.target.value)} aria-label={t("team.org_default")}>
            {presets.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
          </select>
          <span className="muted"> {presets.find((p) => p.key === state.default_preset)?.when}</span>
        </label>
      )}
      {(c.all_teams || c.led_teams.length > 0) && (v?.teams ?? []).length > 0 && (
        <div data-testid="team-types">
          <p className="muted">{t("team.type_hint")}</p>
          {(v?.teams ?? []).map((tm) => (
            <label key={tm.id}>
              {tm.name}{" "}
              <select value={tm.team_type ?? ""} disabled={busy} aria-label={`${t("team.type")}: ${tm.name}`}
                onChange={(e) => void setTeam(tm.id, e.target.value)}>
                <option value="">{t("team.type.follow", { preset: defaultName })}</option>
                {presets.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            </label>
          ))}
        </div>
      )}
      {leadItems !== null && (
        <fieldset data-testid="team-lead-items">
          <legend>{t("lead.policy.head")}</legend>
          <label className="check">
            <input type="checkbox" role="switch" disabled={busy} checked={leadItems} aria-label={t("lead.policy")} onChange={(e) => void setLead(e.target.checked)} />
            {t("lead.policy")}
          </label>
          <p className="muted">{t("lead.policy.sub")}</p>
        </fieldset>
      )}
      <p className="muted">{t("team.privacy_note")}</p>
      {err && <p className="error" role="alert" data-testid="team-error">{err}</p>}
      {confirm && (
        <div role="dialog" aria-modal="true" aria-labelledby="h-team-evidence" data-testid="team-evidence-confirm">
          <h3 id="h-team-evidence">{t("team.evidence_confirm.title")}</h3>
          <p>{t("team.evidence_confirm.body")}</p>
          <label className="check">
            <input type="checkbox" checked={ticked} onChange={(e) => setTicked(e.target.checked)} />
            {t("team.evidence_confirm.check")}
          </label>
          <p>
            <button onClick={() => { setConfirm(false); setTicked(false); }}>{t("common.cancel")}</button>{" "}
            <button className="primary" disabled={!ticked || busy} onClick={() => void setLevel("evidence", true)}>
              {t("team.evidence_confirm.ok")}
            </button>
          </p>
        </div>
      )}
    </section>
  );
}
