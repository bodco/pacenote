// W15 (parity E3): the Statistics screen behind Home > This week (the Mac's StatsScreen.swift). The numbers come from
// the core (`pn_stats`, livetips_m0.call_stats); this file only words and draws them, with the Mac's own strings.
import { useEffect, useState } from "react";
import type { Ctx } from "./ctx";
import { optional } from "./optional";

export type Stats = {
  range: { start: string; end: string };
  period: { start: string; end: string; kind: "day" | "week" | "month" | "period" };
  this: { calls: number; minutes: number; prepared: number };
  prev: { calls: number; minutes: number };
  busiest: { date: string; minutes: number; calls: number } | null;
  bars: { date: string; minutes: number; calls: number }[];
  calls: { id: string; title: string; date: string; time: string | null; minutes: number; prepared: boolean; sales: boolean }[];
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

export function StatsScreen({ c, back, open }: { c: Ctx; back: () => void; open: (id: string) => void }) {
  const { t, lang } = c;
  const [period, setPeriod] = useState<Period>("week");
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [day, setDay] = useState<string | null>(null);
  const [sales, setSales] = useState(false);
  const [s, setS] = useState<Stats | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const args = { period, from: period === "custom" ? from : null, to: period === "custom" ? to : null, day, sales };
    optional<Stats>("pn_stats", args).then((r) => { if (r.available) { setS(r.value); setErr(null); } }, (e) => setErr(String(e)));
  }, [period, from, to, day, sales]);
  const pick = (p: Period) => { setPeriod(p); setDay(null); };
  const max = Math.max(1, ...(s?.bars.map((b) => b.minutes) ?? [1]));
  const fmtDay = (d: string) => new Date(d + "T12:00:00").toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { weekday: "short", day: "numeric" });
  return (
    <section className="stats-screen" aria-labelledby="h-stats" data-testid="stats">
      <p><button className="link" onClick={back}>{t("nav.home")}</button></p>
      <h2 id="h-stats">{t("stats.title")}</h2>
      <div className="row" role="group" aria-label={t("stats.period")}>
        {PERIODS.map((p) => (
          <button key={p} aria-pressed={period === p} className={period === p ? "primary" : ""} onClick={() => pick(p)}>{t(`stats.period.${p}`)}</button>
        ))}
        <label><input type="checkbox" checked={sales} onChange={(e) => setSales(e.target.checked)} /> {t("stats.salesOnly")}</label>
      </div>
      {period === "custom" && (
        <div className="row">
          <label>{t("stats.from")} <input type="date" value={from} onChange={(e) => { setFrom(e.target.value); setDay(null); }} /></label>
          <label>{t("stats.to")} <input type="date" value={to} onChange={(e) => { setTo(e.target.value); setDay(null); }} /></label>
        </div>
      )}
      {err && <p className="bad" role="alert">{err}</p>}
      {!s ? null : (
        <>
          <p className="muted">{t(`stats.compared.${s.period.kind}`)}</p>
          <dl className="kpis">
            {kpis(t, s, lang).map((k) => (
              <div key={k.label} className="kpi">
                <dt>{k.label}</dt>
                <dd><strong className="big">{k.n}</strong>{k.unit}<br /><span className="muted">{k.sub}</span></dd>
              </div>
            ))}
          </dl>
          <h3>{t("stats.byDay")}</h3>
          <div className="bars" role="list" aria-label={t("stats.byDay")}>
            {s.bars.map((b) => (
              <button
                key={b.date}
                role="listitem"
                className={"daybar" + (day === b.date ? " on" : "")}
                aria-pressed={day === b.date}
                aria-label={`${fmtDay(b.date)}: ${hmText(t, b.minutes)}, ${t("stats.calls")} ${b.calls}`}
                onClick={() => setDay(day === b.date ? null : b.date)}
              >
                <span className="fill" style={{ height: `${Math.round((b.minutes / max) * 100)}%` }} />
                <span className="lbl">{fmtDay(b.date)}</span>
              </button>
            ))}
          </div>
          {day && <p className="muted">{t("stats.dayNote", { day: fmtDay(day) })}</p>}
          <h3>{day ? t("stats.inSelection") : t("stats.calls")}</h3>
          {s.calls.length === 0 ? <p className="muted">{t("stats.empty")}</p> : (
            <ul className="calls">
              {s.calls.map((r) => (
                <li key={r.id}>
                  <button className="link" onClick={() => open(r.id)}>{r.title || r.id}</button>{" "}
                  <span className="muted">{fmtDay(r.date)}{r.time ? " " + r.time : ""} · {hmText(t, r.minutes)}</span>
                </li>
              ))}
            </ul>
          )}
          <h3>{t("stats.quality")}</h3>
          {s.this.calls === 0 ? <p className="muted">{t("stats.empty")}</p> : (
            <>
              <dl className="stats">
                <dt>{t("stats.talkShare")}</dt><dd>{s.quality.talk_share === null ? "-" : `${Math.round(s.quality.talk_share * 100)}%`} <span className="muted">{t("stats.talkShare.sub")}</span></dd>
                <dt>{t("stats.noDecision")}</dt><dd>{s.quality.no_decision} <span className="muted">{t("stats.noDecision.sub", { n: s.this.calls })}</span></dd>
                <dt>{t("stats.unanswered")}</dt><dd>{s.quality.unanswered} <span className="muted">{t("stats.unanswered.sub")}</span></dd>
              </dl>
              <p>{bold(t("stats.perCall", { a: decimal(s.quality.per_call_prepared, lang), b: decimal(s.quality.per_call_unprepared, lang) }))}</p>
            </>
          )}
          <h3>{t(`stats.short.${s.period.kind}`)}</h3>
          <dl className="stats">
            {s.short.average !== null && <><dt>{t("stats.average")}</dt><dd>{hmText(t, s.short.average)}</dd></>}
            {s.short.longest && <><dt>{t("stats.longest")}</dt><dd>{s.short.longest.title}, {hmText(t, s.short.longest.minutes)}</dd></>}
            {s.short.sales > 0 && (
              <><dt>{t("stats.salesOnly")}</dt><dd>{s.short.sales}{s.short.sales_known ? " · " + t("stats.salesKnown", { method: s.short.sales_known.method || "BANT", k: s.short.sales_known.known, n: s.short.sales_known.total }) : ""}</dd></>
            )}
          </dl>
          <h3>{t("stats.aiMonth")}</h3>
          <dl className="stats">
            <dt>{t("stats.apiSpend")}</dt>
            <dd>{s.ai.cap > 0 ? t("stats.spendOf", { spent: `$${s.ai.spent.toFixed(2)}`, cap: `$${s.ai.cap.toFixed(0)}` }) : `$${s.ai.spent.toFixed(2)}`}</dd>
          </dl>
        </>
      )}
    </section>
  );
}
