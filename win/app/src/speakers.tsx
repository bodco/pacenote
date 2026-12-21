// W15 (A14): the speakers of a call on its page (the Mac's CallSpeakers and the call page's Speakers block). The core's
// livetips_m0.call_speakers reads the transcript and speakers.json and plans a change (a name another speaker has is
// the same person: a merge); the recorder's fromfile.py edit applies it, so named.md, the notes' names and the voices
// library follow. The page sends the call's id and one step, never a path.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T as Translate } from "./i18n";
import { optional } from "./optional";

export type Speaker = { id: string; name: string | null; display: string; seconds: number; side: string | null; remember: boolean; lines: number; suggestions: string[] };
export type SpeakerLine = { t: string; who: string; sid: string | null; me: boolean; text: string };
export type SpeakersView = { editable: boolean; voices: boolean; speakers: Speaker[]; lines: SpeakerLine[] };
export type Step = { rename?: string; line?: string; merge?: string; remember?: string; side?: string };

const o = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const s = (v: unknown) => (typeof v === "string" ? v : "");

/** The core's view, with anything odd dropped (an old call gives no speakers and stays read-only). */
export function speakersOf(v: unknown): SpeakersView {
  const x = o(v);
  const speakers = (Array.isArray(x.speakers) ? x.speakers : []).map((a) => {
    const p = o(a);
    return { id: s(p.id), name: s(p.name) || null, display: s(p.display) || s(p.id), seconds: Number(p.seconds) || 0,
      side: p.side === "team" || p.side === "client" ? p.side : null, remember: p.remember === true, lines: Number(p.lines) || 0,
      suggestions: (Array.isArray(p.suggestions) ? p.suggestions : []).map(s).filter(Boolean) };
  }).filter((p) => /^S\d+$/.test(p.id));
  const lines = (Array.isArray(x.lines) ? x.lines : []).map((a) => {
    const l = o(a);
    return { t: s(l.t), who: s(l.who), sid: s(l.sid) || null, me: l.me === true, text: s(l.text) };
  }).filter((l) => l.t);
  return { editable: x.editable === true && speakers.length > 0, voices: x.voices === true, speakers, lines };
}

function SpeakerRow({ t, sp, others, voices, busy, change }: { t: Translate; sp: Speaker; others: Speaker[]; voices: boolean; busy: boolean; change: (s: Step) => void }) {
  const [name, setName] = useState(sp.name ?? "");
  useEffect(() => setName(sp.name ?? ""), [sp.name]);
  const label = t("transcript.spk.name");
  return (
    <li data-testid="speaker" data-sid={sp.id}>
      <b>{sp.display}</b> <span className="muted">{t("tr.minutes", { m: Math.max(1, Math.round(sp.seconds / 60)) })}</span>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim() && name.trim() !== (sp.name ?? "")) change({ rename: `${sp.id}=${name.trim()}` }); }}>
        <input aria-label={`${label}: ${sp.display}`} placeholder={t("transcript.spk.typeName")} value={name} list={`sugg-${sp.id}`} onChange={(e) => setName(e.target.value)} />
        <datalist id={`sugg-${sp.id}`}>{sp.suggestions.map((n) => <option key={n} value={n} />)}</datalist>
        <button type="submit" disabled={busy || !name.trim() || name.trim() === (sp.name ?? "")}>{t("transcript.spk.rename")}</button>
      </form>
      <label>{t("transcript.spk.side")}{" "}
        <select aria-label={`${t("transcript.spk.side")}: ${sp.display}`} value={sp.side ?? ""} disabled={busy} onChange={(e) => e.target.value && change({ side: `${sp.id}=${e.target.value}` })}>
          <option value="" disabled>-</option>
          <option value="team">{t("transcript.spk.team")}</option>
          <option value="client">{t("transcript.spk.client")}</option>
        </select>
      </label>
      {others.length > 0 && (
        <label>{t("tr.samePerson")}{" "}
          <select aria-label={`${t("tr.samePerson")} ${sp.display}`} value="" disabled={busy} onChange={(e) => e.target.value && change({ merge: `${sp.id}=${e.target.value}` })}>
            <option value="">-</option>
            {others.map((x) => <option key={x.id} value={x.id}>{x.display}</option>)}
          </select>
        </label>
      )}
      {voices && (
        <label className="check">
          <input type="checkbox" checked={sp.remember} disabled={busy} onChange={(e) => change({ remember: `${sp.id}=${e.target.checked ? "on" : "off"}` })} /> {t("tr.remember")}
        </label>
      )}
    </li>
  );
}

function LineRow({ t, l, speakers, busy, change }: { t: Translate; l: SpeakerLine; speakers: Speaker[]; busy: boolean; change: (s: Step) => void }) {
  const [open, setOpen] = useState(false);
  const [who, setWho] = useState("");
  return (
    <li>
      <span className="muted">{l.t}</span> <b>{l.who}</b>: {l.text}{" "}
      {!l.me && <button type="button" className="link" disabled={busy} onClick={() => setOpen(!open)}>{t("transcript.spk.saidBy")}</button>}
      {open && (
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (who.trim()) { change({ line: `${l.t}=${who.trim()}` }); setOpen(false); setWho(""); } }}>
          <input aria-label={`${t("transcript.spk.saidByTitle")} ${l.t}`} placeholder={t("transcript.spk.typeName")} value={who} list={`who-${l.t}`} onChange={(e) => setWho(e.target.value)} autoFocus />
          <datalist id={`who-${l.t}`}>{speakers.filter((x) => x.name).map((x) => <option key={x.id} value={x.name!} />)}</datalist>
          <button type="submit" disabled={!who.trim()}>{t("tr.save")}</button>
        </form>
      )}
    </li>
  );
}

/** The Speakers block and its transcript lines; null until the core answered or for a call it cannot edit. */
export function useSpeakers(id: string, report: (what: string, e: unknown) => void) {
  const [view, setView] = useState<SpeakersView | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setView(null);
    optional<unknown>("pn_call_speakers", { id, op: "view" }).then((r) => r.available && setView(speakersOf(r.value)), (e) => report("problem.speakers", e));
  }, [id]);
  const change = (step: Step) => {
    setBusy(true);
    setErr(null);
    invoke<unknown>("pn_call_speakers", { id, op: "edit", step }).then(
      (v) => { setView(speakersOf(v)); setBusy(false); window.dispatchEvent(new CustomEvent("pn:speakers-changed", { detail: id })); },
      (e) => { setErr(String(e)); setBusy(false); },
    );
  };
  return { view, busy, err, change };
}

export function SpeakersBlock({ t, view, busy, err, change }: { t: Translate; view: SpeakersView; busy: boolean; err: string | null; change: (s: Step) => void }) {
  return (
    <section className="card" aria-labelledby="h-speakers" data-testid="speakers">
      <h3 id="h-speakers">{t("tr.speakers")}</h3>
      {!view.voices && <p className="muted">{t("transcript.spk.noVoices")}</p>}
      <ul className="plain">
        {view.speakers.map((sp) => (
          <SpeakerRow key={sp.id} t={t} sp={sp} others={view.speakers.filter((x) => x.id !== sp.id)} voices={view.voices} busy={busy} change={change} />
        ))}
      </ul>
      {err && <p role="alert">{t("transcript.spk.failed", { error: err })}</p>}
    </section>
  );
}

export function SpeakerLines({ t, view, busy, change, shown }: { t: Translate; view: SpeakersView; busy: boolean; change: (s: Step) => void; shown: (l: SpeakerLine) => boolean }) {
  return (
    <ol className="lines" data-testid="transcript">
      {view.lines.filter(shown).map((l, i) => <LineRow key={`${l.t}-${i}`} t={t} l={l} speakers={view.speakers} busy={busy} change={change} />)}
    </ol>
  );
}
