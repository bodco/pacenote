// W15 (G7): screen_view events with the catalog's screen ids, once per change, with where they came from.
import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
vi.mock("@tauri-apps/api/core", () => ({ invoke: async () => null }));
import { action, catalogScreen, lastScreen, overlayView, resetScreenView, screenView } from "../src/screenview";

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

describe("the new screens", () => {
  it("names the Team tab's parts and the plan panels with ids rules/analytics.yaml has", () => {
    const yaml = readFileSync("../../rules/analytics.yaml", "utf8");
    const screens = yaml.slice(yaml.indexOf("\nscreens:"), yaml.indexOf("\nactions:"));
    for (const x of ["teamcalls", "teamoverview", "teamsearch", "teamcall", "plans", "modulelock", "tracker"]) {
      expect(screens).toContain(`\n  ${catalogScreen(x)}: [`);
    }
  });

  it("a panel gives the screen under it back when it closes, unless another screen opened", () => {
    resetScreenView();
    screenView("home", async () => {});
    const close = overlayView("plans");
    expect(lastScreen()).toBe("plans");
    close();
    expect(lastScreen()).toBe("home");
    const again = overlayView("modulelock");
    screenView("settings", async () => {});
    again();
    expect(lastScreen()).toBe("settings");
  });
});

describe("action (G7)", () => {
  it("sends the button's catalog name and its screen, the last screen by default", () => {
    resetScreenView();
    const sent: unknown[] = [];
    const send = async (cmd: string, args: unknown) => { sent.push([cmd, args]); };
    action("end_call", "home", send);
    expect(lastScreen()).toBe("home");
    screenView("settings", async () => {});
    action("show_what_is_sent", undefined, send);
    expect(sent).toEqual([
      ["pn_analytics", { op: "track", event: "action", props: { name: "end_call" }, scr: "home" }],
      ["pn_analytics", { op: "track", event: "action", props: { name: "show_what_is_sent" }, scr: "settings" }],
    ]);
  });
});
