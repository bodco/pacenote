// W15 on the call page (the Mac's CallPage menu, CallExport.swift, CallDeleteFlow.swift, NotesRewrite.swift):
// Export (Word or Markdown, sections, the text editable first), Delete call (to the Recycle Bin, after a confirm),
// Rewrite notes when the speakers changed after the notes, and Revise by instruction for the follow-up draft.
// The core does the work; the page names the call by its id only.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { emit, listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import type { Followup } from "./history";
import { optional } from "./optional";
import { refusalText } from "./storage";
import "./w15.css";

export type Draft = { title: string; sections: string[]; text: string; notes: boolean };
export type Selection = { key: string; files: string[]; folder: string | null; bytes: number; mode?: string };

const COPY_WHY = new Set(["offline", "server", "busy", "copy_unreadable", "not_signed_in", "locked", "list_failed", "server_left"]);

/** G8 (SX3Delete.needsChoice): the server holds the only copy (M2) or the copy here follows it (M3). */
export function needsChoice(mode: string | undefined): boolean {
  return mode === "server" || mode === "server_copy";
}

/** "2 files, 1.4 MB" */
export function sizeText(bytes: number): string {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  if (bytes >= 1e3) return `${Math.round(bytes / 1e3)} KB`;
  return `${bytes} B`;
}

export function ExportPanel({ c, id, close }: { c: Ctx; id: string; close: () => void }) {
  const { t } = c;
  const [d, setD] = useState<Draft | null>(null);
  const [chosen, setChosen] = useState<string[] | null>(null);
  const [withTranscript, setWithTranscript] = useState(false);
  const [format, setFormat] = useState<"docx" | "md" | "gdoc">("docx");
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    optional<Draft>("pn_call_export", { id, op: "draft", sections: chosen, transcript: withTranscript }).then(
      (r) => { if (r.available) { setD(r.value); setText(r.value.text); if (chosen === null) setChosen(r.value.sections); } },
      (e) => setMsg(String(e)),
    );
  }, [id, chosen, withTranscript]);
  const save = () => {
    setBusy(true);
    if (format === "gdoc") {
      // F1, C3: the edited text as a Google Doc in the Drive account's My Drive, opened in the browser
      optional<{ ok: boolean; account?: string; error?: string }>("pn_google_doc", { text, title: d?.title ?? "Call" }).then((r) => {
        if (!r.available) return;
        const e = r.value.error;
        setMsg(r.value.ok ? t("w15.export.gdocDone", { email: r.value.account ?? "" }) : t(`drive.error.${e === "no_account" || e === "reconnect" || e === "offline" ? e : "drive"}`));
      }, (e) => setMsg(String(e))).finally(() => setBusy(false));
      return;
    }
    invoke<{ path?: string; cancelled?: boolean }>("pn_call_export", { id, op: "save", format, text, title: d?.title ?? "Call" }).then(
      (r) => { if (r.path) setMsg(t("w15.export.saved", { path: r.path })); },
      (e) => setMsg(String(e)),
    ).finally(() => setBusy(false));
  };
  const toggle = (s: string) => setChosen((x) => (x ?? []).includes(s) ? (x ?? []).filter((y) => y !== s) : [...(x ?? []), s]);
  return (
    <section className="card" aria-labelledby="h-export" data-testid="export">
      <h2 id="h-export">{t("w15.export.title")}</h2>
      <div className="row" role="radiogroup" aria-label={t("w15.export.format")}>
        {(["docx", "md", "gdoc"] as const).map((f) => (
          <label key={f}><input type="radio" name="fmt" checked={format === f} onChange={() => setFormat(f)} /> {t(`w15.export.${f}`)}</label>
        ))}
      </div>
      {d && (
        <fieldset className="row">
          <legend>{t("w15.export.include")}</legend>
          {d.sections.map((s) => <label key={s}><input type="checkbox" checked={(chosen ?? []).includes(s)} onChange={() => toggle(s)} /> {s}</label>)}
          <label><input type="checkbox" checked={withTranscript} onChange={(e) => setWithTranscript(e.target.checked)} /> {t("callpage.tab.transcript")}</label>
        </fieldset>
      )}
      {d && !d.notes && <p className="muted">{t("notes.empty")}</p>}
      <label className="field">{t("w15.export.edit")}
        <textarea rows={14} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <p className="muted">{t("w15.export.note")}</p>
      <div className="row">
        <button className="primary" disabled={busy || !text.trim()} onClick={save}>{t(`w15.export.save.${format}`)}</button>
        <button onClick={close}>{t("w15.common.close")}</button>
      </div>
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}

/** The call has a copy on the Pacenote server the delete can remove (call_sync status kinds with a server call). */
export function serverCopy(kind: string | undefined): boolean {
  return kind === "synced" || kind === "failed" || kind === "syncing";
}

/** The call's Notion page as the core's call_delete_notion plan sees it. */
export type NotionPlan = { exists: boolean; kind: "own_page" | "section" | "unconfirmed" | null; url: string | null; extras?: NotionExtra[] };
/** A decision or risk page made from the call (`.notion.json`); `ok` false: no page id, shown but never sent. */
export type NotionExtra = { type: "decisions" | "risks"; id: string; name: string; url: string; ok: boolean };

/** The HubSpot part of Delete call (`call_delete_hubspot plan`): the Call and the notes and tasks Pacenote made. */
export type HubSpotPlan = { connected: boolean; linked: boolean; call: boolean; portal: string; extras: HubSpotExtra[] };
export type HubSpotExtra = { type: "tasks" | "notes"; id: string; name: string; url: string; ok: boolean; why: string | null };

/** A HubSpot item by its label, a note by its kind (the Mac shows notes without a name). */
export function hubspotNames(t: (k: string, v?: Record<string, string | number>) => string, xs: HubSpotExtra[]): NotionExtra[] {
  return xs.map((x) => ({ type: "decisions", id: x.id, url: x.url, ok: x.ok,
    name: x.name || t(x.type === "tasks" ? "w15.delete.hsTask" : "w15.delete.hsNote") }));
}

/** The names under the Made from this call box: the first five, then "and N more" (the Mac's list). */
export function extraNames(t: (k: string, v?: Record<string, string | number>) => string, xs: NotionExtra[]): string {
  const names = xs.slice(0, 5).map((x) => x.name);
  return xs.length > 5 ? `${names.join(", ")} ${t("call.delete.extras.more", { n: xs.length - 5 })}` : names.join(", ");
}

/** Only Pacenote's own page or its section is deleted; an unconfirmed page is opened in Notion by the PM (D4). */
export function notionDeletes(p: NotionPlan): boolean {
  return p.exists && (p.kind === "own_page" || p.kind === "section");
}

/** The core's no_access reads as the Mac's callEdit.err.noAccess. */
export function notionWhy(t: (k: string) => string, e: string): string {
  return e === "no_access" ? t("callEdit.err.noAccess") : e;
}

export function DeletePanel({ c, id, close, deleted }: { c: Ctx; id: string; close: () => void; deleted: () => void }) {
  const { t } = c;
  const [sel, setSel] = useState<Selection | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  // W15 (C11, PB-6 server step): a call with a copy on the Pacenote server can lose it in the same step
  const [server, setServer] = useState<boolean | null>(null);
  // W15 (C11, PB-6 4.4 Notion): the call's own page to Notion's trash, or Pacenote's section on the PM's page
  const [notion, setNotion] = useState<NotionPlan | null>(null);
  const [notionOn, setNotionOn] = useState(true);
  // W15 (C11, PB-6 4.4 Extras): the decision and risk pages made from the call, default keep (owner decision D2)
  const [extrasOn, setExtrasOn] = useState(false);
  const extras = notion?.extras ?? [];
  // W15 (C11, PB-6 4.4 HubSpot): the Call (ticked) and what the call made in HubSpot (default keep)
  const [hs, setHs] = useState<HubSpotPlan | null>(null);
  const [hsOn, setHsOn] = useState(true);
  const [hsExtrasOn, setHsExtrasOn] = useState(false);
  const hsExtras = hs?.extras ?? [];
  const hsCall = !!hs?.linked && hs.call && hs.connected;
  useEffect(() => {
    optional<NotionPlan>("pn_call_delete", { id, op: "notion_plan" }).then(
      (r) => r.available && (r.value?.exists || (r.value?.extras ?? []).length > 0) && setNotion(r.value),
      () => {},
    );
    optional<HubSpotPlan>("pn_call_delete", { id, op: "hubspot_plan" }).then(
      (r) => r.available && r.value && (r.value.call || (r.value.extras ?? []).length > 0) && setHs(r.value),
      () => {},
    );
    optional<Selection>("pn_call_delete", { id, op: "select" }).then((r) => r.available && setSel(r.value), (e) => setMsg(refusalText(t, e)));
    optional<{ status?: { kind?: string } }>("pn_call_sync", { id, op: "status" }).then(
      (r) => { if (r.available && serverCopy(r.value?.status?.kind)) setServer(true); },
      () => {},
    );
  }, [id]);
  // G8 (M3): in a copy on this PC the core deletes the call's objects on the server and its entries in the copy first,
  // or the copy brings the files back from the server; a refusal keeps every file here. G8 (M2): a call of a project on
  // the server alone that is still in the project folder takes the same step, so its objects without a call id (the
  // .work archive) never stay behind under the Delete everywhere button
  const copy = needsChoice(sel?.mode);
  const local = () => invoke<{ state?: string; ok?: boolean; error?: string; stage?: string }>("pn_call_delete", { id, op: copy ? "copy_delete" : "delete" }).then(
    (r) => {
      if (copy && r?.ok !== true && r?.stage === "files") {
        setMsg(t("storageWin.delete.filesFailed", { why: r?.error ?? "" }));
        setBusy(false);
        return;
      }
      if (copy && r?.ok !== true) {
        const e = r?.error === "not signed in" ? "not_signed_in" : r?.error;
        const why = e && COPY_WHY.has(e) ? t(`storageWin.delete.why.${e}`) : (e ?? "");
        setMsg(t("storageWin.delete.copyFailed", { why }));
        setBusy(false);
        return;
      }
      deleted();
    },
    (e) => { setMsg(String(e)); setBusy(false); },
  );
  const withPage = () => {
    if (!notion || !notionDeletes(notion) || !notionOn) { local(); return; }
    invoke<{ state?: string }>("pn_call_delete", { id, op: "notion" }).then(
      () => local(),
      (e) => { setMsg(t("w15.delete.notionFailed", { why: notionWhy(t, String(e)) })); setBusy(false); },
    );
  };
  // the extras go before their parent place (PB-6 4.3 step 3); a failure keeps the call and everything else for Retry
  const withNotion = () => {
    if (!extrasOn || !extras.some((x) => x.ok)) { withPage(); return; }
    invoke<{ state?: string }>("pn_call_delete", { id, op: "notion_extras" }).then(
      () => withPage(),
      (e) => { setMsg(t("w15.delete.notionFailed", { why: notionWhy(t, String(e)) })); setBusy(false); },
    );
  };
  // HubSpot before Notion (PB-6 4.3: CallDelete.extrasOrder), its extras before the Call
  const hubspotFailed = (e: unknown) => { setMsg(t("w15.delete.hubspotFailed", { why: String(e) })); setBusy(false); };
  const withHubSpotCall = () => {
    if (!hsCall || !hsOn) { withNotion(); return; }
    invoke("pn_call_delete", { id, op: "hubspot" }).then(() => withNotion(), hubspotFailed);
  };
  const withHubSpot = () => {
    if (!hsExtrasOn || !hs?.connected || !hsExtras.some((x) => x.ok)) { withHubSpotCall(); return; }
    invoke("pn_call_delete", { id, op: "hubspot_extras" }).then(() => withHubSpotCall(), hubspotFailed);
  };
  const run = () => {
    setBusy(true);
    setMsg(null);
    if (!server) { withHubSpot(); return; }
    // the server first: its state file goes to the Recycle Bin with the call, and a failure keeps everything for Retry
    invoke<{ ok?: boolean; error?: string }>("pn_call_sync", { id, op: "remove" }).then(
      (r) => {
        if (r && r.ok === false) { setMsg(t("w15.delete.serverFailed", { why: r.error ?? "" })); setBusy(false); return; }
        withHubSpot();
      },
      (e) => { setMsg(t("w15.delete.serverFailed", { why: String(e) })); setBusy(false); },
    );
  };
  return (
    <section className="card danger-zone" role="alertdialog" aria-labelledby="h-delete" aria-describedby="d-delete" data-testid="delete">
      <h2 id="h-delete">{t("w15.delete.title")}</h2>
      <p id="d-delete">{sel ? t("w15.delete.body", { n: sel.files.length, size: sizeText(sel.bytes) }) : t("callpage.loading")}</p>
      {sel?.folder && <p className="muted">{t("w15.delete.folder")}</p>}
      <p className="muted">{t("w15.delete.where")}</p>
      {server !== null && (
        <label className="check" data-testid="delete-server">
          <input type="checkbox" checked={server} onChange={(e) => setServer(e.target.checked)} /> {t("w15.delete.server")}
        </label>
      )}
      {notion && notionDeletes(notion) && (
        <label className="check" data-testid="delete-notion">
          <input type="checkbox" checked={notionOn} onChange={(e) => setNotionOn(e.target.checked)} /> {t(notion.kind === "section" ? "call.delete.notionSection" : "call.delete.notion")}
        </label>
      )}
      {notion?.exists && !notionDeletes(notion) && <p className="muted" data-testid="delete-notion-open">{t("call.delete.notionUnconfirmed")}</p>}
      {hs?.call && (
        <label className="check" data-testid="delete-hubspot">
          <input type="checkbox" checked={hsOn && hsCall} disabled={!hsCall} onChange={(e) => setHsOn(e.target.checked)} /> {t("call.delete.hubspot")}
        </label>
      )}
      {hs?.call && !hs.connected && <p className="muted">{t("call.delete.why.hubspotNotConnected")}</p>}
      {hsExtras.length > 0 && (
        <div data-testid="delete-hubspot-extras">
          <h3>{t("call.delete.extras.title")}</h3>
          <label className="check">
            <input type="checkbox" checked={hsExtrasOn} disabled={!hs?.connected || !hsExtras.some((x) => x.ok)} onChange={(e) => setHsExtrasOn(e.target.checked)} /> {t("call.delete.extras.hubspot")}
          </label>
          <p className="muted">{extraNames(t, hubspotNames(t, hsExtras))}</p>
          {hsExtras.some((x) => x.why === "by_hand") && <p className="muted">{t("call.delete.extras.contactByHand")}</p>}
          {!hsExtrasOn && <p className="muted">{t("call.delete.extras.kept", { system: "HubSpot" })}</p>}
        </div>
      )}
      {extras.length > 0 && (
        <div data-testid="delete-extras">
          <h3>{t("call.delete.extras.title")}</h3>
          <label className="check">
            <input type="checkbox" checked={extrasOn} disabled={!extras.some((x) => x.ok)} onChange={(e) => setExtrasOn(e.target.checked)} /> {t("call.delete.extras.notion")}
          </label>
          <p className="muted">{extraNames(t, extras)}</p>
          {!extrasOn && <p className="muted">{t("call.delete.extras.kept", { system: "Notion" })}</p>}
        </div>
      )}
      {needsChoice(sel?.mode) ? (
        // G8 (spec 4.5): Export first is the default and deletes nothing; Delete everywhere runs the ticks
        <>
          <p className="muted">{t("storage.delete.choose")}</p>
          <div className="row">
            <button onClick={close}>{t("w15.common.cancel")}</button>
            <button className="danger" disabled={busy || !sel || !sel.files.length} onClick={run}>{busy ? t("w15.delete.deleting") : t("storage.delete.everywhere")}</button>
            <button className="primary" autoFocus onClick={() => { close(); void emit("pn://goto", "settings:storage.where"); }}>{t("storage.delete.exportFirst")}</button>
          </div>
        </>
      ) : (
        <div className="row">
          <button className="danger" disabled={busy || !sel || !sel.files.length} onClick={run}>{busy ? t("w15.delete.deleting") : t("w15.delete.confirm")}</button>
          <button onClick={close} autoFocus>{t("w15.common.cancel")}</button>
        </div>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}

/** The bar when the speakers changed after the notes were written: Rewrite notes, its progress and error. */
export function RewriteBar({ c, id }: { c: Ctx; id: string }) {
  const { t } = c;
  const [stale, setStale] = useState(false);
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const check = () => optional<boolean>("pn_notes_stale", { id }).then((r) => r.available && setStale(r.value), () => {});
    check();
    // W15 (A14): a speakers change on this page makes the notes out of date at once
    const changed = (e: Event) => { if ((e as CustomEvent).detail === id) check(); };
    window.addEventListener("pn:speakers-changed", changed);
    const sub = listen<{ ok: boolean; error: string | null; id?: string }>("pn://call-notes", (e) => {
      if (e.payload.id !== id) return; // the notes of another call (the start writes owed notes one by one)
      if (e.payload.ok) { setRunning(false); setStale(false); } else if (e.payload.error) { setRunning(false); setErr(e.payload.error); }
    });
    return () => { sub.then((f) => f()); window.removeEventListener("pn:speakers-changed", changed); };
  }, [id]);
  if (!stale && !running) return null;
  const start = () => {
    setRunning(true);
    setErr(null);
    invoke("pn_notes_rewrite", { id }).catch((e) => { setRunning(false); setErr(String(e)); });
  };
  return (
    <div className="note" data-testid="rewrite" aria-live="polite">
      <p>{t(running ? "w15.rewrite.running" : "w15.rewrite.stale")}</p>
      {!running && <button onClick={start}>{t(err ? "w15.rewrite.again" : "w15.rewrite.go")}</button>}
      {err && <p className="err">{err}</p>}
    </div>
  );
}

type Owed = { owed?: boolean; tries?: number; last_error?: string | null; stopped?: boolean; waits?: boolean };

/** Owed notes (QA live, 0.36.1; the Mac's CallPage.noNotes): a call without notes whose files are here offers Make
 * meeting notes (the Mac's words). A call of a project on the server alone that stays on this PC for its notes says
 * so, and the person can send it without notes. `made` when the notes are there. */
export function MakeNotes({ c, id, made }: { c: Ctx; id: string; made: () => void }) {
  const { t } = c;
  const [owed, setOwed] = useState<Owed | null>(null);
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  useEffect(() => {
    optional<Owed>("pn_notes_owed", { id, op: "status" }).then((r) => r.available && setOwed(r.value), () => {});
    const sub = listen<{ ok: boolean; error: string | null; id?: string }>("pn://call-notes", (e) => {
      if (e.payload.id !== id) return; // the notes of another call (the start writes owed notes one by one)
      if (e.payload.ok) { setRunning(false); made(); } else if (e.payload.error) { setRunning(false); setErr(e.payload.error); }
    });
    return () => { sub.then((f) => f()); };
  }, [id]);
  const start = () => {
    setRunning(true);
    setErr(null);
    invoke("pn_notes_make", { id }).catch((e) => { setRunning(false); setErr(String(e)); });
  };
  const decline = () => {
    invoke("pn_notes_owed", { id, op: "declined" }).then(() => { setSent(true); setOwed(null); }, (e) => setErr(String(e)));
  };
  return (
    <div className="note" data-testid="make-notes" aria-live="polite">
      <p>{t(running ? "page.mn.making" : "page.mn.noneNoNotes")}</p>
      {owed?.waits && !sent && <p data-testid="notes-wait">{t("notesWin.waits")}</p>}
      {sent && <p className="muted">{t("notesWin.sent")}</p>}
      {!running && <><button className="primary" onClick={start}>{t("page.mn.make")}</button>{" "}
        {owed?.waits && !sent && <button onClick={decline}>{t("notesWin.sendWithout")}</button>}</>}
      {!running && <p className="muted">{t("page.mn.costFull")}</p>}
      {(err || owed?.last_error) && <p className="err">{err ?? t("notesWin.lastTry", { why: owed?.last_error ?? "" })}</p>}
    </div>
  );
}

/** Revise the follow-up draft by an instruction in plain words ("shorter", "more formal", "add the date"). */
export function ReviseBox({ c, id, draft, written, done }: { c: Ctx; id: string; draft: Followup; written?: Followup | null; done: (d: Followup) => void }) {
  const { t } = c;
  const [ins, setIns] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const go = () => {
    setBusy(true);
    setErr(null);
    invoke<{ subject?: string; body?: string }>("pn_call_followup", { id, draft: { subject: draft.subject, body: draft.body }, instruction: ins.trim(), ...(written ? { written } : {}) }).then(
      (v) => { if (v?.body) { done({ ...draft, subject: v.subject ?? draft.subject, body: v.body }); setIns(""); } else setErr(""); },
      (e) => setErr(String(e)),
    ).finally(() => setBusy(false));
  };
  return (
    <form className="row" onSubmit={(e) => { e.preventDefault(); if (ins.trim()) go(); }}>
      <input className="grow" aria-label={t("w15.revise.label")} placeholder={t("w15.revise.placeholder")} value={ins} onChange={(e) => setIns(e.target.value)} />
      <button type="submit" disabled={busy || !ins.trim()}>{busy ? t("w15.revise.busy") : t("w15.revise.go")}</button>
      {err !== null && <p className="err">{err || t("problem.followup")}</p>}
    </form>
  );
}
