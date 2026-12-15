# PB-205 design review (after code)

Task: first onboarding screen checks this Mac (macOS 14.4+, Apple Silicon, audio helper probe); a failed check says what is wrong and what to do; Help > Copy diagnostics (also in the menu bar panel).

## Screenshots
`private/team/shots/` has no PNG for PB-205. NOTHING WAS VISUALLY VERIFIED. Native screens render only in the pre-release pass (L37), so this is a code-level review of the SwiftUI against the owner rules and the i18n texts. A missing screenshot is not a blocker.

## Review of the code
- `SystemCheckView` (under the welcome audio caption in `Onboarding.swift`): one quiet caption line per check, icon `checkmark.circle` in `text3` when passed, `exclamationmark.triangle` in `PN.C.onMe` (the existing "not ready" warning colour, same as CallReadyBanner and CallPage) with full-strength text when failed. No red, no new colours. OK.
- It warns and never blocks Continue; the probe runs off the main thread with a "Checking this Mac..." placeholder. OK.
- Copy diagnostics is a `.pnTertiary` button (the existing square style), shown only when a check failed. Not a destructive or red action. OK.
- No NSAlert: confirmation after copying is `NoticeCenter` (`diag.copied`). OK.
- Menu entries (Help menu and menu bar panel) reuse `diag.copy`, next to the existing Export diagnostics. OK.
- Long text: the lines use `fixedSize(horizontal: false, vertical: true)` and `maxWidth: 520`, so the long `sys.helper.*` messages wrap instead of truncating. OK by reading.
- Copy (EN and UK): same key set in both files, same meaning, no em dash, no US-unfriendly names. Each failure states the cause and the next step; "Running Setup again will not help" stops the old wrong advice (the removed `eng.helperBlocked`). Messages refer to "Help > Copy diagnostics" / "Довідка > Скопіювати діагностику": that path exists in the Help menu. The UK menu path wording must match the real UK menu name of Help (`Довідка`); check once in the release pass.
- Docs EN and UK, CHANGELOG, parity row are updated.

## Non-blocking notes
1. Passed lines are shown on every onboarding start, even when all is well: three grey lines add a little noise to the welcome screen. Acceptable (quiet, text3); if it looks busy in the shot, collapse to one line "This Mac is supported".
2. The failed icon and text for the helper message are long (3 to 4 lines at 520 px); check the welcome screen does not push the CTA below the fold in the smallest onboarding window.

3. The placeholder is one line and the result is two or three lines (more when failed), so the content below grows a little when the probe finishes. The probe is short, so it is acceptable; in the release pass check it does not look like a jump. Not a blocker.
4. The ">" in "Help > Copy diagnostics" is the plain path style already used elsewhere in the app texts. OK.

## Release pass: look at
Onboarding welcome screen, light and dark, EN and UK:
- all checks passed (shot demo state): three quiet grey lines, no button, layout grows only slightly when the probe finishes (see note 3);
- a failed state (old macOS, Intel, helper `newer`, `signature`): amber warning icon (not red), text wraps fully, Copy diagnostics button is square and aligned left, Continue still enabled and visible without scrolling;
- the "Checking this Mac..." placeholder;
- Help menu and the menu bar panel entry "Copy diagnostics", and the notice after clicking it;
- Broadsheet/Volya styles: the warning colour reads as warning, not as an error.

Any new baseline diff on the onboarding welcome screen is expected; if it matches the list above it is an approve-baseline proposal for Bohdan (Questions for client). Any other diff becomes a Bug task.

## Round 2 re-check (after fix round 2)
- Still no PNG for PB-205 in `private/team/shots/`; nothing visually verified, not a blocker (L37).
- UI code unchanged since the first review: `SystemCheckView` uses the amber "not ready" colour, `.pnTertiary` button, no NSAlert (`NoticeCenter` posts `diag.copied`), no red.
- The UK menu name is confirmed: `menu.help` = "Довідка", so the path "Довідка > Скопіювати діагностику" in the texts is correct (the open item in the first review is closed).
- EN and UK keys `diag.copy`, `diag.copied`, `sys.*` exist in both files; no em dash; no personal names.
- The PB-209 removals visible in `git diff main` are only because `main` moved ahead; `git diff main...HEAD` has no PB-209 files. Not part of this change.

Verdict: PASS
