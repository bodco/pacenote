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

The installer's version is the Mac app's version (the latest release in the changelog); Windows stays a preview. The
data the app saves is `%APPDATA%\LiveTips` (Dev: `LiveTips-dev`), the Claude key in Credential Manager and the calls
in `Documents\Pacenote` (Dev: `Documents\Pacenote Dev`). The installer and the uninstaller never delete these places,
and the uninstaller lists them when it finishes; delete them yourself if you want them gone. Installing a newer version
over an older one may run the old uninstaller first: it shows the same list, and the new version uses the data again.
The uninstaller's "Delete the application data" box removes only the folders named after the app id,
`%APPDATA%\<app id>` and `%LOCALAPPDATA%\<app id>`, not the places above.

### SmartScreen on an unsigned download

A file downloaded in a browser carries a Mark of the Web (a `Zone.Identifier` stream with `ZoneId=3`). The installer is
not signed with a purchased certificate, so Windows may show "Windows protected your PC": choose More info, then Run
anyway. Nothing else should be turned off. This is the standard Windows prompt for an unsigned download; the exact
screen on a Pacenote installer has not been checked yet, and neither have the button names on a Windows in another
language (they follow the language of Windows).

## A call

1. On Home, type the call's title, choose your language and press Start call (the tray menu has Start call and End
   call too). Home lists your recent calls from `Documents\Pacenote` with their title, date and length; a call with
   notes opens them inside the window. Settings holds the key, the speech engine (with Remove), the speed test,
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
