// Up next's helpers (parity D8). PB-403: the list itself became Home's day (dayhome.tsx): the next call on top with
// Start, the week's time line, a missed call grey for 2 hours, "A preparation from the phone exists" on the call.
import type { CallEvent } from "./ctx";
import type { UpEvent, UpNextData } from "./calendar";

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
