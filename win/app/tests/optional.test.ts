import { beforeEach, describe, expect, it, vi } from "vitest";

const invoke = vi.fn();
vi.mock("@tauri-apps/api/core", () => ({ invoke: (...a: unknown[]) => invoke(...a) }));

import { isUnknownCommand, optional } from "../src/optional";

beforeEach(() => invoke.mockReset());

describe("optional contract commands", () => {
  it("returns the value when the command exists", async () => {
    invoke.mockResolvedValue({ ok: true });
    expect(await optional("pn_mic_check")).toEqual({ available: true, value: { ok: true } });
  });

  it("says not available, not an error, when the command is not registered", async () => {
    invoke.mockRejectedValue("Command pn_mic_check not found");
    expect(await optional("pn_mic_check")).toEqual({ available: false });
    invoke.mockRejectedValue(new Error("unknown command pn_engine_info"));
    expect(await optional("pn_engine_info")).toEqual({ available: false });
  });

  it("keeps a real failure of an existing command an error", async () => {
    invoke.mockRejectedValue("The microphone is busy");
    await expect(optional("pn_mic_check")).rejects.toBe("The microphone is busy");
    expect(isUnknownCommand("Command other not found", "pn_mic_check")).toBe(false);
  });
});
