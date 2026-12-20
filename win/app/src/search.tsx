// Home, slice 3 (W10): This week (calls, minutes, tips shown, from the recent list) and the search across the calls
// (the core's word match over the transcripts and their notes, nothing sent).
import { useState } from "react";
import type { Ctx } from "./ctx";
import { hitsOf, weekStats, type Hit } from "./history";
import { optional } from "./optional";
import { ProblemText } from "./screens";

export function WeekStats({ c, today, openStats }: { c: Ctx; today?: Date; openStats?: () => void }) {
  const { t } = c;
  const w = weekStats(c.recent, today ?? new Date());
  if (!c.recent.length) return null;
  return (
    <section className="card" aria-labelledby="h-week" data-testid="week">
      <h2 id="h-week">{t("home.week.title")}</h2>
      <dl className="stats">
        <dt>{t("home.week.calls")}</dt><dd>{w.calls}</dd>
        <dt>{t("home.week.minutes")}</dt><dd>{w.minutes}</dd>
        <dt>{t("home.week.tips")}</dt><dd>{w.tips}</dd>
      </dl>
      {openStats && <p><button className="link" onClick={openStats}>{t("stats.title")}</button></p>}
    </section>
  );
}

export function CallSearch({ c, open }: { c: Ctx; open: (id: string) => void }) {
  const { t } = c;
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [state, setState] = useState<"idle" | "unavailable" | "error">("idle");
  const [err, setErr] = useState<string | null>(null);
  const run = () => {
    const words = q.trim();
    if (words.length < 3) return;
    setBusy(true);
    setState("idle");
    optional<unknown>("pn_calls_search", { q: words }).then(
      (r) => { if (r.available) setHits(hitsOf(r.value)); else { setHits(null); setState("unavailable"); } },
      (e) => { setHits(null); setErr(e == null ? "" : String(e)); setState("error"); },
    ).finally(() => setBusy(false));
  };
  const title = (h: Hit) => c.recent.find((r) => r.id === h.id)?.title || h.title;
  return (
    <section aria-labelledby="h-search">
      <h2 id="h-search">{t("home.search.title")}</h2>
      <form className="row" role="search" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <input type="search" aria-label={t("home.search.label")} placeholder={t("home.search.placeholder")} value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" disabled={busy || q.trim().length < 3}>{busy ? t("home.search.busy") : t("home.search.go")}</button>
      </form>
      <div aria-live="polite">
        {state === "unavailable" && <p className="muted">{t("app.unavailable")}</p>}
        {state === "error" && <ProblemText t={t} what="problem.search" detail={err} testId="search-error" />}
        {hits && hits.length === 0 && <p className="muted" data-testid="search-none">{t("home.search.none")}</p>}
      </div>
      {hits && hits.length > 0 && (
        <ul className="calls" data-testid="search-hits">
          {hits.map((h, i) => (
            <li key={`${h.id}-${h.t}-${i}`}>
              <button className="callrow" aria-label={t("home.search.open", { title: title(h) })} onClick={() => open(h.id)}>
                <span className="ctitle">{title(h)}</span>
                <span className="muted">{h.date}{h.t ? ` ${h.t}` : ` ${t("home.search.inNotes")}`}</span>
                <span className="snippet">{h.text}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
