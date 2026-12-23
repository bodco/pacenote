import { readFileSync } from "node:fs";
import { join } from "node:path";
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
  it("PB-343: the slow-computer notice is in en and uk, says the accurate model stays and nothing is lost", () => {
    const lag = (l: string) =>
      (JSON.parse(readFileSync(join(__dirname, "..", "src", "i18n", `${l}.json`), "utf8")) as Record<string, string>)["firstrun.speed.lag"] as string;
    const en = lag("en");
    const uk = lag("uk");
    expect(en).toContain("keeps the accurate speech model");
    expect(en).toContain("nothing is lost");
    expect(uk).toContain("лишає точну модель");
    expect(uk).toContain("нічого не губиться");
    expect(en + uk).not.toContain(String.fromCharCode(0x2014));
  });
  it("spots the lag line of the benchmark", () => {
    expect(lagsBehind(["Speech model for calls: Systran/faster-whisper-small (measured), the transcript will lag behind"])).toBe(true);
    expect(lagsBehind(["Speech model for calls: Systran/faster-whisper-small (measured)"])).toBe(false);
  });
});
