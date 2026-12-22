// W15 (parity H10): Settings > Data folder. Where the settings, logs and the speech engine are, and moving them:
// a move is asked here and runs at the next start (datafolder.rs), nothing at the new place is overwritten.
import { useEffect, useState } from "react";
import type { T } from "./i18n";
import { optional } from "./optional";

export type DataFolderView = {
  current: string;
  default: string;
  isDefault: boolean;
  missing: string | null;
  pending: string | null;
  last: { from: string; to: string; moved: string[]; skipped: string[]; error: string | null } | null;
};

const ERRORS = ["not_absolute", "same", "inside", "no_parent", "a_file", "call_running"];

export function DataFolderCard({ t }: { t: T }) {
  const [v, setV] = useState<DataFolderView | null>(null);
  const [to, setTo] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const run = (op: string, path?: string) =>
    optional<DataFolderView>("pn_data_folder", path === undefined ? { op } : { op, path }).then(
      (r) => { if (r.available && op !== "open") { setV(r.value); setMsg(null); } },
      (e) => { const k = String(e); setMsg(ERRORS.includes(k) ? t(`w15.data.err.${k}`) : k); },
    );
  useEffect(() => {
    run("view");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!v) return null;
  const last = v.last;
  const why = (e: string) => e === "not_writable" || e.startsWith("not_writable:") ? t("w15.data.why.not_writable")
    : e.startsWith("no_space") ? t("w15.data.why.no_space")
    : e.startsWith("conflict: ") ? t("w15.data.why.conflict", { items: e.slice(10) })
      : e === "inside" ? t("w15.data.err.inside") : t("w15.data.why.other", { detail: e });
  return (
    <section className="card" aria-labelledby="h-datafolder" data-testid="data-folder">
      <h2 id="h-datafolder">{t("w15.data.title")}</h2>
      <p>{t("w15.data.sub")}</p>
      <p><code>{v.current}</code> <button className="link" onClick={() => run("open")}>{t("w15.data.open")}</button></p>
      {v.missing && <p className="warn">{t("w15.data.missing", { path: v.missing })}</p>}
      {last && (last.error
        ? <p className="warn" data-testid="data-error">{t("w15.data.lastError", { to: last.to })} {why(last.error)}</p>
        : last.skipped.length > 0
          ? <p className="warn" data-testid="data-left">{t("w15.data.left", { from: last.from, items: last.skipped.join(", ") })}</p>
          : <p className="muted">{t("w15.data.moved", { to: last.to })}</p>)}
      {v.pending ? (
        <div className="note" data-testid="data-pending">
          <p>{t("w15.data.pending", { to: v.pending })}</p>
          <p className="row">
            <button onClick={() => run("restart")}>{t("w15.data.restart")}</button>
            <button onClick={() => run("cancel")}>{t("w15.data.cancel")}</button>
          </p>
        </div>
      ) : (
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (to.trim()) run("move", to.trim()); }}>
          <input className="grow" aria-label={t("w15.data.to")} placeholder={t("w15.data.placeholder")} value={to} onChange={(e) => setTo(e.target.value)} />
          <button type="submit" disabled={!to.trim()}>{t("w15.data.move")}</button>
          {!v.isDefault && <button type="button" onClick={() => run("move", "")}>{t("w15.data.back")}</button>}
        </form>
      )}
      <p className="muted">{t("w15.data.note")}</p>
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}
