// @vitest-environment jsdom
// PB-449 (parity E9): Daybook on Windows. The frame's side menu (the Mac's names and order, keyboard and Narrator), the
// menu's keys (DayMenuPlan.move, the vectors of CoreChecks DayMenuChecks.swift), the project palette pinned to
// themes.daybook.js and the core, the contrast of every colour pair, one layout for every look, the colour row.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>): Promise<unknown> => {
  if (cmd === "pn_project_colours") {
    const slot = args?.op === "set" ? (args.slot as number | null) : null;
    return { colours: { "project:orbit": slot ?? 0 }, chosen: slot === null ? [] : ["project:orbit"], offered: [0, 1, 2, 3, 5, 7] };
  }
  throw `Command ${cmd} not found`;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: Record<string, unknown>) => invoke(c, a) }));

import { translator } from "../src/i18n";
import { menuMove, SideMenu, TimeItem } from "../src/daybook";
import { OFFERED, PROJECT_DARK, PROJECT_FILL, PROJECT_LIGHT, PROJECT_NAMES, QUIET, TINT_DARK, TINT_LIGHT } from "../src/palette";
import { ProjectColourRow, useProjectColours } from "../src/projectcolour";
import { applyAppearance, setLineStyle, STYLES } from "../src/w15settings";

const t = translator("en");
const REPO = join(__dirname, "..", "..", "..");
const read = (p: string) => readFileSync(join(REPO, p), "utf8");
afterEach(cleanup);

// ---------------------------------------------------------------- contrast (WCAG 2)

const hex = (h: string) => h.replace("#", "").toUpperCase();
function lum(h: string) {
  const c = [0, 2, 4].map((i) => parseInt(hex(h).slice(i, i + 2), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0]! + 0.7152 * c[1]! + 0.0722 * c[2]!;
}
function ratio(a: string, b: string) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p) as [number, number];
  return (x + 0.05) / (y + 0.05);
}
/** `top` at `share` over `ground` (color-mix in srgb). */
function over(top: string, share: number, ground: string) {
  return [0, 2, 4].map((i) => Math.round(parseInt(hex(top).slice(i, i + 2), 16) * share + parseInt(hex(ground).slice(i, i + 2), 16) * (1 - share))
    .toString(16).padStart(2, "0")).join("").toUpperCase();
}
/** The colours of one style and mode in tokens.css (the Mac's generated tokens, staged for the window). */
function block(style: string, theme: string): Record<string, string> {
  const css = read("app/Resources/tips/tokens.css");
  const m = new RegExp(`\\[data-style="${style}"\\]\\[data-theme="${theme}"\\]\\{([^}]*)\\}`).exec(css);
  if (!m) throw new Error(`no ${style} ${theme} block`);
  return Object.fromEntries([...m[1]!.matchAll(/--([\w-]+):#([0-9A-Fa-f]{6})\b/g)].map((x) => [x[1]!, x[2]!.toUpperCase()]));
}
const MODES = ["light", "dark"] as const;

describe("Daybook's colours", () => {
  it("every text pair the window draws in Daybook is 4.5 to 1 at least, in Light and Dark", () => {
    for (const mode of MODES) {
      const c = block("daybook", mode);
      const soft = (k: string) => over(c[k]!, 0.14, c.bg!);         // --accent-soft, --danger-soft: 14% over the page
      for (const ground of ["bg", "surface", "surface-2"]) {
        for (const ink of ["text", "text-2", "text-3", "brand", "danger-text", "k-onme", "k-turn"]) {
          expect(ratio(c[ink]!, c[ground]!), `${mode}: ${ink} on ${ground}`).toBeGreaterThanOrEqual(4.5);
        }
      }
      expect(ratio("FFFFFF", c["accent-fill"]!), `${mode}: white on the main button`).toBeGreaterThanOrEqual(4.5);
      expect(ratio(c["pn-on-accent"]!, c["accent-fill"]!), `${mode}: New in the side menu`).toBeGreaterThanOrEqual(4.5);
      expect(ratio(c.text!, soft("accent")), `${mode}: a note`).toBeGreaterThanOrEqual(4.5);
      expect(ratio(c.brand!, soft("accent")), `${mode}: the chosen tab`).toBeGreaterThanOrEqual(4.5);
      expect(ratio(c.text!, soft("danger-text")), `${mode}: the problem banner`).toBeGreaterThanOrEqual(4.5);
      expect(ratio(c.bg!, c["text-2"]!), `${mode}: a chosen call without a project`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("project colours carry white text, and a call's tint keeps its title readable in every look (one layout for all)", () => {
    for (const f of PROJECT_FILL) expect(ratio("FFFFFF", f), f).toBeGreaterThanOrEqual(4.5);
    for (const style of ["roadbook", "broadsheet", "volya", "daybook"]) {
      for (const mode of MODES) {
        const c = block(style, mode);
        const [tints, share] = mode === "dark" ? [PROJECT_DARK, TINT_DARK] : [PROJECT_LIGHT, TINT_LIGHT];
        for (const x of tints) {
          expect(ratio(c.text!, over(x, share, c["surface-2"]!)), `${style} ${mode}: a call on ${x}`).toBeGreaterThanOrEqual(4.5);
          expect(ratio(c["text-2"]!, over(x, share * QUIET, c["surface-2"]!)), `${style} ${mode}: a call that is over on ${x}`).toBeGreaterThanOrEqual(4.5);
        }
        expect(ratio(c["text-3"]!, c["surface-2"]!), `${style} ${mode}: a call the PM is not on`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("the palette is DBP of themes.daybook.js, and the offered colours are the core's and the Mac's", () => {
    const js = read("design/themes/themes.daybook.js");
    const dbp = /const DBP = \{([\s\S]*?)\};/.exec(js)![1]!;
    const v = (k: string) => new RegExp(`\\b${k}:'([^']+)'`).exec(dbp)![1]!;
    for (let i = 0; i < 8; i++) {
      expect(hex(PROJECT_FILL[i]!)).toBe(hex(v(`f${i + 1}`)));
      expect(hex(PROJECT_LIGHT[i]!)).toBe(hex(v(`l${i + 1}`)));
      expect(hex(PROJECT_DARK[i]!)).toBe(hex(v(`d${i + 1}`)));
      expect(PROJECT_NAMES[i]).toBe(v(`id${i + 1}`));
    }
    expect(OFFERED).toEqual(v("auto").split(",").map((n) => Number(n) - 1));
    expect(read("spikes/m0/livetips_m0/day_plan.py")).toContain("AUTOMATIC = [0, 1, 2, 3, 5, 7]");
    expect(read("app/Sources/LiveTipsCore/DayPlan.swift")).toContain("public static let automatic = [0, 1, 2, 3, 5, 7]");
    expect(read("app/Sources/LiveTips/Daybook/DayColumn.swift")).toContain(`static let tintLight = ${TINT_LIGHT}, tintDark = ${TINT_DARK.toFixed(2)}`);
  });
});

describe("one layout for every look", () => {
  it("the frame's style sheet names no style: a look changes only the tokens", () => {
    const css = read("win/app/src/daybook.css").replace(/\/\*[\s\S]*?\*\//g, "");
    expect(css).not.toMatch(/data-style/);
    expect(read("win/app/src/App.tsx")).not.toMatch(/dataset\.style|data-style/);
  });

  it("Daybook is offered last, and the line's default style is the fallback (Dev opens in Daybook)", () => {
    expect(STYLES.at(-1)).toBe("daybook");
    const root = document.documentElement;
    applyAppearance("dark", "daybook");
    expect([root.dataset.style, root.dataset.theme]).toEqual(["daybook", "dark"]);
    setLineStyle("daybook");
    applyAppearance("light", "made-up");
    expect([root.dataset.style, root.dataset.theme]).toEqual(["daybook", "light"]);
    setLineStyle("neon");
    applyAppearance("light", "made-up");
    expect(root.dataset.style).toBe("broadsheet");
  });
});

// ---------------------------------------------------------------- the menu's keys and the side menu

describe("the side menu", () => {
  it("moves through a menu as the Mac's DayMenuPlan does", () => {
    const rows = [true, false, true, true, false];
    expect(menuMove(rows, null, "down")).toBe(0);
    expect(menuMove(rows, 0, "down")).toBe(2);
    expect(menuMove(rows, 3, "down")).toBe(3);
    expect(menuMove(rows, null, "up")).toBe(3);
    expect(menuMove(rows, 2, "up")).toBe(0);
    expect(menuMove(rows, 0, "up")).toBe(0);
    expect(menuMove(rows, 3, "home")).toBe(0);
    expect(menuMove(rows, 0, "end")).toBe(3);
    expect(menuMove([false, false], null, "down")).toBeNull();
    expect(menuMove([], null, "home")).toBeNull();
  });

  const run = () => {
    const fns = { go: vi.fn(), newCall: vi.fn(), planCall: vi.fn(), transcribe: vi.fn(), openSearch: vi.fn(), openConsole: vi.fn() };
    render(<SideMenu t={t} on="calls" team search {...fns} />);
    return fns;
  };

  it("has the Mac's names in the Mac's order, the open screen marked for Narrator", () => {
    run();
    const nav = screen.getByRole("navigation", { name: "Main" });
    const names = within(nav).getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent);
    expect(names).toEqual(["New call", "Day", "Calls", "Tasks", "Team", "Search the calls", "Console", "Settings"]);
    expect(within(nav).getByRole("button", { name: "Calls" }).getAttribute("aria-current")).toBe("page");
    expect(within(nav).getByRole("button", { name: "Day" }).getAttribute("aria-current")).toBeNull();
    expect(within(nav).getByText("Search").tagName).toBe("BUTTON");        // the short word on screen, the long one read
    expect(within(nav).getAllByRole("button").every((b) => b.tabIndex >= 0)).toBe(true);
  });

  it("opens each screen, and hides Team and Search when there is nothing behind them", () => {
    const f = run();
    for (const [name, place] of [["Day", "day"], ["Calls", "calls"], ["Tasks", "tasks"], ["Team", "team"], ["Settings", "settings"]] as const) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(f.go).toHaveBeenLastCalledWith(place);
    }
    fireEvent.click(screen.getByRole("button", { name: "Search the calls" }));
    fireEvent.click(screen.getByRole("button", { name: "Console" }));
    expect(f.openSearch).toHaveBeenCalled();
    expect(f.openConsole).toHaveBeenCalled();
    cleanup();
    render(<SideMenu t={t} on="day" team={false} search={false} go={vi.fn()} newCall={vi.fn()} planCall={vi.fn()} transcribe={vi.fn()} openSearch={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Team" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Search the calls" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Console" })).toBeNull();
  });

  it("New is a menu the keys walk through: Down opens it on the first row, Escape gives the keys back", async () => {
    const f = run();
    const button = screen.getByRole("button", { name: "New call" });
    expect(button.getAttribute("aria-haspopup")).toBe("menu");
    button.focus();
    fireEvent.keyDown(button, { key: "ArrowDown" });
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((i) => i.textContent)).toEqual(["New call", "Plan a call", "Transcribe a recording"]);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    await waitFor(() => expect(document.activeElement).toBe(items[0]));
    fireEvent.keyDown(items[0]!, { key: "ArrowDown" });
    await waitFor(() => expect(document.activeElement).toBe(items[1]));
    fireEvent.keyDown(items[1]!, { key: "End" });
    await waitFor(() => expect(document.activeElement).toBe(items[2]));
    fireEvent.keyDown(items[2]!, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
    fireEvent.click(button);
    fireEvent.keyDown(await screen.findByRole("menu"), { key: "ArrowDown" });
    await waitFor(() => expect(document.activeElement?.textContent).toBe("Plan a call"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(screen.queryByRole("menu")).toBeNull();
    await waitFor(() => expect(f.planCall).toHaveBeenCalled());
    fireEvent.click(button);
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Transcribe a recording" }));
    await waitFor(() => expect(f.transcribe).toHaveBeenCalled());
    expect(f.newCall).not.toHaveBeenCalled();
  });
});

describe("the shared parts", () => {
  it("a call on the time line says its time and title, in its project's colour, side by side with its lane", () => {
    render(<TimeItem time="10:00" title="Orbit review" slot={2} lane={[1, 2]} selected />);
    const b = screen.getByRole("button", { name: "10:00, Orbit review" });
    expect(b.style.getPropertyValue("--proj-fill")).toBe(PROJECT_FILL[2]);
    expect(b.style.width).toBe("calc(50% - 4px)");
    expect(b.style.marginLeft).toBe("50%");
    expect(b.getAttribute("aria-current")).toBe("true");
    cleanup();
    render(<TimeItem time="11:00" title="Solo" />);
    expect(screen.getByRole("button", { name: "11:00, Solo" }).hasAttribute("data-proj")).toBe(false);   // no project: grey
  });
});

describe("a project's colour (PB-373)", () => {
  function Row() {
    const c = useProjectColours(vi.fn(), "");
    return c.colours ? <ProjectColourRow t={t} slug="orbit" name="Orbit Launch" colours={c.colours} set={c.set} /> : null;
  }

  it("offers Automatic and the six colours by name, keeps the Mac's key, and Automatic gives the choice back", async () => {
    render(<Row />);
    const group = await screen.findByRole("group", { name: "Colour, Orbit Launch" });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((r) => r.getAttribute("aria-label") ?? r.parentElement?.textContent)).toEqual(
      ["Automatic", "Blue", "Green", "Terracotta", "Plum", "Mustard", "Brown"]);
    expect((radios[0] as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(group).getByRole("radio", { name: "Brown" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_project_colours", { op: "set", key: "project:orbit", slot: 7 }));
    await waitFor(() => expect((within(group).getByRole("radio", { name: "Brown" }) as HTMLInputElement).checked).toBe(true));
    fireEvent.click(within(group).getByRole("radio", { name: "Automatic" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_project_colours", { op: "set", key: "project:orbit", slot: null }));
  });
});
