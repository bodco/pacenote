// W15 (H14): the page's marks for the stall watch: the screen, the last command and its time, the page's long tasks.
import { describe, expect, it, vi } from "vitest";
import { installStallWatch, markAction, markScreen, markStall } from "../src/stallwatch";

describe("the stall watch of the page (H14)", () => {
  it("times every command, marks the slow ones and never a title", async () => {
    const sent: { cmd: string; args: unknown }[] = [];
    const internals = { invoke: vi.fn(async (cmd: string, args?: unknown) => { sent.push({ cmd, args }); return cmd === "pn_fail" ? Promise.reject("x") : "ok"; }) };
    let clock = 0;
    const w = { __TAURI_INTERNALS__: internals } as unknown as Window & { __TAURI_INTERNALS__: typeof internals };
    installStallWatch(w, () => clock);
    installStallWatch(w, () => clock);                      // once only: no double timing
    const p = w.__TAURI_INTERNALS__.invoke("pn_calls_list", { a: 1 });
    clock = 420;
    expect(await p).toBe("ok");
    await Promise.resolve();
    const q = w.__TAURI_INTERNALS__.invoke("pn_fail");
    clock += 50;                                            // fast: no mark
    await expect(q).rejects.toBe("x");
    const r = w.__TAURI_INTERNALS__.invoke("pn_prepare");
    clock += 60_000;                                        // a background job: no mark
    await r;
    await Promise.resolve();
    markScreen("callpage");
    markScreen("callpage");                                 // the same screen once
    markScreen("Weekly sync with Mike");                    // a title never goes out
    markAction("pn_ui_mark", 900);
    markStall(200);
    markStall(612.4);
    const marks = sent.filter((s) => s.cmd === "pn_ui_mark").map((s) => s.args);
    expect(marks).toEqual([{ action: "pn_calls_list", ms: 420 }, { screen: "callpage" }, { stall: 612 }]);
    expect(sent.find((s) => s.cmd === "pn_calls_list")?.args).toEqual({ a: 1 });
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

  it("does nothing outside the app", () => {
    expect(() => installStallWatch({} as Window)).not.toThrow();
  });
});
