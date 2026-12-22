// Meeting Sheet > Export (parity C12), as the Mac's SheetExportView: PDF, Google Doc, Word, Markdown or Copy as rich
// text; sources as footnotes or a link next to each fact; all blocks, a choice, or "For a colleague" without the
// internal blocks (My focus, Red lines). Nothing is sent to anyone: a Google Doc is made in the PM's own Drive.
import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { shownBlocks, type Sheet } from "./sheet";

export type ExportFormat = "pdf" | "gdoc" | "docx" | "md" | "copy";
type Answer = { ok: boolean; cancelled?: boolean; path?: string; link?: string; account?: string; text?: string; html?: string; error?: string };

const INTERNAL = ["my_focus", "red_lines"];
const KNOWN = ["no_edge", "pdf_failed", "pdf_timeout", "no_sheet"];

/// The words for a failed export (`sheet_export_<why>` from the shell, or a Drive error of the Google Doc).
export function exportError(e: unknown): string | null {
  const m = /sheet_export_([a-z_]+)/.exec(String((e as { message?: unknown })?.message ?? e));
  return m?.[1] && KNOWN.includes(m[1]) ? `sheet.export.error.${m[1]}` : null;
}

async function copyRich(text: string, html: string): Promise<void> {
  const C = (globalThis as { ClipboardItem?: new (x: Record<string, Blob>) => unknown }).ClipboardItem;
  if (C && navigator.clipboard?.write) {
    await navigator.clipboard.write([new C({ "text/html": new Blob([html], { type: "text/html" }), "text/plain": new Blob([text], { type: "text/plain" }) }) as ClipboardItem]);
  } else {
    await navigator.clipboard.writeText(text);
  }
}

export function SheetExport({ c, path, sheet }: { c: Ctx; path: string; sheet: Sheet }) {
  const { t } = c;
  const blocks = shownBlocks(sheet);
  const [format, setFormat] = useState<ExportFormat>("pdf");
  const [sources, setSources] = useState<"footnotes" | "inline">("footnotes");
  const [template, setTemplate] = useState<"all" | "colleague" | "pick">("all");
  const [picked, setPicked] = useState<string[]>(blocks.map((b) => b.id));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const go = () => {
    setBusy(true);
    setNote(null);
    const req = { sheet: path, format, sources, template, blocks: picked, title: sheet.title ?? "Meeting Sheet" };
    invoke<Answer>("pn_sheet_export", { req }).then(async (r) => {
      setBusy(false);
      if (r.cancelled) return;
      if (format === "copy") {
        try { await copyRich(r.text ?? "", r.html ?? ""); setNote(t("sheet.export.copied")); } catch (e) { c.report("problem.sheet", e); }
      } else if (format === "gdoc") {
        setNote(r.ok ? t("sheet.export.gdocDone", { email: r.account ?? "" }) : t(`drive.error.${r.error === "no_account" || r.error === "reconnect" || r.error === "offline" ? r.error : "drive"}`));
      } else {
        const name = (r.path ?? "").split(/[\\/]/).pop() ?? "";
        setNote(t("sheet.export.saved", { name }));
      }
    }, (e) => {
      setBusy(false);
      const k = exportError(e);
      if (k) setNote(t(k)); else c.report("problem.sheet", e);
    });
  };

  return (
    <div className="sub" data-testid="sheet-export">
      <div className="row">
        <fieldset>
          <legend>{t("sheet.export.format")}</legend>
          {(["pdf", "gdoc", "docx", "md", "copy"] as ExportFormat[]).map((f) => (
            <label key={f} className="check"><input type="radio" name="sx-format" checked={format === f} onChange={() => setFormat(f)} /> {t(`sheet.export.f.${f}`)}</label>
          ))}
        </fieldset>
        <fieldset>
          <legend>{t("sheet.export.sources")}</legend>
          <label className="check"><input type="radio" name="sx-sources" checked={sources === "footnotes"} onChange={() => setSources("footnotes")} /> {t("sheet.export.footnotes")}</label>
          <label className="check"><input type="radio" name="sx-sources" checked={sources === "inline"} onChange={() => setSources("inline")} /> {t("sheet.export.inline")}</label>
        </fieldset>
        <fieldset>
          <legend>{t("sheet.export.blocks")}</legend>
          {(["all", "colleague", "pick"] as const).map((x) => (
            <label key={x} className="check"><input type="radio" name="sx-template" checked={template === x} onChange={() => setTemplate(x)} /> {t(`sheet.export.t.${x}`)}</label>
          ))}
          {template === "colleague" && <p className="muted">{t("sheet.export.colleagueNote")}</p>}
          {template === "pick" && blocks.map((b) => (
            <label key={b.id} className="check">
              <input type="checkbox" checked={picked.includes(b.id)} onChange={(e) => setPicked((p) => e.target.checked ? [...p, b.id] : p.filter((x) => x !== b.id))} />
              {" "}{b.title}{INTERNAL.includes(b.type) ? ` (${t("sheet.export.internal")})` : ""}
            </label>
          ))}
        </fieldset>
      </div>
      <p className="muted">{t("sheet.export.nothingSent")}</p>
      <p>
        <button type="button" className="primary" disabled={busy || (template === "pick" && picked.length === 0)} onClick={go}>{t("sheet.export.go")}</button>
        {busy && <span aria-live="polite"> {t("sheet.export.busy")}</span>}
      </p>
      {note && <p aria-live="polite">{note}</p>}
    </div>
  );
}
