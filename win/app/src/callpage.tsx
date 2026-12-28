// The call page (slice 3, W10; the Mac's CallPage.swift): Summary (the local numbers and the notes), Transcript, Tips
// shown, Follow-up (an email draft to edit, copy or open in the mail app), and Open folder. The shell reads the files
// through the core by the call's id; the page never sends a path.
import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { copyText, filterLines, followupOf, pageOf, type Followup, type Page } from "./history";
import { CallRecording, CallSales } from "./modesview";
import { CallDrive } from "./Drive";
import { CallMeet } from "./GoogleMeet";
import { CallHubSpot } from "./HubSpot";
import { optional } from "./optional";
import { noAi } from "./account";
import { NotesBody } from "./notes";
import { ProblemText } from "./screens";
import { lengthText, summaryText } from "./texts";
import { DeletePanel, ExportPanel, MakeNotes, ReviseBox, RewriteBar } from "./w15callpage";
import { MovePanel } from "./callmove";
import { usePulled } from "./pulled";
import { ServerSyncRow, type OnServer } from "./callsync";
import { OwnSharing } from "./callshare";
import { CallPhonePrep } from "./phoneprep";
import { ContinueButton } from "./continue";
import { CallListsPanel } from "./calllists";
import { SeriesPanel } from "./series";
import { CallAnalysis } from "./callanalysis";
import { dayLabel, OrgStateUpdateLine } from "./orgctx";
import { SpeakerLines, SpeakersBlock, useSpeakers } from "./speakers";
import { markSwitch } from "./stallwatch";
import { allow } from "./gate";

type Tab = "summary" | "transcript" | "tips" | "followup";
const TABS: Tab[] = ["summary", "transcript", "tips", "followup"];

function Transcript({ c, page, id }: { c: Ctx; page: Page; id: string }) {
  const { t } = c;
  const [q, setQ] = useState("");
  const sp = useSpeakers(id, c.report);
  // W15 (A14): with the call's speakers file the lines carry its names and Said by...; otherwise the page's lines
  const edit = sp.view?.editable ? sp.view : null;
  const shown = filterLines(page.lines, q);
  const keep = new Set(filterLines(edit?.lines ?? [], q));
  if (!page.lines.length) return <p className="muted">{t("callpage.transcript.empty")}</p>;
  return (
    <div>
      {edit && <SpeakersBlock t={t} view={edit} busy={sp.busy} err={sp.err} change={sp.change} />}
      <input type="search" aria-label={t("callpage.transcript.filter")} placeholder={t("callpage.transcript.filter")} value={q} onChange={(e) => setQ(e.target.value)} />
      {q.trim() && <p className="muted" aria-live="polite">{t("callpage.transcript.found", { n: edit ? keep.size : shown.length, total: edit ? edit.lines.length : page.lines.length })}</p>}
      {edit ? <SpeakerLines t={t} view={edit} busy={sp.busy} change={sp.change} shown={(l) => keep.has(l)} /> : (
        <ol className="lines" data-testid="transcript">
          {shown.map((l, i) => (
            <li key={`${l.t}-${i}`}><span className="muted">{l.t}</span> <b>{l.who}</b>: {l.text}</li>
          ))}
        </ol>
      )}
      {page.cut && <p className="note">{t("callpage.transcript.cut")}</p>}
    </div>
  );
}

function Tips({ c, page }: { c: Ctx; page: Page }) {
  const { t } = c;
  if (!page.tips.length) return <p className="muted">{t("callpage.tips.empty")}</p>;
  return (
    <ol className="lines" data-testid="tips">
      {page.tips.map((x, i) => (
        <li key={i}>
          <span className="muted">{x.t}</span> <b>{x.gist}</b>
          {x.detail && <div>{x.detail}</div>}
          {x.phrase && <div className="muted">{t("callpage.tips.say", { phrase: x.phrase })}</div>}
        </li>
      ))}
    </ol>
  );
}

function FollowupTab({ c, id }: { c: Ctx; id: string }) {
  const { t } = c;
  const [draft, setDraft] = useState<Followup | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  // W15 (C5): the draft as the AI last wrote it (the PM's hand edits are the lines changed since) and how many of
  // the PM's recurring corrections the draft used
  const [written, setWritten] = useState<Followup | null>(null);
  const [lessons, setLessons] = useState(0);
  const wrote = (d: Followup) => { setDraft(d); setWritten(d); };
  const make = () => {
    allow("followup").then((ok) => ok && makeNow(), () => makeNow());
  };
  const makeNow = () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    const was = draft && written ? { draft: { subject: draft.subject, body: draft.body }, written } : {};
    invoke<unknown>("pn_call_followup", { id, ...was }).then(
      (v) => {
        const d = followupOf(v);
        if (d) { wrote(d); setLessons(Number((v as { lessons?: number })?.lessons) || 0); } else setErr("");
      },
      (e) => setErr(e == null ? "" : String(e)),
    ).finally(() => setBusy(false));
  };
  // W15 (C5): Copy and Open in mail log the hand edits (the Mac's logHandEdits); asks no AI
  const logEdits = () => {
    if (!draft || !written || (draft.subject === written.subject && draft.body === written.body)) return;
    invoke("pn_call_followup", { id, op: "edits", draft: { subject: draft.subject, body: draft.body }, written }).then(() => setWritten(draft), () => {});
  };
  const text = draft ? `${draft.subject}\n\n${draft.body}` : "";
  const copy = () => (logEdits(), copyText(text)).then(() => setMsg(t("callpage.followup.copied")), (e) => c.report("problem.copy", e));
  const mail = () => {
    if (!draft) return;
    logEdits();
    // The body goes on the clipboard first: a long one does not fit in the mail link.
    copyText(draft.body).catch(() => {}).finally(() => {
      invoke<boolean>("pn_open_mail", { subject: draft.subject, body: draft.body }).then(
        (withBody) => setMsg(withBody ? t("callpage.followup.mailOpened") : t("callpage.followup.mailPaste")),
        (e) => c.report("problem.mail", e),
      );
    });
  };
  if (noAi(c) && !draft) return <p className="muted">{t("callpage.followup.noKey")}</p>;
  return (
    <div>
      <p className="muted">{t("callpage.followup.body")}</p>
      {!draft && <button className="primary" disabled={busy} onClick={make}>{busy ? t("callpage.followup.making") : t("callpage.followup.make")}</button>}
      {err !== null && <ProblemText t={t} what="problem.followup" detail={err} testId="followup-error" />}
      {draft && (
        <div data-testid="followup">
          <label className="field">{t("callpage.followup.subject")}
            <input value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} />
          </label>
          <label className="field">{t("callpage.followup.text")}
            <textarea rows={12} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
          </label>
          <div className="row">
            <button onClick={copy}>{t("callpage.followup.copy")}</button>
            <button onClick={mail}>{t("callpage.followup.mail")}</button>
            <button disabled={busy} onClick={make}>{busy ? t("callpage.followup.making") : t("callpage.followup.again")}</button>
          </div>
          {lessons > 0 && <p className="muted" data-testid="followup-lessons">{t("followup.uses", { n: lessons })}</p>}
          <ReviseBox c={c} id={id} draft={draft} written={written} done={wrote} />
        </div>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </div>
  );
}

type PageProps = { c: Ctx; id: string; back: () => void; tab?: Tab; openOther?: (id: string) => void; openSeries?: (id: string) => void };

/** G8 (M2): a call kept on the Pacenote server alone (its files left this PC after a verified upload) brings its text
 * back from the server first (`pn_m2_open`, the Mac's RemoteOpen.openOwn); offline the page says the server cannot be
 * reached and opens nothing. Every other call opens at once. */
export function CallPage(props: PageProps) {
  const { c, id, back } = props;
  const { t } = c;
  const row = c.recent.find((r) => r.id === id);
  const far = row?.onServer === true;
  const [state, setState] = useState<"wait" | "ok" | "down" | "error">(far ? "wait" : "ok");
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!far) {
      setState("ok");
      return;
    }
    let live = true;
    setState("wait");
    invoke<{ ok: boolean; down: boolean; error?: string | null }>("pn_m2_open", { id }).then(
      (r) => { if (live) { if (r.ok) setState("ok"); else if (r.down) setState("down"); else { setErr(String(r.error ?? "")); setState("error"); } } },
      (e) => { if (live) { setErr(e == null ? "" : String(e)); setState("error"); } },
    );
    return () => { live = false; };
  }, [id, far]);
  if (state === "ok") return <CallPageBody {...props} />;
  return (
    <main className="screen" aria-labelledby="h">
      <h1 tabIndex={-1} id="h">{row?.title || t("notes.title")}</h1>
      {state === "wait" && <p className="muted" aria-live="polite" data-testid="m2-opening">{t("transcript.fromServer")}</p>}
      {state === "down" && <p className="muted" role="status" data-testid="m2-down">{t("storage.serverDown")}</p>}
      {state === "error" && <ProblemText t={t} what="problem.callPage" detail={err} testId="callpage-error" />}
      <div className="row actions"><button onClick={back}>{t("notes.back")}</button></div>
    </main>
  );
}

function CallPageBody({ c, id, back, tab: first, openOther, openSeries }: PageProps) {
  const { t } = c;
  // G8 (M2): a call opened from the server is read only here: an edit would stay in a copy that is never uploaded
  const readOnly = c.recent.find((r) => r.id === id)?.onServer === true;
  const row = c.recent.find((r) => r.id === id);
  const [tab, setTab] = useState<Tab>(first ?? "summary");
  const [page, setPage] = useState<Page | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "unavailable" | "error">("loading");
  const [err, setErr] = useState<string | null>(null);
  const [made, setMade] = useState(false); // owed notes: Make meeting notes wrote them on this page
  const [server, setServer] = useState<OnServer>(null);
  const [panel, setPanel] = useState<"export" | "delete" | "move" | null>(null);
  const h = useRef<HTMLHeadingElement>(null);
  const [pulls, setPulls] = useState(0);      // C10: this call changed on the phone: its lists and notes are read again
  usePulled(() => {
    optional<unknown>("pn_call_page", { id }).then((r) => {
      if (r.available) setPage(pageOf(r.value));
      setPulls((n) => n + 1);
    }, () => {});
  }, id);
  useEffect(() => h.current?.focus(), []);
  useEffect(() => {
    const opened = performance.now();      // H14 (PB-164): the switch from the click until the page's data shows
    optional<unknown>("pn_call_page", { id }).then(
      (r) => {
        if (r.available) {
          setPage(pageOf(r.value));
          setState("ok");
          requestAnimationFrame(() => markSwitch(performance.now() - opened));
        } else setState("unavailable");
      },
      (e) => { setErr(e == null ? "" : String(e)); setState("error"); },
    );
  }, [id]);
  const title = row?.title || page?.title || t("notes.title");
  const needsPage = (x: Tab) => x === "transcript" || x === "tips";
  return (
    <main className="screen" aria-labelledby="h">
      <h1 ref={h} tabIndex={-1} id="h">{title}</h1>
      <ContinueButton c={c} id={id} />
      {row && <p className="muted">{row.date}{row.time ? ` ${row.time}` : ""}{row.minutes !== null ? `, ${lengthText(t, row.minutes)}` : ""}</p>}
      <div role="tablist" aria-label={t("callpage.tabs")} className="row tabs">
        {TABS.map((x) => (
          <button key={x} role="tab" id={`tab-${x}`} aria-selected={tab === x} aria-controls="tabpanel" className={tab === x ? "primary" : ""} onClick={() => setTab(x)}>
            {t(`callpage.tab.${x}`)}{x === "tips" && page ? ` (${page.tips.length})` : ""}
          </button>
        ))}
      </div>
      {readOnly && <p className="note" role="note" data-testid="m2-readonly">{t("callpageWin.m2ReadOnly")}</p>}
      {!readOnly && (tab === "summary" || tab === "transcript") && <RewriteBar c={c} id={id} />}
      <section className="card" role="tabpanel" id="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === "summary" && (
          <>
            {page?.quality && <p data-testid="quality"><b>{summaryText(t, page.quality)}</b></p>}
            <CallRecording t={t} id={id} report={c.report} />
            <CallDrive c={c} id={id} />
            {!readOnly && <CallMeet c={c} id={id} title={row?.title || page?.title} />}
            {!readOnly && <CallHubSpot c={c} id={id} />}
            {!readOnly && <CallSales t={t} id={id} report={c.report} />}
            {page && <CallListsPanel key={`lists${pulls}`} t={t} id={id} lists={page.lists} report={c.report} readOnly={readOnly} />}
            {!readOnly && page && <OrgStateUpdateLine t={t} where={{}} day={dayLabel(page.start, c.lang)}
              decisions={page.lists.decisions.map((x) => x.text)} risks={page.lists.risks.map((x) => x.text)} />}
            <SeriesPanel t={t} id={id} open={(x) => openOther?.(x)} report={c.report} openPage={openSeries ? () => openSeries(id) : undefined} />
            {!readOnly && <CallAnalysis t={t} id={id} report={c.report} />}
            {!readOnly && <ServerSyncRow t={t} lang={c.lang} id={id} report={c.report}
              onServer={(s) => setServer((o) => (o?.id === s?.id && o?.org === s?.org ? o : s))} />}
            {server && <CallPhonePrep t={t} serverId={server.id} title={title} start={page?.start} report={c.report} />}
            {row && !row.hasNotes && !made ? (readOnly ? <p className="muted">{t("notes.empty")}</p> : <MakeNotes c={c} id={id} made={() => setMade(true)} />)
              : <NotesBody key={`notes${pulls}${made ? "m" : ""}`} c={c} id={id} />}
            {server && <OwnSharing key={server.id} t={t} lang={c.lang} org={server.org} id={server.id} />}
          </>
        )}
        {needsPage(tab) && state === "loading" && <p className="muted" aria-live="polite">{t("callpage.loading")}</p>}
        {needsPage(tab) && state === "unavailable" && <p className="muted">{t("app.unavailable")}</p>}
        {needsPage(tab) && state === "error" && <ProblemText t={t} what="problem.callPage" detail={err} testId="callpage-error" />}
        {tab === "transcript" && page && <Transcript c={c} page={page} id={id} />}
        {tab === "tips" && page && <Tips c={c} page={page} />}
        {tab === "followup" && <FollowupTab c={c} id={id} />}
      </section>
      <div className="row actions">
        <button onClick={() => c.openCall("folder", id)}>{t("after.folder")}</button>
        <button onClick={() => setPanel("export")}>{t("w15.export.open")}</button>
        {!readOnly && <button onClick={() => setPanel("move")}>{t("reassign.menu")}</button>}
        {!readOnly && <button className="ghost" onClick={() => setPanel("delete")}>{t("w15.delete.open")}</button>}
        <button onClick={back}>{t("notes.back")}</button>
      </div>
      {panel === "export" && <ExportPanel c={c} id={id} close={() => setPanel(null)} />}
      {panel === "move" && <MovePanel c={c} id={id} title={title} close={() => setPanel(null)} moved={() => { c.reload(); back(); }} />}
      {panel === "delete" && <DeletePanel c={c} id={id} close={() => setPanel(null)} deleted={() => { c.reload(); back(); }} />}
    </main>
  );
}
