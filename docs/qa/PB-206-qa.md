# PB-206 QA report: Move to Applications; survive the Screen Recording Quit & Reopen

Scope judged: task text and `git diff main...HEAD` only. Swift: not verified (Mac off); I did not run the Mac build. The developer's `AppLocationChecks.swift` was read, not run.

## Automated
- `tools/tests/test_pb206_move_apps_qa.py`: 9 pass (WSL, `wsltest.py tools -k pb206`): en/uk key and placeholder parity, no long dash in the new keys, every static `L("...")` key used by the new Swift exists in both catalogs, all placeholders of the move texts are passed (F2), the original and the destination are never deleted and an old copy goes to the Trash, Quit disarms the relaunch marker (F1), no NSAlert in the new UI, the Your calls step shows the relaunch caption, the onboarding texts take the app name. F1, F2 and the Volya text tests failed on the round-2 code and pass on this branch.
- CoreChecks `appLocationPB206` (path kinds, offer rules, copy check, marker, resume step, relauncher script, wiring): read; it covers the pure logic well. Not run.

## Acceptance criteria
1. Offer from DMG, Downloads, translocated; Sparkle: code read. `classify` handles `/AppTranslocation/`, read-only `/Volumes`, `~/Downloads`. The copy is made under a hidden temporary name, the quarantine is removed, identifier, build, executable size and codesign are checked, then it is renamed; the original is untouched. Sparkle uses the default host (the running bundle), so a moved copy updates itself. OK in code; GUI not run.
2. Warning, saved step, relaunch, self-relaunch: the caption on the permissions step and on Your calls before the button, a marker file plus a detached `sh` watcher, resume step from the marker, `open` without `-n`. OK in code; the real macOS Quit & Reopen is not testable here.
3. Cause of "app closed after components": there are no tester logs in the repo, so the cause is not confirmed from logs. Code evidence only: the calls step, which follows the install step, asks for Screen Recording, and that request can make macOS quit the app. Plausible, not confirmed.
4. Tests, i18n, docs EN/UK, CHANGELOG: present; i18n parity is tested.

## Edge-case matrix
| Case | Result |
|---|---|
| macOS from 14.4, binary built on a newer macOS | No API above 14.4 in the diff (`NSRunningApplication.activate()` is 14.0, `trashItem`, `OpenConfiguration`, `volumeIsReadOnlyKey`); code read. |
| Fresh install / update over an older version | Fresh from a DMG: offer. A Sparkle update runs in /Applications: kind `.applications`, no offer. An old copy in /Applications: question, Trash on replace. Code read. |
| DMG, Downloads, translocation | Covered by `classify` and CoreChecks. A writable DMG volume is `.other` (no offer), rare. Declining on a DMG or translocated copy asks on every launch (by design). |
| Permission not given or denied | The marker lives at most 5 minutes; the step is saved by the onboarding; leaving the step or a grant clears the marker. Code read. |
| No network | The move and the relaunch are local; not affected. |
| No project / empty calendar | Not affected. |
| Volya build | Move texts and onboarding relaunch texts take the app name (`{app}`); test passes. Not built here. |

## Findings (round 3 re-check)
- F1 fixed: the app menu Quit and the menu bar panel Quit disarm the marker before terminating. Not blocking: Quit from the Dock or a system shutdown still leaves the marker, so the watcher may reopen the app within 5 minutes; this cannot be told apart from macOS's own Quit & Reopen.
- F2 fixed: `{app}` is passed to the failure text.
- Observation: a failed move from a DMG asks again on every launch (by design for DMG and translocated).

Verdict: PASS
