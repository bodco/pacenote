# PB-6: design review after code (Delete call everywhere)

Role: Design, step "after code". Branch `team/PB-6-t10b-strings-docs`, HEAD `d4308d45` (fix round 7).

## Evidence

- Gate screenshots: none. `private/team/shots/` has no PB-6 folder and no PNG for the delete-call scenes. The gate cannot
  render native screens on Windows (RC 9). Under owner rule L37 native screens render only in the pre-release pass on the
  owner's screen, so a missing screenshot is not a blocker. This review is made from the SwiftUI code, the i18n keys and
  the owner UI rules. Nothing was run or launched (L33, L38).
- Read: `app/Sources/LiveTips/CallDeleteSheetView.swift`.

## Owner UI rules, checked in code

| Rule | Result |
|---|---|
| No NSAlert | OK: in-window sheet only. |
| Square buttons | OK: confirm, Retry and Done use `.pnPrimary` (lines 96, 231, 233); no `.borderedProminent`. |
| No red for actions | OK: confirm has no `.destructive` role and no danger tint. Danger color stays only on the status word of a failed row (lines 246, 276). That is a status, not an action. |
| US example names only | OK in the delete-call scenes (Mike, Emily, `example.com`). |
| No em dash | OK in the Delete call UI file (searched). |

## Round 7 delta

Spec 4.2 now says the Delete button is the square Pacenote primary style, not red, title in the subtitle: matches the
code and closes B1/B2 in the spec. PRIVACY EN/UK say the server copy is ticked by default and Notion and HubSpot only
when ticked: matches the sheet. No em dash in the changed files. No Swift UI change in this round.

## Previous blockers

- B1 (red confirm button): fixed in `76fdb9c2`.
- B2 (non-square style): fixed in `76fdb9c2`.
- B3 (no rendered evidence): downgraded. Not a blocker under L37; moved to the release pass below. The scenes
  (`defaults`, `unreachable`, `extras`, `result`, long title, refusal message, all-done result, Ukrainian dark) exist and a
  pytest pins the scene list.

## Not blocking

- Cancel carries the default action on the confirm sheet: safe choice, keep.
- On the result view Retry and Done both use `.keyboardShortcut(.defaultAction)`; fine while only one is visible at a time.

## Release pass: look at

The release screenshots must show, in light and dark, EN and UK (UK is longer):

1. Confirm sheet: the confirm button is square and neutral (not red); Cancel is the default; long project and call titles
   wrap or truncate without pushing buttons out.
2. Unreachable and refusal states: message readable, no red on any button.
3. Extras (optional items) list at narrow window width: no clipping.
4. Result view: failed row shows the danger color on the status word only; Retry and Done are square; the all-done state
   shows only Done; the empty and failed states are legible.
5. Ukrainian dark: no truncated button labels.
6. Baselines: if the render matches this list, Design proposes the baseline approve to Bohdan in Questions for client.

Verdict: PASS
