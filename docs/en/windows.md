# Pacenote for Windows (preview)

The Windows client is a small shell (Tauri 2, WebView2) over the same Python core the Mac app runs: the same recorder,
the same tips engine, the same notes after the call and the same tips window. Audio stays on the computer; only text
goes to the AI. This page says what works on Windows today and what does not yet. The full feature list with its state
per platform is in [docs/parity.md](../parity.md).

## Requirements

- Windows 10 (2004 or newer) or Windows 11, 64-bit, with the WebView2 runtime (part of Windows 11 and of current
  Windows 10).
- About 1 GB free disk for the speech engine (Python, its packages and the Small speech model), more for longer models.
- No administrator rights: Pacenote installs for the signed-in user only.
- A Claude API key for tips and notes. Without it a call is transcribed only.

## Installing

1. Run `Pacenote_<version>_x64-setup.exe` (Dev: `Pacenote Dev_<version>_x64-setup.exe`). The builds are not signed
   with a paid certificate yet, so SmartScreen may say "Windows protected your PC": choose More info, then Run anyway.
2. The first start is a guide of six steps, and it resumes where you stopped if you close the window: a welcome (what
   Pacenote does, and that audio stays on this computer), the speech engine, the speed test, the microphone check, your
   Claude API key (you can skip it) and "You are ready". Later starts open Home.
3. The speech engine step installs Python 3.13 from python-build-standalone and the packages, each checked against a
   pinned SHA-256, into `%APPDATA%\LiveTips` (Dev: `%APPDATA%\LiveTips-dev`). It takes a few minutes and shows its
   progress. A new Pacenote version with new pins offers to update it in Settings.
4. The speed test says in plain words whether this computer keeps up with live speech (calls stay on Small on Windows;
   if it does not keep up, the transcript lags and nothing is lost).
5. The microphone step checks that Windows lets Pacenote use the microphone and opens Windows privacy settings when it
   does not. A build without this check says "Not available in this build" and goes on.
6. The Claude API key is kept in Windows Credential Manager for this computer and reaches only the tips engine and the
   notes, never a file or a log. You can add or remove it later in Settings.

Prod and Dev install side by side and never share data, keys or updates.

## A call

1. On Home, type the call's title, choose your language and press Start call (the tray menu has Start call and End
   call too). Home lists your recent calls from `Documents\Pacenote` with their title, date and length; a call with
   notes opens them inside the window. Settings holds the key, the speech engine (with Remove), the speed test,
   updates, the interface language (English or Ukrainian, kept for this line only, so Prod and Dev can differ; the
   tray, the tips window of the next call and the call's service lines follow it) and About with the version, the
   data folder and the server.
2. Brief before the call: under Start call, Prepare writes a short brief for the call with your Claude API key (the
   same preparation the Mac app makes with an API key and no Claude Code: the brief, your update, the cards and the
   fact book, from your earlier calls of the same title and what you type in "What you know about the call"). It
   takes a minute or two and shows its step; the brief then shows in the window and is kept in the call's folder
   (`live\<date>-<title>\.work\prep-...brief.md`). Start the call with the same title and the brief joins it: the
   tips use it, and the tips window shows its checklist and your update. A brief made for another title never joins.
   Prepare again makes a new one. Without a key Prepare is off.
3. Pacenote records two channels: your microphone (the Windows default input, followed when you plug in a headset) and
   what the computer plays (the other side of the call, captured from the sound output, no virtual driver).
4. The tips window opens at the top right of the screen, on top of other windows, and is hidden from screen sharing
   and screenshots. It is the Mac's tips window: the transcript, the tips, HELP NOW and typed questions, pause, mute
   and End call. It does not take the focus from the meeting when it opens or when a tip arrives; click into it to
   type a question. A tip's buttons work as on the Mac: rate it, Shorter, Said and Correct context reach the tips
   engine (a correction takes effect at once; Windows makes no new preparation after it).
   Next to it a low call strip stays on top during the call, hidden from screen sharing too: Show tips, pause,
   HELP NOW, microphone and End call. A click on it never takes the focus from the meeting. Drag it by the bar at its
   left end; it keeps that place for the next call and comes back onto the screen when a display is unplugged.
5. While a call runs, three shortcuts work from any app: Ctrl+Alt+H for HELP NOW, Ctrl+Alt+P to pause or resume the
   tips and the transcript, Ctrl+Alt+M to turn your microphone off or on (the Mac's Control-Option-H, P and M). Change
   them in Settings > Call shortcuts: press Change and the new keys (with Ctrl, Alt or Win), or Default. Pacenote
   refuses keys that another action or another app already uses and says so; a change during a call works at once,
   and the tips window and the strip name the new keys. They are free again after the call. If another app takes one
   later, the call goes on without it (`logs\window.log` says which).
6. The main window shows the call time, the line count and, when the speech model falls behind, how many seconds the
   transcript lags. "Can't hear the other side" means the call's sound gave only silence for 45 s while an app was
   playing: check which output the call app uses.
7. End call writes the end of the transcript. The main window then says how long the call was, how many lines and tips
   it had and how often HELP NOW was pressed (counted on the PC, nothing is sent); with a key, the notes of the call
   follow within a minute and appear in the same window, read from the local file and drawn by the app (a link in
   the notes is shown as text, it never opens). Under the notes, here and for an earlier call opened from Home, Copy
   puts their Markdown on the clipboard and Save as Markdown asks where to save a `.md` file. Open folder shows the
   call's files in Explorer, as the tray's Open last call folder does.

The transcript and its notes are in `Documents\Pacenote` (Dev: `Documents\Pacenote Dev`), one folder per call, in the
same layout as on the Mac.

## Updates

Prod and Dev each have their own signed feed, next to the line's Mac download: Prod at
`https://pacenote.bodco.pm/win/latest.json`, Dev in the `updates/win/` folder of the Dev server.
The app looks for an update by itself at start and every 12 hours, and when you press Check for updates. It says when
one is there; Install update checks the signature, installs it and restarts. Updates never install during a call. A
local build without a key says so. The installer itself is on the download page, next to the Mac button of each line.

## Not on Windows yet

Projects and the project registry, the Meeting Sheet, preparation through Claude Code or another AI, preparing again
during a call, Notion, Google and the calendar, speaker names,
Local AI and the meaning search, the call agent, recording the call's sound or screen, the tips window's settings,
card edits (they are logged) and keeping ratings for learning, and the menu's other items. See docs/parity.md for the plan.

## Files and logs

`%APPDATA%\LiveTips` (Dev: `LiveTips-dev`): `logs\recorder.log`, `logs\tips-engine.log`, `logs\notes.log`,
`logs\quality.log`, `logs\prep.log` (the preparation's errors), `logs\window.log` (the tips window's messages), `state\status.json` (the running call),
`state\shortcuts.json` (your call shortcuts), `state\strip.json` (where the call strip sits),
`config.json` (your recorder settings, kept across updates).
