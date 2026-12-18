import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import en from "../src/i18n/en.json";
import uk from "../src/i18n/uk.json";
import { translator } from "../src/i18n";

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

  it("has no em dash in the strings or in the sources of the window", () => {
    const dir = join(__dirname, "..", "src");
    const files = [...readdirSync(dir), ...readdirSync(join(dir, "i18n")).map((f) => join("i18n", f))].filter((f) => /\.(tsx?|json|css)$/.test(f));
    for (const f of files) expect(readFileSync(join(dir, f), "utf8").includes(String.fromCharCode(0x2014)), f).toBe(false);
  });

  it("fills placeholders and falls back to the key for an unknown one", () => {
    expect(translator("en")("firstrun.step", { n: 2, total: 6 })).toBe("Step 2 of 6");
    expect(translator("uk")("firstrun.step", { n: 2, total: 6 })).toBe("Крок 2 з 6");
    expect(translator("en")("no.such.key")).toBe("no.such.key");
  });
});
