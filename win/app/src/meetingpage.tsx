// PB-400 (the Mac's UpcomingCallPage): the page of a call before it starts. Back at the top left, the call's title,
// then Preparation (the whole Meeting Sheet: the setup, the run, the sheet, its readiness, brief, versions and export),
// Tasks (On you, the commitments register) and Earlier calls (the calls with the same title). Home keeps only the
// entry to it, so the sheet never opens in the middle of Home.
import { useEffect, useRef, useState } from "react";
import type { Ctx } from "./ctx";
import { PrepareForm } from "./prepare";
import { OnYouCard } from "./onyou";
import { earlierCalls } from "./prep";
import { usePrepDraft } from "./prepdraft";

type Tab = "prep" | "tasks" | "earlier";
const TABS: Tab[] = ["prep", "tasks", "earlier"];

export function MeetingPage({ c, back, openCall }: { c: Ctx; back: () => void; openCall: (id: string) => void }) {
  const { t } = c;
  const [tab, setTab] = useState<Tab>("prep");
  const h = useRef<HTMLHeadingElement>(null);
  useEffect(() => h.current?.focus(), []);
  const earlier = earlierCalls(c.recent, c.title);
  const name = (x: Tab) => t(x === "prep" ? "prepWin.tab" : x === "tasks" ? "page.tab.tasks" : "page.tab.earlier");
  // PB-402: Expert preparation takes the whole window (the page's wide width); Quick keeps the page's own width
  const expert = usePrepDraft().mode === "expert";
  return (
    <main className={"screen callpage" + (expert ? " wide" : "")} aria-labelledby="h" data-testid="meeting-page">
      <div className="pagebar"><button type="button" className="back" onClick={back}>{t("notes.back")}</button></div>
      <header className="callhead">
        <h1 ref={h} tabIndex={-1} id="h">{c.title.trim() || t("prep.title")}</h1>
      </header>
      <div role="tablist" aria-label={t("prep.title")} className="row tabs">
        {TABS.map((x) => (
          <button key={x} type="button" role="tab" id={`mtab-${x}`} aria-selected={tab === x} aria-controls="mtabpanel"
            className={tab === x ? "primary" : ""} onClick={() => setTab(x)}>
            {name(x)}{x === "earlier" && earlier.length ? ` (${earlier.length})` : ""}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="mtabpanel" aria-labelledby={`mtab-${tab}`}>
        {/* the preparation stays mounted on another tab: what was typed and a running preparation are kept */}
        <div hidden={tab !== "prep"}><PrepareForm c={c} /></div>
        {tab === "tasks" && <OnYouCard t={t} report={c.report} open={(call) => { if (c.recent.some((r) => r.id === call)) openCall(call); }} />}
        {tab === "earlier" && (
          <section className="card" data-testid="earlier-calls">
            {earlier.length === 0 ? <p className="muted">{t("page.earlier.none")}</p> : (
              <>
                <p className="muted">{t("prepWin.earlierLead")}</p>
                <ul className="plain">
                  {earlier.map((r) => (
                    <li key={r.id}>
                      <button type="button" className="callrow" aria-label={t("home.recent.open", { title: r.title })} onClick={() => openCall(r.id)}>
                        <span className="muted">{r.date}{r.time ? ` ${r.time}` : ""}</span> {r.title}
                        {r.hasNotes && <span className="tag"> {t("home.tag.notesReady")}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
