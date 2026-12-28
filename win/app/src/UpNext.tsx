// Home's Up next (parity D8): the calls of the connected Google calendars from 3 h ago to 36 h ahead, Now first.
// Start begins the call with the event's title and tells the shell which event it came from, so the event leaves the
// list once its recording takes over (PB-197). A past call without a recording stays as Missed for 2 hours. PB-453 (H22):
// a row the server prepared from the phone shows "A preparation from the phone exists" with Open (phoneprep.tsx).
import { useEffect, useState } from "react";
import type { CallEvent, Ctx } from "./ctx";
import { optional } from "./optional";
import { groups, parseUpNext, REFRESH_MS, startsIn, whenText, type UpEvent, type UpNextData } from "./calendar";
import { usePageTimer } from "./pagetimer";
import { openMeeting } from "./launch";
import { PhonePrepLine, usePhonePreps } from "./phoneprep";

/** The call's calendar event from an Up next row. */
export function eventOf(e: UpEvent): CallEvent {
  const end = Date.parse(e.end);
  const start = Date.parse(e.start);
  const meet = e.link && /^https:\/\/meet\.google\.com\//.test(e.link) ? e.link : null;
  const uid = typeof e.uid === "string" && e.uid ? e.uid : e.id;      // PB-388: as the phone calendar upload keys it
  return { id: e.id, endMs: Number.isFinite(end) ? end : null, link: !!e.link, startMs: Number.isFinite(start) ? start : null, meetLink: meet, uid };
}

/** Why Up next is empty, as a text key: without Outlook in this build the words name Google, as before (PB-456). */
export function emptyKey(d: UpNextData): string {
  const any = d.outlook && ["no_account", "no_scope", "reconnect"].includes(d.empty ?? "");
  return `upnext.empty.${d.empty}${any ? "_any" : ""}`;
}

export function UpNext({ c, canStart, goSettings }: { c: Ctx; canStart: boolean; goSettings: () => void }) {
  const { t } = c;
  const [data, setData] = useState<UpNextData | null>(null);
  const [off, setOff] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = () => {
    setBusy(true);
    optional<unknown>("pn_upnext").then(
      (r) => { setBusy(false); if (r.available) setData(parseUpNext(r.value)); else setOff(true); },
      (e) => { setBusy(false); c.report("problem.upnext", e); },
    );
  };
  // W15 (H14a): a page timer (slower on battery, paused while the window is hidden)
  usePageTimer(load, REFRESH_MS);
  const phone = usePhonePreps(data?.enabled ? data.events.filter((e) => e.place !== "missed")
    .map((e) => ({ id: e.key, uid: typeof e.uid === "string" && e.uid ? e.uid : e.id, start: e.start, title: e.title })) : []);

  if (off || !data || !data.enabled) return null;
  const now = new Date(c.now || Date.now());
  const g = groups(data.events);
  const start = (e: UpEvent) => {
    optional("pn_upnext_started", { key: e.key }).catch(() => {});
    const title = e.title || t("upnext.untitled");
    // W15 (D11): the event's id holds the meeting's lock (D2) and its end feeds the time coach (B25)
    c.startCall(undefined, title, eventOf(e));
    // the meeting opens in the place this series used (MeetingLauncher), or the panel asks where
    if (e.link) openMeeting(title, e.link, c.report);
  };
  const row = (e: UpEvent) => {
    const soon = e.place === "up_next" ? startsIn(e, now) : null;
    return (
      <li key={e.key} className="callrow upnext" data-testid="upnext-row">
        <span className="ctitle">{e.title || t("upnext.untitled")}</span>
        <span className="muted">
          {whenText(t, c.lang, e, now)}
          {e.place === "now" ? `, ${t("upnext.now")}` : soon !== null ? `, ${t("upnext.in", { n: soon })}` : ""}
          {e.place === "missed" ? `, ${t("upnext.missed")}` : ""}
        </span>
        {e.place !== "missed" && (
          <button className={e.place === "now" ? "primary" : ""} disabled={!canStart} onClick={() => start(e)}
            aria-label={t("upnext.start", { title: e.title || t("upnext.untitled") })}>
            {t("home.call.start")}
          </button>
        )}
        {phone[e.key] && <PhonePrepLine t={t} url={phone[e.key] as string} report={c.report} />}
      </li>
    );
  };
  const list = [...g.now, ...g.next, ...g.missed];
  return (
    <section aria-labelledby="h-upnext">
      <div className="row">
        <h2 id="h-upnext">{t("upnext.title")}</h2>
        <button className="link" disabled={busy} onClick={load}>{busy ? t("upnext.refreshing") : t("upnext.refresh")}</button>
      </div>
      {list.length > 0 ? (
        <ul className="calls">{list.map(row)}</ul>
      ) : data.empty ? (
        <p className="muted" data-testid="upnext-empty">
          {t(emptyKey(data))} <button className="link" onClick={goSettings}>{t("upnext.empty.open")}</button>
        </p>
      ) : (
        <p className="muted" data-testid="upnext-empty">{t("upnext.empty.none", { accounts: data.accounts.map((a) => a.email).join(", ") })}</p>
      )}
    </section>
  );
}
