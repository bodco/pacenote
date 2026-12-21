// W15 (parity A8b, PB-255): Settings > Dictionary, the Mac's Transcription > Dictionary. The words and the suggested
// "heard as" variants are read and written by the core (`pn_dictionary`, livetips_m0.pm_dictionary): config.json
// "dictionary" and heard-suggestions.json. The recorder reads them at the next call.
import { useEffect, useState } from "react";
import { optional } from "./optional";
import type { T } from "./i18n";

type Entry = { word: string; heard: string[] };
type Suggestion = { project: string; word: string; heard: string; count: number };
type View = { ok: boolean; dictionary: Entry[]; suggestions: Suggestion[]; error?: string };
type Row = { word: string; heard: string };

const rowsOf = (d: Entry[]): Row[] => d.map((e) => ({ word: e.word, heard: e.heard.join(", ") }));
const entriesOf = (r: Row[]): Entry[] =>
  r.filter((x) => x.word.trim()).map((x) => ({ word: x.word.trim(), heard: x.heard.split(",").map((h) => h.trim()).filter(Boolean) }));

export function DictionaryCard({ t }: { t: T }) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [sugg, setSugg] = useState<Suggestion[]>([]);
  const [error, setError] = useState<string | null>(null);
  const take = (r: { available: boolean; value?: View }) => {
    if (!r.available || !r.value) return;
    if (!r.value.ok) { setError(r.value.error ?? "dictionary"); return; }
    setError(null);
    setRows(rowsOf(r.value.dictionary));
    setSugg(r.value.suggestions);
  };
  const run = (op: string, body: unknown = null) =>
    optional<View>("pn_dictionary", { op, body }).then(take, (e) => setError(String(e)));
  useEffect(() => { run("get"); }, []);
  if (rows === null) return null;
  const save = (next: Row[]) => { setRows(next); run("save", { dictionary: entriesOf(next) }); };
  const edit = (i: number, part: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...part } : r)));
  const commit = () => run("save", { dictionary: entriesOf(rows) });
  return (
    <section className="card" aria-labelledby="h-dict" data-testid="dictionary">
      <h2 id="h-dict">{t("dict.head")}</h2>
      {error && <p className="bad" role="alert">{t("w15.settings.notSaved", { what: error })}</p>}
      {rows.length === 0 ? (
        <p className="muted">{t("dict.empty")}</p>
      ) : (
        <table className="dict">
          <thead><tr><th>{t("dict.col.word")}</th><th>{t("dict.col.heard")}</th><th /></tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td><input aria-label={t("dict.col.word")} value={r.word} maxLength={60} placeholder={t("dict.word.placeholder")}
                  onChange={(e) => edit(i, { word: e.target.value })} onBlur={commit} /></td>
                <td><input aria-label={t("dict.col.heard")} value={r.heard} placeholder={t("dict.heard.placeholder")}
                  onChange={(e) => edit(i, { heard: e.target.value })} onBlur={commit} /></td>
                <td><button type="button" aria-label={t("dict.remove")} title={t("dict.remove")} onClick={() => save(rows.filter((_, j) => j !== i))}>×</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p><button type="button" onClick={() => setRows([...rows, { word: "", heard: "" }])}>{t("dict.add")}</button></p>
      <p className="muted">{t("dict.footer")}</p>
      {sugg.length > 0 && (
        <div data-testid="heard-suggestions">
          <h3>{t("dict.sugg.head")}</h3>
          <ul className="plain">
            {sugg.map((s) => (
              <li key={`${s.project}|${s.word}|${s.heard}`}>
                <strong>{s.word}</strong> {t("dict.sugg.heard", { heard: s.heard })}{" "}
                <button type="button" onClick={() => run("accept", s)}>{t("dict.sugg.add")}</button>{" "}
                <button type="button" onClick={() => run("dismiss", s)}>{t("dict.sugg.dismiss")}</button>
              </li>
            ))}
          </ul>
          <p className="muted">{t("dict.sugg.footer")}</p>
        </div>
      )}
    </section>
  );
}
