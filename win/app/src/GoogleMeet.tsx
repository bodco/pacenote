// C9: the Google Meet record of a call (the Mac's MeetAfterCall and the call page's Google Meet record). Settings >
// Google allows it per account (a second consent with meetings.space.readonly); after a call with a Meet link the
// shell reads it by itself, 1.5 to 20 minutes after the end; the call page reads it on a click and opens the file.
// Which meeting it was follows the Mac's MeetPick: when Google has no exact match the page asks (up to 6 meetings with
// their time and participants, or None of these) and nothing is written before the answer.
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
  /// reason "ask": the meetings to choose from, the closest first (the core keeps at most 6)
  ask?: { conference: string; label: string }[];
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
  const [ask, setAsk] = useState<{ conference: string; label: string }[] | null>(null);
  useEffect(() => {
    setAsk(null);     // the question belongs to the call it was asked for (MeetAsk.file)
    optional<{ enabled: boolean; accounts: unknown[] }>("pn_google_status").then(
      (r) => setGoogle(r.available && r.value.enabled && r.value.accounts.length > 0), () => setGoogle(false));
    // the read after the call named the voices while this page was open
    const un = listen<{ result: MeetAnswer }>("pn://call-meet", (e) => setNote(meetNote(e.payload.result)));
    return () => { un.then((f) => f()); };
  }, [id]);
  if (!google) return null;
  const answer = (cmd: string, args: Record<string, unknown>) => {
    setBusy(true);
    setAsk(null);
    setNote({ key: "meet.looking" });
    optional<MeetAnswer>(cmd, { id, ...args, title: title ?? "", lang: c.lang }).then((r) => {
      setBusy(false);
      // not clear which meeting it was: the PM says, nothing is written before that (CallPage.meetQuestion)
      if (r.available && r.value.reason === "ask" && r.value.ask?.length) {
        setNote(null);
        setAsk(r.value.ask.slice(0, 6));
        return;
      }
      setNote(r.available ? meetNote(r.value) : null);
    }, (e) => { setBusy(false); setNote(null); c.report("problem.google", e); });
  };
  const read = () => answer("pn_meet_read", {});
  return (
    <div className="sub" data-testid="call-meet">
      <p><button disabled={busy} onClick={read}>{t("meet.get")}</button></p>
      {note && <p aria-live="polite">{t(note.key, note.vars)}</p>}
      {ask && (
        <div data-testid="meet-which">
          <p>{t("meet.which")}</p>
          {ask.map((a) => (
            <p key={a.conference}><button className="link" disabled={busy} onClick={() => answer("pn_meet_pick", { conference: a.conference })}>{a.label}</button></p>
          ))}
          <p><button className="link muted" onClick={() => { setAsk(null); setNote({ key: "meet.none" }); }}>{t("meet.noneOfThese")}</button></p>
        </div>
      )}
    </div>
  );
}
