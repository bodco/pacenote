// W15 (parity E3): the Statistics screen behind Home > This week (the Mac's StatsScreen.swift). The numbers come from
// the core (`pn_stats`, livetips_m0.call_stats); this file only words and draws them, with the Mac's own strings.
import { useEffect, useState } from "react";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { colourVars } from "./palette";
import { useProjectColours } from "./projectcolour";

export type Stats = {
  range: { start: string; end: string };
  period: { start: string; end: string; kind: "day" | "week" | "month" | "period" };
  this: { calls: number; minutes: number; prepared: number };
  prev: { calls: number; minutes: number };
  busiest: { date: string; minutes: number; calls: number } | null;
  /** PB-450: `parts` are the day's minutes by project (the colour key "project:<slug>", "" is the rest), `legend` the
   * projects of the period, the biggest first; older cores send neither and the bars are one block */
  bars: { date: string; minutes: number; calls: number; parts?: { key: string; minutes: number }[] }[];
  legend?: { key: string; name: string }[];
  scopes?: { projects: { slug: string; name: string }[]; workspaces: string[] };
  calls: { id: string; title: string; date: string; time: string | null; minutes: number; prepared: boolean; sales: boolean; project?: string }[];
  quality: { talk_share: number | null; no_decision: number; unanswered: number; per_call_prepared: number | null; per_call_unprepared: number | null };
  short: { average: number | null; longest: { title: string; minutes: number } | null; sales: number; sales_known: { method: string; known: number; total: number } | null };
  ai: { spent: number; cap: number };
};

export const PERIODS = ["today", "week", "lastweek", "month", "30", "custom"] as const;
export type Period = (typeof PERIODS)[number];

type T = Ctx["t"];

/** 75 -> ["1:15", " h"], 40 -> ["40", " min"] (StatsScreen.hm). */
export function hm(t: T, m: number): [string, string] {
  const v = Math.round(m);
  return v >= 60 ? [`${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`, " " + t("stats.unit.h")] : [String(v), " " + t("stats.unit.min")];
}

/** "1:15 h" or "40 min" as one string. */
export const hmText = (t: T, m: number) => hm(t, m).join("");

/** The four big numbers (StatsScreen.kpiList): label, number, unit and the line under it. */
export function kpis(t: T, s: Stats, lang: string): { label: string; n: string; unit: string; sub: string }[] {
  const vs = (d: string) => t(`stats.vs.${s.period.kind}`, { d });
  const none = s.prev.calls === 0 ? (s.this.calls === 0 ? "" : t("stats.noneBefore")) : null;
  const dc = s.this.calls - s.prev.calls;
  const dm = s.this.minutes - s.prev.minutes;
  const [dn, du] = hm(t, Math.abs(dm));
  const minUnit = " " + t("stats.unit.min");
  const on = hm(t, s.this.minutes);
  const without = s.this.calls - s.this.prepared;
  const out = [
    { label: t("stats.calls"), n: String(s.this.calls), unit: "", sub: none ?? vs((dc >= 0 ? "+" : "-") + Math.abs(dc)) },
    { label: t("stats.onCalls"), n: on[0], unit: on[1], sub: none ?? vs((dm >= 0 ? "+" : "-") + dn + (du === minUnit ? minUnit : "")) },
    {
      label: t("stats.prepared"), n: s.this.calls ? String(s.this.prepared) : "-", unit: s.this.calls ? `/${s.this.calls}` : "",
      sub: without > 0 ? t("stats.withoutSheet", { n: without }) : s.this.calls ? t("stats.allPrepared") : "",
    },
  ];
  if (s.busiest) {
    const d = new Date(s.busiest.date + "T12:00:00");
    const n = d.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", s.period.kind === "week" ? { weekday: "short" } : { day: "numeric", month: "short" });
    out.push({ label: t("stats.busiest"), n, unit: "", sub: t("stats.busiestSub", { min: s.busiest.minutes, n: s.busiest.calls }) });
  } else {
    const avg: [string, string] = s.this.calls ? hm(t, s.this.minutes / s.this.calls) : ["-", ""];
    out.push({ label: t("stats.average"), n: avg[0], unit: avg[1], sub: "" });
  }
  return out;
}

/** "1.5" in English, "1,5" in Ukrainian, "-" without calls. */
export const decimal = (v: number | null, lang: string) => (v === null ? "-" : v.toFixed(1).replace(".", lang === "uk" ? "," : "."));

/** **bold** in a Mac string as <strong>. */
function bold(s: string) {
  return s.split(/\*\*(.+?)\*\*/g).map((p, i) => (i % 2 ? <strong key={i}>{p}</strong> : <span key={i}>{p}</span>));
}

const PLOT = 150;
const SHOWN_CALLS = 12;

/** A fact of the details: the name on the left, the number on the right, the way it is counted in the hint. */
function Fact({ name, value, help }: { name: string; value: string; help?: string }) {
  return (
    <div className="day-fact" title={help}>
      <dt>{name}</dt>
      <dd>{value}</dd>
    </div>
  );
}

/** Statistics in the style Daybook (DayStats.swift): the numbers that matter, the minutes by day in the colours of the
 * projects, the calls of the chosen time and the details as plain lines. A click on a day shows that day. */
export function StatsScreen({ c, back, open }: { c: Ctx; back: () => void; open: (id: string) => void }) {
  const { t, lang } = c;
  const [period, setPeriod] = useState<Period>("week");
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [day, setDay] = useState<string | null>(null);
  const [sales, setSales] = useState(false);
  const [scope, setScope] = useState("");
  const [allCalls, setAllCalls] = useState(false);
  const [s, setS] = useState<Stats | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const { colours } = useProjectColours(c.report, s?.legend?.map((l) => l.key).join(",") ?? "");
  useEffect(() => {
    const args = { period, from: period === "custom" ? from : null, to: period === "custom" ? to : null, day, sales, scope };
    optional<Stats>("pn_stats", args).then((r) => { if (r.available) { setS(r.value); setErr(null); } }, (e) => setErr(String(e)));
  }, [period, from, to, day, sales, scope]);
  const pick = (p: Period) => { setPeriod(p); setDay(null); setAllCalls(false); };
  const slotOf = (key: string) => (key ? colours?.colours[key] ?? null : null);
  const max = Math.max(1, ...(s?.bars.map((b) => b.minutes) ?? [1]));
  const many = (s?.bars.length ?? 0) > 10;
  const locale = lang === "uk" ? "uk-UA" : "en-US";
  const fmtDay = (d: string) => new Date(d + "T12:00:00").toLocaleDateString(locale, { weekday: "short", day: "numeric" });
  const longDay = (d: string) => new Date(d + "T12:00:00").toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
  const barName = (d: string, i: number) => {
    if (!many) return new Date(d + "T12:00:00").toLocaleDateString(locale, { weekday: "short" });
    const n = Number(d.slice(8, 10));
    return i === 0 || n === 1 || n % 5 === 0 ? String(n) : " ";
  };
  const nameOf = (key: string) => s?.legend?.find((l) => l.key === key)?.name ?? "";
  const barHint = (b: Stats["bars"][number]) => [longDay(b.date), t("stats.barA11y", { min: Math.round(b.minutes), n: b.calls }),
    ...(b.parts ?? []).map((p) => `${nameOf(p.key)}: ${Math.round(p.minutes)} ${t("stats.unit.min")}`.replace(/^: /, "- "))].join("\n");
  const rows = s ? [...s.calls].sort((a, b) => (b.date + (b.time ?? "")).localeCompare(a.date + (a.time ?? ""))) : [];
  const one = day !== null || period === "today";
  const shown = allCalls ? rows : rows.slice(0, SHOWN_CALLS);
  const k = s ? kpis(t, s, lang) : [];
  const perCall = s ? t("stats.perCall", { a: decimal(s.quality.per_call_prepared, lang), b: decimal(s.quality.per_call_unprepared, lang) }) : "";
  const empty = !s || (s.this.calls === 0 && s.bars.every((b) => b.minutes === 0));
  return (
    <section className="stats-screen day-sheet" aria-labelledby="h-stats" data-testid="stats">
      <div className="day-bar">
        <button className="link" onClick={back}>{t("nav.home")}</button>
        <h2 id="h-stats">{day ? longDay(day) : t("stats.title")}</h2>
      </div>
      <div className="day-bar" role="group" aria-label={t("stats.period")}>
        {PERIODS.map((p) => (
          <button key={p} aria-pressed={period === p && day === null} className={period === p && day === null ? "primary" : ""} onClick={() => pick(p)}>{t(`stats.period.${p}`)}</button>
        ))}
        <select aria-label={t("stats.scope")} title={t("stats.scope")} value={scope} onChange={(e) => { setScope(e.target.value); setDay(null); }}>
          <option value="">{t("stats.allProjects")}</option>
          {(s?.scopes?.workspaces.length ?? 0) > 0 && (
            <optgroup label={t("stats.workspaces")}>{s!.scopes!.workspaces.map((w) => <option key={w} value={"w:" + w}>{w}</option>)}</optgroup>
          )}
          {(s?.scopes?.projects.length ?? 0) > 0 && (
            <optgroup label={t("stats.projects")}>{s!.scopes!.projects.map((p) => <option key={p.slug} value={"p:" + p.slug}>{p.name}</option>)}</optgroup>
          )}
        </select>
        <label><input type="checkbox" checked={sales} onChange={(e) => setSales(e.target.checked)} /> {t("stats.salesOnly")}</label>
      </div>
      {period === "custom" && day === null && (
        <div className="day-bar">
          <label>{t("stats.from")} <input type="date" value={from} onChange={(e) => { setFrom(e.target.value); setDay(null); }} /></label>
          <label>{t("stats.to")} <input type="date" value={to} onChange={(e) => { setTo(e.target.value); setDay(null); }} /></label>
        </div>
      )}
      {err && <p className="bad" role="alert">{err}</p>}
      {!s ? null : empty ? <p className="muted">{t("stats.empty")}</p> : (
        <>
          <p className="muted">{t(`stats.compared.${s.period.kind}`)}</p>
          <dl className="day-numbers" data-testid="stats-numbers">
            {k.slice(0, 3).map((x) => (
              <div key={x.label} className="day-number" title={x.sub || x.label}>
                <dd><strong className="big">{x.n}</strong>{x.unit}</dd>
                <dt>{x.label}</dt>
                <dd className="muted">{x.sub}</dd>
              </div>
            ))}
          </dl>
          <div className="day-two">
            <div>
              <h3 title={t("stats.clickDay")}>{t("stats.byDay")}</h3>
              <div className={"bars" + (many ? " many" : "")} role="list" aria-label={t("stats.byDay")} style={{ height: PLOT + 34 }}>
                {s.bars.map((b, i) => (
                  <button
                    key={b.date}
                    role="listitem"
                    className={"daybar" + (day === b.date ? " on" : "")}
                    style={day && day !== b.date ? { opacity: 0.35 } : undefined}
                    aria-pressed={day === b.date}
                    title={barHint(b)}
                    aria-label={`${fmtDay(b.date)}: ${hmText(t, b.minutes)}, ${t("stats.calls")} ${b.calls}`}
                    onClick={() => { setDay(day === b.date ? null : b.date); setAllCalls(false); }}
                  >
                    {!many && b.minutes > 0 && <span className="num">{Math.round(b.minutes)}</span>}
                    <span className="stack">
                      {(b.parts?.length ? b.parts : b.minutes > 0 ? [{ key: "", minutes: b.minutes }] : []).map((p) => (
                        <span key={p.key} className="seg" data-proj={slotOf(p.key) !== null ? "" : undefined} style={{ ...colourVars(slotOf(p.key)), height: Math.max(4, (p.minutes / max) * PLOT) }} />
                      ))}
                    </span>
                    <span className="lbl">{barName(b.date, i)}</span>
                  </button>
                ))}
              </div>
              <div className="day-legend" data-testid="stats-legend">
                {(s.legend ?? []).map((l) => (
                  <span key={l.key} className="legend-item" style={colourVars(slotOf(l.key))}>
                    <span className="day-sq" data-proj={slotOf(l.key) !== null ? "" : undefined} aria-hidden="true" />{l.name || t("proj.filter.all")}
                  </span>
                ))}
              </div>
              <div className="row">
                <h3>{day ? t("stats.inSelection") : t("stats.calls")}</h3>
                {day && <button type="button" className="link" onClick={() => { setDay(null); setAllCalls(false); }}>{t("stats.backToTheWhole")}</button>}
              </div>
              {day && <p className="muted">{t("stats.dayNote", { day: fmtDay(day) })}</p>}
              {rows.length === 0 ? <p className="muted">{t("stats.empty")}</p> : (
                <ul className="day-rows">
                  {shown.map((r) => (
                    <li key={r.id} className="day-row">
                      <button type="button" className="day-main" style={colourVars(slotOf(r.project ?? ""))} title={[nameOf(r.project ?? ""), hmText(t, r.minutes)].filter(Boolean).join("\n")}
                        aria-label={`${one ? "" : fmtDay(r.date) + " "}${r.time ?? ""} ${r.title || r.id}`.trim()} onClick={() => open(r.id)}>
                        <span className="day-sq" data-proj={slotOf(r.project ?? "") !== null ? "" : undefined} aria-hidden="true" />
                        <span className="day-time">{one ? r.time ?? "" : `${fmtDay(r.date)}${r.time ? " " + r.time : ""}`}</span>
                        <span className="day-name">{r.title || r.id}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {rows.length > shown.length && <button type="button" className="link" onClick={() => setAllCalls(true)}>{t("ntask.showAll", { n: rows.length })}</button>}
            </div>
            <div>
              <h3 title={s.this.calls ? perCall.replace(/\*\*/g, "") : undefined}>{t("day.tasks.stats.details")}</h3>
              <dl className="day-facts" data-testid="stats-details">
                {s.this.calls > 0 && (
                  <>
                    {s.quality.talk_share !== null && <Fact name={t("stats.talkShare")} value={`${Math.round(s.quality.talk_share * 100)}%`} help={t("stats.talkShare.sub")} />}
                    <Fact name={t("stats.noDecision")} value={String(s.quality.no_decision)} help={t("stats.noDecision.sub", { n: s.this.calls })} />
                    <Fact name={t("stats.unanswered")} value={String(s.quality.unanswered)} help={t("stats.unanswered.sub")} />
                    {k.slice(3).filter((x) => x.label !== t("stats.average") && x.n !== "-").map((x) => <Fact key={x.label} name={x.label} value={x.n + x.unit} help={x.sub} />)}
                  </>
                )}
                {s.short.average !== null && <Fact name={t("stats.average")} value={hmText(t, s.short.average)} />}
                {s.short.longest && <Fact name={t("stats.longest")} value={`${s.short.longest.title}, ${hmText(t, s.short.longest.minutes)}`} />}
                {s.short.sales > 0 && (
                  <Fact name={t("stats.salesOnly")} value={String(s.short.sales)}
                    help={s.short.sales_known ? t("stats.salesKnown", { method: s.short.sales_known.method || "BANT", k: s.short.sales_known.known, n: s.short.sales_known.total }) : undefined} />
                )}
                <Fact name={t("stats.apiSpend")} help={t("stats.aiMonth")}
                  value={s.ai.cap > 0 ? t("stats.spendOf", { spent: `$${s.ai.spent.toFixed(2)}`, cap: `$${s.ai.cap.toFixed(0)}` }) : `$${s.ai.spent.toFixed(2)}`} />
              </dl>
              {s.this.calls > 0 && <p className="muted">{bold(perCall)}</p>}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
