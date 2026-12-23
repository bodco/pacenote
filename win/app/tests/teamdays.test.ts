// The Team tab's days, weeks and months: borders in the PC's time zone, and calls at the same time side by side.
import { afterEach, describe, expect, it } from "vitest";
import type { TeamCall } from "../src/team";
import { addDays, byDay, columns, dayKey, hoursOf, hue, initials, layout, MIN_BLOCK, monthGrid, move, periodLabel, range, weekDays } from "../src/teamdays";

const TZ = process.env.TZ;
const zone = (z: string) => { process.env.TZ = z; };
afterEach(() => { if (TZ === undefined) delete process.env.TZ; else process.env.TZ = TZ; });

const call = (id: string, start: string | null, minutes = 30, owner = "p1"): TeamCall => ({ id, owner_id: owner, owner_name: owner, project_name: "", title: id,
  start, duration_s: minutes * 60, is_private: false, has_summary: true, has_sheet: false, has_recording: false, series_key: "" });
const iso = (view: "day" | "week" | "month", at: Date) => range(view, at).map((d) => d.toISOString());

describe("periods", () => {
  it("are the PC's own days, whatever its time zone", () => {
    zone("Europe/Kyiv");
    expect(iso("day", new Date(2026, 11, 18, 23, 30))).toEqual(["2026-12-17T22:00:00.000Z", "2026-12-18T22:00:00.000Z"]);
    expect(iso("month", new Date(2026, 11, 18))).toEqual(["2026-11-30T22:00:00.000Z", "2026-12-31T22:00:00.000Z"]);
    zone("America/Los_Angeles");
    expect(iso("day", new Date(2026, 11, 18, 23, 30))).toEqual(["2026-12-18T08:00:00.000Z", "2026-12-19T08:00:00.000Z"]);
  });

  it("a day the clock changes is one day, of 23 or 25 hours", () => {
    zone("Europe/Kyiv");
    const hours = (at: Date) => { const [a, b] = range("day", at); return (b.getTime() - a.getTime()) / 3_600_000; };
    expect(hours(new Date(2026, 2, 29, 12))).toBe(23);
    expect(hours(new Date(2026, 9, 25, 12))).toBe(25);
    expect(dayKey(addDays(new Date(2026, 9, 25), 1))).toBe("2026-10-26");
  });

  it("the same call falls on another day in another time zone", () => {
    const c = call("late", "2026-12-18T23:30:00Z");
    zone("Europe/Kyiv");
    expect([...byDay([c]).keys()]).toEqual(["2026-12-19"]);
    zone("America/New_York");
    expect([...byDay([c]).keys()]).toEqual(["2026-12-18"]);
  });

  it("a week starts on Monday, also over a year's end and from a Sunday", () => {
    expect(range("week", new Date(2027, 0, 1)).map(dayKey)).toEqual(["2026-12-28", "2027-01-04"]);
    expect(dayKey(range("week", new Date(2026, 11, 20))[0])).toBe("2026-12-14");
  });

  it("next month from the 31st is the next month, not the one after", () => {
    expect(dayKey(move("month", new Date(2027, 0, 31), 1))).toBe("2027-02-01");
    expect(dayKey(move("month", new Date(2027, 0, 31), -1))).toBe("2026-12-01");
    expect(dayKey(move("week", new Date(2026, 11, 30), 1))).toBe("2027-01-06");
    expect(dayKey(move("day", new Date(2027, 1, 28), 1))).toBe("2027-03-01");
  });

  it("are named in the interface language", () => {
    expect(periodLabel("month", new Date(2026, 11, 18), "en")).toBe("December 2026");
    expect(periodLabel("week", new Date(2026, 11, 18), "en")).toBe("Dec 14 - Dec 20, 2026");
    expect(periodLabel("day", new Date(2026, 11, 18), "en")).toBe("Friday, December 18");
    expect(periodLabel("day", new Date(2026, 11, 18), "uk")).toContain("18 грудня");
  });
});

describe("week and month", () => {
  const at = (y: number, m: number, d: number) => new Date(y, m, d, 11).toISOString();
  it("a weekend day shows only when it has calls", () => {
    expect(weekDays(new Date(2026, 11, 18), byDay([])).map(dayKey)).toEqual(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]);
    expect(weekDays(new Date(2026, 11, 18), byDay([call("s", at(2026, 11, 20))])).map(dayKey).slice(5)).toEqual(["2026-12-20"]);
  });

  it("a month has its own days only, and its weekends when one has calls", () => {
    const g = monthGrid(new Date(2026, 11, 18), byDay([]));         // December 2026 starts on a Tuesday
    expect(g.days).toBe(5);
    expect(g.weeks[0]?.map((d) => d && d.getDate())).toEqual([null, 1, 2, 3, 4]);
    expect(g.weeks.at(-1)?.map((d) => d && d.getDate())).toEqual([28, 29, 30, 31, null]);
    const aug = monthGrid(new Date(2026, 7, 1), byDay([]));          // August 2026 starts on a Saturday
    expect(aug.weeks[0]?.map((d) => d && d.getDate())).toEqual([3, 4, 5, 6, 7]);
    const full = monthGrid(new Date(2026, 7, 1), byDay([call("s", at(2026, 7, 1))]));
    expect(full.days).toBe(7);
    expect(full.weeks[0]?.map((d) => d && d.getDate())).toEqual([null, null, null, null, null, 1, 2]);
  });
});

describe("the layout of a day", () => {
  const h = (hh: number, mm = 0) => new Date(2026, 11, 18, hh, mm).toISOString();
  const lanes = (cs: TeamCall[]) => Object.fromEntries(layout(cs).map((b) => [b.call.id, `${b.lane}/${b.lanes}`]));

  it("calls at the same time stand side by side, the next ones take the whole width", () => {
    expect(lanes([call("a", h(10), 60), call("b", h(10, 30), 60), call("c", h(11), 30), call("d", h(12), 30)]))
      .toEqual({ a: "0/2", b: "1/2", c: "0/2", d: "0/1" });
    expect(lanes([call("a", h(10)), call("b", h(10)), call("c", h(10))])).toEqual({ a: "0/3", b: "1/3", c: "2/3" });
  });

  it("no block ever covers another, also short ones and at the day's end", () => {
    const cs = [call("a", h(9), 2), call("b", h(9, 5), 2), call("c", h(9, 10), 0), call("d", h(23, 50), 60), call("e", h(23, 55), 5), call("f", h(9, 20), 90)];
    const bs = layout(cs);
    expect(bs).toHaveLength(cs.length);
    for (const b of bs) expect(b.end - b.top).toBeGreaterThanOrEqual(MIN_BLOCK);
    expect(Math.max(...bs.map((b) => b.end))).toBe(24 * 60);
    for (const a of bs) for (const b of bs) {
      if (a === b || a.end <= b.top || b.end <= a.top) continue;
      expect(a.lanes).toBe(b.lanes);
      expect(a.lane).not.toBe(b.lane);
    }
  });

  it("the time line is 9 to 18 and widens for calls outside it", () => {
    expect(hoursOf([])).toEqual([9, 18]);
    expect(hoursOf(layout([call("a", h(7, 40)), call("b", h(20), 90)]))).toEqual([7, 22]);
  });
});

describe("people", () => {
  const people = ["p1", "p2", "p3"].map((id) => ({ id, name: id }));
  it("each chosen person has a column, and a call of someone else is never dropped", () => {
    expect(columns(people, ["p3"], []).map((c) => c.id)).toEqual(["p3"]);
    expect(columns(people, [], []).map((c) => c.id)).toEqual(["p1", "p2", "p3"]);
    expect(columns(people, [], [call("x", null, 30, "p9")]).map((c) => c.id)).toEqual(["p1", "p2", "p3", "p9"]);
    expect(columns(people, [], [call("x", null, 30, "p2")], 2).map((c) => c.id)).toEqual(["p2"]);
  });
  it("have initials and one colour", () => {
    expect(initials("Emily Stone")).toBe("ES");
    expect(initials("mike")).toBe("M");
    expect(initials("")).toBe("?");
    expect(hue("0B7A-1c")).toBe(hue("0b7a1c"));
  });
});
