# PB-209 QA report (independent)

Judged only by the task text and `git diff main...HEAD`.

## Finding (blocker)
1. `app/Resources/i18n/{en,uk}.json`: the diff deletes the key `home.nocal.meta` ("no calendar connected"), but it is still used at
   `app/Sources/LiveTips/HomeWindow.swift:1001` (noCalendar hero meta line) and `app/Sources/LiveTips/Volya/VolyaHome.swift:332`
   (Volya build). Result: the no-calendar Home, the first screen a tester sees when no calendar is connected, shows the raw key
   instead of text, in both the normal and the Volya build.
   Test: `tools/tests/test_pb209_i18n_keys.py` (2 tests). Both fail on this branch; the key exists on main, so they pass on base.
   Fix needed: restore the key in en.json and uk.json (or change both call sites).

## Matrix
| Case | Result | How |
|---|---|---|
| macOS 14.4+ APIs (`.fullAccess`, `.writeOnly`, `requestFullAccessToEvents`) | OK | code read: all are macOS 14.0 APIs, within the 14.4 floor; the project already used `requestFullAccessToEvents` |
| Binary built on newer macOS | not checkable here | no API above 14.0 is added in the diff; the minos gate is PB-200 |
| Fresh install / update over old | OK | code read: no stored state added; the unused `keyOpen` state is removed |
| DMG / Downloads / translocation | not affected | the change does not touch paths or install |
| Permission not given (notAsked) | OK | CoreChecks `calendarEmptyPB209` pins the cause; Home keeps the generic text and "Connect calendar" by design |
| Permission denied / write-only | OK | pure classifier covered by CoreChecks; `connect()` tries a full-access upgrade for write-only, then opens Privacy |
| No network | not affected | EventKit is local; a Google account connected in Pacenote suppresses the Mac cause |
| No project | not affected | Home empty state only |
| Empty calendar (no accounts / all off / accounts fine) | OK | CoreChecks cover noAccount, allOff and nil; the "reading N of M" line was read in HomeWindow |
| Claude API key visible in setup | OK | code read: the DisclosureGroup is replaced by an always-visible block with the `onb.claude.keyChoose` sentence (EN and UK) |
| Volya build | FAIL | see the finding: `VolyaHome.swift` uses the removed key |
| i18n EN/UK parity of new keys | OK | the new `cal.empty.*` keys and `onb.claude.keyChoose` exist in both files (diff read) |
| Swift build and CoreChecks | Swift: not verified (Mac off) | not run by QA; the gate runs them |

Verdict: CHANGES
