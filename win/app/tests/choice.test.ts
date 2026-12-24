import { describe, expect, it } from "vitest";
import { describeChoice, lagsBehind, modelLabel } from "../src/choice";

describe("speech model words", () => {
  it("names the models", () => {
    expect(modelLabel("Systran/faster-whisper-small")).toBe("Small");
    expect(modelLabel("Systran/faster-whisper-medium")).toBe("Medium");
  });
  it("says why a model is used", () => {
    expect(describeChoice({ model: "Systran/faster-whisper-small", source: "measured", wanted: null })).toContain("speed test");
    expect(describeChoice({ model: "Systran/faster-whisper-small", source: "default", wanted: null })).toContain("has not run");
    expect(describeChoice({ model: "Systran/faster-whisper-small", source: "default", wanted: "Systran/faster-whisper-medium" }))
      .toContain("Medium is not downloaded");
  });
  it("spots the lag line of the benchmark", () => {
    expect(lagsBehind(["Speech model for calls: Systran/faster-whisper-small (measured), the transcript will lag behind"])).toBe(true);
    expect(lagsBehind(["Speech model for calls: Systran/faster-whisper-small (measured)"])).toBe(false);
  });
});
