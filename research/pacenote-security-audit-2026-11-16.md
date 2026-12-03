# Pacenote security audit 2026-11-16 (SEC1): status of the findings

The audit itself (Pacenote 0.16.1, static review) is kept with the maintainer's private notes: it describes attack
paths of findings that are still open, so this public file keeps only the status of each finding. Code comments
that cite `research/pacenote-security-audit-2026-11-16.md` refer to the finding IDs below.

Status as of 2026-12-03 (PB-24). Every "open" or "partly" line names the code it was checked against in PB-24;
"not rechecked" means PB-24 did not look at it again.

| ID | Finding | Severity | Status | Evidence |
|---|---|---|---|---|
| SEC-01 | Prompt injection in the preparation | High | Partly fixed (0.17.0 and PB-24) | 0.17.0: secret folders and other projects' folders denied, `ls`/`head`/`wc` removed, WebFetch only to hosts the PM typed, never Google, Claude Code 2.1.163 or newer (`LiveTipsCore/PrepSecurity.swift`, `sheet/build.py`). PB-24: every source the engine packs into a prompt (sheet sources, brief material, transcripts, saved notes, deck and speech documents) is fenced as data with a closing line a source cannot forge, invitation fields and source titles stay on one line (the meeting title also in the Claude Code, Codex, OpenAI, Gemini, Claude API and local-model preparation prompts: `PrepSecurity.oneLine`, `untrusted.label`), and every route carries the data rule (`livetips_m0/untrusted.py`, `sheet/prompt.py`, `prepcontext.py`, `localprep.py`, `codexprep.py`, `PrepSecurity.dataRule` in both Claude Code prompts). Tests: `spikes/m0/tests/test_sec01_injection_pb24.py`, `test_sec01_sheet_0170.py`, CoreChecks `prepSecuritySEC01`. Open: the Claude Code preparation still allows bare `Read`/`Grep`/`Glob` with denies instead of per-folder allows (`PrepRunner.swift`; `PrepSecurity.readAllows` exists but is not used); no live run of an injection sample against a real model; the shared organization project card stays unread by the preparation until that live check (`OrgProjectCard.swift`). |
| SEC-02 | Sparkle EdDSA key handling | High | Partly fixed | PB-24: the build stops without a valid public key (`app/buildtools/sparkle_keys.sh`, run by `bundle.sh` before compiling; opt-out `PACENOTE_SPARKLE_OFF=1` for developer builds); the key is never printed and is checked and written without spaces or a CRLF line end; no tracked file may hold a private key or `sign_update`'s key file option; the app keeps updates off without `SUPublicEDKey` (`UpdateService.swift`), and with it Sparkle installs only updates whose EdDSA signature matches. Test: `tools/tests/test_sparkle_key_pb24.py`. Open, owner actions: key storage review, then key rotation. Not added: `SURequireSignedFeed` and `SUVerifyUpdateBeforeExtraction` (the appcast is not signed today; needs its own check). |
| SEC-03 | No hardened runtime, no notarization | Medium | Open | `bundle.sh` signs with `codesign --force --sign` without `--options runtime`. |
| SEC-04 | Code and config in the app folder run with the app's rights | Medium | Not rechecked | |
| SEC-05 | Telemetry worker limits | Medium | Open | `telemetry/worker.js`: `MAX_EVENTS = 20000`. |
| SEC-06 | Supply chain in setup.sh | Medium/Low | Partly fixed | Python packages install from locks with `--require-hashes` (`setup.sh`, 0.24.1). Open: `yt-dlp>=2025.1.1` has no upper bound; the Whisper model is not pinned to a revision. |
| SEC-07 | Usage sharing on by default | Low/Medium | Open, owner decision | `Settings.swift`: `shareUsage = true`. |
| SEC-08 | Developer overrides in the release build | Low | Open (feed override) | `UpdateService.swift` reads `updateFeedOverride` in every build (EdDSA still guards the update). The server override was not rechecked. |
| SEC-09 | Google Picker web view | Low | Open | `GooglePicker.swift` has no navigation delegate. |
| SEC-10 | File modes and the repo | Low | Not rechecked | |
| SEC-11 | Small items | Info | Partly fixed | Claude Code minimum version enforced (0.17.0). Open: `Package.swift` still allows Sparkle `from: "2.6.0"` (resolved 2.10.1). The rest not rechecked. |
