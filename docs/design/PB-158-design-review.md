# PB-158 design review (after code)

## Screenshots

Not judged. `~/code/Bodco/Pacenote/private/team/shots/` is not readable from this worktree session. Listing is blocked, and Glob finds no PNG for PB-158 under it or in the worktree. I have not seen the gate screenshots or diffs, so the visual states below are unverified.

## Review from the spec and the SwiftUI source

Compared `docs/design/PB-158-project-memory-settings.md` with `EvidenceSettingsView.swift` and the i18n strings.

| Owner rule | Result |
|---|---|
| Square buttons | No custom shapes or button styles in the diff (no `cornerRadius`, `Capsule` or `RoundedRectangle`). Standard buttons are used. Not confirmed visually. |
| No NSAlert | No NSAlert in the code. Delete confirmations use SwiftUI `.confirmationDialog` (lines 71 and 74), which macOS can draw as an alert-style sheet. Check this in the screenshot. |
| No red for actions | `Button(..., role: .destructive)` is used for "Delete memory" (line 72) and "Delete them" (line 75). It is used inside a menu and a confirmation dialog. On macOS this can draw red text. Check this in the screenshot. |
| US example names | Checks use Northpoint and Globex. Both are fine. |
| EN/UK | The spec copy table has both languages. A CoreChecks check bans "index" in `mem.*` strings. |

## Layout against the mockup

- The spec drops the three ceiling fields, Topic summaries, the cost-range consent line and "Index now". This is simpler and fits the owner's 30.11 request.
- The collapsed Projects and Advanced groups keep the block short.
- States not verified without screenshots:
  - an empty list (0 projects)
  - a long project name or long UK strings (for example `mem.err.read`) in a narrow window
  - dark mode
  - the orphans line

## Verdict

Verdict: CHANGES

Blocking:
1. The gate screenshots could not be read, so I could not check the visual states (long text, narrow window, dark mode, empty list). Re-run the review with `shots/` accessible.
2. In the screenshots, check that `.destructive` does not show as red text on "Delete memory" or "Delete them". If it does, use a neutral role.
3. In the screenshots, check that `.confirmationDialog` does not look like an NSAlert. If it does, use an inline confirm.
