# Pacenote for Windows (preview)

The Windows client is a small shell (Tauri 2, WebView2) over the same Python core the Mac app runs: the same recorder,
the same tips engine, the same notes after the call and the same tips window. Audio stays on the computer; only text
goes to the AI. This page says what works on Windows today and what does not yet. The full feature list with its state
per platform is in [docs/parity.md](../parity.md).

## Requirements

- Windows 10 (2004 or newer) or Windows 11, 64-bit, with the WebView2 runtime (part of Windows 11 and of current
  Windows 10).
- About 1 GB free disk for the speech engine (Python, its packages and the Small speech model), more for longer models.
  An install or an update checks for about 1.5 GB free first, because the new packages are built beside the old ones.
- No administrator rights: Pacenote installs for the signed-in user only.
- A Claude API key for tips and notes. Without it a call is transcribed only.

## Installing

1. Run `Pacenote_<version>_x64-setup.exe` (Dev: `Pacenote Dev_<version>_x64-setup.exe`). The builds are not signed
   with a paid certificate yet, so SmartScreen may say "Windows protected your PC": choose More info, then Run anyway.
2. On the first start the window offers to install the speech engine: Python 3.13 from python-build-standalone and the
   packages, each checked against a pinned SHA-256, into `%APPDATA%\LiveTips` (Dev: `%APPDATA%\LiveTips-dev`). It
   takes a few minutes and shows its progress. A new Pacenote version with new pins offers to update it: the packages
   are rebuilt from the new list in a side folder and swapped in whole, so nothing old is left behind. If any step
   fails, or Pacenote is closed half way, the Python and packages that worked before are put back untouched; calls
   start again once the update has finished, so try it again when the connection is back. Downloads follow `HTTPS_PROXY` / `HTTP_PROXY` or the proxy set
   in Windows (a proxy auto-config script is not read: set `HTTPS_PROXY` then), time out instead of hanging, a proxy setting that cannot be used is named, and a
   network failure says which host could not be reached and to check the connection or the proxy. The free disk is
   checked first, and the message names the MB needed and free. The shell can report the installed engine
   (`pn_engine_info`: Python version, a fingerprint of the package list, size, downloaded models) and remove it
   (`pn_engine_remove`: Python, packages and models; your settings, calls and logs stay; refused while a call runs).
   Settings screens for these are not on Windows yet.
3. Run the speed test once: it picks the speech model this computer keeps up with (calls stay on Small on Windows).
4. Paste your Claude API key into "Claude API key". It is kept in Windows Credential Manager for this computer and
   reaches only the tips engine and the notes, never a file or a log.

Prod and Dev install side by side and never share data, keys or updates.

## A call

1. In the main window, type the call's title, choose your language and press Start call (the tray menu has Start call
   and End call too).
2. Pacenote records two channels: your microphone (the Windows default input, followed when you plug in a headset) and
   what the computer plays (the other side of the call, captured from the sound output, no virtual driver).
3. The tips window opens at the top right of the screen, on top of other windows, and is hidden from screen sharing
   and screenshots. It is the Mac's tips window: the transcript, the tips, HELP NOW and typed questions, pause, mute
   and End call. It does not take the focus from the meeting when it opens or when a tip arrives; click into it to
   type a question.
4. While a call runs, three shortcuts work from any app: Ctrl+Alt+H for HELP NOW, Ctrl+Alt+P to pause or resume the
   tips and the transcript, Ctrl+Alt+M to turn your microphone off or on (the Mac's Control-Option-H, P and M). They
   are free again after the call. If another app already holds one, the call goes on without it (`logs\window.log`
   says which).
5. The main window shows the call time, the line count and, when the speech model falls behind, how many seconds the
   transcript lags. "Can't hear the other side" means the call's sound gave only silence for 45 s while an app was
   playing: check which output the call app uses.
6. End call writes the end of the transcript. The main window then says how long the call was, how many lines and tips
   it had and how often HELP NOW was pressed (counted on the PC, nothing is sent), and offers Open notes and Open folder;
   with a key, the notes of the call follow within a minute. The tray's Open last call folder does the same.

The transcript and its notes are in `Documents\Pacenote` (Dev: `Documents\Pacenote Dev`), one folder per call, in the
same layout as on the Mac.

## Updates

A build with an update key checks the line's feed (Prod and Dev each have their own) when you press Check for updates,
installs a signed update and restarts. Updates never install during a call. A local build without a key says so.

## Not on Windows yet

Projects and the project registry, preparation before the call, Notion, Google and the calendar, speaker names,
Local AI and the meaning search, the call agent, recording the call's sound or screen, the tips window's settings,
ratings and edits (they are logged), and the menu's other items. See docs/parity.md for the plan.

## Files and logs

`%APPDATA%\LiveTips` (Dev: `LiveTips-dev`): `logs\recorder.log`, `logs\tips-engine.log`, `logs\notes.log`,
`logs\quality.log`, `logs\window.log` (the tips window's messages), `state\status.json` (the running call),
`config.json` (your recorder settings, kept across updates).
