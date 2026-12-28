// W13 (parity D5, D6): the Meeting Sheet after a preparation. Sheet: the blocks and their facts, edited in place
// (the core's SheetEdit saves the whole sheet and checks the readiness again). Readiness: the gaps and their quick
// actions. Brief: read and correct the brief the call takes (checklist ticks, the whole text). Versions: use an
// earlier build. The freshness line says how old the brief is and how many files changed since; Refresh never runs
// by itself.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { Markdown } from "./markdown";
import { askPull } from "./pulled";
import { SheetExport } from "./sheetexport";
import { OrgCardChangedLine } from "./orgctx";
import { setPrepared, type Prepared } from "./prep";
import {
  ageText, checklist, dayOfBase, hiddenBlocks, readinessText, shownBlocks, type Fresh, type Gap, type Sheet,
} from "./sheet";

type Tab = "sheet" | "readiness" | "brief" | "versions" | "export";

export function SheetView({ c, prepared, refresh, busy, joins = true }: { c: Ctx; prepared: Prepared; refresh: (o?: Record<string, unknown>) => void; busy: boolean; joins?: boolean }) {
  const { t } = c;
  const [tab, setTab] = useState<Tab>(prepared.sheet ? "sheet" : "brief");
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [versions, setVersions] = useState<number[]>([]);
  const [fresh, setFresh] = useState<Fresh | null>(null);

  const load = () => {
    if (!prepared.sheet) return;
    invoke<{ sheet: Sheet; versions: number[]; brief: string | null }>("pn_sheet", { cmd: "view", req: { sheet: prepared.sheet } }).then((v) => {
      setSheet(v.sheet);
      setVersions(v.versions);
      if (v.brief != null && v.brief !== prepared.brief) setPrepared({ ...prepared, brief: v.brief, readiness: v.sheet.readiness ?? null });
    }, (e) => c.report("problem.sheet", e));
  };
  useEffect(() => askPull(), []);
  useEffect(load, [prepared.sheet]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!prepared.base) return;
    invoke<Fresh>("pn_brief", { cmd: "check", base: prepared.base, day: dayOfBase(prepared.base) }).then(setFresh, () => setFresh(null));
  }, [prepared.base, prepared.brief]);

  const edit = (op: Record<string, unknown>) =>
    invoke<{ changed: boolean; sheet: Sheet }>("pn_sheet", { cmd: "edit", req: { sheet: prepared.sheet, op } }).then((r) => {
      if (r.changed) {
        setSheet(r.sheet);
        load();
      }
    }, (e) => c.report("problem.sheet", e));

  const age = ageText(t, fresh);
  const tabs: Tab[] = prepared.sheet ? ["sheet", "readiness", "brief", "versions", "export"] : ["brief"];
  return (
    <div className="sheet" data-testid="sheet-view">
      <OrgCardChangedLine t={t} root={prepared.base.replace(/[\\/]live[\\/].*$/, "")} />
      <p className={fresh?.stale || !joins ? "note" : "muted"} data-testid="prep-joins">
        {joins ? t("prep.joins", { title: prepared.title }) : t("prep.otherTitle", { title: prepared.title })}
        {prepared.readiness ? ` ${readinessText(t, prepared.readiness)}.` : ""}
        {prepared.reused ? ` ${t("sheet.reused")}` : ""}
        {prepared.costUsd != null && prepared.costUsd > 0 ? ` ${t("prep.cost", { usd: prepared.costUsd.toFixed(2) })}` : ""}
        {age ? ` ${age}.` : ""}
        {" "}<button type="button" className="link" disabled={busy || c.inCall} onClick={() => refresh()} data-testid="refresh">{t("fresh.refresh")}</button>
      </p>
      <div className="tabs row" role="tablist">
        {tabs.map((x) => <button key={x} type="button" role="tab" aria-selected={tab === x} className={tab === x ? "primary" : ""} onClick={() => setTab(x)}>{t(`sheet.tab.${x}`)}</button>)}
      </div>
      {tab === "sheet" && sheet && <Blocks c={c} sheet={sheet} edit={edit} />}
      {tab === "readiness" && sheet && <ReadinessTab c={c} sheet={sheet} edit={edit} findAgain={(g) => refresh({ options: { find_again: [g.id] } })} busy={busy} />}
      {tab === "brief" && <BriefTab c={c} prepared={prepared} />}
      {tab === "export" && sheet && prepared.sheet && <SheetExport c={c} path={prepared.sheet} sheet={sheet} />}
      {tab === "versions" && (
        <ul className="plain" data-testid="versions">
          {versions.length === 0 && <li className="muted">{t("sheet.versions.none")}</li>}
          {versions.slice().reverse().map((n) => (
            <li key={n} className="row">{t("sheet.versions.n", { n })}
              <button type="button" disabled={c.inCall} onClick={() => invoke("pn_sheet", { cmd: "version", req: { sheet: prepared.sheet, n } }).then(load, (e) => c.report("problem.sheet", e))}>{t("sheet.versions.use")}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Blocks({ c, sheet, edit }: { c: Ctx; sheet: Sheet; edit: (op: Record<string, unknown>) => void }) {
  const { t } = c;
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [adding, setAdding] = useState<{ block: string; text: string } | null>(null);
  const shown = shownBlocks(sheet);
  return (
    <div data-testid="blocks">
      {shown.map((b, i) => (
        <section key={b.id} className="block" aria-label={b.title}>
          <div className="row">
            <h3>{b.title}</h3>
            <button type="button" className="link" disabled={i === 0} onClick={() => edit({ op: "block", block: b.id, action: "up" })}>{t("sheet.block.up")}</button>
            <button type="button" className="link" disabled={i === shown.length - 1} onClick={() => edit({ op: "block", block: b.id, action: "down" })}>{t("sheet.block.down")}</button>
            <button type="button" className="link" onClick={() => edit({ op: "block", block: b.id, action: "hide" })}>{t("sheet.block.hide")}</button>
          </div>
          {b.facts.length === 0 && <p className="muted">{t("sheet.block.empty")}</p>}
          <ul className="plain">
            {b.facts.map((f) => (
              <li key={f.id} className={`fact ${f.status}`}>
                {editing?.id === f.id ? (
                  <form className="row" onSubmit={(e) => { e.preventDefault(); edit({ op: "edit_fact", fact: f.id, text: editing.text }); setEditing(null); }}>
                    <input autoFocus aria-label={t("sheet.fact.edit")} value={editing.text} onChange={(e) => setEditing({ id: f.id, text: e.target.value })}
                      onKeyDown={(e) => { if (e.key === "Escape") setEditing(null); }} />
                    <button type="submit">{t("common.save")}</button>
                  </form>
                ) : (
                  <>
                    {f.label ? <b>{f.label}: </b> : null}
                    <button type="button" className="factText" title={t("sheet.fact.edit")} onClick={() => setEditing({ id: f.id, text: f.text })}>{f.text}</button>
                    {f.status !== "found" && f.status !== "edited" ? <span className="tag">{t(`sheet.status.${f.status}`)}</span> : null}
                    {f.status === "conflict" && (f.conflict_with ?? []).length > 0 && (
                      <>
                        <button type="button" className="link" onClick={() => edit({ op: "settle", fact: f.id, keep: f.id })}>{t("sheet.conflict.use")}</button>
                        <button type="button" className="link" onClick={() => edit({ op: "settle", fact: f.id, question: t("sheet.conflict.question", { fact: f.text }) })}>{t("sheet.conflict.both")}</button>
                      </>
                    )}
                    <button type="button" className="link" aria-label={t("sheet.fact.delete")} onClick={() => edit({ op: "delete_fact", fact: f.id })}>{t("app.remove")}</button>
                  </>
                )}
              </li>
            ))}
          </ul>
          {adding?.block === b.type ? (
            <form className="row" onSubmit={(e) => { e.preventDefault(); edit({ op: "add_fact", block: b.type, text: adding.text }); setAdding(null); }}>
              <input autoFocus aria-label={t("sheet.fact.add")} value={adding.text} onChange={(e) => setAdding({ block: b.type, text: e.target.value })} />
              <button type="submit">{t("common.save")}</button>
            </form>
          ) : (
            <button type="button" className="link" onClick={() => setAdding({ block: b.type, text: "" })}>{t("sheet.fact.add")}</button>
          )}
        </section>
      ))}
      {hiddenBlocks(sheet).length > 0 && (
        <p className="muted">{t("sheet.hidden")}{" "}
          {hiddenBlocks(sheet).map((b) => <button key={b.id} type="button" className="link" onClick={() => edit({ op: "block", block: b.id, action: "show" })}>{b.title}</button>)}
        </p>
      )}
    </div>
  );
}

function ReadinessTab({ c, sheet, edit, findAgain, busy }: { c: Ctx; sheet: Sheet; edit: (op: Record<string, unknown>) => void; findAgain: (g: Gap) => void; busy: boolean }) {
  const { t } = c;
  const gaps = sheet.readiness?.gaps ?? [];
  return (
    <div data-testid="readiness">
      <p><b>{readinessText(t, sheet.readiness)}</b></p>
      {gaps.length === 0 && <p className="muted">{t("sheet.gaps.none")}</p>}
      <ul className="plain">
        {gaps.map((g) => (
          <li key={g.id} className={g.severity === "blocker" ? "warn" : ""}>
            {g.text}{" "}
            <button type="button" className="link" onClick={() => edit({ op: "gap", gap: g.id, action: "add_question" })}>{t("sheet.gap.add_question")}</button>{" "}
            {g.fact && <><button type="button" className="link" onClick={() => edit({ op: "gap", gap: g.id, action: "mark_checked" })}>{t("sheet.gap.mark_checked")}</button>{" "}</>}
            <button type="button" className="link" disabled={busy || c.inCall} onClick={() => findAgain(g)}>{t("sheet.gap.find_again")}</button>{" "}
            <button type="button" className="link" onClick={() => edit({ op: "gap", gap: g.id, action: "drop_check" })}>{t("sheet.gap.drop_check")}</button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Read and correct the preparation (PrepDoc): the brief as text, its checklist ticked here, or the whole text edited. */
function BriefTab({ c, prepared }: { c: Ctx; prepared: Prepared }) {
  const { t } = c;
  const [all, setAll] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const boxes = checklist(prepared.brief);
  const toggle = (line: number) =>
    invoke("pn_brief", { cmd: "toggle", base: prepared.base, line }).then(() => {
      const ls = prepared.brief.split("\n");
      ls[line] = (ls[line] ?? "").replace(/\[( |x|X)\]/, (m) => (m === "[ ]" ? "[x]" : "[ ]"));
      setPrepared({ ...prepared, brief: ls.join("\n") });
    }, (e) => c.report("problem.brief", e));
  const save = () =>
    invoke<{ saved: boolean }>("pn_brief", { cmd: "save", base: prepared.base, text: all }).then(() => {
      setPrepared({ ...prepared, brief: all ?? prepared.brief });
      setAll(null);
      setSaved(true);
    }, (e) => c.report("problem.brief", e));
  if (all !== null) {
    return (
      <div data-testid="brief-edit">
        <textarea aria-label={t("brief.text")} rows={16} value={all} onChange={(e) => setAll(e.target.value)} />
        <div className="row">
          <button type="button" className="primary" onClick={save}>{t("common.save")}</button>
          <button type="button" onClick={() => setAll(null)}>{t("common.cancel")}</button>
        </div>
      </div>
    );
  }
  return (
    <div>
      {boxes.length > 0 && (
        <ul className="plain" data-testid="checklist">
          {boxes.map((b) => (
            <li key={b.line}><label className="check"><input type="checkbox" checked={b.done} onChange={() => toggle(b.line)} />{b.text}</label></li>
          ))}
        </ul>
      )}
      <article className="brief" data-testid="prep-brief"><Markdown text={prepared.brief} /></article>
      <div className="row">
        <button type="button" disabled={!prepared.base} onClick={() => { setSaved(false); setAll(prepared.brief); }}>{t("brief.correct")}</button>
        {saved && <span className="muted" aria-live="polite">{t("brief.saved")}</span>}
      </div>
    </div>
  );
}
