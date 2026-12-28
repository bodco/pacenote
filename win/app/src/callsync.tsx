// W15 (parity C10, the Mac's ServerSyncRow.swift): the call page's line about the call's copy on the Pacenote server.
// Shown only when the call's project has "Sync to Pacenote server" on; it says synced (when), waiting, the error with
// Sync now, skipped for this call, or deleted on another device. The core does the work (`pn_call_sync`,
// livetips_m0.call_sync); the page names the call by its id only and never sees the session.
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";
import { optional } from "./optional";

export type SyncStatus = { kind: string; at?: string | number; error?: string };
type SyncView = { ok?: boolean; status?: SyncStatus; syncs?: boolean; error?: string; can_delete?: boolean; state?: { callID?: string; orgID?: string } | null };
/** Where the call is on the server; null when it is not there (never sent, removed, deleted elsewhere). */
export type OnServer = { id: string; org: string } | null;

/** The line's text, as ServerSyncRow.text; `lang` picks the time's format. */
export function syncText(t: T, s: SyncStatus, lang: string): string {
  switch (s.kind) {
    case "synced": {
      const d = typeof s.at === "number" ? new Date(s.at * 1000) : new Date(String(s.at ?? ""));
      if (!s.at || Number.isNaN(d.getTime())) return t("sync.line.syncedNoTime");
      const today = d.toDateString() === new Date().toDateString();
      const when = d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", today ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      return t("sync.line.synced", { when });
    }
    case "syncing": return t("sync.line.syncing");
    case "failed": return t("sync.line.failed", { err: s.error === "not_signed_in" ? t("proj.syncNeedsAccount", { account: t("settings.tab.account") }) : s.error ?? "" });
    case "skipped": return t("sync.line.skipped");
    case "deletedElsewhere": return t("sync.line.deleted");
    case "removed": return t("sync.line.removed");
    default: return t("sync.line.waiting");
  }
}

export function ServerSyncRow({ t, lang, id, report, onServer }: { t: T; lang: string; id: string; report: (what: string, e: unknown) => void; onServer?: (s: OnServer) => void }) {
  const [syncs, setSyncs] = useState(false);
  const [s, setS] = useState<SyncStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const run = (op: string, quiet = false) => {
    if (op !== "status" && !quiet) { setBusy(true); setS({ kind: "syncing" }); }
    return optional<SyncView>("pn_call_sync", { id, op }).then(
      (r) => {
        setBusy(false);
        if (!r.available) return;
        if (typeof r.value.syncs === "boolean") setSyncs(r.value.syncs);
        if (op === "status") {
          const s = r.value.can_delete ? r.value.state : null;
          onServer?.(s?.callID && s.orgID ? { id: s.callID, org: s.orgID } : null);
        }
        const st = r.value.status ?? { kind: "waiting" };
        setS(r.value.error === "not_signed_in" ? { kind: "failed", error: "not_signed_in" } : st);
        return { syncs: r.value.syncs === true, kind: st.kind };
      },
      (e) => { setBusy(false); setS({ kind: "failed", error: String(e) }); report("problem.sync", e); },
    );
  };
  useEffect(() => {
    // as on the Mac, an opened call page sends what changed since the last time (only the changed parts)
    run("status").then((x) => { if (x?.syncs && ["synced", "waiting", "failed"].includes(x.kind)) run("sync", true); });
    const off = listen("pn://call-sync", () => run("status"));
    return () => { off.then((f) => f()); };
  }, [id]);
  if (!syncs || !s) return null;
  return (
    <p className="row" data-testid="server-sync" aria-live="polite">
      <span className="muted">{t("sync.line.key")}:</span> <span data-kind={s.kind}>{syncText(t, s, lang)}</span>
      {(s.kind === "failed" || s.kind === "waiting") && <button type="button" disabled={busy} onClick={() => run("sync")}>{t("sync.page.retry")}</button>}
      {s.kind === "skipped" && <button type="button" className="link" disabled={busy} onClick={() => run("allow").then(() => run("sync"))}>{t("sync.call.allow")}</button>}
      {s.kind === "synced" && <button type="button" className="link" disabled={busy} onClick={() => run("skip")}>{t("sync.call.skip")}</button>}
    </p>
  );
}
