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
   call too). Home lists your recent calls from `Documents\Pacenote` with their title, date and length; a call opens
   its call page (see Earlier calls). Settings holds the key, the speech engine (with Remove), the speed test,
   updates, the interface language (English or Ukrainian, kept for this line only, so Prod and Dev can differ; the
   tray, the tips window of the next call and the call's service lines follow it) and About with the version, the
   data folder and the server.
2. Projects: a call belongs to a project, a folder with the project's files (Start call shows the current project,
   a picker and New project). New project asks for a name, a new folder (made under your projects folder: `~\work`
   when it exists, else `~\Pacenote Projects`, made by itself) or a folder you already have, a few lines about the
   project and its links. Settings > Projects lists them; Remove takes a project off the list and leaves its folder
   and files where they are. Calls of a project are kept in its folder (`live\<date>-<title>`); without a project
   they stay in `Documents\Pacenote`.
3. Brief before the call (the Meeting Sheet): under Start call, Quick takes what you know about the call and its
   sources (one per line: a file or folder, a link, a note) and Prepare brief builds the Meeting Sheet from the
   project's files, your earlier calls and the sources: the blocks of facts, the readiness, and the brief, cards and
   facts the call uses. Expert also picks the meeting type and its blocks, checks which sources can be read and
   whether they fit one pass (too much offers several passes or shortening each source), and researches a site (it
   lists the site's pages, you tick them, they are read as sources). It uses your Claude key when there is one, else
   Claude Code signed in on this PC; a failure names the missing piece (no key, Claude Code not signed in, no
   connection, a limit). With no project, Prepare offers New project and then prepares.
4. The sheet shows under the button: Sheet (correct a fact by clicking it, add or remove facts, hide, show and order
   blocks, settle facts the sources disagree on), Readiness (what is missing: ask it on the call, mark it right, look
   again, or drop it), Brief (tick its checklist, Correct the brief to edit the whole text; your text is what the call
   uses) and Versions. A line says how old the brief is and how many files changed since; Refresh rebuilds it, never
   by itself. A sheet made today for the same title shows again instead of a new one. Start the call with the same
   title and the brief, cards and facts join it. A brief made for another title never joins.
5. During the call, Prepare now (or Prepare again) builds the sheet again with what was said so far and an optional
   correction; recording and tips keep going meanwhile, and if it fails the call keeps the previous sheet. A meeting
   that another Pacenote window already records is not recorded twice: Start call says so.
6. Pacenote records two channels: your microphone (the Windows default input, followed when you plug in a headset) and
   what the computer plays (the other side of the call, captured from the sound output, no virtual driver).
7. The tips window opens at the top right of the screen, on top of other windows, and is hidden from screen sharing
   and screenshots. It is the Mac's tips window: the transcript, the tips, HELP NOW and typed questions, pause, mute
   and End call. It does not take the focus from the meeting when it opens or when a tip arrives; click into it to
   type a question. A tip's buttons work as on the Mac: rate it, Shorter, Said and Correct context reach the tips
   engine (a correction takes effect at once; Windows makes no new preparation after it).
   Next to it a low call strip stays on top during the call, hidden from screen sharing too: Show tips, pause,
   HELP NOW, microphone and End call. A click on it never takes the focus from the meeting. Drag it by the bar at its
   left end; it keeps that place for the next call and comes back onto the screen when a display is unplugged.
8. While a call runs, three shortcuts work from any app: Ctrl+Alt+H for HELP NOW, Ctrl+Alt+P to pause or resume the
   tips and the transcript, Ctrl+Alt+M to turn your microphone off or on (the Mac's Control-Option-H, P and M). Change
   them in Settings > Call shortcuts: press Change and the new keys (with Ctrl, Alt or Win), or Default. Pacenote
   refuses keys that another action or another app already uses and says so; a change during a call works at once,
   and the tips window and the strip name the new keys. They are free again after the call. If another app takes one
   later, the call goes on without it (`logs\window.log` says which).
9. The main window shows the call time, the line count and, when the speech model falls behind, how many seconds the
   transcript lags. "Can't hear the other side" means the call's sound gave only silence for 45 s while an app was
   playing: check which output the call app uses.
10. End call writes the end of the transcript. The main window then says how long the call was, how many lines and tips
   it had and how often HELP NOW was pressed (counted on the PC, nothing is sent); with a key, the notes of the call
   follow within a minute and appear in the same window, read from the local file and drawn by the app (a link in
   the notes is shown as text, it never opens). Under the notes, here and for an earlier call opened from Home, Copy
   puts their Markdown on the clipboard and Save as Markdown asks where to save a `.md` file. Open folder shows the
   call's files in Explorer, as the tray's Open last call folder does.
11. Hanging up ends the call. When the meeting app (Zoom, Teams, a browser with Meet) has held the microphone for 10 s
   and then lets go, and the computer's sound has also been quiet for a minute (a webinar you only watch holds no
   microphone), the tips window asks "The meeting has ended? Stopping the call in 5 s" with Keep recording and Stop
   now, and a notification says the same. The microphone or the sound coming back hides the question. A call with no
   meeting app (in person) is never stopped this way. Settings > Meetings > Stop the call when the meeting ends (on).
12. With no call running, Zoom or Microsoft Teams taking the microphone shows a notification and a banner on Home:
   "Zoom is using the microphone" with Start tips (an untitled call is named "Zoom meeting") and Not now, once per
   meeting. Pacenote never starts recording by itself. Settings > Meetings > Suggest starting tips when a meeting app
   takes the microphone (on). A meeting in the browser is not offered yet: that needs the calendar.

The transcript and its notes are in the project's folder, or without a project in `Documents\Pacenote` (Dev:
`Documents\Pacenote Dev`), one folder per call, in the
same layout as on the Mac.

## Earlier calls

Every call in the recent list opens its call page:

- Summary: the call's numbers (length, lines, tips, HELP NOW) and its notes, drawn inside the window.
- Transcript: every line with its time and speaker, and a box to find words in it.
- Tips: the tips that were shown during the call, with the sentence to say when a tip had one.
- Follow-up: Write a follow-up email makes a draft email to the people on the call with your Claude key (the same
  draft the Mac writes). Nothing is sent: edit the subject and the text, then Copy, or Open in mail, which opens a new
  email in your default mail app (a long text is copied and you paste it).
- Open folder shows this call's files in Explorer.

Under the recent calls, This week counts the calls, minutes and tips of the last 7 days, and Search the calls finds
words in the transcripts and notes of all your calls in `Documents\Pacenote`, best match first, on the PC (nothing is
sent). A result opens its call page.

## Pacenote account

Settings > Pacenote account signs you in with the email and password of your Pacenote account (the same account as on
the Mac), creates a new one with the 8-digit code from the email, resets a forgotten password, and asks for the 6-digit
code of your authenticator app (or a recovery code) when two-step sign-in is on. Google sign-in is not on Windows yet:
an account that only has Google gets a password on the Mac first. The card then shows your plan, a trial's days left
and what the plan keeps closed; Home says so in one line when you are signed out or the plan has no live tips. The
plan comes signed by the server and is checked on the PC with the line's key; offline nothing is taken away. The
session stays in Windows Credential Manager (`<line>/pacenote_session`), the password is never kept.

You do not need your own Claude API key: without one, live tips and the notes go through Claude Code on your own
Claude account, as on the Mac, when Claude Code is installed and signed in (`claude` on the PATH). Settings says which
way the AI goes.

## Speaker names

Install in Settings adds the voice model (about 26 MB, checked against its pinned SHA-256) to `models\`. The next call
splits the other side into speakers by voice and the tips window lets you name them; the names you give teach the
voice library in `voices\voices.json`, which stays on this PC and later only suggests names. Calls work without the
model, with one label for the other side.

## Local AI

Settings > Local AI shows what runs on this PC: the meaning search model (bge-m3 on ONNX Runtime, on the CPU; a GPU
the computer has is named but not used yet; the model itself is not installed by Windows yet), Ollama (running, with
its models, installed, or missing) and that live tips always use the cloud AI. Nothing starts or downloads from there.

## Updates

Prod and Dev each have their own signed feed, next to the line's Mac download: Prod at
`https://pacenote.bodco.pm/win/latest.json`, Dev in the `updates/win/` folder of the Dev server.
The app looks for an update by itself at start and every 12 hours, and when you press Check for updates. It says when
one is there; Install update checks the signature, installs it and restarts. Updates never install during a call. A
local build without a key says so. The installer itself is on the download page, next to the Mac button of each line.

## Not on Windows yet

Notion, Google and the calendar (so the offer to start tips has no meeting title and skips browser meetings,
and the meeting lock and the time from the calendar apply only to a call started with a meeting), `lt digest` and
`lt prep-check`, Google sign-in, organizations, installing the meaning search model, the call
agent, recording the call's sound or screen, the tips window's settings, card edits (they are logged) and keeping
ratings for learning, and the menu's other items. See docs/parity.md for the plan.

## Files and logs

`%APPDATA%\LiveTips` (Dev: `LiveTips-dev`): `logs\recorder.log`, `logs\tips-engine.log`, `logs\notes.log`,
`logs\quality.log`, `logs\prep.log` (the preparation's errors), `logs\window.log` (the tips window's messages), `state\status.json` (the running call),
`state\shortcuts.json` (your call shortcuts), `state\strip.json` (where the call strip sits),
`state\mic-holders.json` (the apps holding the microphone during a call, names only), `state\meeting.json` (the two
Meetings settings),
`config.json` (your recorder settings, kept across updates).
