// W15 (parity G2): Settings > Pacenote account > Two-factor sign-in (the Mac's TwoFactorSettings) and "Ask for
// Windows Hello before the saved session" (the Mac's Touch ID lock). The requests are the core's pn_account ops
// two_factor_*; the lock is the shell's pn_account_lock (hello.rs). The secret and the recovery codes live only in this
// page's state while a step is open; they are never kept or logged.
import { useEffect, useState } from "react";
import { account, type AccountError, type Answer } from "./account";
import { optional } from "./optional";
import type { T } from "./i18n";

export type TwoFactorState = { enabled: boolean; required: boolean; offer: boolean; recovery_left: number | null; enabled_at: string | null; prompt: "none" | "offer" | "required" };
type Setup = { setup_id: string; otpauth_uri: string; secret: string; secret_grouped: string };
type Change = "on" | "replace" | "regenerate" | "off";
type Step =
  | { kind: "idle" }
  | { kind: "proof"; change: Change }
  | { kind: "setup"; change: Change; setup: Setup }
  | { kind: "codes"; codes: string[]; saved: boolean }
  | { kind: "done"; text: string };

type TFAnswer = Answer & { two_factor?: TwoFactorState | null; setup?: Setup; recovery_codes?: string[] };

/** The status line under the heading, as TwoFactorSettings.statusLine. */
export function statusLine(t: T, s: TwoFactorState, lang: string): string {
  if (s.prompt === "required" && !s.enabled) return t("account.2fa.required");
  if (s.offer && !s.enabled) return t("account.2fa.offer");
  if (!s.enabled) return t("account.2fa.offLine");
  if (!s.enabled_at) return t("account.2fa.onNoDate");
  const d = new Date(s.enabled_at);
  if (isNaN(d.getTime())) return t("account.2fa.onNoDate");
  return t("account.2fa.onLine", { when: d.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { dateStyle: "medium" }) });
}

/** The recovery codes file, as the Mac's Download: a head line, the note, a blank line, one code per line. */
export function codesFile(t: T, email: string, codes: string[]): string {
  return [t("account.2fa.file.head", { email }), t("account.2fa.file.note"), "", ...codes].join("\n") + "\n";
}

export function TwoFactorSection({ t, lang, email }: { t: T; lang: string; email: string }) {
  const [tf, setTf] = useState<TwoFactorState | null | undefined>(undefined);
  const [step, setStep] = useState<Step>({ kind: "idle" });
  const [field, setField] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<AccountError | null>(null);

  useEffect(() => {
    account({ op: "two_factor_status" }).then((a) => setTf(a?.ok ? ((a as TFAnswer).two_factor ?? null) : null), () => setTf(null));
  }, []);
  if (!tf) return null; // loading, or the server has no two-factor sign-in

  const run = async (req: Record<string, unknown>, then: (a: TFAnswer) => void) => {
    setBusy(true);
    setErr(null);
    try {
      const a = (await account(req)) as TFAnswer | null;
      if (!a) return;
      if (!a.ok) { setErr(a.error ?? null); return; }
      if (a.two_factor !== undefined && a.two_factor !== null) setTf(a.two_factor);
      then(a);
    } catch (e) {
      setErr({ key: "account.err.server", args: { code: 0, msg: String(e) }, type: "", status: 0 });
    } finally {
      setBusy(false);
    }
  };
  const begin = (change: Change) => {
    setField("");
    setErr(null);
    if (change === "on") run({ op: "two_factor_setup" }, (a) => a.setup && setStep({ kind: "setup", change, setup: a.setup }));
    else setStep({ kind: "proof", change });
  };
  const withProof = (change: Change) => {
    const proof = field;
    if (change === "replace") run({ op: "two_factor_setup", proof, replace: true }, (a) => { setField(""); a.setup && setStep({ kind: "setup", change, setup: a.setup }); });
    else if (change === "regenerate") run({ op: "two_factor_recovery", proof }, (a) => { setField(""); setStep({ kind: "codes", codes: a.recovery_codes ?? [], saved: false }); });
    else run({ op: "two_factor_off", proof }, () => { setField(""); setStep({ kind: "done", text: t("account.2fa.done.off") }); });
  };
  const confirm = (s: Extract<Step, { kind: "setup" }>) =>
    run({ op: "two_factor_confirm", setup_id: s.setup.setup_id, code: field }, (a) => {
      setField("");
      const codes = a.recovery_codes ?? [];
      if (s.change === "replace") setStep({ kind: "done", text: t("account.2fa.done.replace") });
      else if (codes.length) setStep({ kind: "codes", codes, saved: false });
      else setStep({ kind: "done", text: t("account.2fa.done.noCodes") });
    });
  const cancel = () => { setStep({ kind: "idle" }); setField(""); setErr(null); };
  const errLine = err && <p className="error" role="alert" data-testid="tf-error">{t(err.key, err.args)}</p>;

  let body;
  if (step.kind === "proof") {
    body = (
      <div data-testid="tf-proof">
        <p>{t(step.change === "off" ? "account.2fa.proof.off" : "account.2fa.proof")}</p>
        {step.change === "replace" && <p className="muted">{t("account.2fa.replace.note")}</p>}
        <label className="field">{t("account.2fa.proof.field")}<input value={field} autoComplete="one-time-code" onChange={(e) => setField(e.target.value)} /></label>
        {errLine}
        <button type="button" disabled={busy || !field.trim()} onClick={() => withProof(step.change)}>{t(step.change === "off" ? "account.2fa.off" : "common.continue")}</button>
        <button type="button" disabled={busy} onClick={cancel}>{t("common.cancel")}</button>
      </div>
    );
  } else if (step.kind === "setup") {
    body = (
      <div data-testid="tf-setup">
        <p>{t("account.2fa.scan")}</p>
        <p><a href={step.setup.otpauth_uri} data-testid="tf-otpauth">{t("w15.2fa.openApp")}</a></p>
        <p className="muted">{t("account.2fa.key")}</p>
        <p><code data-testid="tf-secret" style={{ userSelect: "text" }}>{step.setup.secret_grouped}</code></p>
        <p className="muted">{t("account.2fa.key.type")}</p>
        <button type="button" onClick={() => navigator.clipboard?.writeText(step.setup.secret)}>{t("account.2fa.key.copy")}</button>
        <label className="field">{t("account.2fa.first")}<input value={field} inputMode="numeric" autoComplete="one-time-code" onChange={(e) => setField(e.target.value)} /></label>
        {errLine}
        <button type="button" disabled={busy || field.replace(/\D/g, "").length < 6} onClick={() => confirm(step)}>{t("account.2fa.confirm")}</button>
        <button type="button" disabled={busy} onClick={cancel}>{t("common.cancel")}</button>
      </div>
    );
  } else if (step.kind === "codes") {
    const s = step;
    const save = () => optional<string | null>("pn_recovery_codes_save", { text: codesFile(t, email, s.codes) }).then((r) => { if (r.available && r.value) setStep({ ...s, saved: true }); }, () => {});
    const copy = () => navigator.clipboard?.writeText(s.codes.join("\n")).then(() => setStep({ ...s, saved: true }), () => {});
    body = (
      <div data-testid="tf-codes">
        <p>{t("account.2fa.codes.intro")}</p>
        <ul className="codes" style={{ columns: 2, fontFamily: "monospace", userSelect: "text" }}>{s.codes.map((c) => <li key={c}>{c}</li>)}</ul>
        <button type="button" onClick={save}>{t("account.2fa.codes.download")}</button>
        <button type="button" onClick={copy}>{t("account.2fa.codes.copy")}</button>
        <label><input type="checkbox" checked={s.saved} onChange={(e) => setStep({ ...s, saved: e.target.checked })} /> {t("account.2fa.codes.saved")}</label>
        <button type="button" disabled={!s.saved} onClick={cancel}>{t("common.close")}</button>
      </div>
    );
  } else {
    body = (
      <div>
        {step.kind === "done" && <p role="status" data-testid="tf-done">{step.text}</p>}
        {errLine}
        {!tf.enabled && <button type="button" disabled={busy} onClick={() => begin("on")}>{t("account.2fa.on")}</button>}
        {tf.enabled && (
          <>
            {tf.recovery_left !== null && <p className="muted">{t("account.2fa.left", { n: tf.recovery_left })}</p>}
            <button type="button" disabled={busy} onClick={() => begin("replace")}>{t("account.2fa.replace")}</button>
            <button type="button" disabled={busy} onClick={() => begin("regenerate")}>{t("account.2fa.regenerate")}</button>
            {!tf.required && <button type="button" disabled={busy} onClick={() => begin("off")}>{t("account.2fa.off")}</button>}
          </>
        )}
        <p className="muted">{t("account.2fa.lost")}</p>
        <p className="muted">{t("account.2fa.googleNote")}</p>
      </div>
    );
  }
  return (
    <div data-testid="two-factor">
      <h3>{t("account.2fa.head")}</h3>
      <p>{statusLine(t, tf, lang)}</p>
      {body}
    </div>
  );
}

/** The switch "Ask for Windows Hello when Pacenote opens your account" (the Mac's lockRow). */
export function LockRow({ t }: { t: T }) {
  const [on, setOn] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  useEffect(() => {
    optional<{ on: boolean }>("pn_account_lock", { op: "get" }).then((r) => r.available && setOn(!!r.value.on), () => {});
  }, []);
  if (on === null) return null;
  const set = (v: boolean) => {
    setBusy(true);
    setWhy("");
    optional<{ ok: boolean; on?: boolean; cancelled?: boolean; error?: string }>("pn_account_lock", { op: "set", on: v }).then((r) => {
      if (!r.available) return;
      if (r.value.ok) setOn(!!r.value.on);
      else if (!r.value.cancelled) setWhy(r.value.error === "unavailable" ? t("w15.lock.unavailable") : String(r.value.error ?? ""));
    }, (e) => setWhy(String(e))).finally(() => setBusy(false));
  };
  return (
    <div data-testid="signin-lock">
      <label><input type="checkbox" checked={on} disabled={busy} onChange={(e) => set(e.target.checked)} /> {t("w15.lock.toggle")}</label>
      <p className="muted">{t("w15.lock.sub")}</p>
      {why && <p className="error" role="alert">{why}</p>}
    </div>
  );
}

/** The saved sign-in waits for Windows Hello (the Mac's unlock screen); signing in again below works too. */
export function UnlockPanel({ t, email, onUnlocked }: { t: T; email: string; onUnlocked: () => void }) {
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const unlock = () => {
    setBusy(true);
    setWhy("");
    optional<{ ok: boolean; cancelled?: boolean; error?: string }>("pn_account_lock", { op: "unlock" }).then((r) => {
      if (!r.available) return;
      if (r.value.ok) onUnlocked();
      else if (!r.value.cancelled) setWhy(r.value.error === "unavailable" ? t("w15.lock.unavailable") : String(r.value.error ?? ""));
    }, (e) => setWhy(String(e))).finally(() => setBusy(false));
  };
  return (
    <div data-testid="account-unlock">
      <p className="muted">{t("w15.lock.unlockSub")}</p>
      <button type="button" disabled={busy} onClick={unlock}>{t("auth.lock.unlock", { email })}</button>
      {why && <p className="error" role="alert">{why}</p>}
    </div>
  );
}
