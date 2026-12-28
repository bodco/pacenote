import { describe, expect, it } from "vitest";
import { audioWarning, elapsed, lagLine, qualityLine, stateLabel, type CallView } from "../src/call";

const v = (o: Partial<CallView>): CallView => ({
  state: "recording", title: "Weekly sync", file: "", startedAt: "", lines: 0, mic: "ok", systemAudio: "ok",
  queueS: 0, behind: false, callAudio: null, micAudio: null, errors: [], ...o,
});

describe("call view", () => {
  it("names the recorder's states", () => {
    expect(stateLabel(v({ state: "loading_model" }))).toBe("Starting: loading the speech model");
    expect(stateLabel(v({ state: "recording" }))).toBe("Recording");
    expect(stateLabel(v({ state: "stopped" }))).toBe("Call ended");
    expect(stateLabel(v({ state: "some_new_state" }))).toBe("some new state");
    expect(stateLabel(v({ state: "" }))).toBe("Starting");
  });

  it("counts the call time from the recorder's start", () => {
    const t = Date.parse("2026-12-16T21:21:42+02:00");
    expect(elapsed("2026-12-16T21:21:42+02:00", t + 65_000)).toBe("1:05");
    expect(elapsed("2026-12-16T21:21:42+02:00", t + 3_725_000)).toBe("1:02:05");
    expect(elapsed("", t)).toBe("");
    expect(elapsed("2026-12-16T21:21:42+02:00", t - 5000)).toBe("0:00");
  });

  it("says how far the transcript is behind, only when it is", () => {
    expect(lagLine(v({ queueS: 2 }))).toBeNull();
    expect(lagLine(v({ queueS: 12.4 }))).toBe("The transcript is 12 s behind");
    expect(lagLine(v({ queueS: 1, behind: true }))).toBe("The transcript is behind");
    expect(lagLine(v({ state: "loading_model", queueS: 30 }))).toBeNull();
  });

  it("warns when the other side cannot be heard", () => {
    expect(audioWarning(v({}))).toBeNull();
    expect(audioWarning(v({ callAudio: "ok" }))).toBeNull();
    expect(audioWarning(v({ callAudio: "zeros" }))).toContain("Can't hear the other side");
  });

  it("says when Windows blocks the microphone, first of all", () => {
    const w = audioWarning(v({ micAudio: "blocked", callAudio: "zeros", mic: "stalled" }));
    expect(w).toContain("Windows blocks the microphone");
    expect(w).toContain("Privacy & security > Microphone");
  });

  it("warns on a minute of digital zeros from the mic, never on a quiet room", () => {
    expect(audioWarning(v({ micAudio: "zeros" }))).toContain("The microphone gives no sound at all");
    // a quiet room: the level is under "silent", yet the samples are not exact zeros
    expect(audioWarning(v({ mic: "silent", micAudio: "ok" }))).toBeNull();
    expect(audioWarning(v({ mic: "muted", micAudio: "ok" }))).toBeNull();
  });
});

describe("qualityLine", () => {
  it("names minutes, lines and tips, and HELP NOW only when used", () => {
    expect(qualityLine({ minutes: 12, lines: 34, tips: 5, help_now: 0 })).toBe("Call ended: 12 minutes, 34 lines, 5 tips");
    expect(qualityLine({ minutes: 1, lines: 1, tips: 1, help_now: 2 })).toBe("Call ended: 1 minute, 1 line, 1 tip, HELP NOW 2");
    expect(qualityLine({ minutes: 0, lines: 3, tips: 0, help_now: 0 })).toBe("Call ended: under a minute, 3 lines, 0 tips");
  });
});
