// W15 (H14): the page's marks for the stall watch: the screen and the page's long tasks; the shell times the commands
// (stall.rs, its dispatcher), because Tauri 2's invoke is read-only.
import { describe, expect, it, vi } from "vitest";
import { installStallWatch, markAction, markScreen, markStall } from "../src/stallwatch";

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

  it("does nothing outside the app", () => {
    expect(() => installStallWatch({} as Window)).not.toThrow();
  });
});
