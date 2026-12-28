import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import en from "../src/i18n/en.json";
import uk from "../src/i18n/uk.json";
import { translator } from "../src/i18n";
import shared from "../src/i18n/shared.json";
import accountEn from "../src/i18n/account.en.json";
import w15En from "../src/i18n/w15.en.json";
import sheetEn from "../src/i18n/sheet.en.json";
import modesEn from "../src/i18n/modes.en.json";
import aiEn from "../src/i18n/ai.en.json";
import shareEn from "../src/i18n/share.en.json";
import shareUk from "../src/i18n/share.uk.json";
import appsEn from "../src/i18n/apps.en.json";

const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("interface strings", () => {
  it("en and uk have the same keys", () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
  });

  it("every key carries the same {placeholders} in both languages and no value is empty", () => {
    for (const k of Object.keys(en) as (keyof typeof en)[]) {
      expect(vars(uk[k]), k).toEqual(vars(en[k]));
      expect(en[k].trim(), k).not.toBe("");
      expect(uk[k].trim(), k).not.toBe("");
    }
  });

  it("the team calls words have the same keys and {placeholders} in both languages", () => {
    expect(Object.keys(shareUk)).toEqual(Object.keys(shareEn));
    for (const k of Object.keys(shareEn) as (keyof typeof shareEn)[]) expect(vars(shareUk[k]), k).toEqual(vars(shareEn[k]));
  });

  it("has no em dash in the strings or in the sources of the window", () => {
    const dir = join(__dirname, "..", "src");
    const files = [...readdirSync(dir), ...readdirSync(join(dir, "i18n")).map((f) => join("i18n", f))].filter((f) => /\.(tsx?|json|css)$/.test(f));
    for (const f of files) expect(readFileSync(join(dir, f), "utf8").includes(String.fromCharCode(0x2014)), f).toBe(false);
  });

  it("H12: the Mac strings the window reuses exist in both Mac tables, with the same placeholders, never shadowed here", () => {
    const mac = (l: string) => JSON.parse(readFileSync(join(__dirname, "..", "..", "..", "app", "Resources", "i18n", `${l}.json`), "utf8")) as Record<string, string>;
    const [men, muk] = [mac("en"), mac("uk")];
    for (const k of shared) {
      expect(typeof men[k], k).toBe("string");
      expect(typeof muk[k], k).toBe("string");
      expect(vars(muk[k] as string), k).toEqual(vars(men[k] as string));
      expect(k in en, k).toBe(false);
      expect(translator("en")(k), k).toBe(men[k]);
      expect(translator("uk")(k), k).toBe(muk[k]);
    }
    expect(translator("uk")("export.saved", { name: "a.md" })).toBe("Збережено a.md");
  });

  it("every key the window asks for exists in its tables or in the shared Mac keys", () => {
    const dir = join(__dirname, "..", "src");
    const used = new Set<string>();
    for (const f of readdirSync(dir).filter((f) => /\.tsx?$/.test(f))) {
      for (const m of readFileSync(join(dir, f), "utf8").matchAll(/\bt\(\s*"([\w.]+)"/g)) used.add(m[1] as string);
    }
    const known = new Set([...Object.keys(en), ...Object.keys(accountEn), ...Object.keys(sheetEn), ...Object.keys(modesEn), ...Object.keys(w15En), ...Object.keys(aiEn), ...Object.keys(shareEn), ...Object.keys(appsEn), ...shared]);
    expect([...used].filter((k) => !known.has(k))).toEqual([]);
  });

  it("fills placeholders and falls back to the key for an unknown one", () => {
    expect(translator("en")("firstrun.step", { n: 2, total: 6 })).toBe("Step 2 of 6");
    expect(translator("uk")("firstrun.step", { n: 2, total: 6 })).toBe("Крок 2 з 6");
    expect(translator("en")("no.such.key")).toBe("no.such.key");
  });
});
