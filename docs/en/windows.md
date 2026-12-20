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
   The call type you pick in the tips window's menu (client call, stand-up, daily, 1:1, rehearsal) is kept for that
   meeting (the same title) and the next call of it starts with it; Reset lets Pacenote decide again.
   Next to it a low call strip stays on top during the call, hidden from screen sharing too: Show tips, pause,
   HELP NOW, microphone and End call. A click on it never takes the focus from the meeting. Drag it by the bar at its
   left end; it keeps that place for the next call and comes back onto the screen when a display is unplugged.
5. While a call runs, three shortcuts work from any app: Ctrl+Alt+H for HELP NOW, Ctrl+Alt+P to pause or resume the
   tips and the transcript, Ctrl+Alt+M to turn your microphone off or on (the Mac's Control-Option-H, P and M). Change
   them in Settings > Call shortcuts: press Change and the new keys (with Ctrl, Alt or Win), or Default. Pacenote
   refuses keys that another action or another app already uses and says so; a change during a call works at once,
   and the tips window and the strip name the new keys. They are free again after the call. If another app takes one
   later, the call goes on without it and a notice says which.
6. The main window shows the call time, the line count and, when the speech model falls behind, how many seconds the
   transcript lags. "Can't hear the other side" means the call's sound gave only silence for 45 s while an app was
   playing: check which output the call app uses.
7. End call writes the end of the transcript. The main window then says how long the call was, how many lines and tips
   it had and how often HELP NOW was pressed (counted on the PC, nothing is sent); with a key, the notes of the call
   follow within a minute and appear in the same window, read from the local file and drawn by the app (a link in
   the notes is shown as text, it never opens). Under the notes, here and for an earlier call opened from Home, Copy
   puts their Markdown on the clipboard and Save as Markdown asks where to save a `.md` file. Open folder shows the
   call's files in Explorer, as the tray's Open last call folder does.
8. Hanging up ends the call. When the meeting app (Zoom, Teams, a browser with Meet) has held the microphone for 10 s
   and then lets go, and the computer's sound has also been quiet for a minute (a webinar you only watch holds no
   microphone), the tips window asks "The meeting has ended? Stopping the call in 5 s" with Keep recording and Stop
   now, and a notification says the same. The microphone or the sound coming back hides the question. A call with no
   meeting app (in person) is never stopped this way. Settings > Meetings > Stop the call when the meeting ends (on).
9. With no call running, Zoom or Microsoft Teams taking the microphone shows a notification and a banner on Home:
   "Zoom is using the microphone" with Start tips (an untitled call is named "Zoom meeting") and Not now, once per
   meeting. Pacenote never starts recording by itself. Settings > Meetings > Suggest starting tips when a meeting app
   takes the microphone (on). A meeting in the browser is not offered yet: that needs the calendar.

The transcript and its notes are in `Documents\Pacenote` (Dev: `Documents\Pacenote Dev`), one folder per call, in the
same layout as on the Mac.

## Earlier calls

Every call in the recent list opens its call page:

- Summary: the call's numbers (length, lines, tips, HELP NOW) and its notes, drawn inside the window.
- Transcript: every line with its time and speaker, and a box to find words in it.
- Tips: the tips that were shown during the call, with the sentence to say when a tip had one.
- Follow-up: Write a follow-up email makes a draft email to the people on the call (the same draft the Mac writes),
  with your Claude key or through Claude Code. Nothing is sent: edit the subject and the text, or type what to change
  ("shorter", "more formal") and press Revise, then Copy, or Open in mail, which opens a new email in your default mail
  app (a long text is copied and you paste it).
- Open folder shows this call's files in Explorer.
- Export... builds a document from the notes: choose Word or Markdown and the sections (and the transcript if you want
  it), edit the text, then save where the Windows Save dialog says. Edits change only
  the export, never the notes. Notion and Google Docs export come with those integrations.
- Delete call... says how many files of the call go and their size, then moves them to the Recycle Bin (restore them
  from there), the call's folder too when it holds only this call; its tasks leave the tracker. Never during a call.
- When you rename the speakers after the notes were written, the Summary and Transcript tabs say the notes still use
  the old names and offer Rewrite notes, which writes them again with the new names.

Under the recent calls, This week counts the calls, minutes and tips of the last 7 days, and Search the calls finds
words in the transcripts and notes of all your calls in `Documents\Pacenote`, best match first, on the PC (nothing is
sent). A result opens its call page.

Insights under This week shows a period as on the Mac: today, this week, last week, this month, the last 30 days or
days you choose, compared with the same days one period back. Four numbers (calls, time on calls, prepared calls,
the busiest day), the minutes of every day as bars (click a day to see its calls, click it again to go back), the
calls of the period (a click opens the call page), how the calls went (your share of the talk, calls without a
decision, open questions, decisions per call with and without a brief), the period in short and this month's Claude
spend against your monthly limit. Sales calls only narrows it to calls with a sales picture.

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

## The tips window

The tips window's buttons work as on the Mac: rate a tip (used, partly, not useful, with a reason), edit or hide a
card, pin it, mark that you said it, Shorter, the agenda and the On you list (tick, undo, mark as mine), naming a
speaker, correcting the call's context, the Questions tab and opening a source of a tip (a file in its app, a link in
the browser). Ratings and edits are kept on the PC in `edits.jsonl` and next to the call, so the tips learn from them
as on the Mac. The window's menu opens Home, Settings and the Windows sound settings.

## Notices and questions

What Pacenote has to tell you comes as a notice in the main window, never a Windows alert: the AI way is missing, the
tips engine stopped, the notes were not written (with Try again), a shortcut is taken, the microphone is muted while
you speak. A notice with an action has its button, and the tray's tooltip says when one is waiting. A question (End
the call? Quit during a call?) shows in the window you are in, one at a time; End call in the tips window and in the
tray asks first.

## Settings

- Tips: how often tips come (off, fewer, normal, more), the agreement check, hedges, answer any question, speakers,
  hide the tips window from screen sharing by default, the floating call controls and web sources for questions.
- Your names: the names and spellings people use for you, so the notes and the On you list know which lines are yours.
- Call agent: on or off, its model, a spending limit per call and whether it may act on its own.
- Spending: a soft and a hard limit per call and a monthly limit for the AI.
- General: start Pacenote when you sign in to Windows (it starts in the tray) and the look (light, dark or the Windows
  setting).

The settings are kept in `settings.json` in the data folder and reach the tips engine at the start of each call.

## Help and diagnostics

Settings > Help and diagnostics:

- Ask about Pacenote: a question in plain words, answered from this guide and the help cards (with your key or Claude
  Code; without either, the closest help card answers). Only the question goes to the AI.
- System check: Windows, the speech engine, the recorder, the speech model, the audio helper (a helper that does not
  answer counts as not working), microphone access (with a button to Windows privacy settings), the AI way and free
  disk space, each with a plain state.
- Copy diagnostics puts a short text on the clipboard: versions, the check and the last lines of the logs. Save a support
  bundle writes `Pacenote-diagnostics-<date>.zip` (the logs and the state files) to `Documents` and shows it in
  Explorer. Both cut your user folder and anything that looks like a key, hold no transcript and no call, and are never
  sent: you choose whom to give them.

## Links

`pacenote://call/<id>` (Copy link on the Mac, or a Notion page) opens that call's page when the call is on this PC.
`pacenote://start?title=...` opens Home with the title filled in; it never starts recording, you press Start call.
A project or a meeting in the link is not on Windows yet, so a new call opens without it and a notice says so. An
invitation link brings Pacenote forward and says to answer it on the Mac for now. A damaged link opens nothing. Windows
asks once which app opens Pacenote links; Prod takes them when Prod and Dev are both installed.

## Updates

Prod and Dev each have their own signed feed, next to the line's Mac download: Prod at
`https://pacenote.bodco.pm/win/latest.json`, Dev in the `updates/win/` folder of the Dev server.
The app looks for an update by itself at start and every 12 hours, and when you press Check for updates. It says when
one is there; Install update checks the signature, installs it and restarts. Updates never install during a call. A
local build without a key says so. The installer itself is on the download page, next to the Mac button of each line.

## Not on Windows yet

Projects and the project registry, the Meeting Sheet, preparation through another AI, preparing again during a
call, Notion, Google and the calendar (so the offer to start tips has no meeting title and skips browser meetings, and
a meeting does not open from a calendar row yet), Google sign-in, organizations, installing the meaning search model,
recording the call's sound or screen, moving a call to another project, exporting to Notion or Google Docs, and the
team views. See docs/parity.md for the plan.

## Files and logs

`%APPDATA%\LiveTips` (Dev: `LiveTips-dev`): `logs\recorder.log`, `logs\tips-engine.log`, `logs\notes.log`,
`logs\quality.log`, `logs\prep.log` (the preparation's errors), `logs\window.log` (the tips window's messages), `state\status.json` (the running call),
`state\shortcuts.json` (your call shortcuts), `state\strip.json` (where the call strip sits),
`state\mic-holders.json` (the apps holding the microphone during a call, names only), `state\meeting.json` (the two
Meetings settings),
`config.json` (your recorder settings, kept across updates), `settings.json` (the app's settings), `edits.jsonl` (your
ratings and card edits).
