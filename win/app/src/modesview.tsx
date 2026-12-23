// W14, slice 7: the screens of the call's recording (A18-A20), Sales mode (B17) and presentations (B18-B20): the
// options of Start call, the what-to-record picker, Settings > Call recording and Answer cards, the recording line and
// the Sales section of the call page, Your talk and Rehearse. The Mac's CallRecorder, RecordingPicker,
// RecordingSettingsPane, RecordingRow, Sales, Deck, Talk and Rehearsal screens, over the core through the shell.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Lang, T } from "./i18n";
import { optional } from "./optional";
import {
  AUDIENCES, critKey, deckOf, defaultOpts, fileName, HIRING_ROLES, mb, methodsOf, mineSeconds, mmss, NEXT_STATE, preselect, sourcesOf, winLabel,
  type Method, type Part, type Question, type RecKind, type RecSettingsAnswer, type RecView, type RehearsalResult, type SalesSummary,
  type Scored, type Sources, type StartOpts, type Talk,
} from "./modes";
import { allow } from "./gate";

type Report = (what: string, e: unknown) => void;
export type Pick = { kind: "audio" | "video"; change?: boolean; forStart?: boolean };

export type ModesCtx = {
  opts: StartOpts;
  setOpts: (o: StartOpts | ((o: StartOpts) => StartOpts)) => void;
  rec: RecView;
  talk: { id: string; mode: "edit" | "rehearse" } | null;
  openTalk: (id: string, mode: "edit" | "rehearse") => void;
  closeTalk: () => void;
  pick: Pick | null;
  setPick: (p: Pick | null) => void;
};

const OFF: RecView = { state: "off", kind: "video", elapsed: 0, source: "", note: "" };

/** The slice 7 state of the window and its events (pn://rec, pn://rec-pick, pn://open). */
export function useModes(goSettings: () => void): ModesCtx {
  const [opts, setOpts] = useState<StartOpts>(() => defaultOpts());
  const [rec, setRec] = useState<RecView>(OFF);
  const [talk, setTalk] = useState<ModesCtx["talk"]>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  useEffect(() => {
    // Settings > Call recording > Record every call: the default of Start call
    optional<{ default: RecKind }>("pn_rec_ready").then((r) => {
      if (r.available && (r.value.default === "audio" || r.value.default === "video")) setOpts((o) => ({ ...o, recording: r.value.default }));
    }, () => {});
    const subs = [
      listen<RecView>("pn://rec", (e) => setRec(e.payload)),
      listen<Pick>("pn://rec-pick", (e) => setPick(e.payload)),
      listen<{ to: string }>("pn://open", (e) => { if (e.payload.to === "recording") goSettings(); }),
    ];
    return () => subs.forEach((s) => s.then((f) => f()));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return { opts, setOpts, rec, talk, openTalk: (id, mode) => setTalk({ id, mode }), closeTalk: () => setTalk(null), pick, setPick };
}

// ---------- the what-to-record picker (A19) ----------

function Thumb({ source, alt }: { source: string; alt: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    optional<{ thumb: string }>("pn_rec_thumb", { source }).then((r) => { if (live && r.available) setSrc(r.value.thumb); }, () => {});
    return () => { live = false; };
  }, [source]);
  return src ? <img className="thumb" src={src} alt={alt} /> : <span className="thumb ph" aria-hidden="true" />;
}

/** The screens and windows, the call's window preselected; Record starts (or changes) the screen recording. */
export function RecPicker({ t, m, report }: { t: T; m: ModesCtx; report: Report }) {
  const p = m.pick;
  const [s, setS] = useState<Sources | null>(null);
  const [sel, setSel] = useState("");
  useEffect(() => {
    if (!p) return;
    setS(null);
    optional<unknown>("pn_rec_sources").then((r) => {
      if (!r.available) return;
      const v = sourcesOf(r.value);
      setS(v);
      setSel(preselect(v));
    }, (e) => report("m.problem.sources", e));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p]);
  if (!p) return null;
  const label = (src: string) => {
    if (src.startsWith("window:")) {
      const w = s?.windows.find((x) => `window:${x.hwnd}` === src);
      return w ? winLabel(w) : "";
    }
    return "";
  };
  const close = () => {
    if (!p.forStart) invoke("pn_rec_cancel").catch(() => {});
    m.setPick(null);
  };
  const go = () => {
    if (p.forStart) {
      m.setOpts({ ...m.opts, recording: "video", recSource: sel, recLabel: label(sel) || t("m.rec.screen") });
      m.setPick(null);
      return;
    }
    invoke("pn_rec_choose", { kind: "video", source: sel, label: label(sel) }).then(() => m.setPick(null), (e) => report("m.problem.recStart", e));
  };
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="h-pick">
      <div className="card">
        <h2 id="h-pick">{t("m.pick.title")}</h2>
        <p className="muted">{t("m.pick.body")}</p>
        {!s && <p className="muted" aria-live="polite">{t("m.pick.loading")}</p>}
        {s && (
          <ul className="picks" role="radiogroup" aria-label={t("m.pick.title")}>
            {s.displays.map((d) => {
              const v = `display:${d.id}`;
              return (
                <li key={v}>
                  <label className={sel === v ? "pick on" : "pick"}>
                    <input type="radio" name="src" checked={sel === v} onChange={() => setSel(v)} />
                    <Thumb source={v} alt="" />
                    <span><b>{d.primary ? t("m.pick.mainScreen") : d.name}</b><span className="muted">{d.width} x {d.height}</span></span>
                  </label>
                </li>
              );
            })}
            {s.windows.map((w) => {
              const v = `window:${w.hwnd}`;
              return (
                <li key={v}>
                  <label className={sel === v ? "pick on" : "pick"}>
                    <input type="radio" name="src" checked={sel === v} onChange={() => setSel(v)} />
                    <Thumb source={v} alt="" />
                    <span><b>{w.app}</b>{s.best === w.hwnd && <span className="tag">{t("m.pick.call")}</span>}<span className="muted">{w.title}</span></span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
        <p className="note">{t("m.pick.frame")}</p>
        <div className="row actions">
          <button onClick={close}>{t("common.cancel")}</button>
          <button className="primary" disabled={!sel} onClick={go}>{p.change ? t("m.pick.switch") : t("m.pick.record")}</button>
        </div>
      </div>
    </div>
  );
}

// ---------- Start call options ----------

function Seg<V extends string>({ label, value, items, set }: { label: string; value: V; items: [V, string][]; set: (v: V) => void }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {items.map(([v, l]) => <button type="button" key={v} aria-pressed={value === v} className={value === v ? "on" : ""} onClick={() => set(v)}>{l}</button>)}
    </div>
  );
}

export function StartOptions({ t, lang, m, report }: { t: T; lang: Lang; m: ModesCtx; report: Report }) {
  const o = m.opts;
  const set = (p: Partial<StartOpts>) => m.setOpts({ ...o, ...p });
  const [methods, setMethods] = useState<Method[] | null>(null);
  const [owners, setOwners] = useState("");
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState(false);
  useEffect(() => {
    if (!o.sales || methods) return;
    optional<unknown>("pn_sales_methods", { lang }).then((r) => {
      if (!r.available) return;
      const v = methodsOf(r.value);
      setMethods(v.methods);
      if (!o.method) set({ method: v.def || v.methods[0]?.key || "" });
    }, (e) => report("m.problem.methods", e));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [o.sales]);
  const makeTalk = (id: string, minutes: number) => {
    const lines = owners.split("\n").map((l) => l.trim()).filter(Boolean);
    const speakers = [...new Set(lines.map((l) => l.replace(/^[\d\s,\-–]+/, "").trim()).filter((w) => w && !/^(me|all|я|усі)$/i.test(w)))];
    return invoke("pn_deck_talk", { id, minutes, qa: 0, owners: lines, speakers }).then(() => setMade(true), (e) => report("m.problem.talk", e));
  };
  const chooseDeck = () => {
    setBusy(true);
    invoke<unknown>("pn_deck_pick", { title: t("m.deck.choose") }).then((v) => {
      const d = deckOf(v);
      if (!d) return;
      set({ deck: d, callType: "presentation" });
      return makeTalk(d.id, o.minutes);
    }, (e) => report("m.problem.deck", e)).finally(() => setBusy(false));
  };
  const method = methods?.find((x) => x.key === o.method);
  return (
    <div className="opts" data-testid="start-options">
      <div className="row">
        <label>{t("m.type.label")}{" "}
          <select value={o.callType} onChange={(e) => set({ callType: e.target.value as StartOpts["callType"] })}>
            <option value="auto">{t("m.type.auto")}</option>
            <option value="presentation">{t("m.type.presentation")}</option>
            <option value="interview">{t("callSettings.type.interview")}</option>
            <option value="transcript">{t("callSettings.type.transcript")}</option>
          </select>
        </label>
        <label>{t("start.audience")}{" "}
          <select value={o.audience} onChange={(e) => set({ audience: e.target.value as StartOpts["audience"] })}>
            {AUDIENCES.map((a) => <option key={a} value={a}>{t(`callSettings.audience.${a}`)}</option>)}
          </select>
        </label>
        {o.callType === "interview" && (
          <label>{t("callSettings.role")}{" "}
            <select value={o.hiringRole} onChange={(e) => set({ hiringRole: e.target.value as StartOpts["hiringRole"] })}>
              {HIRING_ROLES.map((r) => <option key={r} value={r}>{t(`callSettings.role.${r}`)}</option>)}
            </select>
          </label>
        )}
        <label>{t("m.minutes")}{" "}
          <input type="number" min={5} max={600} step={5} value={o.minutes} onChange={(e) => set({ minutes: Number(e.target.value) || 30 })} style={{ width: "5em" }} />
        </label>
        <label className="check"><input type="checkbox" checked={o.sales} onChange={(e) => set({ sales: e.target.checked })} /> {t("m.sales.toggle")}</label>
      </div>
      {o.callType === "transcript" && <p className="muted" data-testid="transcript-hint">{t("start.transcriptHint")}</p>}
      {o.sales && (
        <div className="row">
          <label>{t("m.sales.method")}{" "}
            <select value={o.method} onChange={(e) => set({ method: e.target.value })} disabled={!methods}>
              {(methods ?? []).map((x) => <option key={x.key} value={x.key}>{x.name}{x.recommended ? ` (${t("m.sales.recommended")})` : ""}</option>)}
            </select>
          </label>
          {method && <span className="muted">{method.when || method.desc}</span>}
        </div>
      )}
      {o.callType === "presentation" && (
        <div className="sub" data-testid="deck-options">
          {o.deck ? (
            <p>
              <b>{fileName(o.deck.file)}</b>{" "}<span className="muted">{t("m.deck.slides", { n: o.deck.slides.length })}</span>{" "}
              <button type="button" disabled={busy} onClick={chooseDeck}>{t("m.deck.change")}</button>
            </p>
          ) : (
            <p><button type="button" disabled={busy} onClick={chooseDeck}>{busy ? t("m.deck.reading") : t("m.deck.choose")}</button> <span className="muted">{t("m.deck.formats")}</span></p>
          )}
          {o.deck && (
            <>
              <label className="field">{t("m.deck.owners")}
                <textarea rows={2} placeholder={t("m.deck.ownersHint")} value={owners} onChange={(e) => { setOwners(e.target.value); setMade(false); }} />
              </label>
              <div className="row">
                <button type="button" disabled={made} onClick={() => o.deck && makeTalk(o.deck.id, o.minutes)}>{t("m.deck.update")}</button>
                <button type="button" onClick={() => o.deck && m.openTalk(o.deck.id, "edit")}>{t("m.talk.open")}</button>
                <button type="button" onClick={() => o.deck && allow("presentation").then((ok) => ok && o.deck && m.openTalk(o.deck.id, "rehearse"), () => {})}>{t("m.rehearse.open")}</button>
              </div>
            </>
          )}
        </div>
      )}
      <div className="row">
        <span>{t("m.rec.label")}</span>
        <Seg label={t("m.rec.label")} value={o.recording} set={(v) => set({ recording: v })}
          items={[["off", t("m.rec.off")], ["audio", t("m.rec.sound")], ["video", t("m.rec.soundScreen")]]} />
      </div>
      {o.recording === "video" && (
        <p className="muted">{t("m.rec.what")}: <b>{o.recSource ? o.recLabel : t("m.rec.fromSettings")}</b>{" "}
          <button type="button" className="link" onClick={() => m.setPick({ kind: "video", forStart: true })}>{t("m.rec.change")}</button>
        </p>
      )}
      {o.recording !== "off" && <p className="note">{t("m.rec.consentNote")}</p>}
    </div>
  );
}

// ---------- the running call (A18) ----------

export function RecLine({ t, m, report }: { t: T; m: ModesCtx; report: Report }) {
  const r = m.rec;
  const act = (a: string, kind?: string) => (a === "start" && kind ? allow("recording", kind) : Promise.resolve(true)).then((ok) => ok && invoke("pn_tips_action", { msg: { action: "rec", a, ...(kind ? { kind } : {}) } })).catch((e) => report("m.problem.recStart", e));
  if (r.state === "off") {
    return (
      <div className="row" data-testid="rec-line">
        <span className="muted">{t("m.rec.notRecording")}</span>
        <button onClick={() => act("start", "audio")}>{t("m.rec.recordSound")}</button>
        <button onClick={() => act("start", "video")}>{t("m.rec.recordScreen")}</button>
      </div>
    );
  }
  const paused = r.state === "paused";
  return (
    <div className="row" data-testid="rec-line" aria-live="polite">
      <span className={paused ? "muted" : "rec-dot"}>
        {r.state === "choosing" ? t("m.rec.choosing") : r.state === "starting" ? t("m.rec.starting") : paused ? t("m.rec.paused", { time: mmss(r.elapsed) }) : t("m.rec.on", { time: mmss(r.elapsed) })}
        {r.source ? `, ${r.source}` : ""}
      </span>
      {(r.state === "recording" || paused) && (
        <>
          <button onClick={() => act(paused ? "resume" : "pause")}>{paused ? t("m.rec.resume") : t("m.rec.pause")}</button>
          {r.kind === "video" && <button onClick={() => act("source")}>{t("m.rec.source")}</button>}
          <button onClick={() => act("stop")}>{t("m.rec.stop")}</button>
        </>
      )}
      {r.note && <span className="warn">{r.note}</span>}
    </div>
  );
}

// ---------- Settings > Call recording (A20) ----------

export function RecordingSettings({ t, report }: { t: T; report: Report }) {
  const [a, setA] = useState<RecSettingsAnswer | null>(null);
  const [avail, setAvail] = useState(true);
  const load = () => optional<RecSettingsAnswer>("pn_rec_settings").then((r) => { if (r.available) setA(r.value); else setAvail(false); }, (e) => report("m.problem.settings", e));
  useEffect(() => { load(); }, []);
  const save = (change: Record<string, unknown>) => invoke<RecSettingsAnswer>("pn_rec_settings", { change }).then(setA, (e) => report("m.problem.settings", e));
  if (!avail) return null;
  const s = a?.settings;
  return (
    <section className="card" aria-labelledby="h-rec" id="settings-recording">
      <h2 id="h-rec">{t("m.set.title")}</h2>
      {!s ? <p className="muted">{t("m.set.loading")}</p> : (
        <>
          <label className="check"><input type="checkbox" checked={s.auto} onChange={(e) => save({ auto: e.target.checked })} /> {t("m.set.auto")}</label>
          <div className="row">
            <span>{t("m.set.kind")}</span>
            <Seg label={t("m.set.kind")} value={s.kind} set={(v) => save({ kind: v })} items={[["audio", t("m.rec.sound")], ["video", t("m.rec.soundScreen")]]} />
          </div>
          <div className="row">
            <label>{t("m.set.quality")}{" "}
              <select value={s.quality} onChange={(e) => save({ quality: e.target.value })}>
                {a.presets.map((p) => <option key={p.id} value={p.id}>{t(`m.set.q.${p.id}`)} ({t("m.set.size", { mb: p.mbPerHour })})</option>)}
              </select>
            </label>
            <label>{t("m.set.codec")}{" "}
              <select value={s.codec} onChange={(e) => save({ codec: e.target.value })}>
                <option value="hevc">HEVC</option>
                <option value="h264">H.264</option>
              </select>
            </label>
          </div>
          <p className="muted">{t("m.set.audioSize", { mb: a.audio_mb_per_hour })} {t("m.set.codecNote")}</p>
          <div className="row">
            <span>{t("m.set.source")}</span>
            <Seg label={t("m.set.source")} value={s.source} set={(v) => save({ source: v })} items={[["display", t("m.set.src.display")], ["window", t("m.set.src.window")]]} />
          </div>
          {s.source === "window" && (
            <label className="check"><input type="checkbox" checked={s.windowPick === "auto"} onChange={(e) => save({ windowPick: e.target.checked ? "auto" : "ask" })} /> {t("m.set.windowAuto")}</label>
          )}
          <label className="check"><input type="checkbox" checked={s.mic} onChange={(e) => save({ mic: e.target.checked })} /> {t("m.set.mic")}</label>
          <p className="muted">{t("m.set.where")}</p>
          <h3>{t("m.set.consent")}</h3>
          <label className="check"><input type="checkbox" checked={s.consentSay} onChange={(e) => save({ consentSay: e.target.checked })} /> {t("m.set.say")}</label>
          <label className="check"><input type="checkbox" checked={s.consentChat} onChange={(e) => save({ consentChat: e.target.checked })} /> {t("m.set.chat")}</label>
          {(s.consentSay || s.consentChat) && (
            <>
              {(["EN", "UK"] as const).map((l) => (
                <label className="field" key={l}>{l === "EN" ? "English" : "Українська"}
                  <textarea rows={2} defaultValue={a.consent[l === "EN" ? "en" : "uk"].plain} onBlur={(e) => save({ [`consentText${l}`]: e.target.value })} />
                </label>
              ))}
              <p className="muted">{t("m.set.consentRecorded")}</p>
              {(["EN", "UK"] as const).map((l) => (
                <label className="field" key={`r${l}`}>{l === "EN" ? "English" : "Українська"}
                  <textarea rows={2} defaultValue={a.consent[l === "EN" ? "en" : "uk"].recorded} onBlur={(e) => save({ [`consentRecText${l}`]: e.target.value })} />
                </label>
              ))}
            </>
          )}
          <p className="muted">{t("m.set.consentFoot")}</p>
        </>
      )}
    </section>
  );
}

// ---------- Settings > Answer cards (B17) ----------

type Card = { title: string; answer: string; tags: string; useWhen: string; type: string; theyWin: string; weWin: string; trap: string; limit: string };
const BLANK: Card = { title: "", answer: "", tags: "", useWhen: "", type: "", theyWin: "", weWin: "", trap: "", limit: "" };

export function AnswerCards({ t, report }: { t: T; report: Report }) {
  const [cards, setCards] = useState<Card[] | null>(null);
  const [avail, setAvail] = useState(true);
  const [open, setOpen] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    optional<{ cards: Card[] }>("pn_cards", { cmd: "list" }).then((r) => { if (r.available) setCards(r.value.cards ?? []); else setAvail(false); }, (e) => report("m.problem.cards", e));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!avail) return null;
  const save = (next: Card[]) => invoke("pn_cards", { cmd: "save", cards: next.filter((c) => c.title.trim()) }).then(() => { setCards(next); setMsg(t("m.cards.saved")); }, (e) => report("m.problem.cards", e));
  const edit = (i: number, p: Partial<Card>) => cards && setCards(cards.map((c, j) => (j === i ? { ...c, ...p } : c)));
  return (
    <section className="card" aria-labelledby="h-cards">
      <h2 id="h-cards">{t("m.cards.title")}</h2>
      <p className="muted">{t("m.cards.body")}</p>
      {cards?.length === 0 && <p className="muted">{t("m.cards.empty")}</p>}
      <ul className="cards">
        {(cards ?? []).map((c, i) => (
          <li key={i}>
            {open === i ? (
              <div className="sub">
                <label className="field">{t("m.cards.q")}<input value={c.title} onChange={(e) => edit(i, { title: e.target.value })} /></label>
                <label className="field">{t("m.cards.a")}<textarea rows={3} value={c.answer} onChange={(e) => edit(i, { answer: e.target.value })} /></label>
                <label className="field">{t("m.cards.when")}<input value={c.useWhen} onChange={(e) => edit(i, { useWhen: e.target.value })} /></label>
                <label className="field">{t("m.cards.tags")}<input value={c.tags} onChange={(e) => edit(i, { tags: e.target.value })} /></label>
                <label className="field">{t("m.cards.limit")}<input value={c.limit} onChange={(e) => edit(i, { limit: e.target.value })} /></label>
                <div className="row">
                  <button className="primary" onClick={() => { setOpen(null); save(cards ?? []); }}>{t("common.save")}</button>
                  <button onClick={() => { const n = (cards ?? []).filter((_, j) => j !== i); setOpen(null); save(n); }}>{t("app.remove")}</button>
                </div>
              </div>
            ) : (
              <button className="callrow" onClick={() => setOpen(i)}><span className="ctitle">{c.title}</span><span className="muted">{c.answer.slice(0, 90)}</span></button>
            )}
          </li>
        ))}
      </ul>
      <button onClick={() => { const n = [...(cards ?? []), { ...BLANK }]; setCards(n); setOpen(n.length - 1); }}>{t("m.cards.add")}</button>
      {msg && <p aria-live="polite">{msg}</p>}
    </section>
  );
}

// ---------- the call page: recording line (A20, A20a) and the Sales section (B17) ----------

export function CallRecording({ t, id, report }: { t: T; id: string; report: Report }) {
  const [parts, setParts] = useState<Part[] | null>(null);
  const [playing, setPlaying] = useState<number | null>(null);
  useEffect(() => {
    optional<{ parts: Part[] }>("pn_call_recording", { id }).then((r) => setParts(r.available ? r.value.parts ?? [] : []), (e) => { setParts([]); report("m.problem.recording", e); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  if (!parts || parts.length === 0) return null;
  return (
    <div className="sub" data-testid="call-recording">
      <h3>{t("m.page.recording")}</h3>
      <ul className="lines">
        {parts.map((p, i) => (
          <li key={p.name}>
            <b>{p.kind === "audio" ? t("m.rec.sound") : t("m.rec.soundScreen")}</b>{" "}
            <span className="muted">{mmss(p.seconds)}, {t("m.page.mb", { mb: mb(p.bytes) })}</span>{" "}
            {p.exists && p.url ? <button onClick={() => setPlaying(playing === i ? null : i)}>{playing === i ? t("m.page.hide") : t("m.page.play")}</button> : <span className="muted">{t("m.page.missing")}</span>}
            {playing === i && p.url && (p.kind === "audio"
              ? <audio controls autoPlay src={p.url} />
              : <video controls autoPlay src={p.url} className="player" />)}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function CallSales({ t, id, report }: { t: T; id: string; report: Report }) {
  const [s, setS] = useState<SalesSummary | null>(null);
  useEffect(() => {
    optional<{ sales: SalesSummary | null }>("pn_call_sales", { id }).then((r) => setS(r.available ? r.value.sales : null), () => setS(null));
  }, [id]);
  if (!s || !Array.isArray(s.criteria)) return null;
  const fix = (key: string, state: string) => invoke<{ sales: SalesSummary }>("pn_call_sales", { id, key, state }).then((r) => setS(r.sales), (e) => report("m.problem.sales", e));
  const plan = s.method_score?.plan;
  return (
    <div className="sub" data-testid="call-sales">
      <h3>{t("m.page.sales")}</h3>
      {s.scorecard && <p>{t("m.page.known", { n: s.scorecard.known, total: s.scorecard.total })}{plan?.has ? `, ${t("m.page.plan", { n: plan.points, total: plan.planned * 2 })}` : ""}</p>}
      <div className="chips" role="group" aria-label={t("m.page.sales")}>
        {s.criteria.filter((c) => !c.skip).map((c) => (
          <button key={critKey(c)} className={`chip ${c.state}`} title={c.what || ""} onClick={() => fix(critKey(c), NEXT_STATE[c.state])}
            aria-label={t("m.page.crit", { key: critKey(c).toUpperCase(), state: t(`m.state.${c.state}`) })}>
            {critKey(c).toUpperCase()}: {t(`m.state.${c.state}`)}
          </button>
        ))}
      </div>
      <p className="muted">{t("m.page.fixHint")}</p>
      {s.next_step?.what ? <p>{t("m.page.next", { what: s.next_step.what })}{s.next_step.due ? `, ${s.next_step.due}` : ""}</p> : <p className="warn">{t("m.page.noNext")}</p>}
      {s.risks && s.risks.length > 0 && <ul className="lines">{s.risks.map((r, i) => <li key={i}>{t(`m.risk.${r.kind}`)}{r.what ? `: ${r.what}` : ""}</li>)}</ul>}
    </div>
  );
}

// ---------- Your talk and Rehearse (B18, B20) ----------

function Clock({ start }: { start: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const i = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(i); }, []);
  return <span className="big">{mmss((now - start) / 1000)}</span>;
}

export function TalkScreen({ t, lang, m, report }: { t: T; lang: Lang; m: ModesCtx; report: Report }) {
  const id = m.talk!.id;
  const [talk, setTalk] = useState<Talk | null>(null);
  const [mode, setMode] = useState(m.talk!.mode);
  const h = useRef<HTMLHeadingElement>(null);
  const load = () => invoke<Talk>("pn_talk", { id, cmd: "show" }).then(setTalk, (e) => report("m.problem.talk", e));
  useEffect(() => { load(); h.current?.focus(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const edit = (n: number, set: Record<string, unknown>) => invoke("pn_talk", { id, cmd: "edit", n, set }).then(load, (e) => report("m.problem.talk", e));
  return (
    <main className="screen" aria-labelledby="h">
      <h1 ref={h} tabIndex={-1} id="h">{mode === "edit" ? t("m.talk.title") : t("m.rehearse.title")}</h1>
      {!talk ? <p className="muted">{t("m.set.loading")}</p> : mode === "edit" ? (
        <>
          <p className="muted">{t("m.talk.total", { mine: mmss(mineSeconds(talk)), total: mmss(talk.total_sec) })}</p>
          {talk.rehearsal.last && <p>{t("m.talk.last", { score: talk.rehearsal.last.score })}{talk.rehearsal.before_update ? ` (${t("m.talk.beforeUpdate")})` : ""}</p>}
          <ol className="slides">
            {talk.slides.map((s) => (
              <li key={s.n} className={s.mine ? "" : "other"}>
                <div className="row">
                  <b>{s.n}. {s.title}</b>
                  <span className="muted">{s.mine ? t("m.talk.mine") : t("m.talk.theirs", { who: s.speaker || t("m.talk.colleague") })}</span>
                  <label>{t("m.talk.sec")} <input type="number" min={10} max={3600} defaultValue={s.sec} style={{ width: "5em" }}
                    onBlur={(e) => { const v = Number(e.target.value); if (v && v !== s.sec) edit(s.n, { sec: v }); }} /></label>
                  <label className="check"><input type="checkbox" checked={s.skip} onChange={(e) => edit(s.n, { skip: e.target.checked })} /> {t("m.talk.skip")}</label>
                </div>
                <textarea rows={2} aria-label={t("m.talk.say", { n: s.n })} defaultValue={s.say} onBlur={(e) => { if (e.target.value !== s.say) edit(s.n, { say: e.target.value }); }} />
              </li>
            ))}
          </ol>
          <div className="row actions">
            <button onClick={m.closeTalk}>{t("app.back")}</button>
            <button className="primary" onClick={() => { allow("presentation").then((ok) => ok && setMode("rehearse"), () => setMode("rehearse")); }}>{t("m.rehearse.open")}</button>
          </div>
        </>
      ) : (
        <Rehearse t={t} lang={lang} id={id} talk={talk} report={report} done={() => { load(); setMode("edit"); }} back={m.closeTalk} />
      )}
    </main>
  );
}

function Rehearse({ t, lang, id, talk, report, done, back }: { t: T; lang: Lang; id: string; talk: Talk; report: Report; done: () => void; back: () => void }) {
  const steps = talk.steps;
  const [i, setI] = useState(-1);
  const [start, setStart] = useState(0);
  const [actual, setActual] = useState<Record<number, number>>({});
  const [qs, setQs] = useState<Question[] | null>(null);
  const [answers, setAnswers] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<RehearsalResult | null>(null);
  const [applied, setApplied] = useState(false);
  const next = () => {
    const now = Date.now();
    const cur = steps[i];
    if (cur) setActual((a) => ({ ...a, [cur.n]: Math.round((now - start) / 1000) }));
    setStart(now);
    if (i + 1 < steps.length) setI(i + 1);
    else {
      setI(steps.length);
      setBusy(true);
      invoke<{ items: Question[] }>("pn_rehearse", { id, cmd: "questions", lang }).then((r) => { setQs(r.items ?? []); setAnswers((r.items ?? []).map(() => "")); }, (e) => { setQs([]); report("m.problem.rehearse", e); }).finally(() => setBusy(false));
    }
  };
  const score = () => {
    setBusy(true);
    const a = (qs ?? []).map((q, k) => ({ q: q.q, a: answers[k] ?? "", slide: q.slide }));
    invoke<{ answers: Scored[]; overall: string }>("pn_rehearse", { id, cmd: "score", lang, answers: a })
      .then((r) => invoke<RehearsalResult>("pn_talk", { id, cmd: "result", actual, scored: r.answers, overall: r.overall }))
      .then(setResult, (e) => report("m.problem.rehearse", e)).finally(() => setBusy(false));
  };
  const apply = () => result && invoke("pn_talk", { id, cmd: "apply", proposal: result.proposal }).then(() => setApplied(true), (e) => report("m.problem.talk", e));
  let body: ReactNode;
  if (!steps.length) body = <p className="muted">{t("m.rehearse.none")}</p>;
  else if (i < 0) body = (
    <>
      <p>{t("m.rehearse.body", { n: steps.length, min: talk.rehearsal.minutes ?? Math.ceil(talk.mine_sec / 60) + 4 })}</p>
      <p className="note">{t("m.rehearse.private")}</p>
      <button className="primary" onClick={next}>{t("m.rehearse.start")}</button>
    </>
  );
  else if (i < steps.length) {
    const s = steps[i]!;
    body = (
      <div data-testid="rehearse-step">
        <p className="muted">{t("m.rehearse.step", { n: i + 1, total: steps.length, budget: mmss(s.secs) })}</p>
        <h2>{s.title}</h2>
        <ul>{s.say.map((l, k) => <li key={k}>{l}</li>)}</ul>
        <p><Clock start={start} /></p>
        <button className="primary" onClick={next}>{i + 1 < steps.length ? t("m.rehearse.next") : t("m.rehearse.toQuestions")}</button>
      </div>
    );
  } else if (!result) body = (
    <div data-testid="rehearse-questions">
      {busy && !qs && <p className="muted" aria-live="polite">{t("m.rehearse.asking")}</p>}
      {(qs ?? []).map((q, k) => (
        <label className="field" key={k}><b>{q.q}</b>{q.why && <span className="muted">{q.why}</span>}
          <textarea rows={3} value={answers[k] ?? ""} onChange={(e) => setAnswers(answers.map((a, j) => (j === k ? e.target.value : a)))} />
        </label>
      ))}
      {qs && <button className="primary" disabled={busy} onClick={score}>{busy ? t("m.rehearse.scoring") : t("m.rehearse.score")}</button>}
    </div>
  );
  else body = (
    <div data-testid="rehearse-result">
      <p className="big"><b>{t("m.rehearse.result", { score: result.score })}</b></p>
      <p>{t("m.rehearse.time", { ran: mmss(result.ran), plan: mmss(result.plan) })}{result.over_by ? ` ${t("m.rehearse.over", { by: result.over_by })}` : ""}</p>
      {result.over_list && <p>{t("m.rehearse.overSlides", { list: result.over_list })}</p>}
      {result.overall && <p>{result.overall}</p>}
      {result.proposal.slides.length > 0 && !applied && <button className="primary" onClick={apply}>{t("m.rehearse.apply", { n: result.proposal.slides.length })}</button>}
      {applied && <p aria-live="polite">{t("m.rehearse.applied")}</p>}
      <div className="row actions"><button onClick={done}>{t("m.talk.open")}</button></div>
    </div>
  );
  return (
    <>
      {body}
      <div className="row actions"><button onClick={back}>{t("app.back")}</button></div>
    </>
  );
}
