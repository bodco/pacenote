// The Team tab's people and calendar views (team calls, 2026-12-23): people as toggle buttons, and Day (a column per
// person on a time line), Week and Month. Pure views over the calls the Team tab loaded; the maths is teamdays.ts.
import { useState } from "react";
import type { T } from "./i18n";
import { length, rowTitle, type TeamCall } from "./team";
import { addDays, byDay, clockOf, columns, dayKey, hoursOf, hue, initials, layout, monthGrid, started, weekDays, weekdayOf, type Col } from "./teamdays";

type Common = { t: T; lang: string; calls: TeamCall[]; open: (id: string) => void };
const HOUR = 48;          // px of one hour on the day's time line

/** The person's circle; their name is said next to it or in the hint. */
export function Avatar({ id, name, hint }: { id: string; name: string; hint?: boolean }) {
  return <span className="avatar" style={{ background: `hsl(${hue(id)} 55% 80%)` }} aria-hidden={hint ? undefined : true} title={hint ? name : undefined}
    role={hint ? "img" : undefined} aria-label={hint ? name : undefined}>{initials(name)}</span>;
}

/** A row of choices, one pressed. */
export function Seg<K extends string>({ label, value, items, set }: { label: string; value: K; items: { id: K; text: string; title?: string }[]; set: (k: K) => void }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {items.map((i) => <button key={i.id} type="button" aria-pressed={value === i.id} title={i.title} onClick={() => set(i.id)}>{i.text}</button>)}
    </div>
  );
}

const FIRST = 12;

/** One or several people; none pressed means everyone. */
export function PeopleBar({ t, people, picked, set }: { t: T; people: Col[]; picked: string[]; set: (ids: string[]) => void }) {
  const [all, setAll] = useState(false);
  if (people.length < 2) return null;
  const shown = all || people.length <= FIRST + 1 ? people : people.filter((p, i) => i < FIRST || picked.includes(p.id));
  return (
    <div className="people" role="group" aria-label={t("share.people")}>
      {shown.map((p) => (
        <button key={p.id} type="button" className="person" aria-pressed={picked.includes(p.id)}
          title={t("share.people.help")} onClick={() => set(picked.includes(p.id) ? picked.filter((x) => x !== p.id) : [...picked, p.id])}>
          <Avatar id={p.id} name={p.name} />{p.name}
        </button>
      ))}
      {shown.length < people.length && <button type="button" className="person" onClick={() => setAll(true)}>{t("share.people.more", { n: people.length - shown.length })}</button>}
      {picked.length > 0 && <button type="button" className="person" onClick={() => set([])}>{t("team.f.everyone")}</button>}
    </div>
  );
}

export function callsText(t: T, n: number, lang: string): string {
  const p = new Intl.PluralRules(lang === "uk" ? "uk" : "en").select(n);
  return t(`share.calls.${p === "one" || p === "few" ? p : "many"}`, { n });
}

/** The words of one call for its hint and a screen reader: a private one has the person, the time and the length. */
export function callWords(t: T, c: TeamCall, lang: string): string {
  const d = started(c);
  return [rowTitle(t, c), c.owner_name || t("team.someone"), d ? clockOf(d, lang) : "", length(c.duration_s),
    !c.is_private && c.comment_count ? t("share.count", { n: c.comment_count }) : ""].filter(Boolean).join(", ");
}

function CallBox({ t, lang, c, open, className, style, children }: Omit<Common, "calls"> & { c: TeamCall; className: string; style?: React.CSSProperties; children: React.ReactNode }) {
  const words = callWords(t, c, lang);
  return c.is_private ? <div className={`${className} private`} style={style} title={`${words}. ${t("team.private.help")}`} data-call={c.id}>{children}</div>
    : <button type="button" className={className} style={style} title={words} aria-label={words} data-call={c.id} onClick={() => open(c.id)}>{children}</button>;
}

export function DayView({ t, lang, calls, open, at, people, picked, now = new Date() }: Common & { at: Date; people: Col[]; picked: string[]; now?: Date }) {
  const day = byDay(calls).get(dayKey(at)) ?? [];
  const cols = columns(people, picked, day).map((p) => ({ ...p, blocks: layout(day.filter((c) => c.owner_id === p.id)) }));
  const [from, to] = hoursOf(cols.flatMap((c) => c.blocks));
  const hours = Array.from({ length: to - from + 1 }, (_, i) => from + i);
  const y = (min: number) => ((min - from * 60) / 60) * HOUR;
  const mins = now.getHours() * 60 + now.getMinutes();
  const line = dayKey(now) === dayKey(at) && mins >= from * 60 && mins <= to * 60;
  return (
    <div className="dayview" data-testid="team-day">
      <div className="daygrid" style={{ gridTemplateColumns: `44px ${cols.map((c) => `minmax(${Math.max(130, 76 * Math.max(1, ...c.blocks.map((b) => b.lanes)))}px, 1fr)`).join(" ")}` }}>
        <span />
        {cols.map((c) => <div key={c.id} className="dayhead"><Avatar id={c.id} name={c.name} /><span>{c.name || t("team.someone")}</span></div>)}
        <div className="dayhours" style={{ height: y(to * 60) + 10 }} aria-hidden="true">
          {hours.map((h) => <span key={h} style={{ top: y(h * 60) }}>{h}:00</span>)}
        </div>
        {cols.map((c) => (
          <div key={c.id} className="daycol" role="group" aria-label={c.name || t("team.someone")} data-testid={`day-${c.id}`}>
            {hours.map((h) => <i key={h} style={{ top: y(h * 60) }} />)}
            {line && <i className="now" style={{ top: y(mins) }} />}
            {c.blocks.map((b) => (
              <CallBox key={b.call.id} t={t} lang={lang} c={b.call} open={open} className="dayblock"
                style={{ top: y(b.top), height: y(b.end) - y(b.top) - 2, left: `calc(${(b.lane / b.lanes) * 100}% + 2px)`, width: `calc(${100 / b.lanes}% - 4px)` }}>
                <b>{rowTitle(t, b.call)}</b>
                {b.end - b.top >= 45 && <span>{b.call.start ? clockOf(new Date(b.call.start), lang) : ""}, {length(b.call.duration_s)}</span>}
              </CallBox>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function WeekView({ t, lang, calls, open, at, openDay }: Common & { at: Date; openDay: (d: Date) => void }) {
  const map = byDay(calls);
  const days = weekDays(at, map);
  const today = dayKey(new Date());
  return (
    <div className="weekview" data-testid="team-week" style={{ gridTemplateColumns: `repeat(${days.length}, minmax(104px, 1fr))` }}>
      {days.map((d) => (
        <section key={dayKey(d)} aria-label={d.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { weekday: "long", day: "numeric", month: "long" })}>
          <button type="button" className="weekhead" aria-current={dayKey(d) === today ? "date" : undefined} title={t("share.openDay")} onClick={() => openDay(d)}>
            {weekdayOf(d, lang)} <b>{d.getDate()}</b>
          </button>
          {(map.get(dayKey(d)) ?? []).map((c) => (
            <CallBox key={c.id} t={t} lang={lang} c={c} open={open} className="weekcard">
              <span className="weektop">{clockOf(new Date(c.start as string), lang)}{c.is_private ? `, ${length(c.duration_s)}` : ""}<Avatar id={c.owner_id} name={c.owner_name} /></span>
              <b>{rowTitle(t, c)}</b>
            </CallBox>
          ))}
        </section>
      ))}
    </div>
  );
}

const FACES = 4;

export function MonthView({ t, lang, calls, at, openDay }: Omit<Common, "open"> & { at: Date; openDay: (d: Date) => void }) {
  const map = byDay(calls);
  const g = monthGrid(at, map);
  const today = dayKey(new Date());
  const monday = new Date(2026, 0, 5);
  return (
    <div className="monthview" data-testid="team-month" style={{ gridTemplateColumns: `repeat(${g.days}, minmax(0, 1fr))` }}>
      {Array.from({ length: g.days }, (_, i) => <span key={i} className="muted" aria-hidden="true">{weekdayOf(addDays(monday, i), lang)}</span>)}
      {g.weeks.flatMap((w, wi) => w.map((d, i) => {
        if (!d) return <span key={`${wi}-${i}`} />;
        const day = map.get(dayKey(d)) ?? [];
        const who = [...new Map(day.map((c) => [c.owner_id, c.owner_name || t("team.someone")]))];
        const words = [d.toLocaleDateString(lang === "uk" ? "uk-UA" : "en-US", { weekday: "long", day: "numeric", month: "long" }),
          day.length ? callsText(t, day.length, lang) : "", who.map((x) => x[1]).join(", ")].filter(Boolean).join(". ");
        return (
          <button key={dayKey(d)} type="button" className="monthday" aria-label={words} title={words} aria-current={dayKey(d) === today ? "date" : undefined} onClick={() => openDay(d)}>
            <span className="monthtop"><b>{d.getDate()}</b>{day.length > 0 && <span className="muted">{callsText(t, day.length, lang)}</span>}</span>
            <span className="faces">
              {who.slice(0, FACES).map(([id, name]) => <Avatar key={id} id={id} name={name} />)}
              {who.length > FACES && <span className="muted">+{who.length - FACES}</span>}
            </span>
          </button>
        );
      }))}
    </div>
  );
}
