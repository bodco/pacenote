# PB-160: Pacenote theme tokens as versioned data for client apps (API v1), spec

Status: **approved**. The owner's decisions of 04.12 are recorded in section 12 and applied through the whole spec; the
work is broken into tasks in section 13. SPEC ONLY: no product code, no generator change, no CHANGELOG entry in this
change. Task PB-160 (Feature "API", priority P2).

Sources read for this spec: `design/themes/` (`_themes.js`, `themes.volya.js`, `_web.js`, `web/theme.css`,
`web/webtheme_tokens.py`), `scripts/gen-theme.py`, `scripts/gen_web_theme.py`, `Packages/PacenoteDesign/` (`VERSION`,
`themes.lock`, `CHANGELOG.md`, `README.md`, `PNTheme.swift`, `PacenoteTheme.swift`), `app/Resources/tips/tokens.css`,
`DEVELOPMENT.md` (Design package and themes), `tools/tests/test_design_package.py`.

Server facts were read (read only) in the server repository: `CHANGELOG.md` (0.17.0, sections "Sign-in provider (PB-141)"
and "API"), `src/pacenote_server/main.py` (the request middleware), `context.py` (`etag()`), `entitlements.py` and
`playbook.py` (`If-None-Match` to `304`), `scripts/gen-web-theme.py` (header and source path), `tests/test_oidc.py`. Not verified: that the server's build takes the JSON
the way 3.1 proposes, and anything about the live deployment.

## 1. Goal and scope

A client app that signs in with Pacenote (the OpenID Connect provider, `/v1`) reads the Pacenote themes as data, so it can
look like Pacenote without copying values by hand. The data is only tokens: colours, fonts, spacing, radii. Not
components, not layouts, not the email skin, not motion.

Acceptance criteria of the task, with where this spec answers each:

| # | Criterion | Answered in |
|---|---|---|
| 1 | Roadbook, Broadsheet, Classic, light and dark, as one versioned JSON from the same source the app and the console use | 3, 4.1, 4.2 |
| 2 | Reachable with a `/v1` token (read-only route or a file of each release), with a version and an ETag | 4.2, 4.3, 4.4 |
| 3 | Additive-only, recorded in the API section of the CHANGELOG | 4.5, 4.6 |
| 4 | The app and the console keep reading the same source; a change reaches every reader by version | 3, 4.7 |

## 2. Current state in the code (checked in this step)

### 2.1 One source, one generator

- **Source** (the only copy, in git): `design/themes/_themes.js` (Roadbook and Broadsheet: `rbD`, `rbL`, `bsL`, `bsD`),
  `themes.volya.js` (Volya: `vlL`, `vlD`), `_web.js` (Classic for the web: `clL`, `clD`, and the web-only tokens).
  Each source entry is a flat object with short keys (`fD`, `bLS`, `stR`, `hlBg`, ...).
- **Generator** `python3 scripts/gen-theme.py` (`--check` for drift) writes four things and a lock:
  `Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift` (Roadbook, Broadsheet, Volya),
  the block between the GENERATED markers of `app/Resources/tips/tokens.css` (the tips window, lines 65 to 560 today),
  `design/themes/web/theme.css` and `design/themes/web/webtheme_tokens.py` (the console and website, through
  `scripts/gen_web_theme.py`, which builds Classic, Roadbook and Broadsheet), and `Packages/PacenoteDesign/themes.lock`.
- **Version**: `Packages/PacenoteDesign/VERSION` is `1.0.0`. `themes.lock` holds that version and the SHA-256 of the
  three source files (`_themes.js`, `themes.volya.js`, `_web.js`). A changed source under the same version stops the
  generator (exit 2). The package README sets the rule: MAJOR for a removed or renamed public API, MINOR for a new theme,
  token or component, PATCH for a changed value.
- **Console and site**: DEVELOPMENT.md (Design package and themes) says the server takes `web/theme.css` and
  `web/webtheme_tokens.py`. But the server repository has its own generator, `scripts/gen-web-theme.py`, that writes
  `console/static/theme.css` and `webtheme_tokens.py` from `$PACENOTE_REDESIGN_SRC` or `<repo>/../research/redesign-src`
  (`_themes.js`, `_web.js`), not from this repository's `design/themes/` (read in this step). That folder does not exist on
  this machine. A spot check of the server's generated `theme.css` (the Classic dark block) gives the same values as this
  repository's `web/theme.css`; a full byte comparison was not possible from this worktree. Either way the console reads a
  second copy of the source, which matters for criterion 4 (3.1, phase 4).
- **Tests**: `tools/tests/test_design_package.py` already runs `--check`, drift, version and lock rules.

### 2.2 Gaps that decide the design (found by reading, not guessed)

1. **Classic has two definitions that differ.** The app's Classic is hand-written (`PNTheme.classic(dark:)` in
   `PNTheme.swift` and the `:root` block of `tokens.css`, "the look the app had", not generated). The web's Classic is
   `clL` and `clD` in `_web.js`. Every difference among the 30 colours of 3.3 and the radii, found by a script comparing
   the two in this step (the web dark values are confirmed in the generated `web/theme.css`):

   | Token (source / public) | App Classic light | Web Classic light | App Classic dark | Web Classic dark |
   |---|---|---|---|---|
   | `bg` / `background` | `#F5F5F7` | `#FFFFFF` | `#1E1E20` | `#1E1E20` |
   | `surface` / `surface` | `#FFFFFF` | `#FFFFFF` | `#2C2C2E` | `#1E1E20` |
   | `surface2` / `surfaceAlt` | `#EEEEF1` | `#F5F5F7` | `#3A3A3C` | `#2C2C2E` |
   | `ink2` / `textSecondary` | `#3A3A3C` | `#48484A` | `#C7C7CC` | `#C7C7CC` |
   | `ready` / `success` | `#15803D` | `#15803D` | `#4CD964` | `#15803D` (inherited from light) |
   | `rec` / `recording` | `#FF3B30` | `#D70015` | `#FF453A` | `#FF453A` |
   | `answer` / `answer` | `#0058B0` | `#0A6CFF` | `#64B5FF` | `#4D9DFF` |
   | `docs` / `docs` | `#7D3C9E` | `#6B3FD1` | `#D29BF5` | `#6B3FD1` (inherited from light) |
   | `focus` / `focus` | `#FFFFFF` | not defined | `#2C2C2E` | not defined |
   | `actEdge` / `accentEdge` | `#0A6CFF` | not defined | `#0A6CFF` | not defined |
   | radius button / card / field | 7 / 14 / 6 | 8 / 12 / 6 | same | same |
   | radius chip | 10 | not defined | 10 | not defined |

   That is 11 colour values that differ between the two (6 light, 5 dark), 2 colours web Classic does not define, and 2
   radii that differ. The web console's Classic card background follows `surface2` (`cardBg: 'surface2'` in `WX.cl` of
   `_web.js`), so it moves with `surfaceAlt`. All other published colours are equal. So "Classic from the same source the
   app and the console use" is not true today: Classic is the one theme with two sources. Roadbook and Broadsheet are one
   source (generated into Swift, tips CSS and web CSS), and so is Volya.

   Tokens that are not published also differ between the two Classics (for example title size 26 in the app, 32 in
   `CLB`; display tracking 0 in the app, `-0.01em` on the web). They are outside this task (3.4 keeps them per surface).

   The app's Classic has a third hand-written copy: the `:root` block of `tokens.css` (lines 1 to 63), with its own
   older names (`--bg`, `--surface-2`, `--text-2`, `--k-answer`, `--k-docs`, `--rec`, `--border`, `--shadow-card`, ...).
   Checked in this step: on every role it shares with the published set (background, surface, surfaceAlt, text,
   textSecondary, textTertiary, link, recording, answer, docs; light and dark) its values equal `PNTheme.classic` (compared
   by reading, not by script). `--border` (`#D2D2D7`) and `--separator` (`#E8E8ED`) are not `frame` (`#C7C7CC`) or
   `line` (`#E5E5EA`): they have no published counterpart and stay as they are. Its font stack
   (`-apple-system,BlinkMacSystemFont,"SF Pro Text",system-ui,sans-serif`) differs from the console's.
2. **Spacing is not in `design/themes` at all.** It is hand-written twice: `PN.Space` (`x1..x6` = 4, 8, 12, 16, 20, 24) in
   `PacenoteTheme.swift:93-94`, and `--space-1..6` at `tokens.css:31`, outside the GENERATED markers. The web
   `theme.css` has no spacing scale (checked: no `--space` or spacing variable in it). App Classic radii are `PN.Radius`
   and `--radius-s/m/l` (`tokens.css:30`, also outside the markers); web radii are `r`, `rb`, `rf` in `_web.js`
   (`cl` 12, 8, 6; `rb` and `bs` 0). Volya radii are `rButton`, `rCard`, `rGlass`, ... in `themes.volya.js`, with
   defaults in `NEW_DEFAULTS` of the generator for the other styles.
3. **Fonts.** Roadbook and Broadsheet name a family per role in the source (`fD`, `fT`, `fM`, for example
   `fD:'Barlow Condensed, Arial Narrow, sans-serif'`). Classic names none: the app has `display: .system, text: .system,
   mono: .system` (`PNTheme.swift:196`, the system font, monospaced design for mono); the web `CLB` has `fD: SYS, fT: SYS`
   (a CSS stack, which `gen_web_theme.py:184` strips before parsing) and its mono stack is hard-coded in
   `gen_web_theme.py:81` (`ui-monospace, 'SF Mono', Menlo, monospace`). The CSS stacks the console ships live in the
   generator (`FAMILY` and `SYS` in `gen_web_theme.py:23-32`), not in the source, so the lock does not cover them; the
   `SYS` string in `_web.js` and the one in the generator also differ in quoting (`Helvetica Neue` vs `'Helvetica Neue'`).
   The tips window's generated blocks use a second stack rule (`css_block` in `gen-theme.py:218-220`: `CSS_FONT` plus a
   fixed fallback per role), so the tips stacks and the console stacks differ in their fallbacks.
   **Weights:** the source has `tW` (title), `heroW`, `lblW`, `markW`, `nameW` (web, per element), but no weight per role
   (display, text, mono), and the app passes the weight per call (`PNTheme.font(_:_:_:)`). **Capitals:** `caps`
   (`'uppercase'` or `'none'`) is in the source for every style and is the app's `caps` Bool (buttons, labels and section
   heads in capitals).
4. **The token sets differ between app and web.** The web list `COLORS` has 31 colour keys. The app's `PNTheme`
   (generated styles and the hand-written Classic) has 28 of them; `p1`, `p2`, `p3` (the web palette dots) are web only.
   The app also has `focus`, `actEdge` and `spDot` (and the legacy `turn`, `onMe`, `danger`, `pending`, `pendingFill`),
   which `clL` and `clD` do not define (Roadbook and Broadsheet web themes do, from `_themes.js`). So the shared set is
   **28 colours**; the web also has `hi*`, `card*`, `ph*`, hero type and motion.
5. **The version lock covers the source only**, not the generator rules (`NEW_DEFAULTS`, `tok()`, `derived()` in
   `gen-theme.py`, `wt()` in `_web.js`, `FAMILY` in `gen_web_theme.py`). The values a theme resolves to can change under
   an unchanged lock if a rule changes while the source does not.
6. **Classic-only colours outside `PNTheme.classic`.** `PacenoteTheme.swift:207-208` hard-codes two Classic status colours
   (`#16A34A` ready, `#F06E00` not prepared) for one badge. They are not tokens of the theme, stay hand-written and are not
   published in v1.
7. **No JSON of the tokens exists** and no `/v1` route serves design data. The Swift package is the only consumer channel
   today, for Mac apps only; a web or non-Swift client app has nothing.

## 3. Design

### 3.1 One more output of the same generator

`scripts/gen-theme.py` gets one more output: `design/themes/web/pacenote-theme-tokens.v1.json`, built from the same
parsed source in the same run, so it cannot drift from the Swift, tips CSS and web CSS outputs. `--check` covers it like
the others. No second parser, no second source, no hand-edited file.

The app keeps reading its generated files from the same source (criterion 4): a theme change is a change of the source,
which needs a package version bump, which the JSON carries. For the console, criterion 4 needs one server change (2.1):
the server's `scripts/gen-web-theme.py` stops reading its own `research/redesign-src` copy and takes this repository's
generated `web/theme.css`, `web/webtheme_tokens.py` and the JSON at a pinned package version (the release file of 4.2),
so the console, the route and the app all follow one version. This repository's `webtheme_tokens.py` already carries the
email skin (`MAIL`), so nothing the server script makes today is lost. The exact mechanism (a copy of the release files
at a pinned version, or the server script reading this repository's `design/themes/`) is chosen in phase 4 with the
server tests; both meet criterion 4. This is phase 4.

### 3.2 Shared values move into the source: `design/themes/_shared.js`

Two kinds of values the JSON needs are not in the source today (2.2 items 2 and 3). Leaving them where they are would make
the JSON a third hand copy. So one new source file, `design/themes/_shared.js`, holds:

- `SPACE = [4, 8, 12, 16, 20, 24]` (the spacing scale, the same for every style);
- `FONT_STACK`: the CSS stack of each family, moved from `FAMILY` and `SYS` of `gen_web_theme.py` (with the quoting
  the console ships today, `'Helvetica Neue'`), plus two entries for the system faces: `system-ui` (stack
  `-apple-system, system-ui, 'Helvetica Neue', Arial, sans-serif`) and `ui-monospace` (stack
  `ui-monospace, 'SF Mono', Menlo, monospace`).

From it the generator writes: `PN.Space` (moved from the hand-written `PacenoteTheme.swift:93-94` into
`PNTheme+Tokens.swift`, same names and values, so no call site changes), `--space-1..6` (moved inside the GENERATED block
of `tokens.css`, same names and values), the font stacks of `web/theme.css` (same bytes as today), and the `spacing` and
`font.*.stack` of the JSON. Classic's `fD` and `fT` in the source become `system-ui` (instead of the `SYS` stack), so the
strip at `gen_web_theme.py:184` goes away, and the Classic mono special case at `gen_web_theme.py:81` goes away too:
Classic's `fM` in the source says `ui-monospace`. The console's Classic stacks stay byte for byte (they come from
`FONT_STACK`). In the generated Swift, `system-ui` and `ui-monospace` map to `PNFace.system` (the mono role keeps
the monospaced system design, as `PNTheme.font` does today), so the app's Classic fonts do not change. The tips window's
own stack rule (`css_block`, 2.2 item 3) and the `--font` stack of the tips `:root` block stay as they are: they are not
published, the tips window ships the bundled faces, and changing their fallbacks is not needed for this task.
`_shared.js` joins the lock (with `_classic.js` of 3.4, five files hashed instead of today's three). The console has no spacing scale
today and gets none in v1; it is not a reader of spacing, so criterion 4 holds for it.

### 3.3 Document shape (schema 1)

```json
{
  "schema": 1,
  "version": "1.1.0",
  "sourceSha256": "6886d7e4...",
  "themes": {
    "roadbook": {
      "light": { "color": { "background": "#F3EFE4", "...": "..." },
                 "font": { "display": { "family": "Barlow Condensed", "stack": "'Barlow Condensed', 'Arial Narrow', sans-serif" },
                           "text": { "family": "Barlow", "stack": "..." },
                           "mono": { "family": "JetBrains Mono", "stack": "..." },
                           "uppercaseLabels": true },
                 "radius": { "button": 0, "card": 0, "chip": 0, "field": 0 } },
      "dark":  { "...": "..." }
    },
    "broadsheet": { "light": { }, "dark": { } },
    "classic":    { "light": { "font": { "display": { "family": "system-ui", "stack": "-apple-system, system-ui, 'Helvetica Neue', Arial, sans-serif" },
                                         "text": { "family": "system-ui", "stack": "..." },
                                         "mono": { "family": "ui-monospace", "stack": "ui-monospace, 'SF Mono', Menlo, monospace" },
                                         "uppercaseLabels": false }, "...": "..." },
                    "dark": { } }
  },
  "spacing": { "1": 4, "2": 8, "3": 12, "4": 16, "5": 20, "6": 24 }
}
```

- `schema` is the shape version (integer, changes only on a breaking shape change, which v1 forbids by the additive-only
  rule). `version` is the design package version (`VERSION`), the one a client app compares. `sourceSha256` is the lock's
  source hash, for audit.
- **Identical key set in all six themes** (a key a theme does not use has its neutral value, never a missing key), so a
  client app never needs a per-theme "if present".
- **Readable public key names**, not the source's short ones, because additive-only freezes names forever
  (decision 3). The mapping is fixed in one table in the generator; this is the full list (source key to public key),
  approved by the owner on 04.12 and not to be changed:

  | Source | Public | Source | Public | Source | Public |
  |---|---|---|---|---|---|
  | `bg` | `background` | `ruleStrong` | `lineStrong` | `ready` | `success` |
  | `surface` | `surface` | `field` | `fieldBorder` | `readyText` | `successText` |
  | `surface2` | `surfaceAlt` | `focus` | `focus` | `notready` | `warning` |
  | `frame` | `frame` | `accent` | `accent` | `notreadyText` | `warningText` |
  | `ink` | `text` | `onAccent` | `onAccent` | `nrBg` | `warningPlate` |
  | `ink2` | `textSecondary` | `actEdge` | `accentEdge` | `rec` | `recording` |
  | `ink3` | `textTertiary` | `link` | `link` | `recText` | `recordingText` |
  | `rule` | `line` | `markBg` | `markBackground` | `answer` | `answer` |
  | `edge` | `edge` | `markFg` | `markForeground` | `docs` | `docs` |
  | `hlBg` | `highlightBackground` | `markDot` | `markDot` | `hlFg` | `highlightForeground` |

  That is 28 shared colours plus `focus` and `accentEdge` (30). `p1`, `p2`, `p3`, `spDot` and the legacy app roles are not
  published in v1 (web only or derived; they can be added later). For Classic, `focus` and `accentEdge` come from the one
  Classic of decision 1, with the app's values (`focus` = `surface`, `accentEdge` = `accent`).
- **Colours**: strings `#RRGGBB` or `transparent`. A colour that is "none" in the app (`nil`: `hlBg`, `markBg`, and `nrBg`
  in dark mode) and `'transparent'` on the web is published as `transparent`. A colour with alpha (Volya only) is not in
  v1.
- **Fonts** (per theme): `display`, `text`, `mono`, each `{ family, stack }`, and `uppercaseLabels` (bool).
  - `family` is the name of the face to load. Roadbook and Broadsheet: the first family of `fD`, `fT`, `fM` in the source
    (for example `Barlow Condensed`). Classic: `system-ui` for display and text, `ui-monospace` for mono. Both are real
    CSS generic keywords and mean "the platform's own face, no bundled font", which is what the app does (`.system`, and
    the monospaced system design for mono). A client app that pastes `family` into CSS gets a valid value.
  - `stack` is `FONT_STACK[family]` from `_shared.js` (3.2): the stack the console ships, byte for byte.
  - `uppercaseLabels` is the source's `caps` (`'uppercase'` gives `true`): buttons, labels and section heads are set in
    capitals, as the app's `caps` Bool. It says nothing about body text or titles (the name is narrow on purpose, because
    it is frozen). Classic is `false` in both app and web today.
  - **No weight in v1.** The source has no weight per role (2.2 item 3); publishing one would invent it and freeze it.
    A weight per element (title, label) can be added later as a new key without breaking anything.
- **Radii** (per theme): `button`, `card`, `chip`, `field`, numbers in px. Roadbook and Broadsheet: all 0 (`rb` and `bs` in
  `_web.js`; `NEW_DEFAULTS` rButton, rCard, rChip, rField = 0). Classic: the one Classic of decision 1, with the app's
  values (7, 14, 10, 6, from `PNTheme.classic`).
- **Spacing** (top level, the same for every theme): `"1"` to `"6"` from `SPACE` in `_shared.js`.
- Out of v1: motion, hero and name type, font weights, card and highlight decorations, the email skin, shadows. They can
  be added later because the rule is additive-only.

### 3.4 Classic: one definition (the main gap, decided)

Criterion 1 says the JSON comes "from the same source the app and the web console use", and criterion 4 says both keep
reading that source. For Roadbook and Broadsheet that is already true. For Classic it is not (2.2 item 1).

**Decided (decision 1, 04.12): one Classic for the app, the console and the JSON, and the app's values win.**
`design/themes/_classic.js` holds one Classic for the **published tokens** (the 30 colours, the radii, the fonts and
`caps`), with the values of today's `PNTheme.classic`. The Swift `classic(dark:)`, the console's Classic CSS and the JSON
take them from it. Tokens that are not published (title size, tracking, hero type, the web-only `WX.cl` values) stay per
surface as today (2.2 item 1). The tips `:root` block keeps its older names, but its shared-role variables (`--bg`,
`--surface`, `--surface-2`, `--text`, `--text-2`, `--text-3`, `--accent`, `--rec`, `--k-answer`, `--k-docs`, light and
both dark blocks) move into a second GENERATED block written from `_classic.js`, the same way `--space-*` moves (3.2);
the rest of `:root` (`--border`, `--separator`, the soft colours, shadows, type sizes) stays hand-written, being
unpublished. `_classic.js` joins the lock like `_shared.js` (3.2).

**What changes visibly: the web Classic (console, website, emails); the app does not change.** The web Classic
changes by exactly the rows of the table in 2.2 item 1 (11 colours, 2 radii) and the values derived from them:

| Mode | Public token (source) | Console today | Console after |
|---|---|---|---|
| light | `background` (`bg`) | `#FFFFFF` | `#F5F5F7` |
| light | `surfaceAlt` (`surface2`), and with it the console's card background (`cardBg`) | `#F5F5F7` | `#EEEEF1` |
| light | `textSecondary` (`ink2`) | `#48484A` | `#3A3A3C` |
| light | `recording` (`rec`) | `#D70015` | `#FF3B30` |
| light | `answer` (`answer`) | `#0A6CFF` | `#0058B0` |
| light | `docs` (`docs`) | `#6B3FD1` | `#7D3C9E` |
| dark | `surface` (`surface`) | `#1E1E20` | `#2C2C2E` |
| dark | `surfaceAlt` (`surface2`), card background too | `#2C2C2E` | `#3A3A3C` |
| dark | `success` (`ready`) | `#15803D` | `#4CD964` |
| dark | `answer` (`answer`) | `#4D9DFF` | `#64B5FF` |
| dark | `docs` (`docs`) | `#6B3FD1` | `#D29BF5` |
| both | button radius | 8 | 7 |
| both | card radius | 12 | 14 |

The console's Classic also gains `focus`, `accentEdge` and a chip radius (10) it does not use today (no visible change
from those). The app and the tips window do not change (the tips `:root` already equals the app's Classic on the shared
roles, 2.2 item 1). Roadbook, Broadsheet and Volya do not change.

The website reads the same `_web.js` Classic as the console (`_web.js` lines 1 and 25: "the site and the console take the
style and mode set in the console"), so a site set to Classic changes by the same rows. The email skin (`MAIL` in
`webtheme_tokens.py`, built by `mail()` in `gen_web_theme.py` from the same Classic palette, read in this step) changes
in Classic too: light `bg` (`#FFFFFF` to `#F5F5F7`), `ink2` (`#48484A` to `#3A3A3C`), `surface2` and the code box
background `codeBg` (`#F5F5F7` to `#EEEEF1`); dark `surface2` and `codeBg` (`#2C2C2E` to `#3A3A3C`). Its radii are
hard-coded in `mail()` (8 and 14) and its page colours are fixed (`#F5F5F7` light, `#000000` dark), so they do not
change. Note for the design review: in light the email body `bg` then equals the light page colour `#F5F5F7`, so the
email card loses its contrast with the page; task 4 lists it and the design review decides (keep, or a page colour in
`mail()` for Classic).

The console only shows the change once the server builds it from this repository's files (3.1, task 9 of section 13).
That task carries the before and after shots of the console's Classic (made by the harness, not by an agent) and the
design review; it ships under package 1.1.0 (T5).

Considered and not chosen (04.12): A (publish the app's Classic, console keeps its own), B (publish the web Classic
only), C (publish both). A and B leave criteria 1 and 4 unmet for Classic; C keeps two Classics for ever.

Classic has left the Settings picker (`PNStyle.pickable` is Roadbook, Broadsheet, Volya), but its code and tokens stay and
the console still serves it, and the task names it, so it is in.

### 3.5 Volya

Volya shares the source and the generator but is not in the acceptance criteria. **Decided (decision 2, 04.12): Volya is
not in v1.** It is not in the JSON, the key mapping or the tests of section 7. A theme can be added later by an additive
change (and then never removed).

## 4. API and delivery

### 4.1 Where the file comes from

The generator output is deterministic: sorted keys, two-space indent, LF, no timestamp, trailing newline. The same source
gives the same bytes on every machine.

### 4.2 Two ways to reach it (both)

1. **Read-only route**: `GET /v1/design/themes` returns the JSON. Added to the server's public contract
   `openapi/v1.yaml` and its committed floor `openapi/v1.snapshot.yaml` (server CHANGELOG 0.17.0, PB-140), because a
   client app's token is accepted only on the operations of that contract (4.3). A per-style route is out of v1.
2. **A file of each release**: the same JSON attached to the release of the package (`design-vMAJOR.MINOR.PATCH` tag,
   README "Versions and tags") and to the app release, so a client that cannot call the API (CI, a static site) can take
   it at a pinned version.

Team decision T1: both, built from the same generated bytes; the route for apps online, the release file as the pin.

### 4.3 Auth (server facts, read in this step)

The server CHANGELOG 0.17.0 (PB-141) says: `/v1` accepts a client app's access token (RS256 JWT, 15 minutes) only on the
operations of the public contract and only with the `pacenote` scope; every other `/v1` route answers `403` to it, and
Pacenote's own `pna_` tokens are unchanged. `tests/test_oidc.py` (`test_scopes_limit_what_the_app_gets`) proves the `403`
without the scope. So the route is added to the public contract and needs the existing `pacenote` scope; no new scope is
proposed (nothing private in the data). 401 and 403 are the server's existing behavior. **Decided (decision 4, 04.12):
a token is required**, a client app's `/v1` token with the existing `pacenote` scope. There is no anonymous access, even though the data is public; the client identity is
then known for usage counts and a later deprecation notice.

### 4.4 Version and ETag (server conventions, read in this step)

- Body fields `version` (package version) and `schema`.
- `ETag`: the server's helper `etag(v)` in `context.py` writes the quoted version (`"<v>"`). For this route the tag is
  `"<package version>"`, for example `"1.1.0"`. That is safe because one package version means one exact JSON (4.7 makes
  the generator stop when the JSON changes under an unchanged version).
- `If-None-Match` equal to the tag returns `304` with no body and the same `ETag`, as `playbook.py` (`matches()`) and
  `entitlements.py` already do.
- `Cache-Control`: the server's middleware (`main.py:233`) sets `no-store` on every response. Team decision T4: keep it
  (no exception for one route); a client keeps its own copy and revalidates with `If-None-Match`, which costs one small
  `304`.
- No `X-Pacenote-Theme-Version` header (the body and the ETag carry the version).

### 4.5 Additive-only, defined

For API v1: a key, a theme, a mode or a token group that has been published is never removed, renamed or retyped. New
keys and new themes may appear, so a client must ignore unknown keys. **Values may change** (a corrected colour is a
design fix, a PATCH under the package rule) because the point of the data is that a theme change reaches every reader by
version. A client that needs frozen values pins the version through the release file (4.2). A change that cannot be
additive (a removed or renamed key) needs `/v2` and a new `schema`, and is out of this task. This matches the server's
rule in DEVELOPMENT.md as quoted in its CHANGELOG: "`/v1` only grows, a breaking change is `/v2` with a support period".

This is consistent with the package rule (MINOR for a new token or theme, PATCH for a changed value). The package rule
also lets a MAJOR bump remove or rename a Swift API; the JSON does not follow that: a MAJOR package bump does not remove
a published JSON key. **Decided (decision 5, 04.12): this additive-only rule is accepted as written in this
section.**

### 4.6 Recording changes

The "API section of the CHANGELOG" exists in the server repository: its `CHANGELOG.md` has a `### API` section per release
(for example 0.17.0, PB-140 and PB-142). Team decision T2: the server CHANGELOG `### API` gets the entry for the route and
for every schema or version change of the published JSON. This repository records the data under the package
`CHANGELOG.md` (`## 1.1.0`) and under Unreleased of the app `CHANGELOG.md` when a release carries it (the app
`CHANGELOG.md` has no API section; none is added).

### 4.7 Closing the version hole

`themes.lock` today hashes the source only (2.2 item 5). Team decision T3: the lock also records the SHA-256 of the
generated JSON, and the generator stops when the JSON hash changed under an unchanged `VERSION`, as it does for the
source. A rule change in the generator then needs a version bump like a source change, and the ETag of 4.4 stays exact.

## 5. Data and privacy

- The data is public design values: no user data, no org data, no secrets, nothing per user. The JSON is the same for
  every caller; the server stores nothing for it.
- The token is checked for access only; no new field is written to the token, the user profile or analytics. Per-client
  request counts, if wanted, use the server's existing request log (method, path template, status, time, user id; never
  content, `main.py:229-231`) and fall under its own privacy text. Nothing new goes into telemetry
  (`rules/analytics.yaml` is not touched) and `PRIVACY.md` / `PRIVACY.uk.md` need no change.
- Fonts: family names and CSS stacks only. No font file is served; the licences of the bundled faces (Barlow, Inter Tight,
  JetBrains Mono, IBM Plex Mono) stay with whoever ships them. A client app must ship or load the fonts itself, or fall
  back to the stack's system faces (said in the docs, section 6).
- Example names in the docs and tests are American (Mike, Emily).

## 6. UI and texts

There is no new UI in the Pacenote app and no new string: nothing is added to `app/Resources/i18n/en.json` or `uk.json`,
Settings, or the tips window. The console shows no screen for it in v1.

Documentation (English and Ukrainian, in the same change, when the code is approved):

| File | Change | EN text (draft) | UK text (draft) |
|---|---|---|---|
| `DEVELOPMENT.md`, Design package and themes | a bullet "Theme data (PB-160)" | "The same run writes `design/themes/web/pacenote-theme-tokens.v1.json`; the server serves it at `/v1/design/themes` and attaches it to each release. It only ever grows: keys are never removed or renamed. Spacing and font stacks live in `design/themes/_shared.js`." | "Той самий запуск пише `design/themes/web/pacenote-theme-tokens.v1.json`; сервер віддає його на `/v1/design/themes` і додає до кожного релізу. Він лише росте: ключі не видаляються й не перейменовуються. Відступи і стеки шрифтів лежать у `design/themes/_shared.js`." |
| `Packages/PacenoteDesign/README.md`, `README.uk.md` | a section "Theme data for apps that are not Swift" | "A client app that is not a Mac app reads the same themes as JSON (schema 1). Ship the fonts yourself: the data has family names and CSS stacks only. `system-ui` and `ui-monospace` mean the platform's own face." | "Застосунок, що не є Mac-застосунком, читає ті самі теми як JSON (схема 1). Шрифти додайте самі: у даних лише назви родин і CSS-стеки. `system-ui` і `ui-monospace` означають системний шрифт платформи." |
| `Packages/PacenoteDesign/CHANGELOG.md` | `## 1.1.0` section | "Theme data JSON (PB-160); spacing and font stacks moved into the source." | not needed (the package changelog is English only) |
| `CHANGELOG.md` Unreleased | one bullet when code lands | "Theme tokens as versioned JSON for client apps (PB-160)." | not needed (CHANGELOG is English) |
| `docs/en/live-tips.md` and `docs/uk/live-tips.md` | only if the app's release notes list it; otherwise none | | |

The API reference of the route (request, response, ETag, 304, 401, 403, field list) is written in the server
repository's `docs/en/api-v1.md` and `docs/uk/api-v1.md`, where the other `/v1` operations are described.

## 7. Tests that will prove it

Python (this repository, `tools/tests/test_design_package.py` and a new `tools/tests/test_theme_tokens_json.py`):

1. `--check` fails when the JSON on disk differs from the generator's output, and passes on a clean tree.
2. The JSON is deterministic: two runs give identical bytes (no timestamp); keys are sorted.
3. All six themes (roadbook, broadsheet, classic, each light and dark) are present, and every theme has the same key set
   in each group (`color`, `font`, `radius`).
4. Value parity: for every colour of Roadbook and Broadsheet the JSON value equals the value generated into
   `PNTheme+Tokens.swift`, `tokens.css` and `web/theme.css`. For Classic (decision 1), the JSON equals the generated
   Swift and web CSS for Classic; the old outputs are kept as fixtures and the diff of the web outputs (`web/theme.css`,
   `webtheme_tokens.py`) to their fixtures is exactly the rows of 2.2 item 1 (11 colours, 2 radii, and the added `focus`,
   `accentEdge`, chip radius) plus the web values derived from them by `wt()` (`cardBg`, which follows `surfaceAlt` in
   Classic; the other derived values, `btnBg`, `btnFg`, `hiFg`, `footBd`, read `accent`, `onAccent`, `link` and `rule`,
   which do not change) and by `mail()` (the Classic email `bg`, `ink2`, `surface2`, `codeBg` of 3.4), nothing else, and
   the app outputs (`PNTheme+Tokens.swift`, the tips `tokens.css`) are byte-identical to their fixtures on every
   published token. The tips `:root` shared-role variables are
   generated (`--check` fails on a hand edit) and equal today's hand-written values byte for byte; the generated Swift
   `classic(dark:)` equals today's `PNTheme.classic` on every published token.
5. **Key-set snapshot that never shrinks**: `tools/tests/fixtures/theme-tokens-keys-v1.txt` lists every published key path;
   the test fails if any line of the snapshot is missing from the JSON, and passes when new paths appear.
6. Shape and values: colours are `#RRGGBB` or `transparent`; every font role has a non-empty `family` and `stack`, and
   `stack` equals `FONT_STACK[family]` and the matching `--pn-font-*` of `web/theme.css`; Classic fonts are `system-ui`,
   `system-ui`, `ui-monospace` and generate `PNFace.system` in Swift; `uppercaseLabels` is a bool equal to the source's
   `caps`; radii and spacing are non-negative numbers; no `weight` key exists.
7. Spacing and stacks have one source (drift, not a value comparison): `PN.Space` in `PNTheme+Tokens.swift`,
   `--space-1..6` inside the GENERATED block of `tokens.css`, the font stacks of `web/theme.css` and the JSON all come from
   `_shared.js`; a changed `SPACE` regenerates all of them; `PacenoteTheme.swift` and the part of `tokens.css` outside the
   markers no longer define them (a grep test); `--check` fails on a hand edit of any of them.
8. Version rules: a changed JSON under an unchanged `VERSION` stops the generator (the 4.7 lock rule); a bumped
   `VERSION` needs its `## VERSION` section; the JSON `version` equals `VERSION`; `sourceSha256` equals the lock, which
   now hashes five source files including `_shared.js` and `_classic.js`.
9. A changed rule of the generator (for example a default in `NEW_DEFAULTS`) that changes the JSON stops the generator
   under the old version (proves the version hole is closed).
10. The generator reads only the repo source (the existing `redesign-src` test also covers the new output). No
    non-American example names and no long dashes in the JSON or the docs (the existing lint).

Server (its own repository, written there): `200` with a valid token and the `pacenote` scope; `403` with a client
app token without that scope (as `test_scopes_limit_what_the_app_gets`); `401` without a token; `ETag` equals
`"<version>"`; `304` on a matching `If-None-Match`; the response bytes equal the release file; the route is in
`openapi/v1.yaml` and the contract and compatibility tests (`test_api_v1_contract.py`, `test_api_v1_compat.py`) pass;
an unknown path under `/v1/design/` returns the standard `404`.

Not testable in this repository: that the live route is reachable by a real client through the OpenID Connect provider.
The browser and app UI tests are not run for the JSON work (nothing visible changes). The console's Classic changes
(decision 1), so the server task that switches the console to this repository's files needs the console's before and
after shots of Classic (by the harness, not by an agent; task 9 of section 13).

## 8. Phases

| Phase | What | Where | Gate |
|---|---|---|---|
| 0 | Owner decisions 1 to 5 | this spec | done 04.12 (section 12) |
| 1 | `_shared.js` (spacing, font stacks) and Classic in one source with the app's values (decision 1): `_classic.js`, generated Swift `classic(dark:)`, tips `:root` shared-role variables, web CSS; `PN.Space` and `--space-*` generated | this repo | tests 4 and 7; `--check` |
| 2 | JSON output, key mapping, lock covers the JSON, package CHANGELOG (version 1.1.0 is opened before phase 1, task 1 of section 13) | this repo | tests 1 to 10 |
| 3 | Release file: JSON attached to the `design-v1.1.0` tag and the app release | this repo (ship skill) | release checklist; only with the owner's yes |
| 4 | `scripts/gen-web-theme.py` takes this repo's generated web files and JSON at a pinned version instead of `research/redesign-src` (3.1); `/v1/design/themes` in `openapi/v1.yaml` and the snapshot, route, ETag, 304, server docs EN/UK, server CHANGELOG `### API` entry | server repository | server tests, its `--check`; **Security review** (new authenticated route in `server/`); before and after shots of the console's Classic by the harness and the design review of the 3.4 list |
| 5 | Docs EN/UK in this repo and the CHANGELOG Unreleased bullet | this repo | docs lint |

Phases 1 and 2 are independent of the server and can ship first; a client can already pin the release file (phase 3).
Team decision T6 (order): 1, 2, 3, then 4 with Security review, then 5. The design review of the console's changed
Classic happens in phase 4, where the console starts to show it. Section 13 breaks the phases into tasks.

## 9. Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Classic differs between app and web (2.2) | the main acceptance gap; a client looks different from the app | decided: one Classic with the app's values (decision 1); parity test 4 against the full list |
| Public key names are frozen by additive-only | a bad name stays forever | readable names approved 04.12 (decision 3), the full table in 3.3, mapping in one place in the generator |
| Font shape frozen too early | a weight or family form that is wrong stays forever | only what the source names is published (family, stack, caps); weights are left out of v1 and can be added |
| Values change under a version | a client app changes colour without a code change | by design (4.5); release file for pinning; the CHANGELOG records value changes as PATCH |
| Version hole (rules change, lock does not) | the JSON changes under an unchanged version and the ETag lies | the lock records the JSON hash (4.7) |
| Moving spacing and stacks into the source | a hand-written value is lost or changed in the move | test 7, same names and values, `--check` |
| Server work in another repository | this repo cannot prove the route | phase 4 has its own tests and Security review |
| The server builds the console from its own copy of the source (2.1) | the console can drift from the app even for Roadbook and Broadsheet | phase 4 makes the server take this repo's generated files at a pinned version; the server's `--check` and a byte comparison with the release file |
| Fonts not shipped | the client app shows fallback faces | docs say it; stacks have system fallbacks |
| Moving Classic into the source can change a look | the console's, a Classic site's and the Classic emails' look changes visibly; in light the email body loses contrast with the page (3.4) | approved by the owner 04.12 with the full change list in 3.4; fixture diff test (task 4), before and after shots and design review (task 9) |
| Contrast and accessibility | a client may use a token pair that fails contrast | out of scope for v1; the roles (`text` on `background`) are documented, the app's existing tests stay |
| The data is wrong for a client that expects semantic roles beyond ours | scope creep to components | out of scope; additive later |

## 10. Out of scope

Components, layouts, motion, hero and name type, font weights, shadows, publishing the email skin (it follows the one Classic, 3.4), Volya (decision 2),
font files, a spacing scale for the console, a theme editor, per-org custom themes, a webhook or push when a theme changes
(clients revalidate with `If-None-Match`).

## 11. What the owner sees after the work

A client app that signs in with Pacenote (with a `/v1` token and the `pacenote` scope) reads the three themes, light and
dark, with one call, checks one version, and updates by version when a theme changes. On the owner's own screens:

- The app and the tips window do not change.
- **The console's Classic changes visibly** (light page background, alternate surface and card background, secondary
  text, recording red, answer and docs colours; dark surface, alternate surface and card background, success green,
  answer and docs colours; button radius 8 to 7, card radius 12 to 14; full list in 3.4). A website set to Classic changes
  the same way, and the Classic emails change their body, secondary text and code box colours (3.4). Classic's title
  size and tracking stay as they are on each side. The console and the emails change when the server task (task 9 of
  section 13) ships; when the website changes depends on how the site is built, which this spec did not verify.
- Nothing changes for Roadbook, Broadsheet or Volya, and spacing and fonts look the same everywhere (they move into the
  source with the same values).

After phase 4 the console is built from this repository's files at a pinned version instead of the server's own copy of
the source; the spot check in 2.1 found the same values, and the server's `--check` in phase 4 shows any remaining
difference before it ships.

## 12. Owner decisions 04.12

Bohdan decided all five questions on 04.12. Each one is listed below with what it changes in this spec. The numbers stay
1 to 5, so "decision N" elsewhere in the spec points here.

### 12.1 Decisions and what they change

1. **One Classic for the app, the console and the JSON; the app's values win** (option D with the app's values).
   Changes: Classic gets one source, `design/themes/_classic.js`, with today's `PNTheme.classic` values (3.4); the Swift
   `classic(dark:)`, the tips `:root` shared-role variables, the console's Classic CSS and the JSON are generated from it
   (3.4, phase 1). Criteria 1 and 4 hold for all three published themes. The JSON's Classic `focus`, `accentEdge` and
   radii are the app's (3.3). **The console's Classic changes visibly** (and a website set to Classic; the Classic
   emails change their light `bg`, `ink2`, `surface2` and code box, and their dark `surface2` and code box, as 3.4 lists):

   | Mode | Public token | Console today | Console after |
   |---|---|---|---|
   | light | `background` | `#FFFFFF` | `#F5F5F7` |
   | light | `surfaceAlt` (and the card background) | `#F5F5F7` | `#EEEEF1` |
   | light | `textSecondary` | `#48484A` | `#3A3A3C` |
   | light | `recording` | `#D70015` | `#FF3B30` |
   | light | `answer` | `#0A6CFF` | `#0058B0` |
   | light | `docs` | `#6B3FD1` | `#7D3C9E` |
   | dark | `surface` | `#1E1E20` | `#2C2C2E` |
   | dark | `surfaceAlt` (and the card background) | `#2C2C2E` | `#3A3A3C` |
   | dark | `success` | `#15803D` | `#4CD964` |
   | dark | `answer` | `#4D9DFF` | `#64B5FF` |
   | dark | `docs` | `#6B3FD1` | `#D29BF5` |
   | both | button radius | 8 | 7 |
   | both | card radius | 12 | 14 |

   Plus `focus`, `accentEdge` and a chip radius (10) that the console gains but does not use (no visible change). The
   app and the tips window do not change. Test 4 (section 7) now has one Classic branch; the before and after shots and
   the design review move to the server task that makes the console show it (task 9 of section 13). Options A, B and C
   and the second Classic entry of C are dropped.
2. **Volya is not in v1.** Changes: the JSON has six themes (Roadbook, Broadsheet, Classic, light and dark); no alpha
   colours or glass tokens in schema 1 (3.3, 3.5); Volya is listed in Out of scope (10). Volya can be added later as an
   additive change.
3. **Readable key names with the fixed mapping table.** Changes: the table in 3.3 is approved and frozen; the generator
   holds it in one place; the source's short keys (`fD`, `bLS`, `stR`, ...) are never public. What is published in v1
   stays as 3.3 lists it: the 30 colours, fonts as `family` and `stack` per role and `uppercaseLabels`, no weights, radii
   `button`, `card`, `chip`, `field`, and the spacing scale. Test 5 (the key snapshot) takes the approved names.
4. **A client app's `/v1` token with the existing `pacenote` scope is required.** Changes: the route has no anonymous
   access and no new scope (4.3); it is added to the public contract `openapi/v1.yaml` so a client app token is accepted
   on it; the server tests prove `200` with the scope, `403` without it and `401` with no token (section 7, server).
5. **The additive-only rule is accepted** as written in 4.5: keys, themes, modes and groups are never removed, renamed
   or retyped; values may change by version; clients ignore unknown keys; a MAJOR package bump never removes a published
   JSON key; a breaking change means `/v2` and a new `schema`. Changes: none beyond 4.5; the key snapshot test (test 5)
   enforces it.

### 12.2 Decided by the team (engineering; they stand as written)

- T1. Delivery: both the route and the release file, from the same bytes (4.2).
- T2. CHANGELOG: the server `CHANGELOG.md` `### API` section records the route and every schema or version change; this
  repository records it in the package CHANGELOG and the app CHANGELOG Unreleased (4.6).
- T3. Version hole: the lock also records the JSON hash (4.7).
- T4. Cache: the server's `no-store` stays; `ETag` `"<version>"` and `304` on `If-None-Match` (4.4).
- T5. First version: package `1.1.0` (a new output is a MINOR change by the package rule), JSON `schema: 1`, tag
  `design-v1.1.0` with the release file, shipped only with the owner's yes.
- T6. Order of work: phases 1, 2, 3, then the server route with Security review, then docs (8).
- T7. Spacing and font stacks move into `design/themes/_shared.js` and join the lock (3.2).

## 13. Implementation tasks

Each task takes about one day or less and is written tests first: the listed tests (numbers of section 7) are written
and fail on the old code before the change (except the baseline of task 1), then the change makes them pass. Every app
task ends with `python3 scripts/gen-theme.py --check`, `tools/tests/` and the gate of its diff.

**Branch and version.** The theme lock lets the source change only once per package version (2.1: the generator stops
when the source hash changes while `VERSION` equals the lock's version). So the app tasks 1 to 6 land on one integration
branch, `team/PB-160-theme-tokens-v1`, not one by one on main, and the subtasks stay QA until it merges ("reaches main
with PB-160"). Task 1 bumps `VERSION` to `1.1.0` once (T5). A later task that changes the source or the JSON on that
branch first restores the lock from main (`git checkout main -- Packages/PacenoteDesign/themes.lock`, which says
`1.0.0`), then runs the generator, which rewrites the lock for `1.1.0` under the existing rule. No hand edit of the lock
and no change to the lock rule; the reviewer checks that the branch's lock says `1.1.0` and matches the source. Tasks
that write the lock run one after another, never in parallel. This does not bypass the guard: what reaches main is
one source change under one bump (1.0.0 to 1.1.0), exactly what the rule asks. Merging the branch into main is the
owner's word.

| # | Task | Repo | Depends on | Tests first | Done when |
|---|---|---|---|---|---|
| 1 | **Open 1.1.0 and freeze today's outputs.** Create the integration branch; `VERSION` 1.1.0 with a `## 1.1.0` section in the package `CHANGELOG.md` (filled as tasks land); save today's generated outputs (`PNTheme+Tokens.swift`, the tips `tokens.css`, `web/theme.css`, `web/webtheme_tokens.py`), today's `PNTheme.classic` values and today's tips `:root` block as fixtures under `tools/tests/fixtures/pb160/`. | app | none | a fixture test comparing the current outputs to the fixtures (green on this task: it is the baseline the later tasks diff against) | lock says 1.1.0 with the unchanged source hash; fixtures committed; `--check` green |
| 2 | **`_shared.js`: spacing and font stacks in the source** (3.2, T7; if it runs over a day, split into spacing first, then font stacks). `SPACE` and `FONT_STACK`; the generator writes `PN.Space` into `PNTheme+Tokens.swift` and `--space-1..6` into the GENERATED block of `tokens.css`, and takes the web font stacks from `FONT_STACK`; Classic `fD` and `fT` become `system-ui` and `fM` becomes `ui-monospace` in `_web.js` (the strip at `gen_web_theme.py:184` and the mono special case at `:81` go away); `system-ui` and `ui-monospace` map to `PNFace.system`; `_shared.js` joins the lock. | app | 1 | test 7; the stack part of test 6; outputs equal the task 1 fixtures except the moved spacing lines | `web/theme.css` byte-identical to its fixture; `PN.Space` and `--space-*` keep names and values; the hand-written copies are gone (grep test) |
| 3 | **`_classic.js` feeds the app** (decision 1, 3.4). New source file with the app's Classic values for the published tokens; the generator writes Swift `classic(dark:)` (moved out of the hand-written `PNTheme.swift`) and the tips `:root` shared-role variables as a second GENERATED block. | app | 2 | test 4, app side: the generated Swift Classic and the tips `:root` shared-role variables equal the task 1 fixtures byte for byte on every published token; `--check` fails on a hand edit of the new block | app and tips window unchanged (fixtures); `_classic.js` in the lock |
| 4 | **Web Classic from `_classic.js`** (decision 1). The published Classic keys leave `clL` and `clD` in `_web.js`; `gen_web_theme.py` takes them from `_classic.js`; web-only Classic tokens stay in `_web.js`. | app | 3 | test 4, web side: the diff of `web/theme.css` and `webtheme_tokens.py` to the task 1 fixtures is exactly the 11 colours and 2 radii of 3.4, the added `focus`, `accentEdge` and chip radius, `cardBg` and the Classic email values of 3.4; nothing else | diff test green; the email contrast note of 3.4 handed to the design review of task 9 |
| 5 | **The JSON output** (3.3, decisions 2 and 3). `design/themes/web/pacenote-theme-tokens.v1.json` from the same run: six themes, the fixed key mapping table, fonts, radii, spacing, `schema`, `version`, `sourceSha256`; deterministic; covered by `--check`; key snapshot `tools/tests/fixtures/theme-tokens-keys-v1.txt`. | app | 2, 4 | tests 1, 2, 3, 5, 6, test 4 for the JSON, test 10 | JSON generated and checked; no Volya; no `weight` key |
| 6 | **The lock covers the JSON** (4.7, T3). The lock records the JSON's SHA-256; the generator stops when the JSON changes under an unchanged `VERSION`; the old lock form (without the JSON line, as on main) is still read as a base. | app | 5 | tests 8 and 9 | a changed `NEW_DEFAULTS` value stops the generator under 1.1.0 |
| 7 | **Release file** (4.2, T1, T5). Merge the integration branch into main, tag `design-v1.1.0`, attach the JSON to the tag and to the app release. | app | 1 to 6 | release checklist: the attached file equals the generated JSON byte for byte | **only with the owner's yes** (pacenote-ship) |
| 8 | **Server: route `/v1/design/themes`** (4.2 to 4.4, decision 4, T2, T4). Bring the release files of the pinned `1.1.0` into the server repository (a copy of the release files or reading this repository; chosen here with the server tests, task 9 reuses it); add the route to `openapi/v1.yaml` and `openapi/v1.snapshot.yaml`; serve the pinned JSON; `ETag` `"<version>"`, `304` on `If-None-Match`, `no-store` kept; a client app token with the `pacenote` scope; server CHANGELOG `### API` entry; `docs/en/api-v1.md` and `docs/uk/api-v1.md`. | server | 7 | the server tests of section 7 (`200`, `403` without the scope, `401`, `ETag`, `304`, bytes equal the release file, contract and compat tests, `404` under `/v1/design/`) | server tests green; **Security review** (new authenticated route) |
| 9 | **Server: console built from this repository's files** (3.1, decision 1). `scripts/gen-web-theme.py` stops reading `research/redesign-src` and takes `web/theme.css` and `webtheme_tokens.py` at the pinned `1.1.0`, by the mechanism chosen in task 8. This is where the console's and the emails' Classic change. | server | 7, 8 | the server's `--check`; a byte comparison of the console's `theme.css` with the release file | before and after shots of the console's Classic by the harness; the design review approves the 3.4 list; server tests green |
| 10 | **Docs and CHANGELOG in this repository** (section 6, T6). `DEVELOPMENT.md` bullet, package `README.md` and `README.uk.md` section, app `CHANGELOG.md` Unreleased bullet, EN and UK in the same change. | app | 8 | docs lint (no long dashes, American example names) | EN and UK in sync |

Order (T6): 1, 2, 3, 4, 5, 6, then 7 (the owner's yes), then 8 and 9 in the server repository (8 with the Security
review, 9 with the design review), then 10. Tasks 1 to 6 do not depend on the server; after task 7 a client can already
pin the release file.
