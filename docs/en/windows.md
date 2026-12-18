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
   updates, the interface language (English or Ukrainian, the tray follows it and the call's service lines use it) and
   About with the version, the data folder and the server.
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
   it had and how often HELP NOW was pressed (counted on the PC, nothing is sent); with a key, the notes of the call
   follow within a minute and appear in the same window, read from the local file and drawn by the app (a link in
   the notes is shown as text, it never opens). Open folder shows the call's files in Explorer, as the tray's Open last
   call folder does.

The transcript and its notes are in `Documents\Pacenote` (Dev: `Documents\Pacenote Dev`), one folder per call, in the
same layout as on the Mac.

## Earlier calls

Every call in the recent list opens its call page:

- Summary: the call's numbers (length, lines, tips, HELP NOW) and its notes, drawn inside the window.
- Transcript: every line with its time and speaker, and a box to find words in it.
- Tips: the tips that were shown during the call, with the sentence to say when a tip had one.
- Follow-up: Write a follow-up email makes a draft email to the people on the call with your Claude key (the same
  draft the Mac writes). Nothing is sent: edit the subject and the text, then Copy, or Open in mail, which opens a new
  email in your default mail app (a long text is copied and you paste it).
- Recording and Sales: the call's recording, played inside the window, and the Sales section of a sales call
  (see Recording the call and Sales mode).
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

## Recording the call

Record on Home (Off, Sound, Sound and screen) records the call next to its transcript; Settings > Call recording sets
the default (Record every call) and the rest:

- Sound: what the computer plays and, when Mix in my microphone is on, your microphone, mixed into one AAC file
  (`<call>.recording.m4a`, about 43 MB an hour). Sound and screen adds the video (`<call>.recording.mp4`): HEVC where
  the computer has an HEVC encoder, else H.264, in three qualities (Light, Standard, Sharp, with their size an hour).
- What to record: the screen, or one window. Record by default > The call's window finds the meeting app's window
  (Teams, Zoom, Meet in a browser, and the others the Mac knows); when Take the call's window without asking is off,
  or no call window is found, the picker opens with screen and window previews and the call's window marked. Windows
  draws a thin yellow frame around what is recorded. Pacenote's own windows are never in the recording.
- During the call the main window and the tips window show the recording line: the time, Pause and Resume, Change
  what to record (screen recording) and Stop recording. Turning your microphone off (Ctrl+Alt+M) also takes it out of
  the recording; a paused part leaves the paused time out. Starting again after Stop adds a new part.
- Telling the others: Say it aloud speaks the consent text through the computer's voice when listening starts, Copy
  the text for the meeting chat puts it on the clipboard to paste. When the call is also recorded, the text says so;
  both texts can be changed in English and Ukrainian. The call's notes keep a line that the others were told.
- The call page lists the recording's parts with their length and size; Play plays a part inside the window (it is
  never handed to another app).

Recording uses Windows' own capture (Windows.Graphics.Capture), the sound output (WASAPI) and the system's encoders
(Media Foundation); nothing is installed for it. It needs Windows 10 version 2004 or later.

## Sales mode

Sales mode on Home turns the call into a sales call with a qualification method (BANT, MEDDIC and the other methods
of the Mac, the core ones first). During the call the tips track the method's criteria and the deal; after it, the
call page shows the Sales section: how many criteria are known, the plan's points, the next step and the deal's risks.
Click a criterion to correct it (open, partly, known); the score is computed again. Settings > Answer cards keeps
ready answers in `pacenote/answer-cards.md` of the calls' folder (the Mac's file): a question that matches shows your
answer in the tips.

## Presentations and rehearsal

Meeting > Presentation on Home makes the call a talk. Choose the deck reads a PowerPoint deck (`.pptx`): its slides,
their text and the speaker notes, and the slide pictures when PowerPoint is installed. PDF and Keynote decks are not
supported on Windows yet. Minutes and Who presents which slides (for example `1-4 me`, `5-8 Emily`) give the talk its
times and owners; Your talk shows every slide with its time and what you say, to change them.

During the call the tips follow the talk: the slide you are on, what to say, the time left and when to speed up. When
the slide show runs in PowerPoint, the tips window follows its slides by itself (hidden slides are counted as
PowerPoint counts them); Stop following leaves it to you.

Rehearse walks through your slides with a clock, then asks the questions a listener might ask and scores your written
answers with your Claude key (or Claude Code). The result shows the score, the time against the plan, the slides that
ran over, and Apply to the talk takes the shorter texts and better answers into the talk. Nothing is recorded.

## Updates

A build with an update key checks the line's feed (Prod and Dev each have their own) when you press Check for updates,
installs a signed update and restarts. Updates never install during a call. A local build without a key says so.

## Not on Windows yet

Projects and the project registry, preparation before the call, Notion, Google and the calendar, Google sign-in,
organizations, installing the meaning search model, the call agent, the tips window's settings,
ratings and edits (they are logged), and the menu's other items. See docs/parity.md for the plan.

## Files and logs

`%APPDATA%\LiveTips` (Dev: `LiveTips-dev`): `logs\recorder.log`, `logs\tips-engine.log`, `logs\notes.log`,
`logs\quality.log`, `logs\window.log` (the tips window's messages), `state\status.json` (the running call),
`config.json` (your recorder settings, kept across updates).
