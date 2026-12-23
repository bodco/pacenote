// W15 (parity A17): Transcribe a recording on Home (the Mac's Transcribe window). A file becomes a call of the
// project folder with the same speech model and voices; the core decodes and transcribes it on this PC
// (`pn_transcribe_start`, livetips_m0.transcribe_file), this only picks the file and shows the progress.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { LANGS } from "./i18n";
import { optional } from "./optional";
import { allow } from "./gate";

type Line = { stage: string; done_s?: number; total_s?: number; line?: { t?: string; text?: string }; id?: string; error?: string };
type State = { phase: "input" } | { phase: "running" } | { phase: "done"; id: string } | { phase: "failed"; error: string };

/** "1:05" of seconds. */
export const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** The step a progress line is in (the Mac's four steps without the link download). */
export const stepOf = (stage: string) => (stage === "speakers" ? "tr.step.voices" : stage === "transcribe" ? "tr.step.transcribe" : "tr.step.prepare");

export function TranscribeCard({ c, open }: { c: Ctx; open: (id: string) => void }) {
  const { t } = c;
  const [file, setFile] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [langs, setLangs] = useState<string[]>(["uk", "en"]);
  const [people, setPeople] = useState(0);
  const [st, setSt] = useState<State>({ phase: "input" });
  const [last, setLast] = useState<Line | null>(null);
  const [soFar, setSoFar] = useState<string[]>([]);
  useEffect(() => {
    const un = listen<Line>("pn://transcribe", (e) => {
      setLast(e.payload);
      const l = e.payload.line;
      if (l?.text) setSoFar((s) => [...s, `${l.t ?? ""}  ${l.text}`].slice(-6));
    });
    return () => { un.then((f) => f()).catch(() => {}); };
  }, []);
  const choose = () =>
    optional<string | null>("pn_transcribe_pick", { title: t("tr.window") }).then((r) => {
      if (r.available && r.value) {
        setFile(r.value);
        if (!title) setTitle((r.value.split(/[\\/]/).pop() ?? "").replace(/\.[^.]+$/, ""));
      }
    }, (e) => c.report("problem.transcribe", e));
  const go = () => {
    if (!file) return;
    allow("transcribe").then((ok) => ok && goNow(), () => goNow());
  };
  const goNow = () => {
    if (!file) return;
    setSt({ phase: "running" });
    setLast(null);
    setSoFar([]);
    invoke<Line>("pn_transcribe_start", { path: file, title, langs, speakers: people || null }).then(
      (r) => setSt(r?.stage === "done" && r.id ? { phase: "done", id: r.id } : { phase: "failed", error: r?.error || t("w15.tr.failed") }),
      (e) => setSt({ phase: "failed", error: String(e) }),
    );
  };
  const toggle = (l: string) => setLangs((x) => (x.includes(l) ? x.filter((y) => y !== l) : [...x, l]));
  const name = file ? file.split(/[\\/]/).pop() : null;
  return (
    <section className="card" aria-labelledby="h-tr" data-testid="transcribe">
      <h2 id="h-tr">{t("tr.window")}</h2>
      {st.phase === "running" ? (
        <div aria-live="polite">
          <p>{t(stepOf(last?.stage ?? "prepare"))}{last?.total_s ? ` ${t("tr.progress", { done: clock(last.done_s ?? 0), total: clock(last.total_s) })}` : ""}</p>
          {soFar.length > 0 && <pre className="muted" data-testid="tr-sofar">{soFar.join("\n")}</pre>}
          <button type="button" onClick={() => optional("pn_transcribe_stop").catch(() => {})}>{t("tr.stop")}</button>
        </div>
      ) : st.phase === "done" ? (
        <div role="status">
          <p>{t("tr.doneTitle")}</p>
          <div className="row">
            <button className="primary" type="button" onClick={() => open(st.id)}>{t("w15.tr.open")}</button>
            <button type="button" onClick={() => { setFile(null); setTitle(""); setSt({ phase: "input" }); }}>{t("tr.another")}</button>
          </div>
        </div>
      ) : (
        <>
          <p className="muted">{t("w15.tr.subtitle")}</p>
          <div className="row">
            <button type="button" onClick={choose}>{t("tr.choose")}</button>
            {name && <span data-testid="tr-file">{name}</span>}
          </div>
          {file && (
            <>
              <label>{t("tr.title")} <input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></label>
              <fieldset className="row">
                <legend>{t("tr.language")}</legend>
                {LANGS.map((l) => (
                  <label key={l}><input type="checkbox" checked={langs.includes(l)} onChange={() => toggle(l)} /> {t(`lang.speak.${l}`)}</label>
                ))}
              </fieldset>
              <label>{t("tr.peopleSpeaking")}{" "}
                <select value={people} onChange={(e) => setPeople(Number(e.target.value))}>
                  <option value={0}>{t("tr.findOut")}</option>
                  {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
              <p className="muted">{t("w15.tr.privacy")}</p>
              <button className="primary" type="button" disabled={langs.length === 0 || !!c.call} onClick={go}>{t("tr.transcribe")}</button>
              {c.call && <p className="muted">{t("w15.tr.duringCall")}</p>}
            </>
          )}
          {st.phase === "failed" && <p className="bad" role="alert">{st.error}</p>}
        </>
      )}
    </section>
  );
}
