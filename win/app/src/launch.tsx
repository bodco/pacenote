// W15 (D11): Start from Up next also opens the meeting in the right place (MeetingLauncher, LaunchPanelView on the
// Mac). The rules are the core's (livetips_m0.meeting_launch through pn_open_meeting): the ways for this computer, the
// one remembered for the series, and Wrong place. The panel lives outside Home, so it stays while the call screen opens.
import { useSyncExternalStore } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";

export type Way = { id: string; kind: string; label: string };
export type Plan = { platform: string; auto: boolean; ways: Way[]; opened?: string };
export type Launch = { title: string; link: string; plan: Plan; opened: Way | null; choosing: boolean; failed: boolean; all: boolean };

export function planOf(v: unknown): Plan {
  const o = (v ?? {}) as Partial<Plan>;
  const ways = Array.isArray(o.ways) ? o.ways.filter((w) => w && typeof w.id === "string").map((w) => ({ id: w.id, kind: String(w.kind ?? ""), label: String(w.label ?? w.id) })) : [];
  return { platform: String(o.platform ?? ""), auto: !!o.auto, ways, opened: typeof o.opened === "string" ? o.opened : undefined };
}

/** The panel's state after a plan came back: opened in a way, or a choice to make (nothing remembered yet). */
export function fromPlan(title: string, link: string, plan: Plan): Launch {
  const opened = plan.ways.find((w) => w.id === plan.opened) ?? null;
  return { title, link, plan, opened, choosing: !opened, failed: false, all: false };
}

/** The ways to offer: all of them first, the others after Wrong place; at most 4 until "n more places". */
export function offered(l: Launch): { list: Way[]; more: number } {
  const list = l.choosing && l.opened ? l.plan.ways.filter((w) => w.id !== l.opened!.id) : l.plan.ways;
  return l.all || list.length <= 4 ? { list, more: 0 } : { list: list.slice(0, 4), more: list.length - 4 };
}

let current: Launch | null = null;
const subs = new Set<() => void>();
const set = (l: Launch | null) => { current = l; subs.forEach((f) => f()); };
export const launchStore = {
  get: () => current,
  set,
  subscribe: (f: () => void) => { subs.add(f); return () => { subs.delete(f); }; },
};

/** Opens the event's meeting: the remembered or only way at once, otherwise the panel asks. Never throws. */
export function openMeeting(title: string, link: string, report: (what: string, e: unknown) => void): Promise<void> {
  return invoke<unknown>("pn_open_meeting", { link, series: title }).then(
    (v) => { const p = planOf(v); if (p.ways.length) set(fromPlan(title, link, p)); },
    (e) => report("problem.openMeeting", e),
  );
}

export function LaunchPanel({ t }: { t: T }) {
  const l = useSyncExternalStore(launchStore.subscribe, launchStore.get);
  if (!l) return null;
  const pick = (w: Way) => invoke("pn_open_meeting", { link: l.link, series: l.title, way: w.id }).then(
    () => set({ ...l, opened: w, choosing: false, failed: false }),
    () => set({ ...l, failed: true }),
  );
  const wrong = () => {
    if (l.opened) invoke("pn_open_meeting", { link: l.link, series: l.title, way: l.opened.id, wrong: true }).catch(() => {});
    set({ ...l, choosing: true });
  };
  const { list, more } = offered(l);
  return (
    <section className="card launch" data-testid="launch-panel" aria-label={l.title}>
      <div className="row">
        <b>{l.title}</b>
        <button className="link" aria-label={t("common.close")} onClick={() => set(null)}>{t("common.close")}</button>
      </div>
      {l.opened && !l.choosing ? (
        <div className="row">
          <span>{t("launch.opened", { way: l.opened.label })}</span>
          <button onClick={wrong}>{t("launch.wrong")}</button>
        </div>
      ) : (
        <>
          <p className="muted">{l.opened ? t("launch.whereInstead") : t("launch.where")}</p>
          <div className="row">
            {list.map((w) => <button key={w.id} onClick={() => pick(w)}>{w.label}</button>)}
            {more > 0 && <button className="link" onClick={() => set({ ...l, all: true })}>{t("launch.more", { n: more })}</button>}
          </div>
          {l.failed && <p className="note" role="alert">{t("launch.failed")}</p>}
          <p className="muted">{t("launch.remember")}</p>
        </>
      )}
    </section>
  );
}
