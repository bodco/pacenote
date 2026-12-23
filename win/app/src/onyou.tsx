// W15 (parity B14, E4): Home's On you, the Mac's commitments register (Register.swift, HomeWindow's On you): what you
// promised on recent calls and what others promised you, ticked here. The core folds and writes the register
// (`pn_register`, livetips_m0.register_view): <project>\live\commitments.jsonl, the file the tips engine fills.
import { useEffect, useState } from "react";
import { optional } from "./optional";
import type { T } from "./i18n";
import { allow, rights } from "./gate";
import { TaskRows } from "./tasksources";
import { writeAllowed, type TasksView } from "./taskrows";
import { addTo, canAdd } from "./taskflow";
import { hiddenIds, hideHere } from "./trackerrows";

export type RegItem = { id: string; text: string; owner: string; due: string; call: string; created: string; status: string; proposal: boolean;
  notion_page?: string; crm_task?: string };
type View = { ok: boolean; mine: RegItem[]; theirs: RegItem[]; done: RegItem[]; error?: string };

const day = (iso: string) => iso.slice(0, 10);

type Menu = { add: (source: "notion" | "hubspot", id: string) => void; hide: (id: string) => void; can: { notion: boolean; hubspot: boolean } };

function Row({ t, it, act, open, menu }: { t: T; it: RegItem; act: (op: string, id: string) => void; open?: (call: string) => void; menu?: Menu }) {
  const done = it.status === "done";
  return (
    <li className="reg">
      <label className="check">
        <input type="checkbox" checked={done} aria-label={t("reg.markDoneA11y", { text: it.text })}
          onChange={() => act(done ? "reopen" : "done", it.id)} />{" "}
        {it.owner !== "me" && <b>{it.owner}: </b>}{it.text}
      </label>{" "}
      <span className="muted">
        {it.due ? t("reg.due", { due: it.due }) : it.created ? t("reg.promised", { date: day(it.created) }) : ""}
      </span>{" "}
      {it.proposal && <button type="button" className="link" onClick={() => act("agree", it.id)}>{t("tracker.g.waiting")}</button>}{" "}
      {open && it.call && <button type="button" className="link" onClick={() => open(it.call)}>{t("reg.openCall")}</button>}{" "}
      {!done && <button type="button" className="link" onClick={() => act("drop", it.id)}>{t("reg.drop")}</button>}{" "}
      {menu && !done && menu.can.notion && <button type="button" className="link" onClick={() => menu.add("notion", it.id)}>{t("ntask.addToNotion")}</button>}{" "}
      {menu && !done && menu.can.hubspot && <button type="button" className="link" onClick={() => menu.add("hubspot", it.id)}>{t("htask.add")}</button>}{" "}
      {menu && <button type="button" className="link" onClick={() => menu.hide(it.id)}>{t("ntask.hideHere")}</button>}
    </li>
  );
}

export function OnYouCard({ t, open, report }: { t: T; open?: (call: string) => void; report: (what: string, e: unknown) => void }) {
  const [v, setV] = useState<View | null>(null);
  const [asTasks, setAsTasks] = useState<Set<string>>(new Set());   // E4: items shown once, as their Notion or HubSpot task
  const take = (r: { available: boolean; value?: View }) => { if (r.available && r.value?.ok) setV(r.value); };
  const [tv, setTv] = useState<TasksView | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(hiddenIds);   // Hide here (the Mac's onYouHidden), this window only
  const [line, setLine] = useState("");
  const run = (op: string, id?: string) => optional<View>("pn_register", { op, id: id ?? null }).then(take, (e) => report("problem.register", e));
  useEffect(() => { run("list"); }, []);
  const all = v ? [...v.mine, ...v.theirs, ...v.done] : [];
  // E4 (tickLinked): an item linked to a Notion page or a HubSpot task, shown here because its task is not in the list,
  // is ticked through the core, which writes the task too where the Mac does
  const act = (op: string, id: string) => {
    const it = all.find((x) => x.id === id);
    if ((op === "done" || op === "reopen" || op === "drop") && it && (it.notion_page || it.crm_task)) {
      optional<{ ok: boolean; note?: string }>("pn_task_item", { id, op }).then((r) => {
        if (r.available && r.value.note === "account_changed") setLine(t("htask.accountChanged"));
        run("list");
      }, (e) => report("problem.tasks", e));
      return;
    }
    run(op, id);
  };
  const menu: Omit<Menu, "can"> = {
    add: (source, id) => {
      const go = () => addTo(t, source, id).then((x) => { setLine(x); run("list"); }, (e) => report("problem.tasks", e));
      // G3: a plan without writing to Notion shows why and adds nothing
      rights().then((g) => { if (writeAllowed(source, "add", g)) go(); else allow("notion", "write").catch(() => {}); }, go);
    },
    hide: (id) => setHidden(hideHere(id)),
  };
  if (!v) return null;
  return (
    <section className="card" aria-labelledby="h-onyou" data-testid="on-you">
      <h2 id="h-onyou">{t("home.onYou")}</h2>
      {v.mine.length === 0 ? <p className="muted">{t("home.onYou.empty")}</p> : (
        <ul className="plain">{v.mine.filter((it) => !asTasks.has(it.id) && !hidden.has(it.id)).map((it) => (
          <Row key={it.id} t={t} it={it} act={act} open={open} menu={{ ...menu, can: canAdd(tv, it) }} />))}</ul>
      )}
      {line && <p className="note" role="status">{line}</p>}
      <TaskRows t={t} report={report} onShown={setAsTasks} onView={setTv} />
      {v.theirs.length > 0 && (
        <>
          <h3>{t("w15.reg.theirs")}</h3>
          <ul className="plain" data-testid="on-them">{v.theirs.filter((it) => !hidden.has(it.id)).map((it) => (
            <Row key={it.id} t={t} it={it} act={act} open={open} />))}</ul>
        </>
      )}
      {v.done.length > 0 && (
        <details>
          <summary>{t("tracker.g.closed")} ({v.done.length})</summary>
          <ul className="plain">{v.done.map((it) => <Row key={it.id} t={t} it={it} act={act} />)}</ul>
        </details>
      )}
    </section>
  );
}
