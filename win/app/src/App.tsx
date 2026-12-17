// The Pacenote window (PB-295): the first-run guide, Home, Settings, the call and its notes. State and the shell's
// events live here; the screens are in screens.tsx and the words in i18n/en.json and i18n/uk.json.
import { useEffect, useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getVersion } from "@tauri-apps/api/app";
import type { CallView, Quality } from "./call";
import type { Choice } from "./choice";
import type { CallRow, Ctx, NotesState, Overview, Update } from "./ctx";
import { loadFlow } from "./flow";
import { initialLang, saveLang, translator, type Lang } from "./i18n";
import { optional } from "./optional";
import { AfterCall, CallScreen, FirstRun, Home, NotesScreen, Settings } from "./screens";
import { parseProgress, type Progress } from "./setup";

type Screen = "home" | "settings";

export function App() {
  const [lang, setLangState] = useState<Lang>(initialLang);
  const t = useMemo(() => translator(lang), [lang]);
  const [flow, setFlow] = useState(loadFlow);
  const [screen, setScreen] = useState<Screen>("home");
  const [notesId, setNotesId] = useState<string | null>(null);
  const [afterCall, setAfterCall] = useState(false);
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [benchLines, setBenchLines] = useState<string[]>([]);
  const [benchBusy, setBenchBusy] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [title, setTitle] = useState("");
  const [meLang, setMeLang] = useState<string>(lang);
  const [call, setCall] = useState<CallView | null>(null);
  const [inCall, setInCall] = useState(false);
  const [ending, setEnding] = useState(false);
  const [lastFile, setLastFile] = useState<string | null>(null);
  const [quality, setQuality] = useState<Quality | null>(null);
  const [notes, setNotes] = useState<NotesState | null>(null);
  const [now, setNow] = useState(Date.now());
  const [hasKey, setHasKey] = useState<boolean | null>(null);
  const [recent, setRecent] = useState<CallRow[]>([]);
  const [version, setVersion] = useState<string | null>(null);
  const [upd, setUpd] = useState<Update | null>(null);
  const [updBusy, setUpdBusy] = useState(false);

  const report = (e: unknown) => setErr(String(e));

  const setLang = (l: Lang) => {
    saveLang(l);
    setLangState(l);
  };

  // The document's language, and the tray's words, follow the window's language.
  useEffect(() => {
    document.documentElement.lang = lang;
    optional("pn_set_lang", { lang }).catch(() => {});
  }, [lang]);

  const refreshChoice = () => invoke<Choice>("pn_speech_model").then(setChoice, report);
  const loadRecent = () => {
    optional<CallRow[]>("pn_calls_list").then((r) => setRecent(r.available ? r.value : []), () => setRecent([]));
  };
  const load = () =>
    invoke<Overview>("pn_overview").then((o) => {
      setOv(o);
      if (o.core && o.setup?.ready !== false) refreshChoice();
    }, report);

  useEffect(() => {
    load();
    loadRecent();
    invoke<boolean>("pn_key_status").then(setHasKey, () => setHasKey(false));
    getVersion().then(setVersion, () => {});
    invoke<CallView | null>("pn_call_state").then((v) => {
      if (v) {
        setInCall(true);
        setCall(v);
      }
    }, () => {});
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const subs = [
      listen<CallView>("pn://call-status", (e) => {
        setInCall(true);
        setCall(e.payload);
      }),
      listen<{ ok: boolean; file: string; error: string | null }>("pn://call-done", (e) => {
        setInCall(false);
        setEnding(false);
        setCall(null);
        setLastFile(e.payload.file || null);
        setAfterCall(!!e.payload.file);
        loadRecent();
        if (!e.payload.ok) setErr(e.payload.error || t("call.state.error"));
      }),
      listen<NotesState>("pn://call-notes", (e) => {
        setNotes(e.payload);
        if (e.payload.ok) loadRecent();
      }),
      listen<Quality>("pn://call-quality", (e) => setQuality(e.payload)),
      listen<{ text: string }>("pn://setup-line", (e) => {
        const p = parseProgress(e.payload.text);
        if (p) setProgress(p);
        else {
          setStep(e.payload.text);
          setProgress(null); // a new step: the last step's bar does not hang on
        }
      }),
      listen<{ ok: boolean; error: string | null }>("pn://setup-done", (e) => {
        setInstalling(false);
        setProgress(null);
        if (!e.payload.ok) setErr(e.payload.error || t("firstrun.engine.install"));
        load();
      }),
      listen<{ text: string }>("pn://bench-line", (e) => setBenchLines((l) => [...l, e.payload.text])),
      listen<{ ok: boolean; error: string | null }>("pn://bench-done", (e) => {
        setBenchBusy(false);
        if (!e.payload.ok) setErr(e.payload.error || t("firstrun.speed.title"));
        refreshChoice();
      }),
    ];
    return () => {
      subs.forEach((s) => s.then((f) => f()));
      clearInterval(tick);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const ctx: Ctx = {
    t, lang, setLang, ov, hasKey,
    saveKey: (key) =>
      invoke("pn_key_set", { key }).then(
        () => setHasKey(true),
        (e) => {
          report(e);
          throw e;
        },
      ),
    clearKey: () => invoke("pn_key_clear").then(() => setHasKey(false), report),
    choice,
    bench: { busy: benchBusy, lines: benchLines },
    measure: () => {
      setErr(null);
      setBenchLines([]);
      setBenchBusy(true);
      invoke("pn_bench").catch((e) => {
        setBenchBusy(false);
        report(e);
      });
    },
    install: { running: installing, step, progress },
    installEngine: () => {
      setErr(null);
      setStep(null);
      setInstalling(true);
      invoke("pn_setup").catch((e) => {
        setInstalling(false);
        report(e);
      });
    },
    reload: load,
    recent, title, setTitle, meLang, setMeLang,
    startCall: () => {
      setErr(null);
      setLastFile(null);
      setNotes(null);
      setQuality(null);
      setAfterCall(false);
      setInCall(true);
      invoke("pn_call_start", { args: { title, meLang, uiLang: lang } }).catch((e) => {
        setInCall(false);
        report(e);
      });
    },
    openCall: (what) => invoke("pn_open_call", { what }).catch(report),
    call, now, ending,
    endCall: () => {
      setEnding(true);
      invoke("pn_call_stop").catch((e) => {
        setEnding(false);
        report(e);
      });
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
          (e) => { report(e); setUpdBusy(false); },
        );
      },
      install: () => {
        setUpdBusy(true);
        invoke("pn_update_install").catch((e) => { report(e); setUpdBusy(false); });
      },
    },
    report,
  };

  let body;
  if (!flow.done) {
    body = <FirstRun key="first" c={ctx} step={flow.step} setStep={(n) => setFlow({ ...flow, step: n })} finish={() => setFlow({ done: true, step: 0 })} />;
  } else if (inCall) {
    body = <CallScreen key="call" c={ctx} />;
  } else if (afterCall) {
    body = <AfterCall key="after" c={ctx} home={() => setAfterCall(false)} />;
  } else if (notesId) {
    body = <NotesScreen key={`notes-${notesId}`} c={ctx} id={notesId} back={() => setNotesId(null)} />;
  } else if (screen === "settings") {
    body = <Settings key="settings" c={ctx} />;
  } else {
    body = <Home key="home" c={ctx} openNotes={setNotesId} goSettings={() => setScreen("settings")} />;
  }

  const showNav = flow.done && !inCall && !afterCall;
  return (
    <div className="shell">
      <header className="top">
        <span className="brand">{ov?.line.productName ?? "Pacenote"}</span>
        {showNav && (
          <nav aria-label={t("nav.label")}>
            <button aria-current={screen === "home" && !notesId ? "page" : undefined} onClick={() => { setNotesId(null); setScreen("home"); }}>{t("nav.home")}</button>
            <button aria-current={screen === "settings" ? "page" : undefined} onClick={() => { setNotesId(null); setScreen("settings"); }}>{t("nav.settings")}</button>
          </nav>
        )}
      </header>
      {err && <p className="banner bad" role="alert">{err} <button onClick={() => setErr(null)} aria-label={t("app.cancel")}>x</button></p>}
      {body}
    </div>
  );
}
