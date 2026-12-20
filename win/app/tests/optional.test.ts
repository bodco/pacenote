import { beforeEach, describe, expect, it, vi } from "vitest";

// A plain function, not vi.fn(): vitest 5 follows a vi.fn()'s returned promise and reports its rejection as unhandled,
// even when the code under test catches it.
let impl: (...a: unknown[]) => Promise<unknown> = () => Promise.resolve(undefined);
const invoke = {
  mockReset: () => { impl = () => Promise.resolve(undefined); },
  mockResolvedValue: (v: unknown) => { impl = () => Promise.resolve(v); },
  mockImplementation: (f: (...a: unknown[]) => Promise<unknown>) => { impl = f; },
};
vi.mock("@tauri-apps/api/core", () => ({ invoke: (...a: unknown[]) => impl(...a) }));

import { isUnknownCommand, optional } from "../src/optional";

beforeEach(() => invoke.mockReset());

describe("optional contract commands", () => {
  it("returns the value when the command exists", async () => {
    invoke.mockResolvedValue({ ok: true });
    expect(await optional("pn_mic_check")).toEqual({ available: true, value: { ok: true } });
  });

  it("says not available, not an error, when the command is not registered", async () => {
    invoke.mockImplementation(() => Promise.reject("Command pn_mic_check not found"));
    expect(await optional("pn_mic_check")).toEqual({ available: false });
    invoke.mockImplementation(() => Promise.reject(new Error("unknown command pn_engine_info")));
    expect(await optional("pn_engine_info")).toEqual({ available: false });
  });

  it("keeps a real failure of an existing command an error", async () => {
    invoke.mockImplementation(() => Promise.reject("The microphone is busy"));
    await expect(optional("pn_mic_check")).rejects.toBe("The microphone is busy");
    expect(isUnknownCommand("Command other not found", "pn_mic_check")).toBe(false);
  });
});
