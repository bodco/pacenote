// W14, slice 7: the data shapes and the plain logic of the recording, Sales and presentation screens (modesview.tsx).
// The shell answers through the core (rec.rs, modes.rs, slice7.rs); nothing here touches files.

export type RecKind = "off" | "audio" | "video";

/** What Start call adds to the call: the meeting type, Sales mode, the recording and the deck (StartArgs in call.rs). */
export type StartOpts = {
  callType: CallType;
  /** W15 (D1): who the call is with, and the PM's role in an interview. */
  audience: Audience;
  hiringRole: HiringRole;
  sales: boolean;
  method: string;
  minutes: number;
  recording: RecKind;
  /** window:<hwnd> or display:<id>; "" takes Settings (the screen, or the call's window). */
  recSource: string;
  recLabel: string;
  deck: Deck | null;
};

export type DeckSlide = { n: number; title: string; text?: string; notes?: string; src?: number };
export type Deck = { id: string; file: string; format: string; slides: DeckSlide[]; thumbs?: boolean };

export type CallType = "auto" | "presentation" | "interview" | "transcript";
export type Audience = "auto" | "client" | "team";
export type HiringRole = "observer" | "interviewer" | "coach";
export const CALL_TYPES: CallType[] = ["auto", "presentation", "interview", "transcript"];
export const AUDIENCES: Audience[] = ["auto", "client", "team"];
export const HIRING_ROLES: HiringRole[] = ["observer", "interviewer", "coach"];

/** W15 (D1): the setup a regular meeting's last call started with (pn_call_setup), as options to start with. */
export function setupOf(v: unknown): Pick<StartOpts, "callType" | "audience" | "hiringRole"> | null {
  const o = v as Record<string, unknown> | null;
  if (!o || typeof o !== "object") return null;
  const pick = <K extends string>(x: unknown, all: K[], d: K): K => (all.includes(x as K) ? (x as K) : d);
  return { callType: pick(o.call_type, CALL_TYPES, "auto"), audience: pick(o.audience, AUDIENCES, "auto"), hiringRole: pick(o.hiring_role, HIRING_ROLES, "observer") };
}

export const defaultOpts = (recording: RecKind = "off"): StartOpts => ({
  callType: "auto", audience: "auto", hiringRole: "observer", sales: false, method: "", minutes: 30, recording, recSource: "", recLabel: "", deck: null,
});

/** The extra fields of pn_call_start's args. */
export function startArgs(o: StartOpts): Record<string, unknown> {
  const a: Record<string, unknown> = {};
  const minutes = Math.max(5, Math.min(600, Math.round(o.minutes || 30)));
  // the planned length matters only to the time advice of a talk and to Sales (a plain call keeps its request)
  if (o.callType === "presentation" || o.sales) a.plannedMin = minutes;
  if (o.callType !== "auto") a.callType = o.callType;
  if (o.audience !== "auto") a.audience = o.audience;
  if (o.callType === "interview") a.hiringRole = o.hiringRole;
  if (o.sales) a.sales = { enabled: true, method: o.method, planned_min: minutes };
  if (o.recording !== "off") a.recording = o.recording;
  if (o.recording === "video" && o.recSource) {
    a.recSource = o.recSource;
    a.recLabel = o.recLabel;
  }
  if (o.callType === "presentation" && o.deck) a.deck = o.deck.id;
  return a;
}

export function deckOf(v: unknown): Deck | null {
  const d = v as Partial<Deck> | null;
  if (!d || typeof d.id !== "string" || !Array.isArray(d.slides)) return null;
  return { id: d.id, file: String(d.file ?? ""), format: String(d.format ?? ""), slides: d.slides as DeckSlide[], thumbs: !!d.thumbs };
}

export function fileName(p: string): string {
  return p.split(/[\\/]/).pop() ?? p;
}

// ---------- recording ----------

export type RecView = { state: "off" | "choosing" | "starting" | "recording" | "paused"; kind: "audio" | "video"; elapsed: number; source: string; note: string };

export function mmss(sec: number): string {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + ":" + String(x).padStart(2, "0");
}

export type Display = { id: string; name: string; primary: boolean; width: number; height: number };
export type Win = { hwnd: number; pid: number; exe: string; app: string; title: string; width: number; height: number };
export type Sources = { displays: Display[]; windows: Win[]; best: number | null };

export function sourcesOf(v: unknown): Sources {
  const o = (v ?? {}) as Partial<Sources>;
  return { displays: Array.isArray(o.displays) ? o.displays : [], windows: Array.isArray(o.windows) ? o.windows : [], best: typeof o.best === "number" ? o.best : null };
}

export function winLabel(w: Win): string {
  return w.title && w.title !== w.app ? `${w.app} - ${w.title}` : w.app;
}

/** The picker's first choice: the call's window when the core found one, else the main screen. */
export function preselect(s: Sources): string {
  if (s.best !== null && s.windows.some((w) => w.hwnd === s.best)) return `window:${s.best}`;
  return `display:${s.displays.find((d) => d.primary)?.id ?? s.displays[0]?.id ?? ""}`;
}

export type RecSettings = {
  auto: boolean; kind: "audio" | "video"; quality: string; codec: "h264" | "hevc"; source: "display" | "window";
  display: string; windowPick: "ask" | "auto"; mic: boolean; consentSay: boolean; consentChat: boolean;
  consentTextEN?: string; consentTextUK?: string; consentRecTextEN?: string; consentRecTextUK?: string;
};
export type Preset = { id: string; fps: number; maxWidth: number; mbPerHour: number };
export type RecSettingsAnswer = { settings: RecSettings; presets: Preset[]; audio_mb_per_hour: number; mb_per_hour: number; default_for_call: RecKind;
  consent: Record<"en" | "uk", { plain: string; recorded: string }> };

export type Part = { file: string; name: string; kind: "audio" | "video"; seconds: number; bytes: number; exists: boolean; started: string; url?: string };

export function mb(bytes: number): string {
  const m = bytes / 1_000_000;
  return m >= 100 ? String(Math.round(m)) : m.toFixed(1);
}

// ---------- Sales ----------

export type Method = { key: string; name: string; desc: string; tier: "core" | "more"; when: string; recommended: boolean;
  criteria: { key: string; name: string; explain: string }[] };

export function methodsOf(v: unknown): { def: string; methods: Method[] } {
  const o = (v ?? {}) as { default?: string; methods?: Method[] };
  const methods = Array.isArray(o.methods) ? o.methods : [];
  // core methods first, then the rest (PB-111)
  return { def: o.default ?? "", methods: [...methods.filter((m) => m.tier === "core"), ...methods.filter((m) => m.tier !== "core")] };
}

export type Criterion = { criterion?: string; key?: string; state: "unknown" | "partial" | "known"; what?: string; edited?: boolean; skip?: boolean };
export type SalesSummary = {
  method: string; criteria: Criterion[]; next_step?: { what?: string; due?: string; owner?: string };
  scorecard?: { known: number; total: number };
  method_score?: { plan?: { has: boolean; planned: number; points: number; share?: number | null } };
  risks?: { kind: string; what: string }[];
};

export const NEXT_STATE: Record<Criterion["state"], Criterion["state"]> = { unknown: "partial", partial: "known", known: "unknown" };

export function critKey(c: Criterion): string {
  return c.criterion ?? c.key ?? "";
}

// ---------- the talk and the rehearsal ----------

export type TalkSlide = { n: number; title: string; who: string; speaker: string; sec: number; say: string; qa: { q: string; a: string }[]; skip: boolean; mine: boolean; edited: boolean };
export type Talk = { exists: boolean; title: string; slides: TalkSlide[]; mine_sec: number; total_sec: number;
  steps: { n: number; title: string; say: string[]; secs: number }[];
  rehearsal: { last: { score: number; date: string } | null; before_update: boolean; minutes: number | null } };

export type Question = { q: string; why: string; slide: number | null };
export type Scored = { q: string; score: number; feedback: string; better: string; slide: number | null };
export type RehearsalResult = { score: number; overall: string; plan: number; ran: number; over: number[]; over_list: string; over_by: string;
  proposal: { say: Record<string, string>; qa: Record<string, { q: string; a: string }[]>; slides: number[] } };

/** Seconds of the talk that are the person's own (shared slides count), as Your talk sums them. */
export function mineSeconds(t: Pick<Talk, "slides">): number {
  return t.slides.filter((s) => s.mine && !s.skip).reduce((a, s) => a + s.sec, 0);
}
