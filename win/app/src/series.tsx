// W15 (parity D13, PB-109): "Series" on the call page, the Mac's series picker. The name, the calls in the series
// (open one, take one out), suggestions and every other call of the project with a search box. Nothing is added
// without the PM's click; the book and its rules are the core's (`pn_series`, livetips_m0.call_series).
import { useEffect, useState } from "react";
import type { T } from "./i18n";
import { optional } from "./optional";
import { allow } from "./gate";

type Row = { id: string; title: string; date: string; time: string };
export type SeriesView = { id: string; name: string; manual: boolean; project: string; members: Row[]; suggested: Row[]; earlier: Row[] };

const rows = (v: unknown): Row[] => (Array.isArray(v) ? v : []).map((x) => {
  const o = (x && typeof x === "object" ? x : {}) as Record<string, unknown>;
  return { id: String(o.id ?? ""), title: String(o.title ?? ""), date: String(o.date ?? ""), time: String(o.time ?? "") };
}).filter((r) => r.id);

export function seriesOf(v: unknown): SeriesView | null {
  if (!v || typeof v !== "object") return null;
  const o = v as Record<string, unknown>;
  if (o.ok === false) return null;
  return { id: String(o.id ?? ""), name: String(o.name ?? ""), manual: !!o.manual, project: String(o.project ?? ""),
    members: rows(o.members), suggested: rows(o.suggested), earlier: rows(o.earlier) };
}

/** `openPage` (PB-450) opens the page of the series (seriespage.tsx), the Mac's Series button of the call page. */
export function SeriesPanel({ t, id, open, report, openPage }: { t: T; id: string; open: (id: string) => void; report: (what: string, e: unknown) => void; openPage?: () => void }) {
  const [s, setS] = useState<SeriesView | null>(null);
  const [picking, setPicking] = useState(false);
  const [q, setQ] = useState("");
  const [name, setName] = useState("");
  // G3: changing a series needs the plan's call series (viewing stays open)
  const run = (op: string, args: Record<string, unknown> = {}) =>
    (op === "view" ? Promise.resolve(true) : allow("series")).then((ok) => ok ? optional<unknown>("pn_series", { op, id, ...args }) : { available: false as const }).then((r) => {
      if (!r.available) return;
      const v = seriesOf(r.value);
      setS(v);
      if (v && op !== "view") setName(v.name);
    }, (e) => report("problem.series", e));
  useEffect(() => {
    optional<unknown>("pn_series", { op: "view", id, q: "" }).then((r) => { if (r.available) { const v = seriesOf(r.value); setS(v); setName(v?.name ?? ""); } }, () => {});
  }, [id]);
  useEffect(() => {
    if (!picking) return;
    const h = setTimeout(() => run("view", { q }), 250);
    return () => clearTimeout(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, picking]);
  if (!s) return null;
  const line = (r: Row) => `${r.title}, ${r.date} ${r.time}`;
  const others = s.members.filter((m) => m.id !== id);
  return (
    <section aria-labelledby="h-series" data-testid="series">
      <h3 id="h-series">{s.manual ? t("seriesPick.linkNamed", { name: s.name }) : t("call.page.series", { n: s.members.length })}</h3>
      {others.length > 0 && (
        <ul className="plain">
          {others.map((m) => (
            <li key={m.id}><button type="button" className="link" onClick={() => open(m.id)}>{line(m)}</button></li>
          ))}
        </ul>
      )}
      {openPage && <button type="button" data-testid="series-open" onClick={openPage}>{t("series.open")}</button>}{" "}
      {!picking && <button type="button" title={t("page.seriesPick.help")} onClick={() => setPicking(true)}>{t("page.seriesPick")}</button>}
      {picking && (
        <div className="card" data-testid="series-picker">
          <p className="muted">{t("seriesPick.hint", { project: s.project })}</p>
          <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) run("rename", { name }); }}>
            <input aria-label={t("seriesPick.name")} placeholder={t("seriesPick.name")} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
            <button type="submit" disabled={!name.trim()}>{t("seriesPick.rename")}</button>
          </form>
          <h4>{t("seriesPick.in", { n: s.members.length })}</h4>
          {s.members.length === 0 && <p className="muted">{t("seriesPick.none")}</p>}
          <ul className="plain">
            {s.members.map((m) => (
              <li key={m.id} className="row"><span>{line(m)}</span>
                <button type="button" aria-label={`${t("seriesPick.takeOut")}: ${line(m)}`} onClick={() => run("take_out", { call: m.id })}>{t("seriesPick.takeOut")}</button></li>
            ))}
          </ul>
          {s.suggested.length > 0 && (
            <>
              <h4>{t("seriesPick.suggested")}</h4>
              <ul className="plain">
                {s.suggested.map((m) => (
                  <li key={m.id} className="row"><span>{line(m)}</span>
                    <button type="button" aria-label={`${t("seriesPick.add")}: ${line(m)}`} onClick={() => run("add", { call: m.id })}>{t("seriesPick.add")}</button></li>
                ))}
              </ul>
            </>
          )}
          <h4>{t("seriesPick.earlier")}</h4>
          <input type="search" aria-label={t("seriesPick.search")} placeholder={t("seriesPick.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          {s.earlier.length === 0 && <p className="muted">{t("seriesPick.noCalls")}</p>}
          <ul className="plain">
            {s.earlier.map((m) => (
              <li key={m.id} className="row"><span>{line(m)}</span>
                <button type="button" aria-label={`${t("seriesPick.add")}: ${line(m)}`} onClick={() => run("add", { call: m.id })}>{t("seriesPick.add")}</button></li>
            ))}
          </ul>
          <button type="button" className="primary" onClick={() => { setPicking(false); setQ(""); }}>{t("seriesPick.done")}</button>
        </div>
      )}
    </section>
  );
}
