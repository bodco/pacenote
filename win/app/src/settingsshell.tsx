// PB-404: the frame of Settings, as the Mac's Daybook has it (DaySettings.dayBody): a menu of groups on the left, one page on
// the right, the search over both. Every page stays mounted (the others only hidden), so a card keeps its state and the
// search reads the words of every card; the open page is `nav.pane`, kept by App so a link can name it.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { T } from "./i18n";
import type { SettingsNav } from "./ctx";
import { DEFAULT_PANE, GROUPS, entryOf, paneTitleKey, searchEntries, shownPanes, type Entry, type PaneId } from "./settingspanes";
import { SettingsSearch, matches } from "./settingssearch";

const MARK_MS = 2000;

/** The part of a card the words of a search are in: its label, a sub heading or a line, else the whole card. */
function placeOf(card: HTMLElement, words: string): HTMLElement {
  if (!words.trim()) return card;
  const head = card.querySelector("h2");
  if (head && matches(head.textContent ?? "", words)) return card;
  const hit = Array.from(card.querySelectorAll<HTMLElement>("label, h3, h4, dt, p")).find((n) => matches(n.textContent ?? "", words));
  return hit ?? card;
}

export function SettingsShell({ t, nav, pages }: { t: T; nav: SettingsNav; pages: Partial<Record<PaneId, ReactNode>> }) {
  const who = { team: nav.team };
  const [q, setQ] = useState("");
  const [ask, setAsk] = useState<{ id: string; n: number; words: string } | null>(nav.entry ? { id: nav.entry, n: nav.n, words: "" } : null);
  const box = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const pane: PaneId = shownPanes([nav.pane], who).length > 0 ? nav.pane : DEFAULT_PANE;

  // a link that names a setting marks it (the page itself comes from App's `nav.pane`)
  useEffect(() => {
    const entry = nav.entry;
    if (entry) setAsk((a) => (a && a.id === entry && a.n === nav.n ? a : { id: entry, n: nav.n, words: "" }));
  }, [nav.entry, nav.n]);

  /** The card of an entry: its `find` is the heading (or the card), the card is the section around it. */
  const cardOf = (e: Entry): HTMLElement | null => {
    const el = area.current?.querySelector<HTMLElement>(e.find) ?? null;
    return el ? (el.closest("section") as HTMLElement | null) ?? el : null;
  };
  const text = (e: Entry) => cardOf(e)?.textContent ?? "";
  const hits = useMemo(() => searchEntries(t, q, who, text), [t, q, nav.team, nav.pane, ask]);   // eslint-disable-line react-hooks/exhaustive-deps

  // open the page of the asked setting, open its Advanced, scroll to it, mark it for a moment
  useEffect(() => {
    if (!ask) return;
    const e = entryOf(ask.id);
    if (!e) return;
    let done = false;
    let stop: ReturnType<typeof setTimeout> | undefined;
    let marked: HTMLElement | undefined;
    const unmark = () => { marked?.removeAttribute("data-mark"); marked?.classList.remove("setting-mark"); };
    const run = () => {
      const card = cardOf(e);
      if (!card || done) return !!card;
      done = true;
      const det = card.closest("details");
      if (det && !det.open) det.open = true;
      const place = placeOf(card, ask.words);
      place.scrollIntoView?.({ block: "center" });
      const h = card.querySelector<HTMLElement>("h2, h3");
      if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
      marked = place;
      place.setAttribute("data-mark", "1");
      place.classList.add("setting-mark");
      stop = setTimeout(unmark, MARK_MS);
      return true;
    };
    let seen: MutationObserver | undefined;
    let give: ReturnType<typeof setTimeout> | undefined;
    if (!run()) {
      // the card is not drawn yet (it loads its state first): wait for it a few seconds
      seen = new MutationObserver(() => { if (run()) seen?.disconnect(); });
      if (area.current) seen.observe(area.current, { childList: true, subtree: true });
      give = setTimeout(() => seen?.disconnect(), 5000);
    }
    return () => { seen?.disconnect(); if (give) clearTimeout(give); if (stop) clearTimeout(stop); unmark(); };
  }, [ask]);

  const open = (e: Entry) => {
    nav.setPane(e.pane);
    setAsk({ id: e.id, n: Date.now(), words: q });
    setQ("");
  };
  const searching = q.trim() !== "";

  return (
    <div className="settings-frame" data-testid="settings-frame">
      <div className="settings-side">
        <SettingsSearch t={t} q={q} setQ={setQ} box={box} count={searching ? hits.length : null} first={() => { if (hits[0]) open(hits[0]); }} />
        {searching ? (
          <ul className="plain settings-results" data-testid="settings-results">
            {hits.map((e) => (
              <li key={e.id}>
                <button type="button" className="link" onClick={() => open(e)}>{t(e.label)}</button>{" "}
                <span className="muted">{t(paneTitleKey(e.pane))}</span>
              </li>
            ))}
          </ul>
        ) : (
          <nav aria-label={t("settings.menu.label")} className="settings-menu">
            {GROUPS.map((g) => {
              const ids = shownPanes(g.ids, who);
              if (ids.length === 0) return null;
              return (
                <div key={g.key} className="settings-group" data-group={g.key}>
                  {ids.map((id) => (
                    <button key={id} type="button" className="settings-item" aria-current={id === pane ? "page" : undefined}
                      data-pane={id} onClick={() => nav.setPane(id)}>
                      {t(paneTitleKey(id))}
                    </button>
                  ))}
                </div>
              );
            })}
          </nav>
        )}
      </div>
      <div className="settings-main" ref={area}>
        <p className="pane-title" data-testid="pane-title">{t(paneTitleKey(pane))}</p>
        {GROUPS.flatMap((g) => shownPanes(g.ids, who)).map((id) => (
          <div key={id} className="settings-page" data-pane={id} hidden={id !== pane}>{pages[id]}</div>
        ))}
      </div>
    </div>
  );
}
