// The languages of a call (PB-266 on Windows, the owner 23.12): every language the speech model (Whisper) knows, several
// at once, the first is the main one. The rules are LiveTipsCore/CallLanguageDefaults.swift, the list is
// app/Sources/LiveTipsCore/CallLanguage.swift (CallLanguage.all; tests/calllang.test.tsx compares the two and the core's list). The picker is
// calllangview.tsx; the shell keeps the last pick per project (src-tauri/src/calllang.rs).
import { useCallback, useEffect, useRef, useState } from "react";
import type { Lang, T } from "./i18n";
import { optional } from "./optional";
import { useProjects } from "./sheet";

export const MAX_LANGS = 5;
/** Nothing chosen: Ukrainian and English together, never the language of the window. */
export const DEFAULT_LANGS: readonly string[] = ["uk", "en"];
export const TOP: readonly string[] = ["en", "uk"];

/** Whisper's codes with their English names, in the order of the English names. */
export const NAMES: Readonly<Record<string, string>> = {
  af: "Afrikaans", sq: "Albanian", am: "Amharic", ar: "Arabic", hy: "Armenian", as: "Assamese", az: "Azerbaijani",
  ba: "Bashkir", eu: "Basque", be: "Belarusian", bn: "Bengali", bs: "Bosnian", br: "Breton", bg: "Bulgarian",
  my: "Burmese", yue: "Cantonese", ca: "Catalan", zh: "Chinese", hr: "Croatian", cs: "Czech", da: "Danish",
  nl: "Dutch", en: "English", et: "Estonian", fo: "Faroese", fi: "Finnish", fr: "French", gl: "Galician",
  ka: "Georgian", de: "German", el: "Greek", gu: "Gujarati", ht: "Haitian Creole", ha: "Hausa", haw: "Hawaiian",
  he: "Hebrew", hi: "Hindi", hu: "Hungarian", is: "Icelandic", id: "Indonesian", it: "Italian", ja: "Japanese",
  jw: "Javanese", kn: "Kannada", kk: "Kazakh", km: "Khmer", ko: "Korean", lo: "Lao", la: "Latin", lv: "Latvian",
  ln: "Lingala", lt: "Lithuanian", lb: "Luxembourgish", mk: "Macedonian", mg: "Malagasy", ms: "Malay",
  ml: "Malayalam", mt: "Maltese", mi: "Maori", mr: "Marathi", mn: "Mongolian", ne: "Nepali", no: "Norwegian",
  nn: "Norwegian Nynorsk", oc: "Occitan", ps: "Pashto", fa: "Persian", pl: "Polish", pt: "Portuguese",
  pa: "Punjabi", ro: "Romanian", ru: "Russian", sa: "Sanskrit", sr: "Serbian", sn: "Shona", sd: "Sindhi",
  si: "Sinhala", sk: "Slovak", sl: "Slovenian", so: "Somali", es: "Spanish", su: "Sundanese", sw: "Swahili",
  sv: "Swedish", tl: "Tagalog", tg: "Tajik", ta: "Tamil", tt: "Tatar", te: "Telugu", th: "Thai", bo: "Tibetan",
  tr: "Turkish", tk: "Turkmen", uk: "Ukrainian", ur: "Urdu", uz: "Uzbek", vi: "Vietnamese", cy: "Welsh",
  yi: "Yiddish", yo: "Yoruba",
};
export const CODES = Object.keys(NAMES);

/** The codes of a value ("uk+en", "en-US", the recorder's legacy "mix") or of a list: no repeats, at most five. */
export function codesOf(value: unknown): string[] {
  const v = (Array.isArray(value) ? value.join("+") : typeof value === "string" ? value : "").trim().toLowerCase();
  const out: string[] = [];
  for (const p of (v === "mix" ? "uk+en" : v).split(/[+, ]+/)) {
    const c = p.split(/[-_]/)[0] ?? "";
    if (/^[a-z]{2,3}$/.test(c) && !out.includes(c)) out.push(c);
  }
  return out.slice(0, MAX_LANGS);
}

/** Ticks or unticks a language. The last one stays unless `empty` allows none; a sixth is not added. */
export function toggle(codes: string[], code: string, empty = false): string[] {
  if (codes.includes(code)) return codes.length > 1 || empty ? codes.filter((c) => c !== code) : codes;
  return codes.length < MAX_LANGS ? [...codes, code] : codes;
}

export const makeMain = (codes: string[], code: string): string[] => [code, ...codes.filter((c) => c !== code)];

/** The language's name in the window's language; English when the system does not know it. */
export function langName(code: string, ui: Lang): string {
  const english = NAMES[code] ?? code;
  if (ui === "en") return english;
  try {
    const n = new Intl.DisplayNames([ui], { type: "language", fallback: "none" }).of(code);
    return n ? n.charAt(0).toLocaleUpperCase(ui) + n.slice(1) : english;
  } catch {
    return english;
  }
}

/** "Ukrainian + English", or "Ukrainian + 2 more" from three on; "" for none. */
export function langLabel(codes: string[], t: T, ui: Lang): string {
  if (codes.length > 2) return t("lang.more", { name: langName(codes[0]!, ui), n: codes.length - 1 });
  return codes.map((c) => langName(c, ui)).join(" + ");
}

/** The languages a search finds: by the name in the window's language, the English name or the code. */
export function found(query: string, ui: Lang): string[] {
  const q = query.trim().toLocaleLowerCase(ui);
  if (!q) return [...TOP, ...CODES.filter((c) => !TOP.includes(c))];
  return CODES.filter((c) => c === q || NAMES[c]!.toLowerCase().includes(q) || langName(c, ui).toLocaleLowerCase(ui).includes(q));
}

/** The language fields of pn_call_start; the shell makes me_lang, langs and me_langs of them (call.rs). */
export function callLangArgs(codes: string[]): { meLang: string; otherLangs: string[] } {
  const [me, ...rest] = codes.length ? codes : DEFAULT_LANGS;
  return { meLang: me!, otherLangs: rest };
}

/** What a call starts with: the last pick for this project, else the project's own languages with the client's after
 *  them, else Ukrainian and English. */
export function startLangs(remembered: unknown, project?: { callLanguages?: string; clientLanguage?: string }): string[] {
  const last = codesOf(remembered);
  if (last.length) return last;
  const own = codesOf(project?.callLanguages);
  return own.length ? codesOf([...own, ...codesOf(project?.clientLanguage)]) : [...DEFAULT_LANGS];
}

/** The languages of the next call of the current project. A pick is remembered for the project at once; a switch made in
 *  the tips window is read when the call ends. */
export function useCallLangs(inCall: boolean): [string[], (codes: string[]) => void] {
  const p = useProjects();
  const project = p?.projects.find((x) => x.slug === p.current);
  const [langs, setLangs] = useState<string[]>([...DEFAULT_LANGS]);
  const turn = useRef(0); // an answer that comes after a pick or another project is dropped
  const { slug, callLanguages, clientLanguage } = project ?? {};
  useEffect(() => {
    const mine = ++turn.current;
    const set = (kept: unknown) => { if (turn.current === mine) setLangs(startLangs(kept, { callLanguages, clientLanguage })); };
    optional<unknown>("pn_call_langs", { langs: null }).then((r) => set(r.available ? r.value : null), () => set(null));
  }, [slug, callLanguages, clientLanguage, inCall]);
  const pick = useCallback((codes: string[]) => {
    turn.current++;
    setLangs(codes);
    optional("pn_call_langs", { langs: codes }).catch(() => {});
  }, []);
  return [langs, pick];
}
