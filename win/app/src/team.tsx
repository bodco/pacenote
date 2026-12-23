// E7: the Team tab for a lead (the Mac's TeamTab.swift): the calls of the people a team lead or C-level sees, an
// overview of numbers, a search and a colleague's call, read only. Everything comes from the core
// (livetips_m0.team_calls through pn_server); nothing of the team's calls is kept on the PC. The words are the Mac's
// `team.*` and `views.*` keys (shared.json). C13: the analysis chip, the colleague's Analysis and Average score by
// person (teamanalysis.tsx), at the organization's lead-view level.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useAccountChanges } from "./account";
import { optional } from "./optional";
import { screenView } from "./screenview";
import type { T } from "./i18n";
import { AveragesCard, ColleagueAnalysis, chipText, type Averages, type Level, type RowAnalysis, type Shown } from "./teamanalysis";

const MOD = "livetips_m0.team_calls";
const OPEN = "livetips_m0.remote_open";
export type Org = { id: string; name: string; allow_local_only: boolean; analysis_level?: Level | null };
export type TeamCall = {
  id: string; owner_id: string; owner_name: string; project_name: string; title: string | null; start: string | null;
  duration_s: number; is_private: boolean; has_summary: boolean; has_sheet: boolean; has_recording: boolean; series_key: string;
  project_id?: string;
  call_analysis?: RowAnalysis | null;
};
type Person = { id: string; name: string; email: string };
type Numbers = { calls: number; private_calls: number; hours: number; sheet_share: number | null; tips_shown: number;
  useful_share: number | null; ask_now: number; talk_median: number | null; topics_hit: number; topics_total: number;
  decisions: number; tasks_open: number; tasks_closed: number; risks: number; recorded: number };
type Overview = { people: { id: string; name: string; n: Numbers }[]; team: Numbers; weeks: { week: string; n: Numbers }[] };
type Line = { id: string; text: string; who: string; status: string; due: string };
export type Detail = { id: string; title: string | null; is_private: boolean; start: string | null; duration_s: number; summary: string;
  decisions: Line[]; tasks: Line[]; risks: Line[]; recording: string | null; transcript: string | null };
type Hit = { call: TeamCall; field: string; section: string; snippet: string };
export type Answer = { ok: boolean; error?: string; code?: number; offline?: boolean; signed_in?: boolean; key?: string };
export type Period = "days7" | "days30" | "days90" | "quarter";

export function step<R>(op: string, args: Record<string, unknown> = {}): Promise<R & Answer> {
  return invoke<R & Answer>("pn_server", { module: MOD, op, args });
}

/** The orgs whose team the person sees; [] when signed out, offline or in a build without the command. */
export async function teamOrgs(): Promise<Org[]> {
  try {
    const r = await optional<{ ok: boolean; orgs?: Org[] }>("pn_server", { module: MOD, op: "orgs", args: {} });
    return r.available && r.value.ok ? r.value.orgs ?? [] : [];
  } catch {
    return [];
  }
}

export function errorText(t: T, a: Answer): string {
  if (a.offline) return t("team.err.network");
  if (a.code === 402 || a.code === 403) return t("team.err.plan");
  if (a.code === 429) return t("team.err.slow");
  return t("team.err.server", { text: a.error ?? "" });
}

/** 0.42 -> "42%"; null -> "-" (TeamCalls.percent). */
export function percent(v: number | null | undefined): string {
  return v == null ? "-" : `${Math.round(v * 100)}%`;
}

/** 1800 -> "30 min", 5400 -> "1 h 30 min" (TeamCalls.length). */
export function length(s: number): string {
  const m = Math.floor(s / 60), h = Math.floor(m / 60), r = m % 60;
  return h === 0 ? `${r} min` : r === 0 ? `${h} h` : `${h} h ${r} min`;
}

export function rowTitle(t: T, c: TeamCall): string {
  if (c.is_private && !c.title) return t("team.private");
  return c.title || t("team.untitled");
}

function day(iso: string | null, lang: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function TeamScreen({ t, lang, orgs }: { t: T; lang: string; orgs: Org[] }) {
  const [org, setOrg] = useState(orgs[0]?.id ?? "");
  const [mode, setMode] = useState<"calls" | "overview">("calls");
  const [period, setPeriod] = useState<Period>("days30");
  const [person, setPerson] = useState("");
  const [people, setPeople] = useState<Person[]>([]);
  const [calls, setCalls] = useState<TeamCall[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [ov, setOv] = useState<Overview | null>(null);
  const [avg, setAvg] = useState<Averages | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [open, setOpen] = useState<Detail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const filter = { period, person };
  const level = orgs.find((o) => o.id === org)?.analysis_level ?? null;
  const guard = async <R,>(p: Promise<R & Answer>): Promise<(R & Answer) | null> => {
    setBusy(true);
    setErr(null);
    try {
      const a = await p;
      if (!a.ok) { setErr(errorText(t, a)); return null; }
      return a;
    } catch (e) {
      setErr(String(e));
      return null;
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (!org) return;
    guard(step<{ people: Person[] }>("people", { org })).then((a) => setPeople(a?.people ?? []));
  }, [org]);
  useEffect(() => {
    if (!org) return;
    setHits(null);
    if (mode === "calls") {
      guard(step<{ items: TeamCall[]; next: string | null }>("calls", { org, filter })).then((a) => { setCalls(a?.items ?? []); setNext(a?.next ?? null); });
    } else {
      guard(step<Overview & { averages?: Averages | null }>("overview", { org, filter, ...(level ? { level } : {}) })).then((a) => {
        setOv(a ? { people: a.people, team: a.team, weeks: a.weeks } : null);
        setAvg(a?.averages ?? null);
      });
    }
  }, [org, mode, period, person]);
  const more = () => guard(step<{ items: TeamCall[]; next: string | null }>("calls", { org, filter, cursor: next }))
    .then((a) => { if (a) { setCalls((c) => [...c, ...a.items]); setNext(a.next); } });
  const search = () => {
    if (q.trim().length < 2) return;
    guard(step<{ hits: Hit[] }>("search", { org, q, filter })).then((a) => setHits(a?.hits ?? []));
  };
  const [openProject, setOpenProject] = useState("");
  const openCall = (id: string, project = "") => guard(step<{ call: Detail }>("call", { org, id })).then((a) => { if (a) { setOpenProject(project); setOpen(a.call); } });
  // G8: a page left open when the app stopped leaves no colleague's file on this PC
  useEffect(() => { void invoke("pn_server", { module: OPEN, op: "sweep", args: {} }).catch(() => {}); }, []);

  const analysis = (d: Detail) => (): Promise<Shown | null> =>
    step<{ analysis: Shown | null }>("analysis", { org, id: d.id, level, private: d.is_private, lang }).then((a) => (a.ok ? a.analysis : null));
  // G7: the Team tab's parts as the Mac names them (team_calls, team_overview, team_search, team_call_page)
  const part = open ? "teamcall" : mode === "overview" ? "teamoverview" : hits ? "teamsearch" : "teamcalls";
  useEffect(() => { screenView(part); }, [part]);
  if (open) return <ColleagueCall t={t} lang={lang} d={open} project={openProject} back={() => setOpen(null)} analysis={level && !open.is_private ? analysis(open) : undefined} />;
  const lead = orgs.find((o) => o.id === org);
  return (
    <section className="card" aria-labelledby="h-team">
      <h2 id="h-team">{t("team.tab")}</h2>
      <div className="row">
        {orgs.length > 1 && (
          <label>{t("team.org")}{" "}
            <select value={org} onChange={(e) => setOrg(e.target.value)}>{orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
          </label>
        )}
        <label>{t("team.mode")}{" "}
          <select value={mode} onChange={(e) => setMode(e.target.value as "calls" | "overview")}>
            <option value="calls">{t("team.mode.calls")}</option>
            <option value="overview">{t("team.mode.overview")}</option>
          </select>
        </label>
        <label>{t("team.f.period")}{" "}
          <select value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            <option value="days7">{t("team.p.7")}</option>
            <option value="days30">{t("team.p.30")}</option>
            <option value="days90">{t("team.p.90")}</option>
            <option value="quarter">{t("team.p.quarter")}</option>
          </select>
        </label>
        <label>{t("team.f.person")}{" "}
          <select value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">{t("team.f.everyone")}</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name || p.email}</option>)}
          </select>
        </label>
      </div>
      {lead && <p className="muted">{t("team.note.lead")}</p>}
      {err && <p className="error" role="alert">{err}</p>}
      {mode === "calls" && (
        <>
          <form className="row" onSubmit={(e) => { e.preventDefault(); search(); }}>
            <input aria-label={t("team.search")} placeholder={t("team.search.prompt")} value={q} onChange={(e) => setQ(e.target.value)} />
            <button type="submit" disabled={busy}>{t("team.search")}</button>
          </form>
          {hits ? (
            hits.length === 0 ? <p className="muted">{t("team.search.none")}</p> : (
              <ul className="plain" data-testid="team-hits">
                {hits.map((h) => (
                  <li key={h.call.id}>
                    <button className="link" onClick={() => openCall(h.call.id, h.call.project_id ?? "")}>{rowTitle(t, h.call)}</button>{" "}
                    <span className="muted">{t(`team.field.${h.field}`)} {h.snippet}</span>
                  </li>
                ))}
              </ul>
            )
          ) : calls.length === 0 && !busy ? <p className="muted">{t("team.empty")}</p> : (
            <ul className="plain" data-testid="team-calls">
              {calls.map((c) => (
                <li key={c.id} className="row">
                  {c.is_private ? <span title={t("team.private.help")}>{rowTitle(t, c)}</span>
                    : <button className="link" onClick={() => openCall(c.id, c.project_id ?? "")}>{rowTitle(t, c)}</button>}
                  <span className="muted">{c.owner_name || t("team.someone")} · {day(c.start, lang)} · {length(c.duration_s)}</span>
                  {chipText(t, c.call_analysis, level, c.is_private) && <span className="chip" data-testid="team-chip">{chipText(t, c.call_analysis, level, c.is_private)}</span>}
                </li>
              ))}
            </ul>
          )}
          {next && !hits && <button disabled={busy} onClick={more}>{t("team.more")}</button>}
        </>
      )}
      {mode === "overview" && ov && (
        <>
          <p>{t("team.overview.line", { calls: ov.team.calls, private: ov.team.private_calls, hours: ov.team.hours, sheet: percent(ov.team.sheet_share),
            useful: percent(ov.team.useful_share), decisions: ov.team.decisions, open: ov.team.tasks_open, risks: ov.team.risks })}</p>
          <table data-testid="team-overview">
            <thead><tr><th>{t("team.col.person")}</th><th>{t("team.col.calls")}</th><th>{t("team.col.hours")}</th><th>{t("team.col.sheet")}</th>
              <th>{t("team.col.tips")}</th><th>{t("team.col.talk")}</th><th>{t("team.col.tasks")}</th></tr></thead>
            <tbody>
              {ov.people.map((p) => (
                <tr key={p.id}><td>{p.name}</td><td>{p.n.calls} ({p.n.private_calls})</td><td>{p.n.hours}</td><td>{percent(p.n.sheet_share)}</td>
                  <td>{p.n.tips_shown} / {percent(p.n.useful_share)} / {p.n.ask_now}</td><td>{percent(p.n.talk_median)}</td>
                  <td>{p.n.tasks_open} / {p.n.tasks_closed}</td></tr>
              ))}
            </tbody>
          </table>
          <p className="muted">{t("team.overview.note")}</p>
          <AveragesCard t={t} a={level ? avg : null} />
        </>
      )}
    </section>
  );
}

type ServerFile = { id: string; kind: string; name: string; rel: string; media: boolean };

function session(): string {
  const c = globalThis.crypto as Crypto | undefined;
  return c?.randomUUID ? c.randomUUID() : `s-${Date.now()}-${Math.floor(Math.random() * 1e9)}`;
}

/** G8 and A20a (the Mac's RemoteOpen in TeamTab): the call's files on the Pacenote server. Listing writes no "who viewed"
 *  row; opening one downloads it into `<data>\workspace\.open` for this page only (the owner sees it in "Who viewed
 *  my calls"), and closing the page removes it. A recording plays here, never in another app. */
export function ServerFiles({ t, project, call }: { t: T; project: string; call: string }) {
  const [sid] = useState(session);
  const [files, setFiles] = useState<ServerFile[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [opened, setOpened] = useState<Record<string, string>>({});
  const [play, setPlay] = useState<{ url: string; video: boolean } | null>(null);
  const run = <R,>(op: string, args: Record<string, unknown>) => invoke<R & Answer>("pn_server", { module: OPEN, op, args });
  useEffect(() => {
    if (!project) return;
    let live = true;
    run<{ files?: ServerFile[]; down?: boolean }>("list", { project, call }).then((a) => {
      if (!live) return;
      if (a.down || a.offline) { setFiles([]); setNote(t("storage.serverDown")); return; }
      if (a.ok) setFiles(a.files ?? []);
    }, () => {});
    return () => { live = false; void run("close", { session: sid }).catch(() => {}); };
  }, [project, call]);
  const show = (f: ServerFile, path: string) => {
    if (f.media) invoke<{ url: string }>("pn_play_opened", { path }).then((r) => setPlay({ url: r.url, video: !/\.(m4a|mp3|wav|aac|ogg)$/i.test(f.name) }), (e) => setNote(String(e)));
    else invoke("pn_open_opened", { path }).catch((e) => setNote(String(e)));
  };
  const open = (f: ServerFile) => {
    if (opened[f.id]) { show(f, opened[f.id]!); return; }
    setNote(null);
    run<{ files?: Record<string, string>; failed?: Record<string, string>; down?: boolean }>("open", { session: sid, project, call, ids: [f.id] }).then((a) => {
      if (a.down || a.offline) { setFiles([]); setOpened({}); setNote(t("storage.serverDown")); return; }
      if (!a.ok) { setNote(t("team.err.server", { text: a.error ?? "" })); return; }
      const got = a.files ?? {};
      setOpened((o) => ({ ...o, ...got }));
      const failed = Object.values(a.failed ?? {});
      if (failed.length) setNote(t("team.err.server", { text: failed.sort().join(", ") }));
      if (got[f.id]) show(f, got[f.id]!);
    }, (e) => setNote(String(e)));
  };
  if (!project) return null;
  return (
    <div data-testid="server-files">
      {files.length > 0 && <p>{files.map((f) => <button key={f.id} onClick={() => open(f)}>{f.name}</button>)}</p>}
      {play && (play.video
        ? <video controls autoPlay src={play.url} data-testid="opened-player" style={{ maxWidth: "100%" }} />
        : <audio controls autoPlay src={play.url} data-testid="opened-player" />)}
      {note && <p className="muted" role="status">{note}</p>}
    </div>
  );
}

export function ColleagueCall({ t, lang, d, back, project = "", analysis }: { t: T; lang: string; d: Detail; back: () => void; project?: string; analysis?: () => Promise<Shown | null> }) {
  const list = (key: string, rows: Line[]) => (
    <>
      <h3>{t(key)}</h3>
      {rows.length === 0 ? <p className="muted">{t("team.none")}</p>
        : <ul>{rows.map((l) => <li key={l.id}>{l.text}{l.who ? ` (${l.who})` : ""}{l.due ? `, ${l.due}` : ""}</li>)}</ul>}
    </>
  );
  return (
    <section className="card" aria-labelledby="h-colleague">
      <button onClick={back}>{t("common.close")}</button>
      <h2 id="h-colleague">{d.title || t("team.untitled")}</h2>
      <p className="muted">{t("team.readonly")} · {day(d.start, lang)} · {length(d.duration_s)}</p>
      {d.is_private ? <p>{t("team.private.page")}</p> : (
        <>
          <h3>{t("team.sec.summary")}</h3>
          <p style={{ whiteSpace: "pre-wrap" }}>{d.summary || t("team.none")}</p>
          {list("team.sec.decisions", d.decisions)}
          {list("team.sec.tasks", d.tasks)}
          {list("team.sec.risks", d.risks)}
          {analysis && <ColleagueAnalysis t={t} load={analysis} />}
          {(d.recording || d.transcript) && (
            <p>
              {d.recording && <button onClick={() => invoke("pn_open_drive", { url: d.recording })}>{t("team.drive.rec")}</button>}
              {d.transcript && <button onClick={() => invoke("pn_open_drive", { url: d.transcript })}>{t("team.drive.transcript")}</button>}
              <br /><span className="muted">{t("team.drive.note")}</span>
            </p>
          )}
          <ServerFiles t={t} project={project} call={d.id} />
        </>
      )}
    </section>
  );
}

/** "Who viewed my calls" (TeamTab's views sheet): every member sees who opened their calls in the last 90 days. */
export function ViewsCard({ t, lang }: { t: T; lang: string }) {
  const [rows, setRows] = useState<{ call_id: string; title: string; viewer: string; at: string | null; reason_key: string | null }[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const account = useAccountChanges();
  useEffect(() => { setRows(null); setErr(null); setSignedOut(false); }, [account]);
  const show = () => step<{ views: typeof rows }>("views").then(
    (a) => (a.ok ? setRows(a.views ?? []) : a.signed_in === false ? setSignedOut(true) : setErr(errorText(t, a))),
    (e) => setErr(String(e)));
  if (signedOut) return null;
  return (
    <section className="card" aria-labelledby="h-views">
      <h2 id="h-views">{t("views.head")}</h2>
      <p className="muted">{t("views.note")}</p>
      {rows === null ? <button onClick={show}>{t("views.show")}</button> : rows.length === 0 ? <p>{t("views.none")}</p> : (
        <ul className="plain">
          {rows.map((v, i) => <li key={i}>{v.title} · {v.viewer} · {day(v.at, lang)}{v.reason_key ? ` · ${t(v.reason_key)}` : ""}</li>)}
        </ul>
      )}
      {err && <p className="error">{err}</p>}
    </section>
  );
}
