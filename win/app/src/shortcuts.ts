// B9: the call's shortcuts as Settings changes them. The shell checks, tries and saves a combination (hotkeys.rs);
// the window only turns the pressed keys into the shell's display form ("Ctrl+Alt+H").
import type { T } from "./i18n";

export type ShortcutRow = { name: "help" | "pause" | "mute"; accel: string; default: string };
export type Refusal = { code: string; other: string | null };

type Keys = Pick<KeyboardEvent, "code" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey">;

const MODIFIER_CODES = /^(Control|Alt|Shift|Meta|OS)(Left|Right)?$/;

/** The pressed combination in the display form, or null while only modifiers are down (or for Esc alone). */
export function accelOf(e: Keys): string | null {
  if (!e.code || MODIFIER_CODES.test(e.code)) return null;
  const key = /^Key[A-Z]$/.test(e.code) ? e.code.slice(3) : /^Digit\d$/.test(e.code) ? e.code.slice(5) : e.code;
  const mods = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Win"].filter(Boolean);
  return [...mods, key].join("+");
}

/** The words of a refusal: the shell sends a code, never words. */
export function refusalText(t: T, r: Refusal, key: string): string {
  const known = ["modifier", "invalid", "same", "taken", "save"];
  const code = known.includes(r.code) ? r.code : "save";
  return t(`settings.keys.err.${code}`, { key, other: r.other ? t(`settings.keys.${r.other}`) : "" });
}

export function asRefusal(e: unknown): Refusal {
  if (e && typeof e === "object" && "code" in e) return { code: String((e as Refusal).code), other: (e as Refusal).other ?? null };
  return { code: "save", other: null };
}
