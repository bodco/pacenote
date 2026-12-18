import { describe, expect, it } from "vitest";
import en from "../src/i18n/w15.en.json";
import uk from "../src/i18n/w15.uk.json";
import { aliases, amount, clashes, keyFromEvent, validKey } from "../src/settingsmodel";

const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("W15 strings", () => {
  it("en and uk have the same keys and placeholders", () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
    for (const k of Object.keys(en) as (keyof typeof en)[]) expect(vars(uk[k]), k).toEqual(vars(en[k]));
  });
});

describe("settings helpers", () => {
  const ev = (code: string, m: Partial<{ ctrlKey: boolean; altKey: boolean; shiftKey: boolean; metaKey: boolean }> = {}) =>
    ({ ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, code, ...m });

  it("a pressed combination becomes the saved key, a weak one is refused", () => {
    expect(keyFromEvent(ev("KeyJ", { ctrlKey: true, shiftKey: true }))).toBe("Ctrl+Shift+J");
    expect(keyFromEvent(ev("Digit5", { ctrlKey: true, altKey: true }))).toBe("Ctrl+Alt+5");
    expect(keyFromEvent(ev("KeyM", { metaKey: true }))).toBe("Win+M");
    expect(keyFromEvent(ev("KeyH", { altKey: true }))).toBeNull();
    expect(keyFromEvent(ev("F5", { ctrlKey: true, altKey: true }))).toBeNull();
    expect(keyFromEvent(ev("ControlLeft", { ctrlKey: true }))).toBeNull();
  });

  it("the key rule is the shell's", () => {
    for (const ok of ["Ctrl+Alt+H", "Ctrl+Shift+9", "Win+K", "Ctrl+Alt+Shift+Win+Z"]) expect(validKey(ok), ok).toBe(true);
    for (const bad of ["H", "Alt+H", "Alt+Ctrl+H", "Ctrl+Alt+h", "Ctrl+Alt+F1", ""]) expect(validKey(bad), bad).toBe(false);
  });

  it("names, amounts and clashes", () => {
    expect(aliases(" Mike, Mikey ,, Mike")).toEqual(["Mike", "Mikey"]);
    expect(amount("2,5", 1, 0.05, 20)).toBe(2.5);
    expect(amount("abc", 1, 0.05, 20)).toBe(1);
    expect(amount("99", 1, 0.05, 20)).toBe(20);
    expect(clashes({ help: "Ctrl+Alt+H", pause: "Ctrl+Alt+H", mute: "Ctrl+Alt+M" })).toEqual(["help", "pause"]);
  });
});

import { answerParts } from "../src/w15help";

describe("W15 Ask about Pacenote", () => {
  it("shows the answer's parts in reading order and leaves out the empty ones", () => {
    expect(answerParts({ what: " A tip ", how: "", where: "Settings", limits: undefined })).toEqual([
      { key: "what", text: "A tip" },
      { key: "where", text: "Settings" },
    ]);
  });
});

import { sizeText } from "../src/w15callpage";

describe("W15 delete call", () => {
  it("says the size in plain units", () => {
    expect(sizeText(512)).toBe("512 B");
    expect(sizeText(14_000)).toBe("14 KB");
    expect(sizeText(1_400_000)).toBe("1.4 MB");
  });
});
