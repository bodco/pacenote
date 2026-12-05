# PB-6: design review after code (Delete call everywhere)

Role: Design, step "after code". Branch `team/PB-6-t10b-strings-docs`, HEAD `680873fa` (fix round 3: shot scenes for B3).

## Evidence

- Gate screenshots: still not available. `private/team/shots/` has no PB-6 folder and no `*delete*` PNG anywhere under
  `private/team/` (glob found nothing). No PNG was read, so nothing below is judged from a render.
- Read instead: `app/Sources/LiveTips/CallDeleteSheetView.swift`. Nothing was run or launched (L33, L38).

## Owner UI rules, checked in code

| Rule | Result |
|---|---|
| No NSAlert | OK: in-window sheet only. |
| US example names only | OK in the delete-call scenes (Mike, Emily, `example.com`). |
| No em dash | OK in the Delete call UI files. |
| Square buttons | OK in code: confirm, Retry and Done use `.pnPrimary` (line 96, 231, 233); no `.borderedProminent`. |
| No red for actions | OK: confirm has no `.destructive` role and no danger tint. Danger color remains only on the status word of a failed row (lines 246, 276). That is a status, not an action, so it is allowed. |

## Previous blockers

- B1 (red confirm button): fixed in `76fdb9c2`.
- B2 (non-square style): fixed in `76fdb9c2`.
- B3 (no rendered evidence): still open.

## Blocking list

1. **B3: no rendered evidence.** The delete-call scenes (`defaults`, `unreachable`, `extras`, `result`) have not
   produced gate PNGs. Needed: light and dark, EN and UK (UK is longer), long project and call titles, narrow width,
   and the failed and empty states of the result view. Until the gate renders them and Design reads them, baselines
   cannot be approved and the visual check of the square button cannot be confirmed.

Round 3 added the scenes (long title, refusal message, all-done result, Ukrainian dark) and a pytest pinning the scene
list. That is the right input, but a re-check of `private/team/shots/` found no PNGs, so B3 stays open.

## Not blocking

- Cancel carries the default action on the confirm sheet: safe choice, keep.
- On the result view Retry and Done both use `.keyboardShortcut(.defaultAction)`; fine while only one is visible at a time.

Re-check at HEAD `be971380` (2026-12-05): `private/team/shots/` still holds no PNG and no `*delete*` file exists under
`private/team/`. B3 is unchanged.

Re-check at HEAD `314bd0e9` (2026-12-05): same result, no PNG under `private/team/shots/`, no `*delete*` file under
`private/team/`. B3 is unchanged.

## Next

Run the gate so the delete-call scenes render. Design then reads them and proposes the baseline approve to Bohdan
in Questions for client.

Verdict: CHANGES
