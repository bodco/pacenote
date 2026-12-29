// The window's words (PB-295): en.json and uk.json hold the same keys (tests/i18n.test.ts checks it). H12: a string the
// Mac already has is used under the Mac's key from app/Resources/i18n (the keys in shared.json, see vite.config.ts),
// so the two clients say it the same way; en.json and uk.json hold only what the Mac does not.
import en from "./en.json";
import uk from "./uk.json";
import mac from "virtual:pn-mac-i18n";
// W12: the account's words in their own tables (account.en.json, account.uk.json), merged here
import accountEn from "./account.en.json";
import accountUk from "./account.uk.json";
// W15: the sweep's words (notices, settings, diagnostics, the call page's edits)
import w15En from "./w15.en.json";
import w15Uk from "./w15.uk.json";
// W13: the Meeting Sheet, projects and live preparation words (sheet.en.json, sheet.uk.json)
import sheetEn from "./sheet.en.json";
import sheetUk from "./sheet.uk.json";
// W14: recording, Sales and presentation words (modes.en.json, modes.uk.json)
import modesEn from "./modes.en.json";
import modesUk from "./modes.uk.json";
import aiEn from "./ai.en.json";
import aiUk from "./ai.uk.json";
// Team calls: several people, Day, Week and Month, comments and Who can open it
import shareEn from "./share.en.json";
import shareUk from "./share.uk.json";
// PB-454: Ask your computer, the words that differ from the Mac's (this computer, Windows Hello)
import appsEn from "./apps.en.json";
import appsUk from "./apps.uk.json";

export type Lang = "en" | "uk";
export const LANGS: Lang[] = ["en", "uk"];
export type Vars = Record<string, string | number>;
export type T = (key: string, vars?: Vars) => string;

const TABLES: Record<Lang, Record<string, string>> = {
  en: { ...mac.en, ...en, ...accountEn, ...sheetEn, ...modesEn, ...w15En, ...aiEn, ...shareEn, ...appsEn },
  uk: { ...mac.uk, ...uk, ...accountUk, ...sheetUk, ...modesUk, ...w15Uk, ...aiUk, ...shareUk, ...appsUk },
};
const STORE_KEY = "pn.lang";

export function isLang(v: unknown): v is Lang {
  return v === "en" || v === "uk";
}

/** The saved choice (per line: each line has its own identifier, so its own WebView2 profile and storage), else the Windows display language (Ukrainian -> uk), else English. */
export function initialLang(): Lang {
  try {
    const saved = globalThis.localStorage?.getItem(STORE_KEY);
    if (isLang(saved)) return saved;
  } catch {
    // storage may be off: fall through
  }
  const nav = (globalThis.navigator?.language ?? "en").toLowerCase();
  return nav.startsWith("uk") ? "uk" : "en";
}

export function saveLang(lang: Lang): void {
  try {
    globalThis.localStorage?.setItem(STORE_KEY, lang);
  } catch {
    // not saved: the next start falls back to the display language
  }
}

export function translator(lang: Lang): T {
  return (key, vars) => {
    const raw = TABLES[lang][key] ?? TABLES.en[key] ?? key;
    return vars ? raw.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m)) : raw;
  };
}
