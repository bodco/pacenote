# PB-206 QA report: Move to Applications; survive the Screen Recording Quit & Reopen

Scope judged: task text and `git diff main...HEAD` only. Swift: not verified (Mac off); I did not run the Mac build. The developer's `AppLocationChecks.swift` was read, not run.

## Automated
- `tools/tests/test_pb206_move_apps_qa.py` (new): 4 pass (en/uk key and placeholder parity, no long dash in the new keys, every static `L("...")` key used by the new Swift exists in both catalogs, the original and the destination are never deleted and an old copy goes to the Trash) and 2 strict xfail that document findings F1 and F2. They fail on the branch today; when the findings are fixed the strict xfail turns into an error and the marker must be removed.
- CoreChecks `appLocationPB206` (path kinds, offer rules, copy check, marker, resume step, relauncher script, wiring): read; it covers the pure logic well. Not run.

## Acceptance criteria
1. Offer from DMG, Downloads, translocated; Sparkle: code read. `classify` handles `/AppTranslocation/`, read-only `/Volumes`, `~/Downloads`. The copy is made under a hidden temporary name, the quarantine is removed, identifier, build, executable size and codesign are checked, then it is renamed; the original is untouched. Sparkle uses the default host (the running bundle), so a moved copy updates itself. OK in code; GUI not run.
2. Warning, saved step, relaunch, self-relaunch: warning alert before the macOS prompt, a text on the step, a marker file plus a detached `sh` watcher, resume step from the marker, `open` without `-n`. OK in code; the real macOS Quit & Reopen is not testable here. See F1.
3. Cause of "app closed after components": there are no tester logs in the repo, so the cause is not confirmed from logs. Code evidence only: the calls step, which follows the install step, asks for Screen Recording, and that request can make macOS quit the app. Plausible, not confirmed.
4. Tests, i18n, docs EN/UK, CHANGELOG: present; i18n parity is tested.

## Edge-case matrix
| Case | Result |
|---|---|
| macOS from 14.4, binary built on a newer macOS | No API above 14.4 in the diff (`NSRunningApplication.activate()` is 14.0, `trashItem`, `OpenConfiguration`, `volumeIsReadOnlyKey`); code read. |
| Fresh install / update over an older version | Fresh from a DMG: offer. A Sparkle update runs in /Applications: kind `.applications`, no offer. An old copy in /Applications: question, Trash on replace. Code read. |
| DMG, Downloads, translocation | Covered by `classify` and CoreChecks. A writable DMG volume is `.other` (no offer), rare. Declining on a DMG or translocated copy asks on every launch (by design); a failed move does not stop that for these kinds, although the code comment says it does (true only for Downloads). Minor. |
| Permission not given or denied | The marker lives at most 5 minutes; the step is saved by the onboarding; leaving the step clears the marker. Code read. |
| No network | The move and the relaunch are local; not affected. |
| No project / empty calendar | Not affected (the permissions step does not depend on them). |
| Volya build | Move texts take the app name from `CFBundleName`; the onboarding texts `onboarding.permissions.screenRelaunch` and `.reopened` hard-code "Pacenote". Minor; not built here. |

## Findings
- **F1 (CHANGES)**: the relauncher cannot tell macOS's Quit & Reopen from the person's own Quit, and `applicationWillTerminate` does not disarm the marker. If the person quits the app (menu Quit, Cmd+Q) on the permissions or calls step within five minutes of arming, the watcher reopens it 4 seconds later. Test: `test_quit_disarms_the_relaunch_marker` (xfail).
- **F2 (CHANGES)**: `move.failed.body` contains `{app}`, but both call sites (`MoveToApplications.swift` lines 89 and 159) pass only `why`, so the failure alert shows a literal "{app}". Test: `test_placeholders_used_by_move_texts_are_passed` (xfail).
- Observations, not blocking: the Volya build shows "Pacenote" in two onboarding texts; a failed move from a DMG asks again on every launch.

Verdict: CHANGES
