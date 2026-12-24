# PB-354 design review (after code)

Scope: load mode (Automatic / Full / Light) and "Transcript is N s behind". Surfaces: Mac Settings > Components > Load mode,
Mac menu bar panel, tips window status line, Windows Settings > Load mode card.

## Screenshots
The last gate has no screenshots for PB-354 (native screens render only in the pre-release pass, rule L37). Review is of the
code, the i18n texts (EN/UK) and the owner UI rules.

## Findings
- Buttons: Mac uses a segmented Picker, Windows a `<select>`; no new buttons, no alerts, no NSAlert. OK.
- Colour: no red anywhere. The menu bar line uses `PN.C.onMe` (not red), the tips line uses the existing `warn` level
  (as the old asrBehind did), the Light note is `info`. OK.
- Pattern: `LoadModeSection` copies `SpeechModelSection` (DaySetHead note + DaySetFoot). Consistent. Disabled during a call,
  and the footer says a call keeps its mode. OK.
- Texts: EN and UK mirror each other; the wording "Transcript is N s behind" is the same in the tips window, the menu bar and
  the changelog. No em dash, no personal names. OK.
- Windows card is hidden when `pn_power` is unavailable: no empty card. The Windows hint correctly says the speech model
  stays (owner rule W3).
- Long text / narrow window: the Mac menu line is `lineLimit(1)`. The tips status line is one line and the UK "Light mode
  is on: ..." strings are about 60 characters: check truncation in the narrow tips window.
- Nit (not blocking): the Mac footer and the hint popover repeat the same long paragraph, as the Speech model block already
  does. "line embedding" ("ембедингу") is jargon for a user; consider "meaning search of lines" as in the docs.
- Nit: the Light note is the lowest-priority status line, so any warning hides it during its 30 s. Acceptable.

## Release pass: look at
1. Mac Settings > Components: Load mode segmented control in light and dark, Roadbook and Broadsheet, EN and UK; the
   disabled look during a call; the footer wraps without clipping.
2. Mac menu bar panel during a call more than 10 s behind: the line "Transcript is N s behind" does not collide with the
   warning line or the buttons.
3. Tips window at narrow width: "Light mode is on: battery under 20%" and "Transcript is N s behind", EN and UK, not cut off.
4. Windows Settings > Load mode card: spacing of the select, hint wrapping, light and dark.

Verdict: PASS
