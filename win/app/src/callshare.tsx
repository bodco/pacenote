// Comments on a call, "Who can open it" and the edit of a colleague's decisions, tasks and risks (team calls, contract
// v1), over the core's livetips_m0.call_share steps. Shown only where the organization has call_sharing; a server
// without it (404, 405, 503) hides them. Nothing here is kept on the PC.
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { T } from "./i18n";
import { step, type Answer, type Detail, type Line } from "./team";
import { Avatar } from "./teamview";
import {
  TICKS, STATUS, afterTick, anchorText, canTick, choices, clock, dirty, grantsOf, moment, sameId, seenBy, shareError, threads, ticked,
  type Access, type AccessRow, type Anchor, type Comment, type Kind, type Tick, type Visible, type Wrote,
} from "./sharing";

const PARTS: { kind: Kind; key: string; rows: (d: Detail) => Line[] }[] = [
  { kind: "decision", key: "team.sec.decisions", rows: (d) => d.decisions },
  { kind: "task", key: "team.sec.tasks", rows: (d) => d.tasks },
  { kind: "risk", key: "team.sec.risks", rows: (d) => d.risks },
];
const cut = (s: string) => (s.length > 60 ? `${s.slice(0, 59)}...` : s);
const newId = () => crypto.randomUUID();

/** The call's comments; null while they load and where the server has none. */
export function useComments(org: string | undefined, id: string, on: boolean) {
  const [items, setItems] = useState<Comment[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const live = useRef("");
  const load = (t: T) => {
    if (!org || !on) return;
    const key = `${org}|${id}`;
    live.current = key;
    step<{ comments?: Comment[]; off?: boolean }>("comments", { org, id }).then((a) => {
      if (live.current !== key) return;
      if (a.ok) setItems(a.off ? null : a.comments ?? []); else setErr(shareError(t, a));
    }, (e) => live.current === key && setErr(String(e)));
  };
  useEffect(() => () => { live.current = ""; }, []);
  return { items, setItems, err, setErr, load };
}
export type Loaded = ReturnType<typeof useComments>;

const stamp = (iso: string, lang: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

function VisibleSelect({ t, holder, author, value, set }: { t: T; holder: boolean; author: string; value: Visible; set: (v: Visible) => void }) {
  return (
    <select aria-label={t("share.see")} title={t("share.see.help")} value={value} onChange={(e) => set(e.target.value as Visible)}>
      {[...new Set([...choices(holder), value])].map((v) => (
        <option key={v} value={v}>{v === "me" ? t("share.see.me") : v === "all" ? t("share.see.all") : t("share.see.two", { name: author || t("team.someone") })}</option>
      ))}
    </select>
  );
}

/** The comments of a call and the box to write one. `holder`: I held this call. */
export function Comments({ t, lang, org, d, holder, author, c, anchor, setAnchor }: {
  t: T; lang: string; org: string; d: Detail; holder: boolean; author: string; c: Loaded; anchor: Anchor; setAnchor: (a: Anchor) => void }) {
  const [text, setText] = useState("");
  const [at, setAt] = useState("");
  const [see, setSee] = useState<Visible>(choices(holder)[0] as Visible);
  const [reply, setReply] = useState<{ to: string; text: string } | null>(null);
  const [edit, setEdit] = useState<{ id: string; text: string; see: Visible } | null>(null);
  const [asks, setAsks] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [off, setOff] = useState(false);
  // the same words sent again after a lost answer keep their id, so the server makes no second comment
  const sent = useRef<{ key: string; id: string } | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (anchor.kind !== "call" && anchor.kind !== "moment") box.current?.focus();
  }, [anchor]);
  if (off || (!c.items && !c.err)) return null;
  const items = c.items ?? [];
  const at_s = anchor.kind === "moment" ? moment(at, d.duration_s) : 0;
  const run = (p: Promise<Wrote & { comment?: Comment | null }>, done: (k: Comment | null) => void) => {
    setBusy(true);
    c.setErr(null);
    p.then((a) => {
      if (a.ok) { done(a.comment ?? null); return; }
      if (a.off) { setOff(true); return; }
      c.setErr(shareError(t, a));
      if (a.gone) { setEdit(null); setReply(null); c.load(t); }
    }, (e) => c.setErr(String(e))).finally(() => setBusy(false));
  };
  const add = (body: { text: string; visible_to: Visible; anchor?: Anchor; parent_id?: string }, done: () => void) => {
    const key = JSON.stringify(body);
    if (sent.current?.key !== key) sent.current = { key, id: newId() };
    run(step("comment_add", { org, id: d.id, client_id: sent.current.id, ...body }), (k) => {
      sent.current = null;
      done();
      if (k) c.setItems([...items.filter((x) => x.id !== k.id), k]); else c.load(t);
    });
  };
  const save = () => edit && run(step("comment_edit", { org, id: d.id, comment_id: edit.id, text: edit.text,
    ...(items.find((x) => x.id === edit.id)?.parent_id ? {} : { visible_to: edit.see }) }), (k) => { setEdit(null); if (k) c.setItems(items.map((x) => (x.id === k.id ? k : x.parent_id === k.id ? { ...x, visible_to: k.visible_to } : x))); else c.load(t); });
  const remove = (id: string) => run(step("comment_delete", { org, id: d.id, comment_id: id }), () => { setAsks(null); c.setItems(items.filter((x) => x.id !== id && x.parent_id !== id)); });
  const about = anchor.kind === "call" || anchor.kind === "moment" ? anchor.kind : `${anchor.kind}:${anchor.ref}`;
  const pick = (v: string) => {
    const i = v.indexOf(":");
    setAnchor(v === "call" ? { kind: "call" } : v === "moment" ? { kind: "moment", at_s: 0 } : { kind: v.slice(0, i) as Kind, ref: v.slice(i + 1) });
  };
  const one = (k: Comment, top: boolean) => {
    const where = top ? anchorText(t, d, k.anchor) : "";
    return (
      <div className="comment" key={k.id} data-testid={`comment-${k.id}`}>
        <Avatar id={k.author_id} name={k.author} />
        <div className="grow">
          <p className="chead"><b>{k.mine ? t("share.you") : k.author || t("team.someone")}</b> <span className="muted">{stamp(k.created_at, lang)}{k.edited_at ? `, ${t("share.edited")}` : ""}</span></p>
          {where && <p className="muted cwhere">{where}</p>}
          {edit?.id === k.id ? (
            <div>
              <textarea aria-label={t("share.edit")} rows={2} maxLength={4000} value={edit.text} onChange={(e) => setEdit({ ...edit, text: e.target.value })} />
              <div className="row toolrow">
                {top && <VisibleSelect t={t} holder={holder} author={author} value={edit.see} set={(v) => setEdit({ ...edit, see: v })} />}
                <button type="button" className="primary" disabled={busy || !edit.text.trim()} onClick={save}>{t("share.save")}</button>
                <button type="button" onClick={() => setEdit(null)}>{t("share.cancel")}</button>
              </div>
            </div>
          ) : (
            <>
              <p className="ctext">{k.text}</p>
              <p className="cacts muted">
                {top && <span>{seenBy(t, k, holder, author)}</span>}
                {top && <button type="button" className="link" onClick={() => setReply({ to: k.id, text: "" })}>{t("share.reply")}</button>}
                {k.mine && <button type="button" className="link" onClick={() => setEdit({ id: k.id, text: k.text, see: k.visible_to })}>{t("share.edit")}</button>}
                {(k.mine || holder) && (asks === k.id ? (
                  <>
                    <button type="button" className="link bad" disabled={busy} onClick={() => remove(k.id)}>{t(top && items.some((x) => x.parent_id === k.id) ? "share.deleteAll" : "share.deleteSure")}</button>
                    <button type="button" className="link" onClick={() => setAsks(null)}>{t("share.cancel")}</button>
                  </>
                ) : <button type="button" className="link" onClick={() => setAsks(k.id)}>{t("share.delete")}</button>)}
              </p>
            </>
          )}
        </div>
      </div>
    );
  };
  return (
    <section className="comments" aria-labelledby={`h-comments-${d.id}`} data-testid="comments">
      <h3 id={`h-comments-${d.id}`}>{t("share.comments")}{items.length ? ` (${items.length})` : ""}</h3>
      {threads(items).map(({ top, replies }) => (
        <div key={top.id} className="thread">
          {one(top, !top.parent_id)}
          {(replies.length > 0 || reply?.to === top.id) && (
            <div className="replies">
              {replies.map((r) => one(r, false))}
              {reply?.to === top.id && (
                <form className="row toolrow" onSubmit={(e) => { e.preventDefault(); if (reply.text.trim()) add({ text: reply.text.trim(), visible_to: top.visible_to, parent_id: top.id }, () => setReply(null)); }}>
                  <input autoFocus aria-label={t("share.reply")} placeholder={t("share.reply")} maxLength={4000} value={reply.text} onChange={(e) => setReply({ ...reply, text: e.target.value })} />
                  <button type="submit" className="primary" disabled={busy || !reply.text.trim()}>{t("share.send")}</button>
                  <button type="button" onClick={() => setReply(null)}>{t("share.cancel")}</button>
                </form>
              )}
            </div>
          )}
        </div>
      ))}
      {c.err && <p className="err" role="alert">{c.err}</p>}
      <form onSubmit={(e) => {
        e.preventDefault();
        if (!text.trim() || at_s === null) return;
        add({ text: text.trim(), visible_to: see, anchor: anchor.kind === "moment" ? { kind: "moment", at_s } : anchor }, () => { setText(""); setAt(""); setAnchor({ kind: "call" }); });
      }}>
        <textarea ref={box} rows={2} maxLength={4000} aria-label={t("share.write")} placeholder={t("share.write")} value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit(); }} />
        <div className="row toolrow">
          <select className="about" aria-label={t("share.about")} title={t("share.about")} value={about} onChange={(e) => pick(e.target.value)}>
            <option value="call">{t("share.about.call")}</option>
            <option value="moment">{t("share.about.moment")}</option>
            {PARTS.map((p) => p.rows(d).length > 0 && (
              <optgroup key={p.kind} label={t(p.key)}>{p.rows(d).map((l) => <option key={l.id} value={`${p.kind}:${l.id}`}>{cut(l.text)}</option>)}</optgroup>
            ))}
          </select>
          {anchor.kind === "moment" && (
            <input className="time" aria-label={t("share.moment")} title={t("share.moment.help", { end: clock(d.duration_s) })} placeholder="0:00" value={at}
              aria-invalid={at.trim() !== "" && at_s === null} onChange={(e) => setAt(e.target.value)} />
          )}
          <VisibleSelect t={t} holder={holder} author={author} value={see} set={setSee} />
          <button type="submit" className="primary" disabled={busy || !text.trim() || at_s === null}>{t("share.send")}</button>
        </div>
      </form>
    </section>
  );
}

/** "Who can open it": people by Open, Comment, Edit. Saved with the revision it was read at. */
export function AccessPanel({ t, org, id, me }: { t: T; org: string; id: string; me: string }) {
  const [was, setWas] = useState<Access | null>(null);
  const [a, setA] = useState<Access | null>(null);
  const [off, setOff] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [newer, setNewer] = useState<{ current: Access | null } | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const take = (x: Access) => { setWas(x); setA(x); setNewer(null); setErr(null); };
  const load = () => step<{ access?: Access; off?: boolean }>("access", { org, id }).then((r) => {
    if (r.ok && r.access) take(r.access); else if (r.ok) setOff(true); else setErr(shareError(t, r));
  }, (e) => setErr(String(e)));
  useEffect(() => { void load(); }, [org, id]);
  if (off) return null;
  const change = (n: Access) => { setSaved(false); setA(n); };
  const setLevel = (p: AccessRow, k: Tick, on: boolean) => a && change({ ...a, people: a.people.map((x) => (x.id === p.id ? { ...x, level: afterTick(k, on) } : x)) });
  const save = () => {
    if (!a) return;
    setBusy(true);
    setErr(null);
    step<Wrote & { access?: Access; current?: Access | null }>("access_set", { org, id, rev: a.rev, team_level: a.team_level, people: grantsOf(a.people) }).then((r) => {
      if (r.ok && r.access) { take(r.access); setSaved(true); } else if (r.ok) void load().then(() => setSaved(true));
      else if (r.conflict) setNewer({ current: r.current ?? null });
      else if (r.off) setOff(true);
      else setErr(shareError(t, r));
    }, (e) => setErr(String(e))).finally(() => setBusy(false));
  };
  const box = (name: string, level: Access["team_level"], k: Tick, can: boolean, why: string, set: (on: boolean) => void) => (
    <td key={k}><input type="checkbox" aria-label={`${name}: ${t(`share.tick.${k}`)}`} title={can ? undefined : why} checked={ticked(level, k)} disabled={!can} onChange={(e) => set(e.target.checked)} /></td>
  );
  const free = a ? a.candidates.filter((x) => !a.people.some((p) => p.id === x.id)) : [];
  return (
    <section className="access" aria-label={t("share.who")} data-testid="access">
      {a && (
        <>
          {a.is_private && <p className="note">{t("share.private")}</p>}
          <table>
            <thead><tr><td />{TICKS.map((k) => <th key={k} scope="col" title={t(`share.tick.${k}.help`)}>{t(`share.tick.${k}`)}</th>)}</tr></thead>
            <tbody>
              {a.people.map((p) => {
                const name = sameId(p.id, me) ? t("share.you") : p.name || t("team.someone");
                const why = !a.can_set ? t("share.why.view") : p.reason === "author" ? t("share.why.author") : t("share.why.lead");
                return (
                  <tr key={p.id} data-testid={`access-${p.id}`}>
                    <th scope="row"><span className="who"><Avatar id={p.id} name={p.name} />{name}{p.reason !== "granted" && <span className="muted">{t(`share.role.${p.reason}`)}</span>}</span></th>
                    {TICKS.map((k) => box(name, p.level, k, a.can_set && canTick(p, k), why, (on) => setLevel(p, k, on)))}
                  </tr>
                );
              })}
              <tr data-testid="access-team">
                <th scope="row" title={t("share.team.help")}><span className="who"><span className="avatar" aria-hidden="true">+</span>{t("share.team")}</span></th>
                {TICKS.map((k) => box(t("share.team"), a.team_level, k, a.can_set, t("share.why.view"), (on) => change({ ...a, team_level: afterTick(k, on) })))}
              </tr>
            </tbody>
          </table>
          {newer && (
            <div className="note row" role="alert">
              <span className="grow">{t("share.access.newer")}</span>
              <button type="button" onClick={() => (newer.current ? take(newer.current) : void load())}>{t("share.reload")}</button>
            </div>
          )}
        </>
      )}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row toolrow">
        {a?.can_set && free.length > 0 && (
          <select aria-label={t("share.add")} value="" onChange={(e) => {
            const p = free.find((x) => x.id === e.target.value);
            if (p) change({ ...a, people: [...a.people, { id: p.id, name: p.name, level: "open", reason: "granted", locked: false }] });
          }}>
            <option value="">{t("share.add")}</option>
            {free.map((x) => <option key={x.id} value={x.id}>{x.name || t("team.someone")}</option>)}
          </select>
        )}
        {a?.can_set && <button type="button" className="primary" disabled={busy || !!newer || !was || !dirty(was, a)} onClick={save}>{t("share.save")}</button>}
        {saved && <span className="muted" role="status">{t("share.saved")}</span>}
      </div>
    </section>
  );
}

type Draft = { text: string; assignee: string; due: string; status: string };
const draftOf = (l?: Line): Draft => ({ text: l?.text ?? "", assignee: l?.who ?? "", due: (l?.due ?? "").slice(0, 10), status: l?.status ?? "" });

function ItemForm({ t, kind, first, isNew, busy, save, cancel }: { t: T; kind: Kind; first: Draft; isNew?: boolean; busy: boolean; save: (d: Draft) => void; cancel: () => void }) {
  const [f, setF] = useState(first);
  return (
    <form className="itemform" onSubmit={(e) => { e.preventDefault(); if (f.text.trim()) save(f); }}>
      <input autoFocus aria-label={t(`share.kind.${kind}`)} placeholder={t(`share.kind.${kind}`)} maxLength={2000} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} />
      <div className="row toolrow">
        {kind === "task" && <input className="who" aria-label={t("share.assignee")} placeholder={t("share.assignee")} maxLength={200} value={f.assignee} onChange={(e) => setF({ ...f, assignee: e.target.value })} />}
        {kind === "task" && <input className="due" type="date" aria-label={t("share.due")} title={t("share.due")} value={f.due} onChange={(e) => setF({ ...f, due: e.target.value })} />}
        {!isNew && <select aria-label={t("share.status")} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
          {[...new Set([...STATUS[kind], f.status])].filter(Boolean).map((s) => <option key={s} value={s}>{t(`share.st.${s}`)}</option>)}
        </select>}
        <button type="submit" className="primary" disabled={busy || !f.text.trim()}>{t(isNew ? "share.addItem" : "share.save")}</button>
        <button type="button" onClick={cancel}>{t("share.cancel")}</button>
      </div>
    </form>
  );
}

/** The decisions, tasks or risks of a colleague's call: Comment on one, and with Edit change or add one. */
export function ItemList({ t, org, d, kind, canEdit, counts, onComment, changed, reload, footer, after, empty }: { t: T; org?: string; d: Detail; kind: Kind; canEdit: boolean;
  counts?: Map<string, number>; onComment?: (ref: string) => void; changed: (rows: Line[]) => void; reload: (d: Detail) => void;
  /** PB-451: under one row (a lead's comments on a task) and after the list (a lead's own tasks) */
  footer?: (l: Line, index: number) => ReactNode; after?: ReactNode; empty?: ReactNode }) {
  const part = PARTS.find((p) => p.kind === kind) as (typeof PARTS)[number];
  const rows = part.rows(d);
  const [edit, setEdit] = useState<string | null>(null);     // an item's id, or "" for a new one
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [newer, setNewer] = useState(false);
  const sent = useRef<{ key: string; id: string } | null>(null);
  const run = (p: Promise<Answer & Wrote & { item?: Line | null }>, done: (l: Line | null) => void) => {
    setBusy(true);
    setErr(null);
    p.then((a) => {
      if (a.ok) { setEdit(null); setNewer(false); done(a.item ?? null); return; }
      setErr(a.conflict ? t("share.item.newer") : shareError(t, a));
      setNewer(!!a.conflict);
    }, (e) => setErr(String(e))).finally(() => setBusy(false));
  };
  // The server does not send the text of a stale item (its 409 has no text or name), so the whole call is read again.
  const again = () => {
    setBusy(true);
    step<Wrote & { call?: Detail }>("call", { org, id: d.id }).then((a) => {
      if (!a.ok || !a.call) { setErr(shareError(t, a)); return; }
      setErr(null);
      setNewer(false);
      reload(a.call);
    }, (e) => setErr(String(e))).finally(() => setBusy(false));
  };
  const save = (l: Line) => (f: Draft) => {
    const old = draftOf(l);
    const ch: Record<string, string> = {};
    if (f.text.trim() !== old.text) ch.text = f.text.trim();
    if (kind === "task" && f.assignee.trim() !== old.assignee) ch.assignee = f.assignee.trim();
    if (kind === "task" && f.due !== old.due) ch.due_date = f.due;
    if (f.status !== old.status) ch.status = f.status;
    if (!Object.keys(ch).length) { setEdit(null); return; }
    run(step("item_edit", { org, id: d.id, item: l.id, rev: l.rev ?? 0, changes: ch }),
      (n) => changed(rows.map((x) => (x.id !== l.id ? x : n ?? { ...l, text: f.text.trim(), who: kind === "task" ? f.assignee.trim() : l.who, due: f.due, status: f.status, rev: (l.rev ?? 0) + 1 }))));
  };
  const add = (f: Draft) => {
    const body = { kind, text: f.text.trim(), ...(f.assignee.trim() ? { assignee: f.assignee.trim() } : {}), ...(f.due ? { due_date: f.due } : {}) };
    const key = JSON.stringify(body);
    if (sent.current?.key !== key) sent.current = { key, id: newId() };
    run(step("item_add", { org, id: d.id, client_id: sent.current.id, ...body }), (n) => { sent.current = null; if (n) changed([...rows.filter((x) => x.id !== n.id), n]); });
  };
  const usual = STATUS[kind][0];
  return (
    <div data-testid={`items-${kind}`}>
      <h3 className="itemhead">{t(part.key)}{canEdit && <button type="button" className="link" onClick={() => { setErr(null); setNewer(false); setEdit(""); }}>{t("share.addItem")}</button>}</h3>
      {rows.length === 0 && edit !== "" && (empty ?? <p className="muted">{t("team.none")}</p>)}
      <ul className="items">
        {rows.map((l, i) => (edit === l.id ? <li key={`${l.id}-${l.rev}`}><ItemForm t={t} kind={kind} first={draftOf(l)} busy={busy} save={save(l)} cancel={() => { setEdit(null); setErr(null); setNewer(false); }} /></li> : (
          <li key={l.id}>
            <span className={l.status === "done" || l.status === "dropped" || l.status === "closed" || l.status === "reverted" ? "over" : undefined}>{l.text}{l.who ? ` (${l.who})` : ""}{l.due ? `, ${l.due}` : ""}</span>
            {l.status && l.status !== usual && <span className="tag">{t(`share.st.${l.status}`)}</span>}
            {onComment && <button type="button" className={counts?.get(l.id) ? "link has" : "link"} aria-label={`${t("share.comment")}: ${l.text}`} onClick={() => onComment(l.id)}>{t("share.comment")}{counts?.get(l.id) ? ` (${counts.get(l.id)})` : ""}</button>}
            {canEdit && <button type="button" className="link" aria-label={`${t("share.edit")}: ${l.text}`} onClick={() => { setErr(null); setNewer(false); setEdit(l.id); }}>{t("share.edit")}</button>}
            {footer?.(l, i)}
          </li>
        )))}
      </ul>
      {after}
      {edit === "" && <ItemForm t={t} kind={kind} first={draftOf()} isNew busy={busy} save={add} cancel={() => { setEdit(null); setErr(null); }} />}
      {err && (
        <div className="row" role="alert">
          <span className="err grow">{err}</span>
          {newer && <button type="button" disabled={busy} onClick={again}>{t("share.reload")}</button>}
        </div>
      )}
    </div>
  );
}

/** My own call page: comments and Who can open it, when the call is on the server of an organization with call_sharing. */
export function OwnSharing({ t, lang, org, id }: { t: T; lang: string; org: string; id: string }) {
  const [s, setS] = useState<{ d: Detail; me: string } | null>(null);
  const [anchor, setAnchor] = useState<Anchor>({ kind: "call" });
  const [who, setWho] = useState(false);
  const access = s?.d.access ?? null;
  const c = useComments(org, id, true);
  useEffect(() => {
    let live = true;
    step<{ call?: Detail; me?: string; off?: boolean }>("sharing", { org, id }).then((a) => {
      if (!live || !a.ok || a.off || !a.call) return;
      setS({ d: a.call, me: a.me ?? "" });
      if (a.call.access?.can_comment) c.load(t);
    }, () => {});
    return () => { live = false; };
  }, [org, id]);
  if (!s || !access) return null;
  return (
    <div className="block" data-testid="own-sharing">
      {access.can_set && <button type="button" aria-expanded={who} title={t("share.who.help")} onClick={() => setWho(!who)}>{t("share.who")}</button>}
      {who && <AccessPanel t={t} org={org} id={id} me={s.me} />}
      <Comments t={t} lang={lang} org={org} d={s.d} holder author="" c={c} anchor={anchor} setAnchor={setAnchor} />
    </div>
  );
}
