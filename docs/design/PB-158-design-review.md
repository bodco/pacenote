# PB-158 design review (after code)

## Screenshots

Re-checked at HEAD 83b84ae (2026-12-03): the shots directory contains no PNG at all (not even the release gate folder), so there is still no PB-158 gate output to judge.

Re-checked once more at HEAD 6567f41 (2026-12-03): same result, only `gate-release-0282-shots/` (tips window PNGs), no PB-158 folder.

Re-checked at HEAD f360ea5 (2026-12-03): shots directory unchanged, still only `gate-release-0282-shots/`. Earlier check at 5f397ab (fix round 3 added the Settings > Project memory shot set to the gate code). The gate has not yet run it: no PB-158 folder exists in the shots directory, so there is still nothing to judge.

Not judged. The only gate folder under `~/code/Bodco/Pacenote/private/team/shots/` is `gate-release-0282-shots/` (a release gate, tips window only: live, ready, empty, compact, speakers). It has no Settings > Project memory screen and no PB-158 gate folder. Those PNGs say nothing about this change, so every visual state of the settings block is unverified.

## Review from the spec and the SwiftUI source (HEAD 4d3795b, re-checked after fix round 2)

| Owner rule | Result |
|---|---|
| Square buttons | No `cornerRadius`, `Capsule` or custom button style in `EvidenceSettingsView.swift`. Standard buttons only. Not confirmed visually. |
| No NSAlert | Fixed. No `.confirmationDialog`, `.alert` or NSAlert remains. Delete confirmations are now inline (`confirmRow`, lines 101 and 147): the question, a plain button and Cancel. |
| No red for actions | Fixed. No `.destructive` role and no `.red` in the file. Not confirmed visually. |
| US example names | Northpoint and Globex in the checks. Fine. |
| EN/UK | The spec copy table has both languages. A CoreChecks check bans "index" in `mem.*` strings. |

The previous round's blockers 2 and 3 are closed in code. Blocker 1 (no screenshots) is still open.

Fix round 2 added two caption lines to `EvidenceSettingsView.swift`, both in the existing "needs attention" colour `PN.C.onMe` (not red, no button): `mem.engineMissing` (only while the engine program is missing) and `mem.storeLarge` (a store above the size limit). Both wrap with `fixedSize`. No owner rule is broken. Their long-text and UK wrapping are unchecked.

## Layout against the mockup

- The spec drops the three ceiling fields, Topic summaries, the cost-range consent line and "Index now". This is simpler and matches the owner's 30.11 request.
- The collapsed Projects and Advanced groups keep the block short.
- The "where documents go" line is now visible (latest commit). Its wording and wrap are unchecked.
- Not verified without screenshots:
  - an empty list (0 projects)
  - a long project name or long UK strings (for example `mem.err.read`) in a narrow window
  - dark mode
  - the orphans line
  - the inline confirm row at narrow width (question text plus two buttons)

## Verdict

Verdict: CHANGES

Blocking:
1. The gate has produced no screenshot of Settings > Project memory for PB-158. The shot set now exists in code (fix round 3); run the gate so it writes the PNGs (EN and UK, light and dark, narrow, 0 projects, a long project name, the inline delete confirm, the engine-missing line, the large-store line), then re-run this review. If it shows no problems, the verdict becomes PASS. Code-level checks of the owner rules are clean, so this is the only blocker.
