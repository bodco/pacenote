// PB-451 (parity E7, M21; the Mac's PB-329, CallNotesBlocks.swift): a colleague's call in blocks. The core reads the
// server's notes with the owner's own parser (livetips_m0.team_call_notes) and sends the page with the call; this file only
// draws it: the summary, the people by side, the open questions, the topics and the plain blocks of the rest of the notes.
import type { ReactNode } from "react";
import type { T } from "./i18n";

export type Timed = { t: string; text: string };
export type Block = { kind: "heading" | "item" | "text"; t: string; text: string };
export type CallPage = {
  notes: { tldr: string; recap: string[]; recap_note: string; open: Timed[]; threads: Timed[]; unclear: Timed[]; changed: Timed[];
    topics: { title: string; t: string; outcome: string; points: Timed[] }[] } | null;
  lists: { decision_items: { text: string; by: string; t?: string }[]; tasks: { owner: string; text: string; due: string }[]; risk_items: { text: string }[] };
  task_done: boolean[];
  rest: Block[];
  people: { ours: string[]; theirs: string[]; other: string[] };
  minutes: number;
};

const at = (x: string) => (x ? <span className="muted"> ({x})</span> : null);

function Head({ id, children }: { id: string; children: ReactNode }) {
  return <h3 id={id}>{children}</h3>;
}

/** Who was on the call, by side; the server's side when it knows it, else the notes' own line. */
export function People({ t, page }: { t: T; page: CallPage }) {
  const p = page.people, join = (a: string[]) => a.join(", ");
  const lines = [p.ours.length ? t("team.page.ours", { names: join(p.ours) }) : "", p.theirs.length ? t("team.page.theirs", { names: join(p.theirs) }) : "",
    p.other.length ? t("team.page.people", { names: join(p.other) }) : ""].filter(Boolean);
  return lines.length ? <p className="muted" data-testid="call-people">{lines.join(" · ")}</p> : null;
}

/** The plain blocks: headings, items and paragraphs, with their times. */
export function Blocks({ blocks }: { blocks: Block[] }) {
  return (
    <div className="blocks">
      {blocks.map((b, i) => (b.kind === "heading" ? <h4 key={i}>{b.text}{at(b.t)}</h4> : b.kind === "item" ? <p key={i} className="blockitem">{b.text}{at(b.t)}</p> : <p key={i}>{b.text}{at(b.t)}</p>))}
    </div>
  );
}

/** The summary: in short, what happened and what changed; where the notes have no Meeting notes, the whole text as blocks. */
export function SummaryBlocks({ t, page }: { t: T; page: CallPage }) {
  const n = page.notes;
  if (!n) return page.rest.length ? <Blocks blocks={page.rest} /> : <p className="muted">{t("team.none")}</p>;
  return (
    <>
      {n.tldr && <><Head id="h-inshort">{t("page.sum.inShort")}</Head><p>{n.tldr}</p></>}
      {n.recap.length > 0 && (
        <>
          <Head id="h-recap">{t("page.mn.recap")}</Head>
          <ol>{n.recap.map((r, i) => <li key={i}>{r}</li>)}</ol>
          {n.recap_note && <p className="muted">{n.recap_note}</p>}
        </>
      )}
      {n.changed.length > 0 && <><Head id="h-changed">{t("page.mn.changed")}</Head><ul className="items">{n.changed.map((x, i) => <li key={i}>{x.text}{at(x.t)}</li>)}</ul></>}
    </>
  );
}

/** The rest of the notes: open questions, questions during the call, topics, what is unclear, what was discussed. */
export function MoreBlocks({ t, page }: { t: T; page: CallPage }) {
  const n = page.notes;
  if (!n) return null;
  const list = (title: string, rows: Timed[]) => rows.length > 0 && <><Head id={`h-${title}`}>{title}</Head><ul className="items">{rows.map((x, i) => <li key={i}>{x.text}{at(x.t)}</li>)}</ul></>;
  return (
    <>
      {list(t("page.mn.open"), n.open)}
      {list(t("page.mn.threads"), n.threads)}
      {n.topics.length > 0 && (
        <>
          <Head id="h-topics">{t("page.mn.topics")}</Head>
          {n.topics.map((tp, i) => (
            <div key={i} className="topic">
              <p><b>{tp.title}</b>{at(tp.t)}</p>
              {tp.outcome && <p>{tp.outcome}</p>}
              {tp.points.length > 0 && <ul className="items">{tp.points.map((x, j) => <li key={j}>{x.text}{at(x.t)}</li>)}</ul>}
            </div>
          ))}
        </>
      )}
      {list(t("page.mn.unclear"), n.unclear)}
      {page.rest.length > 0 && <><Head id="h-discussed">{t("team.sec.discussed")}</Head><Blocks blocks={page.rest} /></>}
    </>
  );
}

/** Decisions, tasks or risks read from the notes, when the server has no rows of its own (read only). */
export function NotesList({ t, kind, page }: { t: T; kind: "decision" | "task" | "risk"; page: CallPage }) {
  const rows = kind === "decision" ? page.lists.decision_items.map((x) => ({ text: x.text, who: x.by, due: "", done: false }))
    : kind === "task" ? page.lists.tasks.map((x, i) => ({ text: x.text, who: x.owner, due: x.due, done: page.task_done[i] === true }))
    : page.lists.risk_items.map((x) => ({ text: x.text, who: "", due: "", done: false }));
  if (!rows.length) return <p className="muted">{t("team.none")}</p>;
  return (
    <ul className="items">
      {rows.map((r, i) => <li key={i}><span className={r.done ? "over" : undefined}>{r.text}{r.who ? ` (${r.who})` : ""}{r.due ? `, ${r.due}` : ""}</span></li>)}
    </ul>
  );
}
