# PB-216 QA: a helper that hangs at start is reported, not taken as working

Reviewed from the task text and `git diff team/int-1012b...HEAD` only.

## Checks run
- `mac_build.py app . --steps swift,core`: RC 0, "core checks: 32725 passed, 0 failed" (includes the developer's `helperProbePB216` and my `helperProbeQAPB216` in `app/Sources/CoreChecks/HelperProbeQAChecks.swift`).
- en.json and uk.json parse; the new key `eng.helperWaitingApproval` exists in both; no U+2014 on added lines.
- `audiocap --help` exits 0 (`app/Helpers/audiocap.swift` lines 558-560), so requiring exit 0 as "healthy" does not reject a good helper. Unknown arguments exit 64.

## Acceptance criteria
1. Still running at the deadline is a failure: code read (`CallEngine.ensureAudioHelper`) plus CoreChecks (`outcome`, `isHealthy`, `failure`). OK.
2. Message with the fix (Open Anyway): `eng.helperWaitingApproval` EN/UK. PB-205 is not on this base, so the plain message is used and `HelperProbe.Failure.blockedBySecurity` is the reason PB-205 can map later. OK.
3. No recording with an unanswered helper: both callers (`preflight`, `prepareStart`) return the error from `ensureAudioHelper`, and the probe now returns nil only for exit 0. Code read. OK.
4. Regression check: the logic lives in a new type, so on the base the new checks do not compile (the old inline code took a running helper as healthy). The hang itself needs a real quarantined helper: not checkable here. See Fix round 1: a source check now fails on the old CallEngine.swift.
5. i18n, docs EN/UK, CHANGELOG present. OK.

## Edge-case matrix
| Case | How checked |
|---|---|
| macOS 14.4+, binary built on newer macOS | dyld failure exits or is killed, both now failures; code read. No API above 14.4 added. |
| Fresh install / update over old | probe, setup.sh reinstall, second probe; code read. A hang survives the reinstall and gets the approval text. |
| Run from DMG / Downloads / translocated | the hang case is exactly this; real Gatekeeper behavior not checkable here (no Mac GUI). |
| Permission denied | helper exits 0 on `--help` regardless of mic permission; not affected. |
| No network / no project / empty calendar | not touched by the diff. |
| Volya build | same code path, no variant branch; not affected. |
| Process cleanup | terminate, 200 ms, then SIGKILL; code read. |

## Notes (not blockers)
- Worst case start delay is now two probes of 4 s plus setup, off the main thread (PB-99 preflight).
- Any non-zero exit of `--help` now blocks a call (before: only signals did). Correct for the current helper.

## Fix round 1 (review: the regression check did not guard CallEngine.swift)
- `helperProbeSourcePB216` in `app/Sources/CoreChecks/HelperProbeChecks.swift` reads `CallEngine.swift`: `ensureAudioHelper` must decide health through `HelperProbe.outcome` and `HelperProbe.isHealthy`, its probe has exactly one `return true` (the healthy outcome), the tail returns `eng.helperWaitingApproval` or `eng.helperBlocked`, and both `preflight` and `prepareStart` refuse the start on an error.
- Proof job: with `CallEngine.swift` from the merge base (8e1fb23e, the old `if p.isRunning { p.terminate(); return true }`) the Swift build passes and CoreChecks fail on the three PB-216 source checks (RC 1). With the branch file: swift RC 0, core RC 0.

## Merge with PB-205
PB-216 returns a distinct reason, `HelperProbe.Failure.blockedBySecurity`, and does not add a case to PB-205's `SystemCheck.Cause` (that file is not on this base). Whoever merges second must move the rule "still running at the deadline is a failure" into `SystemProbe.probeHelper` (on PB-205 it still returns a healthy outcome for a running helper) and add a `Cause` case for "blocked by macOS security" that shows `eng.helperWaitingApproval`. `helperProbeSourcePB216` fails if the merge keeps PB-205's shape in `ensureAudioHelper`.

## For QA on an old Mac
Any probe timeout is shown as "waiting for macOS approval". A helper whose cold start takes longer than 4 s twice (for example right after a reinstall) would get that text wrongly. Check on the oldest supported Mac.

Swift verified on the Mac (gate run above).

Verdict: PASS
