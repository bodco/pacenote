import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// PB-376: the tips window (app/Resources/tips) is the same page on the Mac and in the Windows shell. The page's own
// behavior is tested in a real browser engine by app/WebTests/tips-window.test.js; these checks pin what the Windows
// shell depends on.
const root = resolve(__dirname, "../../..");
const read = (p: string) => readFileSync(resolve(root, p), "utf8");

describe("Daybook two panes in the Windows shell", () => {
  const js = read("app/Resources/tips/tips.js");
  const css = read("app/Resources/tips/tips.css");
  const rs = read("win/app/src-tauri/src/tips.rs");

  it("remembers the divider, the last tab and the hidden side itself, because the shell ignores the 'pref' post", () => {
    expect(rs).toMatch(/IGNORED_POSTS[^;]*"pref"/);
    expect(js).toContain("localStorage.setItem('pacenote.' + k, v)");
    for (const k of ["day_split", "day_tab", "day_right_off"]) expect(js).toContain(`'${k}'`);
  });

  it("switches to two panes at 2 x 380 px plus the divider and keeps the 380 px floor in the CSS", () => {
    expect(js).toContain("const DAY2_MIN = 380, DAY2_GAP = 8;");
    expect(css).toContain("minmax(380px,1fr)");
  });

  it("has the words of the new controls in English and Ukrainian", () => {
    for (const k of ["hideSide", "showSide", "splitLabel", "splitTip"]) expect(js.split(`${k}:`).length - 1).toBe(2);
  });

  it("has no long dash in the page files", () => {
    for (const text of [js, css]) expect(text.includes("\u2014")).toBe(false);
  });
});
