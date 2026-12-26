# PacenoteDesign changelog

The version is in `VERSION` (semantic versioning). A change of the theme source (`design/themes/`) always comes
with a new version here: `scripts/gen-theme.py` refuses to write a changed source under the old version
(`themes.lock` records the version, the hash of the source and the hash of the generated JSON).

## 1.3.2

- Broadsheet, Light and Dark: the tracking of the big words (`dTrack`, `--pn-d-track`, the web `dTrack`) is `-0.02em`,
  as in Daybook. It was `-0.04em`, and the letters of the heavy titles touched (PB-397). The boards' `numLS` follows the
  app's number tracking, `-0.02em` (it was `-0.06em`; no generated file reads it). No other style changes.

## 1.3.1

- Daybook, Dark: the accent (and the edge of the main button) is the first project blue, `#4465AD`, as in Light. It was
  a second, lighter blue next to it. Links and thin marks on dark keep their light shade. No other style changes; the
  theme JSON changes only in its `version` and `sourceSha256`.

## 1.3.0

- `PNProjectPalette.automatic` (the slots given automatically and offered to the PM: blue, green, terracotta, plum, mustard, brown) and
  `PNProjectPalette.names` (the name of each slot). The eight colours themselves do not change; the JSON changes only in its
  `version` and `sourceSha256`.

## 1.2.1

- Daybook: calmer colours. The accent and the blue, orange, plum and sky project colours are now about as saturated as
  the green one, in Light and Dark. No other style changes; the theme JSON changes only in its `version` and `sourceSha256`.

## 1.2.0

- New style Daybook (`design/themes/themes.daybook.js`, covered by `themes.lock`): `PNStyle.daybook`,
  `PNTheme.daybookLight` and `daybookDark`, a `[data-style="daybook"]` block in the tips `tokens.css`, and
  `PNProjectPalette`, the eight colours of projects on the Day screen. It is in the app only: the web console and the
  theme JSON for client apps keep their three styles. No value of another style changes; the JSON changes only in its
  `version` and `sourceSha256`.

## 1.1.0

- Opened for PB-160 (theme tokens as versioned data for client apps); the entries are added as its tasks land.
- Spacing scale and font stacks moved into the source (`design/themes/_shared.js`, covered by `themes.lock`):
  `PN.Space` is generated into `PNTheme+Tokens.swift`, `--space-1..6` into the generated block of the tips
  `tokens.css`, and the web font stacks come from the same file. Same names and values, no change for a user.
- Classic has one source for the app (`design/themes/_classic.js`, covered by `themes.lock`): `PNTheme.classicLight` and
  `classicDark` are generated into `PNTheme+Tokens.swift` (moved out of `PNTheme.swift`), and the shared-role variables of
  the tips `:root` are a second GENERATED block of `tokens.css`. Same values, no change for a user.
- The web Classic takes its published values (colours, fonts, caps, radii) from `_classic.js` too; `_web.js` keeps only
  the web-only Classic values. `web/theme.css` and `webtheme_tokens.py` change in Classic by the list of the PB-160 spec,
  section 3.4: light `bg`, `surface2`, `ink2`, `rec`, `answer`, `docs`; dark `surface`, `surface2`, `ready`, `answer`,
  `docs`; card radius 14 and button radius 7; the card and call-to-action backgrounds and the Classic email values that
  follow `surface2`, `bg` and `ink2`; new `--pn-focus`, `--pn-accent-edge` and `--pn-r-chip` (not used yet). Roadbook and
  Broadsheet do not change. The console shows it once the server builds from these files (a later task of PB-160).
  The canvas boards include `_classic.js` before `_web.js` (`design/boards/build.py`), so they draw the same Classic.
- New output: `design/themes/web/pacenote-theme-tokens.v1.json` (schema 1), written by the same run as the other outputs
  and covered by `--check`. Six themes (Roadbook, Broadsheet, Classic, each Light and Dark), 30 colours under readable
  public names, fonts as `family` and `stack` per role plus `uppercaseLabels`, radii `button`, `card`, `chip`, `field`,
  the spacing scale, and `schema`, `version`, `sourceSha256`. Deterministic bytes. It only ever grows: keys are never
  removed or renamed (the key snapshot `tools/tests/fixtures/theme-tokens-keys-v1.txt` enforces it). No Volya, no weights.
- `themes.lock` also records the SHA-256 of that JSON (a `json-sha256` line). The generator stops when the JSON changes
  under an unchanged `VERSION`, so a change of a generator rule (for example a default in `NEW_DEFAULTS`) needs a version
  bump like a source change, and the version stays an exact name of one JSON. A lock without the line (the form on main
  before 1.1.0, under an older version) is still read as a base and is rewritten in the new form; an old-form lock under the current version is refused (restore it from git).

## 1.0.0

- First version (PB-144): the themes Classic, Roadbook, Broadsheet and Volya, each Light and Dark (`PNTheme`,
  `PNStyle`, `PNThemeModel`, the colour facade `PN.C`, radii, spacing and type in `PN`), generated from
  `design/themes/`.
- Shared SwiftUI components: the button styles (`.pnPrimary`, `.pnSecondary`, `.pnTertiary`, `PNHeroButtonStyle`),
  the badge `PNBadge`, the cards (`ltCard`, `IconTile`, `WindowHeader`, `LTPrimaryButton`), the text roles
  (`pnSection`, `pnLabel`, `pnTitle`), the mark (`RouteMark`, `PacenoteSymbol`, `PacenoteWordmark`, `Brand`,
  `SVGPath`) and the motion maths (`PNMotion`).
- No font files: the host app ships them (see README.md, Fonts).
