// G4, the rest of an organization project on Windows: Move to another organization (OrgViews.swift), the card's line
// "changed since your last prep" on the Meeting Sheet (OrgCardChangedLine), the shared context of a linked project
// (OrgContextViews.swift: current state, sources, the file index, history with Restore), the call page's "Update the
// project state?" (OrgStateUpdateLine) and Settings > AI > Company playbook (CompanyPlaybookSection.swift). The core
// decides and asks the server (livetips_m0.org_projects, livetips_m0.company_sync through pn_server).
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import type { Answer } from "./team";
import { useAccountChanges } from "./account";
import { cardProblem } from "./orgs";

const MOD = "livetips_m0.org_projects";
type Where = { slug?: string; root?: string };

function step<R>(op: string, args: Record<string, unknown>, module = MOD): Promise<R & Answer & { key?: string }> {
  return invoke<R & Answer & { key?: string }>("pn_server", { module, op, args });
}

const when = (s: string, lang: string) => {
  const d = s ? new Date(s) : null;
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", { dateStyle: "medium", timeStyle: "short" }) : "";
};

type Note = { text: string; error: boolean } | null;
function Status({ note }: { note: Note }) {
  return note ? <p className={note.error ? "error" : "note"} role="status">{note.text}</p> : null;
}

// ---------------------------------------------------------------- move to another organization

type OrgRow = { id: string; name: string; personal: boolean };

/** "Move...": the project with its calls to another organization, after a question that says what moves. */
export function MoveProject({ t, slug, projectName, orgs, target, moved }:
  { t: T; slug: string; projectName: string; orgs: OrgRow[]; target: string; moved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const others = orgs.filter((o) => o.id !== target);
  if (others.length === 0) return null;
  const go = (id: string) => {
    const o = others.find((x) => x.id === id);
    if (!o) return;
    if (!window.confirm(`${t("proj.org.move.q", { project: projectName, org: o.name })}\n\n${t("proj.org.move.mWin", { org: o.name })}`)) return;
    setBusy(true);
    step<{ outcome: string; code?: number; resync?: string[] }>("move", { slug, org: o.id }).then(async (a) => {
      setBusy(false);
      if (!a.ok) { setNote({ text: cardProblem(t, a), error: true }); return; }
      if (a.outcome !== "moved") { setNote({ text: `${t("proj.org.move.err", { code: String(a.code ?? "") })} ${a.error ?? ""}`.trim(), error: true }); return; }
      setNote({ text: t("proj.org.move.done", { org: o.name }), error: false });
      moved();
      // the moved calls are sent again now (each only when its body changed, as always); one that fails waits for Sync now
      for (const id of a.resync ?? []) await invoke("pn_call_sync", { id, op: "sync" }).catch(() => undefined);
    }, (e) => { setBusy(false); setNote({ text: String(e), error: true }); });
  };
  return (
    <>
      <label title={t("proj.org.move.help")}>
        <select value="" disabled={busy} onChange={(e) => go(e.target.value)} data-testid={`org-move-${slug}`}>
          <option value="">{t("proj.org.move")}</option>
          {others.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      </label>
      <Status note={note} />
    </>
  );
}

// ---------------------------------------------------------------- the card's line on the Meeting Sheet

/** "Project card changed by Emily since your last prep", for a linked project; nothing otherwise. */
export function OrgCardChangedLine({ t, root, open }: { t: T; root: string; open?: () => void }) {
  const [who, setWho] = useState<string | null>(null);
  useEffect(() => {
    if (!root) return;
    step<{ changed_by: string | null }>("card", { root }).then((a) => setWho(a.ok ? a.changed_by ?? null : null), () => setWho(null));
  }, [root]);
  if (!who) return null;
  return (
    <p className="note" data-testid="orgcard-changed">{t("orgcard.changedSincePrep", { who })}{" "}
      {open && <button className="link" onClick={open}>{t("orgcard.open")}</button>}</p>
  );
}

// ---------------------------------------------------------------- the shared context of a linked project

type State = { body: string; version: string; updated_by_name: string; updated_at: string };
type DiffLine = ["same" | "added" | "removed", string] | null;

export function DiffView({ diff }: { diff: DiffLine[] }) {
  return (
    <pre className="diff" data-testid="org-diff">
      {diff.map((d, i) => d === null ? <div key={i} className="muted">...</div>
        : <div key={i} className={d[0]}>{d[0] === "added" ? "+ " : d[0] === "removed" ? "- " : "  "}{d[1]}</div>)}
    </pre>
  );
}

function stateProblem(t: T, a: { outcome: string; error?: string }): string {
  const key = { too_long: "orgctx.state.tooLong", read_only: "orgcard.err.readOnly", gone: "orgcard.err.gone", plan: "orgcard.err.plan" }[a.outcome];
  return key ? t(key) : t("orgcard.err.other", { e: a.error ?? a.outcome });
}

/** Current state: markdown up to 8 KB, the same for everyone on the project; edited with a review before it goes. */
export function OrgState({ t, slug, projectName, lang }: { t: T; slug: string; projectName: string; lang: string }) {
  const [s, setS] = useState<State | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [note, setNote] = useState<Note>(null);
  const load = () => step<{ state: State }>("state", { slug }).then((a) => a.ok ? setS(a.state) : setNote({ text: cardProblem(t, a), error: true }),
    (e) => setNote({ text: String(e), error: true }));
  useEffect(() => { load(); }, [slug]);
  const send = () => {
    if (!s || edit === null) return;
    step<{ outcome: string; state: State | null; body?: string }>("state_save", { slug, base: s, body: edit }).then((a) => {
      if (!a.ok) { setNote({ text: cardProblem(t, a), error: true }); return; }
      if (a.outcome === "saved" && a.state) { setS(a.state); setEdit(null); setNote({ text: t("orgcard.saved"), error: false }); return; }
      if (a.outcome === "newer") { if (a.state) setS(a.state); setNote({ text: t("orgctx.state.newer", { who: a.state?.updated_by_name || "?" }), error: true }); return; }
      setNote({ text: stateProblem(t, a), error: true });
    }, (e) => setNote({ text: String(e), error: true }));
  };
  const bytes = edit === null ? 0 : new TextEncoder().encode(edit).length;
  return (
    <details data-testid={`orgstate-${slug}`}>
      <summary>{t("orgctx.state.head")}</summary>
      <p className="muted">{t("orgctx.state.sub", { project: projectName })}</p>
      {s && edit === null && (
        <>
          {s.body ? <pre className="state">{s.body}</pre> : <p className="muted">{t("orgctx.state.empty")}</p>}
          {s.updated_by_name && <p className="muted">{t("orgcard.changedBy", { who: s.updated_by_name, when: when(s.updated_at, lang) })}</p>}
          <button onClick={() => setEdit(s.body)}>{t("orgctx.state.editBtn")}</button>
        </>
      )}
      {s && edit !== null && (
        <>
          <textarea rows={10} value={edit} onChange={(e) => setEdit(e.target.value)} aria-label={t("orgctx.state.edit")} />
          <p className={bytes > 8192 ? "error" : "muted"}>{t("orgctx.state.bytes", { n: String(bytes), max: "8192" })}</p>
          <p className="muted">{t("orgctx.state.review")}</p>
          <p><button className="primary" disabled={bytes > 8192 || edit === s.body} onClick={send}>{t("orgctx.state.send")}</button>{" "}
            <button onClick={() => setEdit(null)}>{t("common.cancel")}</button></p>
        </>
      )}
      <Status note={note} />
    </details>
  );
}

type Source = { id: string; kind: string; ref: string; title: string; note: string; added_by_name: string; added_at: string; link: string };

/** The map of sources: where to look for this project, for everyone on it (the link is kept, not the file). */
export function OrgSources({ t, slug, lang }: { t: T; slug: string; lang: string }) {
  const [list, setList] = useState<Source[] | null>(null);
  const [input, setInput] = useState("");
  const [title, setTitle] = useState("");
  const [note, setNote] = useState<Note>(null);
  const load = () => step<{ sources: Source[] }>("sources", { slug }).then((a) => a.ok ? setList(a.sources) : setNote({ text: cardProblem(t, a), error: true }),
    (e) => setNote({ text: String(e), error: true }));
  useEffect(() => { load(); }, [slug]);
  const add = () => step<{ outcome: string }>("source_add", { slug, input, title, note: "" }).then((a) => {
    if (a.ok && a.outcome === "added") { setInput(""); setTitle(""); setNote(null); load(); return; }
    setNote({ text: a.outcome === "bad" ? t("orgctx.src.bad") : a.outcome === "full" ? t("orgctx.src.full") : cardProblem(t, a), error: true });
  }, (e) => setNote({ text: String(e), error: true }));
  const remove = (s: Source) => step<{ outcome: string }>("source_remove", { slug, id: s.id }).then((a) => {
    if (a.ok && a.outcome === "removed") { load(); return; }
    setNote({ text: a.outcome === "not_yours" ? t("orgctx.src.notYours") : cardProblem(t, a), error: true });
  }, (e) => setNote({ text: String(e), error: true }));
  return (
    <details data-testid={`orgsrc-${slug}`}>
      <summary>{t("orgctx.src.head")}</summary>
      <p className="muted">{t("orgctx.src.help")}</p>
      {list && list.length === 0 && <p className="muted">{t("orgctx.src.empty")}</p>}
      {list && list.length > 0 && (
        <ul className="plain">
          {list.map((s) => (
            <li key={s.id}>
              {s.link && s.kind.startsWith("drive_")
                ? <button className="link" onClick={() => invoke("pn_open_drive", { url: s.link }).catch(() => undefined)}>{s.title || s.ref}</button>
                : <span>{s.title || s.ref}{s.title && s.link ? <span className="muted"> ({s.link})</span> : null}</span>}
              <span className="muted"> · {t("orgctx.src.by", { who: s.added_by_name || "?", when: when(s.added_at, lang) })}</span>{" "}
              <button className="link" onClick={() => remove(s)} aria-label={t("orgctx.src.remove")}>{t("orgctx.idx.clear")}</button>
            </li>
          ))}
        </ul>
      )}
      <p className="row">
        <input value={input} placeholder={t("orgctx.src.link")} onChange={(e) => setInput(e.target.value)} aria-label={t("orgctx.src.link")} />
        <input value={title} placeholder={t("orgctx.src.title")} onChange={(e) => setTitle(e.target.value)} aria-label={t("orgctx.src.title")} />
        <button disabled={!input.trim()} onClick={add}>{t("orgctx.src.add")}</button>
      </p>
      <Status note={note} />
    </details>
  );
}

type File = { ref: string; name: string | null; description: string | null; indexed_by_name: string; indexed_at: string; needs_reindex: boolean };

/** The file index built by people on the project; searched by words here (Windows builds no index entries yet). */
export function OrgIndex({ t, slug, lang }: { t: T; slug: string; lang: string }) {
  const [list, setList] = useState<File[] | null>(null);
  const [found, setFound] = useState<File[] | null>(null);
  const [q, setQ] = useState("");
  const [note, setNote] = useState<Note>(null);
  const load = () => step<{ files: File[] }>("index", { slug }).then((a) => a.ok ? setList(a.files) : setNote({ text: cardProblem(t, a), error: true }),
    (e) => setNote({ text: String(e), error: true }));
  useEffect(() => { load(); }, [slug]);
  const find = () => step<{ files: File[] }>("index_search", { slug, text: q }).then((a) => a.ok ? setFound(a.files) : setNote({ text: cardProblem(t, a), error: true }),
    (e) => setNote({ text: String(e), error: true }));
  const remove = (f: File) => step<{ outcome: string }>("index_remove", { slug, ref: f.ref }).then((a) => {
    if (a.ok && a.outcome === "removed") { setFound(null); load(); } else setNote({ text: cardProblem(t, a), error: true });
  }, (e) => setNote({ text: String(e), error: true }));
  const rows = (fs: File[]) => (
    <ul className="plain">
      {fs.map((f) => (
        <li key={f.ref}>
          <b>{f.name ?? f.ref}</b>{f.description ? <span className="muted"> · {f.description}</span> : null}
          <span className="muted"> · {f.needs_reindex ? t("orgctx.idx.again") : t("orgctx.idx.by", { who: f.indexed_by_name || "?", when: when(f.indexed_at, lang) })}</span>{" "}
          <button className="link" onClick={() => remove(f)} aria-label={t("orgctx.idx.remove")}>{t("orgctx.idx.clear")}</button>
        </li>
      ))}
    </ul>
  );
  return (
    <details data-testid={`orgidx-${slug}`}>
      <summary>{t("orgctx.idx.head")}</summary>
      <p className="muted">{t("orgctx.idx.wordsWin")}</p>
      <p className="row">
        <input value={q} placeholder={t("orgctx.idx.search")} onChange={(e) => setQ(e.target.value)} aria-label={t("orgctx.idx.search")} />
        <button disabled={!q.trim()} onClick={find}>{t("orgctx.idx.find")}</button>
      </p>
      {found && (found.length ? rows(found) : <p className="muted">{t("orgctx.idx.none")}</p>)}
      {!found && list && (list.length ? rows(list) : <p className="muted">{t("orgctx.idx.empty")}</p>)}
      <Status note={note} />
    </details>
  );
}

type Change = { id: string; entity: string; field: string; ref: string; at: string; by_name: string; verb: string;
  old_text: string; new_text: string; restorable: boolean; new: unknown; old: unknown };

function what(t: T, c: Change): string {
  if (c.entity === "card") return t("orgctx.hist.card", { field: c.field });
  if (c.entity === "state") return t("orgctx.hist.state");
  if (c.entity === "source") return t("orgctx.hist.source", { title: c.new_text || c.old_text });
  return t("orgctx.hist.item");
}

/** History of the card, state and sources with Restore (a register item is changed in the registers). */
export function OrgHistory({ t, slug, lang }: { t: T; slug: string; lang: string }) {
  const [list, setList] = useState<Change[] | null>(null);
  const [note, setNote] = useState<Note>(null);
  const load = () => step<{ history: Change[] }>("history", { slug }).then((a) => a.ok ? setList(a.history) : setNote({ text: cardProblem(t, a), error: true }),
    (e) => setNote({ text: String(e), error: true }));
  const [open, setOpen] = useState(false);
  useEffect(() => { if (open && !list) load(); }, [open]);
  const restore = (c: Change) => {
    if (!window.confirm(`${t("orgctx.hist.confirm")}\n\n${t("orgctx.hist.confirmBody", { what: what(t, c) })}`)) return;
    step<{ outcome: string }>("restore", { slug, id: c.id, old: true }).then((a) => {
      if (a.ok && a.outcome === "restored") { setNote({ text: t("orgcard.saved"), error: false }); load(); } else setNote({ text: cardProblem(t, a), error: true });
    }, (e) => setNote({ text: String(e), error: true }));
  };
  return (
    <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)} data-testid={`orghist-${slug}`}>
      <summary>{t("orgctx.hist.head")}</summary>
      {list && list.length === 0 && <p className="muted">{t("orgctx.hist.empty")}</p>}
      {list && list.length > 0 && (
        <ul className="plain">
          {list.map((c) => (
            <li key={c.id}>
              {t("orgctx.hist.line", { who: c.by_name || "?", verb: t(`orgctx.hist.verb.${c.verb}`), what: what(t, c), when: when(c.at, lang) })}
              {c.restorable && <> <button className="link" title={t("orgctx.hist.restore.help")} onClick={() => restore(c)}>{t("orgctx.hist.restore")}</button></>}
            </li>
          ))}
        </ul>
      )}
      <Status note={note} />
    </details>
  );
}

/** The shared context of a linked project under its card and registers. */
export function OrgContext({ t, slug, projectName, lang }: { t: T; slug: string; projectName: string; lang: string }) {
  return (
    <>
      <OrgState t={t} slug={slug} projectName={projectName} lang={lang} />
      <OrgSources t={t} slug={slug} lang={lang} />
      <OrgIndex t={t} slug={slug} lang={lang} />
      <OrgHistory t={t} slug={slug} lang={lang} />
    </>
  );
}

// ---------------------------------------------------------------- the call page: Update the project state?

/** After a call with decisions or risks in a linked project: the suggested state with its diff; nothing goes before Send. */
/** "Dec 16": the day a call's line in the state starts with (in English, as the state is shared). */
export function dayLabel(start: string, _lang: string): string {
  const d = start ? new Date(start) : null;
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
}

export function OrgStateUpdateLine({ t, where, decisions, risks, day }:
  { t: T; where: Where; decisions: string[]; risks: string[]; day: string }) {
  const [shown, setShown] = useState(true);
  const [s, setS] = useState<{ state: State; body: string; diff: DiffLine[] } | null>(null);
  const [linked, setLinked] = useState(false);
  const [project, setProject] = useState("");
  const [note, setNote] = useState<Note>(null);
  const items = decisions.length + risks.length;
  useEffect(() => {
    if (!items) return;
    step<{ link: unknown; project?: string }>("section", where).then((a) => { setLinked(!!a.ok && !!a.link); setProject(a.project ?? ""); },
      () => setLinked(false));
  }, [items, where.slug, where.root]);
  if (!items || !shown || !linked) return null;
  const review = () => step<{ state: State; body: string; diff: DiffLine[]; changes: boolean }>("state_suggest", { ...where, decisions, risks, day }).then((a) => {
    if (!a.ok) { setNote({ text: cardProblem(t, a), error: true }); return; }
    if (!a.changes) { setNote({ text: t("orgctx.state.noChange"), error: false }); return; }
    setS(a);
  }, (e) => setNote({ text: String(e), error: true }));
  const send = () => s && step<{ outcome: string; state: State | null }>("state_save", { ...where, base: s.state, body: s.body }).then((a) => {
    if (a.ok && a.outcome === "saved") { setS(null); setShown(false); return; }
    if (a.ok && a.outcome === "newer") { setS(null); setNote({ text: t("orgctx.state.newer", { who: a.state?.updated_by_name || "?" }), error: true }); return; }
    setNote({ text: a.ok ? stateProblem(t, a) : cardProblem(t, a), error: true });
  }, (e) => setNote({ text: String(e), error: true }));
  return (
    <div className="note" data-testid="org-state-offer">
      {!s && (
        <p>{t("orgctx.offer", { project })}{" "}
          <button onClick={review}>{t("orgctx.offer.review")}</button>{" "}
          <button className="link" onClick={() => setShown(false)}>{t("orgctx.offer.notNow")}</button></p>
      )}
      {s && (
        <>
          <p className="muted">{t("orgctx.state.review")}</p>
          <DiffView diff={s.diff} />
          <p><button className="primary" onClick={send}>{t("orgctx.state.send")}</button>{" "}
            <button onClick={() => setS(null)}>{t("common.cancel")}</button></p>
        </>
      )}
      <Status note={note} />
    </div>
  );
}

// ---------------------------------------------------------------- Settings > AI > Company playbook

type PbRow = { id: string; name: string; manage: boolean; synced: string; files: number; unreadable: number; empty: boolean; outcome: string };

export function pbStatus(t: T, r: PbRow, lang: string): string {
  if (!r.synced) return t("pb.notSyncedWin");
  let s = r.empty ? t("pb.empty") : t("pb.filesWin", { n: String(r.files) });
  if (r.unreadable > 0) s += " " + t("pb.unreadable", { n: String(r.unreadable) });
  return s + " " + t("pb.synced", { when: when(r.synced, lang) });
}

export function PlaybookCard({ t, lang }: { t: T; lang: string }) {
  const [rows, setRows] = useState<PbRow[] | null>(null);
  const [inCall, setInCall] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const account = useAccountChanges();
  const take = (a: { orgs: PbRow[]; in_call: boolean } & Answer & { key?: string }) => {
    if (a.signed_in === false) { setRows(null); return; }
    if (!a.ok) { setNote({ text: cardProblem(t, a), error: true }); return; }
    setRows(a.orgs); setInCall(a.in_call); setNote(null);
  };
  useEffect(() => { step<{ orgs: PbRow[]; in_call: boolean }>("status", {}, "livetips_m0.company_sync").then(take, () => setRows(null)); }, [account]);
  if (!rows) return null;
  const sync = () => {
    setBusy(true);
    step<{ orgs: PbRow[]; in_call: boolean }>("sync", {}, "livetips_m0.company_sync").then((a) => { setBusy(false); take(a); },
      (e) => { setBusy(false); setNote({ text: String(e), error: true }); });
  };
  return (
    <section className="card" data-testid="playbook">
      <h3>{t("pb.title")}</h3>
      <p className="muted">{t("pb.helpWin")}</p>
      {rows.length === 0 && <p className="muted">{t("pb.noTeam")}</p>}
      {rows.map((r) => (
        <p key={r.id}><b>{r.name}</b> <span className="muted">{pbStatus(t, r, lang)}</span>{" "}
          {r.manage && <button className="link" onClick={() => invoke("pn_console_open", { next: `/org/${r.id}/playbook` }).catch(() => undefined)}>{t("pb.manage")}</button>}</p>
      ))}
      {rows.length > 0 && <p><button disabled={busy || inCall} onClick={sync}>{t("pb.syncNow")}</button></p>}
      {inCall && <p className="muted">{t("pb.duringCall")}</p>}
      <Status note={note} />
    </section>
  );
}
