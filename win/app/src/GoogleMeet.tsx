// C9: the Google Meet record of a call (the Mac's MeetAfterCall and the call page's Google Meet record). Settings >
// Google allows it per account (a second consent with meetings.space.readonly); after a call with a Meet link the
// shell reads it by itself, 1.5 to 20 minutes after the end; the call page reads it on a click and opens the file.
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { signinError } from "./calendar";

export type MeetAnswer = {
  ok: boolean;
  found?: boolean;
  reason?: string;
  participants?: number;
  named?: number;
  transcript?: boolean;
  error?: string;
};

export function GoogleMeetRow({ c, email, on, done }: { c: Ctx; email: string; on: boolean; done: () => void }) {
  const { t } = c;
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const allow = () => {
    setBusy(true);
    setMsg(null);
    optional<{ email: string; meet?: boolean }>("pn_google_allow_meet", { email }).then((r) => {
      setBusy(false);
      if (r.available) setMsg(t(r.value.meet ? "google.meet.allowed" : "google.meet.notAllowed", { email: r.value.email }));
      done();
    }, (e) => {
      setBusy(false);
      const k = signinError(e);
      if (k) setMsg(t(k)); else c.report("problem.google", e);
    });
  };
  return (
    <div data-testid="google-meet">
      {on ? <p className="muted">{t("google.meet.on")}</p> : (
        <p className="row"><span className="muted">{t("google.meet.off")}</span>{" "}
          <button disabled={busy} onClick={allow}>{t("google.meet.allow")}</button></p>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </div>
  );
}

/// What the call page says after a read: the Mac's words where it has them.
export function meetNote(a: MeetAnswer): { key: string; vars?: Record<string, string | number> } {
  if (a.ok && a.found) return a.transcript ? { key: "meet.saved" } : { key: "meet.savedNoTranscript", vars: { n: a.participants ?? 0 } };
  if (a.ok) return { key: a.reason === "no_account" ? "meet.needAccount" : "meet.none" };
  if (a.error === "reconnect") return { key: "google.reconnect" };
  if (a.error === "no_scope") return { key: "meet.error.scope" };
  if (a.error === "offline") return { key: "meet.error.offline" };
  return { key: "meet.error.google" };
}

/// The call page: Google Meet record (CallPage.getMeet). Shown when a Google account is connected.
export function CallMeet({ c, id, title }: { c: Ctx; id: string; title?: string }) {
  const { t } = c;
  const [google, setGoogle] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ key: string; vars?: Record<string, string | number> } | null>(null);
  useEffect(() => {
    optional<{ enabled: boolean; accounts: unknown[] }>("pn_google_status").then(
      (r) => setGoogle(r.available && r.value.enabled && r.value.accounts.length > 0), () => setGoogle(false));
    // the read after the call named the voices while this page was open
    const un = listen<{ result: MeetAnswer }>("pn://call-meet", (e) => setNote(meetNote(e.payload.result)));
    return () => { un.then((f) => f()); };
  }, [id]);
  if (!google) return null;
  const read = () => {
    setBusy(true);
    setNote({ key: "meet.looking" });
    optional<MeetAnswer>("pn_meet_read", { id, title: title ?? "", lang: c.lang }).then((r) => {
      setBusy(false);
      setNote(r.available ? meetNote(r.value) : null);
    }, (e) => { setBusy(false); setNote(null); c.report("problem.google", e); });
  };
  return (
    <div className="sub" data-testid="call-meet">
      <p><button disabled={busy} onClick={read}>{t("meet.get")}</button></p>
      {note && <p aria-live="polite">{t(note.key, note.vars)}</p>}
    </div>
  );
}
