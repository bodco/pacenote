// G4: a project's organization part on Windows (the Mac's ProjectOrgSection, OrgCardViews and OrgRegisterViews): where
// its new calls go, the link to an organization project, private by default, the shared project card (everyone on the
// project edits it, If-Match, my edits kept on a newer card) and my colleagues' decisions, tasks and risks of the
// linked project. The core decides and asks the server (livetips_m0.org_projects through pn_server); invites and the
// rest of an organization are in Console.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import type { Answer } from "./team";
import { useAccountChanges } from "./account";
import { MoveProject, OrgContext } from "./orgctx";

const MOD = "livetips_m0.org_projects";
type Org = { id: string; name: string; personal: boolean; allow_private: boolean };
type Linkable = { id: string; name: string; projects: { id: string; name: string }[]; loaded: boolean };
export type Section = { ok: boolean; has_orgs: boolean; target: Org | null; linkable: Linkable[];
  link: { id: string; org: string; name: string; known: boolean } | null; private: boolean; server_sync: boolean;
  orgs?: { id: string; name: string; personal: boolean }[] } & Answer;
export type Card = { description: string; goal: string; client_name: string; client_site: string;
  people: { name: string; role: string; side: string; note: string }[]; glossary: { term: string; note: string }[];
  rules: string[]; languages: string[]; audience: string };
type Member = { id: string; name: string };
export type Shared = { id: string; name: string; card: Card; version: string; updated_by_id: string; updated_by_name: string;
  updated_at: string; members: Member[] };
export type Item = { kind: "decision" | "task" | "risk"; id: string; text: string; who: string; status: string; rev: number;
  edited_by: string; call_date: string; author_id: string; author_name: string; can_edit: boolean; can_delete: boolean;
  due: string; owner_user_id: string };
const STATUSES: Record<Item["kind"], string[]> = { decision: ["made", "proposed", "reverted"], task: ["open", "done", "dropped"], risk: ["open", "closed"] };

function step<R>(op: string, args: Record<string, unknown>): Promise<R & Answer> {
  return invoke<R & Answer>("pn_server", { module: MOD, op, args });
}

// ---------------------------------------------------------------- the card's text forms (OrgCard.peopleText etc.)

const lines = (s: string) => s.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
export const peopleText = (p: Card["people"]) =>
  p.map((x) => [x.name, x.role, x.side, x.note].join(" | ").replace(/( \| )+$/, "")).join("\n");
export function people(text: string): Card["people"] {
  return lines(text).flatMap((l) => {
    const c = l.split("|").map((x) => x.trim());
    if (!c[0]) return [];
    const side = c.length > 2 && ["client", "team", "other"].includes(c[2]!.toLowerCase()) ? c[2]!.toLowerCase() : "client";
    const note = c.length > 3 ? c.slice(3).join(" | ") : c.length > 2 && side !== c[2]!.toLowerCase() ? c[2]! : "";
    return [{ name: c[0], role: c[1] ?? "", side, note }];
  });
}
export const glossaryText = (g: Card["glossary"]) => g.map((x) => (x.note ? `${x.term}: ${x.note}` : x.term)).join("\n");
export function glossary(text: string): Card["glossary"] {
  return lines(text).map((l) => {
    const i = l.indexOf(":");
    return i < 0 ? { term: l, note: "" } : { term: l.slice(0, i).trim(), note: l.slice(i + 1).trim() };
  }).filter((x) => x.term);
}
export function languages(text: string): string[] {
  const seen = new Set<string>();
  return text.split(/[\s,]+/).map((x) => x.toLowerCase()).filter((x) => /^[a-z]{2,3}(-[a-z0-9]{2,8})?$/.test(x) && !seen.has(x) && !!seen.add(x));
}

export function cardProblem(t: T, a: Answer & { key?: string }): string {
  if (a.offline) return t("team.err.network");
  return a.key ? t(a.key, { e: a.error ?? "" }) : t("orgcard.err.other", { e: a.error ?? "" });
}

/** The organization part of one project in Settings > Projects; loaded when it is opened. */
export function ProjectOrgSection({ t, slug, projectName, lang = "en" }: { t: T; slug: string; projectName: string; lang?: string }) {
  const [s, setS] = useState<Section | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const take = (a: Section) => (a.ok ? (setS(a), setErr(null)) : a.error === "private_off"
    ? setErr(t("org.privateOff", { org: (a as unknown as { org: string }).org }))
    : a.signed_in === false ? setS(null) : setErr(cardProblem(t, a)));
  const reload = () => step<Section>("section", { slug }).then(take, (e) => setErr(String(e)));
  const account = useAccountChanges();
  useEffect(() => { reload(); }, [slug, account]);
  if (!s) return err ? <p className="error">{err}</p> : <p className="muted">{t("orgcard.loading")}</p>;
  if (!s.has_orgs) return null;
  const many = s.linkable.length > 1;
  const link = (v: string) => {
    const [org, id] = v ? v.split("|") : ["", ""];
    step<Section>("link", { slug, org, id }).then(take, (e) => setErr(String(e)));
  };
  const allowed = !s.target || s.target.personal || s.target.allow_private;
  return (
    <fieldset data-testid={`org-${slug}`}>
      <legend>{t("proj.org.head")}</legend>
      <p title={t("proj.org.newCalls.help")}>{t("proj.org.newCalls")}: <b>{s.target?.name ?? "-"}</b>{" "}
        <MoveProject t={t} slug={slug} projectName={projectName} orgs={s.orgs ?? []} target={s.target?.id ?? ""} moved={reload} /></p>
      {s.linkable.length > 0 && (
        <>
          <label>{t("proj.org.project")}{" "}
            <select value={s.link ? `${s.link.org}|${s.link.id}` : ""} onChange={(e) => link(e.target.value)} data-testid={`org-link-${slug}`}>
              <option value="">{t("proj.org.none")}</option>
              {s.linkable.flatMap((o) => o.projects.map((op) => (
                <option key={op.id} value={`${o.id}|${op.id}`}>{many ? `${op.name} · ${o.name}` : op.name}</option>
              )))}
              {s.link && !s.link.known && <option value={`${s.link.org}|${s.link.id}`}>{s.link.name ? `${s.link.name} (${t("proj.org.gone")})` : t("proj.org.gone")}</option>}
            </select>
          </label>
          <p className="muted">{t(s.link ? "proj.org.linkedSub" : "proj.org.sub")}</p>
          {s.link && !s.link.known && (
            <p className="note">{t("proj.org.goneSub")} <button className="link" onClick={() => link("")}>{t("proj.org.unlink")}</button></p>
          )}
        </>
      )}
      <label className="check">
        <input type="checkbox" checked={s.private} disabled={!allowed && !s.private}
          onChange={(e) => step<Section>("private", { slug, on: e.target.checked }).then(take, (er) => setErr(String(er)))} />
        {t("proj.org.private")}
      </label>
      <p className="muted">{allowed ? t("proj.org.privateSub") : t("org.privateOff", { org: s.target?.name ?? "" })}</p>
      {err && <p className="error" role="alert">{err}</p>}
      {s.link && s.link.known && (
        <>
          <SharedCard t={t} slug={slug} projectName={projectName} />
          <SharedRegisters t={t} slug={slug} lang={lang} />
          <OrgContext t={t} slug={slug} projectName={projectName} lang={lang} />
        </>
      )}
    </fieldset>
  );
}

type Draft = { description: string; goal: string; client_name: string; client_site: string; people: string; glossary: string;
  rules: string; languages: string; audience: string };
const toDraft = (c: Card): Draft => ({ description: c.description, goal: c.goal, client_name: c.client_name, client_site: c.client_site,
  people: peopleText(c.people), glossary: glossaryText(c.glossary), rules: c.rules.join("\n"), languages: c.languages.join(", "), audience: c.audience });
export const fromDraft = (d: Draft): Card => ({ description: d.description, goal: d.goal, client_name: d.client_name, client_site: d.client_site,
  people: people(d.people), glossary: glossary(d.glossary), rules: lines(d.rules), languages: languages(d.languages), audience: d.audience.trim() });

/** The shared project card: everyone on the project edits it; a newer card keeps my edits and says whose it is. */
export function SharedCard({ t, slug, projectName }: { t: T; slug: string; projectName: string }) {
  const [open, setOpen] = useState(false);
  const [base, setBase] = useState<Shared | null>(null);
  const [d, setD] = useState<Draft | null>(null);
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [changedBy, setChangedBy] = useState<string | null>(null);
  const load = () => step<{ shared: Shared; changed_by?: string | null }>("card", { slug }).then((a) => {
    if (a.ok) { setBase(a.shared); setD(toDraft(a.shared.card)); setNote(null); setChangedBy(a.changed_by ?? null); } else setNote({ text: cardProblem(t, a), error: true });
  }, (e) => setNote({ text: String(e), error: true }));
  // "Copy from this PC": this PC's card fills an empty shared one; nothing is saved before Save
  const copyLocal = () => step<{ card: Card }>("card_local", { slug }).then((a) => {
    if (a.ok) { setD(toDraft(a.card)); setNote({ text: t("orgcard.copiedWin"), error: false }); }
  }, (e) => setNote({ text: String(e), error: true }));
  const empty = (c: Card) => !c.description && !c.goal && !c.client_name && !c.client_site && !c.people.length && !c.glossary.length
    && !c.rules.length && !c.languages.length && !c.audience;
  const dirty = !!base && !!d && JSON.stringify(fromDraft(d)) !== JSON.stringify(fromDraft(toDraft(base.card)));
  useEffect(() => { if (open && !base) load(); }, [open]);
  const save = () => {
    if (!base || !d) return;
    setBusy(true);
    step<{ outcome: string; shared: Shared | null; draft?: Card; conflicts?: string[] }>("card_save", { slug, base, draft: fromDraft(d) }).then((a) => {
      setBusy(false);
      if (!a.ok) { setNote({ text: cardProblem(t, a), error: true }); return; }
      if (a.outcome === "saved" && a.shared) { setBase(a.shared); setD(toDraft(a.shared.card)); setNote({ text: t("orgcard.saved"), error: false }); return; }
      if (a.outcome === "newer") {
        if (!a.shared || !a.draft) { setNote({ text: t("orgcard.err.newerNoRead"), error: true }); return; }
        setBase(a.shared);
        setD(toDraft(a.draft));
        const c = a.conflicts ?? [];
        setNote({ text: t(c.length ? "orgcard.newerBoth" : "orgcard.newer", { who: a.shared.updated_by_name || "?",
          fields: c.map((f) => t(`orgcard.field.${f}`)).join(", ") }), error: c.length > 0 });
        return;
      }
      const key = { read_only: "orgcard.err.readOnly", gone: "orgcard.err.gone", plan: "orgcard.err.plan" }[a.outcome];
      setNote({ text: key ? t(key) : t("orgcard.err.other", { e: a.error ?? a.outcome }), error: true });
    }, (e) => { setBusy(false); setNote({ text: String(e), error: true }); });
  };
  const field = (k: keyof Draft, label: string, rows = 1, prompt?: string) => (
    <label className="block">{label}
      {rows > 1 ? <textarea rows={rows} value={d![k]} placeholder={prompt} onChange={(e) => setD({ ...d!, [k]: e.target.value })} />
        : <input value={d![k]} placeholder={prompt} onChange={(e) => setD({ ...d!, [k]: e.target.value })} />}
    </label>
  );
  return (
    <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)} data-testid={`orgcard-${slug}`}>
      <summary>{t("orgcard.head")}</summary>
      <p className="muted">{t("orgcard.sub", { project: projectName })}</p>
      {changedBy && <p className="note" data-testid={`orgcard-changed-${slug}`}>{t("orgcard.changedSincePrep", { who: changedBy })}</p>}
      {base && d && (
        <>
          {field("description", t("orgcard.field.description"), 3)}
          {field("goal", t("orgcard.field.goal"), 2)}
          {field("client_name", t("orgcard.client"))}
          {field("client_site", t("orgcard.site"))}
          {field("people", t("orgcard.people"), 4, t("orgcard.peoplePrompt"))}
          {field("glossary", t("orgcard.field.glossary"), 3, t("orgcard.glossaryPrompt"))}
          {field("rules", t("orgcard.rules"), 3, t("orgcard.rulesPrompt"))}
          {field("languages", t("orgcard.languages"))}
          {field("audience", t("orgcard.audience"), 1, t("orgcard.audiencePrompt"))}
          {base.updated_by_name && <p className="muted">{t("orgcard.changedBy", { who: base.updated_by_name,
            when: base.updated_at ? new Date(base.updated_at).toLocaleDateString() : "" })}</p>}
          {base.members.length > 0 && <p className="muted">{t("orgcard.members")}: {base.members.map((m) => m.name).join(", ")}</p>}
          <p>
            <button className="primary" disabled={busy} onClick={save}>{t("common.save")}</button>{" "}
            <button disabled={busy} onClick={load}>{t("orgcard.reload")}</button>
            {empty(base.card) && !dirty && <>{" "}<button title={t("orgcard.copyLocalWin.help")} onClick={copyLocal}>{t("orgcard.copyLocalWin")}</button></>}
          </p>
        </>
      )}
      {note && <p className={note.error ? "error" : "note"} role="status">{note.text}</p>}
    </details>
  );
}

/** "from Emily's call, Dec 20". */
function fromLine(t: T, i: Item, lang: string): string {
  const d = i.call_date ? new Date(i.call_date) : null;
  const day = d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { month: "short", day: "numeric" }) : "";
  return t("orgreg.from", { who: i.author_name || t("team.someone"), day });
}

/** My colleagues' decisions, tasks and risks of the linked project; status, owner and due date as the server allows. */
export function SharedRegisters({ t, slug, lang = "en" }: { t: T; slug: string; lang?: string }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Item[] | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [me, setMe] = useState("");
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null);
  const [ask, setAsk] = useState<string | null>(null);
  const load = () => step<{ items: Item[]; members: Member[]; me: string }>("registers", { slug }).then((a) => {
    if (a.ok) { setItems(a.items); setMembers(a.members); setMe(a.me); } else setNote({ text: cardProblem(t, a), error: true });
  }, (e) => setNote({ text: String(e), error: true }));
  useEffect(() => { if (open && !items) load(); }, [open]);
  const done = (a: { outcome: string; error?: string }, ok: string) => {
    if (a.outcome === "saved") { setNote({ text: ok, error: false }); return true; }
    const key = { newer: "orgreg.err.newer", read_only: "orgreg.err.readOnly", gone: "orgreg.err.gone", plan: "orgcard.err.plan" }[a.outcome];
    setNote({ text: key ? t(key) : t("orgcard.err.other", { e: a.error ?? a.outcome }), error: true });
    if (a.outcome === "newer" || a.outcome === "gone") load();
    return false;
  };
  const change = (i: Item, c: { status?: string; due?: string; owner?: string }) => {
    const owner = c.owner === undefined ? "" : members.find((m) => m.id === c.owner)?.name ?? "";
    step<{ outcome: string; item: Item }>("register_change", { slug, item: i, change: c, me, owner_name: owner }).then((a) => {
      if (a.ok && done(a, t("orgcard.saved"))) setItems((l) => (l ?? []).map((x) => (x.id === i.id && x.kind === i.kind ? a.item : x)));
      else if (!a.ok) setNote({ text: cardProblem(t, a), error: true });
    }, (e) => setNote({ text: String(e), error: true }));
  };
  const remove = (i: Item) => step<{ outcome: string }>("register_delete", { slug, item: i }).then((a) => {
    setAsk(null);
    if (a.ok && done(a, t("orgreg.deleted"))) setItems((l) => (l ?? []).filter((x) => !(x.id === i.id && x.kind === i.kind)));
  }, (e) => setNote({ text: String(e), error: true }));
  const name = (id: string) => members.find((m) => m.id === id)?.name ?? "";
  return (
    <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)} data-testid={`orgreg-${slug}`}>
      <summary>{t("orgreg.headWin")}</summary>
      {items && items.length === 0 && <p className="muted">{t("team.none")}</p>}
      {items && items.length > 0 && (
        <ul className="plain">
          {items.map((i) => (
            <li key={i.kind + i.id}>
              <b>{t(`orgreg.kindWin.${i.kind}`)}</b> {i.text}
              <span className="muted"> · {fromLine(t, i, lang)}{i.who ? ` · ${i.who}` : ""}
                {i.edited_by && i.edited_by !== i.author_id ? ` · ${t("orgreg.changedBy", { who: i.edited_by === me ? t("orgcard.you") : name(i.edited_by) || "?" })}` : ""}</span>
              <div className="row">
                <label>{t("orgreg.status")}{" "}
                  <select value={i.status} disabled={!i.can_edit} onChange={(e) => change(i, { status: e.target.value })}>
                    {STATUSES[i.kind].map((s) => <option key={s} value={s}>{t(`orgreg.st.${i.kind}.${s}`)}</option>)}
                  </select>
                </label>
                {i.kind === "task" && (
                  <>
                    <label>{t("orgreg.owner")}{" "}
                      <select value={i.owner_user_id} disabled={!i.can_edit} onChange={(e) => change(i, { owner: e.target.value })}>
                        <option value="">{t("orgreg.owner.none")}</option>
                        {members.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                      </select>
                    </label>
                    <label>{t("orgreg.due.label")}{" "}
                      <input type="date" value={i.due} disabled={!i.can_edit} onChange={(e) => change(i, { due: e.target.value })} />
                    </label>
                  </>
                )}
                {i.can_delete && (ask === i.kind + i.id ? (
                  <>
                    <span className="note">{t("orgreg.delete.sub", { who: i.author_name || t("team.someone") })}</span>
                    <button onClick={() => remove(i)}>{t("orgreg.delete.ok")}</button>
                    <button onClick={() => setAsk(null)}>{t("common.cancel")}</button>
                  </>
                ) : <button className="link" onClick={() => setAsk(i.kind + i.id)}>{t("orgreg.delete")}</button>)}
                {!i.can_edit && <span className="muted">{t(i.kind === "task" ? "orgreg.readOnly.task" : "orgreg.readOnly")}</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {note && <p className={note.error ? "error" : "note"} role="status">{note.text}</p>}
    </details>
  );
}
