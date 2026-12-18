// The window's words (PB-295): en.json and uk.json hold the same keys (tests/i18n.test.ts checks it).
import en from "./en.json";
import uk from "./uk.json";
// W12: the account's words in their own tables (account.en.json, account.uk.json), merged here
import accountEn from "./account.en.json";
import accountUk from "./account.uk.json";
// W13: the Meeting Sheet, projects and live preparation words (sheet.en.json, sheet.uk.json)
import sheetEn from "./sheet.en.json";
import sheetUk from "./sheet.uk.json";

export type Lang = "en" | "uk";
export const LANGS: Lang[] = ["en", "uk"];
export type Vars = Record<string, string | number>;
export type T = (key: string, vars?: Vars) => string;

const TABLES: Record<Lang, Record<string, string>> = { en: { ...en, ...accountEn, ...sheetEn }, uk: { ...uk, ...accountUk, ...sheetUk } };
const STORE_KEY = "pn.lang";

export function isLang(v: unknown): v is Lang {
  return v === "en" || v === "uk";
}

/** The saved choice, else the Windows display language (Ukrainian -> uk), else English. */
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
