import { describe, expect, it } from "vitest";
import { engineInfo, micResult } from "../src/flow";
import { callIdOf, progressText, stateText, summaryText } from "../src/texts";
import { translator } from "../src/i18n";
import type { CallView } from "../src/call";

describe("contract answers of the parallel pipelines are read tolerantly", () => {
  it("mic check", () => {
    expect(micResult(true)).toEqual({ ok: true, detail: null });
    expect(micResult({ ok: false, message: "No signal" })).toEqual({ ok: false, detail: "No signal" });
    expect(micResult({ status: "ok" }).ok).toBe(true);
    expect(micResult(null).ok).toBe(false);
  });
  it("engine info", () => {
    expect(engineInfo({ installed: true, version: "1.2", sizeBytes: 640_000_000 })).toEqual({ installed: true, version: "1.2", mb: 640 });
    expect(engineInfo({})).toEqual({ installed: true, version: null, mb: null });
  });
});

describe("texts in two languages", () => {
  const en = translator("en");
  const uk = translator("uk");
  it("names a call by its folder", () => {
    expect(callIdOf("C:\\Users\\mike\\Documents\\Pacenote\\live\\2026-12-16-weekly\\2026-12-16-2121-weekly.app.md")).toBe("2026-12-16-2121-weekly.app.md");
    expect(callIdOf("C:/docs/Pacenote/live/2026-11-01-1000-old.app.md")).toBe("2026-11-01-1000-old.app.md");
    expect(callIdOf("C:/docs/other.md")).toBeNull();
  });
  it("says the summary and the progress", () => {
    expect(summaryText(en, { minutes: 12, lines: 1, tips: 5, help_now: 2 })).toBe("Call ended: 12 minutes, 1 line, 5 tips, HELP NOW 2");
    expect(summaryText(uk, { minutes: 0, lines: 3, tips: 1, help_now: 0 })).toBe("Дзвінок завершено: менше хвилини, рядків: 3, 1 підказка");
    expect(progressText(en, { done: 11183865, total: 22367730, unit: "B" })).toBe("11.2 of 22.4 MB (50%)");
    expect(progressText(uk, { done: 3, total: 42, unit: "pkg" })).toBe("пакет 3 з 42");
  });
  it("names the recorder's states, even a new one", () => {
    const v = { state: "recording" } as CallView;
    expect(stateText(uk, v)).toBe("Запис");
    expect(stateText(uk, { ...v, state: "stopped" })).toBe("Дзвінок завершено");   // QA live (0.36.1): "stopped" stood there
    expect(stateText(en, { ...v, state: "some_new_state" })).toBe("some new state");
    expect(stateText(en, { ...v, state: "" })).toBe("Starting");
  });
});
