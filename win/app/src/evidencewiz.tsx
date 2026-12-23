// B16 (PB-53 G3, spec 9.2): the sheet wizard's "Related evidence (project memory)" row, the Mac's
// SheetEvidencePreviewRow. The core runs the read-only preview (`evidence related --preview`) with the wizard's sources
// and says its lines; the PM can leave the block out for this sheet or untick single items, and the series remembers
// that (the core keeps it after a build). With project memory off or outside a project there is no row.
import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import type { Source } from "./sheet";

export type EvChoices = { off: boolean; unticked: string[]; exclude_paths: string[] };
export type EvItem = { item_id: string; reason: string; section?: string };
export type EvLine = { key: string; vars?: Record<string, string> };
export type EvPreview = { on: boolean; preview: { items: EvItem[] } | null; lines: EvLine[] };

export const MAX_UNTICKED = 200;
const ITEM = /^[0-9a-f]{16}$/;

/** EvidencePrep.toggled: one tick change, newest last, capped; an id that is no item id is never kept. */
export function toggled(unticked: string[], id: string, ticked: boolean): string[] {
  const u = unticked.filter((x) => x !== id);
  if (!ticked && ITEM.test(id)) u.push(id);
  return u.slice(-MAX_UNTICKED);
}

/** The source's key the build compares (DraftRef.key): the path, else the link; a LinkedIn profile has none. */
export function refKey(s: Source): string | null {
  const p = (s.path ?? "").trim();
  if (p) return p;
  const u = (s.uri ?? "").trim();
  return u && !u.toLowerCase().includes("linkedin.com/") ? u : null;
}

/** The remembered unticked files of the series that the PM did not add again now (every listed source is ticked). */
export function excludePaths(sources: Source[], remembered: string[]): string[] {
  const ticked = new Set(sources.map(refKey).filter((k): k is string => !!k));
  return [...new Set(remembered.map((r) => r.trim()).filter((r) => r && !ticked.has(r) && !r.toLowerCase().includes("linkedin.com/")))].sort();
}

/** The request's `evidence` field (EvidencePrep.Choices.request). */
export function evidenceRequest(c: EvChoices, sources: Source[]): Record<string, unknown> {
  const d: Record<string, unknown> = {
    exclude_paths: excludePaths(sources, c.exclude_paths),
    exclude_items: [...new Set(c.unticked.filter((x) => ITEM.test(x)))].sort(),
  };
  if (c.off) d.off = true;
  return d;
}

export function EvidenceRow({ t, lang, title, request, sources, choices, setChoices }: {
  t: T; lang: string; title: string; request: () => Record<string, unknown>; sources: Source[];
  choices: EvChoices | null; setChoices: (c: EvChoices) => void;
}) {
  const [p, setP] = useState<EvPreview | null>(null);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const gen = useRef(0);

  // the series' remembered choices, once per title
  useEffect(() => {
    if (!title.trim()) return;
    invoke<{ on: boolean; choices: Partial<EvChoices> }>("pn_memory", { op: "choices", args: { title } }).then((r) => {
      const c = r.choices ?? {};
      setChoices({ off: c.off === true, unticked: c.unticked ?? [], exclude_paths: c.exclude_paths ?? [] });
    }, () => setChoices({ off: false, unticked: [], exclude_paths: [] }));
  }, [title]); // eslint-disable-line react-hooks/exhaustive-deps

  // the preview, again when the sources or the switch change (the latest answer wins)
  const key = JSON.stringify([sources.map(refKey), choices?.off, choices?.exclude_paths]);
  useEffect(() => {
    if (!choices || !title.trim()) return;
    const g = ++gen.current;
    setLoading(true);
    const h = setTimeout(() => {
      invoke<EvPreview>("pn_memory", { op: "preview", args: { request: request(), lang, choices } }).then((r) => {
        if (g !== gen.current) return;
        setLoading(false);
        setP(r);
      }, () => { if (g === gen.current) { setLoading(false); setP(null); } });
    }, 500);
    return () => clearTimeout(h);
  }, [key, title]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!choices || !p || !p.on || (!p.preview && !choices.off)) return null;
  const items = p.preview?.items ?? [];
  const lines: EvLine[] = choices.off ? [{ key: "ev.wiz.off" }] : p.lines;
  return (
    <div className="evrow" data-testid="evidence-row">
      <div className="row">
        <label className="check">
          <input type="checkbox" aria-label={t("ev.wiz.title")} checked={!choices.off}
            onChange={(e) => setChoices({ ...choices, off: !e.target.checked })} />
          <strong>{t("ev.wiz.title")}</strong>
        </label>
        {loading && <span className="muted">{t("ev.wiz.checking")}</span>}
        {!choices.off && items.length > 0 && (
          <button type="button" className="link" onClick={() => setOpen(!open)}>{t(open ? "ev.wiz.hide" : "ev.wiz.show")}</button>
        )}
      </div>
      {lines.map((l, i) => <p key={i} className="muted">{t(l.key, l.vars)}</p>)}
      {open && !choices.off && (
        <ul className="plain">
          {items.map((it) => (
            <li key={it.item_id}>
              <label className="check">
                <input type="checkbox" aria-label={it.reason} checked={!choices.unticked.includes(it.item_id)}
                  onChange={(e) => setChoices({ ...choices, unticked: toggled(choices.unticked, it.item_id, e.target.checked) })} />
                <span>{it.reason}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
