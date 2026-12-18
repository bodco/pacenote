// W8 (parity D3/D6): "Prepare" in Start call. The shell runs the core's preparation on the Claude API key (the Mac's
// apiprep way); the brief is shown here and kept in the call's folder, and it joins the call started with this title.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { Markdown } from "./markdown";
import { prepBaseFor, setPrepared, stepText, usePrepared, type Prepared, type PrepStep } from "./prep";

export function PrepareCard({ c }: { c: Ctx }) {
  const { t } = c;
  const prepared = usePrepared();
  const [context, setContext] = useState("");
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<PrepStep | null>(null);

  useEffect(() => {
    const sub = listen<PrepStep>("pn://prep-line", (e) => setStep(e.payload));
    return () => { sub.then((f) => f()); };
  }, []);

  const canPrepare = !busy && !c.inCall && c.hasKey === true && c.title.trim().length > 0;
  const prepare = () => {
    setBusy(true);
    setStep(null);
    invoke<Prepared>("pn_prepare", { args: { title: c.title, meLang: c.meLang, context } }).then(
      (p) => { setPrepared(p); setBusy(false); },
      (e) => { setBusy(false); c.report("problem.prepare", e); },
    );
  };
  const joins = prepared && prepBaseFor(c.title, prepared) !== null;

  return (
    <section className="card" aria-labelledby="h-prep" data-testid="prepare">
      <h2 id="h-prep">{t("prep.title")}</h2>
      <textarea aria-label={t("prep.context")} placeholder={t("prep.contextPlaceholder")} rows={3} value={context}
        disabled={busy} onChange={(e) => setContext(e.target.value)} />
      <div className="row">
        <button type="button" disabled={!canPrepare} onClick={prepare}>{prepared ? t("prep.again") : t("prep.run")}</button>
        {busy && <span className="muted" aria-live="polite" data-testid="prep-step">{stepText(t, step)}</span>}
      </div>
      {c.hasKey === false && <p className="muted">{t("prep.needsKey")}</p>}
      {prepared && (
        <>
          <p className={joins ? "muted" : "note"} data-testid="prep-joins">
            {joins ? t("prep.joins", { title: prepared.title }) : t("prep.otherTitle", { title: prepared.title })}
            {prepared.costUsd != null && prepared.costUsd > 0 ? ` ${t("prep.cost", { usd: prepared.costUsd.toFixed(2) })}` : ""}
          </p>
          <article className="brief" data-testid="prep-brief"><Markdown text={prepared.brief} /></article>
        </>
      )}
    </section>
  );
}
