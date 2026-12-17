// What the screens get from App: the shell's overview, the live state of the call and the actions.
import type { CallView, Quality } from "./call";
import type { Choice } from "./choice";
import type { Lang, T } from "./i18n";
import type { Progress, Status } from "./setup";

export type Line = { line: string; productName: string; identifier: string; api: string };
export type Core = { python: string; root: string; source: string };
export type Overview = { line: Line; dataDir: string; core: Core | null; coreError: string | null; setup: Status | null };
export type CallRow = { id: string; title: string; date: string; time: string | null; minutes: number | null; hasNotes: boolean };
export type NotesState = { ok: boolean; path: string | null; error: string | null };
export type Update = { enabled: boolean; current: string; available: string | null };

export type Ctx = {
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
  install: { running: boolean; step: string | null; progress: Progress | null };
  installEngine: () => void;
  reload: () => void;
  recent: CallRow[];
  title: string;
  setTitle: (s: string) => void;
  meLang: string;
  setMeLang: (s: string) => void;
  startCall: () => void;
  openCall: (what: "notes" | "folder") => void;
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
  report: (e: unknown) => void;
};
