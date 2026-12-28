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
  tipsWindowMode: "window" | "card";
  threadWeb: boolean;
  nameAliases: string[];
  budget: { callSoftUSD: number; callHardUSD: number; monthlyHardUSD: number };
  providerBudgets?: Record<"claude" | "openai" | "gemini", { monthlyUSD: number; alertPercent: number }>;
  callAgent: { enabled: boolean; tools: boolean; model: string; maxUSDPerCall: number; proactive: boolean; proactiveUSDPerCall: number };
  localAI: { enabled: boolean };
  consentSay: boolean;
  consentTextEN: string;
  consentTextUK: string;
  usageLog: boolean;
  shareUsage: boolean;
  shareQuality?: boolean;
  qualityEveryCall: boolean;
  appearance: "system" | "light" | "dark";
  appearanceStyle: "roadbook" | "broadsheet" | "volya" | "daybook" | "classic";
  hotkeys: { help: string; pause: string; mute: string };
  startAtLogin: boolean;
};

export type SettingsView = { settings: Settings; startAtLogin: boolean };
export const FREQUENCIES = ["fewer", "normal", "more", "off"] as const;
export const AGENT_MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"];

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
