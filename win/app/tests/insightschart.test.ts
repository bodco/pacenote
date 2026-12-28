// PB-392: the Insights chart column and the progress bar must not share one class name.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const src = join(__dirname, "..", "src");
const read = (f: string) => readFileSync(join(src, f), "utf8");
const selectors = (css: string) =>
  [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{/g)].map((m) => (m[1] ?? "").trim());
const hasClass = (css: string, cls: string) =>
  selectors(css).some((s) => new RegExp(`\\.${cls}(?![\\w-])`).test(s));

describe("Insights chart class names (PB-392)", () => {
  const app = read("app.css");
  const w15 = read("w15.css");

  it("the progress bar keeps .bar in app.css and w15.css does not restyle it", () => {
    expect(hasClass(app, "bar")).toBe(true);
    expect(hasClass(w15, "bar")).toBe(false);
    expect(read("screens.tsx")).toContain('className="bar"');
  });

  it("the chart column uses its own class, in the CSS and in the page", () => {
    expect(hasClass(w15, "daybar")).toBe(true);
    expect(hasClass(app, "daybar")).toBe(false);
    const stats = read("stats.tsx");
    expect(stats).toContain('"daybar"');
    expect(stats).not.toMatch(/"bar"\s*\+/);
  });

  it("the chart column is not height-capped or clipped like the progress bar", () => {
    const rule = w15.match(/\.daybar\s*\{([^}]*)\}/)![1];
    expect(rule).toMatch(/height:\s*100%/);
    expect(rule).not.toMatch(/overflow:\s*hidden/);
    const lbl = w15.match(/\.daybar \.lbl\s*\{([^}]*)\}/)![1];
    expect(lbl).toMatch(/overflow:\s*hidden/);
  });
});
