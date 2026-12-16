# Pacenote parity checklist: Mac app to Windows client

Status: draft 1 (PB-171, cross-platform plan block W5, 04 December 2026). Built from the code of this repository, not from
memory: every row names the file it was read from. Docs only, no product code changed.

The goal: the Windows client (`win/`, Tauri 2 shell over the same Python core) reaches the behavior of the Mac app, slice
by slice. Every new Mac feature adds a row here in the same change (rule in `CLAUDE.md`, section Platforms).

## How to read it

**Layer** says where the feature lives today:

| Layer | Meaning | What Windows does with it |
|---|---|---|
| core | Python: `recorder/src/*.py`, `spikes/m0/livetips_m0/**`, shared rules in `rules/` | runs as is, or with a small listed fix |
| web | HTML, CSS, JS in `app/Resources/` (the tips window) | reused as is inside WebView2 |
| Swift logic | pure Swift without Apple APIs (mostly `app/Sources/LiveTipsCore`, `Packages/PacenoteCalls`) | has no Python twin: re-home it in the core or on the server, do not port it to Rust |
| Swift UI | SwiftUI or AppKit screens (`app/Sources/LiveTips`) | rebuilt as web UI in the Tauri shell, thin, over the core |
| macOS API | needs an Apple framework or an Apple-only behavior | needs a Windows-specific replacement (named in the row) |

A row can have two layers (for example core + Swift UI): the work is then the second one only.

**Slice** says when Windows gets it:

| Slice | Content |
|---|---|
| 1 | Record the call, live tips, notes after the call (spec at the end of this file) |
| 2 | Prepare and calendar: Start call form, preparation, Meeting Sheet, Up next, auto start, meeting end |
| 3 | Home and history: Home, call page, transcript, search, follow-up, series, statistics, Tracker |
| 4 | Integrations: Google, Notion, HubSpot, Drive, local and other AI accounts |
| 5 | Account and team: sign-in, entitlements, organizations, team calendar, analytics |
| 6 | Shell and distribution: updater, signing, autostart, onboarding, settings parity, diagnostics |
| 7 | Presentation mode, sales mode, video recording |
| - | Mac-only by nature, not needed on Windows |

## How the Mac app is put together (the facts the rows rest on)

1. **The core is already a separate program.** `CallEngine.swift` starts two child processes: the recorder
   (`recorder/src/transcriber.py --from-control`, line 331) and the tips engine (`python -m livetips_m0.live ... --tips-out`,
   line 757). The protocol between the app and the core is files: `control/start.json`, `control/stop`, `control/go`,
   `state/status.json`, the call's markdown, `<stem>.app.tips.jsonl` (see the docstring of `recorder/src/transcriber.py`,
   `CallEngine.swift` lines 237, 327 and 1649). A Windows shell can speak the same protocol.
2. **After-call work is one-shot Python modules**, run by `PyTool.swift` and `CallEngine.swift` as `python -m
   livetips_m0.<module>` with one JSON object out: `callnotes` (line 839), `wrapup_notion` (1167), `quality` (1434),
   `quality_judge` (1321), `followup`, `memory`, `rehearse`, `risk_notion`, `sheet`.
3. **The tips window is web code.** `app/Resources/tips/` (`index.html`, `tips.js`, `feed.js`, `speakers.js`, `tips.css`,
   `tokens.css`) runs in a `WKWebView` and talks to Swift over one handler, `liveTips` (`Prompter.swift` lines 108 and
   109). `feed.js` has no DOM and is tested with Node (`app/WebTests/feed.test.js`). It moves to WebView2 unchanged.
4. **Audio capture is the one native helper.** `app/Helpers/audiocap.swift` (copy in `recorder/src/audiocap.swift`)
   prints raw 16 kHz mono Float32 to stdout; `transcriber.py` reads it (`BIN`, line 54; `cmd = [BIN, "--source", ...]`,
   line 5220). Keep that contract and `transcriber.py` stays almost unchanged.
5. **Settings are one JSON file** (`config.json`, struct `AppConfig` in `app/Sources/LiveTipsCore/Settings.swift`, line 12);
   the core reads the same file. `LT_SUPPORT_DIR` already overrides the data folder (`DEVELOPMENT.md`, section Names).
6. **Secrets** live in the Keychain (`SecretStore.swift`); the app hands a key to a child process only for that run
   (`DEVELOPMENT.md`, After the call). The core reads env vars or a secrets file (`livetips_m0/secret_store.py`).
7. **Windows portability work already done in the core:** `livetips_m0/filelock.py` (locks, `pid_alive`) and
   `spikes/m0/tests/test_windows_portability.py`.

## Known Windows gaps in the core (found while building this list)

These are small, but slice 1 hits the first three.

| Gap | Where | Fix |
|---|---|---|
| The audio helper is looked up as `bin/audiocap` without `.exe` | `recorder/src/transcriber.py:54` | resolve `audiocap.exe` on Windows |
| Whisper is hard-wired to MLX (`import mlx_whisper`) | `recorder/src/transcriber.py:760-840`, `class Whisper`; `FakeWhisper` (line 889) shows the seam | second backend with the same `transcribe` interface (faster-whisper, W3) |
| Process stop uses `start_new_session` and SIGTERM | `recorder/src/transcriber.py` lines 524-545, 5167-5178 | `CREATE_NEW_PROCESS_GROUP`, `terminate()`; follow `CLAUDE.md` rules on `os.kill` and `killpg` |
| System time zone read from `/etc/localtime` | `recorder/src/transcriber.py:498` (`mac_timezone`) | `tzlocal` or `datetime.now().astimezone().tzinfo` on Windows |
| Data folder hard-coded to `~/Library/Application Support/LiveTips` | `recorder/src/semantic.py:857`, `livetips_m0/identity.py:149`, `livetips_m0/learning.py:13`, `livetips_m0/routing.py:102` | one `support_dir()` helper that honors `LT_SUPPORT_DIR` and picks `%APPDATA%` on Windows |
| Battery check calls `/usr/bin/pmset` | `livetips_m0/gentle.py:144` | `psutil.sensors_battery()` or skip on Windows |
| `webrtcvad-wheels`, `sherpa-onnx`, `onnxruntime`, `numpy` must have Windows wheels | `app/Resources/python/*.in` | verify in the W2 spike (not verified here) |
| Skill-side launchers are macOS-only | `recorder/bin/lt`, `on-control.sh`, `run.command`, `recorder/launchd/` | not needed: the Windows shell replaces them |

## Checklist

### A. Audio, recording, transcript

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| A1 | Capture the other side of the call (system sound, no virtual driver) | `app/Helpers/audiocap.swift:237-242` (`CATapDescription`, `AudioHardwareCreateProcessTap`) | macOS API (Core Audio tap, macOS 14.2+) | WASAPI loopback on the default render device, in a small `audiocap.exe` with the same stdout contract | 1 |
| A2 | Capture the user's microphone, follows device changes | `app/Helpers/audiocap.swift` (`--source mic`, `--device builtin` or `uid:`) | macOS API | WASAPI capture endpoint; same flags | 1 |
| A3 | List inputs for the Mic menu; "is the output running" probe | `recorder/src/transcriber.py:5128-5133`, `3638-3640` (`--list-inputs`, `--output-running`) | macOS API (helper) + core | same two flags in `audiocap.exe` | 1 |
| A4 | Audio source as an abstraction (mic, loopback, file) for tests and CI | not in code yet; `recorder/src/fromfile.py` transcribes a finished WAV only | core (new) | `--source file` that feeds a WAV into the same pipe | 1 |
| A5 | Stalled-capture watchdog: kill and restart the helper, backoff up to 60 s | `recorder/src/transcriber.py:5150-5210` | core | as is | 1 |
| A6 | Voice activity detection and segmenter | `recorder/src/transcriber.py:560` (`Vad`, webrtcvad), `604` (`Segmenter`) | core | as is (wheel to verify) | 1 |
| A7 | Speech to text with Whisper | `recorder/src/transcriber.py:760` (`Whisper`, `mlx_whisper`), `FakeWhisper:889`; `app/Resources/setup.sh:18` | core on macOS API (MLX) | faster-whisper (CPU int8, CUDA) or whisper.cpp with OpenVINO, picked by the W3 benchmark; PB-263: the pick, the per-call measure and the backlog's longer chunks are portable core (`recorder/src/asr_choice.py`, rules/asr.yaml), only `bench` and the model list are MLX; PB-271: the RTF bars, the WER gate (`offerable`) and the 'behind' flag are portable core too, the WER numbers come per platform from `tools/asr_model_wer.py` (MLX) | 1 |
| A8 | Language handling: share, script fixes, restricted detection, dictionary | `recorder/src/transcriber.py:235` (`fix_lang_by_script`), `296` (`LangShare`), `777` (detection); `rules/asr_filters.yaml` | core (detection uses MLX internals) | as is, detection through the new backend | 1 |
| A8b | The call's terms in Whisper's prompt (Meeting Sheet glossary, brief, PM dictionary) and suggested "heard as" variants from past transcripts, accepted in Settings (PB-255) | `recorder/src/transcriber.py` (`sheet_glossary`, `CallGlossary`), `recorder/src/heard_variants.py`, `spikes/m0/livetips_m0/sheet/glossary.py`; Settings: `LiveTipsCore/HeardSuggestions.swift`, `TranscriptionSettingsPane.swift` | core + Swift UI | core as is; the Windows Settings shows the same `heard-suggestions.json` rows | 2 |
| A8c | Another language heard: the offer to add or switch it, the redo of its lines (PB-267) | `recorder/src/language_offer.py`, hooks in `transcriber.py` (`lang_offer`), `app/Resources/tips/tips.js` (`renderLangOffer`), `feed.js` (`langOffer`) | core + web UI | as is; the detector comes from the new backend (`whisper.detector`), without one the script check still works | 1 |
| A9 | Translation of lines in another language | `recorder/src/translate.py`, `transcriber.py:422-480` | core | as is | 1 |
| A10 | Transcript writer: one line per utterance, `<stem>.md` | `recorder/src/transcriber.py:947` (`Writer`) | core | as is | 1 |
| A11 | Control protocol: start, stop, go, status | `recorder/src/transcriber.py` (docstring), `CallEngine.swift:237,319-331,1649` | core | shell writes the same files | 1 |
| A12 | Call folder layout | `recorder/src/call_layout.py`, `LiveTipsCore/CallLayout.swift`, `rules/call_layout.yaml`; migration `CallMigration.swift` | core + Swift logic (twin) | core copy only | 1 |
| A13 | Speaker identification by voice (sherpa-onnx embeddings) | `recorder/src/transcriber.py:3648-3760`, `recorder/bin/install-voices.sh`, `app/Resources/python/voices.in` | core | as is (wheel to verify) | 3 |
| A14 | Speaker names on the call page; Rewrite notes | `LiveTipsCore/CallSpeakers.swift`, `MeetSpeakers.swift`, `LiveTips/NotesRewrite.swift`, `SheetPeopleView.swift` | Swift logic + Swift UI | web UI over the core | 3 |
| A15 | Standby: open the window first, start on `control/go`; on a meeting the PM's speech starts it (PB-268: start request `meeting_event`, `meeting_app`; the Windows client must send them too) | `recorder/src/transcriber.py` (docstring, `standby`) | core | as is | 2 |
| A16 | Continue an ended call (resume the same transcript) | `transcriber.py:1092-1207` (`resume_target`, `begin_resume`), `LiveTips/CallEngineContinue.swift`, `LiveTipsCore/ResumableCallCore.swift` | core + Swift logic | later, after the base flow | 3 |
| A17 | Transcribe a recording (file or link) | `LiveTips/TranscribeWindow.swift`, `recorder/src/fromfile.py`, `fetchlink.py`, `rules/transcribe.yaml` | core + Swift UI | file dialog, yt-dlp as on Mac | 3 |
| A18 | Video recording of the call (screen or one window, mixed sound, H.264 or HEVC) | `LiveTips/CallRecorder.swift:511,519,588,623` (`SCStream`, `AVAssetWriter`, `AVCaptureSession`) | macOS API (ScreenCaptureKit, AVFoundation) | Windows Graphics Capture + WASAPI + Media Foundation or ffmpeg | 7 |
| A19 | What to record picker (macOS: the system window picker first, the list as fallback; PB-186), frame around the chosen window | `LiveTips/RecordingPicker.swift` (`NSPanel`, level `.screenSaver`, `sharingType .none`) | macOS API | Tauri overlay window with capture exclusion | 7 |
| A20 | Recording settings, consent, recording line on the call page | `LiveTips/RecordingSettingsPane.swift`, `RecordingRow.swift`, `LiveTipsCore/RecordingCore.swift`, `CallConsent.swift`, `rules/recording.yaml` | Swift logic + Swift UI | web UI | 7 |
| A21 | Copy of the recording to the user's Google Drive | `LiveTips/DriveRecordings.swift`, `LiveTipsCore/DriveCore.swift` | Swift logic + Swift UI | web UI; Google part moves with slice 4 | 4 |
| A22 | End call ends the call at once: the transcription tail runs in the background, yields to a live call, and a quit's leftover is finished at launch (PB-262) | `recorder/src/transcriber.py` (`tail_begin`, `TailRun`, `finish_tails`, `--finish-tails`), `LiveTipsCore/CallTail.swift`, `CallEngine.swift` (`afterTail`, `finishOrphan`, `finishLeftTails`) | core + Swift logic | shell ends the call on `stopped` + `finishing`, runs `--finish-tails` at launch | 1 |

### B. Live tips

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| B1 | Tips engine: events, classify, tip, diet, window file | `livetips_m0/engine.py`, `live.py`, `signals.py`, `topic_gate.py`, `situation.py`, `prompt.py`, `rules.py`; `rules/triggers.yaml`, `diet.yaml`, `priorities.yaml` | core | as is | 1 |
| B2 | Model providers: Claude API, OpenAI, Gemini, ChatGPT account | `livetips_m0/providers.py`, `openai_provider.py`, `gemini_provider.py`, `codex_provider.py` | core | as is; slice 1 needs the Claude API key only | 1 |
| B3 | AI routes and the automatic switch between them | `livetips_m0/routing.py`; `LiveTips/AIRoute.swift`, `LiveTipsCore/AIChain.swift`, `AIRouteAdapter.swift`, `AICredit.swift`, `Packages/PacenoteCalls/.../CallAIRoutes.swift` | core + Swift logic (twin) | core copy only; one route in slice 1 | 1 |
| B4 | Tips window (hero card, Earlier, agenda, On me, transcript, brief, compact mode) | `app/Resources/tips/index.html`, `tips.js`, `feed.js`, `speakers.js`, `tips.css`, `tokens.css`; tests `app/WebTests/feed.test.js` | web | WebView2, same files and same test | 1 |
| B5 | Tips window host and bridge (`addItems`, `setStatus`, ..., actions back) | `LiveTips/Prompter.swift:108-109,159` (`WKWebView`, handler `liveTips`), `handleAction` (~1125-1190) | Swift UI + macOS API | Tauri window; `window.LiveTips` bridge re-implemented over Tauri `invoke` and events | 1 |
| B6 | Always on top, on every desktop, never steals focus | `Prompter.swift:871,1462-1463,1511-1517` (`level .floating`, `canJoinAllSpaces`, `nonactivatingPanel`); `FloatingCallControls.swift:19-25` | macOS API (NSPanel) | Tauri `always_on_top`, no focus, `WS_EX_NOACTIVATE`; pinning to every virtual desktop has no public API (risk, see end) | 1 |
| B7 | Hidden from screen share ("stealth"), default on | `Prompter.swift:555,1419-1420,1466`; `FloatingCallControls.swift:53`; `LiveTipsCore/Settings.swift:339` (`stealthDefault`) | macOS API (`sharingType`) | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (Windows 10 2004 and later) | 1 |
| B8 | Floating call strip: pause, HELP NOW, end, grip to move | `LiveTips/FloatingCallControls.swift`, `StripGripView.swift`, `LiveTipsCore/FloatingStripPlacement.swift` | Swift UI + macOS API | small Tauri window, same placement rules re-done in the shell | 1 |
| B9 | Global shortcuts (HELP NOW, pause), changeable | `LiveTips/HotKeys.swift:133` (`RegisterEventHotKey`, Control-Option-H and -P) | macOS API (Carbon) | `RegisterHotKey` via Tauri global shortcut; Windows default combo to choose | 1 |
| B10 | Menu bar item and panel (status, spending, Start call) | `LiveTips/MenuBar.swift:12,90` (`NSStatusItem`), `MenuBarPanel.swift` | macOS API | Tauri tray icon + popup window | 1 |
| B11 | Tip card popup placement | `Prompter.swift:1511-1594` (`TipCardPanel`), `LiveTipsCore/TipCardPlacement.swift` | macOS API + Swift logic | second Tauri window | 2 |
| B12 | Tip actions: HELP NOW, pause tips, rate, shorter, "said", correct context | `Prompter.swift` `handleAction` cases (`help`, `shorter`, `said`, `rate`, `correct-context`, `liveprep`) | Swift UI | shell forwards to `inbox` and `control` files as Swift does | 1 |
| B13 | Tip frequency, agreement check, languages, tips on or off | `LiveTipsCore/Settings.swift`, `LiveTips/CallSettings.swift`, `CallEngine.swift:44-50` | Swift logic + Swift UI | small settings pane writing the same `config.json` | 1 |
| B14 | Agenda and commitments register (open items, tick) | `livetips_m0/agenda.py`, `commitments.py`; `LiveTipsCore/Commitments.swift`; `LiveTips/Register.swift`; `rules/agenda.yaml`, `commitments.yaml` | core (writes) + Swift logic twin (reads) | core writes it in slice 1; the view in slice 3 | 3 |
| B15 | Live preparation during a call (Prepare now / again) | `LiveTips/LivePrep.swift`, `rules/live_prep.yaml` | Swift UI | web UI | 2 |
| B16 | Project memory in live tips (GraphRAG, local evidence store) | `livetips_m0/evidence/`, `embed_server.py` (bge-m3 int8, ONNX), `LiveTipsCore/Evidence*.swift`, `LiveTips/EvidenceService.swift`, `LocalAI.swift` | core + Swift logic | ONNX runs on Windows CPU; idle check `EvidenceService.swift:748` uses `CGEventSource` (macOS API), Windows `GetLastInputInfo` | 3 |
| B17 | Sales mode: qualification tracker, sales tips, answer cards | `livetips_m0/sales.py`, `LiveTipsCore/SalesMethod.swift`, `SalesScore.swift`, `AnswerCardsCore.swift`, `LiveTips/Sales.swift` | core + Swift logic | web UI | 7 |
| B18 | Presentation mode: deck, slides, outline, time advice | `transcriber.py:1941` (`Outline`), `2209` (`Slides`); `LiveTips/Deck.swift`, `Talk.swift`; `LiveTipsCore/Presentation.swift` | core + Swift UI | web UI | 7 |
| B19 | Slide sync from a running Keynote or PowerPoint | `LiveTips/SlideSync.swift:20-37` (`NSAppleScript`, `NSAppleEventsUsageDescription`) | macOS API (AppleScript automation) | PowerPoint through COM; Keynote has no Windows version | 7 |
| B21 | Call modes by call type (full, listener, quiet; the type kept per series, reset in the window) | `livetips_m0/call_mode.py`, `engine.py` (`_mode_gate`), `rules/meeting.yaml > call_modes`; `tips.js` menu; `LiveTipsCore/CallModeDefaults.swift`, `MenuBar.swift` (`call_kind`), `Prompter.swift` | core + web + Swift logic | core and web as is; the shell keeps the series pick and sends `call_kind` as Swift does | 1 |
| B20 | Rehearsal of a presentation | `livetips_m0/rehearse.py`, `LiveTips/Rehearsal.swift`, `rules/rehearsal.yaml` | core + Swift UI | web UI | 7 |

### C. After the call

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| C1 | Full call notes written once after the call | `livetips_m0/callnotes.py`; `CallEngine.swift:839,996`; `rules/notes.yaml` | core | shell runs `python -m livetips_m0.callnotes` as the Mac app does | 1 |
| C2 | End-of-call flow: summary line, notes, local quality numbers | `CallEngine.swift:1434` (`livetips_m0.quality`), `livetips_m0/quality.py`, `LiveTips/AfterCall.swift` | core + Swift UI | minimal "call ended, notes ready" view; the rest in slice 3 | 1 |
| C3 | Notes view and export of notes | `LiveTips/CallExport.swift`, `CallPage.swift` | Swift UI | show `<stem>.notes.md` in a window, open folder | 1 |
| C4 | Quality judge (post-call, queued, never during a call) | `livetips_m0/quality_judge.py`, `judge.py`, `LiveTipsCore/QualityJudge.swift`, `CallEngine.swift:1321,1414` | core + Swift logic | later | 3 |
| C5 | Follow-up email draft | `livetips_m0/followup.py`, `rules/followup.yaml`; opens in Mail on Mac | core + macOS API (Mail handoff) | `mailto:` or copy | 3 |
| C6 | Call memory: ask in plain words over one project's transcripts | `livetips_m0/memory.py`, `LiveTips/Memory.swift` | core + Swift UI | web UI | 3 |
| C7 | Learning from the user's corrections | `livetips_m0/learning.py:13`, `LiveTipsCore/Learning.swift`, `LiveTips/EditLog.swift`, `rules/learning.yaml` | core + Swift logic (twin) | needs the `support_dir()` fix from the gaps table | 3 |
| C8 | Notion page of the call, decisions, risks | `livetips_m0/wrapup_notion.py`, `decision_notion.py`, `risk_notion.py`, `LiveTips/NotionDecisions.swift`, `NotionTargets.swift` | core + Swift UI | core as is; needs the Notion token from the shell | 4 |
| C9 | Google Meet record read after the call | `LiveTips/MeetAfterCall.swift`, `rules/voices.yaml` (meet) | Swift UI + Swift logic | after Google (slice 4) | 4 |
| C10 | Sync of the call to the Pacenote server | `LiveTips/CallSyncService.swift`, `LiveTipsCore/CallSyncCore.swift`, `ServerSyncRow.swift` | Swift logic + Swift UI | needs an HTTP client in the core or shell; first decide where server calls live | 5 |
| C11 | Delete a call everywhere | `docs/specs/PB-6-delete-call-everywhere.md`, `LiveTips/CallPage.swift` | Swift UI + Swift logic | with the call page | 3 |
| C12 | Export of a Meeting Sheet (Markdown, PDF via WebKit, Word, Google Doc) | `LiveTips/MeetingSheetExport.swift` | macOS API (WebKit PDF) + Swift UI | WebView2 `PrintToPdf`; Word through the core | 3 |

### D. Prepare, calendar, start

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| D1 | Start call form: project, audience, type, languages; remembered per regular meeting; the languages picked in the tips window are the project's next default (PB-266) | `LiveTips/CallSetup.swift`, `HomeData.swift`, `LiveTipsCore/CallLanguageDefaults.swift`, `Packages/PacenoteCalls/.../CallStartPlan.swift`, `CallSession.swift`, `CallHost.swift` | Swift UI + Swift logic | slice 1 has a minimal form (title, project folder, languages); the full form in slice 2 | 1 |
| D2 | One call at a time per meeting (lock across host apps) | `Packages/PacenoteCalls/.../MeetingCallLock.swift` | Swift logic (file lock) | core `filelock.py`, same folder name | 2 |
| D3 | Prepare through Claude Code (`claude -p`, Opus) | `LiveTips/PrepRunner.swift`, `AccountLogin.swift`, `livetips_m0/pn_mcp.py` | Swift UI + core | the Claude CLI exists for Windows; drive it from the shell | 2 |
| D4 | Prepare through the API key, a ChatGPT account, or a local model | `livetips_m0/apiprep.py`, `codexprep.py`, `localprep.py`, `LiveTipsCore/CodexCLI.swift`, `LiveTips/LocalLLM.swift` (Ollama) | core + Swift UI | Ollama and Codex CLI exist for Windows | 4 |
| D5 | Meeting Sheet (quick and expert, sources, readiness, research a site) | `livetips_m0/sheet/`, `LiveTips/MeetingSheet*.swift`, `SheetRunner.swift`, `SheetSiteResearch.swift`, `LiveTipsCore/MeetingSheet*.swift`, `SheetPipeline.swift`, `rules/meeting-sheet.yaml` | core + Swift UI + Swift logic | web UI over the `sheet` sidecar; a plain Prepare sends `"reuse": true` (PB-174) and a `reused` result writes no new snapshot, ledger line or build telemetry; in the hour before a prepared call the client asks `sheet sameday` every 5 minutes (PB-249, Mac: `SheetReminder.catchUpSameDay`) | 2 |
| D6 | Brief, freshness, read and correct the preparation | `LiveTips/PrepDoc.swift`, `Freshness.swift`, `Packages/PacenoteCalls/.../BriefFreshness.swift`, `rules/freshness.json` | Swift logic + Swift UI | web UI | 2 |
| D7 | Calendars (all accounts, read only) | `LiveTips/CalendarService.swift:78,107` (`EKEventStore`, `requestFullAccessToEvents`), `Packages/PacenoteCalls/.../CallCalendar.swift` | macOS API (EventKit) | no system calendar API for Google or Microsoft accounts: Google Calendar API (slice 4 code; PB-210: the Mac onboarding offer asks for read-only calendar scopes only, `GoogleCalendarOffer`) and Microsoft Graph, own sign-in | 2 |
| D8 | Up next: upcoming calls, prepared ahead | `LiveTips/UpNext.swift`, `LiveTipsCore/UpNextWindow.swift` | Swift UI + Swift logic | web UI | 2 |
| D9 | Suggest starting tips when a call begins (meeting app on + calendar) | `LiveTips/AutoStart.swift` (CoreAudio, `UNUserNotificationCenter`) | macOS API | WASAPI session enumeration (another process holds the mic) + Windows toast | 2 |
| D10 | Hanging up ends the call (another app released the mic) | `LiveTips/MeetingEndWatch.swift:146` (`kAudioHardwarePropertyProcessObjectList`) | macOS API | `IAudioSessionManager2` capture sessions per process | 2 |
| D11 | Open the meeting in the right place (Chrome profile, Meet app, Teams, Zoom) | `LiveTips/MeetingLauncher.swift`, `LiveTipsCore/MeetingLaunch.swift` (bundle ids `us.zoom.xos`, `com.microsoft.teams2`) | macOS API + Swift logic | registry app paths and URL handlers (`zoommtg:`, `msteams:`) | 2 |
| D12 | Projects: folder per project, New project wizard, keys | `LiveTipsCore/Projects.swift`, `ProjectSetup.swift`, `ProjectKey.swift`, `LiveTips/ProjectWizard.swift` | Swift logic + Swift UI | slice 1: pick a folder; wizard in slice 2 | 2 |
| D13 | Call series (hand-made) and series picker | `LiveTipsCore/CallSeries.swift`, `LiveTips/CallSeriesPicker.swift`, `Volya/VolyaSeries.swift` | Swift logic + Swift UI | web UI | 3 |
| D14 | Move a call to another project | `LiveTipsCore/CallReassign.swift`, `LiveTips/CallReassignService.swift`, `CallReassignUI.swift` | Swift logic + Swift UI | web UI | 3 |
| D15 | Links: `pacenote://call/<id>`, `invite/<id>`, `start?...` | `LiveTipsCore/CallLink.swift`, `StartLink.swift`; `LiveTips/MenuBar.swift:24-27` | macOS API (URL scheme) + Swift logic | registry protocol handler + single instance | 3 |
| D16 | Ask center and notices instead of system alerts | `LiveTips/NoticeCenter.swift`, `AskCenter.swift`, `LiveTipsCore/Notices.swift`, `Asks.swift` | Swift UI + Swift logic | in-app notices; Windows toast for background ones | 2 |
| D17 | Call preflight: tips modules missing gives a record-and-transcript call with Fix; engine stop and failed notes notices (PB-190) | `LiveTipsCore/SetupPlan.swift` (CallReadiness), `LiveTips/CallEngine.swift`, `CallReadyBanner.swift`, `MenuBar.swift` | Swift logic + Swift UI | same verdict from the core probe on Windows; web UI | 3 |

### E. Home, history, insights

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| E1 | Home: what is next, am I ready, banners | `LiveTips/HomeWindow.swift`, `HomeLayout.swift`, `HomeNav.swift`, `HomeInsights.swift`, `CallReadyBanner.swift` | Swift UI | web UI | 3 |
| E2 | Call page (summary, transcript, follow-up tabs), edit row by row | `LiveTips/CallPage.swift`, `CallPageEdit.swift`, `CallPageLayout.swift`, `UpcomingCallPage.swift` | Swift UI | web UI | 3 |
| E3 | Statistics, This week, usage | `LiveTips/StatsScreen.swift`, `HomeStats.swift`, `WeekSummary.swift`, `CallStats.swift` (the one source of call numbers) | Swift UI + Swift logic | web UI | 3 |
| E4 | Tracker and On you (tasks, decisions, risks) | `LiveTips/Tracker.swift`, `OnYouView.swift`, `NotionTasks.swift`, `HubSpotTasks.swift`, `LiveTipsCore/CRMTasks.swift`, `NotionTasksCore.swift` | Swift UI + Swift logic | web UI; task sources need slice 4 | 3 |
| E5 | Pacenote browser (own web view for sources and research) | `LiveTips/PacenoteBrowser.swift`, `GooglePicker.swift` (`WKWebView`) | macOS API (WebKit) | Tauri webview windows | 2 |
| E6 | Features registry, What's new | `LiveTips/Features.swift`, `WhatsNewWindow.swift`, `rules/whatsnew.yaml` | Swift UI + Swift logic | web UI | 6 |
| E7 | Team tab for a lead (calls of the people they see) | `LiveTips/TeamTab.swift`, `LiveTipsCore/TeamCalls.swift` | Swift UI + Swift logic | web UI | 5 |

| E8 | Variant label on Home ("Dev" from the variant file `badge`) and the one-time copy of the old Volya settings into the Dev folder (PB-278) | `LiveTips/VariantBadge.swift`, `CarryOverRunner.swift`, `LiveTipsCore/CarryOver.swift`, `app/variants/*.json` | Swift UI + Swift logic | web UI label from the same variant field; the copy rule moves to the core | 6 |

### F. Integrations

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| F1 | Google accounts (several), sign-in by system browser, Drive, Docs | `LiveTips/GoogleService.swift`, `GooglePage.swift`, `LiveTipsCore/GoogleCore.swift`, `rules/google.yaml`; `PacenoteAccount.swift:156,213` (`NSWorkspace.open`) | Swift logic + Swift UI | open the default browser + loopback redirect; same OAuth | 4 |
| F2 | Notion connection through the Pacenote server (OAuth), targets for pages | `LiveTips/NotionAuth.swift`, `NotionSetup.swift`, `NotionTargets.swift`, `LiveTipsCore/NotionOAuthCore.swift`, `NotionPageRun.swift` | Swift logic + Swift UI | same flow; token in Credential Manager | 4 |
| F3 | Notion local copy (mirror) | `LiveTips/NotionMirror.swift`, `NotionMirrorRow.swift`, `LiveTipsCore/NotionMirrorBuiltin.swift`, `notion-mirror/` | Swift UI + script | the script is portable; its old macOS scheduled job (launchd) becomes an in-app timer | 4 |
| F4 | HubSpot: people, deals, timeline, tasks, sync | `LiveTips/CRMFlow.swift`, `CRMPeopleFlow.swift`, `CRMDealsFlow.swift`, `CRMTimelineFlow.swift`, `HubSpotSync.swift`, `CRMPickerFlow.swift`, `LiveTipsCore/CRM*.swift`, `rules/crm.yaml`, `docs/specs/hubspot-crm-integration.md` | Swift logic + Swift UI | the logic has no Python twin: decide where it lives first | 4 |
| F5 | Local models through Ollama | `LiveTips/LocalLLM.swift`, `LocalAI.swift`, `recorder/src/semantic.py` | Swift UI + core | Ollama has a Windows build | 4 |
| F6 | Claude and ChatGPT account connection (CLI sign-in), usage probes | `LiveTips/AccountLogin.swift`, `AccountWatch.swift`, `CodexAccount.swift`, `AIUsageProbe.swift`, `LiveTipsCore/AIUsageCore.swift` | Swift UI + Swift logic | CLIs exist for Windows | 4 |
| F7 | Integration health icon, key rejected, no credit alerts | `LiveTips/IntegrationHealthView.swift`, `KeyRejectedAlert.swift`, `NoCreditAlert.swift`, `LiveTipsCore/IntegrationHealth.swift` | Swift UI + Swift logic | web UI | 4 |
| F8 | Spending limits and alerts per provider | `LiveTips/SpendWatch.swift`, `SpendingSettings.swift`, `LiveTipsCore/Spending.swift`, `UsageLog.swift`, `livetips_m0/usage.py` | Swift UI + Swift logic + core | web UI; core usage log needs the `support_dir()` fix | 4 |
| F9 | Model catalog per provider | `LiveTips/ModelCatalogStore.swift`, `LiveTipsCore/ModelCatalog.swift` | Swift logic + Swift UI | web UI | 4 |
| F10 | System check: helper cause, Copy diagnostics, first-screen check | `LiveTips/SystemProbe.swift`, `SystemCheckView.swift`, `CopyDiagnosticsButton.swift`, `Diagnostics.swift`, `LiveTipsCore/SystemCheck.swift` | Swift logic + Swift UI | the classifier and the redacted text are reusable; the probe and the permission list are rebuilt per platform | 6 |

### G. Account, server, organizations

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| G1 | Pacenote account: sign in (Google, email), session, sign out | `LiveTips/PacenoteAccount.swift`, `SignInWindow.swift`, `AccountSettingsPane.swift`, `LiveTipsCore/AccountAuth.swift`, `EmailAuth.swift`, `PacenoteServer.swift` | Swift logic + Swift UI | web UI; HTTP client in the shell or core | 5 |
| G2 | Two-factor sign-in and "ask Touch ID or password before the saved session" | `LiveTips/TwoFactorSettings.swift`, `PacenoteAccount.swift:699` (`LAContext`), `LiveTipsCore/TwoFactor.swift` | macOS API (LocalAuthentication) + Swift UI | Windows Hello (`UserConsentVerifier`) | 5 |
| G3 | Entitlements, plans, compare plans | `LiveTips/EntitlementsStore.swift`, `PlansView.swift`, `ModuleGate.swift`, `LiveTipsCore/Entitlements.swift` | Swift logic + Swift UI | web UI | 5 |
| G4 | Organizations: invites, shared project card, registers, company playbook | `LiveTips/OrgViews.swift`, `OrgCardViews.swift`, `OrgContextViews.swift`, `OrgRegisterViews.swift`, `OrgSetupView.swift`, `CompanyPlaybookSection.swift`, `LiveTipsCore/Org*.swift`, `CompanyPlaybook.swift` | Swift logic + Swift UI | web UI | 5 |
| G5 | Team calendar sync | `LiveTips/TeamCalendarSync.swift`, `LiveTipsCore/TeamCalendar.swift` | Swift logic + Swift UI | needs D7 first | 5 |
| G6 | Web console inside the app | `LiveTips/ConsoleTab.swift` (`WKWebView`) | macOS API (WebKit) | Tauri webview | 5 |
| G7 | Product analytics and telemetry (opt-in) | `LiveTips/AnalyticsTracker.swift`, `TelemetrySender.swift`, `LiveTipsCore/AnalyticsCatalog.swift`, `Telemetry.swift`, `rules/analytics.yaml`, `telemetry/` | Swift logic + Swift UI | same catalog (generated by `tools/gen_analytics_catalog.py`); new sender | 5 |
| G8 | Where a project is kept (PB-122, SX3): three storage modes per project (this Mac only, Pacenote server, server plus a read-only copy), account default, sync exclusions, encrypted upload, download to a temporary workspace, migration, no offline mode for the server modes. Planned files, **not yet in code** (PB-122 breakdown, sections 1 and 2.5): `spikes/m0/livetips_m0/sx3/` (engine: classify, encrypt, hash, upload, download), `StorageMode.swift`, `SX3Engine.swift`, `StorageFirstRun.swift`, `StorageSettingsPane.swift` | core + Swift logic + Swift UI + macOS API (Keychain token handed to the worker over stdin, FSEvents, File Provider attribute) | the engine runs as is in the core (it stays portable: no `fcntl`, locks through `filelock`); UI as web; Windows replacements: Credential Manager for the token, `ReadDirectoryChangesW` for folder watching, a check for cloud-synced placeholder files instead of the File Provider attribute (to confirm in the slice); the read-only copy uses a normal visible folder | 5 |

### H. Shell, install, settings, distribution

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| H1 | Secret storage (API keys, Notion, HubSpot, Google, session) | `LiveTipsCore/SecretStore.swift:83,92` (`SecItemCopyMatching`, one combined item) | macOS API (Keychain) | Windows Credential Manager (`keyring` in Rust); shell hands keys to the core by env, per run | 1 |
| H2 | Settings file and its schema | `LiveTipsCore/Settings.swift:12` (`AppConfig`), `SettingsSearch.swift` | Swift logic | the schema exists only as a Swift struct: write it down as a JSON schema in `rules/` so the core and the shell share it | 1 |
| H3 | Settings screens (General, AI, Calls, Transcription, Components, Advanced, search) | `LiveTips/SettingsView.swift`, `SettingsAdvanced.swift`, `SettingsSearchUI.swift`, `TranscriptionSettingsPane.swift`, `PromptsSettings.swift` | Swift UI | slice 1: the few settings the flow needs; the rest by slice | 6 |
| H4 | First-run Setup: own Python, venv with hashes, speech model, local models | `LiveTips/Setup.swift`, `app/Resources/setup.sh`, `app/Resources/python/*.lock`, `LiveTipsCore/SetupPlan.swift`, `DownloadPlan.swift` | Swift UI + shell script (macOS) | bundled Python sidecar (embeddable Python or PyInstaller, W4); the model download step stays | 1 |
| H5 | Keep Python and packages current after an update | `LiveTips/ComponentRefresher.swift`, `SettingsComponents.swift`, `LiveTipsCore/Components.swift`, `rules/components.yaml` | Swift UI + Swift logic | the sidecar ships with the app, so most of this goes away; models stay | 6 |
| H6 | Onboarding and permission prompts (microphone, screen recording, calendar, automation) | `LiveTips/Onboarding.swift`, `PermissionsStep.swift` (live status per permission, `LiveTipsCore/SetupWords.swift`), `OnboardingTools.swift`; usage strings in `app/buildtools/bundle.sh:122-126` | macOS API (TCC) + Swift UI | Windows needs only the microphone privacy setting (`ms-settings:privacy-microphone`); loopback needs no prompt | 6 |
| H7 | App updates inside the app | `LiveTips/UpdateService.swift:19,47` (Sparkle 2), `app/Package.swift`, `tools/make_appcast.py`, `app/buildtools/sparkle_keys.sh` | macOS API (Sparkle) | Tauri updater, own key per line; an appcast-like JSON from the same release script | 6 |
| H8 | Signing and notarization, bundle ids per line | `app/buildtools/bundle.sh`, `LiveTipsCore/BuildVariant.swift` | macOS API | Authenticode or Azure Trusted Signing (open question in the plan); ids and folder per line | 6 |
| H9 | Start at login | not found in `app/Sources` (no `SMAppService` hit) | not built on Mac | registry Run key or Tauri autostart; new work for both platforms | 6 |
| H10 | Data folder and moving it | `LiveTipsCore/SupportFolder.swift`, `LiveTips/AppFolder.swift`; `LT_SUPPORT_DIR` | Swift logic | `%APPDATA%\LiveTips` (name stays, see `DEVELOPMENT.md` Names) | 1 |
| H11 | Logs and diagnostics zip | `LiveTips/AppLog.swift`, `Diagnostics.swift`, `LiveTipsCore/LogFile.swift`, `TailReader.swift` | Swift UI + Swift logic | same file layout; zip from the shell | 6 |
| H12 | Interface languages en and uk (shared strings) | `LiveTips/L10n.swift`, `app/Resources/i18n/*.json`, `rules/i18n/` | Swift logic + data | the JSON is reusable as is | 1 |
| H13 | Three looks (themes) and Volya line components | `Packages/PacenoteDesign/`, `design/themes/`, `app/Resources/tips/tokens.css`, `LiveTips/AppearanceView.swift`, `Volya/*.swift` | Swift UI + web | `tokens.css` is shared; app screens use the same tokens | 1 (tips window), 6 (rest) |
| H14 | Responsiveness rules (a click shows state at once) | `LiveTips/Responsiveness.swift`, `LiveTipsCore/Responsiveness.swift`, `BackgroundStores.swift` | Swift UI + Swift logic | a UX rule for the new shell, not code | 1 |
| H14a | Battery mode (PB-274): the power source by IOKit notification, page timers that stop while their window is not seen (occlusion) and slow x5 on battery, ticks as os_signpost intervals, the call's energy from `proc_pid_rusage` (`ri_energy_nj`, rusage v6) | `LiveTips/PowerWatch.swift`, `LiveTipsCore/BatteryMode.swift`, `MenuBar.swift` (`armMenuTimer`) | macOS API (IOKit power sources, NSWindow occlusion, os_signpost, libproc) + Swift logic | `GetSystemPowerStatus` / `RegisterPowerSettingNotification`; `document.visibilityState` in the webview; ETW instead of signposts; no per-process energy counter on Windows (CPU time only, `GetProcessTimes`) | 6 |
| H15 | Screenshot and shot modes, CoreChecks | `LiveTips/ShotMode.swift`, `SheetShots*.swift`, `ShotDemoState.swift`, `app/Sources/CoreChecks/` | dev tools (Swift) | `-` for the Swift ones; Windows gets its own checks (core tests, `win/` build) | - |
| H16 | Move to Applications from a disk image, Downloads or a translocated path; Screen Recording "Quit & Reopen" safety net | `LiveTipsCore/AppLocation.swift`, `LiveTips/MoveToApplications.swift`, `ScreenGrantFlow.swift` | macOS (App Translocation, TCC restart) | Windows has neither translocation nor a permission restart; the installer puts the app in place | 6 |
| H17 | Disk image install window (app left, Applications right, arrow background, `.DS_Store` written by `tools/make_dmg.py`; `tools/check_dmg.py`) | `tools/make_dmg.py`, `tools/check_dmg.py`, `tools/dmg/` | macOS (DMG, Finder) | Windows ships an installer, not a disk image; nothing to port | - |

## Not clear from code alone (to confirm before the slice that needs it)

- Two small macOS API uses found by search, not read in full: `EvidenceService.swift:748` asks `CGEventSource` for the
  time since the last user input (an idle check for background indexing; Windows: `GetLastInputInfo`, slice 3, row B16),
  and `MenuBarPanel.swift:492` uses `NSEvent.addGlobalMonitorForEvents` for mouse clicks outside the panel (closes the
  panel; the Tauri popup closes on focus loss, slice 1, row B10).
- The status of Windows wheels for `webrtcvad-wheels`, `sherpa-onnx`, `onnxruntime` is not verified.
- Whether `Packages/PacenoteCalls` (shared with a host app) should stay Swift: it holds the call plan, lock and AI route
  order that rows D1, D2, D7 and B3 depend on.

---

# Spec of the first Windows slice (slice 1)

Slice 1 is the smallest Windows client that does the whole core loop of Pacenote: record a call, show quiet tips during
it, give the notes after it. It matches the W6 slice 1 of the cross-platform plan. It is verified without a live call
(the development PC has no microphone): the audio source is a file, a loopback of a played file, or both.

## User story

As a Windows user, I want to start a call from the tray, see tips in a small window on top of the meeting, and get notes
when it ends, so that I get the same core help the Mac app gives.

## In scope

| Area | What | Rows |
|---|---|---|
| Shell | Tauri 2 app in `win/`: tray icon with Start call, End call, Open notes folder, Quit; one settings pane | B10, H3 |
| Start | Minimal form: title, project folder, languages, Claude API key (stored in Credential Manager) | D1, D12, H1 |
| Core launch | Shell starts the Python sidecar the way `CallEngine.swift` does: writes `control/start.json`, runs `transcriber.py --from-control`, then `livetips_m0.live ... --tips-out`; stops through `control/stop` | A11, B1 |
| Audio | `audiocap.exe` with the same stdout contract and flags (`--source system`, `--source mic`, `--device`, `--list-inputs`, `--output-running`); plus `--source file` for tests | A1-A4 |
| Transcription | A faster-whisper backend behind the `Whisper` interface, model picked by a simple default (full benchmark is W3) | A7, A8 |
| Tips window | `app/Resources/tips/*` unchanged in WebView2; always on top, no focus steal, hidden from screen share by default, compact mode | B4-B7 |
| Floating strip and hotkeys | Pause, HELP NOW, End; two global shortcuts | B8, B9, B12 |
| After the call | Run `callnotes` and `quality`; a window shows `<stem>.notes.md` and opens the call folder | C1-C3 |
| Data | `%APPDATA%\LiveTips` through one `support_dir()`; same call folder layout | A12, H10 |
| Languages | en and uk strings from `app/Resources/i18n/*.json` | H12 |

## Out of scope for slice 1

Calendar and Up next, auto start, meeting-end detection, preparation (Claude Code, Meeting Sheet), Home and call page,
speaker identification by voice, every integration (Google, Notion, HubSpot, Drive), account and sign-in, organizations,
updater, signing, autostart, onboarding, video recording, presentation and sales modes. The slice runs with an API key and
needs no Pacenote account.

## Interfaces (nothing new is invented)

1. Shell to core: the files named in "How the Mac app is put together", item 1. Slice 1 adds no new protocol.
2. Shell to tips window: the `window.LiveTips` calls (`addItems`, `setStatus`, `addTranscript`, `setSpeakers`, `setPrepDoc`,
   `setPrep`, `setUpNext`) and the `liveTips` action messages (`DEVELOPMENT.md`, section The tips window; `Prompter.swift`).
   The shell tails `<stem>.app.tips.jsonl` and pushes items as `Prompter.swift` does.
3. Audio helper to core: raw 16 kHz mono Float32 little endian on stdout, diagnostics on stderr, a broken pipe ends it quietly.

## Work list (for the Tech lead to split into subtasks)

1. Core portability: the gaps table above (`.exe` lookup, Whisper backend seam, process stop, time zone, `support_dir()`,
   battery check). Tests in `spikes/m0/tests` next to `test_windows_portability.py`. Mac behavior must not change
   (`pytest tools/tests` and the recorder tests stay green).
2. `audiocap.exe`: WASAPI loopback and capture, resampling to 16 kHz mono, the flags above, `--source file`.
3. Whisper backend: faster-whisper class with the `Whisper` interface; a `FakeWhisper`-based test for the pipeline.
4. `win/` skeleton: Tauri 2, tray, sidecar supervisor (start, health from `state/status.json`, stop, restart), Python
   sidecar packaging decision (embeddable Python or PyInstaller), Credential Manager secrets.
5. Tips window host: WebView2 window, `liveTips` bridge, always on top, no activation, display affinity, compact mode;
   run `node app/WebTests/feed.test.js` against the same files.
6. Floating strip, global shortcuts, minimal start form, after-call notes window.
7. Docs: `docs/en` and `docs/uk` section on the Windows client and hardware needs (W4 asks for it); CHANGELOG entry when
   the slice is user-visible.

## Acceptance criteria

- [ ] On Windows 11, Start call from the tray starts the recorder and the tips engine; End call stops both and leaves a
      call folder with the transcript, tips file and `notes.md`, in the same layout as on the Mac.
- [ ] With a synthetic call (two tracks, English and Ukrainian, names Mike and Emily) fed through `--source file`, the
      transcript appears and at least one tip reaches the tips window.
- [ ] The same synthetic call played to the speakers and captured through WASAPI loopback gives a transcript.
- [ ] The tips window stays above a meeting window without taking focus, and is absent from a screen capture
      (checked by a capture test with display affinity on, and present with it off).
- [ ] HELP NOW and pause work by shortcut and by the strip while another app has focus.
- [ ] No audio leaves the PC; only text goes to the AI. No secret is printed, logged or stored outside Credential Manager.
- [ ] Mac checks stay green: `swift build`, `swift run CoreChecks` (when the Mac is on), `pytest tools/tests`, recorder tests.

## Test plan

| Level | What | Where |
|---|---|---|
| Core unit | `support_dir()`, tz, helper lookup, process stop, Whisper interface with `FakeWhisper` | `spikes/m0/tests` |
| Pipeline | synthetic call through `--source file` to transcript and tips, no network (stub provider) | `spikes/m0/tests`, `Fixtures/` |
| Web | `feed.test.js` unchanged; tips window in the background headless shell only (the `CHROME` variable), never a GUI browser | `app/WebTests` |
| Windows | loopback capture of a played file; display affinity capture test; tray and shortcuts by hand on the Windows PC | `win/` |
| Mac regression | the usual gate | existing |

Not verifiable without a live call and a microphone: real microphone devices, echo with speakers, a real meeting app
(Zoom, Teams, Meet). These are listed as "not verified" in the slice result.

## Risks and open questions

- **Always on every virtual desktop:** Windows has no public API to pin a window to all desktops (Mac:
  `canJoinAllSpaces`). Options: accept per-desktop behavior in slice 1, or use the undocumented virtual desktop COM
  interface later. Recommendation: accept and note it.
- **Fullscreen meeting apps:** a topmost window may not draw above an exclusive-fullscreen app (Mac handles it with
  `fullScreenAuxiliary`). Needs a check against Zoom, Teams and Meet fullscreen at W2.
- **Capture exclusion:** `WDA_EXCLUDEFROMCAPTURE` needs Windows 10 2004 or later; older builds show a black box instead.
  Set the minimum Windows version to 10 2004 or 11.
- **Loopback hears everything,** including Pacenote's own sounds and other apps; the Mac tap can exclude processes. Slice 1
  accepts it (Pacenote plays no sound during a call).
- **Hardware:** the dev PC (i7-10700, integrated Intel, no microphone) is one configuration. Slice 1 ships one safe default
  (CPU int8, a model that keeps real-time factor under 1 with margin); the adaptive choice is W3.
- **Where Swift-only logic goes** (rows F4, G1, C10 and others marked Swift logic): not part of slice 1, but slices 4 and 5
  depend on the decision. Recommendation: the Python core or the server, not Rust, so the Mac and Windows shells share it.
- **Open from the plan:** Windows signing choice and payer for the Volya line; minimum published hardware; whether the agent
  team dispatcher moves to Windows before W6.
