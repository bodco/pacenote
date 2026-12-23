// Settings > Google Drive (parity A21) and the call page's Drive line: the call's recording copied to the person's own
// Google Drive, My Drive > Pacenote > <project>. Pacenote asks for drive.file only (it sees nothing in Drive but the
// files it made), with a second Google consent on "Allow Drive". The original stays on this computer.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { allow } from "./gate";

export type DriveAccount = { email: string; calendar: boolean; drive: boolean };
export type DriveStatus = { enabled: boolean; accounts: DriveAccount[] };
export type DriveRoot = { email: string; name: string; kind: "my_drive" | "shared_drive"; state: "ok" | "unavailable" | "retry" | "none"; link?: string };
export type DriveSettings = { drive: "manual" | "auto"; driveAccount: string; transcriptDrive: "off" | "with_recording" | "every_call" };
export type DriveCall = { parts: { file: string; link: string; error: string }[]; pending: number; link: string; transcript_link: string; folder_gone: boolean; error: string };
export type DriveResult = { ok: boolean; link?: string; transcript_link?: string; error?: string };

const ERRORS = ["no_account", "offline", "folder_unavailable", "reconnect", "token", "drive", "no_transcript", "no_client"];

/// The page's words for a failed Drive step, by the core's `error`.
export function driveError(e: string | undefined): string {
  return `drive.error.${e && ERRORS.includes(e) ? e : "drive"}`;
}

/// The account the copy goes to: the one Settings name if it allowed Drive, else the first that did.
export function driveAccount(accounts: DriveAccount[], want: string): string | null {
  const ok = accounts.filter((a) => a.drive);
  return (ok.find((a) => a.email === want.toLowerCase()) ?? ok[0])?.email ?? null;
}

export function DriveCard({ c }: { c: Ctx }) {
  const { t } = c;
  const [st, setSt] = useState<DriveStatus | null>(null);
  const [s, setS] = useState<DriveSettings | null>(null);
  const [roots, setRoots] = useState<DriveRoot[]>([]);
  const [off, setOff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const load = () => {
    optional<DriveStatus>("pn_drive_status").then((r) => {
      if (!r.available) { setOff(true); return; }
      setSt(r.value);
      if (r.value.enabled && r.value.accounts.some((a) => a.drive)) {
        optional<{ accounts: DriveRoot[] }>("pn_drive_roots").then((x) => x.available && setRoots(x.value.accounts ?? []), () => {});
      }
    }, (e) => c.report("problem.drive", e));
    optional<{ settings: DriveSettings }>("pn_rec_settings").then((r) => r.available && setS(r.value.settings), () => {});
  };
  useEffect(load, []);
  if (off || !st) return null;
  const save = (change: Partial<DriveSettings>) =>
    invoke<{ settings: DriveSettings }>("pn_rec_settings", { change }).then((r) => setS(r.settings), (e) => c.report("problem.drive", e));
  const allow = (email?: string) => {
    setMsg(null);
    setBusy(true);
    optional<DriveAccount>("pn_drive_allow", { email: email ?? null }).then((r) => {
      setBusy(false);
      if (r.available) setMsg(r.value.drive ? t("drive.allowed", { email: r.value.email }) : t("drive.notAllowed", { email: r.value.email }));
      load();
    }, (e) => { setBusy(false); c.report("problem.drive", e); });
  };
  const useDefault = (email: string) =>
    optional("pn_drive_reset", { email }).then(() => { setMsg(t("drive.resetDone")); load(); }, (e) => c.report("problem.drive", e));

  const target = s ? driveAccount(st.accounts, s.driveAccount) : null;
  const withDrive = st.accounts.filter((a) => a.drive);
  return (
    <section className="card" aria-labelledby="h-drive" id="settings-drive">
      <h2 id="h-drive">{t("drive.title")}</h2>
      {!st.enabled ? <p className="muted" data-testid="drive-off">{t("google.off")}</p> : (
        <>
          <p className="muted">{t("drive.about")}</p>
          {withDrive.length === 0 ? (
            <>
              <p data-testid="drive-none">{st.accounts.length ? t("drive.allowFirst") : t("drive.noGoogle")}</p>
              <p>
                {st.accounts.map((a) => (
                  <button key={a.email} disabled={busy} onClick={() => allow(a.email)}>{t("drive.allowFor", { email: a.email })}</button>
                ))}{" "}
                <button className={st.accounts.length ? "" : "primary"} disabled={busy} onClick={() => allow()}>{t("drive.allowNew")}</button>
              </p>
            </>
          ) : s && (
            <>
              <label className="field">{t("drive.account")}{" "}
                <select value={target ?? ""} onChange={(e) => save({ driveAccount: e.target.value })}>
                  {withDrive.map((a) => <option key={a.email} value={a.email}>{a.email}</option>)}
                </select>
              </label>
              <label className="check"><input type="checkbox" checked={s.drive === "auto"} onChange={(e) => save({ drive: e.target.checked ? "auto" : "manual" })} /> {t("drive.auto")}</label>
              <label className="field">{t("drive.transcript")}{" "}
                <select value={s.transcriptDrive} onChange={(e) => save({ transcriptDrive: e.target.value as DriveSettings["transcriptDrive"] })}>
                  <option value="off">{t("drive.tr.off")}</option>
                  <option value="with_recording">{t("drive.tr.with_recording")}</option>
                  <option value="every_call">{t("drive.tr.every_call")}</option>
                </select>
              </label>
              <ul className="accounts">
                {roots.map((r) => (
                  <li key={r.email} data-testid="drive-root">
                    <strong>{r.email}</strong>{" "}
                    <span className="muted">
                      {r.state === "none" ? t("drive.root.none") : r.state === "unavailable" ? t("drive.root.gone")
                        : r.state === "retry" ? t("drive.root.retry") : t(r.kind === "shared_drive" ? "drive.root.shared" : "drive.root.mine", { name: r.name })}
                    </span>{" "}
                    {r.link && <button onClick={() => optional("pn_drive_open", { url: r.link })}>{t("drive.openFolder")}</button>}
                    {r.state !== "none" && <button onClick={() => useDefault(r.email)}>{t("drive.useDefault")}</button>}
                  </li>
                ))}
              </ul>
              {st.accounts.filter((a) => !a.drive).map((a) => (
                <button key={a.email} disabled={busy} onClick={() => allow(a.email)}>{t("drive.allowFor", { email: a.email })}</button>
              ))}
            </>
          )}
          {busy && <p aria-live="polite">{t("google.waiting")}</p>}
        </>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}

/// The call page: Copy to Drive, the progress, Open in Drive, or Create a new folder when the saved one is gone.
export function CallDrive({ c, id }: { c: Ctx; id: string }) {
  const { t } = c;
  const [v, setV] = useState<DriveCall | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => optional<DriveCall>("pn_drive_call", { id }).then((r) => setV(r.available ? r.value : null), () => setV(null));
  useEffect(() => {
    load();
    const un = listen<{ progress: { done: number; total: number } }>("pn://drive-progress", (e) => setProgress(e.payload.progress));
    return () => { un.then((f) => f()); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  if (!v || (v.parts.length === 0 && !v.transcript_link)) return null;
  const go = (recreate: boolean) => {
    allow("drive").then((ok) => ok && goNow(recreate), () => goNow(recreate));
  };
  const goNow = (recreate: boolean) => {
    setBusy(true);
    setErr(null);
    optional<DriveResult>("pn_drive_upload", { id, recreate }).then((r) => {
      setBusy(false);
      setProgress(null);
      if (r.available && !r.value.ok) setErr(driveError(r.value.error));
      load();
    }, (e) => { setBusy(false); setProgress(null); c.report("problem.drive", e); });
  };
  return (
    <div className="sub" data-testid="call-drive">
      <h3>{t("drive.page.title")}</h3>
      {busy ? (
        <p aria-live="polite">{progress ? t("drive.progress", { done: progress.done, total: progress.total }) : t("drive.sending")}</p>
      ) : v.folder_gone ? (
        <p className="note">{t("drive.error.folder_unavailable")} <button onClick={() => go(true)}>{t("drive.recreate")}</button></p>
      ) : (
        <p>
          {v.link && <button onClick={() => optional("pn_drive_open", { url: v.link })}>{t("drive.open")}</button>}{" "}
          {v.transcript_link && <button onClick={() => optional("pn_drive_open", { url: v.transcript_link })}>{t("drive.openTranscript")}</button>}{" "}
          {v.pending > 0 && <button className="primary" onClick={() => go(false)}>{v.link ? t("drive.again") : t("drive.copy")}</button>}
        </p>
      )}
      {(err || v.error) && !busy && <p className="note">{err ? t(err) : t("drive.error.drive")}</p>}
    </div>
  );
}
