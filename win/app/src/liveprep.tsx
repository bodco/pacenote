// W13 (parity B15, rules/live_prep.yaml): Prepare now / Prepare again during the call. Only a click starts it. The
// core refreshes the call's Meeting Sheet with the transcript so far as a source and lays the new brief, cards and
// facts into the call (the old brief kept as .brief.prev.md); recording and tips keep going meanwhile. A failure
// keeps the call's previous sheet.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { action } from "./screenview";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { fromResult, prepBaseFor, setPrepared, usePrepared } from "./prep";
import { progressText, type PrepResult } from "./sheet";
import { allow } from "./gate";

export function LivePrep({ c }: { c: Ctx }) {
  const { t } = c;
  const prepared = usePrepared();
  const title = c.call?.title || c.title;
  const base = prepBaseFor(title, prepared);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<{ stage?: string; progress?: number } | null>(null);
  const [correction, setCorrection] = useState("");
  const [failed, setFailed] = useState<string | null>(null);
  const [madeAt, setMadeAt] = useState<string | null>(null);
  useEffect(() => {
    const sub = listen<{ stage?: string; progress?: number }>("pn://prep-line", (e) => setStep(e.payload));
    return () => { sub.then((f) => f()); };
  }, []);
  const run = () => {
    setBusy(true);
    setFailed(null);
    setStep(null);
    const args: Record<string, unknown> = { title, languages: [c.meLang], context: "", live: true, mode: "quick" };
    if (base) args.base = base;
    if (correction.trim()) args.correction = correction.trim();
    action(base ? "prepare_again" : "prepare", "home"); // G7: Prepare now or again during the call
    allow("meeting_sheet").then((ok) => ok ? invoke<PrepResult>("pn_prepare", { args }) : Promise.reject(null)).then((r) => {
      setBusy(false);
      if (r.prepared) {
        setPrepared(fromResult(r, title));
        setMadeAt(new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
        setCorrection("");
      } else setFailed(t(r.key || "prep.err.other"));
    }, (e) => { setBusy(false); if (e !== null) setFailed(String(e)); });
  };
  return (
    <section className="card" aria-labelledby="h-live-prep" data-testid="live-prep">
      <h2 id="h-live-prep">{t("liveprep.title")}</h2>
      {busy ? (
        <p className="muted" aria-live="polite" data-testid="live-prep-step">{progressText(t, step)}. {t("liveprep.running")}</p>
      ) : base ? (
        <p className="muted">{madeAt ? t("liveprep.readyAt", { time: madeAt }) : t("liveprep.ready")}</p>
      ) : (
        <p className="muted">{t("liveprep.none")}</p>
      )}
      <textarea aria-label={t("liveprep.correction")} placeholder={t("liveprep.correctionPlaceholder")} rows={2} value={correction}
        disabled={busy} onChange={(e) => setCorrection(e.target.value)} />
      <button type="button" disabled={busy || !c.aiReady} onClick={run}>{base ? t("liveprep.again") : t("liveprep.now")}</button>
      {failed && <p className="warn" role="alert" data-testid="live-prep-failed">{t("liveprep.failed", { err: failed })}</p>}
    </section>
  );
}
