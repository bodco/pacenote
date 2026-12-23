// W15 (parity B14, E4): Home's On you, the Mac's commitments register (Register.swift, HomeWindow's On you): what you
// promised on recent calls and what others promised you, ticked here. The core folds and writes the register
// (`pn_register`, livetips_m0.register_view): <project>\live\commitments.jsonl, the file the tips engine fills.
import { useEffect, useState } from "react";
import { optional } from "./optional";
import type { T } from "./i18n";
import { TaskRows } from "./tasksources";

export type RegItem = { id: string; text: string; owner: string; due: string; call: string; created: string; status: string; proposal: boolean;
  notion_page?: string; crm_task?: string };
type View = { ok: boolean; mine: RegItem[]; theirs: RegItem[]; done: RegItem[]; error?: string };

const day = (iso: string) => iso.slice(0, 10);

function Row({ t, it, act, open }: { t: T; it: RegItem; act: (op: string, id: string) => void; open?: (call: string) => void }) {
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
      {!done && <button type="button" className="link" onClick={() => act("drop", it.id)}>{t("reg.drop")}</button>}
    </li>
  );
}

export function OnYouCard({ t, open, report }: { t: T; open?: (call: string) => void; report: (what: string, e: unknown) => void }) {
  const [v, setV] = useState<View | null>(null);
  const [asTasks, setAsTasks] = useState<Set<string>>(new Set());   // E4: items shown once, as their Notion or HubSpot task
  const take = (r: { available: boolean; value?: View }) => { if (r.available && r.value?.ok) setV(r.value); };
  const run = (op: string, id?: string) => optional<View>("pn_register", { op, id: id ?? null }).then(take, (e) => report("problem.register", e));
  useEffect(() => { run("list"); }, []);
  if (!v) return null;
  return (
    <section className="card" aria-labelledby="h-onyou" data-testid="on-you">
      <h2 id="h-onyou">{t("home.onYou")}</h2>
      {v.mine.length === 0 ? <p className="muted">{t("home.onYou.empty")}</p> : (
        <ul className="plain">{v.mine.filter((it) => !asTasks.has(it.id)).map((it) => <Row key={it.id} t={t} it={it} act={run} open={open} />)}</ul>
      )}
      <TaskRows t={t} report={report} onShown={setAsTasks} />
      {v.theirs.length > 0 && (
        <>
          <h3>{t("w15.reg.theirs")}</h3>
          <ul className="plain" data-testid="on-them">{v.theirs.map((it) => <Row key={it.id} t={t} it={it} act={run} open={open} />)}</ul>
        </>
      )}
      {v.done.length > 0 && (
        <details>
          <summary>{t("tracker.g.closed")} ({v.done.length})</summary>
          <ul className="plain">{v.done.map((it) => <Row key={it.id} t={t} it={it} act={run} />)}</ul>
        </details>
      )}
    </section>
  );
}
