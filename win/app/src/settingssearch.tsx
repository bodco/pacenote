// W15 (parity H3): the search on top of Settings, the Mac's SettingsSearchUI. PB-404: the search reads the list of settings
// (settingspanes.ts), its results replace the menu and a click opens the page and marks the setting (settingsshell.tsx).
// Return opens the first result, Escape clears, Ctrl+F focuses the field (Command-F on the Mac).
import { useEffect, type RefObject } from "react";
import type { T } from "./i18n";

/** Every word of the query is in the text (case and accents ignored). */
export function matches(text: string, query: string): boolean {
  const norm = (s: string) => s.toLocaleLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
  const hay = norm(text);
  return norm(query).split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}

export function SettingsSearch({ t, q, setQ, count, box, first }: {
  t: T; q: string; setQ: (q: string) => void; count: number | null; box: RefObject<HTMLInputElement | null>; first: () => void;
}) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.ctrlKey && !e.altKey && e.key.toLowerCase() === "f") { e.preventDefault(); box.current?.focus(); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [box]);
  return (
    <div className="row" role="search">
      <input ref={box} type="search" aria-label={t("search.placeholder")} placeholder={t("search.placeholder")} value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); first(); } else if (e.key === "Escape") setQ(""); }} />
      {q && <button type="button" aria-label={t("search.clear")} onClick={() => setQ("")}>x</button>}
      <span className="muted" aria-live="polite" data-testid="settings-search-count">
        {count === null ? "" : count === 0 ? t("search.none") : t("search.results", { n: count })}
      </span>
    </div>
  );
}
