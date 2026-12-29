// What the screens get from App: the shell's overview, the live state of the call and the actions.
import type { CallView, Quality } from "./call";
import type { Choice } from "./choice";
import type { Lang, T } from "./i18n";
import type { Progress, Status } from "./setup";
import type { ModesCtx } from "./modesview";
import type { UpEvent } from "./calendar";
import type { PaneId } from "./settingspanes";

/** `defaultStyle` (PB-449): the style a fresh install of this line opens in (Daybook for Dev, Broadsheet for Prod). */
export type Line = { line: string; productName: string; identifier: string; api: string; badge?: string; defaultStyle?: string };
export type Core = { python: string; root: string; source: string };
export type Overview = { line: Line; dataDir: string; core: Core | null; coreError: string | null; setup: Status | null };
/** `onServer` (G8, M2): the call's files left this PC after a verified upload; its page brings the text back first. */
export type CallRow = { id: string; title: string; date: string; time: string | null; minutes: number | null; tips?: number | null; hasNotes: boolean; onServer?: boolean };
export type NotesState = { ok: boolean; path: string | null; error: string | null };
export type Update = { enabled: boolean; current: string; available: string | null };
/** D9, D10 (meeting.rs): stop the call when the meeting ends; suggest starting tips when a meeting app takes the mic. */
export type MeetingPrefs = { stopOnEnd: boolean; suggest: boolean };
/** W15 (D11): the calendar event a call starts from (Up next): its id holds the meeting's lock (D2), its end feeds the
 * time coach (B25), a meeting link lets the PM's own speech start a standby call (PB-268). */
// C9: startMs and meetLink (a meet.google.com link only) let the shell read the Google Meet record after the call
export type CallEvent = { id: string; endMs: number | null; link: boolean; startMs?: number | null; meetLink?: string | null; uid?: string | null };

/** PB-404: which page of Settings is open and what a link or the search asked to mark (`n` counts the asks, so the same
 *  one again marks again). Absent in screens tested alone. */
export type SettingsNav = {
  pane: PaneId;
  entry?: string;
  n: number;
  setPane: (p: PaneId) => void;
  /** Team shows in the menu only for a team lead or C-level (as on the Mac). */
  team: boolean;
  goStats?: () => void;
};

export type Ctx = {
  /** PB-404: the page of Settings. */
  settings?: SettingsNav;
  t: T;
  lang: Lang;
  setLang: (l: Lang) => void;
  ov: Overview | null;
  hasKey: boolean | null;
  saveKey: (key: string) => Promise<void>;
  clearKey: () => void;
  choice: Choice | null;
  bench: { busy: boolean; lines: string[] };
  measure: () => void;
  install: { running: boolean; step: string | null; progress: Progress | null; lines?: string[] };
  installEngine: () => void;
  reload: () => void;
  recent: CallRow[];
  title: string;
  setTitle: (s: string) => void;
  /** The languages of the next call, the main one first (calllang.ts); a pick is remembered for the project. */
  langs: string[];
  setLangs: (codes: string[]) => void;
  /** Starts the call; `titleIfEmpty` names it when the title field is empty (the D9 offer: "Zoom meeting");
   * `override` replaces the typed title (a call started from Up next, D8). */
  startCall: (titleIfEmpty?: string, override?: string, event?: CallEvent) => void;
  /** PB-402: why the last start did not happen; the preparation form shows it at its bottom (the banner has it too). */
  startProblem?: Problem | null;
  /** W15 (A15): Start recording when the other side speaks (standby), remembered on this computer as on the Mac. */
  standby?: boolean;
  setStandby?: (on: boolean) => void;
  /** W15 (A22): the ended call's transcript is still being finished in the background. */
  finishing?: boolean;
  /** W15 (A16): continue the last ended call (the core keeps its request); `title` is shown while it starts. */
  continueCall: (title: string) => void;
  /** D9: the meeting app that took the microphone (Home banner), or null. */
  meetingOffer: string | null;
  /** D9, the calendar half: the Up next event the offer is for, or null for a meeting app alone. */
  meetingEvent: UpEvent | null;
  dismissOffer: () => void;
  meetingPrefs: MeetingPrefs | null;
  setMeetingPrefs: (p: MeetingPrefs) => void;
  /** Opens the last call's notes or folder; with `id` (from pn_calls_list) that call's. */
  openCall: (what: "notes" | "folder", id?: string) => void;
  call: CallView | null;
  now: number;
  ending: boolean;
  endCall: () => void;
  inCall: boolean;
  lastFile: string | null;
  quality: Quality | null;
  notes: NotesState | null;
  version: string | null;
  update: { info: Update | null; busy: boolean; check: () => void; install: () => void };
  /** Shows a problem: `what` is the i18n key of a plain lead line, `e` the raw error, shown only under Details. */
  report: (what: string, e: unknown) => void;
  /** W13: an AI can prepare (a Claude key, or Claude Code signed in on this computer) */
  aiReady: boolean;
  /** W13: changes when the current project changes (the window reloads what belongs to the project) */
  projectKey: string;
  projectChanged: () => void;
  /** W14, slice 7: recording, Sales and presentation (modesview.tsx); absent in screens tested alone. */
  modes?: ModesCtx;
};

/** A problem the window shows: a translated lead (i18n key, translated at render) and the raw text for Details. */
export type Problem = { what: string; detail: string | null };

export function problemOf(what: string, e: unknown): Problem {
  const raw = e instanceof Error ? e.message : e == null ? "" : String(e);
  return { what, detail: raw.trim() ? raw.trim() : null };
}
