// Settings > Google Calendar (parity D7): connect one or more Google accounts with read-only calendar access, tick
// the calendars Up next reads (the primary one is on, the others off until ticked), sign in again, remove. The
// sign-in happens in the default browser; Pacenote never sees the password, and the token stays in Credential Manager.
import { useEffect, useState } from "react";
import { TeamCalendarSettings } from "./teamcal";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { GoogleLinksRow } from "./GoogleLinks";
import { GoogleMeetRow } from "./GoogleMeet";
import { isOutlook, parseUpNext, signinError, type CalAccount, type GoogleStatus } from "./calendar";

export function GoogleCalendar({ c }: { c: Ctx }) {
  const { t } = c;
  const [status, setStatus] = useState<GoogleStatus | null>(null);
  const [cals, setCals] = useState<CalAccount[]>([]);
  const [off, setOff] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);

  const load = () => {
    optional<GoogleStatus>("pn_google_status").then((r) => {
      if (!r.available) { setOff(true); return; }
      setStatus(r.value);
      if (r.value.enabled && r.value.accounts.length > 0) {
        optional<unknown>("pn_upnext").then((u) => u.available && setCals(parseUpNext(u.value).accounts), () => {});
      } else setCals([]);
    }, (e) => c.report("problem.google", e));
  };
  useEffect(load, []);

  if (off || !status) return null;
  const connect = (hint?: string) => {
    setMsg(null);
    setWaiting(true);
    optional<{ email: string; calendar: boolean }>("pn_google_signin", { hint: hint ?? null }).then((r) => {
      setWaiting(false);
      if (r.available) setMsg(r.value.calendar ? t("google.connected", { email: r.value.email }) : t("google.noScope", { email: r.value.email }));
      load();
    }, (e) => {
      setWaiting(false);
      const k = signinError(e);
      if (k) setMsg(t(k)); else c.report("problem.google", e);
    });
  };
  const remove = (email: string) => {
    setConfirm(null);
    optional("pn_google_remove", { email }).then(() => { setMsg(t("google.removed", { email })); load(); }, (e) => c.report("problem.google", e));
  };
  const tick = (email: string, id: string, on: boolean) => {
    setCals((list) => list.map((a) => a.email !== email ? a : { ...a, calendars: a.calendars.map((k) => k.id === id ? { ...k, on } : k) }));
    optional("pn_calendar_set", { email, id, on }).catch((e) => { c.report("problem.google", e); load(); });
  };

  return (
    <section className="card" aria-labelledby="h-gcal">
      <h2 id="h-gcal">{t("google.title")}</h2>
      {!status.enabled ? (
        <p className="muted" data-testid="google-off">{t("google.off")}</p>
      ) : (
        <>
          <p className="muted">{t("google.about")}</p>
          {status.accounts.length > 0 && (
            <ul className="accounts">
              {status.accounts.map((a) => {
                const v = cals.find((x) => !isOutlook(x) && x.email === a.email);
                return (
                  <li key={a.email} data-testid="google-account">
                    <div className="row">
                      <strong>{a.email}</strong>
                      {(v?.status === "reconnect" || !a.calendar || v?.status === "no_scope") && (
                        <button onClick={() => connect(a.email)} disabled={waiting}>{t("google.again")}</button>
                      )}
                      {confirm === a.email ? (
                        <span role="alertdialog" aria-label={t("google.remove")}>
                          {t("google.confirm")} <button onClick={() => remove(a.email)}>{t("app.remove")}</button>
                          <button onClick={() => setConfirm(null)}>{t("common.cancel")}</button>
                        </span>
                      ) : (
                        <button onClick={() => setConfirm(a.email)}>{t("google.remove")}</button>
                      )}
                    </div>
                    {v?.status === "reconnect" && <p className="note">{t("google.reconnect")}</p>}
                    <GoogleLinksRow c={c} email={a.email} on={!!a.links} done={load} />
                    <GoogleMeetRow c={c} email={a.email} on={!!a.meet} done={load} />
                    {(!a.calendar || v?.status === "no_scope") && <p className="note">{t("google.noScopeShort")}</p>}
                    {v?.status === "error" && <p className="note">{t("google.error.read")}</p>}
                    {v && v.calendars.length > 0 && (
                      <fieldset>
                        <legend>{t("google.calendars")}</legend>
                        {v.calendars.map((k) => (
                          <label key={k.id} className="check">
                            <input type="checkbox" checked={k.on} onChange={(e) => tick(a.email, k.id, e.target.checked)} />
                            {k.name}{k.primary ? ` (${t("google.primary")})` : ""}
                          </label>
                        ))}
                      </fieldset>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {/* the team and phone calendar boxes list every calendar, Outlook's too (PB-456) */}
          {cals.length > 0 && <TeamCalendarSettings t={t} accounts={cals} />}
          <p>
            <button className={status.accounts.length ? "" : "primary"} disabled={waiting} onClick={() => connect()}>
              {status.accounts.length ? t("google.add") : t("google.connect")}
            </button>
          </p>
          {waiting && <p aria-live="polite">{t("google.waiting")}</p>}
        </>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}
