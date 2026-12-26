# PB-397 design review: Broadsheet tracking of big numbers and words

Reviewed: branch `team/PB-397-broadsheet-tracking` against main. Step 1 of 7 of the design review of 23.12.
No gate screenshots exist for this task (`private/team/shots/` has no folder for it), so this is a code review
against the spec and the owner rules. Screenshots are NOT VERIFIED.

## What the change does
- `HomeLayout.swift` `numTrack`: Broadsheet -0.075 em to -0.02 em (same as Classic and Daybook).
- `StatsScreen.swift` `numTrack`: Broadsheet -0.06 em to -0.02 em.
- Other styles unchanged (tests pin Classic and Daybook at -0.02, the rest at 0). Criterion 3 holds by the code.
- CHANGELOG line present. No user text changed, so no docs EN/UK and no i18n change are needed.

## Findings
1. **Blocking: the big words in the preparation are not covered.** `numTrack` serves the numbers and the Home hero
   words (`HomeWindow.swift:964, 1012, 1071`, `MeetingSheetPrep.swift:616`). The preparation title and the other
   display headings use `dTrack`, and Broadsheet sets `dTrack: -0.04` in both light and dark
   (`Packages/PacenoteDesign/.../PNTheme+Tokens.swift:73, 98`). Examples: `MeetingSheetPrep.swift:170` (title, 34 pt,
   heavy), `PrepFlat.swift:54` and `CallSetup.swift:102` (34 pt, black), `HomeWindow.swift:598` heroTitle (44 pt, up to
   black), `HomeWindow.swift:812` (the `pre` word next to the number, now -0.04 beside a -0.02 number), `StatsScreen.swift:213`
   and `Tracker.swift:213` (40 pt). The card says "big numbers and words ... in the preparation"; these words stay at
   -0.04 in the same Black/Heavy Inter Tight face that was touching at -0.075. Either the picture proves -0.04 is
   clean at the sizes above, or `dTrack` for Broadsheet moves to -0.02 too (a token change, other styles untouched).
   The Home row also now mixes -0.04 (`pre`) and -0.02 (number) in one line, which looks uneven.
2. **Tests only read the Swift source text.** They pin the numbers but cannot show that letters do not touch. They
   do not cover `dTrack`. Add a test for the `dTrack` decision once it is made.
3. Ukrainian: Cyrillic words in Inter Tight Black are wider-set than Latin; the Ukrainian check must be in the pictures
   (hero words "Чисто до", titles with long words), not only English.

## Rules check (code only)
Square buttons, no NSAlert, no red for actions, US example names: not touched by this change.
Light and Dark: the token change applies to both themes equally. Contrast and keyboard: unaffected.

## Release pass: look at
Broadsheet, Light and Dark, EN and UK, largest and smallest size used:
- Home hero: big number plus unit ("12 min"), the `pre` word beside it, the empty state ("All clear until"),
  the welcome line, "See the day" title. Largest size is `bigNum` 96, smallest after `numSize` capping.
- Preparation: the sheet title (34 pt), the readiness percent (`bigNum`), the total time figure.
- Statistics: KPI numbers (up to 80 pt) and the 40 pt heading.
- Tracker heading, call page title, call setup title (all `dTrack`).
- Check pairs "rn", "m", "ri", "11", "00", "%", Ukrainian "ш", "щ", "и", "п" touching at Black weight.
- Classic, Daybook, Roadbook, Volya: unchanged versus main (side by side).

## Update after commit 28c1e3cf (round 2)
- Finding 1 is fixed: Broadsheet `dTrack` is -0.02 em in Light and Dark (theme source `_themes.js`, `PNTheme+Tokens.swift`,
  `tokens.css`, web theme, PacenoteDesign 1.3.2 with CHANGELOG and `themes.lock`). Numbers and words now share one
  value, so the Home row no longer mixes -0.04 and -0.02. Roadbook and Volya stay 0, Classic and Daybook stay -0.02.
- Finding 2 is fixed: tests now pin the source, the generated Swift and CSS tokens, and the other styles.
- Finding 3 (Ukrainian) stays a picture check: see Release pass.
- The tips window (web) follows the same token, as the CHANGELOG line says. Loosening only, so the risk is a hair of
  extra width on 96 pt numbers; check the narrowest window in the release pass.
- Rules: no buttons, alerts, colors or example names touched; Light/Dark, contrast and keyboard unaffected.

## Verdict
Criteria 1 and 3 are met by the code. Criterion 2 is NOT VERIFIED (no picture exists; native screens render only in the
release pass). It is listed under Release pass above and is not a blocker.

Verdict: PASS
