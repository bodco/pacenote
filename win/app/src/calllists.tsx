// W15 (parity E2): the call page's Decisions and Risks, edited row by row (the Mac's CallPageEdit). The lists come with
// the page by call_lists' one rule (the PM's edit first); a change goes to the core (`pn_call_lists_edit`,
// livetips_m0.call_page_edit), which appends a call picture line, so the tips file keeps its history.
import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import type { CallLists, ListItem } from "./history";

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

export function CallListsPanel({ t, id, lists, report }: { t: T; id: string; lists: CallLists; report: (what: string, e: unknown) => void }) {
  const [cur, setCur] = useState(lists);
  const [failed, setFailed] = useState(false);
  const save = (name: Name) => (items: ListItem[]) =>
    invoke<{ ok: boolean; lists?: CallLists; error?: string }>("pn_call_lists_edit", { id, list: name, items }).then(
      (r) => { if (r?.ok && r.lists) { setFailed(false); setCur(r.lists); } else setFailed(true); },
      (e) => { setFailed(true); report("problem.callLists", e); },
    );
  return (
    <div className="calllists">
      {failed && <p className="bad" role="alert">{t("w15.lists.saveFailed")}</p>}
      <EditList key={`d${cur.decisions.length}`} t={t} name="decisions" items={cur.decisions} save={save("decisions")} />
      <EditList key={`r${cur.risks.length}`} t={t} name="risks" items={cur.risks} save={save("risks")} />
    </div>
  );
}
