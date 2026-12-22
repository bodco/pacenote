// W15 (parity E5): the Pacenote browser in Prepare, the Mac's PacenoteBrowser. Open a page in Pacenote's own window
// (private: the session ends with the window, nothing is signed in for you), then Add this page to sources: the shell
// reads it by the core's plan (a LinkedIn profile offers its detail pages), the core saves it into the call's folder
// with emails and phone numbers removed, and it joins the sources as a stored page.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import type { Source } from "./sheet";

type Plan = { start: string; kind: string; offers_sections: boolean; sections?: string[]; steps: { url: string; section: string | null }[] };
type Step = { phase: string; s?: number; n?: number; total?: number };
const ERRORS = ["bad_address", "closed", "call_running", "read", "timeout"];

export function BrowserSources({ c, links, onPage }: { c: Ctx; links: string[]; onPage: (s: Source) => void }) {
  const { t } = c;
  const [addr, setAddr] = useState("");
  const [open, setOpen] = useState(false);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<Step | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    const sub = listen<Step>("pn://browser", (e) => setStep(e.payload));
    return () => { sub.then((f) => f()); };
  }, []);
  const err = (e: unknown) => {
    const k = String(e);
    setBusy(false);
    setStep(null);
    setMsg(ERRORS.includes(k) ? t(`browser.err.${k}`) : k === "cancelled" ? null : k);
  };
  const go = () => {
    const u = (addr || links[0] || "").trim();
    if (!u) return;
    setMsg(null);
    invoke<{ url: string }>("pn_browser", { op: "open", url: u }).then((r) => { setOpen(true); setAddr(r.url); }, err);
  };
  const capture = (sections: string[]) => {
    setBusy(true);
    setPlan(null);
    invoke("pn_browser", { op: "capture", sections })
      .then(() => invoke<{ source: Source & { empty?: boolean } }>("pn_sheet", { cmd: "capture", req: { title: c.title } }))
      .then((r) => {
        setBusy(false);
        setStep(null);
        if (r.source.empty) return setMsg(t("browser.empty"));
        onPage(r.source);
        setMsg(t("browser.added", { title: r.source.title || r.source.uri || "" }));
      }, err);
  };
  const add = () => {
    setMsg(null);
    invoke<{ open: boolean; url: string | null; plan?: Plan | null }>("pn_browser", { op: "state" }).then((r) => {
      if (!r.url || !r.plan) { setOpen(r.open); return setMsg(t("browser.err.closed")); }
      if (r.plan.offers_sections) { setPlan(r.plan); setTicked(r.plan.sections ?? []); return; }
      capture([]);
    }, err);
  };
  const stepText = step && (step.phase === "pausing" ? t("browser.step.pausing", { s: step.s ?? 0, n: step.n ?? 1, total: step.total ?? 1 })
    : t(`browser.step.${step.phase}`, { n: step.n ?? 1, total: step.total ?? 1 }));
  return (
    <div className="browser" data-testid="browser">
      <form className="row" onSubmit={(e) => { e.preventDefault(); go(); }}>
        <input className="grow" aria-label={t("browser.address")} placeholder={links[0] ?? t("browser.placeholder")} value={addr}
          disabled={busy} onChange={(e) => setAddr(e.target.value)} />
        <button type="submit" disabled={busy || c.inCall || !(addr.trim() || links[0])}>{t("browser.open")}</button>
        {open && <button type="button" disabled={busy || c.inCall || !c.title.trim()} onClick={add}>{t("browser.add")}</button>}
        {busy && <button type="button" onClick={() => { invoke("pn_browser", { op: "cancel" }).catch(() => {}); }}>{t("common.cancel")}</button>}
      </form>
      {plan && (
        <div className="note" data-testid="browser-plan">
          <p>{t("browser.plan")}</p>
          {(plan.sections ?? []).map((s) => (
            <label key={s} className="check">
              <input type="checkbox" checked={ticked.includes(s)} onChange={(e) => setTicked(e.target.checked ? [...ticked, s] : ticked.filter((x) => x !== s))} />
              {t(`browser.section.${s}`)}
            </label>
          ))}
          <p className="row">
            <button type="button" className="primary" onClick={() => capture(ticked)}>{t("browser.start")}</button>
            <button type="button" onClick={() => setPlan(null)}>{t("common.cancel")}</button>
          </p>
        </div>
      )}
      {busy && stepText && <p className="muted" aria-live="polite" data-testid="browser-step">{stepText}</p>}
      {msg && <p aria-live="polite" data-testid="browser-msg">{msg}</p>}
      <p className="muted">{t("browser.note")}</p>
    </div>
  );
}
