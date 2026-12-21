// W15 (parity H14a, PB-274): the window's periodic page timers, as the Mac's BatteryMode.pageInterval: a page does
// nothing while the window is hidden or minimized, runs 5 times slower on battery (the shell's `pn_power`,
// `pn://power`), and runs once at once when it is seen again after a missed tick.
import { useEffect, useRef } from "react";
import { listen } from "@tauri-apps/api/event";
import { optional } from "./optional";

export const BATTERY_SLOWDOWN = 5;

/** The interval of a page timer, null when it should not run at all (the window is not seen). */
export function pageInterval(baseMs: number, battery: boolean, hidden: boolean): number | null {
  if (hidden) return null;
  return battery ? baseMs * BATTERY_SLOWDOWN : baseMs;
}

/** A window seen again: one tick at once when the last one is at least `baseMs` old (or there was none). */
export function tickOnShow(lastAt: number | null, now: number, baseMs: number): boolean {
  return lastAt === null || now - lastAt >= baseMs;
}

let battery = false;
const watchers = new Set<() => void>();
let started = false;
function startPower() {
  if (started) return;
  started = true;
  optional<{ battery: boolean }>("pn_power").then((r) => { if (r.available && r.value) { battery = !!r.value.battery; watchers.forEach((w) => w()); } }, () => {});
  listen<{ battery: boolean }>("pn://power", (e) => { battery = !!e.payload?.battery; watchers.forEach((w) => w()); }).catch(() => {});
}

/** Runs `fn` now and then every `baseMs` by the rules above; `deps` restart it. */
export function usePageTimer(fn: () => void, baseMs: number, deps: unknown[] = []) {
  const f = useRef(fn);
  f.current = fn;
  useEffect(() => {
    startPower();
    let last: number | null = null;
    let h: ReturnType<typeof setTimeout> | null = null;
    const run = () => { last = Date.now(); f.current(); };
    const arm = () => {
      if (h) clearTimeout(h);
      h = null;
      const ms = pageInterval(baseMs, battery, typeof document !== "undefined" && document.hidden);
      if (ms !== null) h = setTimeout(() => { run(); arm(); }, ms);
    };
    const shown = () => {
      if (!document.hidden && tickOnShow(last, Date.now(), baseMs)) run();
      arm();
    };
    run();
    arm();
    document.addEventListener("visibilitychange", shown);
    watchers.add(arm);
    return () => { if (h) clearTimeout(h); document.removeEventListener("visibilitychange", shown); watchers.delete(arm); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseMs, ...deps]);
}
