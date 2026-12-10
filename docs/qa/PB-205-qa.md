# PB-205 QA report

Scope: SystemCheck (classify, check, minos, diagnostics text), helper error card, Copy diagnostics, onboarding welcome check. Reviewed from the task text and `git diff main...HEAD` only.

Swift: not verified (mac_build.py swift,core timed out after 10 minutes with no result). The existing CoreChecks file `SystemCheckChecks.swift` was read, not run.

## Matrix

| Case | How checked | Result |
|---|---|---|
| macOS 14.4 and newer; 14.3 and 13.x too old | code read of `SystemCheck.check`, CoreChecks cases 14.3/14.4/15.0/13.6 | OK (not run) |
| Binary built on a newer macOS than the user's | code read of `classify` (dyld wording, case-insensitive, version extracted). The CoreChecks stderr samples are reconstructed, not captured on a real Mac | OK, sample not real |
| Fresh install vs update over an older version | `ensureAudioHelper`: a bundled helper with a newer minos returns the message without reinstall; a stale installed copy still gets one reinstall. Code read | OK |
| Start from DMG, Downloads, translocation | Probe uses `Bundle.main` Contents/Helpers. Needs a Mac | Not verified |
| Permission not given or denied | `classify` maps EPERM/EACCES and "permission denied" to permission; diagnostics list mic, system audio, screen state. Code read | OK |
| No network | Check and diagnostics make no network call. Code read | OK |
| No project | Diagnostics read only app logs under `AppLog.root`. Code read | OK |
| Empty calendar or calendar access denied | counts stay 0 unless access is granted; no names are written. Code read | OK |
| Volya build | no variant-specific code in the diff; keys are in shared i18n. Code read | OK |
| No "Run Setup again" where it cannot help | `eng.helperBlocked` removed, no remaining use; the newer-macOS text says Setup will not help | OK |
| i18n EN/UK parity, no em dash | diff read: same 14 keys in both files, 0 em dashes in the diff | OK |
| Redaction (key, call title, transcript) | CoreChecks case with fake key, titles and transcript lines, read only | OK (not run) |

## Follow-ups (non-blocking)

1. app.log is filtered only by `LogFile.redact` and `privateStrings` (titles of calendar events currently loaded). A title of an ad-hoc call written to app.log would pass through. No `AppLog.app(` call interpolates a title today (grep), so this is a latent risk.
2. `classify` treats any "symbol not found" as a newer macOS; a damaged binary could get the wrong cause.
3. The onboarding probe and the DMG/translocation cases need a Mac GUI run.

Round 2 (independent QA): added `app/Sources/CoreChecks/SystemCheckQAChecks.swift` (registered in main.swift). Cases: a dyld wording variant; ENOENT, an empty probe and a usage text are `other`; "operation not permitted" is permission; minos keeps a patch part; a Java class file, a 2-byte file and a header claiming 4000 commands do not crash; macOS 12.7 too old and 26.0 passes; the verdict line for old macOS plus Intel plus not probed; a title in other case and a key removed from app.log; an empty calendar and no helpers printed plainly; empty input has no em dash (checked by code point); a transcriber line with error and exit is dropped.

Swift: not verified (Mac off: the mac_build run gave no result within 10 minutes), so these tests were written but not run. None targets a bug, so no base/branch pair applies.

More follow-ups (non-blocking, code read):
4. `neededVersion` returns the first "macOS N" in the text. If a stderr names the running macOS before the needed one, the card prints the wrong version. Real dyld wording puts the needed one first.
5. `safeRecorderLines` keeps any line with both "error" and "exit" that has none of the speech markers. A raw transcript line with those words and no marker would pass. Unlikely, the recorder prefixes its own lines.

Product code was not changed.

Verdict: PASS
