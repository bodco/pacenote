import { beforeEach, describe, expect, it, vi } from "vitest";

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

import { defaultInput, levelLabel, micCheck, openPrivacySettings, type MicCheck } from "../src/audio";

const check = (o: Partial<MicCheck>): MicCheck => ({
  privacy: "allowed", inputs: [], levelDb: -30, outputRunning: false, ok: true, message: null, ...o,
});

describe("microphone check", () => {
  beforeEach(() => invoke.mockReset());

  it("calls the shell's two commands by their contract names", async () => {
    invoke.mockResolvedValue(check({}));
    await micCheck();
    await openPrivacySettings();
    expect(invoke.mock.calls.map((c) => c[0])).toEqual(["pn_mic_check", "pn_open_privacy_settings"]);
  });

  it("says the level in dB, and no sound for exact zeros", () => {
    expect(levelLabel(-23.4)).toBe("-23 dB");
    expect(levelLabel(-90.5)).toBe("-90 dB"); // a quiet room still has a level
    expect(levelLabel(null)).toBe("no sound");
  });

  it("finds the default input", () => {
    const a = { id: "uid:a", name: "Microphone Array", isDefault: false };
    const b = { id: "uid:b", name: "Headset", isDefault: true };
    expect(defaultInput(check({ inputs: [a, b] }))).toEqual(b);
    expect(defaultInput(check({ inputs: [a] }))).toEqual(a);
    expect(defaultInput(check({ inputs: [] }))).toBeNull();
  });
});
