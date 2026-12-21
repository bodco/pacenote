// @vitest-environment jsdom
// PB-293: the call screen itself shows a microphone blocked by Windows and a microphone of digital zeros, in the
// chosen language, before the other side's warning; a quiet room shows nothing.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

vi.mock("@tauri-apps/api/core", () => ({ invoke: async () => { throw new Error("not in this test"); } }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { CallScreen } from "../src/screens";
import { translator, type Lang } from "../src/i18n";
import { audioText } from "../src/texts";
import { audioWarning, type CallView } from "../src/call";
import type { Ctx } from "../src/ctx";
import en from "../src/i18n/en.json";
import uk from "../src/i18n/uk.json";

const view = (o: Partial<CallView>): CallView => ({
  state: "recording", title: "Weekly sync", file: "", startedAt: "", lines: 0, mic: "ok", systemAudio: "ok",
  queueS: 0, behind: false, callAudio: null, micAudio: null, errors: [], ...o,
});

const ctx = (lang: Lang, call: CallView) =>
  ({ t: translator(lang), lang, call, now: Date.now(), ending: false, endCall: () => {}, modes: null, title: "", meLang: "en" }) as unknown as Ctx;

const warning = () => screen.getByTestId("call").querySelector(".warn")?.textContent ?? null;

afterEach(cleanup);

describe("call screen audio warning (PB-293)", () => {
  it("names the Windows privacy page when the microphone is blocked, before the other side", () => {
    render(<CallScreen c={ctx("en", view({ micAudio: "blocked", callAudio: "zeros", mic: "stalled" }))} />);
    expect(warning()).toBe(en["call.micBlocked"]);
    expect(warning()).toContain("Privacy & security > Microphone");
  });

  it("still names the blocked microphone when the call also has an error line", () => {
    const errors = ["mic: audiocap exited with code 3: mic-blocked: E_ACCESSDENIED"];
    render(<CallScreen c={ctx("en", view({ micAudio: "blocked", errors }))} />);
    expect(warning()).toBe(en["call.micBlocked"]);
  });

  it("warns on a minute of digital zeros from the microphone", () => {
    render(<CallScreen c={ctx("en", view({ micAudio: "zeros" }))} />);
    expect(warning()).toBe(en["call.micZeros"]);
  });

  it("says it in Ukrainian in a Ukrainian window", () => {
    render(<CallScreen c={ctx("uk", view({ micAudio: "blocked" }))} />);
    expect(warning()).toBe(uk["call.micBlocked"]);
  });

  it("shows nothing for a quiet or muted room, and the other side's warning still works", () => {
    const t = translator("en");
    expect(audioText(t, view({ mic: "silent", micAudio: "ok" }))).toBeNull();
    expect(audioText(t, view({ mic: "muted", micAudio: "ok" }))).toBeNull();
    expect(audioText(t, view({ micAudio: "zeros", callAudio: "zeros" }))).toBe(en["call.micZeros"]);
    expect(audioText(t, view({ callAudio: "zeros" }))).toBe(en["call.audio"]);
  });

  it("says in English exactly what audioWarning says, so the wording has one source", () => {
    const t = translator("en");
    const cases: Partial<CallView>[] = [{ micAudio: "blocked", callAudio: "zeros" }, { micAudio: "zeros" }, { callAudio: "zeros" }, { micAudio: "ok" }];
    for (const o of cases)
      expect(audioText(t, view(o))).toBe(audioWarning(view(o)));
  });
});
