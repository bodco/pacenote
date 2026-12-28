// PB-449 (parity E9) and PB-450: Calls in the side menu, the Mac's Daybook Calls screen (DayCalls.swift). A search field
// that finds a call by its name, the project filter, Statistics, then the PM's recorded calls by day, the newest first,
// each row the time, the project's colour and the name (the length and the state of the notes are in its hint; a word
// stands in the row only where the notes are missing). The grouping, the colours, the search and the filter are the
// core's (`pn_day_plan` op calls). The search of the call texts and Ask (Home's old search) stay below, and the week's
// numbers beside the list.
import { useEffect, useRef, useState } from "react";
import { callHint, callsBody, dayName, localView, parseCalls, type CallsView } from "./callsview";
import type { Ctx } from "./ctx";
import { Columns } from "./daybook";
import { colourVars } from "./palette";
import { optional } from "./optional";
import { hideCall, Title } from "./screens";
import { CallSearch, WeekStats } from "./search";

export function CallsScreen({ c, open, goStats, focusSearch }: { c: Ctx; open: (id: string) => void; goStats: () => void; focusSearch?: number }) {
  const { t } = c;
  const searchBox = useRef<HTMLDetailsElement>(null);
  const [q, setQ] = useState("");
  const [project, setProject] = useState("");
  const [core, setCore] = useState<CallsView | null>(null);
  // Search in the side menu or the header: the text search opens and its field takes the keys
  useEffect(() => {
    if (!focusSearch) return;
    if (searchBox.current) searchBox.current.open = true;
    searchBox.current?.querySelector<HTMLInputElement>('input[type="search"]')?.focus();
  }, [focusSearch]);
  useEffect(() => {
    const h = setTimeout(() => {
      optional<unknown>("pn_day_plan", { op: "calls", body: { now: new Date().toISOString(), q, project, calls: callsBody(c.recent) } }).then(
        (r) => setCore(r.available ? parseCalls(r.value) : null),
        (e) => { setCore(null); c.report("problem.day", e); });
    }, q ? 150 : 0);
    return () => clearTimeout(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.recent, q, project]);
  const now = new Date();
  const view = core ?? localView(c.recent, q, now);
  const filtered = !!q.trim() || !!project;
  return (
    <main className="screen wide" aria-labelledby="h">
      <Title id="h">{t("day.nav.calls")}</Title>
      <Columns
        main={<>
          <div className="day-bar" role="group" aria-label={t("past.find")}>
            <span className="day-search">
              <input type="search" data-testid="calls-find" placeholder={t("past.find")} aria-label={t("past.find")} value={q} onChange={(e) => setQ(e.target.value)} />
              {q && <button type="button" className="link" aria-label={t("past.clear")} title={t("past.clear")} onClick={() => setQ("")}>×</button>}
            </span>
            {view.projects.length > 1 && (
              <select aria-label={t("proj.filter.help")} title={t("proj.filter.help")} value={project} onChange={(e) => setProject(e.target.value)}>
                <option value="">{t("proj.filter.all")}</option>
                {view.projects.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
              </select>
            )}
            <button type="button" title={t("home.week.detailsTitle")} onClick={goStats}>{t("day.stats.open")}</button>
          </div>
          {filtered && <p><button type="button" className="link" onClick={() => { setQ(""); setProject(""); }}>{t("past.clear")}</button></p>}
          {view.shown === 0 && <p className="muted" data-testid="recent-empty">{t(view.total === 0 ? "home.recent.empty" : "past.none")}</p>}
          {view.days.map((d) => (
            <section key={d.day} className="day-group" data-testid={"day-" + d.day} aria-labelledby={"dg-" + d.day}>
              <h2 id={"dg-" + d.day}>{dayName(d, t, c.lang, now)}</h2>
              <ul className="day-rows">
                {d.calls.map((r) => (
                  <li key={r.id} className="day-row">
                    <button type="button" className="day-main" data-testid={"call-" + r.id} style={colourVars(r.slot)} title={callHint(r, t)}
                      aria-label={t("home.recent.open", { title: r.title })} onClick={() => open(r.id)}>
                      <span className="day-sq" data-proj={r.slot !== null ? "" : undefined} aria-hidden="true" />
                      <span className="day-time">{r.time ?? ""}</span>
                      <span className="day-name">{r.title}</span>
                      {!r.hasNotes && <span className="day-note">{t("home.recent.noNotes")}</span>}
                    </button>
                    <button type="button" className="link" data-testid={"hide-" + r.id} onClick={() => hideCall(c, r.id)}>{t("home.recent.hide")}</button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <details ref={searchBox} className="day-more">
            <summary>{t("home.search.title")}</summary>
            <CallSearch c={c} open={open} />
          </details>
        </>}
        side={<WeekStats c={c} openStats={goStats} />}
      />
    </main>
  );
}
