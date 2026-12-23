// G8: the files part of a project's storage in Settings > Projects (the Mac's ProjectStoragePage exclusion section and
// OwnFilesView): "Not uploaded" (the project's sync exclusions, sent with every move, switch and pass of the copy) and,
// for a project kept as the server and a copy on this PC, the files removed from the folder that are still on the
// server, with Keep, and the restore notices. The core keeps both lists (livetips_m0.sx3_drive's local ops, sx3_local).
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";

export type Excl = { patterns: string[]; archive_exts: string[]; exclude_archive_mb: number | null; exclude_file_mb: number | null };
type ExclAnswer = { ok: boolean; error?: string; exclusions?: Excl; defaults?: boolean; changed?: boolean; uncounted?: boolean; folders?: string[] };
export type Copy = { removed: string[]; notices: { file: string; days: number }[]; keep_days?: number };
type CopyAnswer = { ok: boolean; error?: string } & Partial<Copy>;

function sx3<R>(op: string, slug: string, args: Record<string, unknown> = {}): Promise<R> {
  return invoke<R>("pn_sx3", { op, slug, args });
}

const STEP = 10;

/** "Not uploaded": the patterns, Add pattern, Add folder (a folder of the project), the two size limits and Restore defaults. */
export function Exclusions({ t, slug }: { t: T; slug: string }) {
  const [x, setX] = useState<Excl | null>(null);
  const [isDefault, setDefault] = useState(true);
  const [folders, setFolders] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null);
  useEffect(() => {
    sx3<ExclAnswer>("exclusions", slug, { action: "get" }).then((a) => {
      if (a.ok && a.exclusions) { setX(a.exclusions); setDefault(!!a.defaults); setFolders(a.folders ?? []); }
    }, () => {});
  }, [slug]);
  if (!x) return null;
  const change = (args: Record<string, unknown>) => {
    setNote(null);
    sx3<ExclAnswer>("exclusions", slug, args).then((a) => {
      if (!a.ok) { setNote({ error: true, text: a.error === "outside_project" ? t("storageFilesWin.outside") : t("storageFilesWin.notSaved") }); return; }
      if (a.exclusions) { setX(a.exclusions); setDefault(!!a.defaults); }
      if (a.uncounted) setNote({ error: false, text: t("storageFilesWin.uncounted") });
    }, (e) => setNote({ error: true, text: String(e) }));
  };
  const add = () => { const p = draft.trim(); if (!p) return; setDraft(""); change({ action: "add", pattern: p }); };
  const limit = (which: "file" | "archive", value: number | null, fallback: number) => (
    <p>
      <label className="check">
        <input type="checkbox" checked={value !== null} onChange={(e) => change({ action: "limit", which, mb: e.target.checked ? fallback : null })} />
        {" "}{t(which === "file" ? "excl.maxFile" : "excl.maxArchive", { n: value === null ? "-" : value })}
      </label>
      {value !== null && (
        <>
          {" "}<button aria-label={`${which} -${STEP}`} onClick={() => change({ action: "limit", which, mb: Math.max(1, value - STEP) })}>-</button>
          {" "}<button aria-label={`${which} +${STEP}`} onClick={() => change({ action: "limit", which, mb: value + STEP })}>+</button>
        </>
      )}
    </p>
  );
  return (
    <div data-testid={`exclusions-${slug}`}>
      <h3>{t("excl.title")}</h3>
      <p className="muted">{t("storageFilesWin.sub")}</p>
      <p className="muted">{t("excl.callsNote")}</p>
      <ul>
        {x.patterns.map((p) => (
          <li key={p}><code>{p}</code>{" "}
            <button aria-label={t("storageFilesWin.remove", { pattern: p })} onClick={() => change({ action: "remove", pattern: p })}>-</button>
          </li>
        ))}
      </ul>
      <p>
        <input aria-label={t("excl.addPattern")} placeholder={t("excl.pattern.hint")} value={draft}
          onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") add(); }} />
        {" "}<button disabled={!draft.trim()} onClick={add}>{t("excl.addPattern")}</button>
      </p>
      {folders.length > 0 && (
        <p>
          <label>{t("excl.addFolder")}{" "}
            <select aria-label={t("excl.addFolder")} value="" onChange={(e) => { if (e.target.value) change({ action: "folder", folder: e.target.value }); }}>
              <option value="">{t("storageFilesWin.pickFolder")}</option>
              {folders.map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
          </label>
        </p>
      )}
      {limit("file", x.exclude_file_mb, 200)}
      {limit("archive", x.exclude_archive_mb, 50)}
      <p><button disabled={isDefault} onClick={() => change({ action: "reset" })}>{t("excl.reset")}</button></p>
      {note && <p className={note.error ? "error" : "note"} role="status">{note.text}</p>}
    </div>
  );
}

/** M3: the restore notices and "Removed from your folder, still on the server" with Keep; the watcher's passes update it. */
export function CopyFiles({ t, slug }: { t: T; slug: string }) {
  const [c, setC] = useState<Copy | null>(null);
  const take = (a: CopyAnswer) => { if (a.ok !== false && a.removed) setC({ removed: a.removed, notices: a.notices ?? [], keep_days: a.keep_days }); };
  useEffect(() => {
    sx3<CopyAnswer>("copy", slug).then(take, () => {});
    let off: (() => void) | undefined;
    listen<{ slug: string; copy?: Copy }>("pn://sx3-copy", (m) => {
      if (m.payload.slug === slug && m.payload.copy?.removed) setC(m.payload.copy);
    }).then((u) => { off = u; });
    return () => off?.();
  }, [slug]);
  if (!c) return null;
  return (
    <div data-testid={`copy-${slug}`}>
      <p className="muted">{t("storage.copy.readOnly")}</p>
      {c.notices.map((n) => (
        <p key={n.file} className="note" role="status">
          {t("storage.m3.restored.notice", { file: n.file, days: n.days })}{" "}
          <button onClick={() => { void sx3<CopyAnswer>("notice_dismiss", slug, { file: n.file }).then(take); }}>{t("common.ok")}</button>
        </p>
      ))}
      {c.removed.length > 0 && (
        <>
          <h3>{t("storage.ownRemoved.title")}</h3>
          <p className="muted">{t("storageFilesWin.removedSub")}</p>
          <ul>
            {c.removed.map((r) => (
              <li key={r}><code>{r}</code>{" "}
                <button onClick={() => { void sx3<CopyAnswer>("own_keep", slug, { rel: r }).then(take); }}>{t("storage.ownRemoved.keep")}</button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
