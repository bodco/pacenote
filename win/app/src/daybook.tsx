// PB-449 (parity E9): the frame of the Windows window, the Mac's Daybook layout (HomeView.dayRail, DayStage.swift,
// DayMenu.swift), for every look: a look changes only colours, type and corners (tokens.css, data-style), never where
// things stand. The side menu has the Mac's names and order; the screens keep their own content, and the cards that
// follow (the Day screen, Calls, the call page) fill the frame with the shared parts below: Card, Chip, Menu, TimeItem
// and the main and side columns.
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { T } from "./i18n";
import { colourVars, isSlot } from "./palette";
import "./daybook.css";

// ---------------------------------------------------------------- the signs of the side menu

const PATHS: Record<string, string> = {
  plus: "M12 5v14M5 12h14",
  calendar: "M4 7h16v13H4zM4 11h16M8 4v4M16 4v4",
  wave: "M3 12h2M7 8v8M11 5v14M15 8v8M19 11v2",
  check: "M4 6h10M4 12h10M4 18h10M17 5l1.5 1.5L21 4M17 11l1.5 1.5L21 10",
  people: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M16 5.5a3 3 0 0 1 0 5.5M18 14c1.8.8 3 2.8 3 6",
  search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5L21 21",
  building: "M5 21V4h9v17M14 9h5v12M8 8h3M8 12h3M8 16h3M3 21h18",
  sliders: "M4 7h10M18 7h2M4 17h4M12 17h8M16 5v4M10 15v4",
};

export function Sign({ name }: { name: keyof typeof PATHS | string }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false" fill="none" stroke="currentColor"
      strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={PATHS[name] ?? ""} />
    </svg>
  );
}

// ---------------------------------------------------------------- a menu (DayMenu)

/** DayMenuPlan.move: the row a key lands on. `enabled` is the rows in order; a disabled row is skipped; nothing
 * wraps (Up on the first row stays on it). `from` is the row now under the keys, null for none. */
export function menuMove(enabled: boolean[], from: number | null, m: "up" | "down" | "home" | "end"): number | null {
  const on = enabled.map((e, i) => (e ? i : -1)).filter((i) => i >= 0);
  if (on.length === 0) return null;
  if (m === "home") return on[0]!;
  if (m === "end") return on[on.length - 1]!;
  if (m === "down") {
    if (from === null) return on[0]!;
    return on.find((i) => i > from) ?? (on.includes(from) ? from : on[on.length - 1]!);
  }
  if (from === null) return on[on.length - 1]!;
  return [...on].reverse().find((i) => i < from) ?? (on.includes(from) ? from : on[0]!);
}

const MOVES: Record<string, "down" | "up" | "home" | "end" | undefined> = { ArrowDown: "down", ArrowUp: "up", Home: "home", End: "end" };

/** `danger`: a row that deletes, in red (the Mac's destructive menu item, PB-400). */
export type MenuItem ={ label: string; run: () => void; disabled?: boolean; help?: string; danger?: boolean } | "divider";

/** A button that opens a list of actions: Daybook's ground and ink, rows of at least 32 px. The arrows, Home and End
 * move (a disabled row is skipped), Enter and Space choose, Escape closes and gives the keys back to the button, Tab
 * closes. A choice closes the menu first and runs after it. */
export function Menu({ label, name, help, items, sign, className, buttonClass }: {
  label: string; name?: string; help?: string; items: MenuItem[]; sign?: string; className?: string; buttonClass?: string;
}) {
  const [open, setOpen] = useState(false);
  const [cur, setCur] = useState<number | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const listId = useId();
  const rows = items.filter((i): i is Exclude<MenuItem, "divider"> => i !== "divider");
  const enabled = rows.map((r) => !r.disabled);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) { setOpen(false); setCur(null); } };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  useEffect(() => {
    if (!open || cur === null) return;
    box.current?.querySelectorAll<HTMLElement>('[role="menuitem"]')[cur]?.focus();
  }, [open, cur]);

  const close = (back: boolean) => {
    setOpen(false);
    setCur(null);
    if (back) button.current?.focus();
  };
  const choose = (i: number | null) => {
    const r = i === null ? undefined : rows[i];
    if (!r || r.disabled) return;
    close(true);
    setTimeout(r.run, 0);
  };
  const keys = (e: KeyboardEvent) => {
    const move = MOVES[e.key];
    if (move) {
      e.preventDefault();
      if (!open) setOpen(true);
      setCur(menuMove(enabled, open ? cur : null, open ? move : move === "up" ? "end" : "home"));
    } else if (e.key === "Escape" && open) {
      e.preventDefault();
      close(true);
    } else if (e.key === "Tab" && open) {
      close(false);
    } else if ((e.key === "Enter" || e.key === " ") && open && e.target !== button.current) {
      e.preventDefault();
      choose(cur);
    }
  };
  let n = -1;
  return (
    <div className={"menu" + (className ? " " + className : "")} ref={box} onKeyDown={keys}>
      <button type="button" ref={button} className={buttonClass} aria-haspopup="menu" aria-expanded={open}
        aria-controls={open ? listId : undefined} aria-label={name} title={help}
        onClick={() => { if (open) close(false); else { setOpen(true); setCur(menuMove(enabled, null, "home")); } }}>
        {sign && <Sign name={sign} />}
        {label}
      </button>
      {open && (
        <div className="menu-list" role="menu" id={listId} aria-label={name ?? label}>
          {items.map((it, k) => {
            if (it === "divider") return <div key={"d" + k} role="separator" />;
            const i = ++n;
            return (
              <button key={i} type="button" role="menuitem" tabIndex={-1} aria-disabled={it.disabled || undefined} title={it.help}
                className={[cur === i ? "hot" : "", it.danger ? "danger" : ""].filter(Boolean).join(" ") || undefined} onMouseEnter={() => !it.disabled && setCur(i)} onClick={() => choose(i)}>
                {it.label}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- the side menu (HomeView.dayRail)

export type Place = "day" | "calls" | "tasks" | "team" | "settings";

/** A row of the side menu: a sign over its name. The name is the button's own text (Narrator reads it); `name`
 * gives a longer one where a short word would be read alone, `help` is the hover hint. */
export function RailItem({ sign, label, name, help, on, run }: { sign: string; label: string; name?: string; help?: string; on?: boolean; run: () => void }) {
  return (
    <button type="button" className="rail-item" aria-current={on ? "page" : undefined} aria-label={name} title={help ?? label} onClick={run}>
      <Sign name={sign} />
      {label}
    </button>
  );
}

/** The side menu, the Mac's order: New (a call now, plan a call, transcribe a recording), Day, Calls, Tasks, Team (a
 * team lead), Search (when there are calls), then below a line what is opened rarely: Console and Settings. */
export function SideMenu({ t, on, go, team, search, newCall, planCall, transcribe, openSearch, openConsole }: {
  t: T; on: Place | null; go: (p: Place) => void; team: boolean; search: boolean;
  newCall: () => void; planCall: () => void; transcribe: () => void; openSearch: () => void; openConsole?: () => void;
}) {
  return (
    <nav className="rail" aria-label={t("nav.label")}>
      <Menu className="rail-new" buttonClass="rail-item rail-new-button" sign="plus" label={t("day.new")} name={t("day.new.name")} help={t("day.new.helpWin")}
        items={[{ label: t("home.callNow"), run: newCall }, { label: t("home.planCall"), run: planCall, help: t("home.planCall.help") }, "divider",
          { label: t("tr.window"), run: transcribe }]} />
      <RailItem sign="calendar" label={t("day.nav")} on={on === "day"} run={() => go("day")} />
      <RailItem sign="wave" label={t("day.nav.calls")} help={t("home.allPast")} on={on === "calls"} run={() => go("calls")} />
      <RailItem sign="check" label={t("day.nav.tasks")} help={t("home.nav.tracker")} on={on === "tasks"} run={() => go("tasks")} />
      {team && <RailItem sign="people" label={t("team.tab")} on={on === "team"} run={() => go("team")} />}
      {search && <RailItem sign="search" label={t("day.nav.search")} name={t("home.search.title")} run={openSearch} />}
      <span className="rail-gap" />
      <div className="rail-rule" role="separator" />
      {openConsole && <RailItem sign="building" label={t("console.tab")} run={openConsole} />}
      <RailItem sign="sliders" label={t("day.nav.settings")} help={t("home.settings")} on={on === "settings"} run={() => go("settings")} />
    </nav>
  );
}

// ---------------------------------------------------------------- the page: main and side column

/** The two columns of a screen: what it is about, and what stands beside it (the side column goes under the main one
 * in a narrow window). */
export function Columns({ main, side }: { main: ReactNode; side?: ReactNode }) {
  return (
    <div className={"columns" + (side ? "" : " single")}>
      <div className="col-main">{main}</div>
      {side && <aside className="col-side">{side}</aside>}
    </div>
  );
}

/** A card: a heading and what belongs to it. */
export function Card({ id, title, children, testId }: { id: string; title: string; children: ReactNode; testId?: string }) {
  return (
    <section className="card" aria-labelledby={id} data-testid={testId}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

/** PB-452: the steps of a guide (the first start, the new project window) as a card in the side column: the open step
 * is marked for Narrator, the ones behind it are quieter. */
export function StepList({ title, names, at }: { title: string; names: string[]; at: number }) {
  return (
    <section className="card step-list" aria-label={title} data-testid="step-list">
      <h2>{title}</h2>
      <ol>
        {names.map((n, i) => (
          <li key={i} aria-current={i === at ? "step" : undefined} data-state={i < at ? "done" : i === at ? "now" : "next"}>{n}</li>
        ))}
      </ol>
    </section>
  );
}

/** The same steps in a row of chips, for a window with no room for a side column (the New project window). */
export function StepChips({ title, names, at }: { title: string; names: string[]; at: number }) {
  return (
    <ol className="step-chips" aria-label={title} data-testid="step-chips">
      {names.map((n, i) => (
        <li key={i} aria-current={i === at ? "step" : undefined}><Chip on={i === at}>{n}</Chip></li>
      ))}
    </ol>
  );
}

/** A small label, with the project's colour as a dot when it has one; a button when it does something. */
export function Chip({ children, slot, on, run, help }: { children: ReactNode; slot?: number | null; on?: boolean; run?: () => void; help?: string }) {
  const style = colourVars(slot);
  const dot = isSlot(slot) ? <span className="chip-dot" aria-hidden="true" /> : null;
  if (run) {
    return <button type="button" className="chip" style={style} aria-pressed={on} title={help} onClick={run}>{dot}{children}</button>;
  }
  return <span className="chip" style={style} title={help}>{dot}{children}</span>;
}

/** One call on the time line: its time and its title on the project's tint; a call that is over is quieter, one the
 * PM is not on has no fill. Calls at the same time stand side by side (`lane` from the core's DayPlan.lanes). */
export function TimeItem({ time, title, slot, look = "ahead", selected, hint, lane, open, action }: {
  time: string; title: string; slot?: number | null; look?: "ahead" | "over" | "notMine"; selected?: boolean; hint?: string;
  lane?: [number, number]; open?: () => void;
  /** PB-402: the row's own button (Prepare); a sibling of the row's button, never inside it */
  action?: { text: string; label: string; run: () => void };
}) {
  const [col, cols] = lane ?? [0, 1];
  const style = { ...colourVars(slot), width: `calc(${100 / cols}% - ${cols > 1 ? 4 : 0}px)`, marginLeft: `${(100 / cols) * col}%` };
  const item = (
    <button type="button" className="timeitem" data-look={look} data-proj={isSlot(slot) ? "" : undefined} aria-current={selected ? "true" : undefined}
      aria-label={`${time}, ${title}`} title={hint ?? `${time}, ${title}`} style={action ? colourVars(slot) : style} onClick={open}>
      <span className="timeitem-time">{time}</span>
      <span className="timeitem-title">{title}</span>
    </button>
  );
  if (!action) return item;
  return (
    <div className="timeitem-wrap" style={{ width: style.width, marginLeft: style.marginLeft }}>
      {item}
      <button type="button" className="timeitem-act" aria-label={action.label} onClick={action.run}>{action.text}</button>
    </div>
  );
}
