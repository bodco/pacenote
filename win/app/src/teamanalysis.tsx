// C13 (PB-15 A17, A18): call analysis in the lead's Team tab, the Mac's TeamCallAnalysis and TeamAnalysisAverages.
// Shown only at the organization's lead-view level (`analysis_level` from the core: scores or evidence) and never for
// a private call. A row carries numbers only ("Support 78%"); the colleague's call reads its analysis once, on the
// lead's click (a served read is a "Who viewed" line); Average score by person has one column per standard, people in
// name order, no rank and no mark of the highest or lowest. The rules are the core's (livetips_m0.call_analysis_team).
import { useState, type ReactNode } from "react";
import type { T } from "./i18n";

export type Level = "scores" | "evidence";
export type RowAnalysis = { preset: string; state: string; score: number | null };
type Quote = { quote: string; t: string };
type Crit = { criterion: string; level: number | "na" | null; code: string; explanation?: string; evidence?: Quote[]; better?: string };
export type Shown = { preset: string; state: string; score: number | null; with_evidence: boolean; scores_only: boolean; criteria: Crit[] };
type Cell = { average: number | null; scored: number; unscored: number };
export type Averages = { columns: { preset: string; known: boolean }[]; rows: { id: string; name: string; cells: Record<string, Cell> }[] };

/** The standard's name in the interface language; a key the words do not know is shown as it is. */
export function presetName(t: T, key: string): string {
  const k = `preset.${key}`;
  const v = t(k);
  return v === k ? key : v;
}

/** The row's chip, or null: nothing without a level or for a private call. */
export function chipText(t: T, a: RowAnalysis | null | undefined, level: Level | null | undefined, isPrivate: boolean): string | null {
  if (!level || isPrivate || !a) return null;
  return a.score === null ? t("teamtab.analysis.no_score") : t("teamtab.analysis.chip", { preset: presetName(t, a.preset), n: a.score });
}

function levelText(t: T, l: Crit["level"]): string {
  if (l === 2) return t("analysis.level.met");
  if (l === 1) return t("analysis.level.partly");
  if (l === 0) return t("analysis.level.not_met");
  return l === "na" ? t("analysis.na") : t("analysis.not_observed");
}

function headline(t: T, s: Shown): string {
  if (s.state === "scored" && s.score !== null) return t("analysis.score", { n: s.score });
  if (s.state === "too_short") return t("analysis.too_short");
  if (s.state === "thin_evidence") return t("analysis.thin_evidence");
  if (s.state === "no_applicable") return t("analysis.no_applicable");
  return t("teamtab.analysis.no_score");
}

/** The colleague's analysis, read on the lead's click. `load` is the core's step (`analysis`). */
export function ColleagueAnalysis({ t, load, numbers }: { t: T; load: () => Promise<Shown | null>; numbers?: ReactNode }) {
  const [s, setS] = useState<Shown | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const open = () => { setBusy(true); load().then(setS, () => setS(null)).finally(() => setBusy(false)); };
  return (
    <section aria-labelledby="h-colleague-analysis" data-testid="colleague-analysis">
      <h3 id="h-colleague-analysis">{t("team.sec.analysis")}</h3>
      {numbers}
      {s === undefined ? <button type="button" disabled={busy} onClick={open}>{t("team.sec.analysis")}</button>
        : s === null ? <p className="muted">{t("teamtab.analysis.no_score")}</p> : (
          <>
            <p><b>{presetName(t, s.preset)}</b>: {headline(t, s)}</p>
            {s.scores_only && <p className="muted">{t("teamtab.analysis.scores_only")}</p>}
            <ul className="plain">
              {s.criteria.map((c) => (
                <li key={c.criterion}>
                  {(c as Crit & { name?: string }).name || c.criterion}: {levelText(t, c.level)}{s.with_evidence && c.explanation ? `. ${c.explanation}` : ""}
                  {s.with_evidence && (c.evidence ?? []).map((e, i) => <blockquote key={i}>{e.t ? `${e.t}: ` : ""}{e.quote}</blockquote>)}
                  {s.with_evidence && c.better && <p className="muted">{t("analysis.better")}: {c.better}</p>}
                </li>
              ))}
            </ul>
          </>
        )}
    </section>
  );
}

/** The lead's order: name (the default) or one standard's average, people without one last, ties by name. Kept only
 * while the Overview is open. */
export function sortRows(a: Averages, by: string): Averages["rows"] {
  const named = [...a.rows];
  if (!by || !a.columns.some((c) => c.preset === by)) return named;
  const has = named.filter((r) => r.cells[by]?.average != null);
  const none = named.filter((r) => r.cells[by]?.average == null);
  has.sort((x, y) => (y.cells[by]?.average ?? 0) - (x.cells[by]?.average ?? 0));
  return [...has, ...none];
}

export function AveragesCard({ t, a }: { t: T; a: Averages | null | undefined }) {
  const [by, setBy] = useState("");
  if (!a || a.columns.length === 0) return null;
  return (
    <section aria-labelledby="h-averages" data-testid="team-averages">
      <h3 id="h-averages">{t("teamtab.overview.average")}</h3>
      <table>
        <thead>
          <tr>
            <th><button className="link" onClick={() => setBy("")}>{t("team.col.person")}</button></th>
            {a.columns.map((c) => <th key={c.preset}><button className="link" onClick={() => setBy(c.preset)}>{presetName(t, c.preset)}</button></th>)}
          </tr>
        </thead>
        <tbody>
          {sortRows(a, by).map((r) => (
            <tr key={r.id}>
              <td>{r.name || t("team.someone")}</td>
              {a.columns.map((c) => {
                const cell = r.cells[c.preset];
                return (
                  <td key={c.preset}>
                    {cell && cell.average !== null ? t("teamtab.overview.average_value", { n: cell.average, count: cell.scored }) : t("teamtab.analysis.no_score")}
                    {cell && cell.unscored > 0 && <><br /><span className="muted">{t("teamtab.overview.unscored", { count: cell.unscored })}</span></>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
