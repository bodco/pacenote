// The Pacenote window (PB-295): the first-run guide, Home, Settings, the call and its notes. State and the shell's
// events live here; the screens are in screens.tsx and the words in i18n/en.json and i18n/uk.json.
import { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getVersion } from "@tauri-apps/api/app";
import type { CallView, Quality } from "./call";
import type { Choice } from "./choice";
import type { UpEvent } from "./calendar";
import { problemOf, type CallEvent, type CallRow, type Ctx, type MeetingPrefs, type NotesState, type Overview, type Problem, type Update } from "./ctx";
import { loadFlow } from "./flow";
import { usePageTimer } from "./pagetimer";
import { initialLang, saveLang, translator, type Lang } from "./i18n";
import { optional } from "./optional";
import type { AiWay } from "./account";
import { CallPage } from "./callpage";
import { MeetingPage } from "./meetingpage";
import { NoticeBar, useNotices } from "./notices";
import { applyAppearance, followSystemMode, setLineStyle } from "./w15settings";
import { SideMenu, Sign, type Place } from "./daybook";
import { CallsScreen } from "./callsscreen";
import type { SettingsView } from "./settingsmodel";
import { callLangArgs, useCallLangs } from "./calllang";
import { setupOf, startArgs } from "./modes";
import { RecPicker, TalkScreen, useModes } from "./modesview";
import { AfterCall, CallScreen, FirstRun, Home, ProblemText, Settings, type HomeForm } from "./screens";
import { NotesScreen } from "./notes";
import { addRawLine, parseProgress, stepLine, type Progress } from "./setup";
import { prepBaseFor, setPrepared } from "./prep";
import { SeriesPage } from "./seriespage";
import { openPrepDraft, resetPrepDraft } from "./prepdraft";
import { StatsScreen } from "./stats";
import { TrackerScreen } from "./tracker";
import { TasksAddedToast } from "./taskflow";
import { useAccountChanges } from "./account";
import { TeamScreen, teamOrgs, type Org } from "./team";
import { markScreen } from "./stallwatch";
import { action, screenView } from "./screenview";
import { allow } from "./gate";
import { DEFAULT_PANE, parseTarget, type PaneId } from "./settingspanes";
import { hasTeamSettings } from "./teamsettings";
import { GateHost } from "./plans";
import { useSignInGate } from "./signingate";
import { SignInScreen } from "./signinscreen";

type Screen = "home" | "settings" | "stats" | "team" | "tracker" | "calls";

type LinkEvent = { kind: "call"; id: string } | { kind: "start"; title?: string | null };
const UPDATE_EVERY_MS = 12 * 60 * 60 * 1000;

/** PB-445: sign-in is required, as on the Mac. While the shell's gate is closed the window is the sign-in screen and
 * nothing else; the app itself mounts only when it opens, so a sign-out (or a session the server ended) drops every
 * screen and Home starts at Home after the next sign-in. A live call keeps the gate open (it is never cut). */
export function App() {
  const gate = useSignInGate();
  // before the first answer: an empty window, no sign-in flash and no second start of the page's own reads
  if (gate === undefined) return <div className="shell" data-testid="gate-pending" />;
  if (gate !== "open") return <SignInScreen decision={gate} />;
  return <MainApp />;
}

function MainApp() {
  const [lang, setLangState] = useState<Lang>(initialLang);
  const t = useMemo(() => translator(lang), [lang]);
  const [flow, setFlow] = useState(loadFlow);
  const [screen, setScreen] = useState<Screen>("home");
  // PB-403: the form Home shows in place of the day's call (a call by hand, Plan a call, Transcribe a recording)
  const [homeForm, setHomeForm] = useState<HomeForm>(null);
  const [notesId, setNotesId] = useState<string | null>(null);
  /** PB-450: the page of a series, opened from a call page (its Back leads to that page) */
  const [seriesId, setSeriesId] = useState<string | null>(null);
  // PB-400: the page of the call before it starts (the Meeting Sheet, Tasks, Earlier calls); a call page opened from
  // it goes back to it
  const [sheetOpen, setSheetOpen] = useState(false);
  const [afterCall, setAfterCall] = useState(false);
  // W15 (A15): standby is on by default, as the Mac's Start call (MenuBar standby)
  const [standby, setStandbyState] = useState<boolean>(() => { try { return localStorage.getItem("pn.standby") !== "0"; } catch { return true; } });
  // W15 (A22): the ended call's transcript is finished in the background; a call running now ignores the old notes
  const [finishing, setFinishing] = useState(false);
  const inCallRef = useRef(false);
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState<Problem | null>(null);
  // PB-402: why the last start did not happen, for the form (it stays open), next to the banner
  const [startProblem, setStartProblem] = useState<Problem | null>(null);
  useEffect(() => { if (!homeForm) setStartProblem(null); }, [homeForm]);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [benchLines, setBenchLines] = useState<string[]>([]);
  const [benchBusy, setBenchBusy] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [setupLines, setSetupLines] = useState<string[]>([]);
  const [title, setTitle] = useState("");
  const [call, setCall] = useState<CallView | null>(null);
  const [inCall, setInCall] = useState(false);
  const [langs, setLangs] = useCallLangs(inCall);
  const [ending, setEnding] = useState(false);
  const [lastFile, setLastFile] = useState<string | null>(null);
  const [quality, setQuality] = useState<Quality | null>(null);
  const [notes, setNotes] = useState<NotesState | null>(null);
  const [now, setNow] = useState(Date.now());
  // PB-356 (P-22): the clock is a page timer: it does not tick while the window is hidden, and a status that arrives
  // meanwhile waits in a ref (the shell sends one a second) so nothing re-renders the app until the window is seen again.
  const pendingCall = useRef<CallView | null>(null);
  usePageTimer(() => setNow(Date.now()), 1000);
  useEffect(() => {
    const seen = () => {
      if (!document.hidden && pendingCall.current) { setCall(pendingCall.current); pendingCall.current = null; }
    };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, []);
  const [hasKey, setHasKey] = useState<boolean | null>(null);
  const [recent, setRecent] = useState<CallRow[]>([]);
  const [version, setVersion] = useState<string | null>(null);
  const [upd, setUpd] = useState<Update | null>(null);
  // PB-404: the open page of Settings and the setting a link or the search asked to mark (settingspanes.ts parses a link)
  const [settingsNav, setSettingsNav] = useState<{ pane: PaneId; entry?: string; n: number }>({ pane: DEFAULT_PANE, n: 0 });
  /** Opens Settings on the page a link names ("ai", "ai.spend"); with no target on the page it was left on. */
  const openSettings = (target?: string) => {
    setNotesId(null);
    setSeriesId(null);
    setSheetOpen(false);
    modes.closeTalk();
    setSettingsNav((s) => (target ? { ...parseTarget(target), n: s.n + 1 } : { pane: s.pane, n: s.n }));
    setScreen("settings");
  };
  const modes = useModes(() => { setNotesId(null); setSheetOpen(false); setSettingsNav((s) => ({ ...parseTarget("recording.record"), n: s.n + 1 })); setScreen("settings"); });
  // E7: the Team tab shows for a team lead or C-level (the organizations whose team they see)
  const [teamOrgsList, setTeamOrgs] = useState<Org[]>([]);
  const account = useAccountChanges();
  useEffect(() => { teamOrgs().then(setTeamOrgs); }, [screen, account]);
  // PB-404: the Team page of Settings follows its own card's rule (organizations whose standard this person may set)
  const [teamSettings, setTeamSettings] = useState(false);
  useEffect(() => { hasTeamSettings().then(setTeamSettings); }, [account]);
  // W15 (D1): a regular meeting starts with the setup of its last call (type, audience, interview role)
  useEffect(() => {
    const name = title.trim();
    if (!name) return;
    const h = setTimeout(() => {
      optional<unknown>("pn_call_setup", { title: name }).then((r) => {
        const s = r.available ? setupOf(r.value) : null;
        if (s) modes.setOpts((o) => ({ ...o, ...s }));
      }, () => {});
    }, 400);
    return () => clearTimeout(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [title]);
  const [updBusy, setUpdBusy] = useState(false);
  const noticeView = useNotices();
  const [meetingOffer, setMeetingOffer] = useState<string | null>(null);
  const [meetingEvent, setMeetingEvent] = useState<UpEvent | null>(null);
  const [meetingPrefs, setMeetingPrefsState] = useState<MeetingPrefs | null>(null);
  const [claudeCode, setClaudeCode] = useState(false);
  const [projectKey, setProjectKey] = useState("0");

  // A problem keeps its i18n key, not words: the banner is translated when drawn, so it follows a language change.
  const report = (what: string, e: unknown) => setErr(problemOf(what, e));

  const setLang = (l: Lang) => {
    saveLang(l);
    setLangState(l);
  };

  // The document's language, and the tray's words, follow the window's language.
  useEffect(() => {
    document.documentElement.lang = lang;
    optional("pn_set_lang", { lang }).catch(() => {});
  }, [lang]);

  // 18.12: like the Mac (Sparkle), a build with an update key looks for an update by itself: at start and every 12
  // hours, quietly (no error on screen when offline). It only says so; installing stays the user's click.
  useEffect(() => {
    const look = () =>
      invoke<Update>("pn_update_check").then(
        (u) => { if (u.enabled) setUpd((old) => (u.available || !old ? u : old)); },
        () => {},
      );
    look();
    const id = setInterval(look, UPDATE_EVERY_MS);
    return () => clearInterval(id);
  }, []);


  const refreshChoice = () => invoke<Choice>("pn_speech_model").then(setChoice, (e) => report("problem.overview", e));
  const loadRecent = () => {
    optional<CallRow[]>("pn_calls_list").then((r) => setRecent(r.available ? r.value : []), () => setRecent([]));
  };
  const load = () =>
    invoke<Overview>("pn_overview").then((o) => {
      setLineStyle(o?.line?.defaultStyle); // PB-449: an unknown style falls back to the line's own
      setOv(o);
      if (o.core && o.setup?.ready !== false) refreshChoice();
    }, (e) => report("problem.overview", e));

  // W15 (D15): what a pacenote:// link opens; the shell already checked it and found the call
  const takeLink = (l: LinkEvent) => {
    optional("pn_take_link").catch(() => {});
    if (l.kind === "call") {
      loadRecent();
      setNotesId(l.id);
    } else {
      setNotesId(null);
      setSheetOpen(false);
      setScreen("home");
      openPrepDraft(null);
      setHomeForm("call"); // PB-403: the start link opens the call form with its title
      if (l.title) setTitle(l.title);
    }
  };
  useEffect(() => {
    load();
    loadRecent();
    invoke<boolean>("pn_key_status").then(setHasKey, () => setHasKey(false));
    optional<AiWay>("pn_ai_way").then((r) => setClaudeCode(r.available && r.value.claudeCode), () => {});
    getVersion().then(setVersion, () => {});
    // W15 (D15): a link the app was started with
    optional<LinkEvent | null>("pn_take_link").then((r) => { if (r.available && r.value) takeLink(r.value); }, () => {});
    // W15 (H13): the saved look (light, dark or as Windows)
    optional<SettingsView>("pn_settings_get").then((r) => r.available && applyAppearance(r.value.settings.appearance, r.value.settings.appearanceStyle), () => {});
    followSystemMode();
    optional<{ app: string | null; event?: UpEvent | null }>("pn_meeting_offer").then((r) => { if (r.available) { setMeetingOffer(r.value.app); setMeetingEvent(r.value.event ?? null); } }, () => {});
    optional<MeetingPrefs>("pn_meeting_prefs").then((r) => r.available && setMeetingPrefsState(r.value), () => {});
    invoke<CallView | null>("pn_call_state").then((v) => {
      if (v) {
        setInCall(true);
        setCall(v);
      }
    }, () => {});
    const subs = [
      listen<CallView>("pn://call-status", (e) => {
        // PB-356: the shell sends a status a second; setting the same in-call flag again can still commit the app
        if (!inCallRef.current) setInCall(true);
        inCallRef.current = true;
        if (document.hidden) pendingCall.current = e.payload;
        else setCall(e.payload);
      }),
      listen<{ ok: boolean; file: string; error: string | null; finishing?: boolean }>("pn://call-done", (e) => {
        setInCall(false);
        inCallRef.current = false;
        pendingCall.current = null;
        setFinishing(!!e.payload.finishing);
        setEnding(false);
        setCall(null);
        setLastFile(e.payload.file || null);
        setAfterCall(!!e.payload.file);
        loadRecent();
        if (!e.payload.ok) report("problem.callDone", e.payload.error);
      }),
      // W15 (A22): the tail of the last call is written; its notes come next
      listen("pn://call-finished", () => setFinishing(false)),
      // G8 (M2): a pass removed a call from this PC or the list of calls kept on the server was rebuilt
      listen("pn://m2-calls", () => loadRecent()),
      listen<NotesState>("pn://call-notes", (e) => {
        if (inCallRef.current) return; // A22: an earlier call's notes, finished while this call runs
        setNotes(e.payload);
        if (e.payload.ok) loadRecent();
      }),
      listen<Quality>("pn://call-quality", (e) => { if (!inCallRef.current) setQuality(e.payload); }),
      // W15 (D15): a pacenote:// link: a call page, or the call form with its title
      listen<LinkEvent>("pn://link", (e) => { takeLink(e.payload); }),
      // W15: Home or Settings from the tips window's menu (the call goes on)
      // PB-404: "settings" or "settings:<page or setting>", for example "settings:storage" (the call page's Export first)
      listen<string>("pn://goto", (e) => {
        const m = /^(home|settings)(?::(.+))?$/.exec(e.payload);
        if (!m) return;
        setNotesId(null);
        setSheetOpen(false);
        if (m[1] === "settings") {
          setSettingsNav((s) => (m[2] ? { ...parseTarget(m[2]), n: s.n + 1 } : { pane: s.pane, n: s.n }));
          setScreen("settings");
        } else setScreen("home");
      }),
      listen<{ app: string | null; event?: UpEvent | null }>("pn://meeting-suggest", (e) => { setMeetingOffer(e.payload.app); setMeetingEvent(e.payload.event ?? null); }),
      listen<{ text: string }>("pn://setup-line", (e) => {
        const p = parseProgress(e.payload.text);
        if (p) setProgress(p);
        else {
          // PB-452: pip's lines and paths are raw (Details); only a known step line is the step, and a new step ends the last bar
          setSetupLines((l) => addRawLine(l, e.payload.text));
          if (stepLine(e.payload.text)) {
            setStep(e.payload.text);
            setProgress(null);
          }
        }
      }),
      listen<{ ok: boolean; error: string | null }>("pn://setup-done", (e) => {
        setInstalling(false);
        setProgress(null);
        if (!e.payload.ok) report("problem.install", e.payload.error);
        load();
      }),
      listen<{ text: string }>("pn://bench-line", (e) => setBenchLines((l) => [...l, e.payload.text])),
      listen<{ ok: boolean; error: string | null }>("pn://bench-done", (e) => {
        setBenchBusy(false);
        if (!e.payload.ok) report("problem.speed", e.payload.error);
        refreshChoice();
      }),
    ];
    return () => {
      subs.forEach((s) => s.then((f) => f()));
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startNow = (titleIfEmpty: string | undefined, override: string | undefined, event: CallEvent | undefined, opts: typeof modes.opts) => {
    setErr(null);
    setMeetingOffer(null);
    setMeetingEvent(null);
    setLastFile(null);
    setNotes(null);
    setQuality(null);
    setAfterCall(false);
    setInCall(true);
    inCallRef.current = true;
    const name = override ?? (title.trim() || titleIfEmpty || title);
    if (name !== title) setTitle(name);
    const ev = event ? { eventId: event.id, eventEndMs: event.endMs ?? undefined, meetingEvent: event.link, eventStartMs: event.startMs ?? undefined, meetLink: event.meetLink ?? undefined, eventUid: event.uid ?? undefined } : {};
    setFinishing(false);
    // PB-403: after the call Home opens on the day, not on the form; PB-402: a start that fails gives the form back as it was
    const formBefore = homeForm;
    setStartProblem(null);
    setHomeForm(null);
    invoke("pn_call_start", { args: { title: name, ...callLangArgs(langs), uiLang: lang, prepBase: prepBaseFor(name) ?? undefined, standby, ...ev, ...startArgs(opts) } }).then(() => resetPrepDraft(), (e) => {
      setInCall(false);
      inCallRef.current = false;
      if (formBefore === "call" || formBefore === "plan") setHomeForm(formBefore);
      // D2: one call per meeting; the shell names the window that holds it
      const raw = e == null ? "" : String(e);
      if (raw.startsWith("call.heldElsewhere")) {
        const holder = raw.split(":").slice(1).join(":").trim();
        const what = holder ? t("call.heldElsewhere", { holder }) : t("call.heldElsewhere.unnamed");
        report(what, null);
        setStartProblem(problemOf(what, null));
      } else {
        report("problem.start", e);
        setStartProblem(problemOf("problem.start", e));
      }
    });
  };
  const continueNow = (name: string) => {
    setErr(null);
    setMeetingOffer(null);
    setMeetingEvent(null);
    setLastFile(null);
    setNotes(null);
    setQuality(null);
    setAfterCall(false);
    setInCall(true);
    inCallRef.current = true;
    setTitle(name);
    invoke("pn_call_start", { args: { title: name, ...callLangArgs(langs), uiLang: lang, continueCall: true } }).catch((e) => {
      setInCall(false);
      inCallRef.current = false;
      // A22: the last call's transcript is still being finished in the background
      if (String(e) === "eng.tailContinue") report(t("eng.tailContinue"), null);
      else report("problem.continue", e);
    });
  };
  const ctx: Ctx = {
    settings: {
      pane: settingsNav.pane, entry: settingsNav.entry, n: settingsNav.n,
      setPane: (pane) => setSettingsNav((s) => ({ pane, n: s.n })),
      team: teamSettings,
      goStats: () => setScreen("stats"),
    },
    t, lang, setLang, ov, hasKey,
    saveKey: (key) =>
      invoke("pn_key_set", { key }).then(
        () => setHasKey(true),
        (e) => {
          report("problem.keySave", e);
          throw e;
        },
      ),
    clearKey: () => invoke("pn_key_clear").then(() => setHasKey(false), (e) => report("problem.keyClear", e)),
    choice,
    bench: { busy: benchBusy, lines: benchLines },
    measure: () => {
      setErr(null);
      setBenchLines([]);
      setBenchBusy(true);
      invoke("pn_bench").catch((e) => {
        setBenchBusy(false);
        report("problem.speed", e);
      });
    },
    install: { running: installing, step, progress, lines: setupLines },
    installEngine: () => {
      setErr(null);
      setStep(null);
      setSetupLines([]);
      setInstalling(true);
      invoke("pn_setup").catch((e) => {
        setInstalling(false);
        report("problem.install", e);
      });
    },
    // the overview and the calls: a call the call page deleted or moved leaves Home's lists at once (C11)
    reload: () => { load(); loadRecent(); },
    recent, title, setTitle, langs, setLangs,
    startProblem,
    standby,
    setStandby: (on: boolean) => {
      setStandbyState(on);
      try { localStorage.setItem("pn.standby", on ? "1" : "0"); } catch { /* private mode: this run only */ }
    },
    finishing,
    startCall: (titleIfEmpty?: string, override?: string, event?: CallEvent) => {
      // G3 (ModuleGate, MenuBar.startCall): a plan without live tips shows why and starts nothing; a plan without
      // the chosen recording level or Sales starts the call without them, as the Mac's recorder and Sales gates do
      void (async () => {
        if (!(await allow("live_tips"))) return;
        let opts = modes.opts;
        if (opts.recording !== "off" && !(await allow("recording", opts.recording))) opts = { ...opts, recording: "off" };
        if (opts.sales && !(await allow("sales"))) opts = { ...opts, sales: false };
        startNow(titleIfEmpty, override, event, opts);
      })();
    },
    continueCall: (name: string) => {
      allow("live_tips").then((ok) => ok && continueNow(name), () => continueNow(name));
    },
    openCall: (what, id) => invoke("pn_open_call", id ? { what, id } : { what }).catch((e) => report("problem.folder", e)),
    call, now, ending,
    endCall: () => {
      setEnding(true);
      action("end_call", "home"); // G7: the main window's End call
      invoke("pn_call_stop").catch((e) => {
        setEnding(false);
        report("problem.stop", e);
      });
    },
    meetingOffer,
    meetingEvent,
    dismissOffer: () => {
      setMeetingOffer(null);
      setMeetingEvent(null);
      optional("pn_meeting_dismiss").catch(() => {});
    },
    meetingPrefs,
    setMeetingPrefs: (p) => {
      setMeetingPrefsState(p);
      invoke("pn_meeting_prefs_set", { prefs: p }).catch((e) => report("problem.meetingPrefs", e));
    },
    inCall, lastFile, quality, notes, version,
    update: {
      info: upd,
      busy: updBusy,
      check: () => {
        setErr(null);
        setUpdBusy(true);
        invoke<Update>("pn_update_check").then(
          (u) => { setUpd(u); setUpdBusy(false); },
          (e) => { report("problem.updateCheck", e); setUpdBusy(false); },
        );
      },
      install: () => {
        setUpdBusy(true);
        invoke("pn_update_install").catch((e) => { report("problem.updateInstall", e); setUpdBusy(false); });
      },
    },
    report,
    aiReady: hasKey === true || claudeCode,
    projectKey,
    projectChanged: () => {
      setPrepared(null);
      loadRecent();
      setProjectKey(String(Date.now()));
    },
    modes,
  };

  // PB-449: the side menu. A screen of the menu replaces the open one (the call page and a rehearsal close), so Back
  // always leads to the day; Insights is opened from Calls, as on the Mac.
  const go = (p: Place) => {
    setNotesId(null);
    setSeriesId(null);
    setSheetOpen(false);
    modes.closeTalk();
    // PB-403: Day leads back to the day, as on the Mac it leaves the preparation; the closed form keeps no hidden title
    if (p === "day") { setHomeForm(null); setTitle(""); resetPrepDraft(); setStartProblem(null); }
    setScreen(p === "day" ? "home" : p === "tasks" ? "tracker" : p);
  };
  const place: Place | null = notesId || sheetOpen || modes.talk ? null
    : screen === "home" ? "day" : screen === "tracker" ? "tasks" : screen === "stats" ? "calls" : screen;
  const [revealId, setReveal] = useState<string | null>(null);
  const [searchTick, setSearchTick] = useState(0);
  // New in the side menu: a call now, plan a call and transcribe a recording are Home's own forms (PB-403): Home opens
  // with that form in place of the day's call and the keys go to it
  const reveal = (id: string, f: HomeForm) => {
    go("day");
    if (f === "call" || f === "plan") openPrepDraft(null);
    setHomeForm(f);
    setReveal(id);
  };
  const openSearch = () => {
    go("calls");
    setSearchTick((n) => n + 1);
  };
  // the web console in its own window, as Settings > Account opens it (G6); a reason it did not open is the banner
  const openConsole = () => {
    action("open_console");
    optional<{ signed_in?: boolean; console_error?: { key: string; args?: Record<string, string | number> } }>("pn_console_open", { next: null }).then(
      (r) => {
        if (!r.available) return;
        if (r.value.console_error) report(t(r.value.console_error.key, r.value.console_error.args), null);
        else if (r.value.signed_in === false) report(t("console.err.signIn"), null);
      },
      (e) => report(t("console.failed"), e),
    );
  };

  // W15 (H14): the screen for the stall watch's lines (an id, never a title)
  const shown =!flow.done ? "firstrun" : inCall ? "call" : afterCall ? "aftercall" : modes.talk ? "talk" : seriesId ? "series" : notesId ? "callpage" : sheetOpen ? "meetingpage" : screen;
  useEffect(() => { markScreen(shown); screenView(shown); }, [shown]);
  useEffect(() => {
    if (!revealId || shown !== "home") return;
    const id = revealId;
    const h = setTimeout(() => {
      setReveal(null);
      const el = document.getElementById(id);
      if (!el) return;
      const target = el.matches("input, button, select, textarea") ? el : el.closest("section")?.querySelector<HTMLElement>("input, button, select, textarea");
      el.scrollIntoView?.({ block: "start" });
      (target as HTMLElement | null | undefined)?.focus();
    }, 0);
    return () => clearTimeout(h);
  }, [revealId, shown]);

  let body;
  if (!flow.done) {
    body = <FirstRun key="first" c={ctx} step={flow.step} setStep={(n) => setFlow({ ...flow, step: n })} finish={() => setFlow({ done: true, step: 0 })} />;
  } else if (inCall) {
    body = <CallScreen key="call" c={ctx} />;
  } else if (afterCall) {
    body = <AfterCall key="after" c={ctx} home={() => { setAfterCall(false); setSheetOpen(false); setTitle(""); }} />;
  } else if (modes.talk) {
    body = <TalkScreen key={`talk-${modes.talk.id}`} t={t} lang={lang} m={modes} report={report} />;
  } else if (seriesId) {
    body = <SeriesPage key={`series-${seriesId}`} c={ctx} id={seriesId} back={() => setSeriesId(null)}
      open={(x) => { setSeriesId(null); setNotesId(x); }} goTasks={() => go("tasks")} />;
  } else if (notesId) {
    body = <CallPage key={`call-${notesId}`} c={ctx} id={notesId} back={() => setNotesId(null)} openOther={setNotesId} openSeries={setSeriesId} />;
  } else if (sheetOpen) {
    body = <MeetingPage key="meeting" c={ctx} back={() => setSheetOpen(false)} openCall={setNotesId} />;
  } else if (screen === "settings") {
    body = <Settings key="settings" c={ctx} />;
  } else if (screen === "team" && teamOrgsList.length > 0) {
    body = <TeamScreen key="team" t={t} lang={lang} orgs={teamOrgsList} />;
  } else if (screen === "tracker") {
    body = <TrackerScreen key="tracker" c={ctx} back={() => setScreen("home")} open={setNotesId} />;
  } else if (screen === "stats") {
    body = <StatsScreen key="stats" c={ctx} back={() => setScreen("home")} open={setNotesId} />;
  } else if (screen === "calls") {
    body = <CallsScreen key="calls" c={ctx} open={setNotesId} goStats={() => setScreen("stats")} focusSearch={searchTick} />;
  } else {
    body = <Home key="home" c={ctx} openNotes={setNotesId} goSettings={openSettings} goCalls={() => go("calls")}
      form={homeForm} setForm={setHomeForm} openSheet={() => setSheetOpen(true)} />;
  }

  const showNav = flow.done && !inCall && !afterCall;
  const head = (
    <header className="top">
      <span className="brand">{ov?.line.productName ?? "Pacenote"}</span>
      {ov?.line.badge && <span className="badge" data-testid="variant-badge">{ov.line.badge}</span>}
      {showNav && (
        <button type="button" className="headsearch" data-testid="head-search" onClick={openSearch}>
          <Sign name="search" />{t("home.search.title")}
        </button>
      )}
    </header>
  );
  const notices = (
    <>
      {err && (
        <div className="banner" role="alert">
          <ProblemText t={t} what={err.what} detail={err.detail} testId="problem-banner" />
          <button onClick={() => setErr(null)}>{t("common.close")}</button>
        </div>
      )}
      <NoticeBar t={t} view={noticeView} />
      <TasksAddedToast t={t} report={report} />
    </>
  );
  const overlays = (
    <>
      <RecPicker t={t} m={modes} report={report} />
      <GateHost t={t} lang={lang} goSettings={(tab) => openSettings(tab)} />
    </>
  );
  // PB-449: the first run, a call and the screen after it keep the window to themselves; every other screen stands in
  // the frame: the side menu, the header with the search, the page
  // PB-452: the first start has the same frame (the page on its ground, the header), without the side menu: nobody
  // leaves the guide by a menu
  if (!flow.done) {
    return (
      <div className="shell framed solo" data-testid="first-frame">
        <div className="frame-main">
          {head}
          {notices}
          <div className="frame-page">{body}</div>
        </div>
        {overlays}
      </div>
    );
  }
  if (!showNav) {
    return (
      <div className="shell">
        {head}
        {notices}
        {body}
        {overlays}
      </div>
    );
  }
  return (
    <div className="shell framed">
      <SideMenu t={t} on={place} go={go} team={teamOrgsList.length > 0} search={recent.length > 0}
        newCall={() => reveal("call-title", "call")} planCall={() => reveal("call-title", "plan")} transcribe={() => reveal("h-tr", "transcribe")}
        openSearch={openSearch} openConsole={openConsole} />
      <div className="frame-main">
        {head}
        {notices}
        <div className="frame-page">{body}</div>
      </div>
      {overlays}
    </div>
  );
}
