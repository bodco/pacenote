// Settings > Outlook calendar (PB-456, parity D7): connect one or more Microsoft accounts with read-only calendar
// access (Calendars.Read), tick the calendars Up next reads (the default one is on, the others off until ticked),
// sign in again, disconnect. The sign-in happens in the default browser and the token stays in Credential Manager.
// A build without the Outlook client id shows nothing here (pn_outlook_status.enabled false).
import { useEffect, useState } from "react";
import { TeamCalendarSettings } from "./teamcal";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { isOutlook, outlookSigninError, parseUpNext, type CalAccount, type OutlookStatus } from "./calendar";

export function OutlookCalendar({ c }: { c: Ctx }) {
  const { t } = c;
  const [status, setStatus] = useState<OutlookStatus | null>(null);
  const [all, setAll] = useState<CalAccount[]>([]);
  const [waiting, setWaiting] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);

  const load = () => {
    optional<OutlookStatus>("pn_outlook_status").then((r) => {
      if (!r.available || !r.value.enabled) { setStatus(null); return; }
      setStatus(r.value);
      if (r.value.accounts.length > 0) {
        optional<unknown>("pn_upnext").then((u) => u.available && setAll(parseUpNext(u.value).accounts), () => {});
      } else setAll([]);
    }, (e) => c.report("problem.outlook", e));
  };
  useEffect(load, []);

  if (!status) return null;
  const cals = all.filter(isOutlook);
  const connect = (hint?: string) => {
    setMsg(null);
    setWaiting(true);
    optional<{ email: string; calendar: boolean }>("pn_outlook_signin", { hint: hint ?? null }).then((r) => {
      setWaiting(false);
      if (r.available) setMsg(r.value.calendar ? t("outlook.connected", { email: r.value.email }) : t("outlook.noScope", { email: r.value.email }));
      load();
    }, (e) => {
      setWaiting(false);
      const k = outlookSigninError(e);
      if (k) setMsg(t(k)); else c.report("problem.outlook", e);
    });
  };
  const remove = (email: string) => {
    setConfirm(null);
    optional("pn_outlook_remove", { email }).then(() => { setMsg(t("outlook.removed", { email })); load(); }, (e) => c.report("problem.outlook", e));
  };
  const tick = (email: string, id: string, on: boolean) => {
    setAll((list) => list.map((a) => !isOutlook(a) || a.email !== email ? a : { ...a, calendars: a.calendars.map((k) => k.id === id ? { ...k, on } : k) }));
    optional("pn_outlook_calendar_set", { email, id, on }).catch((e) => { c.report("problem.outlook", e); load(); });
  };

  return (
    <section className="card" aria-labelledby="h-outlook" data-testid="outlook-card">
      <h2 id="h-outlook">{t("outlook.title")}</h2>
      <p className="muted">{t("outlook.about")}</p>
      {status.accounts.length > 0 && (
        <ul className="accounts">
          {status.accounts.map((a) => {
            const v = cals.find((x) => x.email === a.email);
            return (
              <li key={a.email} data-testid="outlook-account">
                <div className="row">
                  <strong>{a.email}</strong>
                  {(v?.status === "reconnect" || !a.calendar || v?.status === "no_scope") && (
                    <button onClick={() => connect(a.email)} disabled={waiting}>{t("google.again")}</button>
                  )}
                  {confirm === a.email ? (
                    <span role="alertdialog" aria-label={t("outlook.remove")}>
                      {t("outlook.confirm")} <button onClick={() => remove(a.email)}>{t("outlook.remove")}</button>
                      <button onClick={() => setConfirm(null)}>{t("common.cancel")}</button>
                    </span>
                  ) : (
                    <button onClick={() => setConfirm(a.email)}>{t("outlook.remove")}</button>
                  )}
                </div>
                {v?.status === "reconnect" && <p className="note">{t("outlook.reconnect")}</p>}
                {(!a.calendar || v?.status === "no_scope") && <p className="note">{t("outlook.noScopeShort")}</p>}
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
      {/* the team and phone calendar boxes live in the Google card when it has an account; else here (PB-456) */}
      {cals.length > 0 && all.every(isOutlook) && <TeamCalendarSettings t={t} accounts={all} />}
      <p>
        <button className={status.accounts.length ? "" : "primary"} disabled={waiting} onClick={() => connect()}>
          {status.accounts.length ? t("outlook.add") : t("outlook.connect")}
        </button>
      </p>
      {waiting && <p aria-live="polite">{t("google.waiting")}</p>}
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}
