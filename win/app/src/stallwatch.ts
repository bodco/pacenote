// W15 (H14, PB-264): the page's part of the stall watch (stall.rs). The shell probes its own main thread; the page
// adds what only it knows: the screen it shows, the last command that ended and how long it took (ActionTrail), and
// its own long tasks (the webview's main thread, over 250 ms). Only short ids go out, never a title or a name.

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

/** Once at start: times every command the page sends and watches the page's long tasks. Safe without Tauri. */
export function installStallWatch(w: Window & { __TAURI_INTERNALS__?: Internals } = window, now: () => number = () => performance.now()) {
  const internals = w.__TAURI_INTERNALS__;
  const orig = internals?.invoke;
  if (!internals || typeof orig !== "function" || (orig as { pnTimed?: boolean }).pnTimed) return;
  send = orig.bind(internals);
  const timed: Invoke & { pnTimed?: boolean } = (cmd, args, opts) => {
    const t0 = now();
    const p = (send as Invoke)(cmd, args, opts);
    const done = () => markAction(cmd, now() - t0);
    p.then(done, done);
    return p;
  };
  timed.pnTimed = true;
  try {
    internals.invoke = timed;
  } catch { /* Tauri 2 makes invoke read-only: commands go untimed, the screen and long task marks still go out */ }
  const PO = (w as unknown as { PerformanceObserver?: typeof PerformanceObserver }).PerformanceObserver;
  try {
    if (PO && (PO.supportedEntryTypes ?? []).includes("longtask")) {
      new PO((list) => list.getEntries().forEach((e) => markStall(e.duration))).observe({ type: "longtask", buffered: false });
    }
  } catch { /* no long task timing in this webview */ }
}
