// W15 (G7): screen_view events with the catalog's screen ids, once per change, with where they came from.
import { describe, expect, it, vi } from "vitest";
vi.mock("@tauri-apps/api/core", () => ({ invoke: async () => null }));
import { catalogScreen, resetScreenView, screenView } from "../src/screenview";

describe("screen_view (G7)", () => {
  it("sends the catalog's screen once per change and never an unknown one", () => {
    resetScreenView();
    const sent: unknown[] = [];
    const send = async (cmd: string, args: unknown) => { sent.push([cmd, args]); };
    screenView("home", send);
    screenView("home", send);
    screenView("callpage", send);
    screenView("call", send);                 // the call screen has no catalog key
    screenView("settings", send);
    expect(sent).toEqual([
      ["pn_analytics", { op: "track", event: "screen_view", props: { scr: "home" }, scr: "home" }],
      ["pn_analytics", { op: "track", event: "screen_view", props: { scr: "call_page", from: "home" }, scr: "call_page" }],
      ["pn_analytics", { op: "track", event: "screen_view", props: { scr: "settings", from: "call_page" }, scr: "settings" }],
    ]);
    expect(catalogScreen("firstrun")).toBe("onboarding");
    expect(catalogScreen("Weekly sync with Mike")).toBeNull();
  });
});
