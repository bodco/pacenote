// Settings > Notion > Local copy (parity F3), as the Mac's built-in mirror row: a read-only Markdown copy of the
// Notion pages Pacenote can see, in the work folder's _notion, updated every 2 hours from 7:00 to 22:00 and never
// during a call. Turn on finds the databases and makes the first full copy; Run now updates it at once.
import { useEffect, useState } from "react";
import type { Ctx } from "./ctx";
import { optional } from "./optional";

type Plain = { key: string; args: Record<string, string> };
export type MirrorView = {
  set_up: boolean; on: boolean; folder: string; health: string; errors: Plain[];
  last: { result: string; finished_at?: number; pages?: number } | null;
  error?: string; output?: string;
};

/// The line under the title: never ran, updated when (with pages), problems, or the last run did not start.
export function mirrorLine(t: Ctx["t"], v: MirrorView, now = Date.now()): string {
  const when = v.last?.finished_at ? new Date(v.last.finished_at * 1000).toLocaleString() : "";
  void now;
  if (!v.last) return t("nmb.notRunYet");
  if (v.health === "skipped") return t("nmb.skipped");
  if (v.health === "partial") return t("nmb.partial", { n: String(v.errors.length), when });
  if (v.health === "ok" || v.health === "stale") {
    return v.last.pages != null ? t("nmb.updatedPages", { when, n: String(v.last.pages) }) : t("nmb.updated", { when });
  }
  return "";
}

export function NotionMirrorRow({ c, connected }: { c: Ctx; connected: boolean }) {
  const { t } = c;
  const [v, setV] = useState<MirrorView | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const load = () => { optional<MirrorView>("pn_notion_mirror", { op: "status" }).then((r) => r.available && setV(r.value), () => {}); };
  useEffect(load, []);
  if (!v) return null;
  const go = (op: "setup" | "run" | "off") => {
    setBusy(true);
    setMsg(op === "setup" ? t("nm.firstRun") : op === "run" ? t("nmb.running") : null);
    optional<MirrorView>("pn_notion_mirror", { op }).then((r) => {
      setBusy(false);
      if (!r.available) return;
      setV(r.value);
      if (r.value.error === "discover") setMsg(t("nm.noDbs", { out: r.value.output ?? "" }));
      else if (r.value.error === "no_work_folder") setMsg(t("mirror.noWork"));
      else setMsg(null);
    }, (e) => {
      setBusy(false);
      if (String(e).includes("notion_mirror_busy")) setMsg(t("mirror.busy"));
      else if (String(e).includes("notion_not_connected")) setMsg(t("nmb.err.noToken"));
      else c.report("problem.notion", e);
    });
  };
  return (
    <div className="sub" data-testid="notion-mirror">
      <h3>{t("mirror.title")}</h3>
      <p className="muted">{t("mirror.caption")}</p>
      {v.on ? (
        <>
          <p data-testid="mirror-line">{mirrorLine(t, v)}</p>
          {v.errors.map((p) => <p key={p.key + JSON.stringify(p.args)} className="note">{t(p.key, p.args)}</p>)}
          {v.folder && <p className="muted">{t("mirror.folder", { path: v.folder })}</p>}
          <p className="row">
            <button disabled={busy || !connected} onClick={() => go("run")}>{t("nmb.runNow")}</button>
            <button disabled={busy} onClick={() => go("off")}>{t("mirror.off")}</button>
          </p>
        </>
      ) : (
        <p><button className="primary" disabled={busy || !connected} onClick={() => go("setup")}>{t("mirror.on")}</button></p>
      )}
      {!connected && <p className="muted">{t("nmb.err.noToken")}</p>}
      {msg && <p aria-live="polite">{msg}</p>}
    </div>
  );
}
