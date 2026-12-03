# PB-160: Pacenote theme tokens as versioned data for client apps (API v1), spec

Status: spec for review. SPEC ONLY: no product code, no generator change, no CHANGELOG entry (code waits for the
owner's OK on the decisions in section 12). Task PB-160 (Feature "API", priority P2).

Sources read for this spec: `design/themes/` (`_themes.js`, `themes.volya.js`, `_web.js`, `web/theme.css`,
`web/webtheme_tokens.py`), `scripts/gen-theme.py`, `scripts/gen_web_theme.py`, `Packages/PacenoteDesign/` (`VERSION`,
`themes.lock`, `CHANGELOG.md`, `README.md`, `PNTheme.swift`, `PacenoteTheme.swift`), `app/Resources/tips/tokens.css`,
`DEVELOPMENT.md` (Design package and themes), `tools/tests/test_design_package.py`.

Not verified in this step: everything on the server side. The server, its `/v1` routes, the OpenID Connect provider,
its ETag and cache conventions and the CHANGELOG "API section" are not in this repository, and the server repository was
not read for this spec. Every server fact below is marked "to confirm" and no route name, scope name or header is
invented as fact: they are proposals (section 4) for the server owner to match to what exists.

## 1. Goal and scope

A client app that signs in with Pacenote (the OpenID Connect provider, `/v1`) reads the Pacenote themes as data, so it can
look like Pacenote without copying values by hand. The data is only tokens: colours, fonts, spacing, radii. Not
components, not layouts, not the email skin, not motion.

Acceptance criteria of the task, with where this spec answers each:

| # | Criterion | Answered in |
|---|---|---|
| 1 | Roadbook, Broadsheet, Classic, light and dark, as one versioned JSON from the same source the app and the console use | 3, 4.1, 4.2 |
| 2 | Reachable with a `/v1` token (read-only route or a file of each release), with a version and an ETag | 4.3, 4.4 |
| 3 | Additive-only, recorded in the API section of the CHANGELOG | 4.5, 4.6 |
| 4 | The app and the console keep reading the same source; a change reaches every reader by version | 3, 4.7 |

## 2. Current state in the code (checked in this step)

### 2.1 One source, one generator

- **Source** (the only copy, in git): `design/themes/_themes.js` (Roadbook and Broadsheet: `rbD`, `rbL`, `bsL`, `bsD`),
  `themes.volya.js` (Volya: `vlL`, `vlD`), `_web.js` (Classic for the web: `clL`, `clD`, and the web-only tokens).
  Each source entry is a flat object with short keys (`fD`, `bLS`, `stR`, `hlBg`, ...).
- **Generator** `python3 scripts/gen-theme.py` (`--check` for drift) writes four things and a lock:
  `Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift` (Roadbook, Broadsheet, Volya),
  the block between the GENERATED markers of `app/Resources/tips/tokens.css` (the tips window),
  `design/themes/web/theme.css` and `design/themes/web/webtheme_tokens.py` (the console and website, through
  `scripts/gen_web_theme.py`, which builds Classic, Roadbook and Broadsheet), and `Packages/PacenoteDesign/themes.lock`.
- **Version**: `Packages/PacenoteDesign/VERSION` is `1.0.0`. `themes.lock` holds that version and the SHA-256 of the
  three source files. A changed source under the same version stops the generator (exit 2). The package README sets the
  rule: MAJOR for a removed or renamed public API, MINOR for a new theme, token or component, PATCH for a changed value.
- **Console and site**: the server takes `web/theme.css` and `web/webtheme_tokens.py` as they are (DEVELOPMENT.md, Design
  package and themes), or builds the same files with its own `gen-web-theme.py` from the same source (to confirm which
  one runs today).
- **Tests**: `tools/tests/test_design_package.py` already runs `--check`, drift, version and lock rules.

### 2.2 Gaps that decide the design (found by reading, not guessed)

1. **Classic has two definitions that differ.** The app's Classic is hand-written (`PNTheme.classic(dark:)` and the
   `:root` block of `tokens.css`, "the look the app had", not generated). The web's Classic is `clL` and `clD` in
   `_web.js`. Measured today:

   | Token | App Classic light | Web Classic light | App Classic dark | Web Classic dark |
   |---|---|---|---|---|
   | `bg` | `#F5F5F7` | `#FFFFFF` | `#1E1E20` | `#1E1E20` |
   | `surface` | `#FFFFFF` | `#FFFFFF` | `#2C2C2E` | `#1E1E20` |
   | `surface2` | `#EEEEF1` | `#F5F5F7` | `#3A3A3C` | `#2C2C2E` |
   | `ink2` | `#3A3A3C` | `#48484A` | `#C7C7CC` | `#C7C7CC` |
   | `rec` | `#FF3B30` | `#D70015` | `#FF453A` | `#FF453A` |
   | `answer` | `#0058B0` | `#0A6CFF` | `#64B5FF` | `#4D9DFF` |
   | `docs` | `#7D3C9E` | `#6B3FD1` | `#D29BF5` | `#6B3FD1` (inherited from light) |
   | button / card / field radius | 7 / 14 / 6 | 8 / 12 / 6 | same | same |

   (The web dark `docs` is not set in `clD`, so it inherits the light `#6B3FD1`, a different purple from the app's.) So
   "Classic from the same source the app and the console use" is not true today: Classic is the one theme with two
   sources. Roadbook and Broadsheet are one source (generated into Swift, tips CSS and web CSS), and so is Volya.
2. **Spacing and most radii are not in `design/themes`.** Spacing is `PN.Space` in Swift (`x1..x6` = 4, 8, 12, 16, 20,
   24) and `--space-1..6` in `tokens.css`, identical by hand. App radii are `PN.Radius` (Classic 6, 10, 14; Roadbook and
   Broadsheet 0) and `--radius-s/m/l`. Web radii are `r`, `rb`, `rf` in `_web.js` (`cl` 12, 8, 6; `rb` and `bs` 0).
   Volya radii are `rButton`, `rCard`, `rGlass`, ... in `themes.volya.js`, with defaults in `NEW_DEFAULTS` of the
   generator for the other styles.
3. **Fonts are family names with a role** (display, text, mono) in the source (`fD`, `fT`, `fM`); no font files are in the
   package or in the data. The web maps them to CSS stacks (`FAMILY` in `gen_web_theme.py`).
4. **The token sets differ between app and web** (counted by command in this step). The web list `COLORS` has 31 colour
   keys. The app's `PNTheme` (generated styles and the hand-written Classic) has 28 of them; `p1`, `p2`, `p3` (the web
   palette dots) are web only. The app also has `focus`, `actEdge` and `spDot` (and the legacy `turn`, `onMe`, `danger`,
   `pending`, `pendingFill`), which `clL` and `clD` do not define (Roadbook and Broadsheet web themes do, from
   `_themes.js`). So the shared set is **28 colours**, not 31; the web also has `hi*`, `card*`, `ph*`, hero type and motion.
5. **The version lock covers the source only**, not the generator rules (`NEW_DEFAULTS`, `tok()`, `derived()` in
   `gen-theme.py`, `wt()` in `_web.js`). The values a theme resolves to can change under an unchanged lock if a rule
   changes while the source does not.
6. **No JSON of the tokens exists** and nothing in this repo is a `/v1` route. The Swift package is the only consumer
   channel today, for Mac apps only; a web or non-Swift client app has nothing.

## 3. Design

### 3.1 One more output of the same generator

`scripts/gen-theme.py` gets one more output: `design/themes/web/pacenote-theme-tokens.v1.json` (name to confirm), built
from the same parsed source in the same run, so it cannot drift from the Swift, tips CSS and web CSS outputs.
`--check` covers it like the others. No second parser, no second source, no hand-edited file.

The server takes the JSON as it takes the two web files today (copy of the generated file, or a one-line source change
in its generator). The app and the console keep reading their own generated files from the same source (criterion 4):
a theme change is a change of the source, which needs a package version bump, which the JSON carries.

### 3.2 Document shape (schema 1)

```json
{
  "schema": 1,
  "version": "1.1.0",
  "sourceSha256": "6886d7e4...",
  "themes": {
    "roadbook": {
      "light": { "color": { "background": "#F3EFE4", "...": "..." },
                 "font": { "display": { "family": "Barlow Condensed", "stack": "'Barlow Condensed', 'Arial Narrow', sans-serif", "weight": 700, "uppercase": true } },
                 "radius": { "button": 0, "card": 0, "field": 0 } },
      "dark":  { "...": "..." }
    },
    "broadsheet": { "light": { }, "dark": { } },
    "classic":    { "light": { }, "dark": { } }
  },
  "spacing": { "1": 4, "2": 8, "3": 12, "4": 16, "5": 20, "6": 24 }
}
```

- `schema` is the shape version (integer, changes only on a breaking shape change, which this spec forbids in v1 by the
  additive-only rule). `version` is the design package version (`VERSION`), the one a client app compares. `sourceSha256`
  is the lock's source hash, for audit.
- **Identical key set in all six themes** (a key a theme does not use has its neutral value, never a missing key), so a
  client app never needs a per-theme "if present".
- **Readable public key names**, not the source's short ones, because additive-only freezes names forever
  (decision 3). The mapping is fixed in one table in the generator; this is the proposed full list (source key to public
  key), for the owner to approve:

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
  published in v1 (web only or derived; they can be added later). `focus` and `accentEdge` do not exist for web Classic
  today: for Classic they take the app Classic values (`focus` = `surface`, `accentEdge` = `accent`), which are part of
  decision 1.
- **Scope of tokens (only the four groups of the task)**: `color` (the 30 above), `font` (display, text, mono: family, a
  CSS stack, weight, uppercase flag; no files), `radius` (`button`, `card`, `field`, `chip`), `spacing` (the 4-point scale,
  same for every theme). Out: motion, hero and name type, card and highlight decorations, the email skin, shadows. They can
  be added later because the rule is additive-only.
- **Where each radius comes from per theme**: Roadbook and Broadsheet are square: `button`, `card`, `field`, `chip` = 0
  (`rb` and `bs` in `_web.js`; `NEW_DEFAULTS` rButton, rCard, rField, rChip = 0 in the generator). App Classic
  (`PNTheme.classic`): `radiusButton` 7, `radiusCard` 14, `radiusField` 6, `radiusChip` 10. Web Classic (`cl` in
  `_web.js`): `rb` 8, `r` 12, `rf` 6, and no chip radius. Which Classic wins is decision 1; the chip radius of web Classic is
  taken from the app.
- Colours are strings `#RRGGBB` or `transparent`; a colour with alpha (Volya only) is not in v1. Numbers are in px as
  integers or decimals.

### 3.3 Classic: one definition (the main gap)

Criterion 1 says the JSON comes "from the same source the app and the web console use", and criterion 4 says both keep
reading that source. For Roadbook and Broadsheet that is already true. For Classic it is not, because two definitions exist
(2.2 item 1). Options (decision 1):

- **A. Publish the app's Classic; the console keeps its own web Classic.** Move the app's hand-written values into
  `design/themes/` (a new `_classic.js`) and generate the Swift `classic(dark:)`, the `:root` block of `tokens.css` and the
  JSON from it. The app's look does not change. **This does not close the gap:** the console's Classic (`clL`, `clD`)
  still differs from the published one, so criteria 1 and 4 hold for Roadbook and Broadsheet only, and Classic is the
  documented exception.
- **B. Publish the web Classic only.** Cheap, but a client app in Classic would not look like the Pacenote app.
- **C. Publish both** as `classic` (app) and `classicWeb` (console). Honest and additive; no look changes; two Classic
  entries to maintain, and criterion 4 is met per entry.
- **D. One Classic value set for app, console and JSON.** The only option that meets criteria 1 and 4 for Classic
  literally. The source holds one Classic; the app, tips CSS, console CSS and JSON are generated from it. **One side
  changes visibly:** if the app's values win, the console's Classic changes (page background, `surfaceAlt`, `textSecondary`,
  recording red, answer and docs colours, button and card radii 7 and 14); if the web's win, the app's Classic changes.
  Needs a before and after of the console, a design review and the owner's approval, and a MINOR bump.

Recommendation: D with the app's values winning (Classic is "the look the app had"; it has left the Settings picker, so the
app is the reference and the console is the follower), and C as the fallback if the owner does not want the console to
change. A and B are not recommended because they leave criteria 1 and 4 unmet for Classic.

Classic has left the Settings picker (`PNStyle.pickable` is Roadbook, Broadsheet, Volya), but its code and tokens stay and
the console still serves it, and the task names it, so it is in.

### 3.4 Volya

Volya shares the source and the generator but is not in the acceptance criteria. Recommendation: not in v1 (a theme can be
added later by an additive change and never removed). Decision 2.

## 4. API and delivery

### 4.1 Where the file comes from

The generator output is deterministic: sorted keys, two-space indent, LF, no timestamp, trailing newline. The same source
gives the same bytes on every machine, which makes the ETag stable.

### 4.2 Two ways to reach it (both proposed)

1. **Read-only route (proposed name, to confirm against the server's `/v1` conventions)**: `GET /v1/design/themes`
   returns the JSON. Optional `GET /v1/design/themes/{style}` (one style, both modes) is out of v1 unless the server
   owner wants it; one document is small (6 themes with about 50 values each; the size is measured in the tests, not estimated here).
2. **A file of each release**: the same JSON attached to the release of the package (`design-vMAJOR.MINOR.PATCH` tag,
   README "Versions and tags") and to the app release, so a client that cannot call the API (CI, a static site) can take
   it at a pinned version.

Recommendation: the route as the primary, the release file as the pin (decision 4).

### 4.3 Auth

The route needs a valid `/v1` access token, any scope that every signed-in client has (a new scope is not proposed:
fewer scopes, nothing private in the data). The 401 and 403 behavior is the server's existing one (to confirm). Whether
public design data should need a token at all is decision 5: the task says reachable "with a /v1 token", so the
recommendation is token required (client identity is then known for usage counts and a later deprecation notice).

### 4.4 Version and ETag

- Body field `version` (package version) and `schema`.
- Header `ETag: "<sha256 of the response bytes, first 16 hex>"` (strong), `Cache-Control: private, max-age=300,
  must-revalidate` (private because the response is behind a token; the value is for the server owner to confirm).
- `If-None-Match` equal to the ETag returns `304` with no body and the same ETag.
- Header `X-Pacenote-Theme-Version: 1.1.0` is not proposed (the body has it); fewer places to keep in step.

### 4.5 Additive-only, defined

For API v1: a key, a theme, a mode or a token group that has been published is never removed, renamed or retyped. New
keys and new themes may appear, so a client must ignore unknown keys. **Values may change** (a corrected colour is a
design fix, a PATCH under the package rule) because the point of the data is that a theme change reaches every reader by
version. A client that needs frozen values pins the version through the release file (4.2). A change that cannot be
additive (a removed or renamed key) needs `/v2` and a new `schema`, and is out of this task.

This is consistent with the package rule (MINOR for a new token or theme, PATCH for a changed value). The package rule
also lets a MAJOR bump remove or rename a Swift API; the JSON does not follow that: a MAJOR package bump does not remove
a published JSON key (decision 6 confirms it).

### 4.6 Recording changes

Every change of the published JSON is recorded in the API section of the CHANGELOG (criterion 3). Which CHANGELOG that is
cannot be confirmed from this repository: the app `CHANGELOG.md` has no API section today, and the "API section" that
the task names is probably in the server repository (to confirm). Proposal: the server CHANGELOG gets the API entry
(route, schema, version), and this repository records the theme data under the package `CHANGELOG.md` (`## 1.1.0`) and
under Unreleased of the app `CHANGELOG.md` when a release carries it. Decision 7.

### 4.7 Closing the version hole

`themes.lock` today hashes the source only (2.2 item 5). Proposal: the lock also records the SHA-256 of the generated
JSON, and the generator stops when the JSON hash changed under an unchanged `VERSION`, as it does for the source. A rule
change in the generator then needs a version bump like a source change. Decision 8.

## 5. Data and privacy

- The data is public design values: no user data, no org data, no secrets, nothing per user. The JSON is the same for
  every caller; the server stores nothing for it.
- The token is checked for access only; no new field is written to the token, the user profile or analytics. Per-client
  request counts, if wanted, use the server's existing request logs and fall under its own privacy text (to confirm).
  Nothing new goes into telemetry (`rules/analytics.yaml` is not touched) and `PRIVACY.md` / `PRIVACY.uk.md` need no
  change.
- Fonts: family names and CSS stacks only. No font file is served; the licences of the bundled faces (Barlow, Inter Tight,
  JetBrains Mono, IBM Plex Mono) stay with whoever ships them. A client app must ship or load the fonts itself, or fall
  back to the stack's system faces (said in the docs, section 6).
- Example names in the docs and tests are American (Mike, Emily).

## 6. UI and texts

There is no new UI in the Pacenote app and no new string: nothing is added to `app/Resources/i18n/en.json` or `uk.json`,
Settings, or the tips window. The console (server) shows no screen for it in v1.

Documentation (English and Ukrainian, in the same change, when the code is approved):

| File | Change | EN text (draft) | UK text (draft) |
|---|---|---|---|
| `DEVELOPMENT.md`, Design package and themes | a bullet "Theme data (PB-160)" | "The same run writes `design/themes/web/pacenote-theme-tokens.v1.json`; the server serves it at `/v1/design/themes` and attaches it to each release. It only ever grows: keys are never removed or renamed." | "Той самий запуск пише `design/themes/web/pacenote-theme-tokens.v1.json`; сервер віддає його на `/v1/design/themes` і додає до кожного релізу. Він лише росте: ключі не видаляються й не перейменовуються." |
| `Packages/PacenoteDesign/README.md`, `README.uk.md` | a section "Theme data for apps that are not Swift" | "A client app that is not a Mac app reads the same themes as JSON (schema 1). Ship the fonts yourself: the data has family names only." | "Застосунок, що не є Mac-застосунком, читає ті самі теми як JSON (схема 1). Шрифти додайте самі: у даних лише назви родин." |
| `Packages/PacenoteDesign/CHANGELOG.md` | `## 1.1.0` section | "Theme data JSON (PB-160)." | not needed (the package changelog is English only) |
| `CHANGELOG.md` Unreleased | one bullet when code lands | "Theme tokens as versioned JSON for client apps (PB-160)." | not needed (CHANGELOG is English) |
| `docs/en/live-tips.md` and `docs/uk/live-tips.md` | only if the app's release notes list it; otherwise none | | |

The API reference of the route (request, response, ETag, 304, 401, field list) is written in the server repository's
docs (to confirm) in English and Ukrainian by the same rule.

## 7. Tests that will prove it

Python (this repository, `tools/tests/test_design_package.py` and a new `tools/tests/test_theme_tokens_json.py`):

1. `--check` fails when the JSON on disk differs from the generator's output, and passes on a clean tree.
2. The JSON is deterministic: two runs give identical bytes (no timestamp); keys are sorted.
3. All six themes (roadbook, broadsheet, classic, each light and dark) are present, and every theme has the same key set
   in each group (`color`, `font`, `radius`).
4. Value parity: for every colour of Roadbook and Broadsheet the JSON value equals the value generated into
   `PNTheme+Tokens.swift`, `tokens.css` and `web/theme.css`. For Classic it depends on decision 1: under D, the JSON
   equals the generated Swift, tips CSS and web CSS for Classic, and the Classic values are the ones chosen (the old
   hand-written output is kept as a fixture and the diff to it is exactly the listed visible changes, nothing else); under
   A or C, the `classic` entry equals today's hand-written app values byte for byte and the app's Classic output does not
   change, and the test states that the web Classic differs (A) or equals `classicWeb` (C).
5. **Key-set snapshot that never shrinks**: `tools/tests/fixtures/theme-tokens-keys-v1.txt` lists every published key path;
   the test fails if any line of the snapshot is missing from the JSON, and passes when new paths appear.
6. Colour values are valid `#RRGGBB` or `transparent`; fonts have a non-empty family and stack and a weight; radii and
   spacing are non-negative numbers; spacing equals `PN.Space` (4, 8, 12, 16, 20, 24) so the Swift side and the data
   cannot differ.
7. Version rules: a changed JSON under an unchanged `VERSION` stops the generator (the 4.7 lock rule); a bumped
   `VERSION` needs its `## VERSION` section; the JSON `version` equals `VERSION`; `sourceSha256` equals the lock.
8. A changed rule of the generator (for example a default in `NEW_DEFAULTS`) that changes the JSON stops the generator
   under the old version (proves the version hole is closed).
9. The generator reads only the repo source (the existing `redesign-src` test also covers the new output). No
   non-American example names and no long dashes in the JSON or the docs (the existing lint).

Server (its own repository, written there, to confirm names): `200` with a valid token and the JSON; `ETag` present and
stable for the same bytes; `304` on a matching `If-None-Match`; `401` without a token; `403` with a token of the wrong
audience if the server checks it; the response equals the file of the release; `Cache-Control` is as agreed; an unknown
path under `/v1/design/` returns the server's standard `404`.

Not testable in this repository, to be checked by the server owner: that the live route is reachable by a real
client through the OpenID Connect provider. The browser and app UI tests are not run (nothing visible changes).

## 8. Phases

| Phase | What | Where | Gate |
|---|---|---|---|
| 0 | Owner decisions in section 12 | this spec | the owner's OK |
| 1 | Classic in one source (per decision 1; D recommended): `_classic.js`, generated Swift, tips CSS, web CSS | this repo | Classic parity test (test 4); design review of the console if D; `--check` |
| 2 | JSON output, key mapping, lock covers the JSON, version bump 1.1.0, package CHANGELOG | this repo | tests 1 to 9 |
| 3 | Release file: JSON attached to the `design-v1.1.0` tag and the app release | this repo (ship skill) | release checklist; only with the owner's yes |
| 4 | `/v1/design/themes` route, ETag, 304, auth, server docs EN/UK, API CHANGELOG entry | server repository | server tests; **Security review** (new authenticated route in `server/`) |
| 5 | Docs EN/UK in this repo and the CHANGELOG Unreleased bullet | this repo | docs lint |

Phases 1 and 2 are independent of the server and can ship first; a client can already pin the release file (phase 3).

## 9. Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Classic differs between app and web (2.2) | the main acceptance gap; a client looks different from the app | decision 1, parity test |
| Public key names are frozen by additive-only | a bad name stays forever | readable names agreed before code (decision 3), the full table in 3.2, mapping in one place in the generator |
| Values change under a version | a client app changes colour without a code change | by design (4.5); release file for pinning; the CHANGELOG records value changes as PATCH |
| Version hole (rules change, lock does not) | the JSON changes under an unchanged version | the lock records the JSON hash (4.7) |
| Server work in another repository | this repo cannot prove the route | phase 4 has its own tests and Security review; mark as not verified here |
| Fonts not shipped | the client app shows fallback faces | docs say it; stacks have system fallbacks |
| Moving Classic into the source can change a look | the app's Classic is "the look the app had"; under D the console changes | parity test against the old output, console before and after, design review, owner approval |
| Contrast and accessibility | a client may use a token pair that fails contrast | out of scope for v1; the roles (`text` on `background`) are documented, the app's existing tests stay |
| The data is wrong for a client that expects semantic roles beyond ours | scope creep to components | out of scope; additive later |

## 10. Out of scope

Components, layouts, motion, hero and name type, shadows, the email skin, Volya (unless decision 2 says so), font files,
a theme editor, per-org custom themes, a webhook or push when a theme changes (clients poll with `If-None-Match`).

## 11. What the owner sees after the work

Nothing changes in the Pacenote app or the console. A client app that signs in with Pacenote can read the six themes with
one call, check one version, and update by version when a theme changes.

## 12. Decisions for Bohdan (each with a recommendation)

1. **Which Classic is published?** A: the app's Classic, console keeps its own (leaves Classic as an exception to criteria
   1 and 4), B: the web Classic only, C: both (`classic` and `classicWeb`, no look changes), D: one Classic for app,
   console and JSON (one side changes visibly). Recommendation: D with the app's values winning, so criteria 1 and 4 hold
   for all three themes; C if you do not want the console to change.
2. **Is Volya in v1?** Recommendation: no. It is not in the task, it adds alpha colours and glass tokens that need a
   schema decision, and it can be added later without breaking anything; a theme added now can never be removed.
3. **Public key names.** Recommendation: readable names with a fixed mapping table (section 3.2) instead of the source's
   short keys, the same key set in all six themes, reviewed once before code because they are frozen. Say if you want
   the source's names as they are (faster, but `fD`, `bLS`, `stR` become public forever).
4. **Delivery.** Route, release file, or both. Recommendation: both: the route for apps online, the release file as the
   pin for CI and static clients, built from the same generated bytes.
5. **Does the route need a token?** Recommendation: yes, any valid `/v1` token and no new scope (matches the task wording and
   gives the server the client identity), even though the data is public.
6. **Additive-only meaning.** Recommendation: keys and themes are never removed or renamed; values may change by version;
   unknown keys are ignored by clients; a MAJOR package bump never removes a published JSON key; a breaking change
   means `/v2` and a new `schema`.
7. **Where the "API section of the CHANGELOG" is.** Recommendation: the server repository's CHANGELOG API section gets the
   entry for the route and each schema or version change; this repository records the data in the package
   `CHANGELOG.md` and the app CHANGELOG Unreleased. Please confirm which file the owner means.
8. **Close the version hole?** Recommendation: yes, the lock also records the JSON hash, so a generator rule change needs
   a version bump.
9. **Token scope of v1.** Recommendation: colours (the 28 shared plus `focus` and `accentEdge`, 30 in all, with the key names of section 3.2), fonts (family and stack),
   radii (`button`, `card`, `field`, `chip`) and the spacing scale; no motion, hero type, shadows or email skin.
10. **Cache policy.** Recommendation: `ETag` (strong, hash of the bytes) and `Cache-Control: private, max-age=300,
    must-revalidate`; the server owner can adjust.
11. **Version of the first release.** Recommendation: package `1.1.0` (a new output is a MINOR change by the package
    rule), JSON `schema: 1`, a tag `design-v1.1.0` with the release file, only with the owner's yes to ship.
12. **Order of work.** Recommendation: phases 1 and 2 first (no server needed, the release file already serves a client),
    then the server route with Security review.
