// Up next and the Google and Outlook calendars (parity D7, D8, PB-456): the shapes the shell returns (gcal.rs and
// mscal.rs, from the core's livetips_m0.gcal and mscal) and the pure helpers the components use.
import type { Lang, T } from "./i18n";

export type Place = "now" | "up_next" | "missed";
export type UpEvent = {
  key: string;
  id: string;
  /** PB-388: the calendar's uid of the event (iCalUID, else its id), the source of the phone calendar's key */
  uid?: string;
  account: string;
  title: string;
  start: string;
  end: string;
  link: string | null;
  place: Place;
  people: { name: string; email: string }[];
  /** PB-456: "microsoft" for an Outlook event; a Google one has none */
  provider?: "microsoft";
};
export type Calendar = { id: string; name: string; primary: boolean; on: boolean };
export type AccountStatus = "ok" | "reconnect" | "no_scope" | "error";
/** `provider` "microsoft": an Outlook account (PB-456); a Google one has none. */
export type CalAccount = { email: string; status: AccountStatus; calendars: Calendar[]; provider?: "microsoft" };
export type EmptyCause = "no_account" | "no_scope" | "reconnect" | "all_off" | "error";
/** `outlook`: this build has the Outlook calendar (only then is it named on Home). */
export type UpNextData = { enabled: boolean; accounts: CalAccount[]; events: UpEvent[]; empty: EmptyCause | null; outlook?: true };
export type GoogleStatus = { enabled: boolean; accounts: { email: string; calendar: boolean; drive?: boolean; links?: boolean; meet?: boolean }[] };
export type OutlookStatus = { enabled: boolean; accounts: { email: string; calendar: boolean }[] };

/** Refresh every 5 minutes, as on the Mac (rules/google.yaml > calendar.window). */
export const REFRESH_MS = 5 * 60 * 1000;

export function parseUpNext(v: unknown): UpNextData {
  const o = (v ?? {}) as Partial<UpNextData>;
  return {
    enabled: !!o.enabled,
    accounts: Array.isArray(o.accounts) ? o.accounts : [],
    events: Array.isArray(o.events) ? o.events.filter((e) => e && e.place !== undefined) : [],
    empty: (o.empty ?? null) as EmptyCause | null,
    ...(o.outlook ? { outlook: true as const } : {}),
  };
}

export const isOutlook = (a: { provider?: string }) => a.provider === "microsoft";

/** The Outlook sign-in's errors from the shell (`outlook_<why>`, mscal.rs) as text keys. */
export function outlookSigninError(e: unknown): string | null {
  const s = String((e as { message?: unknown })?.message ?? e);
  const m = /outlook_(denied|timeout|exchange_failed|bad_callback|no_client)/.exec(s);
  return m ? `outlook.error.${m[1]}` : null;
}

/** Now first, then Up next by start, then Missed, newest first. */
export function groups(events: UpEvent[]): { now: UpEvent[]; next: UpEvent[]; missed: UpEvent[] } {
  const by = (a: UpEvent, b: UpEvent) => a.start.localeCompare(b.start);
  return {
    now: events.filter((e) => e.place === "now").sort(by),
    next: events.filter((e) => e.place === "up_next").sort(by),
    missed: events.filter((e) => e.place === "missed").sort((a, b) => by(b, a)),
  };
}

function locale(lang: Lang): string {
  return lang === "uk" ? "uk-UA" : "en-US";
}

function dayDiff(a: Date, b: Date): number {
  const d = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  return Math.round((d(a) - d(b)) / 86_400_000);
}

/** "10:00-10:30", with "Tomorrow" or the date in front when the call is not today. */
export function whenText(t: T, lang: Lang, e: UpEvent, now: Date): string {
  const s = new Date(e.start);
  const en = new Date(e.end);
  const hm = new Intl.DateTimeFormat(locale(lang), { hour: "2-digit", minute: "2-digit" });
  const span = `${hm.format(s)}-${hm.format(en)}`;
  const diff = dayDiff(s, now);
  if (diff === 0) return span;
  if (diff === 1) return `${t("upnext.tomorrow")} ${span}`;
  if (diff === -1) return `${t("upnext.yesterday")} ${span}`;
  return `${new Intl.DateTimeFormat(locale(lang), { day: "numeric", month: "short" }).format(s)} ${span}`;
}

/** Minutes until the start, rounded up; null when it already started or is more than an hour away. */
export function startsIn(e: UpEvent, now: Date): number | null {
  const m = Math.ceil((new Date(e.start).getTime() - now.getTime()) / 60_000);
  return m > 0 && m <= 60 ? m : null;
}

/** The i18n key of a sign-in error from the shell (`google_<why>`), or null for an unexpected one. */
export function signinError(e: unknown): string | null {
  const s = String((e as { message?: unknown })?.message ?? e);
  const m = /google_(denied|timeout|exchange_failed|bad_callback|no_client)/.exec(s);
  return m ? `google.error.${m[1]}` : null;
}
