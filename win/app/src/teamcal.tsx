// G5: the team calendar (the Mac's TeamCalendarSync.swift and its Home parts), and H20 the phone calendar's Settings
// part (PhoneCalendarSync.swift's list). A person ticks, calendar by calendar,
// what their team lead sees (Settings > Google Calendar > Team); a Home line tells them once. A lead's Home has Whose
// calls (My calls, Team, All), the team's recent calls and the Team calendar, in memory only. The core decides and
// sends (livetips_m0.calendar_share through pn_server); the 5-minute sync runs in the shell.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useAccountChanges } from "./account";
import { optional } from "./optional";
import { usePageTimer } from "./pagetimer";
import type { T } from "./i18n";
import type { CalAccount } from "./calendar";
import { ColleagueCall, errorText, length, rowTitle, type Answer, type Detail, type TeamCall } from "./team";

const MOD = "livetips_m0.calendar_share";
type Settings = { ok: boolean; email: string; team: { on: boolean; ticked: string[]; notice_seen: boolean };
  phone: { on: boolean; ticked: string[] };
  calendars: { key: string; account: string; name: string; team: boolean; phone: boolean }[]; lead_org?: boolean } & Answer;
export type Shared = { org_id: string; owner_id: string; owner_name: string; title: string; start: string; end: string; attendees: number; link: string | null };
export type Filter = "mine" | "team" | "all";
const FILTER_KEY = "pn.teamcal.filter";

function step<R>(op: string, args: Record<string, unknown> = {}): Promise<R & Answer> {
  return invoke<R & Answer>("pn_server", { module: MOD, op, args });
}

const calendarsOf = (accounts: CalAccount[]) =>
  accounts.flatMap((a) => a.calendars.map((k) => ({ account: a.email, id: k.id, name: k.name, ...(a.provider ? { provider: a.provider } : {}) })));

/** Settings > Google Calendar > Team: the switch and one box per calendar (off until ticked). Hidden when signed out. */
export function TeamCalendarSettings({ t, accounts }: { t: T; accounts: CalAccount[] }) {
  const [s, setS] = useState<Settings | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const cals = calendarsOf(accounts);
  const account = useAccountChanges();
  const take = (a: Settings) => (a.ok ? setS(a) : a.signed_in === false ? setS(null) : setErr(errorText(t, a)));
  useEffect(() => {
    optional<Settings>("pn_server", { module: MOD, op: "settings", args: { calendars: cals } })
      .then((r) => r.available && take(r.value), () => {});
  }, [JSON.stringify(cals), account]);
  if (!s) return null;
  const set = (args: Record<string, unknown>) => step<Settings>("set", { ...args, calendars: cals }).then(take, (e) => setErr(String(e)));
  const tick = (key: string, on: boolean) => set({ ticked: on ? [...s.team.ticked, key] : s.team.ticked.filter((k) => k !== key) });
  const tickPhone = (key: string, on: boolean) =>
    set({ phone: { ticked: on ? [...s.phone.ticked, key] : s.phone.ticked.filter((k) => k !== key) } });
  return (
    <>
    <fieldset data-testid="teamcal-settings">
      <legend>{t("teamcal.section")}</legend>
      <label className="check">
        <input type="checkbox" checked={s.team.on} onChange={(e) => set({ on: e.target.checked })} />
        {t("teamcal.share")}
      </label>
      {s.calendars.length === 0 ? <p className="muted">{t("teamcal.noCalendarsWin")}</p> : s.calendars.map((k) => (
        <label key={k.key} className="check">
          <input type="checkbox" disabled={!s.team.on} checked={k.team} aria-label={t("teamcal.showOne", { calendar: k.name })}
            onChange={(e) => tick(k.key, e.target.checked)} />
          {t("teamcal.show")}: {k.name} <span className="muted">({k.account})</span>
        </label>
      ))}
      <p className="muted">{t("teamcal.footerWin")}</p>
      {err && <p className="error">{err}</p>}
    </fieldset>
    {/* H20 (PB-29 P1): the phone web app's calendar, owner only, off until turned on */}
    <fieldset data-testid="phonecal-settings">
      <legend>{t("phonecal.section")}</legend>
      <label className="check">
        <input type="checkbox" checked={s.phone.on} onChange={(e) => set({ phone: { on: e.target.checked } })} />
        {t("phonecal.share")}
      </label>
      {s.calendars.map((k) => (
        <label key={k.key} className="check">
          <input type="checkbox" disabled={!s.phone.on} checked={k.phone} aria-label={t("phonecal.showOne", { calendar: k.name })}
            onChange={(e) => tickPhone(k.key, e.target.checked)} />
          {t("phonecal.show")}: {k.name} <span className="muted">({k.account})</span>
        </label>
      ))}
      <p className="muted">{t("phonecal.footer")}</p>
    </fieldset>
    </>
  );
}

/** The Home line, once per account, for someone a team lead sees. Neither button shares anything. */
export function TeamCalendarLine({ t, goSettings }: { t: T; goSettings: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  useEffect(() => {
    optional<Settings>("pn_server", { module: MOD, op: "settings", args: { check_lead: true } })
      .then((r) => r.available && r.value.ok && setS(r.value), () => {});
  }, []);
  if (!s || !s.lead_org || s.team.notice_seen) return null;
  const seen = (then?: () => void) => step<Settings>("set", { notice: true }).then(() => { setS(null); then?.(); }, () => setS(null));
  return (
    <section className="card offer" role="status" aria-labelledby="h-teamcal" data-testid="teamcal-line">
      <h2 id="h-teamcal">{t("teamcal.home.title")}</h2>
      <p>{s.team.on ? t("teamcal.home.sub") : t("teamcal.home.subOffWin")}</p>
      <p>
        <button onClick={() => seen()}>{t("teamcal.home.ok")}</button>{" "}
        <button className="primary" onClick={() => seen(goSettings)}>{t("teamcal.home.settings")}</button>
      </p>
    </section>
  );
}

type Home = { lead: boolean; calls: (TeamCall & { org_id: string })[]; shared: Shared[]; failed: boolean; calls_failed: boolean; sharing?: string[]; me?: string };

export function storedFilter(): Filter {
  const v = typeof localStorage === "undefined" ? null : localStorage.getItem(FILTER_KEY);
  return v === "team" || v === "all" ? v : "mine";
}

/** "1 person" or "{n} people"; the line under an empty Team calendar (TeamCalendar.emptyNote). */
export const peopleKey = (n: number) => (n === 1 ? "teamcal.people.one" : "teamcal.people");
export function emptyNote(rows: number, loaded: boolean, failed: boolean): string | null {
  if (rows > 0) return null;
  if (failed) return "teamcal.home.failed";
  return loaded ? "teamcal.home.empty" : "teamcal.home.loading";
}

/** The lead's Home: loaded at once and every 5 minutes while Home shows, gone when the window closes. */
export function useTeamHome() {
  const [h, setH] = useState<Home | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilterState] = useState<Filter>(storedFilter);
  const load = () => {
    optional<Home & Answer>("pn_server", { module: MOD, op: "home", args: {} }).then((r) => {
      if (!r.available) return;
      if (r.value.ok) {
        setH((old) => (r.value.calls_failed && old ? { ...r.value, calls: old.calls } : r.value));
        setLoaded(true);
      } else if (r.value.signed_in === false) {
        setH(null);
      } else {
        setH((old) => (old ? { ...old, failed: true } : old));
      }
    }, () => {});
  };
  useEffect(load, []);
  usePageTimer(load, 5 * 60 * 1000);
  const lead = !!h?.lead;
  const setFilter = (f: Filter) => { setFilterState(f); try { localStorage.setItem(FILTER_KEY, f); } catch { /* private mode */ } };
  const f: Filter = lead ? filter : "mine";
  return { lead, filter: f, setFilter, home: h, loaded, showsMine: f !== "team", showsTeam: f !== "mine" };
}

export function WhoseCalls({ t, value, set }: { t: T; value: Filter; set: (f: Filter) => void }) {
  return (
    <label>{t("teamcal.filter")}{" "}
      <select value={value} onChange={(e) => set(e.target.value as Filter)} data-testid="teamcal-filter">
        <option value="mine">{t("teamcal.filter.mine")}</option>
        <option value="team">{t("teamcal.filter.team")}</option>
        <option value="all">{t("teamcal.filter.all")}</option>
      </select>
    </label>
  );
}

function when(iso: string | null, lang: string, today = false): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const loc = lang === "uk" ? "uk-UA" : "en-US";
  return today && d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString(loc, { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

/** The team's recent calls (Team tag) and the Team calendar on a lead's Home. */
export function HomeTeam({ t, lang, team }: { t: T; lang: string; team: ReturnType<typeof useTeamHome> }) {
  const [open, setOpen] = useState<{ d: Detail; org: string; author: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  if (!team.lead || !team.showsTeam || !team.home) return null;
  const h = team.home;
  const openCall = (org: string, id: string, author: string) =>
    invoke<{ call: Detail } & Answer>("pn_server", { module: "livetips_m0.team_calls", op: "call", args: { org, id, owner: author } })
      .then((a) => (a.ok ? setOpen({ d: a.call, org, author }) : setErr(errorText(t, a))), (e) => setErr(String(e)));
  if (open) return <ColleagueCall t={t} lang={lang} d={open.d} author={open.author} back={() => setOpen(null)}
    share={h.sharing?.includes(open.org) ? { org: open.org, me: h.me ?? "" } : undefined} lead={{ org: open.org }} />;
  const note = emptyNote(h.shared.length, team.loaded, h.failed);
  return (
    <>
      {h.calls.length > 0 && (
        <ul className="calls" data-testid="team-recent">
          {h.calls.map((c) => (
            <li key={c.org_id + "|" + c.id}>
              <button className="callrow" title={t("teamcal.row.help")} disabled={c.is_private} onClick={() => openCall(c.org_id, c.id, c.owner_name)}>
                <span className="ctitle">{rowTitle(t, c)}</span>
                <span className="muted">{[c.owner_name || t("team.someone"), c.project_name, c.duration_s > 0 ? length(c.duration_s) : ""].filter(Boolean).join(" · ")}</span>
                <span className="tag">{t("teamcal.tag.team")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {err && <p className="error">{err}</p>}
      <h2>{t("teamcal.home.section")}</h2>
      {note ? <p className="muted" data-testid="teamcal-note">{t(note)}</p> : (
        <ul className="plain" data-testid="teamcal-rows">
          {h.shared.slice(0, 8).map((r, i) => (
            <li key={i} className="row">
              <span className="muted">{when(r.start, lang, true)}</span>
              <span className="ctitle">{r.title || t("team.untitled")}</span>
              <span className="muted">{[r.owner_name || t("team.someone"), r.attendees > 0 ? t(peopleKey(r.attendees), { n: r.attendees }) : ""].filter(Boolean).join(" · ")}</span>
              {r.link && <button className="link" onClick={() => invoke("pn_open_call_link", { url: r.link })}>{t("teamcal.join")}</button>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
