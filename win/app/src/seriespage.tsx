// PB-450 (parity E9, DaySeries.swift): the page of a series in the style Daybook: the coloured head with the next call, what
// is left open, what changed since last time, then the past calls as rows and the decisions in force. How long something
// has been open and what a call decided are in the hints. The page is read by the core (`pn_series` op page,
// livetips_m0.call_series.page); the next call is the first calendar event whose title belongs to the series.
import { useEffect, useState } from "react";
import { parseUpNext, type UpEvent } from "./calendar";
import { callsBody, dayName, localView, parseCalls, type CallDay } from "./callsview";
import type { Ctx } from "./ctx";
import type { T } from "./i18n";
import { colourVars } from "./palette";
import { optional } from "./optional";

export type Line = { id: string; text: string; who: string; due: string; n: number; since: string; call: string; question?: boolean; kind?: string };
export type PagePast = { id: string; title: string; date: string; time: string; minutes: number | null; decisions: string[] };
export type SeriesPageData = { id: string; name: string; project: string; titles: string[]; calls: PagePast[]; left: Line[]; changed: Line[];
  force: { title: string; date: string }[] };

const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const str = (v: unknown) => (typeof v === "string" ? v : "");
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

/** The core's answer, or null when it is not one. */
export function parsePage(v: unknown): SeriesPageData | null {
  const o = obj(v);
  if (o.ok !== true) return null;
  const line = (x: unknown): Line => {
    const l = obj(x);
    return { id: str(l.id), text: str(l.text), who: str(l.who), due: str(l.due), n: typeof l.n === "number" ? l.n : 1, since: str(l.since), call: str(l.call),
      question: l.question === true, kind: str(l.kind) };
  };
  return {
    id: str(o.id), name: str(o.name), project: str(o.project), titles: arr(o.titles).map(str),
    calls: arr(o.calls).map((x) => { const c = obj(x); return { id: str(c.id), title: str(c.title), date: str(c.date), time: str(c.time),
      minutes: typeof c.minutes === "number" ? c.minutes : null, decisions: arr(c.decisions).map(str).filter(Boolean) }; }).filter((c) => c.id),
    left: arr(o.left).map(line).filter((l) => l.text), changed: arr(o.changed).map(line).filter((l) => l.text),
    force: arr(o.force).map((x) => ({ title: str(obj(x).title), date: str(obj(x).date) })).filter((d) => d.title),
  };
}

/** CallSeriesBook.titleKey: lower case, letters and digits only (the core's call_series.title_key). */
export const titleKey = (title: string) => title.toLowerCase().replace(/[\W_]/g, "");

/** The first event still ahead whose title is one of the series' (the Mac's `next`). */
export function nextOf(events: UpEvent[], titles: string[], now: number): UpEvent | null {
  const keys = new Set(titles);
  return events.filter((e) => e.place !== "missed" && Date.parse(e.start) > now && keys.has(titleKey(e.title)))
    .sort((a, b) => Date.parse(a.start) - Date.parse(b.start))[0] ?? null;
}

const shortDay = (iso: string, lang: string) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { day: "numeric", month: "short" });

/** "open for 3 calls, since Dec 3" or "new on Dec 3" (series.age.*). */
export function ageText(t: T, n: number, since: string, lang: string): string {
  const date = since ? shortDay(since, lang) : "";
  return n > 1 ? t("series.age.openFor", { n, date }) : t("series.age.new", { date });
}

function Row({ text, who, hint, struck, run }: { text: string; who?: string; hint: string; struck?: boolean; run?: () => void }) {
  const body = (<><span className={"day-name" + (struck ? " struck" : "")}>{text}</span>{who && <span className="day-who">{who}</span>}</>);
  return (
    <li className="day-row">
      {run ? <button type="button" className="day-main" title={hint} onClick={run}>{body}</button> : <span className="day-main" title={hint}>{body}</span>}
    </li>
  );
}

export function SeriesPage({ c, id, back, open, goTasks }: { c: Ctx; id: string; back: () => void; open: (id: string) => void; goTasks?: () => void }) {
  const { t, lang } = c;
  const [p, setP] = useState<SeriesPageData | null | undefined>(undefined);
  const [slot, setSlot] = useState<number | null>(null);
  const [next, setNext] = useState<UpEvent | null>(null);
  const [allCalls, setAllCalls] = useState(false);
  useEffect(() => {
    optional<unknown>("pn_series", { op: "page", id }).then((r) => setP(r.available ? parsePage(r.value) : null), (e) => { setP(null); c.report("problem.series", e); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useEffect(() => {
    if (!p) return;
    // the head's colour is the project's colour of the call, as the Calls list reads it
    const me = c.recent.filter((r) => r.id === id);
    if (me.length) {
      optional<unknown>("pn_day_plan", { op: "calls", body: { now: new Date().toISOString(), q: "", project: "", calls: callsBody(me) } })
        .then((r) => { const v = r.available ? parseCalls(r.value) : null; setSlot(v?.days[0]?.calls[0]?.slot ?? null); }, () => {});
    }
    optional<unknown>("pn_upnext", { aheadH: 168 }).then((r) => {
      if (r.available) setNext(nextOf(parseUpNext(r.value).events, p.titles, Date.now()));
    }, () => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p?.id, p?.name]);
  const now = new Date();
  const who = (w: string) => (w === "me" ? t("series.you") : w);
  if (p === undefined) return <main className="screen"><p className="muted">{t("memory.searching")}</p></main>;
  if (!p) {
    return (
      <main className="screen">
        <p><button type="button" className="link" onClick={back}>{t("nav.back.help")}</button></p>
        <p className="muted" data-testid="series-none">{t("past.none")}</p>
      </main>
    );
  }
  const last = p.calls[0];
  const shown = allCalls ? p.calls : p.calls.slice(0, 6);
  const when = next
    ? t("series.next", { date: new Date(next.start).toLocaleString(lang === "uk" ? "uk-UA" : "en-US", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) })
    : t("series.sub", { n: p.calls.length, project: p.project });
  const dayOf = (date: string): CallDay => localView([{ id: "", title: "", date, time: null, minutes: null, hasNotes: false }], "", now).days[0]
    ?? { day: date, kind: "date", calls: [] };
  return (
    <main className="screen wide day-sheet series-page" aria-labelledby="h-series-page" data-testid="series-page">
      <div className="day-bar"><button type="button" className="link" aria-label={t("nav.back.help")} onClick={back}>‹ {t("series.crumb", { project: p.project })}</button></div>
      <header className="day-hero" style={colourVars(slot)} data-proj={slot !== null ? "" : undefined}>
        <h1 id="h-series-page" title={t("series.explain")}>{p.name || last?.title}</h1>
        <p title={t("series.meta", { n: p.calls.length, project: p.project, date: p.calls.at(-1) ? shortDay(p.calls.at(-1)!.date, lang) : "" })}>{when}</p>
        {last && <button type="button" className="primary" onClick={() => open(last.id)}>{t("day.tasks.series.last")}</button>}
      </header>
      <div className="day-two">
        <div>
          <h2>{t("day.tasks.series.left")}</h2>
          {p.left.length === 0 && <p className="muted">{t("day.tasks.series.none")}</p>}
          <ul className="day-rows" data-testid="series-left">
            {p.left.map((l) => (
              <Row key={l.id} text={l.text} who={who(l.who)} run={l.call ? () => open(l.call) : undefined}
                hint={[l.question ? t("series.lingering") : "", l.due ? `${t("tracker.h.due")}: ${l.due}` : "", ageText(t, l.n, l.since, lang)].filter(Boolean).join("\n")} />
            ))}
          </ul>
          {p.changed.length > 0 && (
            <>
              <h2>{t("day.tasks.series.since")}</h2>
              <ul className="day-rows" data-testid="series-since">
                {p.changed.map((l) => (
                  <Row key={l.id} text={l.text} who={who(l.who)} struck={l.kind === "closed"} run={l.call ? () => open(l.call) : undefined}
                    hint={t(l.kind === "closed" ? "series.tag.closed" : "series.tag.decided")} />
                ))}
              </ul>
            </>
          )}
        </div>
        <div>
          <h2>{t("day.tasks.series.calls")}</h2>
          <ul className="day-rows" data-testid="series-calls">
            {shown.map((x) => {
              const mins = x.minutes !== null ? t("call.page.minutes", { n: Math.max(1, x.minutes) }) : "";
              return (
                <Row key={x.id} text={dayName(dayOf(x.date), t, lang, now)} who={x.decisions.length ? t("series.nDecisions", { n: x.decisions.length }) : mins}
                  hint={[mins, ...(x.decisions.length ? x.decisions : [t("series.noDecisions")])].filter(Boolean).join("\n")} run={() => open(x.id)} />
              );
            })}
          </ul>
          {p.calls.length > 6 && !allCalls && <button type="button" className="link" onClick={() => setAllCalls(true)}>{t("ntask.showAll", { n: p.calls.length })}</button>}
          {p.force.length > 0 && (
            <>
              <div className="row">
                <h2>{t("day.tasks.series.register")}</h2>
                {goTasks && <button type="button" className="link" onClick={goTasks}>{t("page.tasks.openTracker")}</button>}
              </div>
              <ul className="day-rows" data-testid="series-force">
                {p.force.slice(0, 10).map((d) => <Row key={d.title} text={d.title} hint={d.date ? t("series.sinceDate", { date: d.date }) : ""} />)}
              </ul>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
