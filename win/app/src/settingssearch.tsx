// W15 (parity H3): the search on top of Settings, the Mac's SettingsSearchUI. Every Settings card is a section of the
// page; a query hides the cards whose words do not hold every word of it, Return goes to the first one left, Escape
// clears, Ctrl+F focuses the field (Command-F on the Mac).
import { useEffect, useRef, useState, type RefObject } from "react";
import type { T } from "./i18n";

/** Every word of the query is in the text (case and accents ignored). */
export function matches(text: string, query: string): boolean {
  const norm = (s: string) => s.toLocaleLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
  const hay = norm(text);
  return norm(query).split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}

export function SettingsSearch({ t, within }: { t: T; within: RefObject<HTMLElement | null> }) {
  const [q, setQ] = useState("");
  const [shown, setShown] = useState<number | null>(null);
  const box = useRef<HTMLInputElement>(null);
  const cards = () => Array.from(within.current?.querySelectorAll<HTMLElement>(":scope > section.card") ?? []);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.ctrlKey && !e.altKey && e.key.toLowerCase() === "f") { e.preventDefault(); box.current?.focus(); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  useEffect(() => {
    const all = cards();
    if (!q.trim()) { all.forEach((s) => { s.hidden = false; }); setShown(null); return; }
    let n = 0;
    all.forEach((s) => { const hit = matches(s.textContent ?? "", q); s.hidden = !hit; if (hit) n++; });
    setShown(n);
  });
  const first = () => {
    const s = cards().find((x) => !x.hidden);
    if (!s) return;
    s.scrollIntoView?.({ block: "start" });
    const h = s.querySelector<HTMLElement>("h2");
    if (h) { h.tabIndex = -1; h.focus(); }
  };
  return (
    <div className="row" role="search">
      <input ref={box} type="search" aria-label={t("search.placeholder")} placeholder={t("search.placeholder")} value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); first(); } else if (e.key === "Escape") setQ(""); }} />
      {q && <button type="button" aria-label={t("search.clear")} onClick={() => setQ("")}>x</button>}
      <span className="muted" aria-live="polite" data-testid="settings-search-count">
        {shown === null ? "" : shown === 0 ? t("search.none") : t("search.results", { n: shown })}
      </span>
    </div>
  );
}
