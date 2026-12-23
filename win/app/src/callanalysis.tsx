// W15 (parity C13, own analysis): the call page's Analysis, the Mac's CallAnalysisSectionView. The call is analyzed
// against a standard on a click (Analyse with...), on the person's own AI (the key or Claude Code); the runs live in
// <stem>.analysis.json with the call. The job and its rules are the core's (`pn_call_analysis`,
// livetips_m0.call_analysis_run). C13: Sales takes the call's method, Delete analysis takes every run of the call, and
// "Analyze each call after it ends" is the person's after-call switch (analysisAuto in settings.json; unset, the
// organization decides).
import { useEffect, useState } from "react";
import type { T } from "./i18n";
import { optional } from "./optional";

type Crit = { criterion: string; name: string; level: number | string; explanation: string; evidence: { quote: string; t: string }[]; better: string };
export type AnalysisRun = { id: string; at: string; preset: string; preset_name: string; for_me_only: boolean; state: string; score: number | null;
  summary: string; went_well: string[]; next_time: string[]; criteria: Crit[] };
export type AnalysisView = { runs: AnalysisRun[]; presets: { key: string; name: string; needs_method: boolean }[]; default: string;
  too_short: boolean; unreadable: boolean; code?: string; why?: string; auto?: boolean; auto_setting?: boolean | null };

export function analysisOf(v: unknown): AnalysisView | null {
  if (!v || typeof v !== "object") return null;
  const o = v as Partial<AnalysisView>;
  return { runs: Array.isArray(o.runs) ? o.runs : [], presets: Array.isArray(o.presets) ? o.presets : [], default: String(o.default ?? "regular"),
    too_short: !!o.too_short, unreadable: !!o.unreadable, code: o.code, why: o.why,
    auto: typeof o.auto === "boolean" ? o.auto : undefined, auto_setting: typeof o.auto_setting === "boolean" ? o.auto_setting : null };
}

function level(t: T, l: number | string): string {
  if (l === 2) return t("analysis.level.met");
  if (l === 1) return t("analysis.level.partly");
  if (l === 0) return t("analysis.level.not_met");
  return l === "na" ? t("analysis.na") : t("analysis.not_observed");
}

function outcome(t: T, a: AnalysisView): string {
  switch (a.code) {
    case undefined: case "ok": return "";
    case "too_short": return t("analysis.too_short");
    case "deleted": return "";
    case "running": return t("analysiswin.running_wait");
    case "no_method_criteria": return t("analysiswin.no_method");
    case "key_rejected": case "no_credit": case "route_failed": return a.why ? t("analysis.failed", { why: a.why }) : t("analysis.failed_plain");
    default: return t("analysis.failed_plain");
  }
}

export function CallAnalysis({ t, id, report }: { t: T; id: string; report: (what: string, e: unknown) => void }) {
  const [a, setA] = useState<AnalysisView | null>(null);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState("");
  const [shown, setShown] = useState(0);
  useEffect(() => {
    optional<unknown>("pn_call_analysis", { id, op: "view" }).then((r) => { if (r.available) setA(analysisOf(r.value)); }, () => {});
  }, [id]);
  if (!a) return null;
  const start = (preset?: string) => {
    setBusy(true);
    optional<unknown>("pn_call_analysis", { id, op: "run", preset: preset ?? null }).then(
      (r) => { if (r.available) { setA(analysisOf(r.value)); setShown(0); } },
      (e) => report("problem.analysis", e),
    ).finally(() => setBusy(false));
  };
  const remove = () => {
    if (!window.confirm(t("analysiswin.delete.confirm"))) return;
    setBusy(true);
    optional<unknown>("pn_call_analysis", { id, op: "delete" }).then(
      (r) => { if (r.available) { setA(analysisOf(r.value)); setShown(0); } },
      (e) => report("problem.analysis", e),
    ).finally(() => setBusy(false));
  };
  const setAuto = (on: boolean) => {
    optional<{ settings?: { analysisAuto?: boolean | null } }>("pn_settings_set", { patch: { analysisAuto: on } }).then(
      (r) => { if (r.available) setA((x) => (x ? { ...x, auto: on, auto_setting: on } : x)); },
      (e) => report("problem.analysis", e),
    );
  };
  const run = a.runs[shown];
  const choices = a.presets;
  const msg = outcome(t, a);
  return (
    <section aria-labelledby="h-analysis" data-testid="analysis">
      <h3 id="h-analysis">{t("analysis.title")}</h3>
      {busy && <p className="muted" aria-live="polite">{t("analysis.running")}</p>}
      {msg && <p className="muted" role="status" data-testid="analysis-outcome">{msg}</p>}
      {!run && !busy && (a.too_short ? <p className="muted">{t("analysis.too_short")}</p> : <p className="muted">{t("analysis.sees_none")}</p>)}
      {run && (
        <div data-testid="analysis-run">
          {a.runs.length > 1 && (
            <label>{t("analysis.runs")}{" "}
              <select value={shown} onChange={(e) => setShown(Number(e.target.value))}>
                {a.runs.map((r, i) => (
                  <option key={r.id} value={i}>{t(r.for_me_only ? "analysis.run_label.for_me" : "analysis.run_label", { preset: r.preset_name, time: r.at.slice(0, 16).replace("T", " ") })}</option>
                ))}
              </select>
            </label>
          )}
          <p>{t("analysis.preset", { preset: run.preset_name })}{run.for_me_only ? `, ${t("analysis.for_me")}` : ""}</p>
          <p><b>{run.state === "scored" && run.score !== null ? t("analysis.score", { n: run.score }) : run.state === "too_short" ? t("analysis.too_short")
            : run.state === "thin_evidence" ? t("analysis.thin_evidence") : run.state === "no_applicable" ? t("analysis.no_applicable") : ""}</b></p>
          {run.summary && <p>{run.summary}</p>}
          {run.went_well.length > 0 && <p><b>{t("analysis.went_well")}:</b> {run.went_well.join(", ")}</p>}
          {run.next_time.length > 0 && <p><b>{t("analysis.next_time")}:</b> {run.next_time.join(", ")}</p>}
          <ul className="plain">
            {run.criteria.map((c) => (
              <li key={c.criterion}>
                <b>{c.name}</b>: {level(t, c.level)}{c.explanation ? `. ${c.explanation}` : ""}
                {c.evidence.map((e, i) => <blockquote key={i}>{t("analysis.evidence", { t: e.t })}: {e.quote}</blockquote>)}
                {c.better && <p className="muted">{t("analysis.better")}: {c.better}</p>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!a.unreadable && !a.too_short && (
        <p className="row">
          <button type="button" disabled={busy} onClick={() => start(pick || undefined)}>{run ? t("analysis.again") : t("analysis.run_with")}</button>
          <select aria-label={t("analysis.title")} value={pick || a.default} onChange={(e) => setPick(e.target.value)}>
            {choices.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
          </select>
          {a.runs.length > 0 && <button type="button" disabled={busy} data-testid="analysis-delete" onClick={remove}>{t("analysis.delete")}</button>}
        </p>
      )}
      {a.auto !== undefined && (
        <p>
          <label>
            <input type="checkbox" checked={a.auto} data-testid="analysis-auto" onChange={(e) => setAuto(e.target.checked)} /> {t("analysis.auto")}
          </label>
          <br /><span className="muted">{t("analysis.auto.help")}</span>
        </p>
      )}
    </section>
  );
}
