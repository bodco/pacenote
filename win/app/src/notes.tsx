// C3: the notes of a call inside the window, for the last call (after it ends) and for earlier calls (Home, Recent
// calls). The text comes from pn_call_notes by the call's id (never a path from the page) and is drawn by markdown.tsx,
// which makes no HTML. Copy puts the Markdown on the clipboard; Save as Markdown asks the shell for a Save dialog and
// writes the same text there (pn_notes_save), as the Mac's CallExport does with its .md format.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { Markdown } from "./markdown";
import { ProblemText, Title } from "./screens";

/** The clipboard of the webview; the old textarea copy when the async API is missing or refused. */
export async function copyText(text: string): Promise<void> {
  try {
    if (globalThis.navigator?.clipboard?.writeText) {
      await globalThis.navigator.clipboard.writeText(text);
      return;
    }
  } catch {
    // fall through to the textarea copy
  }
  const box = document.createElement("textarea");
  box.value = text;
  box.setAttribute("readonly", "");
  box.style.position = "fixed";
  box.style.opacity = "0";
  document.body.appendChild(box);
  box.select();
  const ok = document.execCommand?.("copy") ?? false;
  box.remove();
  if (!ok) throw new Error("The clipboard did not take the text");
}

type Note = { k: "copied" } | { k: "saved"; name: string } | { k: "problem"; what: string; detail: string };

/** `shown`: the text the call page shows (PB-400: without the Decisions and Risks it lists itself); Copy and Save as
 * Markdown always take the full notes. */
export function NotesBody({ c, id, shown }: { c: Ctx; id: string | null; shown?: string | null }) {
  const { t } = c;
  const [text, setText] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setText(null);
    setErr(null);
    setNote(null);
    if (!id) return;
    invoke<string>("pn_call_notes", { id }).then(setText, (e) => setErr(e == null ? "" : String(e)));
  }, [id, c.notes?.ok]);
  if (!id) return <p className="muted">{t("notes.empty")}</p>;
  if (err !== null) return <ProblemText t={t} what="problem.notesOpen" detail={err} testId="notes-error" />;
  if (text === null) return <p className="muted" aria-live="polite">{t("notes.loading")}</p>;
  if (!text.trim()) return <p className="muted">{t("notes.empty")}</p>;

  const copy = () => {
    copyText(text).then(
      () => setNote({ k: "copied" }),
      (e) => setNote({ k: "problem", what: "problem.notesCopy", detail: String(e) }),
    );
  };
  const save = () => {
    setBusy(true);
    invoke<string | null>("pn_notes_save", { id })
      .then(
        (name) => setNote(name ? { k: "saved", name } : null),
        (e) => setNote({ k: "problem", what: "problem.notesSave", detail: e == null ? "" : String(e) }),
      )
      .finally(() => setBusy(false));
  };
  return (
    <>
      <article data-testid="notes-body"><Markdown text={shown ?? text} /></article>
      <div className="row actions" data-testid="notes-actions">
        <button onClick={copy}>{t("after.copy")}</button>
        <button disabled={busy} onClick={save}>{t("tr.saveMd")}</button>
      </div>
      <div aria-live="polite" data-testid="notes-note">
        {note?.k === "copied" && <p className="muted">{t("page.mn.copied")}</p>}
        {note?.k === "saved" && <p className="muted">{t("export.saved", { name: note.name })}</p>}
        {note?.k === "problem" && <ProblemText t={t} what={note.what} detail={note.detail} />}
      </div>
    </>
  );
}

export function NotesScreen({ c, id, back }: { c: Ctx; id: string; back: () => void }) {
  const { t } = c;
  const row = c.recent.find((r) => r.id === id);
  return (
    <main className="screen" aria-labelledby="h">
      <Title id="h">{row?.title ?? t("notes.title")}</Title>
      {row && <p className="muted">{row.date}{row.time ? ` ${row.time}` : ""}</p>}
      <section className="card"><NotesBody c={c} id={id} /></section>
      <div className="row actions"><button onClick={back}>{t("notes.back")}</button></div>
    </main>
  );
}
