// PB-451 (parity E7, M20; the Mac's PB-330, LeadItemsViews.swift): a team lead adds tasks and comments to a member's
// call, and the member's own page shows them with "Added by". The rules are the core's livetips_m0.lead_items (through
// team_calls, pn_server): who may do what is the server's answer (`rights` come from its `can_edit` and `can_decline`),
// and a server without the feature, a switched-off right or a call this person may not see shows no control and no
// error. The lead's items live only on the server; nothing is kept on this PC, an unsent text stays in its field and is
// sent again with the same id (the server then makes no second item).
import { useEffect, useRef, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import type { Answer, Line } from "./team";

export type Rights = { text: boolean; fields: boolean; tick: boolean; decline: boolean };
export type LeadItem = {
  id: string; kind: "task" | "comment"; task_id: string | null; text: string; assignee: string; due_date: string; status: "open" | "done";
  state: "active" | "declined"; author: { user_id: string; name: string }; created_at: string; rev: number; can_edit: boolean; can_decline: boolean; rights: Rights;
};
export type LeadList = { enabled: boolean; can_add: boolean; offers_add: boolean; items: LeadItem[] };
type Wrote = Answer & { item?: LeadItem | null; off?: boolean; later?: boolean; stale?: boolean; refused?: number; gone?: boolean };

const MOD = "livetips_m0.team_calls";
const call = <R,>(op: string, args: Record<string, unknown>) => invoke<R & Answer>("pn_server", { module: MOD, op, args });
const newId = () => crypto.randomUUID();
const name = (t: T, it: LeadItem) => it.author.name || t("team.someone");

/** The server id of a task the page shows; none where it has only a fallback "tasks-N" (such a row gets no Comment). */
export function leadTaskId(row: Line, index: number): string | null {
  return /^[A-Za-z0-9-]{1,64}$/.test(row.id) && row.id !== `tasks-${index}` ? row.id : null;
}

/** What a failed write says; the text is never lost. */
function problem(t: T, a: Wrote): string {
  if (a.off) return t("lead.err.off");
  if (a.later) return t("lead.win.later");
  if (a.stale) return t("lead.err.stale");
  return a.offline ? t("lead.err.offline") : t("lead.err.refused");
}

/** The call's lead items. `on` false (a private call, no organization) asks nothing. */
export function useLead(t: T, org: string | undefined, id: string, on = true) {
  const [list, setList] = useState<LeadList | null>(null);
  const [me, setMe] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const live = useRef("");
  const sent = useRef<{ key: string; id: string } | null>(null);
  const key = `${org}|${id}`;
  const load = () => {
    if (!org || !on) return;
    live.current = key;
    call<{ list?: LeadList; me?: string; off?: boolean }>("lead_list", { org, id }).then((a) => {
      if (live.current !== key) return;
      if (a.ok && a.off) setList(null);                      // an older server, no right or no such call: nothing, and no error
      else if (a.ok && a.list) { setList(a.list); setMe(a.me ?? ""); }
    }, () => {});                                              // offline: what was shown stays
  };
  useEffect(() => { setList(null); setNote(null); load(); return () => { live.current = ""; }; }, [org, id, on]);
  const put = (it: LeadItem) => setList((l) => (l ? { ...l, items: l.items.some((x) => x.id === it.id) ? l.items.map((x) => (x.id === it.id ? it : x)) : [...l.items, it] } : l));
  /** Sends a new item; resolves to true when the server has it. The same words again keep their id. */
  const add = async (body: { kind: "task" | "comment"; text: string; task_id?: string; assignee?: string; due_date?: string }): Promise<boolean> => {
    const k = JSON.stringify(body);
    if (sent.current?.key !== k) sent.current = { key: k, id: newId() };
    setNote(null);
    try {
      const a = await call<Wrote>("lead_add", { org, id, client_id: sent.current.id, ...body });
      if (a.ok) { sent.current = null; if (a.item) put(a.item); else load(); return true; }
      if (a.off) setList((l) => (l ? { ...l, enabled: false, offers_add: false } : l));
      setNote(problem(t, a));
    } catch { setNote(problem(t, { ok: false, offline: true })); }
    return false;
  };
  /** Changes an item; resolves to true when the server took it. */
  const change = async (it: LeadItem, changes: Record<string, unknown>): Promise<boolean> => {
    setNote(null);
    try {
      const a = await call<Wrote>("lead_edit", { org, id, item: it.id, changes });
      if (a.ok) { if (a.item) put(a.item); else load(); return true; }
      if (a.stale && a.item) put(a.item);
      if (a.stale || a.gone) load();                         // the page then shows the server's version, with its rights
      if (a.off) setList((l) => (l ? { ...l, enabled: false, offers_add: false } : l));
      setNote(problem(t, a));
    } catch { setNote(problem(t, { ok: false, offline: true })); }
    return false;
  };
  return { list, me, note, add, change };
}
export type Lead = ReturnType<typeof useLead>;

const dayOf = (s: string) => s.slice(0, 10);

function LeadForm({ t, it, busy, save, cancel }: { t: T; it: LeadItem; busy: boolean; save: (c: Record<string, unknown>) => void; cancel: () => void }) {
  const [text, setText] = useState(it.text);
  const [who, setWho] = useState(it.assignee);
  const [due, setDue] = useState(dayOf(it.due_date));
  return (
    <form className="itemform" onSubmit={(e) => {
      e.preventDefault();
      const c: Record<string, unknown> = {};
      if (it.rights.text && text.trim() && text.trim() !== it.text) c.text = text.trim();
      if (it.rights.fields && who.trim() !== it.assignee) c.assignee = who.trim();
      if (it.rights.fields && due !== dayOf(it.due_date)) c.due_date = due;
      if (Object.keys(c).length) save(c); else cancel();
    }}>
      {it.rights.text && <input autoFocus aria-label={t("lead.add.text")} placeholder={t("lead.add.textPh")} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />}
      <div className="row toolrow">
        {it.rights.fields && <input className="who" aria-label={t("lead.add.owner")} placeholder={t("lead.add.ownerPh")} maxLength={200} value={who} onChange={(e) => setWho(e.target.value)} />}
        {it.rights.fields && <input className="due" type="date" aria-label={t("lead.add.date")} value={due} onChange={(e) => setDue(e.target.value)} />}
        <button type="submit" className="primary" disabled={busy || (it.rights.text && !text.trim())}>{t("lead.save")}</button>
        <button type="button" onClick={cancel}>{t("common.cancel")}</button>
      </div>
    </form>
  );
}

/** One lead task: the text with who added it, the date, and what this person may do with it. */
function TaskRow({ t, lead, it, children }: { t: T; lead: Lead; it: LeadItem; children?: ReactNode }) {
  const [edit, setEdit] = useState(false);
  const [busy, setBusy] = useState(false);
  const r = it.rights;
  const go = (c: Record<string, unknown>) => { setBusy(true); void lead.change(it, c).then((ok) => { if (ok) setEdit(false); }).finally(() => setBusy(false)); };
  const day = it.status === "done" ? t("page.tasks.doneWord") : it.due_date ? dayOf(it.due_date) : t("page.tasks.noDate");
  return (
    <li className="leaditem" data-testid={`lead-task-${it.id}`}>
      {edit ? <LeadForm t={t} it={it} busy={busy} save={go} cancel={() => setEdit(false)} /> : (
        <>
          {r.tick && <input type="checkbox" aria-label={t("lead.win.done", { text: it.text })} checked={it.status === "done"} disabled={busy}
            onChange={(e) => go({ status: e.target.checked ? "done" : "open" })} />}
          <span className={it.status === "done" || it.state === "declined" ? "over" : undefined}>{it.text}</span>
          <span className="muted"> {[t("lead.addedBy", { name: name(t, it) }), it.assignee, day].filter(Boolean).join(" · ")}</span>
          {(r.text || r.fields) && <button type="button" className="link" onClick={() => setEdit(true)}>{t("lead.edit")}</button>}
          {r.decline && <button type="button" className="link" disabled={busy} onClick={() => go({ state: it.state === "declined" ? "active" : "declined" })}>{t(it.state === "declined" ? "lead.restore" : "lead.decline")}</button>}
        </>
      )}
      {children}
    </li>
  );
}

function Folded({ t, items, row }: { t: T; items: LeadItem[]; row: (it: LeadItem) => ReactNode }) {
  const [show, setShow] = useState(false);
  if (!items.length) return null;
  return (
    <>
      <button type="button" className="link" aria-expanded={show} onClick={() => setShow(!show)}>{t(show ? "lead.declined.hide" : "lead.declined.show", { n: String(items.length) })}</button>
      {show && items.map(row)}
    </>
  );
}

function CommentRow({ t, lead, it, about }: { t: T; lead: Lead; it: LeadItem; about?: string }) {
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState(it.text);
  const [busy, setBusy] = useState(false);
  const r = it.rights;
  const go = (c: Record<string, unknown>) => { setBusy(true); void lead.change(it, c).then((ok) => { if (ok) setEdit(false); }).finally(() => setBusy(false)); };
  return (
    <div className="comment" data-testid={`lead-comment-${it.id}`}>
      {edit ? (
        <form className="row toolrow" onSubmit={(e) => { e.preventDefault(); if (text.trim() && text.trim() !== it.text) go({ text: text.trim() }); else setEdit(false); }}>
          <input autoFocus aria-label={t("lead.comment")} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className="primary" disabled={busy || !text.trim()}>{t("lead.save")}</button>
          <button type="button" onClick={() => setEdit(false)}>{t("common.cancel")}</button>
        </form>
      ) : (
        <p>
          {about && <span className="muted">{about}: </span>}<span className="muted">{t("lead.commentBy", { name: name(t, it) })} </span><span className={it.state === "declined" ? "over" : undefined}>{it.text}</span>
          {r.text && <button type="button" className="link" onClick={() => { setText(it.text); setEdit(true); }}>{t("lead.edit")}</button>}
          {r.decline && <button type="button" className="link" disabled={busy} onClick={() => go({ state: it.state === "declined" ? "active" : "declined" })}>{t(it.state === "declined" ? "lead.restore" : "lead.decline")}</button>}
        </p>
      )}
    </div>
  );
}

/** The comments on one task, and Comment where this person may add one. `taskId` null: this row has no server id. */
export function LeadComments({ t, lead, taskId, label }: { t: T; lead: Lead; taskId: string | null; label?: string }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const l = lead.list;
  if (!taskId || !l) return null;
  const all = l.items.filter((x) => x.kind === "comment" && x.task_id === taskId);
  const active = all.filter((x) => x.state !== "declined"), declined = all.filter((x) => x.state === "declined");
  if (!all.length && !l.offers_add && !open) return null;
  const send = () => {
    if (!text.trim()) return;
    setBusy(true);
    void lead.add({ kind: "comment", text: text.trim(), task_id: taskId }).then((ok) => { if (ok) { setText(""); setOpen(false); } }).finally(() => setBusy(false));
  };
  return (
    <div className="leadcomments" data-testid={`lead-comments-${taskId}`}>
      {active.map((c) => <CommentRow key={c.id} t={t} lead={lead} it={c} />)}
      <Folded t={t} items={declined} row={(c) => <CommentRow key={c.id} t={t} lead={lead} it={c} />} />
      {open ? (
        <form className="row toolrow" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <input autoFocus aria-label={t("lead.comment")} placeholder={t("lead.comment.ph")} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className="primary" disabled={busy || !text.trim()}>{t("lead.add.send")}</button>
          <button type="button" onClick={() => setOpen(false)}>{t("common.cancel")}</button>
        </form>
      ) : l.offers_add && <button type="button" className="link" aria-label={`${t("lead.comment")}: ${label ?? taskId}`} onClick={() => setOpen(true)}>{t("lead.comment")}</button>}
    </div>
  );
}

/** The lead's own tasks at the end of the tasks block, and Add task. Items added before the right was switched off stay. */
export function LeadTasks({ t, lead }: { t: T; lead: Lead }) {
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const [who, setWho] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  const l = lead.list;
  if (!l || (!l.enabled && !l.items.length && !adding)) return null;    // an open form stays when the right goes off, with its text
  const tasks = l.items.filter((x) => x.kind === "task");
  const row = (it: LeadItem) => <TaskRow key={it.id} t={t} lead={lead} it={it}><LeadComments t={t} lead={lead} taskId={it.id} label={it.text} /></TaskRow>;
  const send = () => {
    if (!text.trim()) return;
    setBusy(true);
    void lead.add({ kind: "task", text: text.trim(), ...(who.trim() ? { assignee: who.trim() } : {}), ...(due ? { due_date: due } : {}) })
      .then((ok) => { if (ok) { setText(""); setWho(""); setDue(""); setAdding(false); } }).finally(() => setBusy(false));
  };
  return (
    <div className="leadtasks" data-testid="lead-tasks">
      <ul className="items">
        {tasks.filter((x) => x.state !== "declined").map(row)}
      </ul>
      <Folded t={t} items={tasks.filter((x) => x.state === "declined")} row={row} />
      {(l.offers_add || adding) && (adding ? (
        <form className="itemform" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <input autoFocus aria-label={t("lead.add.text")} placeholder={t("lead.add.textPh")} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="row toolrow">
            <input className="who" aria-label={t("lead.add.owner")} placeholder={t("lead.add.ownerPh")} maxLength={200} value={who} onChange={(e) => setWho(e.target.value)} />
            <input className="due" type="date" aria-label={t("lead.add.date")} value={due} onChange={(e) => setDue(e.target.value)} />
            <button type="submit" className="primary" disabled={busy || !text.trim()}>{t("lead.add.send")}</button>
            <button type="button" onClick={() => { setAdding(false); }}>{t("common.cancel")}</button>
          </div>
        </form>
      ) : <button type="button" className="link" onClick={() => setAdding(true)}>{t("lead.addTask")}</button>)}
      {lead.note && <p className="err" role="alert">{lead.note}</p>}
    </div>
  );
}

/** My own call page: what my lead added ("From your lead"), with Added by, tick, edit and Decline; their comments on
 *  tasks this page does not show stay visible, never dropped. */
export function LeadMember({ t, org, id }: { t: T; org: string; id: string }) {
  const lead = useLead(t, org, id);
  const l = lead.list;
  // a lead's comment on a task of the call: the task's words from the call itself (the server has them), never a bare id
  const [names, setNames] = useState<Record<string, string>>({});
  const loose = l ? l.items.filter((x) => x.kind === "comment" && !l.items.some((y) => y.kind === "task" && y.id === x.task_id)) : [];
  const needs = loose.length > 0;
  useEffect(() => {
    if (!needs) return;
    call<{ call?: { tasks?: { id: string; text: string }[] } }>("call", { org, id }).then(
      (a) => { if (a.ok && a.call) setNames(Object.fromEntries((a.call.tasks ?? []).map((x) => [x.id, x.text]))); }, () => {});
  }, [needs, org, id]);
  if (!l || !l.items.length) return null;
  const tasks = l.items.filter((x) => x.kind === "task");
  const row = (it: LeadItem) => <TaskRow key={it.id} t={t} lead={lead} it={it}><LeadComments t={t} lead={lead} taskId={it.id} /></TaskRow>;
  return (
    <section className="block" aria-labelledby={`h-lead-${id}`} data-testid="lead-member">
      <h3 id={`h-lead-${id}`}>{t("lead.member.head")}</h3>
      <ul className="items">{tasks.filter((x) => x.state !== "declined").map(row)}</ul>
      <Folded t={t} items={tasks.filter((x) => x.state === "declined")} row={row} />
      {loose.length > 0 && (
        <div>
          <p className="muted">{t("lead.otherComments")}</p>
          {loose.map((c) => <CommentRow key={c.id} t={t} lead={lead} it={c} about={names[c.task_id ?? ""]} />)}
        </div>
      )}
      {lead.note && <p className="err" role="alert">{lead.note}</p>}
    </section>
  );
}
