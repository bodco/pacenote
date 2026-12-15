# PB-209 QA report (independent)

Judged only by the task text and `git diff main...HEAD`.

## Round 2 re-check
1. Earlier blocker (key `home.nocal.meta` deleted but still used in `HomeWindow.swift` and `Volya/VolyaHome.swift`): fixed in
   commit 44d5c23a. The key is back in en.json and uk.json; `tools/tests/test_pb209_i18n_keys.py` (2 tests) passes now
   (2 passed). The same tests failed on the earlier branch state, so they guard the regression.
2. Settings > Calendars now shows the write-only text through `accessCause` (code read).
3. Non-blocking: with access granted and before the first `refresh()`, `calendars` is empty, so `emptyCause` is `.noAccount`
   for a moment. The startup refresh fills the list at once. Not testable here.
4. Non-blocking: iCloud (CalDAV) counts as an account, so a Mac with iCloud but without Google gets no `noAccount` cause;
   the "Reading N of M calendars (accounts)" line then names the accounts, which covers it (code read).
5. Added lines hold no long dash (checked on the diff by code point).

## Matrix
| Case | Result | How |
|---|---|---|
| macOS 14.4+ APIs (`.fullAccess`, `.writeOnly`, `requestFullAccessToEvents`) | OK | code read: macOS 14.0 APIs, within the 14.4 floor; the project already used `requestFullAccessToEvents` |
| Binary built on newer macOS | not checkable here | no API above 14.0 is added in the diff; the minos gate is PB-200 |
| Fresh install / update over old | OK | code read: no stored state added; the unused `keyOpen` state is removed |
| DMG / Downloads / translocation | not affected | the change does not touch paths or install |
| Permission not given (notAsked) | OK | CoreChecks `calendarEmptyPB209` pins the cause; Home keeps the generic text and "Connect calendar" by design |
| Permission denied / write-only | OK | classifier covered by CoreChecks; `connect()` tries a full-access upgrade for write-only, then opens Privacy |
| No network | not affected | EventKit is local; a Google account connected in Pacenote suppresses the Mac cause |
| No project | not affected | Home empty state only |
| Empty calendar (no accounts / all off / accounts fine) | OK | CoreChecks cover noAccount, allOff and nil; the "reading N of M" line was read in HomeWindow |
| Claude API key visible in setup | OK | code read: the DisclosureGroup is replaced by an always-visible block with the `onb.claude.keyChoose` sentence (EN and UK) |
| Volya build | OK | `home.nocal.meta` restored; the i18n key test covers `Volya/VolyaHome.swift` |
| i18n EN/UK parity of new keys | OK | `cal.empty.*` and `onb.claude.keyChoose` exist in both files; pytest key test passes |
| Docs EN/UK, CHANGELOG | OK | both docs and the Unreleased entry are in the diff |
| Swift build and CoreChecks | Swift: not verified (Mac off) | not run by QA; the gate runs them |

Verdict: PASS
