// The Team tab's Day, Week and Month (team calls, 2026-12-23): days, borders and the layout of a day, all in the PC's
// own time zone. The server gets instants; which day a call belongs to is decided here, by when it started.
import type { TeamCall } from "./team";

export type View = "list" | "day" | "week" | "month";
export const VIEWS: View[] = ["list", "day", "week", "month"];

export const dayStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
/** Whole days by the calendar, so a day of 23 or 25 hours is still one day. */
export const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
export const weekStart = (d: Date) => addDays(d, -((d.getDay() + 6) % 7));
export const monthStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), 1);
export const dayKey = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** From and to (not included) of the day, week or month `at` is in. */
export function range(view: View, at: Date): [Date, Date] {
  if (view === "month") return [monthStart(at), new Date(at.getFullYear(), at.getMonth() + 1, 1)];
  if (view === "week") return [weekStart(at), addDays(weekStart(at), 7)];
  return [dayStart(at), addDays(at, 1)];
}

/** The previous or next period; a month goes to its first day, so 31 January is followed by February. */
export function move(view: View, at: Date, dir: 1 | -1): Date {
  if (view === "month") return new Date(at.getFullYear(), at.getMonth() + dir, 1);
  return addDays(at, view === "week" ? 7 * dir : dir);
}

export function started(c: TeamCall): Date | null {
  const d = c.start ? new Date(c.start) : null;
  return d && !Number.isNaN(d.getTime()) ? d : null;
}

/** The calls of each day, earliest first. */
export function byDay(calls: TeamCall[]): Map<string, TeamCall[]> {
  const m = new Map<string, TeamCall[]>();
  const at = (c: TeamCall) => started(c)?.getTime() ?? 0;
  for (const c of [...calls].sort((a, b) => at(a) - at(b))) {
    const d = started(c);
    if (!d) continue;
    const k = dayKey(d);
    m.set(k, [...(m.get(k) ?? []), c]);
  }
  return m;
}

const weekend = (d: Date) => d.getDay() === 0 || d.getDay() === 6;

/** Monday to Friday, and a weekend day only when it has calls. */
export function weekDays(at: Date, calls: Map<string, TeamCall[]>): Date[] {
  const from = weekStart(at);
  return [0, 1, 2, 3, 4, 5, 6].map((i) => addDays(from, i)).filter((d) => !weekend(d) || calls.has(dayKey(d)));
}

/** The month's weeks, Monday first; Saturday and Sunday are there when any weekend of the month has calls. */
export function monthGrid(at: Date, calls: Map<string, TeamCall[]>): { days: number; weeks: (Date | null)[][] } {
  const [from, to] = range("month", at);
  const all: Date[] = [];
  for (let d = from; d < to; d = addDays(d, 1)) all.push(d);
  const days = all.some((d) => weekend(d) && calls.has(dayKey(d))) ? 7 : 5;
  const weeks: (Date | null)[][] = [];
  for (let m = weekStart(from); m < to; m = addDays(m, 7)) {
    const w = Array.from({ length: days }, (_, i) => addDays(m, i)).map((d) => (d >= from && d < to ? d : null));
    if (w.some(Boolean)) weeks.push(w);
  }
  return { days, weeks };
}

export type Block = { call: TeamCall; top: number; end: number; lane: number; lanes: number };
/** The shortest block drawn, in minutes: a two-minute call can still be read and clicked. */
export const MIN_BLOCK = 30;
const DAY_MIN = 24 * 60;

/** The blocks of one column, in minutes from midnight. Blocks that would touch stand side by side, never one over
 * another; each group of them shares the column's width. A call over midnight ends at the day's end here. */
export function layout(calls: TeamCall[]): Block[] {
  const out: Block[] = calls.flatMap((call) => {
    const d = started(call);
    if (!d) return [];
    const from = d.getHours() * 60 + d.getMinutes();
    const top = Math.min(from, DAY_MIN - MIN_BLOCK);
    return [{ call, top, end: Math.min(DAY_MIN, Math.max(from + call.duration_s / 60, top + MIN_BLOCK)), lane: 0, lanes: 1 }];
  }).sort((a, b) => a.top - b.top || b.end - a.end);
  let group: Block[] = [], until = -1, ends: number[] = [];
  const close = () => { for (const b of group) b.lanes = ends.length; group = []; ends = []; };
  for (const b of out) {
    if (b.top >= until) { close(); until = -1; }
    const free = ends.findIndex((e) => e <= b.top);
    b.lane = free < 0 ? ends.length : free;
    ends[b.lane] = b.end;
    until = Math.max(until, b.end);
    group.push(b);
  }
  close();
  return out;
}

/** The hours the time line shows: 9 to 18, wider when a call is outside them. */
export function hoursOf(blocks: Block[]): [number, number] {
  const from = Math.min(9, ...blocks.map((b) => Math.floor(b.top / 60)));
  return [from, Math.max(18, ...blocks.map((b) => Math.ceil(b.end / 60)))];
}

export type Col = { id: string; name: string };
/** One column per chosen person, also without calls. For everyone: all of a small team, else who has a call that day.
 * A call of someone not in the list still gets its column. */
export function columns(people: Col[], picked: string[], calls: TeamCall[], small = 6): Col[] {
  const has = new Set(calls.map((c) => c.owner_id));
  const base = picked.length ? people.filter((p) => picked.includes(p.id)) : people.length <= small ? people : people.filter((p) => has.has(p.id));
  const out = base.map((p) => ({ id: p.id, name: p.name }));
  for (const c of calls) if (!out.some((p) => p.id === c.owner_id)) out.push({ id: c.owner_id, name: c.owner_name });
  return out;
}

const loc = (lang: string) => (lang === "uk" ? "uk-UA" : "en-US");
export const clockOf = (d: Date, lang: string) => d.toLocaleTimeString(loc(lang), { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const weekdayOf = (d: Date, lang: string) => d.toLocaleDateString(loc(lang), { weekday: "short" });

/** "Wednesday, December 18", "Dec 16 - 22, 2026", "December 2026". */
export function periodLabel(view: View, at: Date, lang: string): string {
  if (view === "month") return at.toLocaleDateString(loc(lang), { month: "long", year: "numeric" });
  if (view === "day") return at.toLocaleDateString(loc(lang), { weekday: "long", day: "numeric", month: "long" });
  const f = new Intl.DateTimeFormat(loc(lang), { day: "numeric", month: "short", year: "numeric" });
  return `${new Intl.DateTimeFormat(loc(lang), { day: "numeric", month: "short" }).format(weekStart(at))} - ${f.format(addDays(weekStart(at), 6))}`;
}

export function initials(name: string): string {
  const w = name.trim().split(/\s+/).filter(Boolean);
  return ((w[0]?.[0] ?? "?") + (w.length > 1 ? w[w.length - 1]?.[0] ?? "" : "")).toUpperCase();
}

/** One hue per person, the same on every screen. */
export function hue(id: string): number {
  let h = 2166136261;
  for (const ch of id.toLowerCase().replace(/-/g, "")) h = Math.imul(h ^ ch.charCodeAt(0), 16777619) >>> 0;
  return (Math.imul(h ^ (h >>> 15), 2654435761) >>> 0) % 24 * 15;
}
