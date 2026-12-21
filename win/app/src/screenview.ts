// W15 (G7): the window's screen_view events (the Mac's AnalyticsTracker.screen), through the core's analytics catalog
// (rules/analytics.yaml > screens). Only the screen ids go, never what is on the screen; with Help improve Pacenote off
// the core keeps nothing.
import { invoke } from "@tauri-apps/api/core";

/** The window's own screen ids to the catalog's; a screen the catalog has no key for sends nothing. */
const SCR: Record<string, string> = { home: "home", settings: "settings", stats: "stats", callpage: "call_page", firstrun: "onboarding", talk: "rehearsal" };

export function catalogScreen(shown: string): string | null {
  return SCR[shown] ?? null;
}

let last: string | null = null;

/** One screen_view when the catalog screen changes, with the screen it came from. */
export function screenView(shown: string, send: (cmd: string, args: unknown) => Promise<unknown> = (c, a) => invoke(c, a as Record<string, unknown>)) {
  const scr = catalogScreen(shown);
  if (!scr || scr === last) return;
  const props: Record<string, string> = { scr };
  if (last) props.from = last;
  last = scr;
  send("pn_analytics", { op: "track", event: "screen_view", props, scr }).catch(() => {});
}

export function resetScreenView() {
  last = null;
}
