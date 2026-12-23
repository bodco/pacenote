// Home, slice 3 (W10): This week (calls, minutes, tips shown, from the recent list) and the search across the calls
// (the core's word match over the transcripts and their notes, nothing sent).
import { useState } from "react";
import type { Ctx } from "./ctx";
import { answerOf, hitsOf, weekStats, type Answer, type Hit } from "./history";
import { optional } from "./optional";
import { ProblemText } from "./screens";
import { allow } from "./gate";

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
    if (q.trim().length < 3) return;
    allow("search").then((ok) => ok && runNow(), () => runNow());
  };
  const runNow = () => {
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
  // W15 (C6): Ask, the call memory's question in plain words (Claude answers with one quote from the calls)
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [asking, setAsking] = useState(false);
  // G3: Ask is the Mac's call memory window, closed with the search by the same module (MemoryWindow.show)
  const ask = () => {
    if (q.trim().length < 3) return;
    allow("search").then((ok) => ok && askNow(), () => askNow());
  };
  const askNow = () => {
    const words = q.trim();
    if (words.length < 3) return;
    setAsking(true);
    setAnswer(null);
    optional<unknown>("pn_calls_ask", { q: words, lang: c.lang }).then(
      (r) => { if (r.available) setAnswer(answerOf(r.value)); },
      (e) => setAnswer({ ok: false, found: false, answer: "", quote: "", id: "", t: "", title: "", date: "", error: e == null ? "" : String(e) }),
    ).finally(() => setAsking(false));
  };
  return (
    <section aria-labelledby="h-search">
      <h2 id="h-search">{t("home.search.title")}</h2>
      <form className="row" role="search" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <input type="search" aria-label={t("home.search.label")} placeholder={t("home.search.placeholder")} value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" disabled={busy || q.trim().length < 3}>{busy ? t("home.search.busy") : t("home.search.go")}</button>
        <button type="button" disabled={asking || q.trim().length < 3} onClick={ask}>{asking ? t("memory.searching") : t("memory.ask")}</button>
      </form>
      <p className="muted">{t("w15.memory.note")}</p>
      {answer && (
        <div className="card" aria-live="polite" data-testid="memory-answer">
          {!answer.ok ? <ProblemText t={t} what="problem.memory" detail={answer.error ?? ""} testId="memory-error" />
            : !answer.found ? <p className="muted">{answer.answer || t("memory.notFound")}</p> : (
              <>
                <p>{answer.answer}</p>
                {answer.quote && <blockquote>{answer.quote}</blockquote>}
                {answer.id && (
                  <button type="button" className="link" onClick={() => open(answer.id)}>
                    {(c.recent.find((r) => r.id === answer.id)?.title || answer.title)}, {answer.date}{answer.t ? ` ${answer.t}` : ""}
                  </button>
                )}
              </>
            )}
        </div>
      )}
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
