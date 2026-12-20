// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import en from "../src/i18n/w15.en.json";
import uk from "../src/i18n/w15.uk.json";
import { aliases, amount } from "../src/settingsmodel";

const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("W15 strings", () => {
  it("en and uk have the same keys and placeholders", () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
    for (const k of Object.keys(en) as (keyof typeof en)[]) expect(vars(uk[k]), k).toEqual(vars(en[k]));
  });
});

describe("settings helpers", () => {
  it("names and amounts", () => {
    expect(aliases(" Mike, Mikey ,, Mike")).toEqual(["Mike", "Mikey"]);
    expect(amount("2,5", 1, 0.05, 20)).toBe(2.5);
    expect(amount("abc", 1, 0.05, 20)).toBe(1);
    expect(amount("99", 1, 0.05, 20)).toBe(20);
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

describe("W15 appearance (H13)", () => {
  it("sets the style and an explicit mode for tokens.css, Classic on the plain root", async () => {
    const { applyAppearance } = await import("../src/w15settings");
    const root = document.documentElement;
    applyAppearance("dark", "roadbook");
    expect([root.dataset.style, root.dataset.theme]).toEqual(["roadbook", "dark"]);
    applyAppearance("system", "broadsheet");
    expect(root.dataset.style).toBe("broadsheet");
    expect(["light", "dark"]).toContain(root.dataset.theme);
    applyAppearance("system", "classic");
    expect([root.dataset.style, root.dataset.theme]).toEqual([undefined, undefined]);
    applyAppearance("light", "made-up");
    expect([root.dataset.style, root.dataset.theme]).toEqual(["broadsheet", "light"]);
  });
});
