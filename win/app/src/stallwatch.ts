// W15 (H14, PB-264): the page's part of the stall watch (stall.rs). The shell probes its own main thread and times each
// command at its dispatcher (Tauri 2 makes `__TAURI_INTERNALS__.invoke` read-only, so the page never wraps it); the page
// adds what only it knows: the screen it shows and its own long tasks (the webview's main thread, over 250 ms). Only
// short ids go out, never a title or a name.

type Invoke = (cmd: string, args?: unknown, opts?: unknown) => Promise<unknown>;
type Internals = { invoke?: Invoke };

export const BUDGET_MS = 250;
/** Commands slower than this are background jobs, not the click's own work. */
const ACTION_MAX_MS = 10_000;
/** A command shorter than this is not worth a mark. */
const ACTION_MIN_MS = 100;

let send: Invoke | null = null;
let lastScreen = "";

const ok = (s: string) => /^[A-Za-z0-9._-]{1,40}$/.test(s);

function mark(args: Record<string, unknown>) {
  send?.("pn_ui_mark", args).catch(() => {});
}

/** The screen shown now ("home", "settings", "callpage", ...), sent when it changes. */
export function markScreen(screen: string) {
  if (!ok(screen) || screen === lastScreen) return;
  lastScreen = screen;
  mark({ screen });
}

/** An action that ended: marked when it took long enough to matter and was not a background job. */
export function markAction(cmd: string, ms: number) {
  if (cmd === "pn_ui_mark" || !ok(cmd) || ms < ACTION_MIN_MS || ms > ACTION_MAX_MS) return;
  mark({ action: cmd, ms: Math.round(ms) });
}

/** A long task of the page itself, written as a stall line by the shell. */
export function markStall(ms: number) {
  if (ms > BUDGET_MS) mark({ stall: Math.round(ms) });
}

/** PB-164 (SwitchTiming): the call page opened and its data is on screen after `ms`; the shell writes
 *  "call page: switch <ms> ms" to app.log, the line `tools/stall_report.py --switches` reads. */
export function markSwitch(ms: number, cached = false) {
  if (ms >= 0 && ms < 600_000) mark(cached ? { switch: Math.round(ms), cached } : { switch: Math.round(ms) });
}

/** Once at start: watches the page's long tasks. Reads invoke only to send the marks, never replaces it (it is
 *  read-only in Tauri 2, and a throw here would leave the window empty). Safe without Tauri. */
export function installStallWatch(w: Window & { __TAURI_INTERNALS__?: Internals } = window) {
  const internals = w.__TAURI_INTERNALS__;
  const orig = internals?.invoke;
  if (!internals || typeof orig !== "function") return;
  send = orig.bind(internals);
  const PO = (w as unknown as { PerformanceObserver?: typeof PerformanceObserver }).PerformanceObserver;
  try {
    if (PO && (PO.supportedEntryTypes ?? []).includes("longtask")) {
      new PO((list) => list.getEntries().forEach((e) => markStall(e.duration))).observe({ type: "longtask", buffered: false });
    }
  } catch { /* no long task timing in this webview */ }
}
