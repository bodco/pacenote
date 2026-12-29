// The window's screens (PB-295): the first-run guide, Home, Settings, the call, and the end of it (notes: notes.tsx).
import { useEffect, useRef, useState, type ReactNode } from "react";
import { StorageDefaults, StorageFirstRun } from "./storageprefs";
import { TeamSettings } from "./teamsettings";
import { invoke } from "@tauri-apps/api/core";
import { LANGS, type Lang, type T } from "./i18n";
import { LanguagePicker } from "./calllangview";
import type { Ctx, SettingsNav } from "./ctx";
import { elapsed } from "./call";
import { lagsBehind } from "./choice";
import { engineInfo, markDone, micResult, saveStep, STEPS, type EngineInfo, type Mic } from "./flow";
import { AccountCard, AccountNote, ReadyBanner } from "./accountview";
import { AppsCard } from "./apps";
import { AgentCard, GeneralCard, LoadModeCard, NamesCard, PrivacyCard, SettingsNotice, SpendCard, TipsCard, useSettings } from "./w15settings";
import { SettingsShell } from "./settingsshell";
import { Columns, StepList } from "./daybook";
import { DEFAULT_PANE, type PaneId } from "./settingspanes";
import { DictionaryCard } from "./dictionary";
import { LocalAiCard } from "./localai";
import { MemoryCard } from "./memory";
import { ViewsCard } from "./team";
import { HomeTeam, TeamCalendarLine, WhoseCalls, useTeamHome } from "./teamcal";
import { AiCard } from "./aiview";
import { AnswerCards, RecLine, RecordingSettings, StartOptions } from "./modesview";
import { LaunchPanel } from "./launch";
import { FirstCheck, HelpCard } from "./w15help";
import { WhatsNewCard } from "./whatsnew";
import { DataFolderCard } from "./datafolder";
import { noAi } from "./account";
import { stepLine, todoItem } from "./setup";
import { Markdown } from "./markdown";
import { NotesBody } from "./notes";
import { optional } from "./optional";
import { PrepareEntry } from "./prepare";
import { openPrepDraft, resetPrepDraft, usePrepDraft } from "./prepdraft";
import { LivePrep } from "./liveprep";
import { ProjectBar, ProjectsSettings } from "./projects";
import { eventOf } from "./UpNext";
import { DayBoard, startEvent, type Actions } from "./dayhome";
import type { UpEvent } from "./calendar";
import { GoogleCalendar } from "./GoogleCalendar";
import { OutlookCalendar } from "./Outlook";
import { NotionAfterCall, NotionCard } from "./Notion";
import { DriveCard } from "./Drive";
import { HubSpotCard } from "./HubSpot";
import { audioText, callIdOf, choiceText, lagText, lengthText, linesText, progressPercent, progressText, stateText, summaryText } from "./texts";
import { ShortcutsCard } from "./ShortcutsCard";
import { ContinueButton } from "./continue";
import { TranscribeCard } from "./transcribe";
import { PlaybookCard } from "./orgctx";

/** The screen's heading takes the focus when the screen (or the step) changes, so a screen reader starts there. */
export function Title({ children, id }: { children: ReactNode; id?: string }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return <h1 ref={ref} tabIndex={-1} id={id}>{children}</h1>;
}

/** A problem in plain words of the window's language; the raw text (a shell or core error, English) only under Details. */
export function ProblemText({ t, what, detail, testId }: { t: T; what: string; detail: string | string[] | null; testId?: string }) {
  const lines = (detail == null ? [] : Array.isArray(detail) ? detail : [detail]).map((l) => l.trim()).filter(Boolean);
  return (
    <div className="problem" data-testid={testId}>
      <p className="bad">{t(what)}</p>
      {lines.length > 0 && (
        <details>
          <summary>{t("app.details")}</summary>
          {lines.map((l, i) => <pre key={i}>{l}</pre>)}
        </details>
      )}
    </div>
  );
}

function Progress({ label, percent, text }: { label: string; percent: number; text: string }) {
  return (
    <div>
      <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className="bar">
        <span style={{ width: `${percent}%` }} />
      </div>
      <p className="muted" aria-live="polite">{text}</p>
    </div>
  );
}

function KeyForm({ c, onSaved }: { c: Ctx; onSaved?: () => void }) {
  const { t } = c;
  const [draft, setDraft] = useState("");
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        c.saveKey(draft).then(() => { setDraft(""); onSaved?.(); }, () => {});
      }}
    >
      <input type="password" aria-label={t("settings.key.label")} placeholder="sk-ant-..." value={draft} autoComplete="off"
        onChange={(e) => setDraft(e.target.value)} />
      <button type="submit" className="primary" disabled={!draft.trim()}>{t("common.save")}</button>
    </form>
  );
}

/** A todo item of the install in the window's language; an item this page does not know is shown as it came. */
function plainItem(t: T, item: string): string {
  const p = todoItem(item);
  return p ? t(p.key, p.args) : item;
}

/** The step the install is on in plain words; "Working..." until a known step line arrives. */
function plainStep(t: T, line: string | null): string {
  const p = line ? stepLine(line) : null;
  return t(p ? p.key : "setup.step.working", p?.args);
}

/** PB-452 (QA 27.12, 2): pip's own lines, with their long paths, are for Details only. */
function SetupDetails({ t, lines }: { t: T; lines?: string[] }) {
  if (!lines?.length) return null;
  return (
    <details data-testid="setup-details">
      <summary>{t("app.details")}</summary>
      {lines.map((l, i) => <pre key={i}>{l}</pre>)}
    </details>
  );
}

/** The speech engine's install: the first-run step, Settings and (PB-445) the sign-in screen of a first run. */
export function EngineInstall({ c }: { c: Pick<Ctx, "t" | "ov" | "install" | "installEngine"> }) {
  const { t, ov, install } = c;
  return (
    <div>
      {ov?.setup && <p>{ov.setup.ready ? t("firstrun.engine.ready") : t("firstrun.engine.todo", { items: ov.setup.todo.map((i) => plainItem(t, i)).join(", ") })}</p>}
      {ov && !ov.core && ov.setup?.ready !== false && ov.coreError && <ProblemText t={t} what="problem.core" detail={ov.coreError} testId="problem-core" />}
      {!ov?.setup && <p>{t("firstrun.engine.none")}</p>}
      {ov?.setup && !ov.setup.ready && (
        <button className="primary" disabled={install.running} onClick={c.installEngine}>
          {install.running ? t("firstrun.engine.installing") : t("firstrun.engine.install")}
        </button>
      )}
      {ov?.setup?.ready && !!ov.setup.extras?.length && (
        <p className="muted" data-testid="setup-extras">
          {t("voices.extra", { items: ov.setup.extras.join(", ") })}{" "}
          <button disabled={install.running} onClick={c.installEngine}>{t("voices.install")}</button>
        </p>
      )}
      {install.running && (
        <p aria-live="polite" data-testid="setup-step">{plainStep(t, install.step)}</p>
      )}
      {install.running && install.progress && (
        <Progress label={t("firstrun.engine.title")} percent={progressPercent(install.progress)} text={progressText(t, install.progress)} />
      )}
      <SetupDetails t={t} lines={install.lines} />
    </div>
  );
}

function SpeedTest({ c }: { c: Ctx }) {
  const { t, bench, choice } = c;
  const canRun = !!c.ov?.core && !bench.busy && !c.install.running && c.ov?.setup?.ready !== false;
  // PB-452 (QA 27.12, 3): the measuring takes minutes (the model is downloaded first); the page says it is alive
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    if (!bench.busy) return;
    setSecs(0);
    const id = window.setInterval(() => setSecs((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [bench.busy]);
  return (
    <div>
      <button className="primary" disabled={!canRun} onClick={c.measure}>
        {bench.busy ? t("firstrun.speed.running") : t("firstrun.speed.run")}
      </button>
      {bench.busy && (
        <div data-testid="speed-progress">
          <div role="progressbar" aria-label={t("firstrun.speed.title")} aria-valuetext={t("firstrun.speed.elapsed", { s: secs })} className="bar indeterminate"><span /></div>
          <p className="muted" aria-live="off">{t("firstrun.speed.elapsed", { s: secs })}</p>
          {bench.lines.length > 0 && <p className="muted" data-testid="speed-tested">{t("firstrun.speed.tested", { n: bench.lines.filter((l) => l.startsWith("Speech model ")).length })}</p>}
        </div>
      )}
      <div aria-live="polite">
        {choice && <p data-testid="choice">{choiceText(t, choice)}</p>}
        {!bench.busy && bench.lines.length > 0 && (
          <p>{lagsBehind(bench.lines) ? t("firstrun.speed.lag") : t("firstrun.speed.fine")}</p>
        )}
      </div>
    </div>
  );
}

export function FirstRun({ c, step, setStep, finish }: { c: Ctx; step: number; setStep: (n: number) => void; finish: () => void }) {
  const { t } = c;
  const name = STEPS[step] ?? "welcome";
  const [mic, setMic] = useState<{ available: false } | { available: true; mic: Mic } | null>(null);
  const [micBusy, setMicBusy] = useState(false);
  const [priv, setPriv] = useState<boolean | null>(null);
  const go = (n: number) => {
    const next = Math.max(0, Math.min(STEPS.length - 1, n));
    saveStep(next);
    setStep(next);
  };
  const engineBlocks = name === "engine" && (c.install.running || (c.ov?.setup != null && !c.ov.setup.ready));

  const checkMic = () => {
    setMicBusy(true);
    optional<unknown>("pn_mic_check").then(
      (r) => setMic(r.available ? { available: true, mic: micResult(r.value) } : { available: false }),
      (e) => { c.report("problem.mic", e); },
    ).finally(() => setMicBusy(false));
  };
  // W15 (H6, PB-207): the microphone's Windows privacy state, live while the step is open (the Mac's PermissionsStep)
  const [micAccess, setMicAccess] = useState<string | null>(null);
  useEffect(() => {
    if (name !== "mic") return;
    let on = true;
    const read = () => optional<{ mic?: string }>("pn_diagnostics", { op: "mic" }).then((r) => { if (on && r.available) setMicAccess(r.value?.mic ?? null); }, () => {});
    read();
    // W15 (H14a): not while the window is hidden, slower on battery
    const id = window.setInterval(() => { if (!document.hidden) read(); }, 3000);
    return () => { on = false; window.clearInterval(id); };
  }, [name]);
  // PB-452 (QA 27.12, 5): the ChatGPT account (Codex) signs in from here, through the same command as Settings > AI
  const [chatNote, setChatNote] = useState<string | null>(null);
  const signinChatgpt = () => {
    optional("pn_ai_signin", { kind: "codex" }).then(
      (r) => setChatNote(r.available ? t("winai.account.signinHelp") : t("app.unavailable")),
      () => setChatNote(t("app.unavailable")),
    );
  };
  const openPrivacy = () => {
    optional("pn_open_privacy_settings").then((r) => setPriv(r.available), (e) => c.report("problem.privacy", e));
  };

  const card = (
    <section className="card firstrun-card" aria-labelledby="h">
      <p className="muted" aria-live="polite">{t("firstrun.step", { n: step + 1, total: STEPS.length })}</p>
      {name === "welcome" && (
        <section key="welcome">
          <Title id="h">{t("firstrun.welcome.title")}</Title>
          <p>{t("firstrun.welcome.body")}</p>
          <p className="note">{t("firstrun.welcome.privacy")}</p>
          <FirstCheck t={t} />
        </section>
      )}
      {name === "engine" && (
        <section key="engine">
          <Title id="h">{t("firstrun.engine.title")}</Title>
          <p>{t("firstrun.engine.body")}</p>
          <EngineInstall c={c} />
        </section>
      )}
      {name === "speed" && (
        <section key="speed">
          <Title id="h">{t("firstrun.speed.title")}</Title>
          <p>{t("firstrun.speed.body")}</p>
          <p className="muted">{t("firstrun.speed.download")}</p>
          <SpeedTest c={c} />
        </section>
      )}
      {name === "mic" && (
        <section key="mic">
          <Title id="h">{t("firstrun.mic.title")}</Title>
          <p>{t("firstrun.mic.body")}</p>
          {(micAccess === "allowed" || micAccess === "denied") && (
            <p className={micAccess === "denied" ? "bad" : ""} data-testid="mic-access" aria-live="polite">{t(`w15.firstrun.mic.${micAccess}`)}</p>
          )}
          <div className="row">
            <button className="primary" disabled={micBusy} onClick={checkMic}>{t("firstrun.mic.check")}</button>
            <button onClick={openPrivacy}>{t("firstrun.mic.privacy")}</button>
          </div>
          <div aria-live="polite">
            {mic && !mic.available && <p className="muted" data-testid="mic-unavailable">{t("app.unavailable")}</p>}
            {mic?.available && mic.mic.ok && <p data-testid="mic-result">{t("firstrun.mic.ok")}</p>}
            {mic?.available && !mic.mic.ok && (
              <>
                <ProblemText t={t} what="firstrun.mic.fail" detail={mic.mic.detail ?? null} testId="mic-result" />
                {/* PB-452 (QA 27.12, 4): the advice is in the window's language and in sight, not only under Details */}
                <p data-testid="mic-tip">{t("firstrun.mic.tip")}</p>
              </>
            )}
            {priv === false && <p className="muted">{t("app.unavailable")}</p>}
          </div>
        </section>
      )}
      {name === "key" && (
        <section key="key">
          <Title id="h">{t("firstrun.key.title")}</Title>
          <p>{t("firstrun.key.body")}</p>
          {/* PB-452 (QA 27.12, 5; as Home says): Claude Code, a ChatGPT account (Codex) and a key are the three ways */}
          {c.aiReady === true && c.hasKey !== true && <p data-testid="key-claude-code">{t("firstrun.key.claudeCode")}</p>}
          <p className="row" data-testid="key-chatgpt">
            <span className="muted">{t("firstrun.key.chatgpt")}</span>
            <button type="button" onClick={signinChatgpt}>{t("firstrun.key.chatgptSignin")}</button>
          </p>
          {chatNote && <p className="note" aria-live="polite" data-testid="key-chatgpt-note">{chatNote}</p>}
          <h2 className="subhead">{t("firstrun.key.keyHead")}</h2>
          {/* PB-209: the key field is always there, a saved key can be replaced */}
          {c.hasKey && <p>{t("settings.key.saved")}</p>}
          <KeyForm c={c} onSaved={() => go(step + 1)} />
        </section>
      )}
      {name === "ready" && (
        <section key="ready">
          <Title id="h">{t("firstrun.ready.title")}</Title>
          <p>{t("firstrun.ready.body")}</p>
        </section>
      )}
      <div className="row actions">
        {step > 0 && <button onClick={() => go(step - 1)}>{t("app.back")}</button>}
        {name !== "ready" && name !== "welcome" && name !== "engine" && <button onClick={() => go(step + 1)}>{t("app.skip")}</button>}
        {name === "ready" ? (
          <button className="primary" onClick={() => { markDone(); finish(); }}>{t("firstrun.ready.finish")}</button>
        ) : (
          <button className="primary" disabled={engineBlocks} onClick={() => go(step + 1)}>{t("app.next")}</button>
        )}
      </div>
    </section>
  );
  // PB-452: the first start stands in the Daybook frame: the page on its ground, the steps in the side column
  return (
    <main className="screen firstrun">
      <Columns main={card} side={<StepList title={t("firstrun.side.title")} names={STEPS.map((n) => t(`firstrun.${n}.title`))} at={step} />} />
    </main>
  );
}

/** D9: Start tips on the offer. A calendar call starts with its event (the meeting's lock, its end for the time
 *  coach), not opened again: it is already on (AutoStart.accept, openMeeting false). */
export function startOffer(c: Ctx, t: Ctx["t"]) {
  const e = c.meetingEvent;
  if (!e) { c.startCall(t("home.offer.callTitle", { app: c.meetingOffer ?? "" })); return; }
  optional("pn_upnext_started", { key: e.key }).catch(() => {});
  c.startCall(undefined, e.title || t("upnext.untitled"), eventOf(e));
}

/** PB-403: what Home opens in place of the day's call: the Start call form, Plan a call (the same form, PB-402) or
 *  Transcribe a recording. New in the side menu and the buttons of the day open them. */
export type HomeForm = "call" | "plan" | "transcribe" | null;
/** The calendar event a Prepare came from: the form's Start keeps it (meeting link, series) while the title is its own. */
export type PlanEvent = { ev: UpEvent; title: string } | null;

/** PB-403 (parity E9, M02): Home is the Mac's Day screen. The next call on top (name, time, the state of its
 *  preparation, one main action), the week and the open day as a time line in project colours, the recent calls. A
 *  call by hand, Plan a call and Transcribe a recording are forms opened by one button (or New in the side menu);
 *  tasks are in Tasks, the numbers in Statistics (from Calls), the search in the header. */
export function Home({ c, openNotes, goSettings, goCalls, form, setForm, openSheet }: {
  c: Ctx; openNotes: (id: string) => void; goSettings: (target?: string) => void; goCalls?: () => void; form: HomeForm; setForm: (f: HomeForm) => void;
  openSheet?: () => void;
}) {
  const { t } = c;
  const needsEngine = c.ov?.setup != null && !c.ov.setup.ready;
  const team = useTeamHome();
  const ready = !!c.ov?.core && !needsEngine && !c.install.running && !c.bench.busy;
  // the calendar event a Prepare came from: the form's Start keeps it (meeting link, series) while the title is its own.
  // PB-402: the event lives with the form's draft (prepdraft.ts, outside the screens), so PB-400's call page (it unmounts
  // Home, Back returns here) and a call that did not start give the form back as it was
  const planEvent = usePrepDraft().event;
  const shut = () => { c.setTitle(""); resetPrepDraft(); setForm(null); };
  const actions: Actions = {
    canStart: ready, openNotes, goSettings: () => goSettings("integrations.google"),
    prepare: (title: string, ev?: UpEvent) => { c.setTitle(title); openPrepDraft(ev ? { ev, title } : null); setForm("plan"); },
    newCall: () => { openPrepDraft(null); setForm("call"); }, planCall: () => { openPrepDraft(null); setForm("plan"); }, transcribe: () => setForm("transcribe"),
  };
  return (
    <main className="screen wide" aria-labelledby="h">
      <Title id="h">{t("home.title")}</Title>
      <DayBoard c={c} a={actions}
        top={c.meetingOffer ? <MeetingOffer c={c} needsEngine={needsEngine} /> : null}
        instead={form ? <HomeFormCard c={c} form={form} ev={planEvent} close={shut} openNotes={openNotes} openSheet={openSheet} /> : undefined}
        main={<>
          {!form && (
            <div className="row">
              <button type="button" data-testid="start-form" onClick={() => { c.setTitle(""); openPrepDraft(null); setForm("call"); }}>{t("home.startCallNow")}</button>
            </div>
          )}
          <HomeNotes c={c} needsEngine={needsEngine} goSettings={goSettings} />
          <section aria-labelledby="h-recent">
            <h2 id="h-recent">{t("home.recentCalls")}</h2>
            {team.lead && <WhoseCalls t={t} value={team.filter} set={team.setFilter} />}
            {team.showsMine && <CallList c={c} openNotes={openNotes} limit={5} />}
            <HomeTeam t={t} lang={c.lang} team={team} />
            {goCalls && c.recent.length > 5 && <p><button className="link" onClick={goCalls}>{t("home.allPast")}</button></p>}
          </section>
        </>}
        side={<>
          <WhatsNewCard t={t} lang={c.lang} />
          {c.ov?.core && <StorageFirstRun t={c.t} />}
          <TeamCalendarLine t={t} goSettings={() => goSettings("integrations.google")} />
        </>}
      />
      <LaunchPanel t={t} />
    </main>
  );
}

/** D9: the meeting offer, above the day's call: a call that begins now is the next call. */
function MeetingOffer({ c, needsEngine }: { c: Ctx; needsEngine: boolean }) {
  const { t } = c;
  return (
    <section className="card offer" role="status" aria-labelledby="h-offer" data-testid="meeting-offer">
      <h2 id="h-offer">{c.meetingEvent ? t("auto.title", { title: c.meetingEvent.title || t("upnext.untitled") }) : t("home.offer.title", { app: c.meetingOffer ?? "" })}</h2>
      <p>{t("home.offer.body")}</p>
      <div className="row">
        <button className="primary" disabled={!c.ov?.core || needsEngine || c.install.running || c.bench.busy} onClick={() => startOffer(c, t)}>{t("home.offer.start")}</button>
        <button onClick={c.dismissOffer}>{t("home.offer.later")}</button>
      </div>
    </section>
  );
}

/** Am I ready: the engine, the core, the AI way, the account, Continue call. Home shows them with the form closed too. */
function HomeNotes({ c, needsEngine, goSettings }: { c: Ctx; needsEngine: boolean; goSettings: (target?: string) => void }) {
  const { t } = c;
  return (
    <div className="home-notes">
      {needsEngine && <p className="note">{t("home.call.needsEngine")} <button type="button" className="link" onClick={() => goSettings("components.engine")}>{t("nav.settings")}</button></p>}
      {!c.ov?.core && c.ov?.coreError && !needsEngine && <ProblemText t={t} what="problem.core" detail={c.ov.coreError} testId="problem-core" />}
      {noAi(c) && <p className="muted">{t("home.call.needsKey")}</p>}
      <AccountNote t={t} goSettings={() => goSettings("account")} />
      <ContinueButton c={c} />
      {!needsEngine && <ReadyBanner t={t} goSettings={() => goSettings("ai")} />}
    </div>
  );
}

/** The form Home opens: a call by hand, Plan a call, or Transcribe a recording; Close goes back to the day. */
function HomeFormCard({ c, form, ev, close, openNotes, openSheet }: { c: Ctx; form: Exclude<HomeForm, null>; ev: PlanEvent; close: () => void; openNotes: (id: string) => void; openSheet?: () => void }) {
  const { t } = c;
  const needsEngine = c.ov?.setup != null && !c.ov.setup.ready;
  const canStart = !!c.ov?.core && !needsEngine && !c.install.running && !c.bench.busy && c.title.trim().length > 0;
  const shut = <div className="row"><button type="button" data-testid="form-close" onClick={close}>{t("common.close")}</button></div>;
  if (form === "transcribe") return <div data-testid="home-form">{shut}<TranscribeCard c={c} open={openNotes} /></div>;
  // PB-402: Start a call now, Plan a call and Prepare on a calendar row are one form: the call's fields, then the
  // entry to the call's own page (PB-400: the Meeting Sheet is prepared there, never in the middle of Home); only the
  // main button differs (Start for a call by hand, Open the Meeting Sheet for a planned one)
  const start = () => { if (!canStart) return; if (ev && c.title.trim() === ev.title.trim()) startEvent(c, ev.ev, c.title); else c.startCall(); };
  return (
    <div data-testid="home-form">
      {shut}
      <form className="card" onSubmit={(e) => { e.preventDefault(); start(); }}>
        <ProjectBar c={c} />
        <div className="row">
          <input id="call-title" aria-label={t("home.call.title")} placeholder={t("home.call.placeholder")} value={c.title} onChange={(e) => c.setTitle(e.target.value)} />
          {/* the call's languages are a button before the start (up to five, the first is the main one) */}
          <LanguagePicker t={t} ui={c.lang} label={t("home.call.lang")} codes={c.langs} on={c.setLangs} />
          <button type="submit" className={form === "call" ? "primary" : undefined} disabled={!canStart}>{t("home.call.start")}</button>
        </div>
        {c.setStandby && (
          <div className="row">
            <label>{t("call.startRecording")}{" "}
              <select data-testid="standby" value={c.standby ? "speaks" : "now"} onChange={(e) => c.setStandby!(e.target.value === "speaks")}>
                <option value="speaks">{t("call.startRecording.whenSpeaks")}</option>
                <option value="now">{t("call.startRecording.now")}</option>
              </select>
            </label>
          </div>
        )}
        {c.modes && <StartOptions t={t} lang={c.lang} m={c.modes} report={c.report} />}
      </form>
      {openSheet && <PrepareEntry c={c} open={openSheet} kind={form} />}
      {/* a start that failed is told at the bottom of the form (the form stays as it was typed) */}
      {c.startProblem && <ProblemText t={t} what={c.startProblem.what} detail={c.startProblem.detail} testId="start-problem" />}
    </div>
  );
}

/** The PM's own past calls (Home, the newest `limit`, and, PB-449, the Calls screen of the side menu): open one, or hide it. */
export function CallList({ c, openNotes, limit }: { c: Ctx; openNotes: (id: string) => void; limit?: number }) {
  const { t } = c;
  if (c.recent.length === 0) return <p className="muted" data-testid="recent-empty">{t("home.recent.empty")}</p>;
  return (
    <ul className="calls">
      {(limit ? c.recent.slice(0, limit) : c.recent).map((r) => (
        <li key={r.id}>
          <button className="callrow" aria-label={t("home.recent.open", { title: r.title })} onClick={() => openNotes(r.id)}>
            <span className="ctitle">{r.title}</span>
            <span className="muted">{r.date}{r.time ? ` ${r.time}` : ""}{r.minutes !== null ? `, ${lengthText(t, r.minutes)}` : ""}</span>
            <span className="muted">{r.hasNotes ? t("home.tag.notesReady") : t("home.recent.noNotes")}</span>
          </button>
          <button type="button" className="link" data-testid={"hide-" + r.id} onClick={() => hideCall(c, r.id)}>{t("home.recent.hide")}</button>
        </li>
      ))}
    </ul>
  );
}

/** B16: a call hidden on Home leaves this list and, with project memory on, the project's memory (the core). */
export function hideCall(c: Ctx, id: string) {
  invoke("pn_memory", { op: "hide", args: { id, hidden: true } }).then(() => c.reload(), (e) => c.report("problem.memory", e));
}

function EngineCard({ c }: { c: Ctx }) {
  const { t } = c;
  const [info, setInfo] = useState<{ available: boolean; info: EngineInfo | null } | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const load = () => optional<unknown>("pn_engine_info").then(
    (r) => setInfo(r.available ? { available: true, info: engineInfo(r.value) } : { available: false, info: null }),
    () => setInfo({ available: false, info: null }),
  );
  useEffect(() => { load(); }, [c.ov?.setup?.ready]);
  const remove = () => {
    setConfirm(false);
    optional("pn_engine_remove").then((r) => {
      setMsg(r.available ? t("settings.engine.removed") : t("app.unavailable"));
      c.reload();
      load();
    }, (e) => c.report("problem.engineRemove", e));
  };
  return (
    <section className="card" aria-labelledby="h-engine">
      <h2 id="h-engine">{t("settings.engine.title")}</h2>
      {info?.info ? (
        <p>
          {info.info.installed ? t("settings.engine.installed") : t("settings.engine.missing")}
          {info.info.version ? ` ${t("settings.engine.version", { v: info.info.version })}.` : ""}
          {info.info.mb !== null ? ` ${t("settings.engine.size", { mb: info.info.mb })}.` : ""}
        </p>
      ) : (
        <p>{c.ov?.setup ? (c.ov.setup.ready ? t("settings.engine.installed") : t("settings.engine.missing")) : t("firstrun.engine.none")}</p>
      )}
      {c.ov?.setup && (
        <p><button disabled={c.install.running} onClick={c.installEngine}>{c.install.running ? t("firstrun.engine.installing") : t("settings.engine.install")}</button></p>
      )}
      {c.install.running && <p aria-live="polite">{plainStep(c.t, c.install.step)}</p>}
      {c.install.running && c.install.progress && (
        <Progress label={t("settings.engine.title")} percent={progressPercent(c.install.progress)} text={progressText(t, c.install.progress)} />
      )}
      <SetupDetails t={t} lines={c.install.lines} />
      {info && !info.available ? (
        <p className="muted" data-testid="engine-unavailable">{t("app.unavailable")}</p>
      ) : confirm ? (
        <div className="row" role="alertdialog" aria-label={t("settings.engine.remove")}>
          <span>{t("settings.engine.confirm")}</span>
          <button onClick={remove}>{t("app.remove")}</button>
          <button onClick={() => setConfirm(false)}>{t("common.cancel")}</button>
        </div>
      ) : (
        info?.info?.installed !== false && info && <button onClick={() => setConfirm(true)}>{t("settings.engine.remove")}</button>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}

export function Settings({ c }: { c: Ctx }) {
  const { t } = c;
  const { update } = c;
  const st = useSettings();
  const [own, setOwn] = useState<PaneId>(DEFAULT_PANE);
  // a screen tested alone has no App: its own page and no team lead
  const nav: SettingsNav = c.settings ?? { pane: own, n: 0, setPane: setOwn, team: false };
  // PB-404: the pages of the Mac's menu (settingspanes.ts holds the list the menu, the search and the links read)
  const pages: Partial<Record<PaneId, ReactNode>> = {
    account: (
      <>
        <AccountCard t={t} lang={c.lang} />
        <AppsCard t={t} lang={c.lang} />
      </>
    ),
    team: <TeamSettings t={t} lang={c.lang} />,
    general: (
      <>
        <SettingsNotice t={t} st={st} />
        <GeneralCard t={t} st={st} />
        <TipsCard t={t} st={st} />
        <AnswerCards t={t} report={c.report} />
        {c.meetingPrefs && (
          <section className="card" aria-labelledby="h-meet">
            <h2 id="h-meet">{t("settings.meeting.title")}</h2>
            <p>
              <label>
                <input type="checkbox" checked={c.meetingPrefs.stopOnEnd} onChange={(e) => c.setMeetingPrefs({ ...c.meetingPrefs!, stopOnEnd: e.target.checked })} />{" "}
                {t("settings.meeting.stop")}
              </label>
            </p>
            <p className="muted">{t("settings.meeting.stopNote")}</p>
            <p>
              <label>
                <input type="checkbox" checked={c.meetingPrefs.suggest} onChange={(e) => c.setMeetingPrefs({ ...c.meetingPrefs!, suggest: e.target.checked })} />{" "}
                {t("settings.meeting.suggest")}
              </label>
            </p>
            <p className="muted">{t("settings.meeting.suggestNote")}</p>
          </section>
        )}
        <section className="card" aria-labelledby="h-lang">
          <h2 id="h-lang">{t("callSettings.uiLang")}</h2>
          <label>
            {t("settings.language.label")}{" "}
            <select value={c.lang} onChange={(e) => c.setLang(e.target.value as Lang)}>
              {LANGS.map((l) => <option key={l} value={l}>{t(`lang.${l}`)}</option>)}
            </select>
          </label>
        </section>
        <ShortcutsCard c={c} />
        <ViewsCard t={t} lang={c.lang} />
        <DataFolderCard t={t} />
        <PrivacyCard t={t} />
      </>
    ),
    projects: (
      <>
        <ProjectsSettings c={c} />
        <PlaybookCard t={t} lang={c.lang} />
        <MemoryCard t={t} lang={c.lang} />
      </>
    ),
    storage: <StorageDefaults t={t} />,
    recording: <RecordingSettings t={t} report={c.report} />,
    transcription: (
      <>
        <SettingsNotice t={t} st={st} />
        <DictionaryCard t={t} />
        <NamesCard t={t} st={st} />
        <section className="card" aria-labelledby="h-model">
          <h2 id="h-model">{t("settings.model.title")}</h2>
          <SpeedTest c={c} />
        </section>
        <LoadModeCard t={t} />
      </>
    ),
    integrations: (
      <>
        <GoogleCalendar c={c} />
        <OutlookCalendar c={c} />
        <NotionCard c={c} />
        <HubSpotCard c={c} />
        <DriveCard c={c} />
      </>
    ),
    // one page for every AI: what is connected on top, the Claude key, then under Advanced the AI of each job, its order,
    // the models, the call agent, the spending limits and Local AI
    ai: (
      <>
        <SettingsNotice t={t} st={st} />
        <AiCard t={t} lang={c.lang}
          keyCard={(
            <section className="card" aria-labelledby="h-key">
              <h2 id="h-key">{t("settings.key.title")}</h2>
              {c.hasKey ? (
                <p>{t("settings.key.saved")} <button onClick={c.clearKey}>{t("app.remove")}</button></p>
              ) : (
                <KeyForm c={c} />
              )}
            </section>
          )}
          extra={(
            <>
              <AgentCard t={t} st={st} />
              <SpendCard t={t} st={st} />
              <LocalAiCard t={t} />
            </>
          )} />
      </>
    ),
    components: <EngineCard c={c} />,
    usage: (
      <section className="card" aria-labelledby="h-usage">
        <h2 id="h-usage">{t("settings.tab.usage")}</h2>
        <p className="muted">{t("settings.usage.note")}</p>
        {nav.goStats && <button type="button" onClick={nav.goStats}>{t("settings.usage.open")}</button>}
      </section>
    ),
    help: <HelpCard t={t} lang={c.lang} />,
    about: (
      <>
        <section className="card" aria-labelledby="h-upd">
          <h2 id="h-upd">{t("settings.updates.title")}</h2>
          <div aria-live="polite">
            {update.info && !update.info.enabled && <p>{t("settings.updates.off", { v: update.info.current })}</p>}
            {update.info?.enabled && !update.info.available && <p>{t("settings.updates.latest", { v: update.info.current })}</p>}
            {update.info?.available && <p>{t("settings.updates.ready", { v: update.info.available })}</p>}
          </div>
          {update.info?.available ? (
            <button className="primary" disabled={update.busy} onClick={update.install}>{update.busy ? t("settings.updates.installing") : t("settings.updates.install")}</button>
          ) : (
            <button disabled={update.busy} onClick={update.check}>{update.busy ? t("settings.updates.checking") : t("settings.about.checkUpdates")}</button>
          )}
        </section>
        <section className="card" aria-labelledby="h-about">
          <h2 id="h-about">{t("settings.about.title")}</h2>
          <dl>
            <dt>{t("settings.about.version")}</dt><dd>{c.version ?? "?"}</dd>
            <dt>{t("settings.about.data")}</dt><dd>{c.ov?.dataDir ?? ""}</dd>
            <dt>{t("settings.about.server")}</dt><dd>{c.ov?.line.api || t("settings.about.serverOff")}</dd>
          </dl>
        </section>
      </>
    ),
  };
  return (
    <main className="screen settings" aria-labelledby="h">
      <Title id="h">{t("settings.title")}</Title>
      <SettingsShell t={t} nav={nav} pages={pages} />
    </main>
  );
}

export function CallScreen({ c }: { c: Ctx }) {
  const { t, call } = c;
  const warn = call ? audioText(t, call) : null;
  const lag = call ? lagText(t, call) : null;
  return (
    <main className="screen" aria-labelledby="h" data-testid="call">
      <Title id="h">{call?.title || t("call.title")}</Title>
      <p className="big">
        <b aria-live="polite">{call ? stateText(t, call) : t("call.starting")}</b>
        {call?.startedAt && call.state === "recording" ? ` ${elapsed(call.startedAt, c.now)}` : ""}
        {call ? `, ${linesText(t, call.lines)}` : ""}
      </p>
      {call?.state === "standby" && (
        <p className="row">
          <span className="muted">{t("standby.waiting")}</span>
          {/* W15 (A15): control/go, the same Start as the tips window and the strip */}
          <button className="primary" data-testid="standby-go" onClick={() => invoke("pn_tips_action", { msg: { action: "start" } }).catch((e) => c.report("problem.start", e))}>{t("standby.startNow")}</button>
        </p>
      )}
      <LaunchPanel t={t} />
      <div aria-live="polite">
        {/* QA live (0.36.1): the line keeps its place while recording, so End call never moves under the pointer */}
        {(lag || call?.state === "recording") && <p data-testid="call-lag">{lag ?? "\u00a0"}</p>}
        {warn && <p className="warn">{warn}</p>}
        {call && call.errors.length > 0 && <ProblemText t={t} what="problem.call" detail={call.errors} testId="problem-call" />}
      </div>
      {c.modes && <RecLine t={t} m={c.modes} report={c.report} />}
      <button className="primary" disabled={c.ending} onClick={c.endCall}>{c.ending ? t("call.ending") : t("call.end")}</button>
      <LivePrep c={c} />
    </main>
  );
}

export function AfterCall({ c, home }: { c: Ctx; home: () => void }) {
  const { t } = c;
  const id = c.lastFile ? callIdOf(c.lastFile) : null;
  const writing = c.notes && !c.notes.ok && !c.notes.error;
  return (
    <main className="screen" aria-labelledby="h">
      <Title id="h">{t("after.window")}</Title>
      {c.quality && <p data-testid="quality"><b>{summaryText(t, c.quality)}</b></p>}
      {c.finishing && !c.notes && <p className="muted" aria-live="polite" data-testid="tail-finishing">{t("tw.tailFinishing")}</p>}
      {writing && <p aria-live="polite">{t("after.writing")}</p>}
      {c.notes?.error && <ProblemText t={t} what="problem.notesWrite" detail={c.notes.error} testId="problem-notes" />}
      {noAi(c) && !c.notes && <p className="muted">{t("after.noKey")}</p>}
      {c.notes?.ok && <section className="card"><h2>{t("notes.title")}</h2><NotesBody c={c} id={id} /></section>}
      <NotionAfterCall c={c} />
      <div className="row actions">
        <button onClick={() => c.openCall("folder")}>{t("after.folder")}</button>
        <button className="primary" onClick={home}>{t("after.home")}</button>
      </div>
    </main>
  );
}
