// W15 (parity D14, the Mac's CallReassignUI.swift): Change project of a call from its page. The core moves the
// call's files, its items in the commitments register and takes it out of its series (livetips_m0.call_move); the
// page names the call by its id and the project by its slug only.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { projectsCall, type Project } from "./sheet";
import { refusalText } from "./storage";

type Moved = { ok: boolean; code?: string; error?: string; project?: string; moved?: number };

export function MovePanel({ c, id, title, close, moved }: { c: Ctx; id: string; title: string; close: () => void; moved: (project: string) => void }) {
  const { t } = c;
  const [list, setList] = useState<Project[] | null>(null);
  const [current, setCurrent] = useState("");
  const [slug, setSlug] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    projectsCall("list").then(
      (p) => {
        const rows = (p.projects ?? []).filter((x) => !x.missing && x.slug !== p.current);
        setList(rows);
        setCurrent(p.projects?.find((x) => x.slug === p.current)?.name ?? "");
        setSlug(rows[0]?.slug ?? "");
      },
      (e) => { setList([]); setErr(String(e)); },
    );
  }, []);
  const run = () => {
    setBusy(true);
    setErr(null);
    invoke<Moved>("pn_call_move", { id, slug, title }).then(
      (r) => {
        if (r.ok) moved(r.project ?? "");
        else { setErr(t("reassign.err.move", { why: r.error ?? r.code ?? "" })); setBusy(false); }
      },
      (e) => { setErr(refusalText(t, e)); setBusy(false); },
    );
  };
  return (
    <section className="card" role="dialog" aria-labelledby="h-move" data-testid="move">
      <h2 id="h-move">{t("reassign.title")}</h2>
      {current && <p className="muted">{t("reassign.tips.label")}: {current}</p>}
      {list === null && <p className="muted" aria-live="polite">{t("callpage.loading")}</p>}
      {list !== null && !list.length && <p data-testid="move-none">{t("w15.move.none")}</p>}
      {list !== null && list.length > 0 && (
        <label className="field">{t("w15.move.to")}
          <select value={slug} onChange={(e) => setSlug(e.target.value)} data-testid="move-to">
            {list.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </select>
        </label>
      )}
      <p className="muted">{t("w15.move.hint")}</p>
      <div className="row">
        <button className="primary" disabled={busy || !slug} onClick={run}>{busy ? t("w15.move.busy") : t("reassign.tips.change")}</button>
        <button onClick={close} autoFocus>{t("w15.common.cancel")}</button>
      </div>
      {err && <p className="err" aria-live="polite" data-testid="move-error">{err}</p>}
    </section>
  );
}
