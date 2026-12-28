// W15 (parity E2): the call page's Decisions, Risks and Agenda, edited row by row (the Mac's CallPageEdit). The lists come with
// the page by call_lists' one rule (the PM's edit first); a change goes to the core (`pn_call_lists_edit`,
// livetips_m0.call_page_edit), which appends a call picture line, so the tips file keeps its history.
import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import { listsOf, type AgendaItem, type CallLists, type ListItem } from "./history";

type Name = "decisions" | "risks";

function EditList({ t, name, items, save }: { t: T; name: Name; items: ListItem[]; save: (items: ListItem[]) => void }) {
  const [rows, setRows] = useState(items.map((i) => i.text));
  const [add, setAdd] = useState("");
  const send = (texts: string[]) => {
    const by = new Map(items.map((i) => [i.text.toLowerCase(), i.by]));
    save(texts.map((x) => x.trim()).filter(Boolean).map((text) => ({ t: "", text, by: by.get(text.toLowerCase()) ?? "" })));
  };
  return (
    <div data-testid={`list-${name}`}>
      <h3>{t(`page.tab.${name}`)}</h3>
      {rows.length === 0 && (
        <p className="muted">{t(`page.empty.${name}`)}. {t(`page.empty.${name}.body`)}</p>
      )}
      <ul className="plain">
        {rows.map((r, i) => (
          <li key={i} className="row">
            <input aria-label={t(`page.tab.${name}`)} value={r} maxLength={1000} onChange={(e) => setRows(rows.map((x, j) => (j === i ? e.target.value : x)))}
              onBlur={() => { if (r.trim() !== (items[i]?.text ?? "")) send(rows); }} />
            {name === "decisions" && items[i]?.by && <span className="muted">{items[i].by}</span>}
            <button type="button" aria-label={t("w15.lists.remove")} title={t("w15.lists.remove")}
              onClick={() => { const next = rows.filter((_, j) => j !== i); setRows(next); send(next); }}>×</button>
          </li>
        ))}
      </ul>
      <input aria-label={`${t(`page.tab.${name}`)}: ${t("page.add.ph")}`} placeholder={t("page.add.ph")} value={add} maxLength={1000}
        onChange={(e) => setAdd(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && add.trim()) { const next = [...rows, add.trim()]; setRows(next); setAdd(""); send(next); }
        }} />
    </div>
  );
}

/** The next state on a click (CallPageEdit.nextAgendaState): not raised, raised, discussed, skipped, not raised. */
export function nextAgendaState(s: string): string {
  return s === "todo" ? "now" : s === "now" || s === "raised" ? "done" : s === "done" ? "skip" : "todo";
}

const STATE_KEY: Record<string, string> = { done: "call.page.discussed", now: "call.page.raised", raised: "call.page.raised", skip: "call.page.skipped" };

function AgendaList({ t, items, save }: { t: T; items: AgendaItem[]; save: (items: AgendaItem[]) => void }) {
  const [rows, setRows] = useState(items);
  const [add, setAdd] = useState("");
  const send = (next: AgendaItem[]) => { setRows(next); save(next.map((r) => ({ ...r, text: r.text.trim() })).filter((r) => r.text)); };
  const done = rows.filter((r) => r.state === "done").length;
  return (
    <div data-testid="list-agenda">
      <h3>{t("call.page.agenda")}</h3>
      {rows.length > 0 && <p className="muted">{t("page.agenda.progress", { done, n: rows.length })}</p>}
      <ul className="plain">
        {rows.map((r, i) => (
          <li key={i} className="row">
            <input aria-label={t("call.page.agenda")} value={r.text} maxLength={1000} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))}
              onBlur={() => { if (r.text.trim() !== (items[i]?.text ?? "")) send(rows); }} />
            <button type="button" className="chip" title={t("callEdit.agendaChip.help")} aria-label={`${r.text}: ${t(STATE_KEY[r.state] ?? "call.page.notRaised")}`}
              data-state={r.state} onClick={() => send(rows.map((x, j) => (j === i ? { ...x, state: nextAgendaState(x.state) } : x)))}>
              {t(STATE_KEY[r.state] ?? "call.page.notRaised")}
            </button>
            <button type="button" aria-label={t("w15.lists.remove")} title={t("w15.lists.remove")} onClick={() => send(rows.filter((_, j) => j !== i))}>×</button>
          </li>
        ))}
      </ul>
      <input aria-label={`${t("call.page.agenda")}: ${t("page.add.ph")}`} placeholder={t("page.add.ph")} value={add} maxLength={1000}
        onChange={(e) => setAdd(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && add.trim()) { setAdd(""); send([...rows, { text: add.trim(), state: "todo" }]); } }} />
    </div>
  );
}

/** G8 (M2): the lists of a call opened from the Pacenote server, shown without edits (that copy is read only). */
function ReadLists({ t, lists }: { t: T; lists: CallLists }) {
  const block = (name: Name, items: ListItem[]) => (
    <section key={name}>
      <h3>{t(`page.tab.${name}`)}</h3>
      {items.length ? <ul>{items.map((x, i) => <li key={i}>{x.text}</li>)}</ul> : <p className="muted">{t(`page.empty.${name}`)}.</p>}
    </section>
  );
  return (
    <div className="calllists" data-testid="lists-readonly">
      {block("decisions", lists.decisions)}
      {block("risks", lists.risks)}
      {lists.agenda.length > 0 && (
        <section>
          <h3>{t("call.page.agenda")}</h3>
          <ul>{lists.agenda.map((a, i) => <li key={i}>{a.text}</li>)}</ul>
        </section>
      )}
    </div>
  );
}

export function CallListsPanel({ t, id, lists, report, readOnly }: { t: T; id: string; lists: CallLists; report: (what: string, e: unknown) => void; readOnly?: boolean }) {
  if (readOnly) return <ReadLists t={t} lists={lists} />;
  return <EditLists t={t} id={id} lists={lists} report={report} />;
}

function EditLists({ t, id, lists, report }: { t: T; id: string; lists: CallLists; report: (what: string, e: unknown) => void }) {
  const [cur, setCur] = useState(lists);
  const [failed, setFailed] = useState(false);
  const save = (name: Name | "agenda") => (items: ListItem[] | AgendaItem[]) =>
    invoke<{ ok: boolean; lists?: CallLists; error?: string }>("pn_call_lists_edit", { id, list: name, items }).then(
      (r) => { if (r?.ok && r.lists) { setFailed(false); setCur(listsOf(r.lists)); } else setFailed(true); },
      (e) => { setFailed(true); report("problem.callLists", e); },
    );
  return (
    <div className="calllists">
      {failed && <p className="bad" role="alert">{t("w15.lists.saveFailed")}</p>}
      <EditList key={`d${cur.decisions.length}`} t={t} name="decisions" items={cur.decisions} save={save("decisions")} />
      <EditList key={`r${cur.risks.length}`} t={t} name="risks" items={cur.risks} save={save("risks")} />
      <AgendaList key={`a${cur.agenda.map((a) => a.text + a.state).join("|")}`} t={t} items={cur.agenda} save={save("agenda")} />
    </div>
  );
}
