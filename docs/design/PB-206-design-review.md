# PB-206 design review (after code)

Branch `team/PB-206-move-apps-relaunch`. The gate had no screenshots for this task (no folder under `shots/`), so this is a code, i18n and rules review. Native screens render only in the pre-release pass (L37).

## Verdict: CHANGES

### Blocking
1. **NSAlert is used in new UI (owner rule: no NSAlert).**
   - `MoveToApplications.swift`: the offer ("Move to Applications?"), the "already in Applications" question, the failure message (twice).
   - `ScreenGrantFlow.request()`: the "macOS may restart Pacenote" warning.
   - Replace with Pacenote's own in-window UI (a SwiftUI sheet or card with `.pnPrimary` / `.pnTertiary` buttons, as other steps do). Native `NSAlert` buttons are rounded and system-styled, which breaks the square-button rule.
   - The Screen Recording alert is also redundant: the permissions step already shows `onboarding.permissions.screenRelaunch` above the button, and the comment in `PermissionsStep.open` says "no second alert". Drop the alert in `request()` and arm directly (the Your calls step needs the same caption next to its button).
2. **The "already in Applications" choice is a three-button alert with Cancel last.** In the custom sheet order it: Open it (primary), Replace it, Cancel; none red (the old copy goes to the Trash, it is not destructive).

### Not blocking
- EN and UK texts are plain, mirror each other, have no long dash and no names. `move.failed.body` starts with `{why}`, which can be a raw English system error in the UK UI; prefer a localized generic line plus the log.
- `onboarding.permissions.reopened` uses `PN.C.turn` (not red, not an action color): fine.
- `ProgressPanel` is a plain titled window with a spinner and no buttons: no violation. Check it in the dark theme.
- Docs EN/UK and CHANGELOG describe the behavior.

## Release pass: look at
- Move offer from a mounted disk image, Downloads and a translocated path: text with each `{where}`, square buttons, light and dark, EN and UK, narrow window.
- "Already in Applications" (not running, running) with long UK text: no clipped buttons.
- Progress panel and the failure message.
- Permissions step with Screen Recording not granted: the caption above the button wraps in a narrow window; after the relaunch the "Pacenote reopened" line shows on the same step.
- Your calls step: the "Allow screen recording" button has the same caption.
