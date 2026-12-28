// PB-403 (parity E9, gap M02): Home as the Mac's Day screen (Daybook/DayHome.swift, DayBoard): the next call on top with
// its time, the state of its preparation and one main action; the week as a strip of days and the open day as a time
// line in project colours; two calls at the same time ask which one is joined (never picked). The rules are the
// core's (`livetips_m0.day_plan day`, DayPlan.swift): the strip, the lanes, the standing of a call, the call the screen
// opens on and the PM's choice in the Mac's day-choices.json. The calendar's events are Up next's read (gcal.rs),
// to the end of the week; the recorded calls are the PM's own list.
import { useEffect, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { CallRow, Ctx } from "./ctx";
import { optional } from "./optional";
import { parseUpNext, REFRESH_MS, whenText, type UpEvent, type UpNextData } from "./calendar";
import { usePageTimer } from "./pagetimer";
import { openMeeting } from "./launch";
import { eventOf, emptyKey } from "./UpNext";
import { PhonePrepLine, usePhonePreps } from "./phoneprep";
import { usePrepared, prepBaseFor } from "./prep";
import { LanguagePicker } from "./calllangview";
import { colourVars } from "./palette";
import { Card, Chip, Columns, TimeItem } from "./daybook";

export type Standing = ["alone"] | ["ask", string[]] | ["joined", string[]] | ["left", string];
export type DayRow = {
  id: string; kind: "event" | "recording"; start: string; end: string; lane: [number, number];
  project: string | null; slot: number | null; over: boolean; standing: Standing;
  /** the recorded call that belongs to this event ("rec:<id>"): the event is over and opens that call */
  record?: string;
};
export type DayView = {
  day: string; strip: string[]; hours: [number, number]; rows: DayRow[]; dots: Record<string, (number | null)[]>; opening: string | null;
  /** the next call's own row, also when it is on another day than the one shown */
  openingRow: DayRow | null;
};

/** The core's answer, or null when it is not one. */
export function parseDay(v: unknown): DayView | null {
  const o = v as Partial<DayView> & { ok?: boolean; opening_row?: DayRow | null } | null;
  if (!o || o.ok === false || !Array.isArray(o.rows) || typeof o.day !== "string") return null;
  return {
    day: o.day, strip: Array.isArray(o.strip) ? o.strip : [], hours: Array.isArray(o.hours) ? o.hours : [9, 17],
    rows: o.rows, dots: o.dots && typeof o.dots === "object" ? o.dots : {}, opening: typeof o.opening === "string" ? o.opening : null,
    openingRow: o.opening_row && typeof o.opening_row === "object" ? o.opening_row : null,
  };
}

/** Hours from now to the end of this week's Sunday (the strip's last day), 1 to 168: how far the calendar is read. */
export function weekAhead(now: Date): number {
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate() + (7 - ((now.getDay() + 6) % 7)));
  return Math.max(1, Math.min(168, Math.ceil((end.getTime() - now.getTime()) / 3_600_000)));
}

/** A day as the core and the strip name it (the computer's own calendar). */
export function dayKey(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** The PM's recorded calls for the time line: their ids keep a prefix, so they never meet an event's key. */
export function recordingsOf(recent: CallRow[]): { id: string; title: string; start: string; minutes: number | null }[] {
  return recent.filter((r) => r.date && r.time).map((r) => ({ id: "rec:" + r.id, title: r.title, start: `${r.date}T${r.time}:00`, minutes: r.minutes }));
}

/** Calls at the same time stand in one row, side by side (their lane's columns); every other call stands alone. */
export function laneGroups(rows: DayRow[]): DayRow[][] {
  const out: DayRow[][] = [];
  let until = 0;
  for (const r of [...rows].sort((a, b) => Date.parse(a.start) - Date.parse(b.start) || a.lane[0] - b.lane[0])) {
    const s = Date.parse(r.start);
    const last = out[out.length - 1];
    if (last && r.lane[1] > 1 && last[0]!.lane[1] > 1 && s < until) {
      last.push(r);
      until = Math.max(until, Date.parse(r.end));
    } else {
      out.push([r]);
      until = Date.parse(r.end);
    }
  }
  return out.map((g) => g.sort((a, b) => a.lane[0] - b.lane[0]));
}

const hhmm = (iso: string, lang: string) =>
  new Intl.DateTimeFormat(lang === "uk" ? "uk-UA" : "en-US", { hour: "2-digit", minute: "2-digit" }).format(new Date(iso));

/** The day's state: the calendar read, the core's plan of the open day, the call the PM clicked. */
export function useDay(c: Ctx) {
  const [up, setUp] = useState<UpNextData | null>(null);
  const [off, setOff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<DayView | null>(null);
  const [day, setDay] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const load = () => {
    setBusy(true);
    optional<unknown>("pn_upnext", { aheadH: weekAhead(new Date(c.now || Date.now())) }).then(
      (r) => { setBusy(false); if (r.available) setUp(parseUpNext(r.value)); else setOff(true); },
      (e) => { setBusy(false); setOff(true); c.report("problem.upnext", e); },
    );
  };
  usePageTimer(load, REFRESH_MS);
  const events = up?.enabled ? up.events : [];
  const minute = Math.floor((c.now || Date.now()) / 60_000);
  const body = (extra?: Record<string, unknown>) => ({
    now: new Date(c.now || Date.now()).toISOString(), day: day ?? undefined,
    events: events.map((e) => ({ id: e.key, title: e.title, start: e.start, end: e.end })),
    recordings: recordingsOf(c.recent), ...extra,
  });
  // the read of the calendar the last finished plan was made from: until it is the current one the card waits, so a
  // calendar that has not answered yet is never "No calls today"
  const [planned, setPlanned] = useState<UpNextData | "none" | null>(null);
  const plan = (op: "day" | "join", extra?: Record<string, unknown>) => {
    const from = up ?? "none";
    return optional<unknown>("pn_day_plan", { op, body: body(extra) }).then(
      (r) => { if (r.available) setView(parseDay(r.value)); setPlanned(from); },
      (e) => { setPlanned(from); c.report("problem.day", e); });
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void plan("day"); }, [up, c.recent, day, minute]);
  // PB-453 (H22): which calls the server prepared from the phone (every call still ahead, as Up next asked)
  const phone = usePhonePreps(events.filter((e) => e.place !== "missed")
    .map((e) => ({ id: e.key, uid: typeof e.uid === "string" && e.uid ? e.uid : e.id, start: e.start, title: e.title })));
  // only the first answer is waited for: a refresh keeps the card (and an open language panel, the focus) as it is
  const fresh = (off || up !== null) && planned === (up ?? "none");
  const [once, setOnce] = useState(false);
  useEffect(() => { if (fresh) setOnce(true); }, [fresh]);
  const settled = once || fresh;
  return {
    up, off, busy, view, events, load, selected, phone, settled,
    day: view?.day ?? day,
    open: (d: string) => { setDay(d); setSelected(null); },
    select: setSelected,
    join: (id: string) => { setSelected(id); void plan("join", { id }); },
  };
}
export type Day = ReturnType<typeof useDay>;

/** Whether the call's Meeting Sheet is made (the core's `sheetcall find`, as Prepare reads it). */
function usePrepState(title: string): "ready" | "none" | null {
  const prepared = usePrepared();
  const [s, setS] = useState<"ready" | "none" | null>(null);
  useEffect(() => {
    if (!title) return;
    let on = true;
    invoke<{ found: boolean }>("pn_sheet", { cmd: "find", req: { title } }).then((f) => on && setS(f?.found ? "ready" : "none"), () => on && setS(null));
    return () => { on = false; };
  }, [title, prepared]);
  return prepared && prepBaseFor(title, prepared) ? "ready" : s;
}

export type Actions = {
  canStart: boolean; openNotes: (id: string) => void;
  /** Prepare from the next call: Plan a call with its title, and its Start keeps the event */
  prepare: (title: string, ev?: UpEvent) => void;
  newCall: () => void; planCall: () => void; transcribe: () => void; goSettings: () => void;
};

/** The day on Home: the next call (or what replaces it, a form) on top of the main column with what follows it, the
 *  week's time line on top of the side column. */
export function DayBoard({ c, a, top, instead, main, side, wide }: {
  c: Ctx; a: Actions; top?: ReactNode; instead?: ReactNode; main?: ReactNode; side?: ReactNode;
  /** PB-402: Expert preparation takes the whole window: no column beside the form (the form itself stays mounted) */
  wide?: boolean;
}) {
  const d = useDay(c);
  return (
    <Columns
      main={<>{top}{instead ?? <NextCall c={c} d={d} a={a} />}{main}</>}
      side={wide ? undefined : <><DayLine c={c} d={d} a={a} />{side}</>}
    />
  );
}

/** The open call of the day: the one the PM clicked, else the one the core opens on (the next one, also on another
 *  day). One card whatever it shows, so the keys and Narrator stay in place while it fills; until the calendar and
 *  the core have answered it waits (never "No calls today" too early). */
export function NextCall({ c, d, a }: { c: Ctx; d: Day; a: Actions }) {
  const rows = d.view?.rows ?? [];
  const id = d.selected ?? d.view?.opening ?? null;
  const row = rows.find((r) => r.id === id) ?? (d.view?.openingRow?.id === id ? d.view.openingRow : null);
  const ev = id ? d.events.find((e) => e.key === id) ?? null : null;
  const recId = row?.record ?? (id?.startsWith("rec:") ? id : null);
  const rec = recId ? c.recent.find((r) => "rec:" + r.id === recId) ?? null : null;
  let body: ReactNode;
  if (!d.settled) body = null;
  else if (row?.standing[0] === "ask" && ev && !row.over) body = <Ask c={c} d={d} row={row} />;
  else if (rec) body = <Recorded c={c} a={a} rec={rec} />;
  else if (ev && row?.over) body = <Missed c={c} a={a} ev={ev} />;
  else if (ev) body = <Ahead c={c} d={d} a={a} ev={ev} row={row} phone={d.phone[ev.key] as string | undefined} />;
  else body = <NoCall c={c} d={d} a={a} />;
  return (
    <section className="card day-hero" aria-labelledby="h-next" aria-busy={!d.settled || undefined} data-testid="next-call"
      style={body && ev && !row?.over ? colourVars(row?.slot) : undefined}>
      {body}
    </section>
  );
}

function Ask({ c, d, row }: { c: Ctx; d: Day; row: DayRow }) {
  const { t } = c;
  const now = new Date(c.now || Date.now());
  const ids = [row.id, ...(row.standing[1] as string[])];
  const all = ids.map((x) => d.events.find((e) => e.key === x)).filter((e): e is UpEvent => !!e);
  const slotOf = (k: string) => (d.view?.rows ?? []).find((r) => r.id === k)?.slot ?? (d.view?.openingRow?.id === k ? d.view.openingRow.slot : null);
  return (
    <>
      <h2 id="h-next">{t(all.length === 2 ? "day.which.two" : "day.which.many")}</h2>
      <div className="day-ask">
        {all.map((e) => (
          <div key={e.key} className="day-ask-call" style={colourVars(slotOf(e.key))}>
            <span className="muted">{whenText(t, c.lang, e, now)}</span>
            <b>{e.title || t("upnext.untitled")}</b>
            <button className="primary" aria-label={`${t("day.join")}: ${e.title || t("upnext.untitled")}`} onClick={() => d.join(e.key)}>{t("day.join")}</button>
          </div>
        ))}
      </div>
    </>
  );
}

function Recorded({ c, a, rec }: { c: Ctx; a: Actions; rec: CallRow }) {
  const { t } = c;
  return (
    <>
      <p className="muted">{rec.date}{rec.time ? ` ${rec.time}` : ""}</p>
      <h2 id="h-next">{rec.title}</h2>
      <p><Chip>{t("home.state.recorded")}</Chip></p>
      <div className="row"><button className="primary" onClick={() => a.openNotes(rec.id)}>{t("home.hero.openCall")}</button></div>
    </>
  );
}

function Missed({ c, a, ev }: { c: Ctx; a: Actions; ev: UpEvent }) {
  const { t } = c;
  return (
    <>
      <p className="muted">{whenText(t, c.lang, ev, new Date(c.now || Date.now()))}</p>
      <h2 id="h-next">{ev.title || t("upnext.untitled")}</h2>
      <p className="muted">{t("home.missed.sub")}</p>
      <div className="row"><button className="primary" onClick={a.transcribe}>{t("home.empty.transcribe")}</button></div>
    </>
  );
}

function Ahead({ c, d, a, ev, row, phone }: { c: Ctx; d: Day; a: Actions; ev: UpEvent; row: DayRow | null; phone?: string }) {
  const { t } = c;
  const now = new Date(c.now || Date.now());
  const title = ev.title || t("upnext.untitled");
  const prep = usePrepState(title);
  const mins = Math.ceil((Date.parse(ev.start) - now.getTime()) / 60_000);
  const soon = mins > 0 && mins < 90 ? t("day.in", { n: mins }) : mins <= 0 ? t("day.begun") : "";
  const start = () => startEvent(c, ev);
  const others = row?.standing[0] === "joined" ? row.standing[1] as string[] : row?.standing[0] === "left" ? [row.standing[1] as string] : [];
  const left = row?.standing[0] === "left";
  const startBtn = (main: boolean) => (
    <button key="start" className={main ? "primary" : ""} disabled={!a.canStart} onClick={start} aria-label={t("upnext.start", { title })}>{t("home.call.start")}</button>
  );
  // keyed: each button keeps its node (focus, Narrator) when the two swap places as the preparation's state arrives
  const prepBtn = (main: boolean) => <button key="prep" className={main ? "primary" : ""} onClick={() => a.prepare(title, ev)}>{t("day.prep.run")}</button>;
  return (
    <>
      <p className="muted"><span data-testid="next-when">{whenText(t, c.lang, ev, now)}</span>{soon && <span>{`, ${soon}`}</span>}</p>
      <h2 id="h-next">{title}</h2>
      <p data-testid="next-prep">
        {prep !== null && <Chip>{prep === "ready" ? t("home.state.ready") : t("home.state.notReady")}</Chip>}
      </p>
      <div className="row">
        {/* one main action: Start once the call is prepared, Prepare before it */}
        {prep === "ready" ? [startBtn(true), prepBtn(false)] : [prepBtn(true), startBtn(false)]}
        <LanguagePicker t={t} ui={c.lang} label={t("home.call.lang")} codes={c.langs} on={c.setLangs} />
      </div>
      {phone && <PhonePrepLine t={t} url={phone} report={c.report} />}
      {others.map((o) => {
        const e = d.events.find((x) => x.key === o);
        if (!e) return null;
        return (
          <p key={o} className="row day-other">
            <span className="muted">{t(left ? "day.youJoin" : "day.sameTime", { title: e.title || t("upnext.untitled") })}</span>
            <button className="link" title={t("day.swap.help")} onClick={() => d.join(left ? ev.key : o)}>{t("day.swap")}</button>
          </p>
        );
      })}
    </>
  );
}

/** Starts the call of a calendar event: its title, its id for the meeting's lock (D2), its end for the time coach
 *  (B25), the shell told which event it was (PB-197), and its link opened where the series opened before (D11). */
export function startEvent(c: Ctx, ev: UpEvent, title?: string) {
  const name = title ?? (ev.title || c.t("upnext.untitled"));
  optional("pn_upnext_started", { key: ev.key }).catch(() => {});
  c.startCall(undefined, name, eventOf(ev));
  if (ev.link) openMeeting(name, ev.link, c.report);
}

function NoCall({ c, d, a }: { c: Ctx; d: Day; a: Actions }) {
  const { t } = c;
  const today = d.day === dayKey(new Date(c.now || Date.now()));
  const rows = d.view?.rows ?? [];
  return (
    <>
      <h2 id="h-next">{t(rows.length ? "day.over" : today || !d.day ? "day.free.today" : "day.free")}</h2>
      {/* the call by hand is the one Start a call now under this card (PB-403) */}
      <div className="row"><button onClick={a.planCall}>{t("home.planCall")}</button></div>
      {d.up?.enabled && d.up.empty && (
        <p className="muted" data-testid="upnext-empty">{t(emptyKey(d.up))} <button className="link" onClick={a.goSettings}>{t("upnext.empty.open")}</button></p>
      )}
      {d.up?.enabled && !d.up.empty && d.events.length === 0 && (
        <p className="muted" data-testid="upnext-empty">{t("upnext.empty.none", { accounts: d.up.accounts.map((x) => x.email).join(", ") })}</p>
      )}
    </>
  );
}

/** The week's strip and the open day as a time line, the calls in their projects' colours. */
export function DayLine({ c, d, a }: { c: Ctx; d: Day; a?: Actions }) {
  const { t, lang } = c;
  const v = d.view;
  if (!v) return null;
  const now = new Date(c.now || Date.now());
  const wd = new Intl.DateTimeFormat(lang === "uk" ? "uk-UA" : "en-US", { weekday: "short" });
  const title = (r: DayRow) => r.kind === "recording"
    ? c.recent.find((x) => "rec:" + x.id === r.id)?.title ?? ""
    : d.events.find((e) => e.key === r.id)?.title || t("upnext.untitled");
  const open = d.selected ?? v.opening;
  // PB-402: every call still ahead has its own Prepare, with its name and its event, so a planned call's name is never typed again
  const prepareOf = (r: DayRow) => {
    const e = r.kind === "event" && !r.over && !r.record && r.standing[0] !== "left" ? d.events.find((x) => x.key === r.id) : undefined;
    if (!e || !a) return undefined;
    const name = e.title || t("upnext.untitled");
    return { text: t("day.prep.run"), label: t("upnext.prepare", { title: name }), run: () => a.prepare(name, e) };
  };
  return (
    <Card id="h-dayline" title={t("home.week.line")} testId="day-line">
      <div className="row">
        {v.day !== dayKey(now) && <button className="link" onClick={() => d.open(dayKey(now))}>{t("home.today")}</button>}
        {d.up?.enabled && <button className="link" disabled={d.busy} onClick={d.load}>{d.busy ? t("upnext.refreshing") : t("upnext.refresh")}</button>}
      </div>
      <div className="day-strip" role="group" aria-label={t("home.week.line")}>
        {v.strip.map((k) => {
          const [y, m, dd] = k.split("-").map(Number) as [number, number, number];
          const date = new Date(y, m - 1, dd);
          return (
            <button key={k} type="button" className="day-strip-day" aria-pressed={k === v.day} onClick={() => d.open(k)}
              aria-label={new Intl.DateTimeFormat(lang === "uk" ? "uk-UA" : "en-US", { weekday: "long", day: "numeric", month: "long" }).format(date)}>
              <span>{wd.format(date)}</span><b>{dd}</b>
              <span className="day-dots" aria-hidden="true">{(v.dots[k] ?? []).slice(0, 4).map((s, i) => <span key={i} className="chip-dot" style={colourVars(s)} />)}</span>
            </button>
          );
        })}
      </div>
      {v.rows.length === 0 ? <p className="muted">{t(v.day === dayKey(now) ? "day.free.today" : "day.free")}</p> : (
        <div className="day-line">
          {laneGroups(v.rows).map((g) => (
            <div key={g[0]!.id} className={g.length > 1 ? "day-lanes" : undefined}>
              {g.map((r) => (
                <TimeItem key={r.id} time={`${hhmm(r.start, lang)}-${hhmm(r.end, lang)}`} title={title(r)} slot={r.slot}
                  look={r.kind === "recording" || r.record ? "over" : r.over || r.standing[0] === "left" ? "notMine" : "ahead"}
                  selected={r.id === open} lane={r.lane}
                  hint={r.over && r.kind === "event" && !r.record ? t("day.notRecorded.hint") : r.standing[0] === "left" ? t("day.left") : undefined}
                  open={() => d.select(r.id)} action={prepareOf(r)} />
              ))}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
