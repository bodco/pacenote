// PB-402 (parity M05): what is filled in the one preparation form, kept outside the screens. Expert is the same form on
// the whole window, Back from the call's page (it unmounts Home) and a call that did not start give the form back: all
// come with what was typed. It is reset when the form is closed, when a call really starts, or when another call's form
// is opened.
import { useSyncExternalStore } from "react";
import type { EvChoices } from "./evidencewiz";
import type { Source } from "./sheet";
import type { UpEvent } from "./calendar";

export type PrepMode = "quick" | "expert";

export type PrepDraft = {
  /** changes whenever the draft starts blank: what the form shows about the old draft (a problem, a size check) goes */
  serial: number;
  /** the calendar event the form was opened from ("" for a call by hand): another event is another form */
  key: string;
  /** the event and the title it came with: Start keeps the event (meeting link, series) while the title is the same */
  event: { ev: UpEvent; title: string } | null;
  mode: PrepMode;
  context: string;
  sourcesText: string;
  pages: Source[];
  preset: string;
  blocks: string[] | null;
  plan: "passes" | "compress";
  ev: EvChoices | null;
};

let serial = 0;
const blank = (key = "", event: PrepDraft["event"] = null): PrepDraft => ({
  serial: ++serial, key, event, mode: "quick", context: "", sourcesText: "", pages: [], preset: "client_sync", blocks: null, plan: "passes", ev: null,
});

let current: PrepDraft = blank();
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());

/** A form is opened: another call's form starts blank; the same event's form stays as it is. */
export function openPrepDraft(event: PrepDraft["event"]): void {
  const key = event?.ev.key ?? "";
  if (key !== "" && current.key === key) return;
  current = blank(key, event);
  emit();
}

export function resetPrepDraft(): void {
  current = blank();
  emit();
}

export function getPrepDraft(): PrepDraft {
  return current;
}

export function patchPrepDraft(p: Partial<PrepDraft> | ((d: PrepDraft) => Partial<PrepDraft>)): void {
  current = { ...current, ...(typeof p === "function" ? p(current) : p) };
  emit();
}

export function usePrepDraft(): PrepDraft {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, getPrepDraft, getPrepDraft);
}
