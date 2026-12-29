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
2. The first start is a guide of six steps, and it resumes where you stopped if you close the window: a welcome (what
   Pacenote does, and that audio stays on this computer), the speech engine, the speed test, the microphone check, your
   AI for tips and notes (Claude Code, a ChatGPT account or a Claude API key; you can skip it) and "You are ready". It
   stands in the same frame as the app, a card for the step and the list of steps beside it; the install says what it
   does in plain words and keeps pip's own lines under Details, the speed test shows how long it has been measuring
   (the first run also downloads the speech model and can take a few minutes), and a microphone that does not answer
   gets its advice in sight. The New project window has the same frame. Later starts open Home. The welcome also checks this PC
   before anything installs (Windows, WebView2, disk space, the audio helper and the rest of Help and diagnostics),
   one quiet line each; a check that is not right says why, with Copy diagnostics, and never stops you.
3. The speech engine step installs Python 3.13 from python-build-standalone and the packages, each checked against a
   pinned SHA-256, into `%APPDATA%\LiveTips` (Dev: `%APPDATA%\LiveTips-dev`). It takes a few minutes and shows its
   progress. A new Pacenote version with new pins offers to update it in Settings: the packages are rebuilt from the
   new list in a side folder and swapped in whole, so nothing old is left behind. If any step fails, or Pacenote is
   closed half way, the Python and packages that worked before are put back untouched; calls start again once the
   update has finished, so try it again when the connection is back. Downloads follow `HTTPS_PROXY` / `HTTP_PROXY` or
   the proxy set in Windows (a proxy auto-config script is not read: set `HTTPS_PROXY` then) and time out instead of
   hanging. A proxy setting that cannot be used is named, and a network failure says what could not be downloaded,
   which host could not be reached and to check the connection or the proxy. The free disk is checked first, and the
   message names the MB needed and free. Settings shows whether the engine is installed, its Python version and its
   size, and removes it: Python, packages and models, the voice model too; your settings, calls and logs stay, and it
   is refused while a call, a speed test or a preparation runs. The shell commands behind it are `pn_engine_info`
   (also a fingerprint of the package list and the downloaded models) and `pn_engine_remove`.
4. The speed test says in plain words whether this computer keeps up with live speech (calls stay on Small on Windows;
   if it does not keep up, it says so plainly: the accurate model stays because Windows has no lighter live one, the
   transcript may fall behind and says how far, and nothing is lost).
5. The microphone step checks that Windows lets Pacenote use the microphone and opens Windows privacy settings when it
   does not. While the step is open it shows, live, whether Windows lets apps use the microphone, so turning access on
   in privacy settings shows at once. A build without this check says "Not available in this build" and goes on.
6. The Claude API key is kept in Windows Credential Manager for this computer and reaches only the tips engine and the
   notes, never a file or a log. The field is there even when a key is saved, to replace it. You can add or remove it
   later in Settings.

Prod and Dev install side by side and never share data, keys or updates. Dev shows a small Dev label next to its
name, as on the Mac.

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

## The window

The side menu on the left is the Mac's, in the same order: Call (a menu with New call, Plan a call and Transcribe a
recording), Day (Home), Calls (your past calls by day with a search and a project filter, the week and Statistics), Tasks (the Tracker), Team (for
a team lead), Search (when you have calls) and, under a line, Console (the web console in its own window) and
Settings. The header has the search of the calls too. Every item is a button that Tab and Narrator reach; in the Call
menu the arrow keys, Home and End move, Enter chooses and Escape closes it. The first run, a call and the screen after
it keep the whole window, without the side menu.

Home is your day, as the Mac's Day screen. On top is the next call: its name, its time ("in 10 min" when it is close),
whether its Meeting Sheet is ready, and one main button: Prepare before the call is prepared, Start call once it is
(the other one stays next to it, with the call's languages). Beside it, This week shows Monday to Friday (a weekend day
joins when you are on it or a call is on it) with a dot per call, and the open day as a time line in your projects'
colours (a call is coloured when its title names one of your projects); a recorded call is quieter, a call that was not
recorded has no fill. Click a call to open it on top, or a day to see that day. When two calls are at the same time,
Pacenote never picks one: it asks "Which one are you joining?", and after your choice the other call stays as a line
with Swap (the choice is kept in `day-choices.json`, the Mac's file). Under the next call are Start a call now (the
form of a call by hand), what still needs you (the speech engine, the AI way, Continue call) and your recent calls with
All past calls. Tasks and On you are in Tasks, the numbers in Calls > Insights, the search in the header, and Plan a call
and Transcribe a recording in New in the side menu.

Settings has its own menu of groups on the left and one page on the right, with the Mac's names and order: Account, Team
(only for someone who may set a team's standard), General; Projects, Storage, Call recording, Transcription; Integrations, AI; Components, Usage,
Help, About. The Mac's pages Meeting Sheet and Modules have nothing on Windows yet, so they are not listed. General holds
the look, tips, answer cards, meetings, the window language, call shortcuts, views, the data folder and Privacy; Projects
the project list, the Company playbook and Project memory; Transcription the dictionary, names, the speed test and Load
mode; Integrations Google Calendar, Outlook, Notion, HubSpot and Google Drive; Components the speech engine; Usage opens
Insights. AI is one page: what is connected and the Claude key on top, and under Advanced the AI of each job, the order the
switch tries, the models, the call agent, the spending limits and Local AI. The search on top lists the settings it
finds; a click opens the page (and Advanced when the setting is in it) and marks the setting for a moment. Ctrl+F
focuses the search, Escape clears it.

## A call

1. On Home, press Start a call now (or New > New call), type the call's title, check the call language next to Start call and press Start call (the tray menu has Start call and End
   call too, under two lines that say whether a call is running and this month's Claude spend against your limit). Home lists your recent calls from `Documents\Pacenote` with their title, date and length; a call opens
   its call page (see Earlier calls). Settings holds the key, the speech engine (with Remove), the speed test,
   updates, the interface language (English or Ukrainian, kept for this line only, so Prod and Dev can differ; the
   tray, the tips window of the next call and the call's service lines follow it) and About with the version, the
   data folder and the server.
   The call language is the button next to Start call. It opens the whole list of languages the speech model knows, with
   a search; tick up to five, the first is the main one (Make main changes it). One language: everyone is written in it,
   other languages come out translated. Several: each speaker is written in the language spoken; the speech model hears
   each phrase once for both its language and its text. The last choice, here or
   in the tips window, is kept for the project; until you choose, a call starts with the project's own languages, else
   Ukrainian and English together, whatever the language of the window.
   Under the title, Meeting sets the call's type (Regular, Presentation, Interview with your role in it, or Transcript:
   the transcript and the notes without tips) and Audience who it is with (Auto, Client, Team). A regular meeting
   starts with the setup of its last call: type a title you used before and its type, audience and role come back.
2. Projects: a call belongs to a project, a folder with the project's files (Start call shows the current project,
   a picker and New project). New project asks for a name, a new folder (made under your projects folder: `~\work`
   when it exists, else `~\Pacenote Projects`, made by itself) or a folder you already have, a few lines about the
   project, the languages of its calls and of the client (the same list) and its links. Settings > Projects lists them
   and changes these languages under Languages; Remove takes a project off the list and leaves its folder
   and files where they are. Calls of a project are kept in its folder (`live\<date>-<title>`); without a project
   they stay in `Documents\Pacenote`.
3. Meeting Sheet before the call: Start a call now, Plan a call and the Prepare button beside every call of the week's
   time line open the same form (only the main button differs: Start call for a call by hand, Open the Meeting Sheet
   for a planned one), so the name of a planned call is never typed again. Open the Meeting Sheet opens the
   preparation as Quick on the call's own page; choosing Expert widens the page to the whole window and keeps what you
   typed, and Back to the form and the page again keep it too. Prepare stands in the head of the preparation and again at its very
   end, after every field and the last Meeting Sheet, with the same action, and the message of a failed preparation is
   shown just above that last button. A failed start is told at the bottom of the form, and the form stays as you
   typed it. Quick takes what you know about the call and its
   sources (one per line: a file or folder, a link, a note) and Prepare Meeting Sheet builds the Meeting Sheet from the
   project's files, your earlier calls and the sources: the blocks of facts, the readiness, and the Meeting Sheet, cards and
   facts the call uses. Expert also picks the meeting type and its blocks, checks which sources can be read and
   whether they fit one pass (too much offers several passes or shortening each source), and researches a site (it
   lists the site's pages, you tick them, they are read as sources). It uses your Claude key when there is one, else
   Claude Code signed in on this PC; a failure names the missing piece (no key, Claude Code not signed in, no
   connection, a limit). With no project, Prepare offers New project and then prepares.
   Open in Pacenote browser opens a page (the address you type, or the first link of the sources) in Pacenote's own
   window, as on the Mac: a private window, so a sign-in there ends when you close it, and Pacenote never signs in
   for you. When the page you want is shown, Add this page to sources reads it: it scrolls to the end, opens "see
   more" and saves the main content into the call's folder with emails and phone numbers removed. For a LinkedIn
   profile you first tick the detail pages to read too (experience, education, skills, certifications, languages);
   they open one by one with a short pause. A page that is empty or asks to sign in is not added.
4. The sheet shows under the button: Sheet (correct a fact by clicking it, add or remove facts, hide, show and order
   blocks, settle facts the sources disagree on), Readiness (what is missing: ask it on the call, mark it right, look
   again, or drop it), Meeting Sheet (tick its checklist, Correct the Meeting Sheet to edit the whole text; your text is what the call
   uses), Versions and Export (PDF, Google Doc, Word, Markdown or Copy as rich text; sources as footnotes or a link
   next to each fact; all blocks, a choice, or For a colleague without My focus and Red lines). A line says how old the Meeting Sheet is and how many files changed since; Refresh rebuilds it, never
   by itself. A sheet made today for the same title shows again instead of a new one. Start the call with the same
   title and the Meeting Sheet, cards and facts join it. A Meeting Sheet made for another title never joins.
5. During the call, Prepare now (or Prepare again) builds the sheet again with what was said so far and an optional
   correction; recording and tips keep going meanwhile, and if it fails the call keeps the previous sheet. A meeting
   that another Pacenote window already records is not recorded twice: Start call says so.
   Start recording says when the recording begins: When the other side speaks (the default, as on the Mac) opens the
   tips window first and waits, Right away records at once. While it waits, Start now in the tips window, in the call
   strip or in the main window starts it; a call from a calendar event with a meeting link, or one started while a
   meeting app already uses the microphone, also starts when you speak. The choice is kept on this PC.
6. Pacenote records two channels: your microphone (the Windows default input, followed when you plug in a headset) and
   what the computer plays (the other side of the call, captured from the sound output, no virtual driver).
7. The tips window opens at the top right of the screen, on top of other windows, and is hidden from screen sharing
   and screenshots. It is the Mac's tips window: the transcript, the tips, HELP NOW and typed questions, pause, mute
   and End call. It does not take the focus from the meeting when it opens or when a tip arrives; click into it to
   type a question. A tip's buttons work as on the Mac: rate it, Shorter and Said reach the tips engine.
   The header holds only On me (when something is open), Pause, End call and the three dots. The microphone switch,
   proactive tips, the call language, the transcript, Home and the call recording (Record the sound and the screen, or
   only the sound; Pause, Stop, the window or screen, its settings) are in the three dots, each as before, with its
   current state in the words. Listening, Paused and Mic off show as a word in the header. A recording that runs shows
   as Screen recording 12:35 (or Sound recording) with its own mark, and an audio problem says Audio is not captured, so
   the two never read alike. The current tip is never cut off: a long one scrolls inside its card, and an arrow with a
   fade at the foot of the card shows that there is more. Shortcuts are named by their Windows keys (Ctrl+Alt+H, P and M
   by default, or what you set in Settings); the Mac's signs never show, and a key that Windows does not have is not shown.
   The Correct context button is in the strip under the header, as on the Mac: it puts `/context` in the question
   field, you type the correction and press Enter (typing `/context` yourself works the same). It takes effect at
   once; Windows makes no new preparation after it.
   The call type you pick in the tips window's menu (client call, stand-up, daily, 1:1, rehearsal) is kept for that
   meeting (the same title) and the next call of it starts with it; Reset lets Pacenote decide again.
   With Settings > General > Tips > Compact card, the call opens as a small card at the top centre of the
   screen, under the camera, with one tip at a time; Expand (or the end of the call) turns it into the full window.
   Controls that need something Windows does not have yet (the preparation strip, the project bar, the Meeting
   Sheet and switching calls from the menu) are not shown there.
   Without a Claude API key and without Claude Code, HELP NOW and a typed question show a line that tips need the key
   (add it in the main window). If the tips engine stops during a call, Pacenote starts it again once by itself; the tips
   you have stay and are not repeated, and what was said meanwhile gets no tip. If it stops again within five minutes, or
   did not start at all, a notice says so with Try again, and a question gets a line with where the reason is
   (`logs\window.log`, `logs\tips-engine.log`). The recording, the transcript and the notes go on all the time. The window follows the interface language chosen for the call, and remembers its size and place between
   calls (it comes back to the top right if that monitor is gone).
   Next to it a low call strip stays on top during the call, hidden from screen sharing too: Show tips, pause,
   HELP NOW, microphone and End call. A click on it never takes the focus from the meeting. Drag it by the bar at its
   left end; it keeps that place for the next call and comes back onto the screen when a display is unplugged.
8. While a call runs, three shortcuts work from any app: Ctrl+Alt+H for HELP NOW, Ctrl+Alt+P to pause or resume the
   tips and the transcript, Ctrl+Alt+M to turn your microphone off or on (the Mac's Control-Option-H, P and M). Change
   them in Settings > General > Call shortcuts: press Change and the new keys (with Ctrl, Alt or Win), or Default. Pacenote
   refuses keys that another action or another app already uses and says so; a change during a call works at once,
   and the tips window and the strip name the new keys. They are free again after the call. If another app takes one
   later, the call goes on without it and a notice says which.
9. The main window shows the call time, the line count and, when the speech model falls behind, how many seconds the
   transcript lags. "Can't hear the other side" means the call's sound gave only silence for 45 s while an app was
   playing: check which output the call app uses. "Windows blocks the microphone" and "The microphone gives no sound
   at all" are about your side, see below. A quiet room is never a warning. During a call the recorder runs at a lower
   priority, so the call app and the browser go first, and the speech model uses 3 or 4 threads (3 on a PC with fewer
   than 6 physical cores, never more than before); the window does not redraw its clock while it is hidden or minimized.
10. End call writes the end of the transcript. The main window then says how long the call was, how many lines and tips
   it had and how often HELP NOW was pressed (counted on the PC, nothing is sent); with a key, the notes of the call
   follow within a minute and appear in the same window, read from the local file and drawn by the app (a link in
   the notes is shown as text, it never opens). Under the notes, here and for an earlier call opened from Home, Copy
   puts their Markdown on the clipboard and Save as Markdown asks where to save a `.md` file. Open folder shows the
   call's files in Explorer, as the tray's Open last call folder does.
   End call ends the call at once, also when the speech model is behind: what is still to transcribe is finished in
   the background ("Finishing transcript in the background. You can start the next call, nothing is lost."), and the
   notes follow once it is done. If you quit meanwhile, Pacenote finishes it the next time it starts:
   also when you moved the call to another project, and it waits while the project folder is not reachable (a drive
   offline) or the transcript cannot be written; only a call you deleted loses that audio. A call whose
   recorder stopped by itself (for example while the speech model loaded) ends too and says why; with no lines it gets
   no notes.
11. Hanging up ends the call. When the meeting app (Zoom, Teams, a browser with Meet) has held the microphone for 10 s
   and then lets go, and the computer's sound has also been quiet for 20 seconds (a webinar you only watch holds no
   microphone), the tips window asks "The meeting has ended? Stopping the call in 5 s" with Keep recording and Stop
   now, and a notification says the same. The microphone or the sound coming back hides the question. A call with no
   meeting app (in person) is never stopped this way. Settings > General > Meetings > Stop the call when the meeting ends (on).
12. With no call running, Zoom or Microsoft Teams taking the microphone shows a notification and a banner on Home:
   "Zoom is using the microphone" with Start tips (an untitled call is named "Zoom meeting") and Not now, once per
   meeting. Pacenote never starts recording by itself. Settings > General > Meetings > Suggest starting tips when a meeting app
   takes the microphone (on). With a Google or Outlook calendar connected, a calendar call that begins now (from 5 minutes
   before its start to 5 minutes after) is offered by its title while another app, a browser with Google Meet too, uses
   the microphone: "Start tips for Weekly sync?". Start tips starts the call for that event; the meeting is not opened
   again.

The transcript and its notes are in the project's folder, or without a project in `Documents\Pacenote` (Dev:
`Documents\Pacenote Dev`), one folder per call, in the
same layout as on the Mac.

## When the microphone is blocked or silent

During a call the call screen shows one of these warnings (in a Ukrainian window, in Ukrainian):

- **"Windows blocks the microphone"**: the Windows privacy setting does not let Pacenote use the microphone. Open
  Settings > Privacy & security > Microphone, turn on Microphone access and Let desktop apps access your microphone.
  You do not need to restart the call: Pacenote tries the microphone again within a minute and the warning goes away
  once it hears you. The other side is still recorded meanwhile.
- **"The microphone gives no sound at all"**: for a minute the microphone has given only digital silence (exact zeros,
  not a quiet room) or no audio at all. Check that the microphone is on (a hardware switch or a headset's mute), that
  it is not disabled in Settings > System > Sound, and which input is the default there. Windows may give silence
  instead of an error when the privacy setting blocks the microphone, so check Settings > Privacy & security >
  Microphone too (see the entry above). A headset whose noise
  suppression cuts to exact silence may show it while you only listen; it goes away as soon as you speak.
- `logs\audiocap-mic.log` has the reason in its own words: a blocked microphone is a `mic-blocked:` line.

## Transcribing a recording

Transcribe a recording (New in the side menu, or a call that was not recorded on Home) turns an audio or video file (m4a, mp3, wav, aac, flac, ogg, opus, wma, mp4, mov, mkv,
webm, avi, wmv) into a transcript like a call's, with the same speech model and voices. Choose file, check the title,
the languages spoken (the same list; the call languages by default, Ukrainian and English until you choose others) and how many people
speak (or let it find out), then Transcribe. It shows the step, the time done and the last lines, and Stop ends it.
Everything runs on this PC; the source file is not changed. The transcript joins your calls in `Documents\Pacenote`
(Open the call opens its page). Not while a call runs.

A link works too, once the optional Link downloader is installed: Install in the same card downloads yt-dlp's own
Windows build from GitHub (24 MB) and refuses it when its checksum is not the one Pacenote was built
with; the same check runs before every use, and Remove deletes it. Then paste a YouTube, Google Drive, Dropbox or direct
link into Link. An empty title takes the link's own, the call gets the link's upload date, only the sound is downloaded
when the site offers it apart, and the download is deleted after the transcript. The first start of the downloader can
take half a minute while Windows checks the file. A link that needs a sign-in (a private video, a Drive file that is not
shared, most Vimeo videos at the moment) cannot be downloaded: share it with Anyone with the link, or download the file
yourself and use Choose file. A live stream is refused. Sites change, so an older downloader stops reading some of them:
the card then says so, a newer Pacenote brings a newer downloader, and Update in the card replaces it.

## Continuing a call

For 60 minutes after a call ends, Home and that call's page show Continue call (as the Mac's menu bar and call page
do), unless another call started since. Continue starts the same call again with live tips: the transcript goes on in
the same file after a `--- call continued HH:MM:SS ---` line, with the same title and languages, and the notes are
written again for the whole call when it ends. A call whose transcript was moved or deleted cannot be continued, and
one whose transcript is still being finished in the background asks you to try again in a minute.

## On you

On you, on top of Tasks, lists what you promised on recent calls, newest first, with its due day, and under Promised to you
what others promised you. Tick an item when it is done (Closed keeps the last ten, untick to reopen), Not a
commitment removes one, Open the call opens its call page, and a "we will try" waits for your OK until you agree it.
The list is the project's commitments register (`Documents\Pacenote\live\commitments.jsonl`), the same file the tips
window fills and the Mac reads; rehearsals never show.

## Earlier calls

Calls in the side menu lists your recorded calls by day, the newest first (Today, Yesterday, then the date). A row is the
time, the name and a square in the colour of its project (the project named in the call's title, else the project of
the window; pick a colour under Settings > Projects); a word stands in the row only where the notes are missing, and
the length is in the hint. Find a call narrows the list by name, the project menu (shown when the calls belong to more
than one project) by project, and Clear the filter brings everything back. Statistics opens the numbers, Hide takes a
call off the list, and the search of the call texts and Ask are under Search in the texts of the calls.

Every call in the recent list opens its call page:

- The page is laid out as on the Mac: Back at the top left, the title and the date, Follow-up and the three dots (Tips
  shown, Open folder, Export, Change project and Delete call in red), and the tabs Summary, Tasks and Transcript. The
  Summary comes first: the call's numbers, the notes, then the Decisions and Risks you edit in place (the notes no
  longer repeat them; Copy and Save as Markdown take the full notes). The recording, Google Drive, Google Meet,
  HubSpot, Sales, the series, the analysis and the server copy stand in the column beside it. Tasks lists the call's
  tasks: who, what and by when.
- Before a call, Start a call now and Plan a call (Prepare on a call of the day opens it with the call's title) have Open the Meeting Sheet
  under the call's title (once a title is typed); Back returns to the form, and its Start keeps the calendar event.
  The call's own page has Back at the
  top left and the tabs Preparation (the whole Meeting Sheet: what you know, the sources, Prepare, the blocks, the
  readiness, the versions, the export), Tasks (On you) and Earlier calls (the calls with the same title,
  newest first; each opens its page, and Back returns to the preparation).

- A call without notes has Make meeting notes, as on the Mac. When Pacenote was closed after Stop and before the
  notes (or while they were written, or stopped by force), it writes them at the next start by itself: once, one call
  at a time, never during a call and never for older calls that had no notes. After three failed starts it stops
  trying and the button is the way. Notes written this way do not add the call's Notion page, tasks or analysis.

- Summary: the call's numbers (length, lines, tips, HELP NOW), its Decisions and Risks and its notes, drawn inside the
  window. Decisions and Risks are edited row by row: change a line, remove it with x or type a new one and press Enter.
  An edit is kept with the call (its history stays) and wins over the notes for that list from then on. The Agenda
  shows how many points were discussed; a click on a point's state moves it on (not raised, raised, discussed,
  skipped), and its lines are edited, removed and added the same way.
- Series: the other calls of this call's series (calls of the project with the same title), each opens its page.
  Show series opens the page of the series, as on the Mac: the coloured head with the next call (the next event of your
  calendar with the series' title) and Open the last call; Left open (the promises not kept, yours first, then the
  questions the last call left, with how long each has been open in the hint); Changed since last time (the last call's
  decisions, and what was closed after the call before it, struck through); Past calls with their decisions in the hint;
  and Decisions in force from the project's decisions list. A row opens the call it belongs to.
  Series picks earlier calls of the project into it by hand (suggestions by a similar title, or search by title or
  date), takes a call out or renames the series. Nothing is added without your click, and the next Meeting Sheet for that
  title reads the series' calls and its open commitments.
- Analysis: Analyse with... scores the call against a standard (Regular by default, or Project and Product, Customer
  success, Recruiting, Support) on your own AI: a score, what went well, what to say differently next time and each criterion
  with the words from the call. It is one request on your key or Claude Code (on a key at most $2 a month), the runs
  stay with the call (the last five), and only you see them. A call under 3 minutes, or with under 10 of your own
  lines, is too short to judge. Sales scores the call by its sales method (the one chosen for the call, else Essentials)
  plus the Sales criteria. Analyze each call after it ends runs the analysis once by itself after the notes: it starts
  on when your organization has set a standard and off in a personal space, until you change it. Delete analysis
  removes every run of the call from this PC (not while a run is under way); the call itself stays. When an automatic
  analysis did not run, the page says which limit stopped it, with its numbers (for example the call's length against
  the minimum, or your own lines against the 10 needed), and offers Run anyway where the limit is the number of your
  own lines.
- Transcript: every line with its time and speaker, and a box to find words in it.
- Tips: the tips that were shown during the call, with the sentence to say when a tip had one.
- Follow-up: Write a follow-up email makes a draft email to the people on the call (the same draft the Mac writes),
  with your Claude key or through Claude Code. Nothing is sent: edit the subject and the text, or type what to change
  ("shorter", "more formal") and press Revise, then Copy, or Open in mail, which opens a new email in your default mail
  app (a long text is copied and you paste it). As on the Mac, the draft learns from you: what you ask Revise to
  change and the lines you change by hand are kept on this PC, and a correction you make on two or more calls goes
  into every new draft ("Uses 2 of your recurring corrections").
- Recording and Sales: the call's recording, played inside the window, and the Sales section of a sales call
  (see Recording the call and Sales mode).
- Open folder shows this call's files in Explorer.
- Export... builds a document from the notes: choose Word, Markdown or Google Doc and the sections (and the transcript
  if you want it), edit the text, then save where the Windows Save dialog says, or Make a Google Doc in the Drive
  account's My Drive (see Google Drive), which opens in your browser. Edits change only the export, never the notes.
  Notion export comes later.
- Pacenote server: with Settings > Projects > Sync to Pacenote server on for the call's project (off by default) and
  a Pacenote account signed in, the call's notes, decisions, tasks, risks, its Meeting Sheet and its numbers go to the
  server after the call, as on the Mac; never the audio, the transcript, the tips or the participants' emails. The
  call page's Server line says synced, waiting or why not, with Sync now; Don't sync this call keeps one call back.
  An opened call page, an edited decision or risk and rewritten notes send what changed; after Pacenote starts, the
  calls of the last 30 days that waited are sent too. A call stopped before anything was recorded is never sent.
- Changes made on your phone: a task you tick, a task, decision or risk you edit and a note you add in the Pacenote
  phone web app come to this computer, as on the Mac. Pacenote asks the server every 2 minutes while its window is in
  front, every 10 minutes in the background, when you come back to the window and when you open the Tracker or a
  Meeting Sheet; Refresh in the Tracker asks at once. The phone's note stands at the end of the call's notes under
  "From your phone" with its time, and stays there when you rewrite the notes. If the same task, decision or risk was
  changed in both places, the newer change on the server wins. A decision or risk whose text you changed here
  meanwhile keeps your text. In a project kept on the server with a read-only copy here, a phone note and a phone change to a task
  stay on the server; a decision or a risk comes over.
- Change project... moves the call to another project of yours: the transcript, the notes, the tips, the recording and
  the call's tasks go to the same call folder in the new project, and the call leaves its series. A file with the same
  name already there stops the move before anything moves. Never during a call.
- Delete call... says how many files of the call go and their size, then moves them to the Recycle Bin (restore them
  from there), the call's folder too when it holds only this call; its tasks leave the tracker. Never during a call.
  A call with a copy on the Pacenote server offers "Also delete its copy on the Pacenote server" (ticked): the server
  copy goes first, and if the server refuses (signed out, offline), nothing is deleted, so you can try again.
  A call whose notes Pacenote wrote to Notion offers its Notion page too (ticked): a page Pacenote made goes to
  Notion's trash, and on your own page only Pacenote's section is removed, the page stays. A page Pacenote cannot
  confirm as this call's is only named: open it in Notion to delete it. If Notion refuses, nothing is deleted.
  Made from this call lists the decision and risk pages the call made in Notion; they stay unless you tick "Also
  delete what this call made in Notion", and then they go to Notion's trash before the call's page.
  A call logged to HubSpot offers its HubSpot call activity (ticked) and, under Made from this call, the notes and
  tasks Pacenote created for it (kept unless you tick "Also delete what this call made in HubSpot"). Only items still
  as Pacenote wrote them are deleted, and only in the portal they were written to; one changed in HubSpot since, or
  written before this version, stays (delete it by hand in HubSpot). If HubSpot refuses, nothing is deleted.
- The Transcript tab lists the call's speakers, as the Mac's call page does: give one a name (a name another speaker
  of this call already has merges the two), pick Team or Client, Same person as... to merge, and Remember this voice
  for the voices library. Said by... on a line moves it to a speaker of this call or to a new person. The changes go
  to the named transcript and the voices library; a call recorded before Pacenote kept voice prints changes only the
  names. Not during a call.
- When you rename the speakers after the notes were written, the Summary and Transcript tabs say the notes still use
  the old names and offer Rewrite notes, which writes them again with the new names.

Under the recent calls, This week counts the calls, minutes and tips of the last 7 days, and Search the calls finds
words in the transcripts and notes of all your calls in `Documents\Pacenote`, best match first, on the PC (nothing is
sent). A result opens its call page. Ask answers a question in plain words from the same calls ("what did we agree
about the export?"): one or two sentences with the quote and the moment it was said, which opens that call. The
question and the passages found go to Claude (your key, or Claude Code without one).

Insights under This week shows a period as on the Mac: today, this week, last week, this month, the last 30 days or
days you choose, compared with the same days one period back. Three numbers (calls, time on calls, prepared calls), the minutes of every day as bars split by project in the
projects' colours with a legend (click a day to see its calls, click it again to go back; the hint of a bar gives the
minutes of each project), the calls of the period (the first twelve, Show all, a click opens the call page) and the
details as plain lines: the busiest day, how the calls went (your share of the talk, calls without a decision, open
questions, decisions per call with and without a Meeting Sheet), the period in short and this month's Claude spend
against your monthly limit. The Projects menu narrows everything to one project or to the projects of one workspace. Sales calls only narrows it to calls with a sales picture.

## Pacenote account

Pacenote needs you to sign in, as on the Mac. Signed out, the window shows only Sign in to Pacenote: you sign in
there with your email and password or with Google, create an account, reset a forgotten password or type the
two-step code, and the first-run guide comes after it. On a first run this screen installs the speech engine first
(no admin rights), because the sign-in runs on it; the sign-in form comes right after the install. Nothing with your calls, tasks, search, projects or settings
opens before that, whichever button, `pacenote://` link, tray item, notification or second start asks for it: the
tray's Open last call folder only shows the window, a meeting app or a calendar call is not offered, and a link waits
up to 3 minutes for the sign-in and then opens once. Signing out, or a session the server ended, covers the window with
the sign-in screen and closes every other window: the console, the Pacenote browser, the tips window with its
after-call screen and the call strip; the next sign-in starts at Home. A call that is running is never cut: it goes on,
with its tips window, strip and shortcuts, and the sign-in screen comes after it ends, when the tips window closes. Offline with a saved sign-in Pacenote opens as before, so a network failure never locks you out, and a build
with no account server opens without a sign-in. Your calls and files stay on this PC when you sign out;
the organization's Company playbook copy is removed, as before.

Settings > Pacenote account signs you in with the email and password of your Pacenote account (the same account as on
the Mac), creates a new one with the 8-digit code from the email, resets a forgotten password, and asks for the 6-digit
code of your authenticator app (or a recovery code) when two-step sign-in is on. Continue with Google signs you in
with Google, as on the Mac: the browser opens Google, Pacenote gets only your email, name and picture (no access to your
calendar or files, which stay with Settings > Google Calendar), and the Pacenote server gets Google's answer once.
When the email already has an account with a password, the card asks for that password once to connect Google to the
same account; after that both ways work. Google sign-in needs a build with the line's Google client. The card then shows your plan, a trial's days left
and what the plan keeps closed; Home says so in one line when the plan has no live tips. The
plan comes signed by the server and is checked on the PC with the line's key; offline nothing is taken away. The
session stays in Windows Credential Manager (`<line>/pacenote_session`), the password is never kept.

Compare plans (in the card, and from a closed feature) shows every plan you can choose with its planned price (during
the beta struck through, free now), trial, what it includes and its limits, as on the Mac. An owner or admin switches
an organization to another plan there after a confirm step that says what is added and what turns off; a downgrade
that does not fit names what to make room for. From the personal space a plan with teams starts a team organization.
A feature your plan keeps closed is never hidden: using it (Start call, Prepare, Transcribe, search, Ask, a call series,
ticking a Notion task, the follow-up, Google Drive upload, recording, rehearsal) shows why it is closed and what to do (sign in, request the
plan, compare plans, or use your own API key when tip time ran out), and nothing starts. Recording or Sales that the
plan closes leave the call to start without them. Without a checked plan (this build has no account)
nothing is closed.

Two-factor sign-in is set up there too, as on the Mac: Turn on two-factor sign-in shows the key to type into an
authenticator app (or a link that opens one on this PC), asks for its first code and then shows 10 recovery codes once,
with Download and Copy; Close waits until you saved them. Replace phone or app, New recovery codes and Turn off ask for
a current code or a recovery code first. Ask for Windows Hello when Pacenote opens your account keeps the saved sign-in
closed after each start until Windows Hello (face, fingerprint or PIN) confirms it is you, or you sign in again; the
switch stays in this PC's Credential Manager and is never sent.

### Apps (Ask your computer)

Settings > Apps lets apps you make or use ask your AI routes through Pacenote; the question runs on this computer. It is
off by default. The first time you open it, it explains what it does, and the switch works once you have read it. Let
apps use my AI routes keeps one connection from this computer to the Pacenote server while you are signed in and the
computer is awake; turning it off, signing out, another account, sleep and quitting Pacenote close it within 5 seconds.
A line under the switch says whether it is connected. Questions and answers travel encrypted, so the server cannot read
them, and none is written to a file or a log. Make token (after Windows Hello confirms it is you) shows the token once:
copy it into your app, Pacenote cannot show it again. Each token starts with the model on this computer only; tick the
routes it may use, and give it a monthly ceiling above $0 before it may use a route that costs money, which also needs
Apps may use my API keys. Revoke (after Windows Hello) stops the token on this computer at once and tells the server.
The keys of this computer and of each token stay in Credential Manager. Your Claude and ChatGPT accounts are offered to
apps only on a Mac, so their switches show as unavailable here. Asks in the last 24 hours lists each ask without its
text; 500 asks per token per day. Clear holds frees what a crashed ask left held on your monthly limit.

## Privacy

Settings > General > Privacy > Help improve Pacenote is the Mac's switch, on by default as there: it sends which features you
use, errors by code, how fast things are and, per call, how many tips came and how they were rated (numbers only),
never the words of a call, names, titles or files. Show what is sent writes the batches waiting to
`usage\next-batch.json` in the app's folder and shows the file in Explorer. With the switch off nothing is kept or
sent, and what was waiting is removed. An organization whose admins share usage (its plan comes signed by the
server, as on the Mac) is named under the switch: for work in that organization usage goes whatever the switch says;
for anything else the switch decides. Once a day, at the first start of the day, a settings snapshot says how the app
is set up as types and counts only (which AI for which job, theme, language, how many projects and calendars, whether
Google, Notion or HubSpot is connected), never a name, an address or a key. Signing in and out, and a failed sign-in
by the server's reason, are counted the same way, never with your email. The snapshot is also taken again a few
seconds after you change which AI does a job, add an AI key, or install the speech engine, Local AI or the call
agent. Each tip card the tips window shows is counted once by its type (tip, risk, answer and so on), never its text.
As on the Mac, the app also keeps the local usage log (`usage\YYYY-MM.jsonl` in the app's folder, while Settings keeps
the usage log on): event names and small numbers only. With Help improve Pacenote on, the complete days of that log go
once a week as well; Show what is sent shows that weekly count too. When the server asks the app to wait (a Retry-After
answer), nothing is sent until that time has passed, even after a restart.

Rate tips on some calls (under it, on by default as on the Mac) lets your AI (the Claude key or Claude Code) score up
to 20 tips of a prepared call of 10 minutes or more against its transcript, a few times a week. It runs a minute after
the notes, one call at a time and never during a call (a call that starts stops it, and it tries that call once more
later); a call left waiting when Pacenote quit is picked up at the next start. The transcript goes only to that AI and
the scores stay on this PC (`<call>.quality.json`, `logs\judge.log`). It works only with Help improve Pacenote on, and
turning either off stops it at once.

Console opens the web console in its own window, signed in with this PC's session (no Google there): the
organization's people, teams and projects when you run something in it, else your own use and the plans. The window
keeps nothing on disk, links that leave the console open in your browser, and signing out closes it.

Invites and the rest of an organization are in Console. In Settings > Projects, a project's Organization part shows
where its new calls go, links it to an organization project you are on (linking turns the server sync on; unlinking
keeps it), and sets its calls private by default where the organization allows private calls. A linked project has the
shared Organization project card (everyone on the project edits it; if someone saved meanwhile, your changes are kept
on top of theirs and the fields you both changed are named) and your colleagues' decisions, tasks and risks of that
project, with status, owner and due date where the server lets you change them, and Delete for everyone.

Move... next to where new calls go moves the project with its calls to another organization of yours, after a question
that says what moves: its earlier calls on the Pacenote server go too and follow that organization's rules on who sees
calls, private calls stay private, and the files on this PC do not change. Your calls are sent again at once; a
colleague's call stays where it is. A refused move, or one without network, changes nothing on this PC, and running it
again after an interruption finishes it. An empty shared card offers Copy from this PC (your project's description,
client, goal, glossary and languages; nothing is saved before Save). When someone else changed the card after your last
prep of the project, the card and the Meeting Sheet say "Project card changed by Emily since your last prep". A linked
project also has its shared context: Current state (Markdown up to 8 KB, the same for everyone, edited with a review
before Send), Sources (Drive folders and files, Notion pages and links; Pacenote keeps the link, not the file), File
index (the files people indexed, found by words here; building the index from Drive files is on the Mac for now) and
History with Restore for the card, the state and the sources. After a call with decisions or risks in a linked project,
the call page offers "Update the state of Northwind?" with the changes shown; nothing goes before Send. Like the Mac,
the preparation does not read the shared card or context yet.

Settings > Projects > Company playbook: for each team organization, how many files of its playbook are on this PC and when they
were updated; owners and admins open it in the console. Pacenote keeps a text copy in the data folder (`company`),
updates it every hour in the background and never during a call, and removes every copy when you sign out. During a
call, HELP NOW, typed questions and tips search the copy of the call's organization and say plainly when it holds
nothing; nothing is read from the internet then.

Settings > Projects > Where this project is kept moves a project between This PC only, Pacenote server alone and Pacenote
server and a copy on this PC, as on the Mac; a new account is suggested Pacenote server alone. Pacenote
first counts what would move and says it; nothing is uploaded or removed until you confirm. A move from This PC only to
Pacenote server alone uploads the files and leaves those already on this PC where they are. A call of the project that
is not on the Pacenote server yet is sent too when you confirm (its record with the summary, decisions, tasks, risks and
Meeting Sheet), and the check says how many; Sync to Pacenote server stays off. A call removed from your list, marked
not to sync, recorded with another account or that you may still continue is not sent: the move then names each such
call and why, and its files stay on this PC. The move shows its progress,
and then project memory reads your own calls of the last 90 days in the background, within your daily limit. The move
waits during a call, while the battery is under 20% (20% and an unknown level go on) and on a metered network, says
so in the window and goes on by itself when the pause ends. After each
call of a project on the server, the copy is checked, the call's files go to the server and so does the call's memory.
With a copy on this PC a call is sent right after it ends and joins the read-only copy once it is finished: it is no longer
offered to continue, and its notes and its rating are written. What could not be sent is tried again every 5 minutes and
at the next start; the project's storage card says how many files wait. If Pacenote closes in the middle of a move, the next
start says so, and the card offers Continue or Not now: the project stays in its old mode and nothing was deleted.
A project that came back to this PC can go to the server again; a service file named "(from server)" that the way back left
in a call's `.work` folder stays on this PC. Export builds a zip of
your calls and files of the project from the server, where you choose.

After you sign in, Home asks once where your projects should be kept (Pacenote server and a copy on this PC is
suggested); until you choose, every project stays on this PC as before, and Not now brings the question back at the next
start. With "Use this for all my projects" Pacenote names the projects that would move and moves them one by one only
when you click Move now; a project whose organization keeps projects on the server stays as it is if you choose This PC
only. Settings > Storage changes the default for new projects (it is kept on your Pacenote account, so another computer
sees it; chosen without network, it is sent at the next start). A project the New project wizard makes in a new folder starts in that mode;
a folder you already have stays on this PC until you move it. Under Waiting for you it lists a project whose mode was
changed on the server, with one button, Review the move: nothing moves on this PC until you confirm the check. This list
and the mode this PC agreed with the server are kept per Pacenote account, so a second account never asks about the
first one's projects. When an organization keeps a project in its own mode, the project's card says so and offers only
that mode. If you may set the organization's mode (you are an owner with that right), you can pick another one: a move to
it sets the mode for everyone in the organization, and the page says whether that was saved. A move that stopped is listed
under Waiting for you with the step that stopped it and Try again; while the server cannot say which mode
that is, nothing moves. A project the server keeps on Pacenote server alone and whose folder
on this PC is empty takes that mode at once, as on the Mac; otherwise it waits under Waiting for you. Deleting a call of a project kept on the server asks first: Export first (the default, deletes nothing
and opens Settings) or Delete everywhere. With a copy on this PC, Delete everywhere first deletes every file of the call
on the Pacenote server and takes it out of the copy, so the copy does not bring it back; without network, or if the
server refuses, nothing is deleted on this PC and you can try again. If a file of the call is in use, the call stays in
the list with the reason; close what uses it and choose Delete everywhere again. Every version of the call's files goes,
older ones too: Pacenote reads the server's whole list first and again at the end, and removes the files here only when
nothing of the call is left there; when the list cannot be read, nothing is deleted. A colleague's files and the
preparations of the meeting stay. To see what the server still keeps,
choose What the server keeps under Where this project is kept (Settings > Projects): it lists every call that still has files on the server
and counts the project's other files; a deleted call is not in the list. It only reads and changes nothing.

A project kept on Pacenote server alone records its calls into a temporary folder in Pacenote's data
folder. After the call Pacenote uploads the call's files, and the server checks each one by reading back what it stored.
A file leaves this PC only after that check, and only if it has not changed since the upload; a call you may still
continue stays (its files are uploaded at once, and it leaves when Continue call is no longer offered, at
most 60 minutes after the call), and so does a call whose quality rating is not written yet, until the rating is uploaded too, and a call whose
transcript a quit or a crash left unfinished, until Pacenote finishes it and uploads the rest. A call whose notes a quit left
unwritten stays too, until its notes are written and uploaded: Pacenote writes them at the next start, and its page says
why it waits and offers Make meeting notes and Send without notes (after 30 days it leaves without notes). While a call
still waits here to be uploaded or is not finished yet (its notes or its rating are still to be written), the project cannot move to another mode: the check says so, and you can move it once
the call is sent. A call left waiting by an earlier version is sent at the next start and then put into the project's
folder. Without network, during a pause or when the server refuses, nothing is removed, and Pacenote tries
again every 5 minutes. Such a call stays in the list after its files left: its page downloads the transcript and the
notes from the server again, and without network it says the server cannot be reached. That page is read only on
Windows, and deleting such a call, moving it to another project and changing it here are not on Windows yet. To delete
it, choose Pacenote server and a copy on this PC under Where this project is kept: Pacenote brings the project's calls
back to this PC, and then Delete everywhere on the call's page takes it off the server and this PC. A call of such a
project that is still on this PC (for example right after the move) is deleted as in a copy: Delete everywhere takes
every version of its files off the server first.

Not uploaded, in the same place, lists the folders and files of the project that stay on this PC: they are never
uploaded, never searched on the server and never seen by your team. It starts with Pacenote's defaults (`.git/`,
`node_modules/`, logs, files over 200 MB and archives over 50 MB); you can add a pattern (for example `aws-logs/` or
`*.csv`), add a folder of the project, change or switch off the two size limits and restore the defaults. Calls cannot
be excluded here. The list applies to the move and to every later upload of your own files. Excluding more in a project
already on the server keeps the files that are there: Pacenote removes nothing from the server here.

For a project kept as Pacenote server and a copy on this PC, Pacenote watches the project folder while it runs (and
looks once at every start). A copy file changed outside Pacenote is restored from the server, and your changed version
is kept for 30 days in Replaced versions; a notice says so. A new file of your own is uploaded. A file of your own that
you removed from the folder stays on the server and is listed under Removed from your folder, still on the server; Keep
takes it off the list. The watcher waits during a call, on battery under 20% and on a metered network, as the upload
does. Pacenote still updates its own service files of a call in the copy (the transcript with speaker names, the sync
record, the quality rating, the Notion and Google Meet records). Rewrite notes is refused for a call in the copy, before
any AI request: the copy's check would put the server's notes back.

You do not need your own Claude API key: without one, live tips and the notes go through Claude Code on your own
Claude account, as on the Mac, when Claude Code is installed and signed in (`claude` on the PATH). Settings says which
way the AI goes. With neither a key nor Claude Code, Home says before the call that it will only be recorded and
transcribed (no tips, Meeting Sheet or notes), with Connect AI to open Settings; the card goes as soon as an AI way is there.

## Speaker names

Install in Settings adds the voice model (about 26 MB, checked against its pinned SHA-256) to `models\`. The next call
splits the other side into speakers by voice and the tips window lets you name them; the names you give teach the
voice library in `voices\voices.json`, which stays on this PC and later only suggests names. Calls work without the
model, with one label for the other side.

When transcription on this PC needs more than 0.3 s per second of speech (usual for the Small model on a CPU), voices are not told
apart during the call, so transcription keeps the processor: after End call, once the end of the call is
transcribed (the voice prints take at most 25 s after End call), the other side's lines get their speakers before the
notes; a voice the library knows is named by itself, the others on the call page (PB-355). When transcription gets
faster again during the call (the last minute of speech at 0.25 s or under), the voices come back and the waiting
lines get their speakers in order; while they wait, the Speakers bar says why and "Who said this?" offers the invited
people (PB-378).

## Local AI

Settings > Local AI shows what runs on this PC: the meaning search model (bge-m3 on ONNX Runtime, on the CPU; a GPU
the computer has is named but not used yet), Ollama (running, with its models, installed, or missing) and that live
tips always use the cloud AI. While the model is missing, Install the model downloads it (about 590 MB, the same files
as on the Mac, each checked before it is used). Then the model runs on this PC when a call needs it: it checks which
tips you said for the call's numbers and matches topics by meaning, and it stops by itself after 10 minutes without
use. No text leaves the PC for it.

## Project memory

Settings > Project memory works as on the Mac: Pacenote remembers who and what your calls, notes and files mention, per
project, in a memory file on this PC (`<data>\evidence`, never inside the project folder). It is on by default. The
memory is brought up to date after a call's notes, 10 minutes after files in the project folder change (looked at every
10 minutes), and at most once an hour while the PC is idle and plugged in; never during a call. Update now updates one
project at once, Pause updates stops the background ones, Delete memory removes a project's memory and keeps your files.
The background update sends nothing to an AI; before a preparation the AI reads only the few documents closest to its
meeting, and the Meeting Sheet then lists the related items from the memory. Live tips and the call's notes use the
same memory.

Before you prepare, the Prepare card shows "Related evidence (project memory)": how ready the memory is and how many
related items the sheet would add. Untick the row to leave the memory out of this sheet, or open Show items and untick
single items; the next sheet with the same title starts from your choices. Remove from this list next to a call on
Home hides the call, and project memory leaves it out too; Settings > Project memory lists those calls with Show again.
A Google or Notion document a sheet can no longer open, and a Notion page the local copy lost, are left out of the
memory as well, and a call you delete with its files is forgotten (its text leaves the memory file). A change the
memory could not take at once (it was busy) goes again by itself.

Settings > Project memory also shows the project index for Ask: it is updated after each call's notes, never during a
call, and Ask about your calls finds passages in it first. When an update fails it tries again after 30 seconds, 1
minute and 5 minutes, then waits for Reindex now.

## Team

A team lead or C-level in a team organization gets a Team tab, as on the Mac: the calls of the people they see in the
chosen period (7, 30 or 90 days or this quarter), one person, several or everyone, a search of titles, summaries, decisions,
tasks and risks, and an overview of numbers per person. A colleague's call opens read only (summary, decisions, tasks,
risks, and the recording or transcript in the person's Google Drive when they shared it); a private call shows only
that it happened and how long it was. The call's files on the Pacenote server are listed by name; opening one downloads
it for this page only (the owner sees it in Who viewed my calls), a recording plays in Pacenote's own player and never in
another app, a file that could run a program (a script, a shortcut, a program, a document with macros) is not
opened at all, and closing the page removes the files from this PC. With the server unreachable the page says so and lists
nothing. Nothing else of the team's calls is kept on the PC. Settings > Who viewed my calls
shows who opened your calls in the last 90 days.

People and days: the people are buttons; press one or several, and with none pressed you see everyone. Next to List are
Day, Week and Month with the previous and the next one and Today. Day has a column for each person on a time line, and
calls at the same time stand side by side. Week is Monday to Friday, with a Saturday or Sunday only when it has calls.
Month shows how many calls each day had and whose; a click opens the day. Days are counted in this PC's time zone. A
period shows at most its latest 1000 calls and says so when there are more.

A colleague's call opens as the owner's own page does: the people by side (ours and theirs, from the server or from the notes' header), in short, what
happened, what changed, decisions, tasks and risks, open questions, questions during the call, topics with their outcome, what is
unclear and what was discussed, and one Analysis section.

A lead's tasks and comments (only where your organization has not switched them off): on a colleague's call, Add task at the end of
the tasks adds a task with an owner and a date, and Comment under a task adds a comment to it. You can change your own and decline
or bring back what the server allows; declined items are folded. The person who held the call sees them on their own page under
From your lead, with who added each one, and can tick a task done, edit it or decline it; their own notes, transcript and tasks never change. The
buttons show only where the server says you may. A task or a comment you could not send stays in its field, and sending it again
adds it once. The owner of a team organization turns this off in Settings > Team (Leads can add tasks and comments to members' calls);
what was added before stays visible. A private call has none of this.

Comments and who can open a call (only when your organization has this turned on):

- On a colleague's call you can comment on the whole call, on a moment (minutes and seconds from the start), or on one
  decision, task or risk, and reply. A comment is seen by you and the person who held the call, or only by you. The person
  who held the call writes to everyone who can open it, or only to themselves. You can change and delete your own
  comments; the person who held the call can also delete a comment they see.
- **Who can open it** on the call's page (for the person who held the call and their lead) gives other people of the team,
  or the rest of the team, Open, Comment or Edit; each has the ones before it in it. Open shows the summary, decisions,
  tasks, risks and the links to the recording, never the Meeting Sheet or the call analysis. Edit also changes and adds
  decisions, tasks and risks, never the summary. The person who held the call and their lead are always there; to hide a
  call from a lead, make it private. If someone changed the list while you had it open, nothing is overwritten and you
  can load the current one.
- **Shared with me** in the Team tab lists the calls opened to you, also when you lead nobody.
- On your own call's page the comments and Who can open it show when the call is on the Pacenote server.

Settings > Team is for an organization's owner, admin or C-level person, and for a team lead. An owner, an admin or a
C-level person sets what team leads see of call analysis (Nothing, Scores and criteria, or with evidence), the
organization's default type of call and the type of every team (where the plan has teams); a team lead sets the type of
their own teams. Evidence is sent only after you confirm it with its tick. A member and a personal space do not see the
card. Windows does not know your organization's plan, so every level is offered and the server says in words when the
plan does not allow it.

Call analysis for a lead: when your organization's lead view is on (Scores and criteria, or with evidence), a call row
shows its standard and score ("Support 78%") and a colleague's call has Analysis, read only when you open it (which
counts as a view). The explanation, quotes and better phrase show only at the evidence level and only for a call that
carries them; a private call never shows its analysis. The overview adds Average score by person, one column per
standard and people in name order; you can order by one standard's score, and nothing marks a top or bottom person. A
call made on Windows does not send its own analysis to your lead yet.

Team calendar: in Settings > Integrations > Google Calendar > Team (Settings > Integrations > Outlook calendar when only Outlook is connected) you
choose, calendar by calendar, Outlook calendars too, what your team lead sees. A ticked calendar shows all its events, an unticked one nothing, and every calendar starts unticked. Your lead sees only
the title, time, number of people and call link of each event (the link without its password or account part).
Pacenote sends the set when it changes, at most every 5 minutes, and removes it when you switch sharing off, untick
everything or sign out; a calendar that could not be read sends nothing. Home tells you about this once. A lead's
Home has Whose calls (My calls, Team, All): the team's recent calls with a Team tag and the Team calendar of the next 36
hours with Join.

Phone: in Settings > Integrations > Google Calendar > Phone (or the same part of Settings > Integrations > Outlook calendar) you can show your calls in the Pacenote phone web app. It is off until you
turn it on. Ticked calendars send each event's title, time, number of other people, call link and project to your
Pacenote account, for your phone only; when a call you prepared in the current project is coming up, its Meeting Sheet
goes too (never the Verbatim text, researched pages or the Meeting Sheet), only for a project that syncs to the server and is
not private by default. Turning it off, unticking or signing out removes your events and sheets from the server.
The phone holds your calls from 3 hours ago to 7 days ahead, at most 300 of them, the nearest first.

Prepare my call from the phone: with Show my calls on the phone on, this PC takes a preparation you ask for on the
phone (once the Pacenote server accepts it from Windows devices; it takes Macs only today). While the app runs, you are signed in and no call is running, it asks the server every 10 seconds (the server
can ask for longer), takes the request so that no other computer of yours prepares it too, and prepares the call the
way Prepare does, in the current project and on the AI of Settings > AI. Nobody is asked anything. The Meeting Sheet
goes to the phone with the next calendar upload, for a project that syncs; the phone then shows the call as prepared,
or as prepared on this computer only. When the PC cannot prepare (a preparation or a call is already running, the AI is
out of credit or not set up), the phone gets only a code and offers the other ways. When the server prepared a call
itself, the call's Up next row and its call page say "A preparation from the phone exists." with Open, which shows that
preparation in the phone app's page in your browser. Nothing is copied into your sheet, and the line goes once you
prepare the call on this PC.

## AI

Settings > AI chooses the AI of each job (preparation, during the call, after the call) from the ones you connected,
as on the Mac: the Claude API key, your Claude account (Claude Code), your ChatGPT account (the Codex CLI), an OpenAI or
Gemini key, or a local model through Ollama (never for live tips, it is too slow for a call). Paste an OpenAI or Gemini
key there; it is kept in Windows Credential Manager and only reaches the AI process that needs it. Sign in opens the
Claude or ChatGPT sign-in in a console window. A newly connected account takes the preparation and after the call; a
job whose AI goes away moves to one that is there. With Switch to the next AI automatically on, a job that hits a usage
limit, no credit, a rejected key or a sign-out goes to the next AI in the order you set, and back once its own answers.
The dot next to the title is green when every job has a working AI, amber when an AI no job uses is out, red when a
key was rejected, the credit is gone or a job has no AI; the lines under it say which and what to do. Check now asks
one AI a one-word question. The OpenAI and Gemini model of each job comes from the provider's own list (with your key,
kept for 6 hours), newest first; a model with no known price is marked.

Settings > Spending also has a monthly limit for each AI key you saved (Claude, OpenAI, Gemini; 0 is none) with the
share that alerts you (80 % by default). The spend is what this PC's jobs paid through the keys this month (the
accounts are paid by their plans and are not counted). A notice comes once a month at the alert share and once at the
limit, and from the limit on Pacenote stops using that key until next month or until you raise the limit; the other
AIs take over if the switch is on.

The call agent (Settings > Call agent, off by default) keeps one Claude agent for the whole call that looks through
your project for a question the Meeting Sheet does not answer. It needs its component, the Claude Agent SDK (about 320 MB):
Install the call agent downloads exactly the pinned packages, each checked against its SHA-256, into the speech
engine's Python; Remove the call agent takes it out again. It runs on your Claude API key only and never on your
Claude account; without the component, the key or with Claude's monthly limit reached, the quick lookup answers.

## The tips window

The tips window's buttons work as on the Mac: rate a tip (used, partly, not useful, with a reason), edit or hide a
card, pin it, mark that you said it, Shorter, the agenda and the On you list (tick, undo, mark as mine), naming a
speaker, correcting the call's context, the Questions tab and opening a source of a tip (a file in its app, a link in
the browser). Ratings and edits are kept on the PC in `edits.jsonl` and next to the call, so the tips learn from them
as on the Mac. The window's menu opens Home, Settings and the Windows sound settings.

## Notices and questions

What Pacenote has to tell you comes as a notice in the main window, never a Windows alert: the AI way is missing, the
tips engine stopped (with Try again), the notes were not written (with Try again), a shortcut is taken, the microphone is muted while
you speak. A notice with an action has its button, and the tray's tooltip says when one is waiting. A question (End
the call? Quit during a call?) shows in the window you are in, one at a time; End call in the tips window and in the
tray asks first.

## On battery

On battery the window checks things 5 times less often (the AI way, the calendar, the offer to continue a call, the
tray's status line while no call runs), and nothing is checked while the window is hidden or minimized; it catches up
as soon as you open it. Calls themselves are never slowed.

## Load mode

Settings > Load mode: Automatic (the default), Full or Light. A call keeps the mode it started with. Light: no search by
meaning over the call's lines during the call, the voices are named after the call and longer phrases are transcribed at once; the speech
model stays the same. Automatic turns Light on at the start of a call when this PC transcribed slower than the bar, on
battery under 20% or when Windows reports a memory load of 90% or more, and the tips window says so once. Full:
everything live. Pacenote writes the battery and memory readings to `state\power.json` in its data folder (numbers and
fixed words only). When the transcript is more than 10 s behind, the tips window says "Transcript is N s behind".

## Settings

The Search box on top of Settings (Ctrl+F) keeps only the cards with every word you type; Return goes to the first
one, Escape clears it.

- Tips: how often tips come (off, fewer, normal, more), the agreement check, hedges, answer any question, speakers,
  hide the tips window from screen sharing by default, the floating call controls and web sources for questions.
- Your names: the names and spellings people use for you, so the notes and the On you list know which lines are yours.
- Call agent: on or off, its model, a spending limit per call and whether it may act on its own.
- Spending: a soft and a hard limit per call and a monthly limit for the AI.
- General: start Pacenote when you sign in to Windows (it starts in the tray), the mode (light, dark or the Windows
  setting) and the style (Roadbook, Broadsheet, Volya or Daybook), as on the Mac. Pacenote opens in Broadsheet;
  Pacenote Dev opens in Daybook, and an older Dev install moves to Daybook once after the update. A style you pick
  after that is kept, and the mode never changes by itself. Both apply at once in the main window and the tips window.
  A style changes only the colours, the type and the corners: the window is laid out the same way in every style.
- Projects: each project has a colour (Automatic, Blue, Green, Terracotta, Plum, Mustard or Brown). Automatic is the
  colour Pacenote gave the project and keeps; a colour you pick stays until you pick Automatic again, and a project
  added later never changes it. The colours are kept in the same file and under the same keys as on the Mac.

- Dictionary: company, product and people names the transcript gets wrong. The correct words go to the speech model
  first; each "heard as" variant (comma-separated) is replaced by the correct word in the transcript. Suggested from
  past calls lists spellings Pacenote found in the project's past transcripts: Add puts one into the dictionary,
  Dismiss hides it for good. The dictionary is kept in `config.json` in the data folder and works from the next call.

The settings are kept in `settings.json` in the data folder and reach the tips engine at the start of each call.

Data folder shows where the settings, logs, the speech engine and the models are (`%APPDATA%\LiveTips` until you move
it) and moves them to another folder, for example on a larger drive. Type the full path of a folder inside a folder
that exists and choose Move here; Pacenote moves the data when it starts again (Restart now does it at once, after the
call). Nothing at the new place is overwritten: when the folder already holds an item of the same name, or Pacenote
cannot write there, nothing moves and Data folder says why. Every item is copied and checked file by file before its
old copy is deleted, and Pacenote uses the new folder only when all of it is there; a move that was interrupted (a
drive pulled out, the PC turned off) is redone at the next start, and until then the data is read from the old folder. `%APPDATA%\LiveTips` keeps only `location.json`, which names the folder in use. When that folder is
not there (a drive not plugged in), Pacenote uses `%APPDATA%\LiveTips` until it is back. Move back to the default
folder takes the data home. Calls and notes stay in your project folders either way.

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
  sent: you choose whom to give them. The first row after the header names this PC (model, processor, memory, cores,
  Battery Saver), and at the end of a call `logs\app.log` gets one line with the call's CPU time.
- What's new lists what each version brought to Windows. After an update, Home shows what is new since the version
  you last saw, once; Got it puts it away. A first start shows nothing.

## Links

`pacenote://call/<id>` (Copy link on the Mac, or a Notion page) opens that call's page when the call is on this PC.
`pacenote://start?title=...` opens Home with the title filled in; it never starts recording, you press Start call.
A project or a meeting in the link is not on Windows yet, so a new call opens without it and a notice says so. An
invitation link brings Pacenote forward and says to answer it on the Mac for now. A damaged link opens nothing. Windows
asks once which app opens Pacenote links; Prod takes them when Prod and Dev are both installed.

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

## Google Calendar and Up next

Settings > Integrations > Google Calendar > Connect Google Calendar opens Google's sign-in page in your default browser. Choose the
account, allow the two calendar boxes (see your calendars, see the events) and go back to Pacenote. The access is read
only: Pacenote never changes your calendar, and nothing goes to the Pacenote server. The access stays in Windows
Credential Manager on this PC; Pacenote never sees your Google password. You can add more accounts the same way.

Under each account, tick the calendars Up next reads: the main calendar is on, the others are off until you tick them.
Remove forgets the account here and ends its access at Google. When Google ends the access (a changed password, access
removed in your Google account), the account says Sign in again.

Home's day shows the calls of those calendars from 3 hours ago to the end of this week, refreshed every 5 minutes and
with Refresh; the next one is on top. A call that has started says "has begun". Start begins the call with the event's
title. A call that ended without a recording stays on the time line, grey, for 2 hours after its end, and opened on top
it offers Transcribe a recording; Start also opens the event's Meet, Teams or Zoom link in the
place this meeting series used before (a Chrome profile, the Meet app, the Teams or Zoom app, or the default browser).
The first time, Pacenote asks where; "Opened in ..." with Wrong place lets you pick another place, and Pacenote keeps
your pick for the series. The call keeps the event: a meeting another Pacenote window records is not recorded twice,
and the tips window's time advice counts down to the event's end. A call you started from Home leaves the calendar's
list 30 minutes after its start, and its recording is in Recent calls and on the time line. All-day events, cancelled
ones and the ones you declined are not shown, and one meeting in two of your accounts shows once. When the calendar has
no calls, Home says why (no account, the
calendar boxes not allowed, Sign in again, every calendar off) and opens Settings.

## Outlook calendar

Settings > Outlook calendar > Connect Outlook calendar opens Microsoft's sign-in page in your default browser. Choose a
personal (Outlook.com) or work or school (Microsoft 365) account, allow Pacenote to read your calendars and go back to
Pacenote. Pacenote asks only to read your calendars and to keep that access: it never changes your calendar, does not
read your mail, and nothing goes to the Pacenote server. The access stays in Windows Credential Manager on this PC;
Pacenote never sees your Microsoft password. You can add more accounts the same way.

Under each account, tick the calendars Up next reads: the default calendar is on, the others are off until you tick
them. Up next, the offer to start tips when a call begins, the team calendar and the phone calendar take Outlook events
the same way as Google's: the same window, the same rules for all-day, cancelled and declined events, recurring
meetings as their single occurrences, the Teams link opened in its place, and one meeting in a Google and an Outlook
calendar shows once. Disconnect forgets the account and its access on this PC. Microsoft keeps Pacenote in the list
of apps of your Microsoft account until you remove it there. When Microsoft ends the access, the account says Sign in
again.

The Outlook calendar appears only in a Pacenote build that has the Pacenote Microsoft app registration; without it
Settings has no Outlook card and Pacenote never contacts Microsoft.

Google links in a Meeting Sheet: under each account, Allow reading Google links asks Google once more, for read-only access
to Docs, Sheets and Slides. Then Prepare reads the Google Docs, Sheets and Slides links of the call's context, its
sources and the invitation through that account before it builds the Meeting Sheet, keeps their text in the project's
`live\google` folder and uses those copies as sources. A link no account can open shows in Readiness as No access;
an uploaded Word or Excel file behind a Docs link shows as not a Google file. Google Picker (Confirm in Google for a
Drive file) is not on Windows yet.

The Google Meet record: under each account, Allow Meet record asks Google once more, for read-only access to the
account's Meet records. After a call you started from a calendar event with a Google Meet link, Pacenote asks Google
for the meeting's record 1.5, 4, 10 and 20 minutes after the end (Meet writes it a few minutes late) and stops once
Meet's transcript is there. It saves the participants and, when someone turned on transcription in Meet, Meet's
transcript in a `.meet.md` file next to the call. The unnamed voices of your transcript get the Meet names: with
Meet's transcript, the person who spoke at the same time (3 or more of the voice's lines, 70 percent of them); without
it, only one unnamed voice and one participant. Your own names are never given, and the voice library does not learn
from these names. Every other unnamed voice offers the participants as one-click names. A call on Zoom or Teams, or
without an event, asks nothing. If you close Pacenote before the 20 minutes, the call page's Google Meet record reads
it on a click and opens the file.

Another meeting's record never names your voices. Pacenote keeps the event's meeting code with the call when it ends;
for an older call the call page looks the code up in your Google calendars of that day (the event with the call's
title, else the only event at that time). Without a code it takes a Meet record only when it is the only one around the
call, started within 10 minutes of it and overlaps it. Otherwise the call page asks "Which meeting was it?" with up to
6 meetings, their time and participants, and None of these; nothing is saved before you choose, and the reading after
End call saves nothing in that case.

## Notion

Settings > Notion > Connect with Notion opens Notion's consent page in your default browser, through the Pacenote
server, as on the Mac (sign in with your Pacenote account first). Choose the workspace and the pages to share, allow,
and go back to Pacenote. Pacenote then makes a "Pacenote" page at the top of the workspace with a Meetings database
under it, or finds the ones it made before. The access stays in Windows Credential Manager on this PC. Under Advanced
you can paste an internal integration key instead (make one at notion.so/profile/integrations and share your Meetings
database with it), then Choose the Meetings database.

After a call, once its notes are written, Pacenote puts the call's page into the Meetings database: the summary,
decisions, action items and the transcript as a sub-page, or adds them to the page your calendar already made for the
meeting. Home then shows Open in Notion, or why the page was not written. Untick "Write the call's page to Notion after
the call" to stop it. Only text goes to Notion. Disconnect forgets Notion on this PC; to end Pacenote's access in
Notion too, open Settings > Connections in Notion. The decisions and risks registers are not on Windows yet.

Your Notion tasks in On you: under Notion in Settings, tick "Show my Notion tasks in On you" and Choose the tasks
database (share it with Pacenote's connection in Notion first). Pacenote takes what the Mac would pick by default from
the database: tasks whose status is outside its Complete group are shown, a tick sets the first Complete value (such
as Done), the first date property is the due date, and the project property is matched to your projects by name.
Settings lists what it took, how many tasks match now and when they were last read, with Refresh. Home's On you then
shows the open tasks of every project next to your commitments, with an N badge, the project, the status and the due
date, late ones first. A tick writes to Notion at once, and Undo for 8 seconds writes the value before back. Remove
moves the page to the Notion trash (Notion keeps it 30 days) with Undo; a task Pacenote did not make asks first. A
commitment linked to a Notion task shows once, as the task, and follows Notion both ways: closed there, it is done
here; reopened there, it is open again; a removed page leaves the item open without the link. A tick made offline is
sent when Notion answers. The list is read when Home opens and every 5 minutes while it is open. Below the list you
can change each choice as on the Mac: who On me means (the person property and the person), Show only when (one or
more properties and their values), what a tick sets, the due date, and the value of the project property for each of
your projects. Add to Tracker on a commitment of yours in On you makes it a page in the tasks database, in its
project, with the due date and a line naming the call (never the transcript); a project without a value asks you to
map it first. "Add my commitments to Notion after each call" does the same for a call's own commitments 40 seconds
after it ends (never for a call you removed from Home's list); it is off until you turn it on, as on the Mac, and the note that follows has Undo, which moves the new
pages to the trash.

Local copy of Notion: Turn on the local copy (under Notion in Settings) finds the databases Pacenote's connection can
see and makes a read-only Markdown copy of them and of the pages shared with Pacenote in your work folder's `_notion`
(the work folder is `work` or `Pacenote Projects` in your user folder). It updates every 2 hours from 7:00 to 22:00 at
low priority, never during a call; Run now updates it at once, and the row says when it last did and what went wrong
in plain words. Add the `_notion` folder as a source of a Meeting Sheet to use it. Edit in Notion, not in the copy. Turn off
stops the updates; the copy stays.

## Google Drive

Settings > Google Drive copies a call's recording to your own Google Drive, into My Drive > Pacenote > the project, so
you can share it; the original stays on this PC. Allow Drive for one of your Google accounts first: Google asks you
once in the browser, for access to the files Pacenote makes only (Pacenote sees nothing else in your Drive), and the
calendar access stays as it was. Then choose the account, tick "Copy each recording to Drive after the call" (or use
Copy to Drive on the call's page), and choose whether the transcript goes too: Off, With the recording, or For every
call. The transcript is a Markdown file with the call's header and the spoken lines, next to the video, and it is
updated in place when it changes.

The copy goes up in 8 MB pieces and goes on from the last piece Google confirmed after a dropped connection. You may
move the Pacenote folder in Drive (to a shared drive, or share it with a colleague): Pacenote keeps writing into it by
its id. If the folder is deleted or you lose access, the call's page says so and offers Create a new folder; Use
default in Settings forgets the folder so the next copy makes My Drive > Pacenote again.

The PDF of a Meeting Sheet is printed by Microsoft Edge, which comes with Windows, in the background without a
print dialog, the way the Mac makes it with WebKit.

## HubSpot

Settings > HubSpot connects a portal with a HubSpot Service key (in HubSpot: Settings > Integrations > Service keys,
with the CRM read and write scopes for companies, contacts, deals and owners). Pacenote checks the key with HubSpot
first and keeps it in Windows Credential Manager; Test connection names the portal, and a missing scope is named in
plain words. Disconnect removes the key; the calls keep their links.

With HubSpot connected, Prepare finds the participants' emails in the call's context, looks up their contacts, the
company by their domain (never a free-mail domain or one of your own Google accounts' domains) and its open deal
updated last, and adds a short "From HubSpot" page to the Meeting Sheet: the company, the deal with its stage, amount, close
date and next step, the contacts, the last ten activities and the open tasks, with the time it was taken.

On the call page, the HubSpot part links the call (from the participants' emails the call keeps, or a contact you find
by name, email or company when nothing matched) and Update HubSpot shows what will be written before anything is:
a note with the summary, decisions and next steps of the notes, the Call (logged once, an update the next time), the
deal's next step and a follow-up task. The transcript goes only into the note and only when you tick it. Nothing is
written to another portal than the one the call was linked in. Undo the last update takes it back within 24 hours:
the note and the task are deleted, the deal's next step and an updated Call get their old values back. Each write is
a line in the call's `.crm-log.json`; the link is `.crm.json` and the Meeting Sheet's page `.crm.md`, next to the call.

Your HubSpot tasks in On you: under HubSpot in Settings, tick "Show my HubSpot tasks in On you". Whose tasks is Mine
(the HubSpot user with the email of one of your Google accounts, found once and kept) or Anyone's. On you then shows
the open tasks with an HS badge, the status and the due date, and Open in HubSpot opens the task. A tick sets
Completed at once, and Undo for 8 seconds writes the status before back. Remove takes the task out of the list and
deletes it in HubSpot (its recycling bin) after the 8 seconds, so Undo writes nothing; a task Pacenote did not make asks
first. A commitment linked to a HubSpot task shows once, as the task, and follows HubSpot: completed there, it is done
here; deleted there, the item stays without the link. A tick or Remove made offline waits and is sent in order when
HubSpot answers; one HubSpot refuses comes back with the reason. When the key opens another HubSpot account, the list
and the waiting changes of the old one are dropped and nothing is written there. Below it, choose the queue (Any queue
or one of yours), and the type, priority and due date of new tasks (today, tomorrow, in 3 days or in a week, at 9:00,
unless the commitment has its own day). Add to HubSpot tasks on a commitment of yours makes a task with you as owner,
linked to the call's deal, company or contact (a task already there with the same words is linked instead); a call
linked in another HubSpot account asks you to Relink it first. "Add my commitments to HubSpot tasks after each call"
is off until you turn it on, as on the Mac; with Notion tasks on too, "New tasks go to" chooses Notion or HubSpot, and
only one of them gets the call's commitments. Undo in the note after the call deletes the new tasks.

The Tracker (in the window's top bar) lists your tasks, decisions and risks of every project, as the Mac's Tracker:
the open tasks of your projects' registers, your HubSpot tasks, the Notion local copy's rows when Notion is connected,
and your colleagues' items of projects linked to an organization. Filter by workspace, project, call, owner (Me,
Anyone, Others; your names under Settings > Your names count as you), status and words. Tasks are grouped Overdue,
Today, This week, Later, No date and Done (each task has a square in its project's colour, the call it came from on
the right and, under Done, the day it was done; a task you ticked on this computer stays under Done and All), decisions Waiting and Confirmed, risks Open and Closed. A tick closes a register item (and its
HubSpot task where it is linked; a linked Notion page is ticked in On you or in the call window), a HubSpot task in HubSpot, a colleague's item in the organization
when you may edit it; a row of the Notion copy opens in Notion. New task adds a task of yours to the project you
choose. Without Notion the Tracker says that everything is kept in Pacenote.

During a call, the tips window's On me shows the same open tasks and your earlier commitments, grouped as on the Mac,
read every 10 seconds (and refreshed from Notion and HubSpot every 5 minutes); a tick or Remove there writes as On you
does. Hide here on a commitment or a task in Home's On you hides it on this PC only, without changing the register.

## Updates

Prod and Dev each have their own signed feed, next to the line's Mac download: Prod at
`https://pacenote.bodco.pm/win/latest.json`, Dev in the `updates/win/` folder of the Dev server.
The app looks for an update by itself at start and every 12 hours, and when you press Check for updates. It says when
one is there; Install update checks the signature, installs it and restarts. Updates never install during a call. A
local build without a key says so. The installer itself is on the download page, next to the Mac button of each line.

## Not on Windows yet

The audit of 28 December 2026 (main 25bbe7cd, docs/parity.md, section Missing for 0.36.3) compared the Mac of 0.36.3 with this client by reading the code. What Windows still lacks, with its card and size (S under a day, M a few days, L a feature):

- **M02** Home as the day is in (PB-403); still to come: a button that opens the ready Meeting Sheet from a running call, the previous and next week, and a call's project from its series or calendar (today only a project named in the title colours it). (PB-403 follow-ups, M)
- **M03** The call page in one layout: notes next to the transcript, a click on a time plays from there, the player under both, a Meeting Sheet tab, and View Meeting Sheet on an Up next row. (PB-400, M)
- **M04** Settings as a menu of groups on the left and one page on the right, with the '?' hints. (PB-404, M)
- **M05** One preparation form is in; still to come: the Mac's chips and pop-overs for sources and people, Save for a planned call without preparing it, and the earlier call of the same series above the last button. (PB-402, M)
- **M06** The tips window that shows one thing at a time with fewer buttons in the head: done for the head, the words, the key names and the tall tip (PB-405); Daybook can be chosen (PB-449), but its one-view layout for every look and its two panes are not checked on Windows yet. (PB-405, M)
- **M08** The team page in the Daybook look, and All organizations that merges the people of all your teams. (card "Windows › Daybook: the team page, and a lead's tasks and comments on a member's call", S)
- **M09** The new project window and the first launch (plates, '?' small print, the permission buttons and switches) in the Daybook look. (card "Windows › Daybook: the new project window and the first launch in the same look", S)
- **M11** Help > Demo call and Demo presentation: Windows has no demo windows. (no card yet, M)
- **M12** Plain 'No AI is connected' and 'components are not installed' sentences, with Open Settings > AI and Install components, in Call memory, the notes notice, Ask about Pacenote, Search, Prepare and the preparation form (PB-430). (no card yet, M)
- **M13** Ask about this call on the call page, searching the project of that call (PB-436). (no card yet, S)
- **M15** Move up and Move down in a Meeting Sheet block menu skip a hidden block, and the Undo line scrolls into view (PB-432; the rule is in the core's `sheetcall`). (no card yet, S)
- **M16** The Pacenote server takes a phone preparation's claim and complete from a Windows device; until then this PC's claim is refused and the phone offers the other ways (PB-453 did the Windows side). (no card yet, S)
- **M18** Ask your computer: your Claude and ChatGPT accounts for apps (plan routes run for apps only on a Mac until the owner decides). (no card yet, S)
- **M19** The app log says how many usage events wait for the server (PB-338; Retry-After, the organization's mode for everyone, a stopped move's Try again and the analysis limits came with PB-455). (no card yet, S)
- **M22** The Participants line of What matters names one person once, in the fullest spelling. (no card yet, S)
- **M23** The performance log of the whole life of the app: the 5 minutes after End call, the idle line, `perf-calls.jsonl`, whole-PC, GPU, disk, wakeups and energy, and the stack of a stall (PB-344). (no card yet, M)
- **M24** The tray menu says 'Transcript is N s behind' (PB-354). (no card yet, S)
- **M25** 'Use this for all my projects' in one window with totals and notes per project, a background move with Continue, and Not now ending the asking (PB-372). (no card yet, M)
- **M26** Home shows a file that cannot go to the server as not synced, with the reason (PB-332). (no card yet, S)
- **M27** A call stopped before anything was recorded says 'Nothing was recorded' (PB-335). (no card yet, S)
- **M28** The Google sign-in note says Pacenote is in beta and not yet verified by Google, with the Advanced, Go to Pacenote steps (PB-411). (no card yet, S)
- **M29** Content languages: the Meeting Sheet language picker in the preparation, the organization card's list, the wizard's first language from Settings > Transcription, the languages in the tray menu and the hint where the choice came from (PB-381). (no card yet, M)
- **M30** Accepting an invitation link: today the link brings Pacenote forward with a notice to answer it on the Mac, and invitations stay in Console. (no card yet, M)
- **M31** A PDF deck for the presentation mode (Keynote needs the Mac and stays there). (no card yet, M)
- **M32** Controls the tips window still hides: the project bar, switching the call, opening the sheet and editing the Meeting Sheet text (see also PB-405). (no card yet, M)
- **M33** Removing from this PC the files that stay after a move to the Pacenote server (not verified). (no card yet, S)
- **M35** The core reader of a transcript line skips a line with no language (PB-429; the Mac's call page now reads it). (no card yet, S)
- **M36** A lead's open task as a row of the member's Tracker (On you), and a lead's unsent text kept on disk until the call is opened again (PB-330). (no card yet, S)

Older gaps stay in the rows of docs/parity.md: Notion's decisions and risks registers, HubSpot's deal stage and field mapping, the meeting title in the offer to start tips (it skips browser meetings), `lt digest` and `lt prep-check`, and confirming Google for the console's Platform zone.

## Files and logs

`%APPDATA%\LiveTips` (Dev: `LiveTips-dev`): `logs\recorder.log`, `logs\tips-engine.log`, `logs\notes.log`,
`logs\quality.log`, `logs\prep.log` (the preparation's errors), `logs\window.log` (the tips window's messages),
`logs\perf.jsonl` (during a call only, a line every 5 s: CPU and memory per part of Pacenote, the load, the power source and
the memory load, numbers and fixed part names only, never a process name or a path; 1 MB, 3 older copies; in
the support bundle; the Mac writes the same line shape, with the thermal state and the swap left empty here), `state\status.json` (the running call),
`state\shortcuts.json` (your call shortcuts), `state\strip.json` (where the call strip sits),
`state\mic-holders.json` (the apps holding the microphone during a call, names only), `state\meeting.json` (the two
Meetings settings),
`config.json` (your recorder settings, kept across updates), `settings.json` (the app's settings), `edits.jsonl` (your
ratings and card edits), `google\accounts.json` (the connected Google addresses and the ticked calendars, no token),
`state\upnext-started.json` (the calls started from Up next), `state\notion.json` (the
Notion workspace name, the Meetings database and the after-call switch, no token), `logs\notion.log`,
`drive-folders.json` (the ids of the Drive folders Pacenote made, per Google account, no token).
