# PacenoteDesign changelog

The version is in `VERSION` (semantic versioning). A change of the theme source (`design/themes/`) always comes
with a new version here: `scripts/gen-theme.py` refuses to write a changed source under the old version
(`themes.lock` records the version and the hash of the source it was built from).

## 1.1.0

- Opened for PB-160 (theme tokens as versioned data for client apps); the entries are added as its tasks land.
- Spacing scale and font stacks moved into the source (`design/themes/_shared.js`, covered by `themes.lock`):
  `PN.Space` is generated into `PNTheme+Tokens.swift`, `--space-1..6` into the generated block of the tips
  `tokens.css`, and the web font stacks come from the same file. Same names and values, no change for a user.

## 1.0.0

- First version (PB-144): the themes Classic, Roadbook, Broadsheet and Volya, each Light and Dark (`PNTheme`,
  `PNStyle`, `PNThemeModel`, the colour facade `PN.C`, radii, spacing and type in `PN`), generated from
  `design/themes/`.
- Shared SwiftUI components: the button styles (`.pnPrimary`, `.pnSecondary`, `.pnTertiary`, `PNHeroButtonStyle`),
  the badge `PNBadge`, the cards (`ltCard`, `IconTile`, `WindowHeader`, `LTPrimaryButton`), the text roles
  (`pnSection`, `pnLabel`, `pnTitle`), the mark (`RouteMark`, `PacenoteSymbol`, `PacenoteWordmark`, `Brand`,
  `SVGPath`) and the motion maths (`PNMotion`).
- No font files: the host app ships them (see README.md, Fonts).
