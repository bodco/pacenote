// PB-449 (parity E9, PB-373): the colours of projects, the Mac's PNProjectPalette. The values are DBP of
// design/themes/themes.daybook.js (tests/daybook.test.ts compares them); the index is the slot of the core's
// ProjectColours (livetips_m0/day_plan.py), the same file and keys as the Mac (<data>/project-colours.json).
import type { CSSProperties } from "react";

/** The fill of a selected block: white text on it. */
export const PROJECT_FILL = ["#4465AD", "#0A7A62", "#A85334", "#844273", "#237293", "#7A5C00", "#4B6B1A", "#7A4A2E"];
/** The tint and the edge of a block in Light and in Dark. */
export const PROJECT_LIGHT = ["#4465AD", "#0A7A62", "#BD6440", "#9C5589", "#3284A8", "#9A7500", "#5D8420", "#8F5A3A"];
export const PROJECT_DARK = ["#8FA5E7", "#3CC7A5", "#EE9972", "#DA93C8", "#71BCDF", "#E0B93A", "#A4CC5C", "#D3A182"];
/** The name of each slot (its text is proj.colour.<name>). */
export const PROJECT_NAMES = ["blue", "green", "terracotta", "plum", "teal", "mustard", "olive", "brown"];
/** The slots given automatically and offered, in this order: blue, green, terracotta, plum, mustard, brown. */
export const OFFERED = [0, 1, 2, 3, 5, 7];
/** A block's tint is this share of its colour over the ground (DayInk.tintLight, tintDark); a call that is over has
 * 0.55 of it and its title in the second ink. */
export const TINT_LIGHT = 0.16;
export const TINT_DARK = 0.2;
export const QUIET = 0.55;

export function isSlot(n: unknown): n is number {
  return typeof n === "number" && Number.isInteger(n) && n >= 0 && n < PROJECT_FILL.length;
}

/** The CSS custom properties of a project's colour: the fill, and the line and tint for both modes (the page picks by
 * data-theme in daybook.css). A call without a project (null) is grey. */
export function colourVars(slot: number | null | undefined): CSSProperties {
  if (!isSlot(slot)) return {};
  return { "--proj-fill": PROJECT_FILL[slot]!, "--proj-light": PROJECT_LIGHT[slot]!, "--proj-dark": PROJECT_DARK[slot]! } as CSSProperties;
}
