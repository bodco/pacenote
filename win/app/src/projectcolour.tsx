// PB-449 (parity E9, PB-373): the colour of a project in Settings > Projects, the Mac's ProjectColourRow
// (Daybook/DayProjectColour.swift). The core keeps the colours (livetips_m0.day_plan colours) in the Mac's file and
// keys: <data>/project-colours.json, "project:<slug>". Automatic is the colour Pacenote gave the project and keeps.
import { useEffect, useState } from "react";
import type { T } from "./i18n";
import { optional } from "./optional";
import { colourVars, isSlot, OFFERED, PROJECT_FILL, PROJECT_NAMES } from "./palette";

export type Colours = { colours: Record<string, number>; chosen: string[] };

export function isColours(v: unknown): v is Colours {
  const o = v as Colours | null;
  return !!o && typeof o.colours === "object" && o.colours !== null && Array.isArray(o.chosen);
}

/** The colours of every project (one read for the whole list); `set` saves one (null = Automatic). A shell without
 * the command shows no colour row. */
export function useProjectColours(report: (what: string, e: unknown) => void, again: unknown) {
  const [colours, setColours] = useState<Colours | null>(null);
  useEffect(() => {
    optional<unknown>("pn_project_colours", { op: "get" }).then(
      (r) => setColours(r.available && isColours(r.value) ? r.value : null),
      () => setColours(null),
    );
  }, [again]);
  const set = (key: string, slot: number | null) =>
    optional<unknown>("pn_project_colours", { op: "set", key, slot }).then(
      (r) => { if (r.available && isColours(r.value)) setColours(r.value); },
      (e) => report("problem.projects", e),
    );
  return { colours, set };
}

/** Automatic and the six offered colours as one group of choices; each colour has its name for Narrator. */
export function ProjectColourRow({ t, slug, name, colours, set }: {
  t: T; slug: string; name: string; colours: Colours; set: (key: string, slot: number | null) => void;
}) {
  const key = "project:" + slug;
  const now = colours.colours[key];
  const chosen = colours.chosen.includes(key);
  const group = "colour-" + slug;
  const label = (s: number) => t(`proj.colour.${PROJECT_NAMES[s]}`);
  return (
    <fieldset className="project-colour" title={t("proj.colour.help")} data-testid={"colour-" + slug}>
      <legend>{t("proj.colour")}<span className="sr-only">, {name}</span></legend>
      <label className="auto" title={t("proj.colour.auto.help")}>
        <input type="radio" name={group} checked={!chosen} onChange={() => set(key, null)} />
        {t("proj.colour.auto")}
        {!chosen && isSlot(now) && <span className="chip-dot" style={{ background: PROJECT_FILL[now] }} aria-hidden="true" />}
      </label>
      {OFFERED.map((s) => (
        <label key={s} className="swatch-choice" title={label(s)}>
          <input type="radio" name={group} aria-label={label(s)} checked={chosen && now === s} onChange={() => set(key, s)} />
          <span className="swatch" style={colourVars(s)} aria-hidden="true">{chosen && now === s ? "✓" : ""}</span>
        </label>
      ))}
    </fieldset>
  );
}
