// PB-395: a checkbox stands on the same line, right before its text; text fields keep the label above the field.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(join(__dirname, "..", "src", "app.css"), "utf8");
const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].map((m) => ({ sel: (m[1] ?? "").replace(/\/\*[\s\S]*?\*\//g, "").trim(), body: m[2] ?? "" }));
const BOX = 'input[type="checkbox"]';

describe("labels with a checkbox", () => {
  it("lay the box and the text in a row without wrapping, in .stack, .wizard and label.row", () => {
    const r = rules.find((x) => x.sel.includes(`label:has(> ${BOX})`) && /display: flex/.test(x.body));
    expect(r).toBeTruthy();
    for (const scope of [".stack label", ".wizard label", "label.row"]) expect(r!.sel).toContain(`${scope}:has(> ${BOX})`);
    expect(r!.body).toMatch(/flex-wrap: nowrap/);
    expect(r!.body).toMatch(/align-items: (baseline|flex-start)/);
  });

  it("keep the box its own size, so a long Ukrainian label wraps beside it", () => {
    const r = rules.find((x) => x.sel.includes(`label > ${BOX}`));
    expect(r?.body).toMatch(/flex: 0 0 auto/);
    for (const scope of [".stack label", ".wizard label", "label.row"]) expect(r!.sel).toContain(`${scope} > ${BOX}`);
  });

  it("leave text fields with the label above the field", () => {
    expect(rules.some((x) => x.sel === ".stack label, .wizard label" && /display: grid/.test(x.body))).toBe(true);
  });
});
