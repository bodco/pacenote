// W15 (H14): the page's marks for the stall watch: the screen and the page's long tasks; the shell times the commands
// (stall.rs, its dispatcher), because Tauri 2's invoke is read-only.
import { describe, expect, it, vi } from "vitest";
import { installStallWatch, markAction, markScreen, markStall, markSwitch } from "../src/stallwatch";

describe("the stall watch of the page (H14)", () => {
  it("never replaces a read-only invoke and still sends the screen and the long tasks", async () => {
    const sent: { cmd: string; args: unknown }[] = [];
    const real = vi.fn(async (cmd: string, args?: unknown) => { sent.push({ cmd, args }); return "ok"; });
    const internals = {};
    Object.defineProperty(internals, "invoke", { value: real });        // as Tauri 2 defines it: not writable
    const w = { __TAURI_INTERNALS__: internals } as unknown as Window;
    expect(() => installStallWatch(w)).not.toThrow();
    expect((internals as { invoke: unknown }).invoke).toBe(real);
    markScreen("callpage");
    markScreen("callpage");                                 // the same screen once
    markScreen("Weekly sync with Mike");                    // a title never goes out
    markAction("pn_calls_list", 420);
    markAction("pn_ui_mark", 900);
    markStall(200);
    markStall(612.4);
    const marks = sent.filter((s) => s.cmd === "pn_ui_mark").map((s) => s.args);
    expect(marks).toEqual([{ screen: "callpage" }, { action: "pn_calls_list", ms: 420 }, { stall: 612 }]);
  });

  it("starts the page when the app's invoke is read-only (Tauri 2 freezes it)", () => {
    const invoke = vi.fn(async () => "ok");
    const internals = {};
    Object.defineProperty(internals, "invoke", { value: invoke, writable: false, configurable: false, enumerable: true });
    const w = { __TAURI_INTERNALS__: internals } as unknown as Window;
    expect(() => installStallWatch(w)).not.toThrow();
    markScreen("settings");                                 // the marks still go out
    expect(invoke).toHaveBeenCalledWith("pn_ui_mark", { screen: "settings" });
  });

  it("sends the call page's switch time (PB-164)", () => {
    const invoke = vi.fn(async () => "ok");
    const internals = {};
    Object.defineProperty(internals, "invoke", { value: invoke });
    installStallWatch({ __TAURI_INTERNALS__: internals } as unknown as Window);
    markSwitch(84.4);
    markSwitch(3, true);
    markSwitch(-1);
    expect(invoke.mock.calls).toEqual([["pn_ui_mark", { switch: 84 }], ["pn_ui_mark", { switch: 3, cached: true }]]);
  });

  it("does nothing outside the app", () => {
    expect(() => installStallWatch({} as Window)).not.toThrow();
  });
});
