# Pacenote parity checklist: Mac app to Windows client

Status: draft 2 (W5, 15 December 2026, main fa27dec4). Draft 1 was PB-171 (04 December 2026). Built from the code of
this repository, not from memory: every row names the file it was read from. Docs only, no product code changed. Draft 2
adds the tasks merged since draft 1; the ones that need no row are listed at the end ("Tasks reviewed without a row").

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

These are small, but slice 1 hits the first three. Checked again on main fa27dec4 (draft 2); the line numbers below are
the ones of fa27dec4. The Status column says where each one stands in the W4 branch `win/w4` (steps 3 to 8, 16.12).

| Gap | Where | Fix | Status (win/w4) |
|---|---|---|---|
| The audio helper is looked up as `bin/audiocap` without `.exe` | `recorder/src/transcriber.py:57` | resolve `audiocap.exe` on Windows | fixed: `BIN` is `bin/audiocap.exe` on Windows; the helper is `win/audiocap` (Rust, WASAPI), built into the installer and copied to `<data>/bin` with the recorder (step 4) |
| Whisper is hard-wired to MLX (`import mlx_whisper`) | `recorder/src/transcriber.py:945` (`class Whisper`); `FakeWhisper` (line 1077) shows the seam | second backend with the same `transcribe` interface (faster-whisper, W3). Not in main: the W3 branch `win/w3` adds only the Windows model choice (`recorder/src/asr_choice.py`, row A26), not the backend class | fixed: `CT2Whisper` (`recorder/src/whisper_fw.py`) under the same `Whisper` rules, picked by `new_whisper` from `asr_choice.rules_for()` |
| Process stop uses `start_new_session` and SIGTERM | `recorder/src/transcriber.py` lines 706, 718, 5955-5961 | `CREATE_NEW_PROCESS_GROUP`, `terminate()`; follow `CLAUDE.md` rules on `os.kill` and `killpg` | open, small: on Windows the prompter is not started (the shell shows tips) and `terminate()` is TerminateProcess; the shell stops the call with `control/stop` and its Job Object ends every child |
| System time zone read from `/etc/localtime` | `recorder/src/transcriber.py:649` (`mac_timezone`) | `tzlocal` or `datetime.now().astimezone().tzinfo` on Windows | fixed: `local_timezone()` reads the registry zone and maps it to IANA (`WIN_ZONES`); an unmapped zone is `null`, as from an older recorder |
| Data folder hard-coded to `~/Library/Application Support/LiveTips` | `recorder/src/semantic.py:859` (`support_dir`, honors `LT_SUPPORT_DIR` since PB-168, Mac default otherwise), `livetips_m0/evidence/store.py:220` (`support_dir`), `livetips_m0/docs_ask.py:810` (`support_dir_default`, PB-193), `livetips_m0/identity.py:149`, `livetips_m0/learning.py:13`, `livetips_m0/routing.py:113` | one `support_dir()` helper that honors `LT_SUPPORT_DIR` and picks `%APPDATA%` on Windows | fixed for Windows by the shell: every listed helper honors `LT_SUPPORT_DIR`, and the shell sets it to `%APPDATA%\<line folder>`; the recorder itself runs from that folder (copied like `CallEngine.verifyCore`) |
| Battery check calls `/usr/bin/pmset` | `livetips_m0/gentle.py` (`on_battery`) | `psutil.sensors_battery()` or skip on Windows | fixed (PB-292): `gentle.on_battery` reads `GetSystemPowerStatus` through ctypes on Windows (`_win_ac_line`, ACLineStatus 0 is battery, unknown is power), like the model choice in `asr_choice.py`; the Mac still asks pmset. Tests: `spikes/m0/tests/test_win_core_texts_pb292.py` |
| `webrtcvad-wheels`, `sherpa-onnx`, `onnxruntime`, `numpy` must have Windows wheels | `app/Resources/python/*.in` | verify in the W2 spike (not verified here) | fixed: `win/component/core.lock` installs all of them from wheels on Windows (W4 step 2b) |
| The transcript header names the Mac ("system default input (headset or Mac)") | `recorder/src/transcriber.py` (header of the live transcript) | a platform word for Windows | fixed (PB-292): `recorder/src/transcriber.py` (`header_mic`, `builtin_mic_word`, `switched_builtin_marker`) names "Windows default input (follows a plugged-in headset)" and "the built-in microphone" on Windows, in the header and the microphone markers, in English and Ukrainian; the Mac text is unchanged. Tests: `spikes/m0/tests/test_win_core_texts_pb292.py` |
| Skill-side launchers are macOS-only | `recorder/bin/lt`, `on-control.sh`, `run.command`, `recorder/launchd/` | not needed: the Windows shell replaces them | n/a |

## Checklist

### A. Audio, recording, transcript

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| A1 | Capture the other side of the call (system sound, no virtual driver) | `app/Helpers/audiocap.swift:237-242` (`CATapDescription`, `AudioHardwareCreateProcessTap`) | macOS API (Core Audio tap, macOS 14.2+) | WASAPI loopback on the default render device, in a small `audiocap.exe` with the same stdout contract. Done in `win/audiocap` (W4 step 4); silence is filled with zeros, since loopback gives no data while nothing plays; `PN_LOOPBACK_DEVICE` picks another output | 1 |
| A2 | Capture the user's microphone, follows device changes | `app/Helpers/audiocap.swift` (`--source mic`, `--device builtin` or `uid:`) | macOS API | WASAPI capture endpoint; same flags. Done in `win/audiocap`: the default input is followed (checked every second), `builtin` is the input that is not on USB or Bluetooth and not a headset | 1 |
| A3 | List inputs for the Mic menu; "is the output running" probe | `recorder/src/transcriber.py:5128-5133`, `3638-3640` (`--list-inputs`, `--output-running`) | macOS API (helper) + core | same two flags in `audiocap.exe`. Done: `--output-running` is 1 while an app has an active stream on the default output | 1 |
| A4 | Audio source as an abstraction (mic, loopback, file) for tests and CI | not in code yet; `recorder/src/fromfile.py` transcribes a finished WAV only | core (new) | a WAV fed into the same pipe in real time. Done in `audiocap.exe` as `--file <wav>` or `PN_AUDIO_FILE_MIC` / `PN_AUDIO_FILE_SYSTEM` (with `PN_AUDIO_EPOCH_FILE` a restart resumes at the right place) | 1 |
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
| A13 | Speaker identification by voice (sherpa-onnx embeddings) | `recorder/src/transcriber.py:3648-3760`, `recorder/bin/install-voices.sh`, `app/Resources/python/voices.in` | core | as is (wheel to verify) Done in `win/app` (W12): the shell installs the voice model with a pinned SHA-256 (`win/component/voices.json`, `setup.rs`, an extra that calls never wait for), the recorder runs its sherpa-onnx speakers as is (sherpa-onnx is in `core.lock`). | 3 |
| A14 | Speaker names on the call page; Rewrite notes | `LiveTipsCore/CallSpeakers.swift`, `MeetSpeakers.swift`, `LiveTips/NotesRewrite.swift`, `SheetPeopleView.swift` | Swift logic + Swift UI | web UI over the core Names on the call page are done in `win/app` (W12): `src-tauri/src/speakers.rs` pushes `<stem>.speakers.json` to the tips page on every change, the page's names go back as `speaker_<id>` settings; Rewrite notes and the people sheet are not. | 3 |
| A15 | Standby: open the window first, start on `control/go`; on a meeting the PM's speech starts it (PB-268: start request `meeting_event`, `meeting_app`; the Windows client must send them too) | `recorder/src/transcriber.py` (docstring, `standby`) | core | as is | 2 |
| A16 | Continue an ended call (resume the same transcript) | `transcriber.py:1092-1207` (`resume_target`, `begin_resume`), `LiveTips/CallEngineContinue.swift`, `LiveTipsCore/ResumableCallCore.swift` | core + Swift logic | later, after the base flow | 3 |
| A17 | Transcribe a recording (file or link); it runs in the call languages, not the interface language (PB-173) | `LiveTips/TranscribeWindow.swift`, `LiveTipsCore/TranscribeLanguages.swift` (PB-173), `recorder/src/fromfile.py`, `fetchlink.py`, `rules/transcribe.yaml` | core + Swift UI + Swift logic (small) | file dialog, yt-dlp as on Mac; the language rule is a few lines, re-done in the shell or the core | 3 |
| A18 | Video recording of the call (screen or one window, mixed sound, H.264 or HEVC) | `LiveTips/CallRecorder.swift:511,519,588,623` (`SCStream`, `AVAssetWriter`, `AVCaptureSession`) | macOS API (ScreenCaptureKit, AVFoundation) | Windows Graphics Capture + WASAPI + Media Foundation or ffmpeg | 7 |
| A19 | What to record picker (macOS: the system window picker first, the list as fallback; PB-186), frame around the chosen window | `LiveTips/RecordingPicker.swift` (`NSPanel`, level `.screenSaver`, `sharingType .none`) | macOS API | Tauri overlay window with capture exclusion | 7 |
| A20 | Recording settings, consent, recording line on the call page | `LiveTips/RecordingSettingsPane.swift`, `RecordingRow.swift`, `LiveTipsCore/RecordingCore.swift`, `CallConsent.swift`, `rules/recording.yaml` | Swift logic + Swift UI | web UI | 7 |
| A20a | Play on the call page and a colleague's opened recording play in Pacenote's own window, never in the default app (PB-122-int-H) | `LiveTips/RecordingPlayer.swift` (`AVPlayer`, `AVPlayerView`), `LiveTipsCore/RecordingPlayback.swift` | macOS API (AVKit) | the Tauri player window or the system webview media element, same rule: no handoff to another app | 2 |
| A21 | Copy of the recording to the user's Google Drive | `LiveTips/DriveRecordings.swift`, `LiveTipsCore/DriveCore.swift` | Swift logic + Swift UI | web UI; Google part moves with slice 4 | 4 |
| A22 | End call ends the call at once: the transcription tail runs in the background, yields to a live call, and a quit's leftover is finished at launch (PB-262) | `recorder/src/transcriber.py` (`tail_begin`, `TailRun`, `finish_tails`, `--finish-tails`), `LiveTipsCore/CallTail.swift`, `CallEngine.swift` (`afterTail`, `finishOrphan`, `finishLeftTails`) | core + Swift logic | shell ends the call on `stopped` + `finishing`, runs `--finish-tails` at launch | 1 |
| A23 | "Can't hear the other side": call audio that is pure digital silence for 45 s while the sound output is in use is reported as `call_audio` in `status.json`, in standby too; standby keeps 30 s of speech toward the automatic start (PB-245) | `recorder/src/transcriber.py:4409` (`call_audio_state`), `7273-7286`; `app/Resources/tips/feed.js`; `rules/recording.yaml` | core + web | as is; needs `--output-running` in `audiocap.exe` (row A3) | 1 |
| A24 | Whisper hallucination filters: closing phrases on silence or noise (PB-246) and subtitle credits such as "Thanks for watching" (PB-275) are dropped and counted per call | `recorder/src/transcriber.py:364-425` (`is_credit`), `486` (`count_stop_drop`); `rules/asr_filters.yaml` (`subtitle_credits`, `silence_family_rms`) | core | as is; the thresholds use the decoder's no-speech value, so check them again with the faster-whisper backend | 1 |
| A25 | End call always closes the call, also when the recorder died while the speech model loaded (PB-172) | `LiveTipsCore/DeadCall.swift`, `LiveTips/CallEngine.swift`, `MenuBar.swift` | Swift logic | the shell's sidecar supervisor treats a dead recorder process as an ended call | 1 |
| A26 | Speech model choice on Windows from a first-run benchmark (W3): the same pick, per-call measure and backlog rules as on the Mac (row A7), with a Windows model list | `recorder/src/asr_choice.py` (`RULES_WIN`, `bench_win`, `rules_for`), `rules/asr.yaml` section `windows`; branch `win/w3`, not in main fa27dec4 | core | faster-whisper on CPU int8; live model Small (the only live model and the quality floor, `max_wer` en 3 %, uk 8 %; a lighter one is never taken), Medium for a recording transcribed from a file (`file_model`); the benchmark clips are spoken by the built-in speech synthesis (System.Speech, offline), as `say` does on the Mac | 1 |

### B. Live tips

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| B1 | Tips engine: events, classify, tip, diet, window file; tips do not repeat or go stale (PB-248) | `livetips_m0/engine.py`, `live.py`, `signals.py`, `topic_gate.py`, `situation.py`, `prompt.py`, `rules.py`, `tip_filter.py` (PB-248); `rules/triggers.yaml`, `diet.yaml`, `priorities.yaml`, `risks.yaml` | core | as is | 1 |
| B2 | Model providers: Claude API, OpenAI, Gemini, ChatGPT account | `livetips_m0/providers.py`, `openai_provider.py`, `gemini_provider.py`, `codex_provider.py` | core | as is; slice 1 needs the Claude API key only | 1 |
| B3 | AI routes and the automatic switch between them | `livetips_m0/routing.py`; `LiveTips/AIRoute.swift`, `LiveTipsCore/AIChain.swift`, `AIRouteAdapter.swift`, `AICredit.swift`, `Packages/PacenoteCalls/.../CallAIRoutes.swift` | core + Swift logic (twin) | core copy only; one route in slice 1 | 1 |
| B4 | Tips window (hero card, Earlier, agenda, On me, transcript, brief, compact mode) | `app/Resources/tips/index.html`, `tips.js`, `feed.js`, `speakers.js`, `tips.css`, `tokens.css`; tests `app/WebTests/feed.test.js` | web | WebView2, same files and same test Done in `win/app` (W4 step 6; PB-294: controls Windows cannot serve are hidden through `LT_PREFS.unsupported`, checked by `tips-window.test.js`; the Rust tests passed in the Windows gate before the merge with main of 18.12 (53 passed, 0 failed, 3 live tests ignored), not re-run after it yet; not yet run on a live Windows call): staged from `app/Resources/tips` with its fonts into `public/` by `stage-core.mjs`, one source. | 1 |
| B5 | Tips window host and bridge (`addItems`, `setStatus`, ..., actions back) | `LiveTips/Prompter.swift:108-109,159` (`WKWebView`, handler `liveTips`), `handleAction` (~1125-1190) | Swift UI + macOS API | Tauri window; `window.LiveTips` bridge re-implemented over Tauri `invoke` and events Done (W4 step 6): an initialization script keeps the page's `webkit.messageHandlers.liveTips` name over `pn_tips_action`; the shell feeds setStatus, addItems, addTranscript and setTranscript from the call's files every 0.5 s, queued until `ready`. End call, mute, HELP NOW and typed questions work; PB-294 adds ratings, Shorter, agenda and On me changes, speaker names and thread questions (written to the call's inbox as on the Mac); the meeting-end question (Keep recording, Stop now) is wired since D10 and shown; the Correct context button is hidden with the brief strip (it is drawn there), the typed `/context` correction is wired since W7 (button: follow-up PB-312); the controls Windows cannot serve are hidden (`LT_PREFS.unsupported`), and an action with nothing behind it is logged to `logs/window.log`. A card edit stays on the page only (not written to `<stem>.edits.jsonl` yet). Not yet run on a live Windows call. | 1 |
| B6 | Always on top, on every desktop, never steals focus | `Prompter.swift:871,1462-1463,1511-1517` (`level .floating`, `canJoinAllSpaces`, `nonactivatingPanel`); `FloatingCallControls.swift:19-25` | macOS API (NSPanel) | Tauri `always_on_top`, no focus, `WS_EX_NOACTIVATE`; pinning to every virtual desktop has no public API (risk, see end) Partly done (W4 step 6, W5): on top, out of the taskbar, hidden from screen capture (`content_protected`) opened at the top right of the work area like the Mac panel (`tips::panel_spot`) and shown without activation (`focused(false)`, `SW_SHOWNOACTIVATE`; a click still gives it the focus for a typed question, like the Mac's nonactivating panel); every desktop not yet (no public API). | 1 |
| B7 | Hidden from screen share ("stealth"), default on | `Prompter.swift:555,1419-1420,1466`; `FloatingCallControls.swift:53`; `LiveTipsCore/Settings.swift:339` (`stealthDefault`) | macOS API (`sharingType`) | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` (Windows 10 2004 and later) | 1 |
| B8 | Floating call strip: pause, HELP NOW, end, grip to move | `LiveTips/FloatingCallControls.swift`, `StripGripView.swift`, `LiveTipsCore/FloatingStripPlacement.swift` | Swift UI + macOS API | small Tauri window, same placement rules re-done in the shell Done (W7, `strip.rs`, `src/strip.ts`, `strip.html`): a 52 px high row on top (Windows gives a framed window at least 136 px of width, so not a 52 px column) during a call with a grip, Show tips, pause (inbox `tips_paused` as the Mac strip), HELP NOW and the microphone (through the tips page as the shortcuts), End; hidden from capture, never takes the focus (WS_EX_NOACTIVATE); place kept in `state/strip.json`, pulled back only when off every display (FloatingStripPlacement ported). No setting to turn it off yet. | 1 |
| B9 | Global shortcuts (HELP NOW, pause), changeable | `LiveTips/HotKeys.swift:133` (`RegisterEventHotKey`, Control-Option-H and -P) | macOS API (Carbon) | `RegisterHotKey` via Tauri global shortcut; Windows default combo to choose Done (W5, `hotkeys.rs`): Ctrl+Alt+H, P and M (HELP NOW, pause, microphone), registered only while a call runs; each calls the tips page as the Mac menu does, the page names the keys (`LT_PREFS.keys`). Changeable (W7): Settings > Call shortcuts, saved in `state/shortcuts.json`, checked (a modifier, no two actions on one combination, not held by another app: tried with Windows), registered again at once during a call; the tips page gets them through `LT_PREFS.keys` and `LiveTips.setKeys`. | 1 |
| B10 | Menu bar item and panel (status, spending, Start call) | `LiveTips/MenuBar.swift:12,90` (`NSStatusItem`), `MenuBarPanel.swift` | macOS API | Tauri tray icon + popup window | 1 |
| B11 | Tip card popup placement | `Prompter.swift:1511-1594` (`TipCardPanel`), `LiveTipsCore/TipCardPlacement.swift` | macOS API + Swift logic | second Tauri window | 2 |
| B12 | Tip actions: HELP NOW, pause tips, rate, shorter, "said", correct context; the confirm strip (End call, End and start, Remove, Cancel) has its own action name, apart from the typed question (PB-194) | `Prompter.swift` `handleAction` cases (`help`, `shorter`, `said`, `rate`, `correct-context`, `liveprep`); `app/Resources/tips/tips.js` | Swift UI | shell forwards to `inbox` and `control` files as Swift does; keep the action names of `tips.js` as they are Done (W4 step 6, W5, W7): end call, mute, HELP NOW, typed questions and every `setting` message (pause, languages, who is who) go to the inbox as Prompter.swift writes them; rate and said as `tip_feedback`, shorter as a typed ask, correct context as `context_correction` followed by `context_restore_agenda` (no live prep on Windows; only typed `/context`, the button is hidden with the brief strip, PB-312). Not yet: EditLog (ratings kept for learning), `liveprep`. | 1 |
| B13 | Tip frequency, agreement check, languages, tips on or off | `LiveTipsCore/Settings.swift`, `LiveTips/CallSettings.swift`, `CallEngine.swift:44-50` | Swift logic + Swift UI | small settings pane writing the same `config.json` | 1 |
| B14 | Agenda and commitments register (open items, tick); an agenda item changes state at most once per 2 minutes and is marked discussed only with proof in the transcript, a list item opens into its points with "k of n" (PB-253) | `livetips_m0/agenda.py`, `commitments.py`; `app/Resources/tips/feed.js` (agenda window, PB-253-D); `LiveTipsCore/Commitments.swift`; `LiveTips/Register.swift`; `rules/agenda.yaml`, `commitments.yaml` | core (writes) + Swift logic twin (reads) | core writes it in slice 1; the view in slice 3 | 3 |
| B15 | Live preparation during a call (Prepare now / again) | `LiveTips/LivePrep.swift`, `rules/live_prep.yaml` | Swift UI | web UI | 2 |
| B16 | Project memory in live tips (GraphRAG, local evidence store); the project index retries with backoff and names a plain cause (PB-191) | `livetips_m0/evidence/`, `embed_server.py` (bge-m3 int8, ONNX), `LiveTipsCore/Evidence*.swift`, `IndexRetry.swift` (PB-191), `LiveTips/EvidenceService.swift`, `IndexService.swift`, `LocalAI.swift` | core + Swift logic | ONNX runs on Windows CPU; idle check `EvidenceService.swift:748` uses `CGEventSource` (macOS API), Windows `GetLastInputInfo` Local AI rows (W12): `livetips_m0/local_ai.py` reports the engine, the backend by hardware (ONNX Runtime providers; CPU runs today, a CUDA, DirectML or OpenVINO provider is named), threads and whether the bge-m3 model is there; Settings > Local AI (`src/localai.tsx`). Installing the model and the project memory are not. | 3 |
| B17 | Sales mode: qualification tracker, sales tips, answer cards | `livetips_m0/sales.py`, `LiveTipsCore/SalesMethod.swift`, `SalesScore.swift`, `AnswerCardsCore.swift`, `LiveTips/Sales.swift` | core + Swift logic | web UI | 7 |
| B18 | Presentation mode: deck, slides, outline, time advice | `transcriber.py:1941` (`Outline`), `2209` (`Slides`); `LiveTips/Deck.swift`, `Talk.swift`; `LiveTipsCore/Presentation.swift` | core + Swift UI | web UI | 7 |
| B19 | Slide sync from a running Keynote or PowerPoint | `LiveTips/SlideSync.swift:20-37` (`NSAppleScript`, `NSAppleEventsUsageDescription`) | macOS API (AppleScript automation) | PowerPoint through COM; Keynote has no Windows version | 7 |
| B20 | Rehearsal of a presentation; a recorded rehearsal writes nothing to the registers, project memory or the next preparation's sources, its debrief is kept as lessons (PB-247) | `livetips_m0/rehearse.py`, `rehearsal_memory.py`, `rehearsal_cleanup.py` (PB-247), `LiveTips/Rehearsal.swift`, `rules/rehearsal.yaml` | core + Swift UI | web UI; the PB-247 part is core, as is | 7 |
| B21 | Prepared cards of the Meeting Sheet in the call: an "ask now" or red-line card fires on meaning with Local AI, exact words stay the fallback (PB-258-T2); one fact card per agenda point (PB-258-T3); bge-m3 timeouts never switch matching off (PB-258-T1) | `recorder/src/transcriber.py:2009` (`Cards`), `2188` (fire by meaning), `4166` (`_match_cards`), `recorder/src/semantic.py`; `livetips_m0/sheet/derive.py`, `sheet/build.py`, `rules/meeting-sheet.yaml` | core | as is; bge-m3 runs on ONNX on the CPU (row B16) | 2 |
| B22 | HELP NOW gives a holding line at once while the answer is made (PB-176); the ANSWER card follows the call language, also when the source is in another one (PB-169) | `livetips_m0/engine.py`, `situation.py`, `say_lang.py` (PB-169); `rules/diet.yaml`, `rules/tip_schema.json`; `app/Resources/tips/feed.js`, `tips.js`, `tips.css` | core + web | as is | 1 |
| B23 | Questions tab: a typed question gets its own thread, a preliminary answer then the checked one, sources you can open, follow-ups in the thread (PB-179) | `livetips_m0/engine.py:213` (`threads_path`, `<stem>.app.threads.jsonl`); `app/Resources/tips/feed.js:270` (`thread_ref`), `tips.js`; `LiveTipsCore/ThreadsCore.swift` (`ThreadInbox`, the inbox line), `LiveTips/Prompter.swift:59,183` (tails the threads file); skill side `recorder/bin/read_delta.py`, `rules/tip_schema.json` | core + web + Swift logic (small) | the shell writes the same thread line to the inbox and pushes `<stem>.app.threads.jsonl` to the window, as `Prompter.swift` does | 1 |
| B24 | A prepared fact the call contradicts is marked contested: one tip says so with a sentence to say, and no later tip, answer or card repeats it (PB-251) | `livetips_m0/contested.py`, `engine.py:232-237`, `prompt.py`; `rules/diet.yaml` | core | as is | 2 |
| B25 | Time coach on the real time budget: planned time from the Meeting Sheet, a said line ("we have 20 minutes"), the calendar, then the setting; owner and date card at 60-70 % (PB-253-C) | `livetips_m0/time_budget.py` (`Budget`, `planned_minutes`, `said_end_s`), `engine.py` | core | as is | 2 |
| B26 | Call modes by call type (full, listener, quiet; the type kept per series, reset in the window) | `livetips_m0/call_mode.py`, `engine.py` (`_mode_gate`), `rules/meeting.yaml > call_modes`; `tips.js` menu; `LiveTipsCore/CallModeDefaults.swift`, `MenuBar.swift` (`call_kind`), `Prompter.swift` | core + web + Swift logic | core and web as is; the shell keeps the series pick and sends `call_kind` as Swift does | 1 |

### C. After the call

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| C1 | Full call notes written once after the call; on Claude they stay on Sonnet, the after-call model picker is gone (PB-126) | `livetips_m0/callnotes.py`; `CallEngine.swift:839,996`; `rules/notes.yaml`; default in `LiveTipsCore/Settings.swift` (PB-126) | core | shell runs `python -m livetips_m0.callnotes` as the Mac app does Done (W4 step 7): after a call that ended normally, with a key, on Sonnet; `logs/notes.log`. Project config, evidence and agreements arguments not yet (no projects on Windows). | 1 |
| C2 | End-of-call flow: summary line, notes, local quality numbers | `CallEngine.swift:1434` (`livetips_m0.quality`), `livetips_m0/quality.py`, `LiveTips/AfterCall.swift` | core + Swift UI | minimal "call ended, notes ready" view; the rest in slice 3 Done (W5): `livetips_m0.quality --write` after a call that ended normally (no `--said`: no bge-m3 server on Windows yet), the main window shows minutes, lines, tips and HELP NOW. | 1 |
| C3 | Notes view and export of notes | `LiveTips/CallExport.swift`, `CallPage.swift` | Swift UI | show `<stem>.notes.md` in a window, open folder Done (W5): Open folder (Explorer with the transcript selected) and the tray's Open last call folder; only the last call's files, the window never passes a path. PB-295: the notes are drawn inside the window from `pn_call_notes` (an id from `pn_calls_list`, no path from the page), recent calls on Home; written with tests, but the tests and a live window have not been run yet. Export not yet. W7: the notes view is `win/app/src/notes.tsx`, for the last call (after it ends) and for earlier calls (Home); Copy (the Markdown to the clipboard) and Save as Markdown (`pn_notes_save`: the shell reads the notes by id and writes them where the Windows Save dialog says; the page sends no path and no text), as the Mac export's `.md` format; vitest covers it. The Mac's other export formats (Word, Google Doc, Notion, choice of sections) not yet. | 1 |
| C4 | Quality judge (post-call, queued, never during a call); with `qualityEveryCall` every owner call of 5 minutes or more, a night queue (01:00 to 06:00) over the cap, "used tip" check, weekly summary `state/quality-weekly.json` (PB-257) | `livetips_m0/quality_judge.py`, `judge.py`, `quality.py`, `quality_weekly.py` (PB-257), `rules/quality.yaml`, `LiveTipsCore/QualityJudge.swift`, `CallEngine.swift:1321,1414` | core + Swift logic | later; the night queue is timed in `CallEngine.swift`, so the shell needs its own timer | 3 |
| C5 | Follow-up email draft | `livetips_m0/followup.py`, `rules/followup.yaml`; opens in Mail on Mac | core + macOS API (Mail handoff) | `mailto:` or copy W10: Follow-up tab of the call page runs `livetips_m0.followup` with the line's key (`pn_call_followup`), the draft is edited in the window, Copy, Open in mail (`pn_open_mail`: a `mailto:` link the shell builds, a body over about 1900 characters is copied and only the subject goes in the link). Revise by instruction and lessons not yet. | 3 |
| C6 | Call memory: ask in plain words over one project's transcripts; folder search finds a finished call and its summary (PB-195) | `livetips_m0/memory.py`, `LiveTips/Memory.swift`, `IndexService.swift`, `LiveTipsCore/IndexWatch.swift`, `Projects.swift` | core + Swift UI | web UI W10: Search the calls on Home is the call memory's word match without AI (`livetips_m0.call_history search`, reusing `memory.word_passages`: transcripts and notes, rehearsals left out), `pn_calls_search`. Ask in plain words (Claude) and the project index not yet. | 3 |
| C7 | Learning from the user's corrections | `livetips_m0/learning.py:13`, `LiveTipsCore/Learning.swift`, `LiveTips/EditLog.swift`, `rules/learning.yaml` | core + Swift logic (twin) | needs the `support_dir()` fix from the gaps table | 3 |
| C8 | Notion page of the call, decisions, risks | `livetips_m0/wrapup_notion.py`, `decision_notion.py`, `risk_notion.py`, `LiveTips/NotionDecisions.swift`, `NotionTargets.swift` | core + Swift UI | core as is; needs the Notion token from the shell | 4 |
| C9 | Google Meet record read after the call | `LiveTips/MeetAfterCall.swift`, `rules/voices.yaml` (meet) | Swift UI + Swift logic | after Google (slice 4) | 4 |
| C10 | Sync of the call to the Pacenote server | `LiveTips/CallSyncService.swift`, `LiveTipsCore/CallSyncCore.swift`, `ServerSyncRow.swift` | Swift logic + Swift UI | needs an HTTP client in the core or shell; first decide where server calls live | 5 |
| C11 | Delete a call everywhere | `docs/specs/PB-6-delete-call-everywhere.md`, `LiveTips/CallPage.swift` | Swift UI + Swift logic | with the call page | 3 |
| C12 | Export of a Meeting Sheet (Markdown, PDF via WebKit, Word, Google Doc) | `LiveTips/MeetingSheetExport.swift` | macOS API (WebKit PDF) + Swift UI | WebView2 `PrintToPdf`; Word through the core | 3 |
| C13 | Call analysis: a call scored against a standard per team type (presets), shown on the call page; the lead's view in the Team tab (call rows, Analysis tab, average score by person) and Settings > Team, with share levels and revoke (PB-15) | `livetips_m0/call_analysis.py` (run as `python -m livetips_m0.call_analysis --ask`), `rules/call-analysis.yaml`; `LiveTipsCore/CallAnalysis*.swift`, `TeamCallAnalysis.swift`, `TeamAnalysisAverages.swift`; `LiveTips/CallAnalysisService.swift:192`, `CallAnalysisSectionView.swift`, `CallAnalysisNoticeViews.swift`, `TeamTab.swift` | core + Swift logic + Swift UI | the scoring one-shot runs as is; the job, the sync to the server and the views are Swift: re-home the logic, web UI | 3 (own analysis), 5 (lead's view) |
| C14 | Call notes checked against the transcript: each decision, action item (PB-256) and promise (PB-259) is looked up by its quote and moved to Unclear when not found; relative days become dates, owners become a named person, "us" or "them" | `livetips_m0/notes_check.py`, `callnotes.py`, `commitments.py`, `wrapup_notion.py`; `rules/notes.yaml`; reader `LiveTipsCore/MeetingNotes.swift` | core | as is | 1 |

### D. Prepare, calendar, start

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| D1 | Start call form: project, audience, type, languages; remembered per regular meeting; the languages picked in the tips window are the project's next default (PB-266) | `LiveTips/CallSetup.swift`, `HomeData.swift`, `LiveTipsCore/CallLanguageDefaults.swift`, `Packages/PacenoteCalls/.../CallStartPlan.swift`, `CallSession.swift`, `CallHost.swift` | Swift UI + Swift logic | slice 1 has a minimal form (title, project folder, languages); the full form in slice 2 | 1 |
| D2 | One call at a time per meeting (lock across host apps) | `Packages/PacenoteCalls/.../MeetingCallLock.swift` | Swift logic (file lock) | core `filelock.py`, same folder name | 2 |
| D3 | Prepare through Claude Code (`claude -p`, Opus); a failed preparation names the real missing piece (PB-192) | `LiveTips/PrepRunner.swift`, `SheetRunner.swift`, `AccountLogin.swift`, `LiveTipsCore/PrepFailure.swift` (PB-192), `livetips_m0/pn_mcp.py` | Swift UI + Swift logic + core | the Claude CLI exists for Windows; drive it from the shell; the failure classifier is Swift, re-home it. W8 (first piece): Prepare in Start call runs the Mac's Claude API way without Claude Code (`livetips_m0.apiprep`) through the new core module `livetips_m0/prepcall.py` (`prepare` builds the Mac's packed request for one project folder and the base `live/<date>-<slug>/prep-<date-time>-<slug>`; `adopt` copies the chosen preparation next to the call's transcript, CallEngine.adoptPrep), started by `win/app/src-tauri/src/prep.rs` with the Credential Manager key in the child's environment (`CLAUDE_API`); the skill's `references/sweep.md`, `speech.md`, `talk.md` ship with the core. Not yet: Claude Code and the other AIs, the route switch, the failure classifier, `lt digest` and `lt prep-check` (no `lt` on Windows), project config and registry | 2 |
| D4 | Prepare through the API key, a ChatGPT account, or a local model | `livetips_m0/apiprep.py`, `codexprep.py`, `localprep.py`, `LiveTipsCore/CodexCLI.swift`, `LiveTips/LocalLLM.swift` (Ollama) | core + Swift UI | Ollama and Codex CLI exist for Windows | 4 |
| D5 | Meeting Sheet (quick and expert, sources, readiness, research a site) | `livetips_m0/sheet/`, `LiveTips/MeetingSheet*.swift`, `SheetRunner.swift`, `SheetSiteResearch.swift`, `LiveTipsCore/MeetingSheet*.swift`, `SheetPipeline.swift`, `rules/meeting-sheet.yaml` | core + Swift UI + Swift logic | web UI over the `sheet` sidecar; a plain Prepare sends `"reuse": true` (PB-174) and a `reused` result writes no new snapshot, ledger line or build telemetry; in the hour before a prepared call the client asks `sheet sameday` every 5 minutes (PB-249, Mac: `SheetReminder.catchUpSameDay`) | 2 |
| D6 | Brief, freshness, read and correct the preparation | `LiveTips/PrepDoc.swift`, `Freshness.swift`, `Packages/PacenoteCalls/.../BriefFreshness.swift`, `rules/freshness.json` | Swift logic + Swift UI | web UI. W8: the brief is shown read only in Start call (`win/app/src/prepare.tsx`, the window's own markdown renderer, no HTML) and joins the call started with the same title (`src/prep.ts`); freshness, edits and Prepare again with a refresh are not there yet | 2 |
| D7 | Calendars (all accounts, read only) | `LiveTips/CalendarService.swift:78,107` (`EKEventStore`, `requestFullAccessToEvents`), `Packages/PacenoteCalls/.../CallCalendar.swift` | macOS API (EventKit) | no system calendar API for Google or Microsoft accounts: Google Calendar API (slice 4 code; PB-210: the Mac onboarding offer asks for read-only calendar scopes only, `GoogleCalendarOffer`) and Microsoft Graph, own sign-in; PB-209: Home names why it is empty after the Mac calendar is connected (`LiveTipsCore/CalendarEmpty.swift`, `CalendarService.swift`, `HomeWindow.swift`): the causes are EventKit ones, Windows needs its own list (no sign-in, scope refused, no calendar ticked) | 2 |
| D8 | Up next: upcoming calls, prepared ahead; a past scheduled call without a recording leaves the list 2 hours after its end (PB-197) | `LiveTips/UpNext.swift`, `LiveTipsCore/UpNextWindow.swift` | Swift UI + Swift logic | web UI | 2 |
| D9 | Suggest starting tips when a call begins (meeting app on + calendar) | `LiveTips/AutoStart.swift` (CoreAudio, `UNUserNotificationCenter`) | macOS API | WASAPI session enumeration (another process holds the mic) + Windows toast. Done (W9, without the calendar half): with no call, every 20 s the shell (`win/app/src-tauri/src/meeting.rs`) reads the holders (`audiocap.exe sessions`, the D10 list); a meeting app by exe name (`Zoom.exe`, `ms-teams.exe`, `Teams.exe`) gives one offer per process: a toast (`tauri-plugin-notification`) "Zoom is using the microphone" and a Home banner with Start tips (names an untitled call "Zoom meeting") and Not now; Settings > Meetings > "Suggest starting tips when a meeting app takes the microphone" (on by default, `state/meeting.json`); it never records by itself. A browser (`msedge.exe`, `chrome.exe`, `firefox.exe`) offers nothing until the calendar half (D7) can tell a Meet call; the offer has no event title; a click on the toast does not bring the window back yet (the plugin has no click callback on desktop) | 2 |
| D10 | Hanging up ends the call (another app released the mic); since PB-269 only when the system sound has also been quiet for 60 s (a webinar holds no microphone), and the macOS speech service is not a meeting app | `LiveTips/MeetingEndWatch.swift` (`kAudioHardwarePropertyProcessObjectList`), `LiveTipsCore/MeetingEndPolicy.swift` (PB-269), `Status.swift` | macOS API + Swift logic | Done (W9): holders = every active capture endpoint, `IAudioSessionManager2` sessions in state Active, the session's process named by `QueryFullProcessImageNameW` (`audiocap.exe sessions` in `win/audiocap`, the system sounds session and audiocap itself left out); the shell writes them to `state/mic-holders.json` every 2 s during a call, without Pacenote's own processes (anything run from the line's folder or the shell's folder), a failed enumeration as `null` (counts as held). The PB-269 rule (held 10 s, released 4 s, ask 5 s, quiet 60 s from `status.json` `call_silent_s`, unknown = held or playing) is `recorder/src/meeting_end.py`, a pure stepper with the CoreChecks cases ported to pytest (`spikes/m0/tests/test_meeting_end_d10.py`); the recorder runs it, puts the ask into `status.json` `meeting_end` `{"left": n}`, which the shell gives the tips page's meet-end banner (`LiveTips.setMeetEnd`) plus one toast, and stops itself with `end_reason` `meeting_end`; Keep recording and Stop now come back as `control/meetend`. Windows' own listeners never count (`meeting_end.SYSTEM_LISTENERS`: voice access, speech runtime, audiodg, search, live captions). Settings > Meetings > "Stop the call when the meeting ends" (on by default). The Mac keeps its Swift policy (the recorder sees no holders file there); a muted Zoom or Teams holding its capture stream is to confirm on a real call | 2 |
| D11 | Open the meeting in the right place (Chrome profile, Meet app, Teams, Zoom) | `LiveTips/MeetingLauncher.swift`, `LiveTipsCore/MeetingLaunch.swift` (bundle ids `us.zoom.xos`, `com.microsoft.teams2`) | macOS API + Swift logic | registry app paths and URL handlers (`zoommtg:`, `msteams:`) | 2 |
| D12 | Projects: folder per project, New project wizard, keys; the projects folder is made by itself (`~/work` if it exists, else `~/Pacenote Projects`) and Prepare brief with no project offers to make one (PB-208) | `LiveTipsCore/Projects.swift`, `ProjectSetup.swift` (PB-208), `ProjectKey.swift`, `LiveTips/ProjectWizard.swift`, `Onboarding.swift`, `MeetingSheetPrep.swift` | Swift logic + Swift UI | slice 1: pick a folder, same default under the user's profile folder; wizard in slice 2 | 2 |
| D13 | Call series (hand-made) and series picker | `LiveTipsCore/CallSeries.swift`, `LiveTips/CallSeriesPicker.swift`, `Volya/VolyaSeries.swift` | Swift logic + Swift UI | web UI | 3 |
| D14 | Move a call to another project | `LiveTipsCore/CallReassign.swift`, `LiveTips/CallReassignService.swift`, `CallReassignUI.swift` | Swift logic + Swift UI | web UI | 3 |
| D15 | Links: `pacenote://call/<id>`, `invite/<id>`, `start?...` | `LiveTipsCore/CallLink.swift`, `StartLink.swift`; `LiveTips/MenuBar.swift:24-27` | macOS API (URL scheme) + Swift logic | registry protocol handler + single instance | 3 |
| D16 | Ask center and notices instead of system alerts | `LiveTips/NoticeCenter.swift`, `AskCenter.swift`, `LiveTipsCore/Notices.swift`, `Asks.swift` | Swift UI + Swift logic | in-app notices; Windows toast for background ones | 2 |
| D17 | Call preflight: tips modules missing gives a record-and-transcript call with Fix; engine stop and failed notes notices (PB-190) | `LiveTipsCore/SetupPlan.swift` (CallReadiness), `LiveTips/CallEngine.swift`, `CallReadyBanner.swift`, `MenuBar.swift` | Swift logic + Swift UI | same verdict from the core probe on Windows; web UI | 3 |

### E. Home, history, insights

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| E1 | Home: what is next, am I ready, banners | `LiveTips/HomeWindow.swift`, `HomeLayout.swift`, `HomeNav.swift`, `HomeInsights.swift`, `CallReadyBanner.swift` | Swift UI | web UI W10: Home has Start call, the recent calls (every row opens its call page), This week and Search the calls (`win/app/src/search.tsx`); what is next, am I ready and the banners not yet (they need the calendar and projects). | 3 |
| E2 | Call page (summary, transcript, follow-up tabs), edit row by row | `LiveTips/CallPage.swift`, `CallPageEdit.swift`, `CallPageLayout.swift`, `UpcomingCallPage.swift` | Swift UI | web UI W10: `win/app/src/callpage.tsx` with Summary (local numbers and notes), Transcript (with a word filter), Tips shown and Follow-up tabs, Open folder of this call (`pn_open_call` with the call id). The data comes from the core (`livetips_m0.call_history page`, `pn_call_page`), the page names the call by its id only. Edit row by row and the upcoming call page not yet. | 3 |
| E3 | Statistics, This week, usage | `LiveTips/StatsScreen.swift`, `HomeStats.swift`, `WeekSummary.swift`, `CallStats.swift` (the one source of call numbers) | Swift UI + Swift logic | web UI W10: This week on Home (calls, minutes and tips of the last 7 days, from the recent list and `<stem>.quality.json`, `weekStats` in `win/app/src/history.ts`); the Statistics screen and usage not yet. | 3 |
| E4 | Tracker and On you (tasks, decisions, risks) | `LiveTips/Tracker.swift`, `OnYouView.swift`, `NotionTasks.swift`, `HubSpotTasks.swift`, `LiveTipsCore/CRMTasks.swift`, `NotionTasksCore.swift` | Swift UI + Swift logic | web UI; task sources need slice 4 | 3 |
| E5 | Pacenote browser (own web view for sources and research) | `LiveTips/PacenoteBrowser.swift`, `GooglePicker.swift` (`WKWebView`) | macOS API (WebKit) | Tauri webview windows | 2 |
| E6 | Features registry, What's new | `LiveTips/Features.swift`, `WhatsNewWindow.swift`, `rules/whatsnew.yaml` | Swift UI + Swift logic | web UI | 6 |
| E7 | Team tab for a lead (calls of the people they see) | `LiveTips/TeamTab.swift`, `LiveTipsCore/TeamCalls.swift` | Swift UI + Swift logic | web UI | 5 |
| E8 | Ask about Pacenote (Settings > Help and About): a question in plain words answered from the guide and the help cards, with an answer card (PB-178, PB-193) | `livetips_m0/docs_ask.py`, `docs_map.py`, `docs_semantic.py` (run as `python -m livetips_m0.docs_ask`, `LiveTips/SettingsAskAbout.swift:64`); `LiveTipsCore/AskAbout.swift`, `HelpCatalog.swift`; `rules/help_cards.yaml`, `docs/help/cards.yaml` (generated by `tools/gen_help_cards.py`) | core + Swift UI | the one-shot runs as is after the `support_dir()` fix (`docs_ask.py:810`, gaps table); web UI | 6 |

| E8 | Variant label on Home ("Dev" from the variant file `badge`) and the one-time copy of the old Volya settings into the Dev folder (PB-278) | `LiveTips/VariantBadge.swift`, `CarryOverRunner.swift`, `LiveTipsCore/CarryOver.swift`, `app/variants/*.json` | Swift UI + Swift logic | web UI label from the same variant field; the copy rule moves to the core | 6 |

### F. Integrations

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| F1 | Google accounts (several), sign-in by system browser, Drive, Docs | `LiveTips/GoogleService.swift`, `GooglePage.swift`, `LiveTipsCore/GoogleCore.swift`, `rules/google.yaml`; `PacenoteAccount.swift:156,213` (`NSWorkspace.open`) | Swift logic + Swift UI | open the default browser + loopback redirect; same OAuth | 4 |
| F2 | Notion connection through the Pacenote server (OAuth), targets for pages; a plain Notion page can be a destination (Pacenote makes the table inside it) and the lists reload on open (PB-218, PB-219) | `LiveTips/NotionAuth.swift`, `NotionSetup.swift`, `NotionTargets.swift`, `NotionTasksSettings.swift`, `LiveTipsCore/NotionOAuthCore.swift`, `NotionPageRun.swift`, `NotionDestinationOffer.swift` (PB-218) | Swift logic + Swift UI | same flow; token in Credential Manager | 4 |
| F3 | Notion local copy (mirror) | `LiveTips/NotionMirror.swift`, `NotionMirrorRow.swift`, `LiveTipsCore/NotionMirrorBuiltin.swift`, `notion-mirror/` | Swift UI + script | the script is portable; its old macOS scheduled job (launchd) becomes an in-app timer | 4 |
| F4 | HubSpot: people, deals, timeline, tasks, sync; a call with no HubSpot contact says so and lets you pick one (PB-175, `CRMPickerFlow.swift`, `LiveTipsCore/CRMPicker.swift`) | `LiveTips/CRMFlow.swift`, `CRMPeopleFlow.swift`, `CRMDealsFlow.swift`, `CRMTimelineFlow.swift`, `HubSpotSync.swift`, `CRMPickerFlow.swift`, `LiveTipsCore/CRM*.swift`, `rules/crm.yaml`, `docs/specs/hubspot-crm-integration.md` | Swift logic + Swift UI | the logic has no Python twin: decide where it lives first | 4 |
| F5 | Local models through Ollama | `LiveTips/LocalLLM.swift`, `LocalAI.swift`, `recorder/src/semantic.py` | Swift UI + core | Ollama has a Windows build Settings > Local AI shows Ollama running (with its models), installed or missing (W12, `local_ai.py`); using it for preparation is not done. | 4 |
| F6 | Claude and ChatGPT account connection (CLI sign-in), usage probes | `LiveTips/AccountLogin.swift`, `AccountWatch.swift`, `CodexAccount.swift`, `AIUsageProbe.swift`, `LiveTipsCore/AIUsageCore.swift` | Swift UI + Swift logic | CLIs exist for Windows | 4 |
| F7 | Integration health icon, key rejected, no credit alerts | `LiveTips/IntegrationHealthView.swift`, `KeyRejectedAlert.swift`, `NoCreditAlert.swift`, `LiveTipsCore/IntegrationHealth.swift` | Swift UI + Swift logic | web UI | 4 |
| F8 | Spending limits and alerts per provider | `LiveTips/SpendWatch.swift`, `SpendingSettings.swift`, `LiveTipsCore/Spending.swift`, `UsageLog.swift`, `livetips_m0/usage.py` | Swift UI + Swift logic + core | web UI; core usage log needs the `support_dir()` fix | 4 |
| F9 | Model catalog per provider | `LiveTips/ModelCatalogStore.swift`, `LiveTipsCore/ModelCatalog.swift` | Swift logic + Swift UI | web UI | 4 |
| F10 | System check: helper cause, Copy diagnostics, first-screen check (PB-205); a helper that hangs at start counts as failed, not working (PB-216); Copy diagnostics in every place a call can fail (PB-243) | `LiveTips/SystemProbe.swift`, `SystemCheckView.swift`, `CopyDiagnosticsButton.swift`, `Diagnostics.swift`, `LiveTipsCore/SystemCheck.swift`, `HelperProbe.swift` (PB-216) | Swift logic + Swift UI | the classifier and the redacted text are reusable; the probe and the permission list are rebuilt per platform | 6 |

### G. Account, server, organizations

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| G1 | Pacenote account: sign in (Google, email), session, sign out | `LiveTips/PacenoteAccount.swift`, `SignInWindow.swift`, `AccountSettingsPane.swift`, `LiveTipsCore/AccountAuth.swift`, `EmailAuth.swift`, `PacenoteServer.swift` | Swift logic + Swift UI | web UI; HTTP client in the shell or core Done in `win/app` (W12) for email and password: the core's `livetips_m0/pn_account.py` (login, register with the emailed code, forgot and reset, refresh with rotation, logout; device `windows`, `web` for a server that does not know it), the shell's `src-tauri/src/account.rs` keeps the session in Credential Manager (`<credentialTarget>/pacenote_session`), Settings > Pacenote account (`src/accountview.tsx`). Not yet: Google sign-in (needs the line's Google client, slice 4), the sign-in screen before onboarding (D50: Windows asks on Home and in Settings). | 5 |
| G2 | Two-factor sign-in and "ask Touch ID or password before the saved session" | `LiveTips/TwoFactorSettings.swift`, `PacenoteAccount.swift:699` (`LAContext`), `LiveTipsCore/TwoFactor.swift` | macOS API (LocalAuthentication) + Swift UI | Windows Hello (`UserConsentVerifier`) The two-step code at sign-in is done (W12, `pn_account.py` op `two_factor`, a 6-digit code or a recovery code); setup in Settings and Windows Hello before the saved session are not. | 5 |
| G3 | Entitlements, plans, compare plans | `LiveTips/EntitlementsStore.swift`, `PlansView.swift`, `ModuleGate.swift`, `LiveTipsCore/Entitlements.swift` | Swift logic + Swift UI | web UI Done in `win/app` (W12): `pn_account.py` checks the signed records (Ed25519 in plain Python, `ed25519_pure.py`, keys from `app/variants > entitlementKeys` via `line.gen.json`), caches them in `state/entitlements.json` in the Mac's format, resolves live, stale, Solo fallback and signed out; Settings shows the plan, trial and closed modules, Home says when live tips are closed. Not yet: compare plans, the per-feature gates of slices 2 to 4. | 5 |
| G4 | Organizations: invites, shared project card, registers, company playbook | `LiveTips/OrgViews.swift`, `OrgCardViews.swift`, `OrgContextViews.swift`, `OrgRegisterViews.swift`, `OrgSetupView.swift`, `CompanyPlaybookSection.swift`, `LiveTipsCore/Org*.swift`, `CompanyPlaybook.swift` | Swift logic + Swift UI | web UI | 5 |
| G5 | Team calendar sync | `LiveTips/TeamCalendarSync.swift`, `LiveTipsCore/TeamCalendar.swift` | Swift logic + Swift UI | needs D7 first | 5 |
| G6 | Web console inside the app | `LiveTips/ConsoleTab.swift` (`WKWebView`) | macOS API (WebKit) | Tauri webview | 5 |
| G7 | Product analytics and telemetry (opt-in); `call_usage` with token numbers per role (PB-170), `call_ended` counts the same asks as `call_quality` (PB-177), a batch refused for good no longer holds back newer ones (PB-199) | `LiveTips/AnalyticsTracker.swift`, `TelemetrySender.swift`, `LiveTipsCore/AnalyticsCatalog.swift`, `Analytics.swift`, `CallUsageEvents.swift` (PB-170), `CallQualityEvents.swift`, `Telemetry.swift`, `rules/analytics.yaml`, `telemetry/`; `livetips_m0/quality.py` | Swift logic + Swift UI | same catalog (generated by `tools/gen_analytics_catalog.py`); new sender | 5 |
| G8 | Where a project is kept (PB-122, SX3): three storage modes per project (this Mac only, Pacenote server, server plus a read-only copy), account default, first-run choice, sync exclusions, encrypted upload, download to a temporary workspace, switch and migration between modes, Export as a zip, delete everywhere, open a colleague's or an old call from the server, no offline mode for the server modes. In code since draft 1 (PB-234, PB-235, PB-236, PB-237, PB-238, PB-240): engine `spikes/m0/livetips_m0/sx3/` (`classify.py`, `archive.py`, `speakers.py`, `crypto.py`, `api.py`, `parts.py`, `transfer.py`, `workspace.py`, `migrate.py`, `localdelete.py`, `switch.py`, `mirror.py`, `export.py`, `exclusions.py`, `inventory.py`); app `LiveTipsCore/StorageMode.swift`, `StorageSettings.swift`, `StorageFirstRun.swift`, `StorageSwitchFlow.swift`, `ProjectStoragePage.swift`, `SX3Engine.swift`, `SX3DriveFetch.swift`, `CloudFolder.swift`, `M3CopyService.swift`, `ProjectFolderWatcher.swift`, `WorkspaceService.swift`, `ServerPrep.swift`, `RemoteOpen.swift`, `CallDeleteSX3.swift`; `LiveTips/StorageFirstRunView.swift`, `StorageSettingsPane.swift`, `StorageMigrationView.swift`, `OwnFilesView.swift`, `SX3TeamNotes.swift`. the Python worker is `livetips_m0.sx3.worker` (`sx3/worker.py`); PB-282: `LiveTipsCore/StorageServerSync.swift` (pure: wire names, mode sync decision, picker rows) and `LiveTips/StorageServerSyncService.swift` (GET/PUT `/v1/me/storage` and `/v1/projects/{id}/storage`) keep the mode on the server; the Windows client will call the same routes | core + Swift logic + Swift UI + macOS API (Keychain token handed to the worker over stdin, `SX3Engine.swift:8`; FSEvents, `ProjectFolderWatcher.swift:19`; File Provider and iCloud attributes, `CloudFolder.swift:18,121`) | the engine runs as is in the core (it stays portable: no `fcntl`, locks through `filelock`); the Swift flows (switch, workspace, copy service, remote open) have no Python twin yet: re-home them in the core; UI as web; Windows replacements: Credential Manager for the token, `ReadDirectoryChangesW` for folder watching, a check for cloud-synced placeholder files (OneDrive Files On-Demand) instead of the File Provider attribute (to confirm in the slice); the read-only copy uses a normal visible folder | 5 |
| G9 | Project graph on the server for a team (PB-122 graph tasks, PB-232): the Mac uploads its local evidence extraction (`ingest` client), backfills the owner's own calls of the last 90 days in the background under the cost ceiling, and loads the viewer's read-only slice of the server graph into a temporary SQLite store for the live lookup | `livetips_m0/evidence/upload.py`, `backfill.py`, `slice.py`, `iface.py`, `__main__.py`, `worker.py`; `LiveTips/EvidenceService.swift` | core + Swift UI (small) | as is in the core; the shell starts the same `python -m livetips_m0.evidence` jobs | 5 |

### H. Shell, install, settings, distribution

| # | Feature | File in code | Layer | Windows equivalent | Slice |
|---|---|---|---|---|---|
| H1 | Secret storage (API keys, Notion, HubSpot, Google, session); keys belong to the Pacenote account that saved them, Settings > Account has Remove all Pacenote keys (PB-189) | `LiveTipsCore/SecretStore.swift:170,179` (`SecItemCopyMatching`, one combined item), `KeyScope.swift` (PB-189), `LiveTips/KeyScopePrompt.swift`, `AccountSettingsPane.swift` | macOS API (Keychain) + Swift logic | Windows Credential Manager (`keyring` in Rust); shell hands keys to the core by env, per run; the per-account scope rule is Swift, re-home it with the store Claude key done (W4 step 7, `src-tauri/src/secret.rs`): one generic credential `<credentialTarget>/claude_api` per line, given only to the tips engine and the notes by env; other keys come with their features. | 1 |
| H2 | Settings file and its schema | `LiveTipsCore/Settings.swift:12` (`AppConfig`), `SettingsSearch.swift` | Swift logic | the schema exists only as a Swift struct: write it down as a JSON schema in `rules/` so the core and the shell share it | 1 |
| H3 | Settings screens (General, AI, Calls, Transcription, Components, Advanced, search) | `LiveTips/SettingsView.swift`, `SettingsAdvanced.swift`, `SettingsSearchUI.swift`, `TranscriptionSettingsPane.swift`, `PromptsSettings.swift` | Swift UI | slice 1: the few settings the flow needs; the rest by slice | 6 |
| H4 | First-run Setup: own Python, venv with hashes, speech model, local models; parts named in plain words with total size and time (PB-207); a finished install stays installed after a restart, `logs/setup.log` says why a part counts as missing (PB-187) | `LiveTips/Setup.swift`, `ComponentsChecklist.swift`, `AppFolder.swift`, `app/Resources/setup.sh`, `app/Resources/python/*.lock`, `LiveTipsCore/SetupPlan.swift`, `SetupWords.swift`, `DownloadPlan.swift` | Swift UI + shell script (macOS) | bundled Python sidecar (embeddable Python or PyInstaller, W4); the model download step stays | 1 |
| H5 | Keep Python and packages current after an update | `LiveTips/ComponentRefresher.swift`, `SettingsComponents.swift`, `LiveTipsCore/Components.swift`, `rules/components.yaml` | Swift UI + Swift logic | the sidecar ships with the app, so most of this goes away; models stay | 6 |
| H6 | Onboarding and permission prompts (microphone, screen recording, calendar, automation); live status per permission and the exact Settings pane (PB-207); the Claude API key field always shown in the AI step (PB-209) | `LiveTips/Onboarding.swift`, `PermissionsStep.swift` (live status per permission, `LiveTipsCore/SetupWords.swift`), `OnboardingTools.swift`; usage strings in `app/buildtools/bundle.sh:122-126` | macOS API (TCC) + Swift UI | Windows needs only the microphone privacy setting (`ms-settings:privacy-microphone`); loopback needs no prompt | 6 |
| H7 | App updates inside the app | `LiveTips/UpdateService.swift:19,47` (Sparkle 2), `app/Package.swift`, `tools/make_appcast.py`, `app/buildtools/sparkle_keys.sh` | macOS API (Sparkle) | Tauri updater, own key per line; an appcast-like JSON from the same release script Built (W4 step 8), not released: `plugins.updater` only for a line with `updaterPubkey` in `win/lines`; `build-line.mjs` signs with the key named by `signingKeyVar`, `feed.mjs` writes `latest.json`. W6 (18.12): Prod and Dev have keys (`TAURI_SIGNING_PRIVATE_KEY_PROD`/`_DEV`), the app checks at start and every 12 hours, `publish-win.mjs` puts installer and feed next to the line's Mac download; not released. | 6 |
| H8 | Signing and notarization, bundle ids per line | `app/buildtools/bundle.sh`, `LiveTipsCore/BuildVariant.swift` | macOS API | Authenticode or Azure Trusted Signing (open question in the plan); ids and folder per line | 6 |
| H9 | Start at login | not found in `app/Sources` (no `SMAppService` hit) | not built on Mac | registry Run key or Tauri autostart; new work for both platforms | 6 |
| H10 | Data folder and moving it | `LiveTipsCore/SupportFolder.swift`, `LiveTips/AppFolder.swift`; `LT_SUPPORT_DIR` | Swift logic | `%APPDATA%\LiveTips` (name stays, see `DEVELOPMENT.md` Names) | 1 |
| H11 | Logs and diagnostics zip | `LiveTips/AppLog.swift`, `Diagnostics.swift`, `LiveTipsCore/LogFile.swift`, `TailReader.swift` | Swift UI + Swift logic | same file layout; zip from the shell | 6 |
| H12 | Interface languages en and uk (shared strings) | `LiveTips/L10n.swift`, `app/Resources/i18n/*.json`, `rules/i18n/` | Swift logic + data | the JSON is reusable as is Done (PB-295, W7): the window is in English and Ukrainian (`win/app/src/i18n`); a string the Mac already has is taken from `app/Resources/i18n/*.json` under the Mac's key (the keys in `shared.json`, picked at build time by `vite.config.ts`, so only those go into the bundle; a missing key fails the build), the rest lives in the window's own `en.json`/`uk.json`. The picker in Settings is saved per line (each line's identifier has its own WebView2 storage), goes to the tray and to `control/start.json` as `ui_lang`, so the tips window of the call follows it. | 1 |
| H13 | Three looks (themes) and Volya line components; theme tokens 1.1.0 with one web token file (PB-160); the Volya build opens in the Volya style (PB-217) | `Packages/PacenoteDesign/`, `design/themes/`, `design/themes/web/pacenote-theme-tokens.v1.json` and `scripts/gen-theme.py`, `scripts/gen_web_theme.py` (PB-160), `app/Resources/tips/tokens.css`, `LiveTips/AppearanceView.swift`, `Volya/*.swift`, `LiveTipsCore/Settings.swift` and `app/variants/volya.json` (PB-217) | Swift UI + web | `tokens.css` is shared; app screens use the same tokens | 1 (tips window), 6 (rest) |
| H14 | Responsiveness rules (a click shows state at once); a main-thread stall line in `logs/app.log` names the last action, `tools/stall_report.py` lists stalls per action (PB-264) | `LiveTips/Responsiveness.swift`, `LiveTipsCore/Responsiveness.swift`, `BackgroundStores.swift`, `tools/stall_report.py` | Swift UI + Swift logic | a UX rule for the new shell, not code | 1 |
| H14a | Battery mode (PB-274): the power source by IOKit notification, page timers that stop while their window is not seen (occlusion) and slow x5 on battery, ticks as os_signpost intervals, the call's energy from `proc_pid_rusage` (`ri_energy_nj`, rusage v6) | `LiveTips/PowerWatch.swift`, `LiveTipsCore/BatteryMode.swift`, `MenuBar.swift` (`armMenuTimer`) | macOS API (IOKit power sources, NSWindow occlusion, os_signpost, libproc) + Swift logic | `GetSystemPowerStatus` / `RegisterPowerSettingNotification`; `document.visibilityState` in the webview; ETW instead of signposts; no per-process energy counter on Windows (CPU time only, `GetProcessTimes`) | 6 |
| H15 | Screenshot and shot modes, CoreChecks | `LiveTips/ShotMode.swift`, `SheetShots*.swift`, `ShotDemoState.swift`, `app/Sources/CoreChecks/` | dev tools (Swift) | `-` for the Swift ones; Windows gets its own checks (core tests, `win/` build) | - |
| H16 | Move to Applications from a disk image, Downloads or a translocated path; Screen Recording "Quit & Reopen" safety net (PB-206) | `LiveTipsCore/AppLocation.swift`, `LiveTips/MoveToApplications.swift`, `ScreenGrantFlow.swift` | macOS (App Translocation, TCC restart) | Windows has neither translocation nor a permission restart; the installer puts the app in place | - |
| H17 | Disk image install window (app left, Applications right, arrow background, `.DS_Store` written by `tools/make_dmg.py`; `tools/check_dmg.py`) (PB-244) | `tools/make_dmg.py`, `tools/check_dmg.py`, `tools/dmg/` | macOS (DMG, Finder) | Windows ships an installer, not a disk image; nothing to port | - |
| H18 | Restored core files lose the download quarantine mark; a quarantined helper that hangs is explained (PB-214) | `LiveTips/CallEngine.swift`, `tools/release/artifact_gate.py` | macOS (Gatekeeper quarantine attribute) | nothing to port: Windows marks downloads with Mark of the Web, and the installer places the sidecar files | - |
| H19 | Every binary in the app is built for the oldest supported macOS (14.4) and the build stops if one needs a newer macOS (PB-200) | `app/buildtools/bundle.sh`, `recorder/bin/rebuild-audiocap.sh`, `recorder/install.sh`, `LiveTips/CallEngine.swift` | macOS (deployment target) | the Windows analog is the minimum Windows version (10 2004 or 11, see the risks of slice 1) set once in the installer | - |
| H20 | Phone calendar upload (PB-29 P1): the person's ticked calendars' upcoming events and the prepared sheet of an upcoming call, to the server, owner only | `LiveTipsCore/PhoneCalendar.swift`, `LiveTips/PhoneCalendarSync.swift` | macOS (EventKit calendars, Swift UI) | Windows has no calendar source in the shell yet; the same upload rules and fixtures move to the core when it does | - |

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

---

# Tasks reviewed without a row (draft 2)

Merged into main up to fa27dec4 and read for this draft, but with no user-visible feature to port, or already covered by
a row without a change of its own.

| Task | Why no row |
|---|---|
| PB-16 | spec only (`docs/specs/PB-16-hubspot-oauth.md`), no code |
| PB-26 | spec only (`docs/specs/PB-26-phase0-backups.md`), no code |
| PB-29 | spec only (`docs/specs/PB-29-pwa.md`), no code |
| PB-56 | spec only (`docs/specs/PB-56-g7-server-graph.md`); its code came with the PB-122 graph tasks, row G9 |
| PB-95 | developer tool: judge calibration (`livetips_m0/judge_calibration.py`, `spikes/m0/bench/g0/judge_golden.yaml`), core, runs as is |
| PB-162 | AI routes through /v1: library code only (`livetips_m0/apps_*.py`, `ask_gate.py`, `ask_record.py`, `ask_spend.py`, `LiveTipsCore/AppsAsk.swift`, `AppsRoutes.swift`, `AppsCrypto.swift`), not wired to the app or the server yet; add a row when it is (the spec names a Windows client as a client app or a later executor) |
| PB-180 | Volya button shadows, a visual fix in `Volya/VolyaComponents.swift`; row H13 covers the Volya components |
| PB-183 | performance fix: commitments sorted off the main thread (`LiveTipsCore/Commitments.swift`, `Register.swift`), no change of behavior |
| PB-196 | crash fix: removing a project whose folder is gone (`LiveTipsCore/Projects.swift`, Swift UI), row D12 covers projects |
| PB-202 | release tooling: artifact gate for the built app (`tools/release/artifact_gate.py`) |
| PB-203 | QA docs: regression inventory and first-run smoke checklist (`qa/`) |
| PB-215 | What's new texts for 0.32.0 (`rules/whatsnew.yaml`), content only; row E6 covers What's new |
| PB-222 | SX3 operations facts (`docs/specs/PB-122-hetzner-facts.md`), no code |
| PB-231 | SX3 graph fields in the `call_quality` analytics event (`CallQualityEvents.swift`, `livetips_m0/quality.py`, `rules/analytics.yaml`); rows G7 and G9 cover it |
| PB-241 | SX3 release test matrix and gate (`tools/sx3_release_matrix.py`, `docs/specs/PB-241-release-matrix.md`), tooling |
| PB-265 | crash fix: the recorder flushes and exits without the speech libraries' shutdown code (`recorder/src/transcriber.py:675`, `exit_process`, `os._exit`); portable as is |
| PB-270 | performance fix: the upcoming call page redraws only when the Meeting Sheet changed (`LiveTipsCore/SheetSync.swift`, `MeetingSheetView.swift`), no change of behavior |
| PB-280 | SX3 live fallback of a call: an uncovered question asks the server (`livetips_m0/sx3/live_retrieve.py`, hooks in `engine.py`; `LiveTipsCore/LiveRetrieveEnv.swift`, `LiveTips/LiveRetrieveSnapshot.swift`), one retrieve mode name; Python side is portable (urllib, no fcntl), the environment is passed to the tips engine child on Mac, the Windows shell must do the same when it starts the engine |
