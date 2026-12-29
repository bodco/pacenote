// Home and history, slice 3 (W10): the shapes of the core's answers for the call page, the search and the follow-up,
// read defensively (the core is another program), and the week's numbers on Home.
import type { Quality } from "./call";
import type { CallRow } from "./ctx";

export type Line = { t: string; who: string; text: string };
export type Tip = { t: string; kind: string; gist: string; detail: string; phrase: string };
export type ListItem = { t: string; text: string; by: string };
export type AgendaItem = { text: string; state: string };
export type CallLists = { decisions: ListItem[]; risks: ListItem[]; agenda: AgendaItem[] };
/** PB-400: a task of the call by call_lists' one rule (the Tasks tab); the PM edits tasks in the register (L4). */
export type CallTask = { owner: string; text: string; due: string; mine: boolean | null; t: string };
/** `notesShown`: the notes without their Decisions and Risks (the page's lists show them, PB-400); null: none sent. */
export type Page = { title: string; start: string; lines: Line[]; tips: Tip[]; quality: Quality | null; cut: boolean; lists: CallLists; tasks: CallTask[]; notesShown: string | null };

/** W15 (E2): the Decisions and Risks of the page (call_lists' rule), empty when the core sent none. */
export function listsOf(v: unknown): CallLists {
  const o = obj(v);
  const items = (a: unknown) => list(a).map((x) => { const i = obj(x); return { t: str(i.t), text: str(i.text), by: str(i.by) }; }).filter((i) => i.text);
  const agenda = list(o.agenda).map((x) => { const i = obj(x); return { text: str(i.text), state: str(i.state) || "todo" }; }).filter((i) => i.text);
  return { decisions: items(o.decisions), risks: items(o.risks), agenda };
}
export type Hit = { id: string; title: string; date: string; t: string; text: string };
export type Followup = { subject: string; body: string };
export type Week = { calls: number; minutes: number; tips: number };

const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const str = (v: unknown): string => (typeof v === "string" ? v : "");
const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

/** The local numbers of `<stem>.quality.json` as the after-call line shows them; null before the call was summarized. */
export function qualityOf(v: unknown): Quality | null {
  const q = obj(v);
  if (!("call" in q)) return null;
  const call = obj(q.call);
  const local = obj(q.local);
  return { minutes: num(call.minutes), lines: num(call.lines), tips: num(local.tips_shown), help_now: num(local.help_now) };
}

export function pageOf(v: unknown): Page {
  const p = obj(v);
  return {
    title: str(p.title),
    start: str(p.start),
    lines: list(p.lines).map((l) => { const o = obj(l); return { t: str(o.t), who: str(o.who), text: str(o.text) }; }),
    tips: list(p.tips).map((x) => { const o = obj(x); return { t: str(o.t), kind: str(o.kind), gist: str(o.gist), detail: str(o.detail), phrase: str(o.phrase) }; }),
    quality: qualityOf(p.quality),
    cut: p.cut === true,
    lists: listsOf(p.lists),
    tasks: list(obj(p.lists).tasks).map((x) => { const o = obj(x); return { owner: str(o.owner), text: str(o.text), due: str(o.due), mine: typeof o.mine === "boolean" ? o.mine : null, t: str(o.t) }; }).filter((x) => x.text),
    notesShown: typeof p.notes_shown === "string" ? p.notes_shown : null,
  };
}

/** W15 (C6): the call memory's answer (livetips_m0.memory through pn_calls_ask). */
export type Answer = { ok: boolean; found: boolean; answer: string; quote: string; id: string; t: string; title: string; date: string; error?: string };
export function answerOf(v: unknown): Answer {
  const o = obj(v);
  return { ok: o.ok !== false, found: o.found !== false && !!str(o.answer), answer: str(o.answer), quote: str(o.quote), id: str(o.id),
    t: str(o.t), title: str(o.title), date: str(o.date), error: o.ok === false ? str(o.error) : undefined };
}

export function hitsOf(v: unknown): Hit[] {
  return list(obj(v).hits)
    .map((h) => { const o = obj(h); return { id: str(o.id), title: str(o.title), date: str(o.date), t: str(o.t), text: str(o.text) }; })
    .filter((h) => h.id);
}

export function followupOf(v: unknown): Followup | null {
  const o = obj(v);
  const subject = str(o.subject);
  const body = str(o.body);
  return subject || body ? { subject, body } : null;
}

/** YYYY-MM-DD of a local date. */
export function day(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** The last 7 days with today (Mac: This week on Home): calls, minutes and tips shown, from the recent list. */
export function weekStats(rows: CallRow[], today: Date): Week {
  const from = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
  const lo = day(from);
  const hi = day(today);
  const week = rows.filter((r) => r.date >= lo && r.date <= hi);
  return {
    calls: week.length,
    minutes: week.reduce((s, r) => s + (r.minutes ?? 0), 0),
    tips: week.reduce((s, r) => s + (r.tips ?? 0), 0),
  };
}

/** The transcript lines that have every word of the filter (case and letter case ignored). */
export function filterLines(lines: Line[], q: string): Line[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return lines;
  return lines.filter((l) => { const s = `${l.who} ${l.text}`.toLowerCase(); return words.every((w) => s.includes(w)); });
}

/** The clipboard of the webview; the old textarea copy when the async API is missing or refused. */
export async function copyText(text: string): Promise<void> {
  try {
    if (globalThis.navigator?.clipboard?.writeText) {
      await globalThis.navigator.clipboard.writeText(text);
      return;
    }
  } catch {
    // refused: try the old way
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = typeof document.execCommand === "function" && document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error("The clipboard did not take the text");
}
