// W15 (parity H2, H3, B9): the settings as the core keeps them (rules/settings.schema.json, livetips_m0.app_settings).
// Pure helpers for the Settings cards; the shell saves through pn_settings_set.

export type Settings = {
  tipFrequency: "fewer" | "normal" | "more" | "off";
  agreementCheck: boolean;
  hedgeEnabled: boolean;
  answerAny: boolean;
  speakersEnabled: boolean;
  stealthDefault: boolean;
  floatingCallControls: boolean;
  threadWeb: boolean;
  nameAliases: string[];
  budget: { callSoftUSD: number; callHardUSD: number; monthlyHardUSD: number };
  callAgent: { enabled: boolean; tools: boolean; model: string; maxUSDPerCall: number; proactive: boolean; proactiveUSDPerCall: number };
  localAI: { enabled: boolean };
  consentSay: boolean;
  consentTextEN: string;
  consentTextUK: string;
  usageLog: boolean;
  shareUsage: boolean;
  qualityEveryCall: boolean;
  appearance: "system" | "light" | "dark";
  hotkeys: { help: string; pause: string; mute: string };
  startAtLogin: boolean;
};

export type SettingsView = { settings: Settings; startAtLogin: boolean };
export const FREQUENCIES = ["fewer", "normal", "more", "off"] as const;
export const KEY_NAMES = ["help", "pause", "mute"] as const;
export const AGENT_MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"];

/** The schema's rule (settings.rs `valid_key`): modifiers in the order Ctrl, Alt, Shift, Win, then one letter or digit;
 * two modifiers at least unless Win is one. */
export function validKey(s: string): boolean {
  const parts = s.split("+");
  const key = parts.pop() ?? "";
  const order = ["Ctrl", "Alt", "Shift", "Win"];
  let last = -1;
  for (const m of parts) {
    const i = order.indexOf(m);
    if (i <= last) return false;
    last = i;
  }
  return /^[A-Z0-9]$/.test(key) && (parts.length >= 2 || parts.includes("Win"));
}

/** A pressed combination as Settings saves it, or null for a lone modifier or a key that is not a letter or digit. */
export function keyFromEvent(e: { ctrlKey: boolean; altKey: boolean; shiftKey: boolean; metaKey: boolean; code: string }): string | null {
  const m = /^(?:Key([A-Z])|Digit([0-9]))$/.exec(e.code);
  if (!m) return null;
  const mods = [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Win"].filter(Boolean) as string[];
  const s = [...mods, m[1] ?? m[2]].join("+");
  return validKey(s) ? s : null;
}

/** The actions that share a key with another one. */
export function clashes(keys: Record<string, string>): string[] {
  const all = Object.entries(keys);
  return all.filter(([, v]) => all.filter(([, o]) => o === v).length > 1).map(([k]) => k);
}

/** "Mike, Mikey ,," -> ["Mike", "Mikey"] (at most 20, each at most 80 characters, no repeats). */
export function aliases(text: string): string[] {
  const out: string[] = [];
  for (const a of text.split(",").map((x) => x.trim()).filter(Boolean)) {
    const v = a.slice(0, 80);
    if (!out.includes(v)) out.push(v);
  }
  return out.slice(0, 20);
}

/** A dollar amount typed in a box, kept inside the schema's range; NaN keeps the old one. */
export function amount(text: string, old: number, min: number, max: number): number {
  const v = Number(text.replace(",", "."));
  if (!Number.isFinite(v)) return old;
  return Math.min(max, Math.max(min, Math.round(v * 100) / 100));
}
