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

// PB-405: the tips window of the Windows client, one thing at a time. The page's behavior is tested in a real browser
// engine (app/WebTests/tips-window.test.js: "windows head", "windows menu", "windows words", "windows keys", "windows tip card");
// these checks pin that the change stays Windows-only (the Mac draws the page as before) and that both languages have the words.
describe("PB-405 tips window: one thing at a time (Windows only)", () => {
  const js = read("app/Resources/tips/tips.js");
  const css = read("app/Resources/tips/tips.css");

  it("keys every new rule on the platform, so the Mac page is unchanged", () => {
    // the block stands above the Volya and Daybook blocks: every rule after their markers belongs to that style only
    // (tools/tests/test_theme_volya_tips.py, test_theme_daybook.py)
    const start = css.indexOf("/* PB-405 (Windows only");
    const volya = css.indexOf("/* ================= PB-76 (Volya theme 3/4)");
    const daybook = css.indexOf("/* ================= Daybook");
    expect(start).toBeGreaterThan(0);
    expect(start).toBeLessThan(volya);
    expect(volya).toBeLessThan(daybook);
    const block = css.slice(start, volya);
    expect(block.length).toBeGreaterThan(200);
    const rules = block.split("\n").filter((l) => /\{.*\}\s*$/.test(l));
    expect(rules.length).toBeGreaterThan(5);
    for (const r of rules) expect(r.startsWith('[data-platform="windows"]'), r).toBe(true);
    expect(js).toContain("const WIN = PREFS.platform === 'windows';");
  });

  it("has the Windows words in English and Ukrainian, and the Mac's texts are not edited", () => {
    for (const k of ["screenOn", "soundOn", "screenPaused", "soundPaused", "recordHead"]) expect(js.split(`${k}:`).length - 1, k).toBe(2);
    expect(js.split("menu: { recordHead:").length - 1).toBe(2);
    expect(js).toContain("notRecording: 'Not recording'");
    expect(js).toContain("notRecording: '\u0417\u0430\u043f\u0438\u0441 \u043d\u0435 \u0439\u0434\u0435'");
  });

  it("never prints a Mac sign on Windows: keys merge through mergeKeys and the menu hints are empty there", () => {
    expect(js).toContain("const MAC_SIGNS = /[⌘⌥⌃⇧]/;");
    expect(js).not.toMatch(/S\.keys = Object\.assign/);
    expect(js).toContain("WIN ? '' : '\u2318,'");
  });

  it("moves the head's controls into the three dots with the head's own actions, not new shell messages", () => {
    for (const item of ["'mute'", "'proactive'", "'lang-menu'", "'rec-start-video'", "'rec-start-audio'", "'rec-settings'"]) expect(js).toContain(item);
    expect(js).toContain("post('rec', { a: item.slice(4) })");
  });
});
