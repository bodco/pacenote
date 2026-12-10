# PB-206 design review (after code, round 2)

Branch `team/PB-206-move-apps-relaunch`. The gate had no screenshots for this task (no PB-206 folder under `shots/`), so this is a code, i18n and rules review. Native screens render only in the pre-release pass (L37).

## Verdict: PASS

### Round 1 blockers, now closed
1. **NSAlert removed.** `MoveToApplications` asks every question through `MovePrompt`, a small SwiftUI window (`.pnPrimary` / `.pnTertiary`, square buttons, no close button, every prompt has its own way out). No `NSAlert` call is left in `MoveToApplications.swift` or `ScreenGrantFlow.swift` (only comments say so).
2. **Screen Recording alert dropped.** The warning is the caption `onboarding.permissions.screenRelaunch` above the button on the permissions step and on the Your calls step (same text, `PN.C.text2`, wraps with `fixedSize`).
3. **"Already in Applications" order:** Open it (primary), Replace it, Cancel; none red (the old copy goes to the Trash). The running case hides Replace.
4. **Failure text is localized:** the raw system error goes to `app.log` only; the person sees `move.failed.verify` or `move.failed.generic`.

### Rules check
- Square buttons: yes (Pacenote button styles). No red for actions: the only color used is `PN.C.turn` for the "reopened" line, not an action color. No em dash and no names in EN/UK texts or the diff. EN and UK mirror each other.
- `ProgressPanel` is a plain titled `NSWindow` with a spinner and a label, no buttons, so no NSAlert or button-style violation. It uses system fonts, not the Pacenote fonts, so look at it in the release pass.

### Not blocking
- `ProgressPanel` is AppKit-built (system label), unlike the SwiftUI prompts; consider a SwiftUI view later for font and dark-theme consistency.
- `move.where.*` are inserted into a sentence: in UK the case of "образ диска" / "папка «Завантаження»" after "з такого місця:" reads as a label with a colon, which is fine.

## Release pass: look at
- Move offer from a mounted disk image, Downloads and a translocated path: text with each `{where}`, square buttons, primary first, light and dark, EN and UK.
- "Already in Applications" (not running, running) with the long UK text: no clipped buttons in the 420 pt window.
- Progress panel (light and dark, fonts) and the failure message.
- Permissions step with Screen Recording not granted: the caption above the button wraps in a narrow window; after the relaunch the "Pacenote reopened" line shows on the same step.
- Your calls step: the "Allow screen recording" button has the same caption under it.
