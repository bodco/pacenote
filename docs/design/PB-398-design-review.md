# PB-398 design review (after code)

Task: in the Delete call sheet, the buttons that delete (Delete call, and Delete everywhere in the second form) are red in every style, Light and Dark, with readable text. Cancel stays the default for Return.

## Screenshots
`private/team/shots/` has no PB-398 folder or PNG. Native screens render only in the pre-release pass (owner rule L37). NOTHING WAS VISUALLY VERIFIED: this is a review of the SwiftUI code (diff `main...HEAD`, commit d5528bac) against the spec and the owner's UI rules. A missing screenshot is not a blocker.

## Review of the diff
- AC 1 (red, readable): new `PNDangerButtonStyle` (`.pnDanger`) fills with `PN.C.danger`, which is theme-aware (dark red in Light, light red in Dark; tokens such as `#C4000F`, `#A81C12`, `#C40F18` in Light styles and `#FF6961`, `#FF9087` in Dark). Text is white in Light and the style's near-black `edge` in Dark, deliberately not `onSolid` (dark ink on the dark red of Roadbook Light). By the token values the pairs are above 4.5:1 (white on `#C4000F` is about 6.3:1; the code comment states 6.1:1 or more and 5.9:1 or more). Pressed state lowers the fill to 0.85 opacity and disabled to 0.45: acceptable, not verified by eye. OK.
- AC 2 (Cancel default): in the first form Cancel keeps `.keyboardShortcut(.defaultAction)`; the red button has no shortcut. OK.
- AC 3 (second form): Delete everywhere is `.pnDanger`. Return belongs to Export first (primary), Esc to Cancel (tertiary). Neither red button takes Return, so a stray Return never deletes. OK.
- Owner rules: buttons stay square-style (same `radiusButton`, height 32 and font as the primary button); no NSAlert; no new colours (the existing danger token, already used by Delete call in the Daybook menu); no new strings, so EN/UK text is unchanged; no names; no em dash. "No red for actions" is an older owner rule for ordinary actions; the card explicitly overrides it for the one action that destroys data, matching the red Delete call menu row. Noted for Bohdan, not a blocker.
- Tests: CoreChecks assertions are source-text checks (style per button, Cancel default, no extra `defaultAction`, danger fill and on-colour, no `borderedProminent`). They replace the old PB-6 "never red" check, as the card intends. They do not measure contrast or layout.
- CHANGELOG line is under Unreleased. User docs do not describe the button colour, so no EN/UK docs change is needed.

## Release pass: look at
Delete call sheet, first form and second form (Delete everywhere):
1. Roadbook Light, Roadbook Dark, Broadsheet Light, Broadsheet Dark (and the Volya styles if shipped): the red fill is clearly red, the label is readable, the text case follows the style (caps in Roadbook).
2. EN and UK: the longest labels (Delete everywhere, and its Ukrainian text) fit the button without clipping at the sheet's narrowest width.
3. Second form: Cancel (tertiary), red Delete everywhere and primary Export first side by side; the red button does not outshine Export first or crowd it.
4. Keyboard: Return in the first form triggers Cancel, Esc cancels, Tab reaches the red button with a visible focus ring; disabled red (no plan, not confirmable) reads as disabled, not as active.
5. Pressed state in Dark (the lighter red at 0.85 opacity keeps the label readable).

## Follow-ups (outside this card)
- `AskCenter.swift` has its own white-on-danger button (hard-coded white on `PN.C.danger`, which is light red in Dark: low contrast). Candidate to reuse `.pnDanger` in a separate task.

Verdict: PASS
