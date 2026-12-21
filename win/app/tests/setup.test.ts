import { describe, expect, it } from "vitest";
import { engineInfo } from "../src/flow";
import { describeEngine, describeTodo, parseProgress, progressLabel } from "../src/setup";

describe("speech engine install", () => {
  it("reads the progress lines setup.rs prints and ignores the rest", () => {
    expect(parseProgress("PROGRESS 11000000 22367730 B")).toEqual({ done: 11000000, total: 22367730, unit: "B" });
    expect(parseProgress("PROGRESS 3 42 pkg")).toEqual({ done: 3, total: 42, unit: "pkg" });
    expect(parseProgress("Collecting numpy==2.5.4")).toBeNull();
  });

  it("labels a download in MB with a percent and packages by count", () => {
    expect(progressLabel({ done: 11183865, total: 22367730, unit: "B" })).toBe("11.2 of 22.4 MB (50%)");
    expect(progressLabel({ done: 43, total: 42, unit: "pkg" })).toBe("package 42 of 42");
  });

  it("describes the installed engine for the card, and an empty one", () => {
    expect(describeEngine({ python: "", lock: "", sizeMb: 0, models: [] })).toBe("The speech engine is not installed.");
    expect(describeEngine({ python: "3.13.18", lock: "abc", sizeMb: 812, models: ["Systran/faster-whisper-small"] })).toBe(
      "Python 3.13.18, 812 MB, models: Systran/faster-whisper-small",
    );
    expect(describeEngine({ python: "3.13.18", lock: "abc", sizeMb: 700, models: [] })).toContain("no speech models yet");
  });

  it("the Settings card reads what pn_engine_info sends, also after Remove", () => {
    // the shape setup.rs engine_info serializes (merge of PB-291 with main's Settings card)
    expect(engineInfo({ python: "3.13.18", lock: "abc", sizeMb: 812, models: [], installed: true, version: "3.13.18" })).toEqual({
      installed: true,
      version: "3.13.18",
      mb: 812,
    });
    expect(engineInfo({ python: "", lock: "", sizeMb: 0, models: [], installed: false, version: "" })).toEqual({
      installed: false,
      version: null,
      mb: 0,
    });
  });

  it("says what is missing before the install", () => {
    expect(describeTodo({ ready: false, todo: ["Python 3.13.18, about 22 MB", "42 packages"] })).toBe(
      "To install: Python 3.13.18, about 22 MB, 42 packages. Nothing needs admin rights.",
    );
  });
});
