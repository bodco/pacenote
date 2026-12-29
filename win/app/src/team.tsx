// E7: the Team tab for a lead (the Mac's TeamTab.swift): the calls of the people a team lead or C-level sees, an
// overview of numbers, a search and a colleague's call, read only. Everything comes from the core
// (livetips_m0.team_calls through pn_server); nothing of the team's calls is kept on the PC. The words are the Mac's
// `team.*` and `views.*` keys (shared.json). C13: the analysis chip, the colleague's Analysis and Average score by
// person (teamanalysis.tsx), at the organization's lead-view level. Team calls (2026-12-23): one or several people as
// buttons, Day, Week and Month (teamview.tsx, teamdays.ts), comments and Who can open it (callshare.tsx) where the
// organization has call_sharing, and Shared with me for a person who leads nobody.
import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { Markdown } from "./markdown";
import { useAccountChanges } from "./account";
import { optional } from "./optional";
import { screenView } from "./screenview";
import type { T } from "./i18n";
import { AveragesCard, ColleagueAnalysis, chipText, type Averages, type Level, type RowAnalysis, type Shown } from "./teamanalysis";
import { DayView, MonthView, PeopleBar, Seg, WeekView } from "./teamview";
import { VIEWS, move, periodLabel, range, type View } from "./teamdays";
import { AccessPanel, Comments, ItemList, useComments } from "./callshare";
import { LeadComments, LeadTasks, leadTaskId, useLead } from "./leaditems";
import { MoreBlocks, NotesList, People, SummaryBlocks, type CallPage } from "./teamblocks";
import { sameId, type Anchor, type Kind, type MyAccess } from "./sharing";
import "./teamcalls.css";

const MOD = "livetips_m0.team_calls";
const OPEN = "livetips_m0.remote_open";
export type Org = { id: string; name: string; allow_local_only: boolean; analysis_level?: Level | null; lead?: boolean; sharing?: boolean; me?: string };
export type TeamCall = {
  id: string; owner_id: string; owner_name: string; project_name: string; title: string | null; start: string | null;
  duration_s: number; is_private: boolean; has_summary: boolean; has_sheet: boolean; has_recording: boolean; series_key: string;
  comment_count?: number; shared?: boolean;
  project_id?: string;
  call_analysis?: RowAnalysis | null;
};
type Person = { id: string; name: string; email: string };
type Numbers = { calls: number; private_calls: number; hours: number; sheet_share: number | null; tips_shown: number;
  useful_share: number | null; ask_now: number; talk_median: number | null; topics_hit: number; topics_total: number;
  decisions: number; tasks_open: number; tasks_closed: number; risks: number; recorded: number };
type Overview = { people: { id: string; name: string; n: Numbers }[]; team: Numbers | null; weeks: { week: string; n: Numbers }[] };
export type Line = { id: string; text: string; who: string; status: string; due: string; rev?: number };
export type Detail = { id: string; title: string | null; is_private: boolean; start: string | null; duration_s: number; summary: string;
  decisions: Line[]; tasks: Line[]; risks: Line[]; recording: string | null; transcript: string | null;
  owner_id?: string; access?: MyAccess | null; comment_count?: number; page?: CallPage;
  analysis?: { tips_shown: number; useful_share: number | null; ask_now: number; talk_median: number | null; topics_hit: number; topics_total: number } | null };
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

type Mode = "calls" | "overview" | "shared";

export function TeamScreen({ t, lang, orgs }: { t: T; lang: string; orgs: Org[] }) {
  const [org, setOrg] = useState(orgs[0]?.id ?? "");
  const cur = orgs.find((o) => o.id === org);
  const lead = cur?.lead !== false;        // false: this organization has only calls opened to me
  const [picked, setMode] = useState<Mode>("calls");
  const mode: Mode = !lead ? "shared" : picked === "shared" && !cur?.sharing ? "calls" : picked;
  const [view, setView] = useState<View>("list");
  const [at, setAt] = useState(() => new Date());
  const [period, setPeriod] = useState<Period>("days30");
  const [who, setWho] = useState<string[]>([]);
  const [capped, setCapped] = useState(false);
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
  const cal = mode === "calls" && view !== "list";
  const [from, to] = range(view, at);
  const filter = cal ? { period: "exact", from: from.toISOString(), to: to.toISOString(), people: who }
    : mode === "shared" ? { period, scope: "shared" } : { period, people: who };
  const key = JSON.stringify([org, mode, filter]);
  const asked = useRef("");                 // an answer for a period or person left behind is dropped
  const back = useRef<string | null>(null);  // the call that was open: its button gets the focus again
  const level = cur?.analysis_level ?? null;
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
    setPeople([]);
    setWho([]);
    if (!org || !lead) return;
    guard(step<{ people: Person[] }>("people", { org })).then((a) => setPeople(a?.people ?? []));
  }, [org]);
  type Page = { items: TeamCall[]; next: string | null; capped?: boolean };
  useEffect(() => {
    if (!org) return;
    asked.current = key;
    const mine = <R,>(f: (a: R | null) => void) => (a: R | null) => { if (asked.current === key) f(a); };
    setHits(null);
    if (mode !== "overview") {
      guard(step<Page>("calls", { org, filter, ...(cal ? { all: true } : {}) }))
        .then(mine((a) => { setCalls(a?.items ?? []); setNext(a?.next ?? null); setCapped(!!a?.capped); }));
    } else {
      guard(step<Overview & { averages?: Averages | null }>("overview", { org, filter, ...(level ? { level } : {}) })).then(mine((a) => {
        setOv(a ? { people: a.people, team: a.team, weeks: a.weeks } : null);
        setAvg(a?.averages ?? null);
      }));
    }
  }, [key]);
  const more = () => guard(step<Page>("calls", { org, filter, cursor: next }))
    .then((a) => { if (a && asked.current === key) { setCalls((c) => [...c, ...a.items]); setNext(a.next); } });
  const search = () => {
    if (q.trim().length < 2) return;
    guard(step<{ hits: Hit[] }>("search", { org, q, filter })).then((a) => setHits(a?.hits ?? []));
  };
  const [openProject, setOpenProject] = useState("");
  // G8: the server project of the call opened, for its files on the Pacenote server (a row, a search hit or the calendar)
  const openCall = (id: string, project?: string) => {
    const p = project ?? [...calls, ...(hits ?? []).map((h) => h.call)].find((c) => c.id === id)?.project_id ?? "";
    back.current = id;
    return guard(step<{ call: Detail }>("call", { org, id, owner: [...calls, ...(hits ?? []).map((h) => h.call)].find((c) => c.id === id)?.owner_name ?? "" })).then((a) => { if (a) { setOpenProject(p); setOpen(a.call); } });
  };
  // G8: a page left open when the app stopped leaves no colleague's file on this PC
  useEffect(() => { void invoke("pn_server", { module: OPEN, op: "sweep", args: {} }).catch(() => {}); }, []);
  useEffect(() => {
    if (open || !back.current) return;
    document.querySelector<HTMLElement>(`button[data-call="${CSS.escape(back.current)}"]`)?.focus();
    back.current = null;
  }, [open]);

  const analysis = (d: Detail) => (): Promise<Shown | null> =>
    step<{ analysis: Shown | null }>("analysis", { org, id: d.id, level, private: d.is_private, lang }).then((a) => (a.ok ? a.analysis : null));
  // G7: the Team tab's parts as the Mac names them (team_calls, team_overview, team_search, team_call_page)
  const part = open ? "teamcall" : mode === "overview" ? "teamoverview" : hits && !cal ? "teamsearch" : "teamcalls";
  useEffect(() => { screenView(part); }, [part]);
  if (open) return <ColleagueCall t={t} lang={lang} d={open} project={openProject} back={() => setOpen(null)} analysis={level && !open.is_private ? analysis(open) : undefined}
    share={cur?.sharing ? { org, me: cur.me ?? "" } : undefined} lead={{ org }} author={[...calls, ...(hits ?? []).map((h) => h.call)].find((c) => c.id === open.id)?.owner_name} />;
  const modes: { id: Mode; text: string; title?: string }[] = [
    { id: "calls", text: t("team.mode.calls") }, { id: "overview", text: t("team.mode.overview") },
    ...(cur?.sharing ? [{ id: "shared" as const, text: t("share.withMe"), title: t("share.withMe.help") }] : [])];
  const openDay = (d: Date) => { setAt(d); setView("day"); };
  return (
    <section className="card teamtab" aria-labelledby="h-team">
      <h2 id="h-team">{lead ? t("team.tab") : t("share.withMe")}</h2>
      <div className="row toolrow">
        {orgs.length > 1 && (
          <select aria-label={t("team.org")} title={t("team.org")} value={org} onChange={(e) => setOrg(e.target.value)}>{orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
        )}
        {lead && <Seg label={t("team.mode")} value={mode} items={modes} set={setMode} />}
        {mode === "calls" && <Seg label={t("share.view")} value={view} items={VIEWS.map((v) => ({ id: v, text: t(`share.view.${v}`) }))} set={setView} />}
        {!cal && (
          <select aria-label={t("team.f.period")} title={t("team.f.period")} value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            <option value="days7">{t("team.p.7")}</option>
            <option value="days30">{t("team.p.30")}</option>
            <option value="days90">{t("team.p.90")}</option>
            <option value="quarter">{t("team.p.quarter")}</option>
          </select>
        )}
      </div>
      {mode !== "shared" && <PeopleBar t={t} people={people.map((p) => ({ id: p.id, name: p.name || p.email }))} picked={who} set={setWho} />}
      {cal && (
        <div className="row toolrow">
          <button type="button" aria-label={t("share.prev")} title={t("share.prev")} onClick={() => setAt(move(view, at, -1))}>‹</button>
          <button type="button" onClick={() => setAt(new Date())}>{t("share.today")}</button>
          <button type="button" aria-label={t("share.next")} title={t("share.next")} onClick={() => setAt(move(view, at, 1))}>›</button>
          <b className="period" aria-live="polite">{periodLabel(view, at, lang)}</b>
          {busy && <span className="muted">{t("share.loading")}</span>}
        </div>
      )}
      {err && <p className="error" role="alert">{err}</p>}
      {cal && capped && <p className="note" data-testid="team-capped">{t("share.capped", { n: calls.length })}</p>}
      {cal && view === "day" && <DayView t={t} lang={lang} calls={calls} open={openCall} at={at} people={people.map((p) => ({ id: p.id, name: p.name || p.email }))} picked={who} />}
      {cal && view === "week" && <WeekView t={t} lang={lang} calls={calls} open={openCall} at={at} openDay={openDay} />}
      {cal && view === "month" && <MonthView t={t} lang={lang} calls={calls} at={at} openDay={openDay} />}
      {(mode === "shared" || (mode === "calls" && !cal)) && (
        <>
          {mode === "calls" && <form className="row toolrow" onSubmit={(e) => { e.preventDefault(); search(); }}>
            <input aria-label={t("team.search")} placeholder={t("team.search.prompt")} value={q} onChange={(e) => setQ(e.target.value)} />
            <button type="submit" disabled={busy}>{t("share.find")}</button>
          </form>}
          {hits ? (
            hits.length === 0 ? <p className="muted">{t("team.search.none")}</p> : (
              <ul className="plain" data-testid="team-hits">
                {hits.map((h) => (
                  <li key={h.call.id}>
                    <button className="link" data-call={h.call.id} onClick={() => openCall(h.call.id, h.call.project_id ?? "")}>{rowTitle(t, h.call)}</button>{" "}
                    <span className="muted">{t(`team.field.${h.field}`)} {h.snippet}</span>
                  </li>
                ))}
              </ul>
            )
          ) : calls.length === 0 && !busy && !next ? <p className="muted">{t(mode === "shared" ? "share.withMe.none" : "team.empty")}</p> : (
            <ul className="plain" data-testid="team-calls">
              {calls.map((c) => (
                <li key={c.id} className="row">
                  {c.is_private ? <span title={t("team.private.help")}>{rowTitle(t, c)}</span>
                    : <button className="link" data-call={c.id} onClick={() => openCall(c.id, c.project_id ?? "")}>{rowTitle(t, c)}</button>}
                  <span className="muted">{c.owner_name || t("team.someone")} · {day(c.start, lang)} · {length(c.duration_s)}{c.comment_count ? ` · ${t("share.count", { n: c.comment_count })}` : ""}</span>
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
          {ov.team && <p>{t("team.overview.line", { calls: ov.team.calls, private: ov.team.private_calls, hours: ov.team.hours, sheet: percent(ov.team.sheet_share),
            useful: percent(ov.team.useful_share), decisions: ov.team.decisions, open: ov.team.tasks_open, risks: ov.team.risks })}</p>}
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

/** A colleague's notes as text to read (TeamCalls.readable): without the file's own head, the
 *  code's own data ("### Evidence") and the coverage line; the time after the line. */
export function readable(notes: string): string {
  const blank = (s: string) => !s.trim();
  let l = notes.replace(/\r\n/g, "\n").split("\n");
  const trim = () => { while (l.length && blank(l[0] ?? "")) l = l.slice(1); };
  trim();
  if (l[0]?.startsWith("# ")) {
    const next = l.findIndex((s, i) => i > 0 && /^###? /.test(s));
    l = l.slice(next > 0 ? next : 1);
    if (l[0]?.startsWith("## ") && l.slice(1).find((s) => !blank(s))?.startsWith("### ")) l = l.slice(1);
  }
  let code = false;
  l = l.filter((s) => {
    if (/^#{1,6}\s/.test(s)) code = /^###\s+evidence/i.test(s);
    return !code && !s.startsWith("Coverage: ");
  });
  while (l.length && blank(l[l.length - 1] ?? "")) l.pop();
  trim();
  return l.map((s) => s.replace(/^(\s*[-*] )\[(\d{1,2}:\d{2})(?::\d{2})?\]\s*(.*\S)\s*$/, "$1$3 ($2)")).join("\n");
}

/** A colleague's call. `share`: the organization has call_sharing, so its comments and access show by what I may do. */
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
    return () => { live = false; void run("close", { page: sid }).catch(() => {}); };
  }, [project, call]);
  const show = (f: ServerFile, path: string) => {
    if (f.media) invoke<{ url: string }>("pn_play_opened", { path }).then((r) => setPlay({ url: r.url, video: !/\.(m4a|mp3|wav|aac|ogg)$/i.test(f.name) }), (e) => setNote(String(e)));
    else invoke("pn_open_opened", { path }).catch((e) => setNote(String(e) === "unsafe_type" ? t("storageWin.openRefused") : String(e)));
  };
  const open = (f: ServerFile) => {
    if (opened[f.id]) { show(f, opened[f.id]!); return; }
    setNote(null);
    run<{ files?: Record<string, string>; failed?: Record<string, string>; down?: boolean }>("open", { page: sid, project, call, ids: [f.id] }).then((a) => {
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

export function ColleagueCall({ t, lang, d: first, back, project = "", analysis, share, lead, author = "" }: { t: T; lang: string; d: Detail; back: () => void; project?: string; analysis?: () => Promise<Shown | null>;
  share?: { org: string; me: string }; lead?: { org: string }; author?: string }) {
  const [d, setD] = useState(first);
  const [anchor, setAnchor] = useState<Anchor>({ kind: "call" });
  const [who, setWho] = useState(false);
  const may = share && !d.is_private ? d.access ?? null : null;
  const c = useComments(share?.org, d.id, !!may?.can_comment);
  // PB-451 (the Mac's PB-330): a lead's tasks and comments; the server's answer says whether anything shows, a private call asks nothing
  const ld = useLead(t, lead?.org, d.id, !!lead && !(d.is_private && d.title == null));
  const page = d.page;
  // one Analysis: the call's numbers and, where the organization's level allows, its analysis
  const numbers = d.analysis ? (
    <p className="muted" data-testid="call-numbers">
      {t("team.col.tips")}: {d.analysis.tips_shown} / {percent(d.analysis.useful_share)} / {d.analysis.ask_now} · {t("team.col.talk")}: {percent(d.analysis.talk_median)} · {t("team.col.sheet")}: {d.analysis.topics_hit} / {d.analysis.topics_total}
    </p>
  ) : null;
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { head.current?.focus(); c.load(t); }, []);
  const counts = new Map<string, number>();
  for (const x of c.items ?? []) if (!x.parent_id && "ref" in x.anchor) counts.set(x.anchor.ref, (counts.get(x.anchor.ref) ?? 0) + 1);
  const list = (kind: Kind, part: "decisions" | "tasks" | "risks") => (
    <ItemList t={t} org={share?.org} d={d} kind={kind} canEdit={!!may?.can_edit} counts={counts}
      onComment={c.items ? (ref) => setAnchor({ kind, ref }) : undefined} changed={(rows) => setD((x) => ({ ...x, [part]: rows }))} reload={setD}
      empty={page ? <NotesList t={t} kind={kind} page={page} /> : undefined}
      footer={kind === "task" && ld.list ? (l, i) => <LeadComments t={t} lead={ld} taskId={leadTaskId(l, i)} label={l.text} /> : undefined}
      after={kind === "task" ? <LeadTasks t={t} lead={ld} /> : undefined} />
  );
  return (
    <section className="card teamcall" aria-labelledby="h-colleague">
      <div className="row toolrow">
        <button onClick={back}>{t("common.close")}</button>
        {share && may?.can_set && <button type="button" aria-expanded={who} title={t("share.who.help")} onClick={() => setWho(!who)}>{t("share.who")}</button>}
      </div>
      {share && who && <AccessPanel t={t} org={share.org} id={d.id} me={share.me} />}
      <h2 id="h-colleague" ref={head} tabIndex={-1}>{d.title || t("team.untitled")}</h2>
      <p className="muted">{[author, may?.can_edit ? "" : ld.list?.offers_add ? t("lead.readonlyExceptTasks") : t("team.readonly"), day(d.start, lang), length(d.duration_s)].filter(Boolean).join(" · ")}</p>
      {d.is_private ? <p>{t("team.private.page")}</p> : (
        <>
          {page && <People t={t} page={page} />}
          <h3>{t("team.sec.summary")}</h3>
          {page ? <div style={{ maxWidth: 760 }}><SummaryBlocks t={t} page={page} /></div>
            : readable(d.summary) ? <div style={{ maxWidth: 760 }}><Markdown text={readable(d.summary)} /></div> : <p className="muted">{t("team.none")}</p>}
          {list("decision", "decisions")}
          {list("task", "tasks")}
          {list("risk", "risks")}
          {page && <MoreBlocks t={t} page={page} />}
          {share && may?.can_comment && <Comments t={t} lang={lang} org={share.org} d={d} holder={sameId(d.owner_id ?? "", share.me)} author={author} c={c} anchor={anchor} setAnchor={setAnchor} />}
          {analysis ? <ColleagueAnalysis t={t} load={analysis} numbers={numbers} />
            : numbers && <section aria-labelledby="h-colleague-numbers"><h3 id="h-colleague-numbers">{t("team.sec.analysis")}</h3>{numbers}</section>}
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
