// PB-445: the sign-in screen, the whole window while the sign-in gate is closed (the Mac's SignInWindow, PB-443).
// It holds the same account card as the account section (sign in, a new account with the emailed code, two-step
// sign-in, the password reset, Continue with Google and the Windows Hello unlock), and nothing with calls, tasks,
// search, projects or settings: no navigation, no notices, no toasts. The account steps run on the speech engine's
// Python, so a first run installs the engine here first (pn_setup, open signed out); the rest of the first-run guide
// comes after the sign-in.
import { useEffect, useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { initialLang, translator } from "./i18n";
import { optional } from "./optional";
import { AccountCard } from "./accountview";
import { EngineInstall, ProblemText } from "./screens";
import { followSystemMode } from "./w15settings";
import { addRawLine, parseProgress, stepLine, type Progress } from "./setup";
import type { Overview } from "./ctx";
import type { Decision } from "./signingate";

/** How long "Opening Pacenote..." stands alone before the screen says what it waits for. */
const WAIT_SAYS_MS = 10_000;

export function SignInScreen({ decision }: { decision: Decision | undefined }) {
  const lang = useMemo(initialLang, []);
  const t = useMemo(() => translator(lang), [lang]);
  // null: not answered yet; "failed": the overview failed, and the account card shows as before (nobody locked out)
  const [ov, setOv] = useState<Overview | null | "failed">(null);
  const [installing, setInstalling] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [installErr, setInstallErr] = useState<string | null>(null);
  const [waitLong, setWaitLong] = useState(false);
  const load = () => { invoke<Overview>("pn_overview").then((o) => setOv(o), () => setOv("failed")); };
  useEffect(() => {
    document.documentElement.lang = lang;
    optional("pn_set_lang", { lang }).catch(() => {});
    followSystemMode();
    load();
  }, [lang]);
  useEffect(() => {
    const subs = [
      listen<{ text: string }>("pn://setup-line", (e) => {
        const p = parseProgress(e.payload.text);
        if (p) setProgress(p);
        else {
          setLines((l) => addRawLine(l, e.payload.text));
          if (stepLine(e.payload.text)) {
            setStep(e.payload.text);
            setProgress(null);
          }
        }
      }),
      listen<{ ok: boolean; error: string | null }>("pn://setup-done", (e) => {
        setInstalling(false);
        setProgress(null);
        if (!e.payload.ok) setInstallErr(e.payload.error ?? "");
        load();
      }),
    ];
    return () => { subs.forEach((s) => s.then((f) => f())); };
  }, []);
  useEffect(() => {
    setWaitLong(false);
    if (decision !== "wait" && decision !== undefined) return;
    const h = setTimeout(() => setWaitLong(true), WAIT_SAYS_MS);
    return () => clearTimeout(h);
  }, [decision]);
  const view = ov === "failed" ? null : ov;
  const line = view?.line;
  // a first run: no engine yet, so no account step can run; the install comes first
  const engineFirst = !!view && !view.core && view.setup?.ready === false;
  const installEngine = () => {
    setInstallErr(null);
    setStep(null);
    setLines([]);
    setInstalling(true);
    invoke("pn_setup").catch((e) => {
      setInstalling(false);
      setInstallErr(e == null ? "" : String(e));
    });
  };
  return (
    <div className="shell" data-testid="signin-screen">
      <header className="top">
        <span className="brand">{line?.productName ?? "Pacenote"}</span>
        {line?.badge && <span className="badge" data-testid="variant-badge">{line.badge}</span>}
      </header>
      <section className="card" aria-labelledby="h-signin">
        <h1 id="h-signin">{t("gate.title")}</h1>
        <p className="muted">{t("signin.intro")}</p>
      </section>
      {decision !== "signIn" ? (
        <>
          <p className="muted" aria-live="polite" data-testid="signin-wait">{t("signin.waiting")}</p>
          {waitLong && <p className="muted" data-testid="signin-wait-long">{t("signin.waitingLong")}</p>}
        </>
      ) : ov === null ? null : engineFirst ? (
        <section className="card" aria-labelledby="h-signin-engine" data-testid="signin-engine">
          <h2 id="h-signin-engine">{t("firstrun.engine.title")}</h2>
          <p className="muted">{t("signin.engine")}</p>
          {installErr !== null && <ProblemText t={t} what="problem.install" detail={installErr} testId="signin-install-error" />}
          <EngineInstall c={{ t, ov: view, install: { running: installing, step, progress, lines }, installEngine }} />
        </section>
      ) : (
        <AccountCard t={t} lang={lang} gated />
      )}
    </div>
  );
}
