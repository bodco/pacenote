# PB-207 QA report: Components and permissions in plain words

Scope judged: task text, acceptance criteria and `git diff main...HEAD` only.

## Automated
- `tools/tests/test_pb207_setup_words_qa.py` (new, 6 tests, pass): en/uk key and placeholder parity, no long dash in the new keys, the install step texts name no Python/MLX/bge (only `cl.tech.*` under Details may), status and pane texts exist, every static `L("...")` key used by PermissionsStep/ComponentsChecklist/Setup exists, Onboarding delegates permissions to `PermissionsStep` and no longer hard-codes a pane.
- Swift through the gate (mac_build, swift + core): swift RC 0, core RC 0, "core checks: 32591 passed, 0 failed" (includes the developer's `SetupWordsChecks`: EtaHold never grows, states, panes, texts).
- Bug-style check "ETA no longer grows": the developer's CoreCheck feeds a stalled fraction and asserts the raw estimate grows (old behaviour) while the shown value never does. I did not re-run it against base (the base has no `EtaHold`; the old `etaSeconds` is the raw formula, which that check shows grows).

## Acceptance criteria
1. Human names, size, 5-10 min, technical detail under Details: code read (`ComponentsChecklist.swift`, `cl.req.*`, `cl.req.head2`, `cl.tech.*`), text test above. OK.
2. ETA never grows: code read (`SetupModel.etaSeconds` returns the held value, reset when `runStarted` changes, fed on progress events and step end) plus CoreCheck. OK. Note: with no progress lines (a step without a percentage) the shown time stands still instead of counting down; acceptable, not a blocker.
3. Live status per permission and exact pane: code read of `PermissionsStep.swift` (refresh on appear, on app activation, 2 s timer for calendars), pane URLs per permission. OK in code; GUI not verified here.
4. i18n EN/UK, docs, CHANGELOG, CoreChecks: parity test, CHANGELOG and docs EN/UK diff present. OK.

## Edge-case matrix
| Case | Result |
|---|---|
| macOS from 14.4 | No new API above 14.4 in the diff (AppKit, AVFoundation, NSWorkspace, existing services); code read. Pane anchors `Privacy_AudioCapture` / `Privacy_ScreenCapture` are not verifiable on a 14.4 machine here; the pane label text says "Screen & System Audio Recording", which is the macOS 15 name (14.x shows "Screen Recording"). Not checkable here (no Mac 14.4 GUI). Low risk, worth a look on the 14.4 tester Mac. |
| Binary built on newer macOS | Not affected by this change (texts and SwiftUI views; PB-200 owns minos). |
| Fresh install / update over old | Install step reads sizes from the table when nothing is measured (`requiredTotal`); resume text `setup.interrupted` now uses group names, de-duplicated; code read. |
| DMG / Downloads / translocation | Not affected (no path logic changed). |
| Permission not given or denied | Mic: notDetermined -> ask, denied/restricted -> Open in System Settings. Calendars: unknown -> ask, denied -> Settings. System audio: `nil` -> not asked, false -> denied. Screen: macOS cannot tell not asked from off, so it shows "Not allowed yet" with both buttons; code read. OK. |
| Permission granted in System Settings | Refresh on `didBecomeActive`; calendar also polled every 2 s. System audio and screen are refreshed only on appear and activation (no timer), which is enough because the user returns from Settings; code read. |
| No network | Install failures are shown per plain-named group (one row per group, first failed step as cause); `setup.blocked` uses the group name. Failed-step `detail` text from the scripts may still contain technical words; not changed by this task. Not run end to end. |
| No project / empty calendar | Permissions step does not depend on a project; calendars row works with zero calendars (state is access only). Code read. |
| Volya build | Same views and i18n catalogs; no variant branch in the diff. No Volya-specific key overrides found. Not built here. |

## Findings
None blocking. Observations: (a) pane label for macOS 14.x wording, (b) ETA stands still on steps without progress lines, (c) `setup.python.install` / `setup.python.how` still name Python but are not shown by the changed install step (no usage found in the sources outside the catalogs).

Verdict: PASS
