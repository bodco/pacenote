// W15 (parity F10, H11, E8): Settings > Help: the system check, Copy diagnostics, the support bundle and Ask about
// Pacenote. The core does the work (livetips_m0.diagnostics, livetips_m0.docs_ask); nothing here sends anything.
import { useEffect, useState } from "react";
import { WhatsNewList } from "./whatsnew";
import type { Lang, T } from "./i18n";
import { optional } from "./optional";

export type CheckRow = { id: string; state: "ok" | "warn" | "fail"; detail: string; fix?: string };
export type AskAnswer = { answered?: boolean; source?: string; what?: string; how?: string; where?: string; limits?: string; verdict?: string };

export async function copyDiagnostics(): Promise<boolean> {
  const r = await optional<{ text: string }>("pn_diagnostics", { op: "text" });
  if (!r.available) return false;
  await navigator.clipboard.writeText(r.value.text);
  return true;
}

/** The answer's parts in reading order, the empty ones left out. */
export function answerParts(a: AskAnswer): { key: string; text: string }[] {
  return (["what", "how", "where", "limits"] as const).filter((k) => (a[k] ?? "").trim()).map((k) => ({ key: k, text: a[k]!.trim() }));
}

/** W15 (F10, PB-205): the first screen's quiet check of this PC before anything installs (SystemCheckView): one line
 * per check, a failed one with what to do, and Copy diagnostics when one is not right. It never blocks Next. */
export function FirstCheck({ t }: { t: T }) {
  const [rows, setRows] = useState<CheckRow[] | null>(null);
  const [gone, setGone] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    optional<{ rows: CheckRow[] }>("pn_diagnostics", { op: "check" }).then((r) => (r.available && Array.isArray(r.value?.rows) ? setRows(r.value.rows) : setGone(true)), () => setGone(true));
  }, []);
  if (gone) return null;
  if (rows === null) return <p className="muted" aria-live="polite">{t("w15.help.checking")}</p>;
  const allOk = rows.every((r) => r.state === "ok");
  return (
    <div data-testid="first-check">
      <ul className="checks">
        {rows.map((r) => (
          <li key={r.id} className={`chk ${r.state}`}>
            <span aria-label={t(`w15.help.state.${r.state}`)}>{r.state === "ok" ? "\u2713" : r.state === "warn" ? "!" : "\u00d7"}</span>{" "}
            <span className={r.state === "ok" ? "muted" : undefined}>{t(`w15.help.row.${r.id}`)}</span>
            {r.state !== "ok" && r.detail && <span className="muted"> {r.detail}</span>}
          </li>
        ))}
      </ul>
      {!allOk && (
        <p className="row">
          <button onClick={() => copyDiagnostics().then((ok) => setMsg(ok ? t("w15.help.copied") : t("app.unavailable")), (e) => setMsg(String(e)))}>{t("w15.help.copy")}</button>
          <span className="muted">{t("w15.firstCheck.later")}</span>
        </p>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </div>
  );
}

export function HelpCard({ t, lang, onFix }: { t: T; lang: Lang; onFix?: (fix: string) => void }) {
  const [rows, setRows] = useState<CheckRow[] | null>(null);
  const [available, setAvailable] = useState(true);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<AskAnswer | null>(null);
  const [history, setHistory] = useState<{ q: string; a: string }[]>([]);

  const check = () => {
    setRows(null);
    optional<{ rows: CheckRow[] }>("pn_diagnostics", { op: "check" }).then((r) => (r.available ? setRows(r.value.rows) : setAvailable(false)), (e) => setMsg(String(e)));
  };
  useEffect(() => {
    check();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!available) return null;

  const fix = (f: string) => {
    if (f === "settings") return onFix?.(f);
    optional("pn_open_fix", { fix: f }).catch(() => {});
  };
  const ask = () => {
    const question = q.trim();
    if (!question) return;
    setAsking(true);
    setAnswer(null);
    optional<AskAnswer>("pn_ask_about", { question, lang, history: history.slice(-3) }).then(
      (r) => {
        setAsking(false);
        if (!r.available) return setAvailable(false);
        setAnswer(r.value);
        setHistory((h) => [...h, { q: question, a: r.value.what ?? "" }]);
      },
      (e) => { setAsking(false); setMsg(String(e)); },
    );
  };

  return (
    <section className="card" aria-labelledby="h-help">
      <h2 id="h-help">{t("w15.help.title")}</h2>
      <h3>{t("w15.help.ask")}</h3>
      <form className="row" onSubmit={(e) => { e.preventDefault(); ask(); }}>
        <input className="grow" aria-label={t("w15.help.ask")} placeholder={t("w15.help.askPlaceholder")} value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" disabled={asking || !q.trim()}>{asking ? t("w15.help.asking") : t("w15.help.askButton")}</button>
      </form>
      {answer && (
        <div className="note" data-testid="ask-answer" aria-live="polite">
          {answer.verdict === "unavailable" ? <p>{t("w15.help.noAnswer")}</p> : answerParts(answer).map((p) => <p key={p.key}><strong>{t(`w15.help.part.${p.key}`)}</strong> {p.text}</p>)}
          {answer.source === "card" && <p className="muted">{t("w15.help.fromCard")}</p>}
        </div>
      )}
      <h3>{t("w15.help.check")}</h3>
      {rows === null ? <p className="muted">{t("w15.help.checking")}</p> : (
        <ul className="checks">
          {rows.map((r) => (
            <li key={r.id} className={`chk ${r.state}`}>
              <span aria-label={t(`w15.help.state.${r.state}`)}>{r.state === "ok" ? "\u2713" : r.state === "warn" ? "!" : "\u00d7"}</span>{" "}
              <strong>{t(`w15.help.row.${r.id}`)}</strong> <span className="muted">{r.detail}</span>
              {r.fix && r.state !== "ok" && <> <button className="link" onClick={() => fix(r.fix!)}>{t(`w15.help.fix.${r.fix}`)}</button></>}
            </li>
          ))}
        </ul>
      )}
      <p className="row">
        <button onClick={check}>{t("w15.help.again")}</button>
        <button onClick={() => copyDiagnostics().then((ok) => setMsg(ok ? t("w15.help.copied") : t("app.unavailable")), (e) => setMsg(String(e)))}>{t("w15.help.copy")}</button>
        <button disabled={busy} onClick={() => {
          setBusy(true);
          optional<{ path: string }>("pn_support_bundle").then((r) => { setBusy(false); setMsg(r.available ? t("w15.help.saved", { path: r.value.path }) : t("app.unavailable")); }, (e) => { setBusy(false); setMsg(String(e)); });
        }}>{busy ? t("w15.help.saving") : t("w15.help.bundle")}</button>
      </p>
      <p className="muted">{t("w15.help.private")}</p>
      <WhatsNewList t={t} lang={lang} />
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}
