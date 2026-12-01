# PB-158 design review (after code)

## Screenshots

Not judged. `~/code/Bodco/Pacenote/private/team/shots/` has no PNG I can reach from this session. Glob returns nothing under it, and `Read` on the folder only says it is a directory. I have not seen the gate screenshots or diffs, so every visual state below is unverified.

## Review from the spec and the SwiftUI source (HEAD 9375332)

| Owner rule | Result |
|---|---|
| Square buttons | No `cornerRadius`, `Capsule` or custom button style in `EvidenceSettingsView.swift`. Standard buttons only. Not confirmed visually. |
| No NSAlert | Fixed. No `.confirmationDialog`, `.alert` or NSAlert remains. Delete confirmations are now inline (`confirmRow`, lines 101 and 147): the question, a plain button and Cancel. |
| No red for actions | Fixed. No `.destructive` role and no `.red` in the file. Not confirmed visually. |
| US example names | Northpoint and Globex in the checks. Fine. |
| EN/UK | The spec copy table has both languages. A CoreChecks check bans "index" in `mem.*` strings. |

The previous round's blockers 2 and 3 are closed in code. Blocker 1 (no screenshots) is still open.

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
1. I could not open the gate screenshots, so the visual states (long text, narrow window, dark mode, empty list, inline confirm row) are unchecked. Re-run this review with the newest gate folder readable. If it shows no problems, the verdict becomes PASS.
