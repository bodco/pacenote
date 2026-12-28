// W12 (slice 5): Settings > Pacenote account (sign in with email and password, a new account with the emailed code,
// a forgotten password, the two-step code), the plan and what it keeps closed, how the AI is reached, and a short
// note on Home. The password lives only in its field and in the one request; it is never kept.
import { useEffect, useRef, useState } from "react";
import { forgetRights, rememberRights, type GateRights } from "./gate";
import { openPlans } from "./plans";
import { account, accountChanged, googleInBuild, googleSignIn, formatCode, lockedShown, signedIn, tipsLocked, type AiWay, type Answer, type AccountError, type Rights } from "./account";
import { optional } from "./optional";
import { action, track } from "./screenview";
import type { T } from "./i18n";
import { usePageTimer } from "./pagetimer";
import { LockRow, TwoFactorSection, UnlockPanel } from "./twofactor";

type Mode = "signIn" | "signUp" | "code" | "forgot" | "reset" | "twoFactor" | "link";

function ErrorLine({ t, e }: { t: T; e: AccountError | null }) {
  if (!e) return null;
  return <p className="error" role="alert" data-testid="account-error">{t(e.key, e.args)}</p>;
}

/** W15 (parity G6): the web console in its own window, signed in with this computer's session (a one-time link). */
function ConsoleButton({ t, runs }: { t: T; runs: boolean }) {
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const open = () => {
    setBusy(true);
    setWhy("");
    action("open_console"); // G7: from the screen on show (AnalyticsTracker.lastScreen)
    optional<{ opened?: boolean; signed_in?: boolean; console_error?: { key: string; args?: Record<string, string | number> } }>("pn_console_open", { next: null }).then(
      (r) => {
        if (!r.available) return;
        const v = r.value;
        if (v.console_error) setWhy(t(v.console_error.key, v.console_error.args));
        else if (v.signed_in === false) setWhy(t("console.err.signIn"));
      },
      (e) => setWhy(t("console.failed") + ": " + String(e)),
    ).finally(() => setBusy(false));
  };
  return (
    <div data-testid="console">
      <p className="muted">{t(runs ? "accountWin.consoleNote" : "accountWin.consoleNoteMe")}</p>
      <button type="button" disabled={busy} onClick={open}>{busy ? t("console.opening") : t("console.tab")}</button>
      {why && <p className="error" role="alert" data-testid="console-error">{why}</p>}
    </div>
  );
}

/** G7: the sign-in requests whose failure is a signin_failed event. */
const SIGN_IN_OPS = ["login", "two_factor", "verify", "reset", "resend", "register", "forgot", "google", "google_link"];
const FAIL_REASONS = ["invalid_credentials", "locked", "code_limit", "resend_wait", "invalid_code", "code_expired", "weak_password",
  "invalid_email", "undeliverable", "email_signin_off", "link_expired", "email_taken", "google_reauth", "last_method",
  "email_mismatch", "google_taken", "link_required"];

/** PacenoteServer.failureCode: the server's type from the catalog's closed list, else the status class; a check
 * on this PC (no status, no type) is no failure of the server and sends nothing. */
export function failureReason(e: AccountError | undefined): string | null {
  if (!e) return null;
  if (FAIL_REASONS.includes(e.type)) return e.type;
  if (e.key === "account.err.network") return "network";
  if (e.status >= 500) return "server_5xx";
  if (e.status >= 400) return "server_4xx";
  return null;
}

function RightsView({ t, r, offline }: { t: T; r: Rights; offline: boolean }) {
  const locked = lockedShown(r);
  return (
    <div data-testid="account-rights">
      {r.plan && <p>{t("account.plan", { plan: r.plan })}{r.trial_days_left !== null ? ` ${t("account.trial", { n: r.trial_days_left })}` : ""}</p>}
      {r.basis === "stale" && <p className="muted">{t("account.stale", { n: r.stale_days })}</p>}
      {r.basis === "soloFallback" && <p className="muted">{t("account.fallback")}</p>}
      {offline && <p className="muted">{t("account.offline")}</p>}
      {locked.length > 0 && <p>{t("account.locked", { list: locked.map((m) => t(`account.module.${m}`)).join(", ") })}</p>}
      {r.basis !== "signedOut" && (
        <p><button type="button" title={t("plans.compare.help")} onClick={() => openPlans({ from: "account" })} data-testid="compare-plans">{t("plans.compare")}</button></p>
      )}
    </div>
  );
}

export function AiWayLine({ t }: { t: T }) {
  const [way, setWay] = useState<AiWay | null>(null);
  useEffect(() => {
    optional<AiWay>("pn_ai_way").then((r) => r.available && setWay(r.value), () => {});
  }, []);
  if (!way) return null;
  return <p className={way.route === "none" ? "note" : "muted"} data-testid="ai-way">{t(`account.ai.${way.route}`)}</p>;
}

/** W15 (D17, PB-190): the Mac's CallReadyBanner before a call. With no AI way (no key, no Claude Code) the call is
 *  recorded and transcribed only; Connect AI opens Settings. Read again every 5 s, as the Mac does. */
export function ReadyBanner({ t, goSettings }: { t: T; goSettings: () => void }) {
  const [way, setWay] = useState<AiWay | null>(null);
  // W15 (H14a): a page timer, slower on battery and paused while the window is hidden
  usePageTimer(() => { optional<AiWay>("pn_ai_way").then((r) => { if (r.available) setWay(r.value); }, () => {}); }, 5000);
  if (way?.route !== "none") return null;
  return (
    <section className="card note" role="status" aria-labelledby="h-ready" data-testid="ready-transcript">
      <h2 id="h-ready">{t("ready.transcript.title")}</h2>
      <p>{t("ready.transcript.no_ai")}</p>
      <button type="button" onClick={goSettings}>{t("ready.connectAI")}</button>
    </section>
  );
}

/** `gated`: the card on the sign-in screen (PB-445), without the line on how the AI is reached (a setting). */
export function AccountCard({ t, lang, gated = false }: { t: T; lang: string; gated?: boolean }) {
  const [state, setState] = useState<Answer | null | undefined>(undefined); // undefined: loading, null: not in this build
  const [mode, setMode] = useState<Mode>("signIn");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [pending, setPending] = useState<{ id: string; resendIn: number }>({ id: "", resendIn: 0 });
  // G7: how the sign-in began, so a two-step code after Continue with Google still says method google
  const began = useRef<"google" | "password">("password");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<AccountError | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  // G1: Continue with Google, as on the Mac (the browser; a password account joins with its password)
  const [google, setGoogle] = useState(false);
  const [googleWait, setGoogleWait] = useState(false);
  const [link, setLink] = useState<{ id: string; email: string; until: number } | null>(null);
  useEffect(() => {
    Promise.all([googleInBuild(), account({ op: "methods" })]).then(([inBuild, m]) => setGoogle(inBuild && m?.google !== false), () => {});
  }, []);

  const load = () => account({ op: "status" }).then((a) => { if (a?.rights) rememberRights(a.rights as GateRights); setState(a); }, (e) => { setState({ ok: false }); setErr({ key: "account.err.server", args: { code: 0, msg: String(e) }, type: "", status: 0 }); });
  useEffect(() => { load(); }, []);
  // The first answer is what the other cards already read for themselves; every later change is news to them.
  const who = state ? (state.signed_in && state.account ? state.account.email : "") : null;
  const known = useRef<string | null>(null);
  useEffect(() => {
    if (who === null || who === known.current) return;
    if (known.current !== null) accountChanged();
    known.current = who;
  }, [who]);

  if (state === undefined) return <section className="card"><h2>{t("account.title")}</h2><p className="muted">{t("account.loading")}</p></section>;
  if (state === null) return null; // a build without pn_account

  const send = (req: Record<string, unknown>, after?: (a: Answer) => void) => handle(() => account(req), after, req);
  // `req` is the op sent (G7 sign-in events); Continue with Google passes { op: "google" }
  const handle = async (ask: () => Promise<Answer | null>, after?: (a: Answer) => void, req: Record<string, unknown> = {}) => {
    setBusy(true);
    setErr(null);
    setInfo(null);
    try {
      const a = await ask();
      if (!a) return;
      if (a.cancelled) return;
      if (a.link) {
        setLink({ id: a.link.id, email: a.link.email, until: Date.now() + a.link.expires_in * 1000 });
        setEmail(a.link.email);
        setPassword("");
        setMode("link");
        return;
      }
      if (!a.ok) {
        const why = failureReason(a.error);
        if (SIGN_IN_OPS.includes(String(req.op)) && why) track("signin_failed", { reason: why });
        setErr(a.error ?? null);
        return;
      }
      if (req.op === "register" && a.signup_id) track("signup_started", {});
      if (req.op !== "two_factor") began.current = req.op === "google" || req.op === "google_link" ? "google" : "password";
      if (a.two_factor) {
        setPending({ id: a.two_factor.challenge_id, resendIn: 0 });
        setCode("");
        setMode("twoFactor");
        return;
      }
      if (signedIn(a)) {
        // G7 (PacenoteAccount.adopt): sign_in with its method, never the address
        const method = req.op === "two_factor" ? began.current : req.op === "google" || req.op === "google_link" ? "google" : "password";
        track("sign_in", req.op === "verify" ? { method, new_account: true } : { method });
        if (req.op === "reset") track("password_reset_done", {});
        setPassword("");
        setCode("");
        if (a.rights) rememberRights(a.rights as GateRights);
        setState({ ...a, signed_in: true });
        setLink(null);
        setMode("signIn");
        return;
      }
      after?.(a);
    } catch (e) {
      setErr({ key: "account.err.server", args: { code: 0, msg: String(e) }, type: "", status: 0 });
    } finally {
      setBusy(false);
    }
  };

  if (state.signed_in && state.account) {
    const a = state.account;
    return (
      <section className="card" aria-labelledby="h-account" data-testid="account-card">
        <h2 id="h-account">{t("account.title")}</h2>
        <p>{t("account.signedInAs", { who: a.name ? `${a.name} (${a.email})` : a.email })}</p>
        {state.rights && <RightsView t={t} r={state.rights} offline={!!state.offline} />}
        <AiWayLine t={t} />
        {!state.offline && <ConsoleButton t={t} runs={(a.orgs ?? []).some((g) => g.manages)} />}
        {!state.offline && <TwoFactorSection t={t} lang={lang} email={a.email} />}
        <LockRow t={t} />
        <ErrorLine t={t} e={err} />
        <button disabled={busy} onClick={() => { track("sign_out", {}); send({ op: "logout" }, (x) => { forgetRights(); setState({ ok: true, signed_in: false, rights: x.rights }); }); }}>{t("account.signOut")}</button>
      </section>
    );
  }

  const field = (label: string, value: string, set: (s: string) => void, type = "text", auto = "off") => (
    <label className="field">
      {label}
      <input type={type} value={value} autoComplete={auto} onChange={(e) => set(e.target.value)} />
    </label>
  );
  const afterCode = (idKey: "signup_id" | "reset_id", next: Mode) => (a: Answer) => {
    setPending({ id: String(a[idKey] ?? ""), resendIn: a.resend_in ?? 60 });
    setCode("");
    setMode(next);
    setInfo(t("account.codeSent", { email }));
  };

  // W15 (G2): the saved sign-in waits for Windows Hello
  const locked = (state as { locked?: boolean; email?: string }).locked ? String((state as { email?: string }).email ?? "") : null;
  let form;
  const continueWithGoogle = () => {
    setGoogleWait(true);
    handle(() => googleSignIn(email.trim() || null), undefined, { op: "google" }).finally(() => setGoogleWait(false));
  };
  const googleRow = google && (
    <div className="google-signin" data-testid="google-signin">
      {googleWait ? (
        <p aria-live="polite">{t("account.google.waiting")}{" "}
          <button type="button" className="link" onClick={() => { optional("pn_account_google_cancel").catch(() => {}); }}>{t("account.google.cancel")}</button>
        </p>
      ) : (
        <>
          <button type="button" className="primary" disabled={busy} onClick={continueWithGoogle}>{t("account.google")}</button>
          <p className="muted">{t("account.google.sub")}</p>
        </>
      )}
    </div>
  );
  if (mode === "link" && link) {
    const expired = () => Date.now() > link.until;
    form = (
      <form data-testid="google-link" onSubmit={(e) => {
        e.preventDefault();
        if (expired()) { setLink(null); setMode("signIn"); setErr({ key: "account.err.linkExpired", args: {}, type: "", status: 0 }); return; }
        send({ op: "google_link", link_id: link.id, email: link.email, password });
      }}>
        <h3>{t("account.link.title")}</h3>
        <p>{t("account.link.body", { email: link.email })}</p>
        {field(t("account.password"), password, setPassword, "password", "current-password")}
        <div className="row">
          <button type="submit" className="primary" disabled={busy || !password}>{t("account.link.submit")}</button>
          <button type="button" className="link" onClick={() => { setLink(null); setPassword(""); setMode("signIn"); }}>{t("account.toSignIn")}</button>
        </div>
      </form>
    );
  } else if (mode === "signIn") {
    form = (
      <form onSubmit={(e) => { e.preventDefault(); send({ op: "login", email, password }); }}>
        {field(t("account.email"), email, setEmail, "email", "username")}
        {field(t("account.password"), password, setPassword, "password", "current-password")}
        <div className="row">
          <button type="submit" className="primary" disabled={busy || !email.trim() || !password}>{t("account.signIn")}</button>
          <button type="button" className="link" onClick={() => { setErr(null); setMode("signUp"); }}>{t("account.toSignUp")}</button>
          <button type="button" className="link" onClick={() => { setErr(null); setMode("forgot"); }}>{t("account.toForgot")}</button>
        </div>
      </form>
    );
  } else if (mode === "signUp") {
    form = (
      <form onSubmit={(e) => { e.preventDefault(); send({ op: "register", email, password, name, locale: lang }, afterCode("signup_id", "code")); }}>
        {field(t("account.name"), name, setName, "text", "name")}
        {field(t("account.email"), email, setEmail, "email", "username")}
        {field(t("account.newPassword"), password, setPassword, "password", "new-password")}
        <p className="muted">{t("account.passwordRule")}</p>
        <div className="row">
          <button type="submit" className="primary" disabled={busy || !email.trim() || !password}>{t("account.create")}</button>
          <button type="button" className="link" onClick={() => setMode("signIn")}>{t("account.toSignIn")}</button>
        </div>
      </form>
    );
  } else if (mode === "code" || mode === "twoFactor") {
    const n = mode === "code" ? 8 : 6;
    form = (
      <form onSubmit={(e) => {
        e.preventDefault();
        send(mode === "code" ? { op: "verify", signup_id: pending.id, code, email } : { op: "two_factor", challenge_id: pending.id, code, email });
      }}>
        <p>{mode === "code" ? t("account.codePrompt", { email }) : t("account.twoFactorPrompt")}</p>
        {field(t("account.code"), mode === "code" ? formatCode(code, n) : code, setCode, "text", "one-time-code")}
        <div className="row">
          <button type="submit" className="primary" disabled={busy || code.replace(/\s/g, "").length < (mode === "code" ? n : 6)}>{t("account.confirm")}</button>
          {mode === "code" && <button type="button" disabled={busy} onClick={() => send({ op: "resend", signup_id: pending.id }, () => setInfo(t("account.codeSent", { email })))}>{t("account.resend")}</button>}
          <button type="button" className="link" onClick={() => setMode("signIn")}>{t("account.toSignIn")}</button>
        </div>
      </form>
    );
  } else if (mode === "forgot") {
    form = (
      <form onSubmit={(e) => { e.preventDefault(); send({ op: "forgot", email, locale: lang }, afterCode("reset_id", "reset")); }}>
        {field(t("account.email"), email, setEmail, "email", "username")}
        <div className="row">
          <button type="submit" className="primary" disabled={busy || !email.trim()}>{t("account.sendCode")}</button>
          <button type="button" className="link" onClick={() => setMode("signIn")}>{t("account.toSignIn")}</button>
        </div>
      </form>
    );
  } else {
    form = (
      <form onSubmit={(e) => { e.preventDefault(); send({ op: "reset", reset_id: pending.id, code, new_password: password, email }); }}>
        <p>{t("account.codePrompt", { email })}</p>
        {field(t("account.code"), formatCode(code), setCode, "text", "one-time-code")}
        {field(t("account.newPassword"), password, setPassword, "password", "new-password")}
        <div className="row">
          <button type="submit" className="primary" disabled={busy || code.replace(/\D/g, "").length < 8 || !password}>{t("account.setPassword")}</button>
          <button type="button" className="link" onClick={() => setMode("signIn")}>{t("account.toSignIn")}</button>
        </div>
      </form>
    );
  }

  return (
    <section className="card" aria-labelledby="h-account" data-testid="account-card">
      <h2 id="h-account">{t("account.title")}</h2>
      <p className="muted">{t("account.why")}</p>
      {locked !== null && <UnlockPanel t={t} email={locked} onUnlocked={load} />}
      {info && <p aria-live="polite">{info}</p>}
      <ErrorLine t={t} e={err} />
      {mode === "signIn" && googleRow}
      {form}
      {!gated && <AiWayLine t={t} />}
    </section>
  );
}

/** Home: one line when the account needs a look (signed out, or the plan keeps live tips closed). */
export function AccountNote({ t, goSettings }: { t: T; goSettings: () => void }) {
  const [a, setA] = useState<Answer | null>(null);
  useEffect(() => {
    account({ op: "rights" }).then(setA, () => {});
  }, []);
  if (!a?.ok || !a.rights) return null;
  const key = a.rights.basis === "signedOut" ? "account.home.signIn" : tipsLocked(a.rights) ? "account.home.locked" : null;
  if (!key) return null;
  return (
    <p className="note" data-testid="account-note">
      {t(key)} <button type="button" className="link" onClick={goSettings}>{t("nav.settings")}</button>
    </p>
  );
}
