# PacenoteDesign

The Pacenote themes and the shared SwiftUI components as one Swift package, so another Mac app looks exactly like
Pacenote in every theme. [Українською](README.uk.md).

- Themes: Classic, Roadbook, Broadsheet and Volya, each Light and Dark (`PNTheme.resolve(style, dark:)`,
  `PNThemeModel.shared.style`, the colour facade `PN.C`, radii, spacing and type in `PN`).
- Components: the button styles (`.pnPrimary`, `.pnSecondary`, `.pnTertiary`, `PNHeroButtonStyle`), `PNBadge`, the
  cards (`ltCard`, `IconTile`, `WindowHeader`, `LTPrimaryButton`), the text roles (`pnSection`, `pnLabel`, `pnTitle`),
  the mark (`RouteMark`, `PacenoteSymbol`, `PacenoteWordmark`).
- The version is in `VERSION`, the changes in `CHANGELOG.md`.

Screens of the Pacenote app are not here; only the generic pieces are.

## Where the values come from

The token values are generated, never edited by hand: the source is `design/themes/` at the root of this repository
(`_themes.js`, `themes.volya.js`, `themes.daybook.js`, `_web.js`, `_shared.js`, `_classic.js`) and `python3 scripts/gen-theme.py` writes
`Sources/PacenoteDesign/PNTheme+Tokens.swift` (the themes, Classic from `_classic.js`, and `PN.Space`, the spacing scale of `_shared.js`). The same run writes the tips window CSS of the app and the web console
theme, so every place reads one source.

The web console theme is `design/themes/web/` (`theme.css`, `webtheme_tokens.py`). The server builds the same two
files from the same two sources; pointing its generator's source folder at this repo's `design/themes` is a one-line
change there, or it takes the two generated files as they are. The canvas board generator is `design/boards/build.py`;
it embeds `design/themes/_themes.js` in every board and reads `_web.js` (any included file that exists in
`design/themes/`) from the repo too; `_classic.js` comes in right before `_web.js`, which takes the Classic values from it.

A changed source or a changed generated JSON needs a new version: the script stops when the source hash or the JSON hash differs from `themes.lock` while
`VERSION` is unchanged. Bump `VERSION`, add a section to `CHANGELOG.md`, run the script again. It also stops when the
new `VERSION` has no `## VERSION` section in `CHANGELOG.md`, and when `themes.lock` is missing or unreadable (restore
it from git).

## Versions and tags

Semantic versioning: MAJOR for a removed or renamed public API, MINOR for a new theme, token or component, PATCH for
a changed value. A release of the package is marked by a tag `design-vMAJOR.MINOR.PATCH` in this repository (the
app's own tags are `vX.Y.Z`); the tag is set together with the version bump, at release time.

SwiftPM fetches a package by URL only when its `Package.swift` is at the root of a repository and its tags are plain
versions, so a client app uses one of these:

1. **A pinned checkout.** Add this repository to the client app as a git submodule (or a checkout) at the tag, and
   depend on the package by path:

   ```swift
   .package(path: "Vendor/pacenote/Packages/PacenoteDesign"),
   // target: .product(name: "PacenoteDesign", package: "PacenoteDesign")
   ```

   A new theme reaches the client app when the submodule moves to a newer `design-v` tag.

2. **A mirror repository.** `git subtree split --prefix Packages/PacenoteDesign` gives a history with the package at
   its root; push it to a separate repository and tag it `MAJOR.MINOR.PATCH`. The client app then uses
   `.package(url: "<mirror URL>", from: "1.0.0")`.

Either way the client app never copies theme files: it gets a new theme only by moving to a new version.

## Using it in a client app

```swift
import PacenoteDesign

// only when the font files are not in Contents/Resources/Fonts: say where, before the first view draws
PNFonts.directories = [fontsFolderURL]
PNThemeModel.shared.style = .roadbook

Button("Save") { }.buttonStyle(.pnPrimary)
Text("Today").pnSection()
RouteMark(size: 28)
```

## Fonts

The styles other than Classic use bundled faces (Barlow, Barlow Condensed, Inter Tight, Inter, Hanken Grotesk,
JetBrains Mono, IBM Plex Mono; SIL Open Font License). The package does not carry the files: the client app ships the
TTF files (the Pacenote app has them in `app/Resources/Fonts`, the licences beside them) in its `Contents/Resources/Fonts`,
which `PNFonts` reads by default, or adds its own folder to `PNFonts.directories` before the first view. Without the
files the text falls back to the system font.
