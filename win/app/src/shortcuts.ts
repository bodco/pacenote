// B9: the call's shortcuts as Settings changes them. The shell checks, tries and saves a combination (hotkeys.rs);
// the window only turns the pressed keys into the shell's display form ("Ctrl+Alt+H").
import type { T } from "./i18n";

export type ShortcutRow = { name: "help" | "pause" | "mute"; accel: string; default: string };
export type Refusal = { code: string; other: string | null };

type Keys = Pick<KeyboardEvent, "code" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey"> & { getModifierState?: (k: string) => boolean };

const MODIFIER_CODES = /^(Control|Alt|Shift|Meta|OS)(Left|Right)?$/;

/** The modifier a key code is ("ControlLeft" -> "Ctrl"), or null for any other key. */
export function modifierOf(code: string): Mod | null {
  const m = /^(Control|Alt|Shift|Meta|OS)(Left|Right)?$/.exec(code);
  if (!m) return null;
  return ({ Control: "Ctrl", Alt: "Alt", Shift: "Shift", Meta: "Win", OS: "Win" } as const)[m[1] as "Control"];
}
export type Mod = "Ctrl" | "Alt" | "Shift" | "Win";

/**
 * The pressed combination in the display form, or null while only modifiers are down (or for Esc alone). `held` are
 * the modifiers seen going down and not up yet: with a keyboard layout that has AltGr characters (Ukrainian, Polish,
 * German) WebView2 reports Ctrl+Alt as AltGraph and drops ctrlKey, so the event's own flags are not enough.
 */
export function accelOf(e: Keys, held: ReadonlySet<Mod> = new Set()): string | null {
  if (!e.code || MODIFIER_CODES.test(e.code)) return null;
  const key = /^Key[A-Z]$/.test(e.code) ? e.code.slice(3) : /^Digit\d$/.test(e.code) ? e.code.slice(5) : e.code;
  const altGr = e.getModifierState?.("AltGraph") === true;
  const on = (m: Mod, flag: boolean) => (flag || held.has(m) ? m : null);
  const mods = [on("Ctrl", e.ctrlKey || altGr), on("Alt", e.altKey || altGr), on("Shift", e.shiftKey), on("Win", e.metaKey)].filter(Boolean);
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
