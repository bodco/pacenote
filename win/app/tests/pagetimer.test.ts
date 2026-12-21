// H14a (PB-274): the window's page timers stop while it is hidden, run 5 times slower on battery and tick once when
// the window is seen again after a missed tick (the Mac's BatteryMode.pageInterval).
import { describe, expect, it } from "vitest";
import { BATTERY_SLOWDOWN, pageInterval, tickOnShow } from "../src/pagetimer";

describe("page timers", () => {
  it("do not run hidden and slow down on battery", () => {
    expect(pageInterval(5000, false, false)).toBe(5000);
    expect(pageInterval(5000, true, false)).toBe(5000 * BATTERY_SLOWDOWN);
    expect(pageInterval(5000, true, true)).toBeNull();
    expect(pageInterval(5000, false, true)).toBeNull();
  });
  it("tick at once when seen again after a missed tick", () => {
    expect(tickOnShow(null, 10_000, 5000)).toBe(true);
    expect(tickOnShow(1000, 10_000, 5000)).toBe(true);
    expect(tickOnShow(8000, 10_000, 5000)).toBe(false);
  });
});
