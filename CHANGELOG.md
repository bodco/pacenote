# Changelog

Pacenote. Earlier versions are described in the commit messages and in
[docs/en/live-tips.md](docs/en/live-tips.md), section 14.

## Unreleased

- **Mac: fewer pauses of the app outside calls, and the stall log names the place of the rest (PB-472).** Every 10 minutes the app listed the running processes to see whether its own Python was busy, and waited for that list on the thread that draws the menu bar and the windows: on a busy Mac this froze Pacenote for up to 2.6 seconds. The list is now read in the background. The other pauses seen on one Mac (1 to 18.5 seconds, with the app's main thread almost idle) had no stack in the log, which wrote one only after 30 seconds. Now a single wait of 1 second writes the main thread's top frames at once (code names only, at most one a minute and 20 an hour), with its state, how late the stall watch itself was, the memory read back from disk and the Mac's load, so the log tells a wait of the app's own from a Mac that did not run it. `tools/stall_report.py --groups` counts these stacks by top frames and state.
- **Local AI lets its memory go in a call that does not use it (PB-474).** The built-in embedding engine (up to about 0.94 GB) used to stay for the whole of every Full call, also when the call had nothing to match: in three of nine Full calls of a two-day sample, 100 of 313 minutes, it answered no request at all. Now it rests after 10 minutes without a request in a call (20 minutes on a computer where its start takes 10 seconds or more; on a Windows PC it took 5 to 6 seconds), and the next line to match starts it again: that line is matched a few seconds late and none is lost, and tips by words never wait for it. Busy calls never reach the 10 minutes. Light calls and the check after a call are unchanged, on the Mac and on Windows.
- **Local AI holds less memory in a long call (PB-473).** The built-in embedding engine keeps the memory of its largest request until it quits. When the transcript ran behind in a call, the call sent many long passages at once, and on an M1 Max a test request of 16 such passages took the engine from about 0.94 GB to 1.71 GB. It now sends such a request to the model in smaller parts: the same request peaks at about 1.32 GB in the same time. Requests of up to 8 texts (each live line, project search, the index and project memory passes) go as before with the same vectors, so no index needs a rebuild.
- **Windows: installing an update from the app no longer counts as "the previous session crashed" (PB-471).** The updater starts the installer and ends the app at once, without the normal quit, so the clean-quit mark was never written and the next start reported a crash. The mark is now written right before the installer starts; a quit from the tray menu, a restart and a Windows sign-out or shutdown already write it, and a killed process (Task Manager, an installer run over a running app) still counts as a crash. The Mac is unchanged.
- **Windows: a lead's tasks and comments on a member's call, and a colleague's call in blocks (PB-451).** On a colleague's call a lead can add a task (with an owner and a date) and comment on a task, change their own, and decline or bring back what the server allows; the member sees them on their own call page under From your lead, with who added each one, and can tick, edit or decline them. The buttons show only where the server says so (an older server, a switched-off right or a private call shows none), and the owner of a team organization has the switch in Settings > Team. A colleague's call shows in blocks like the owner's page: the people by side, in short, what happened, open questions, topics and what was discussed. Not yet: All organizations in the Team tab, and a lead's task as a row of the member's Tracker.
- **Windows: Calls, Tasks, Statistics and the page of a series, as the Mac's Daybook.** Calls is a list by day (Today, Yesterday, then the date) with a search by name and a project filter, each call with a square in its project's colour. Tasks are grouped Overdue, Today, This week, Later, No date and Done, with one filter menu, the project's colour and the call each task came from; a task you ticked on this computer now stays under Done and All with the day it was done. Statistics splits the minutes of each day by project in the projects' colours, with a legend, the calls of the period (Show all after twelve), the details as plain lines and a scope menu for one project or one workspace. Show series on a call page opens the page of the series: the next call, what is left open, what changed since last time, the past calls and the decisions in force.
- **Windows: the first start and the New project window look like the app you then use, and the install speaks plainly.** Both stand in the Daybook's frame (a card for the step, the list of steps beside it). The speech engine step says what it installs in your language and says once that no admin rights are needed; the install shows plain steps ("Installing 42 packages...") and keeps pip's own lines, with their long paths, under Details, and the package bar no longer disappears between lines. The speed test shows a bar and the seconds it has been measuring and says the first run can take a few minutes because it downloads the speech model. When the microphone check fails, the advice (plugged in, switched on, not muted) is in sight and in your language, not only under Details. The key step now names the three ways to get tips and notes: Claude Code, a ChatGPT account (Codex) and a Claude API key, as Home does. A recording you play no longer grows wider than its card, the notice of an interrupted project move opens Settings > Projects, and the Ukrainian text no longer has the English word "Ask" in the middle of a sentence (PB-452).
- **Windows: the tips window shows one thing at a time (PB-405).** The header keeps On me, Pause, End call and the three dots. The microphone switch, proactive tips, the call language, Home and the call recording's buttons moved into the three dots, each doing what it did, with its state in the words; Listening, Paused and Mic off show as a word in the header. A running recording reads Screen recording 12:35 (or Sound recording) with its own mark, and an audio problem reads Audio is not captured, so they never look alike. A long tip scrolls inside its card with an arrow and a fade instead of being cut off. Shortcuts are named by Windows keys and never by the Mac's signs. The Mac's tips window is unchanged.
- **Windows: Ask your computer (PB-454).** Settings > Account > Apps on Windows, as on the Mac: the one-time explanation, Let apps use my AI routes (off by default), the line that says whether this computer is connected, Apps may use my API keys, app tokens made and revoked after Windows Hello with their routes and monthly ceilings, the asks of the last 24 hours without any text, and Clear holds. While it is on, signed in and awake, one background connection answers your apps' asks on this computer; turning it off, signing out, another account, sleep and quit close it within 5 seconds. The keys stay in Credential Manager. Your Claude and ChatGPT accounts are offered to apps only on a Mac, so their switches show as unavailable here.
- **Windows: a saved sign-in or key no longer looks missing for a moment.** When several parts of the app read and wrote Credential Manager at the same moment, Windows sometimes answered that an entry it had just saved did not exist, so a step could act as if you were signed out or a key was gone, and a removed entry could stay behind. The app now makes one Credential Manager call at a time (PB-454).
- **Windows: one preparation form.** Start a call now, Plan a call and the new Prepare button beside every call of the week's time line open the same form; only the main button differs (Start call for a call by hand, Open the Meeting Sheet for a planned one), so the name of a planned call is never typed again. The preparation opens as Quick on the call's own page; Expert widens that page to the whole window and keeps what you typed, and so do Back to the form and the page again. Prepare stands in the head of the preparation and again at its very end, after every field and the last Meeting Sheet, with the same action, and the message of a failed preparation is shown above that last button; a failed start is told at the bottom of the form, and a call that did not start gives the form back as you typed it. Nothing was removed: the project, title, languages and recording options are in the form, and the sources, the browser, the evidence choices and every Expert control are in the preparation on the call's page (PB-402).
- **Windows: Home is your day, as the Mac's Day screen.** The next call is on top with its name, its time, whether its Meeting Sheet is ready and one main button (Prepare before it is prepared, Start call once it is), with the call's languages next to it. Beside it, This week shows your week with a dot per call and the open day as a time line in your projects' colours; click a call to open it, or a day to see it. Two calls at the same time ask which one you join, never pick one by themselves, and your choice (with Swap) is kept in the same file as on the Mac. A call by hand is one button, Start a call now, that opens the form. On you moved to Tasks, This week's numbers and the search are on Calls and in the header, and Plan a call and Transcribe a recording open from New in the side menu; nothing was removed (PB-403).
- **Windows: Settings is a menu of groups with one short page, as on the Mac.** On the left the Mac's groups in the Mac's order (Account, Team for someone who may set a team's standard, General; Projects, Storage, Call recording, Transcription; Integrations, AI; Components, Usage, Help, About), on the right the page you chose. Everything about AI is one page: what is connected and the Claude key on top, and under Advanced the AI of each job, the order the switch tries, the models, the call agent, the spending limits and Local AI. The search lists the settings it finds, opens the right page (and Advanced when the setting is in it) and marks the setting for a moment; the buttons and notices that lead into Settings (from Home, the lock panels, the recording picker, a missing AI, a spending alert, a move that was cut, Export first) open their own page; Usage leads to Insights. No setting moved out of the app or changed its default; the pages Meeting Sheet and Modules of the Mac have nothing on Windows yet and are not in the menu (PB-404).
- **Windows: one page per call, before and after it, as on the Mac.** Before a call, Plan a call (and Prepare on the next call, which opens it) has Open the Meeting Sheet under the call's title, so the sheet no longer opens in the middle of Home, and Back returns to the form with its calendar event kept: the call's own page shows Preparation (the whole Meeting Sheet), Tasks (On you) and Earlier calls of the same meeting, with Back at the top left. After a call, the page opens on the Summary, with the notes first and the recording, Drive, HubSpot, Series and Analysis in a side column; the tabs are Summary, Tasks and Transcript. Decisions and Risks are shown once, in the lists you edit in place (the notes no longer repeat them; Copy and Save as Markdown keep the full notes). Tips shown, Open folder, Export, Change project and Delete call (in red) are in the three dots menu next to Follow-up.
- **Windows: Daybook, the base (the style, the side menu, the day rules and project colours).** Settings > General > Style now offers Daybook, in Light and Dark, in the main window and the tips window. Pacenote Dev opens in Daybook, as on the Mac: a fresh install starts in it and an older Dev install moves to it once after the update; a style you pick after that is kept and the mode never changes. Pacenote stays on Broadsheet. The window has the Mac's side menu in the Mac's order (Call with New call, Plan a call and Transcribe a recording; Day; Calls; Tasks; Team; Search; Console; Settings) and a header with the search of the calls, in every style: a style changes only the colours, the type and the corners. Calls is a new screen with your past calls, their search, the week and Insights. Every item is reached with Tab and read by Narrator, and the Call menu moves with the arrow keys. Settings > Projects gives each project a colour (Automatic, Blue, Green, Terracotta, Plum, Mustard or Brown), kept in the same file and keys as on the Mac. The day rules of the Mac's Day screen (which days show, calls side by side, which call is joined, which recording belongs to which call) now live in the shared core with the Mac's checks (PB-449).
- **Windows: Prepare my call from the phone.** With Show my calls on the phone on, a preparation you ask for on the phone is now made by your PC too, as by the Mac: while the app runs, you are signed in and no call is running, it takes the request (so no other computer of yours prepares it twice), prepares the call as Prepare does and tells the phone it is ready, or why it could not (busy, out of credit, needs setup). The phone now holds a week of your calls, at most 300, the nearest first. When the server prepared a call itself, Up next and the call page say "A preparation from the phone exists." with Open; nothing is copied into your sheet. A PC takes requests once the Pacenote server accepts them from Windows devices (it takes Macs only today).
- **Windows: the small rest of parity with the Mac (PB-455).** Usage statistics now wait as long as the server's Retry-After says (a wait of 1 minute to 6 hours, also after a restart; a 429 without the header waits an hour). An organization owner who may set the storage mode sets it for everyone, and a move that stopped is listed under Waiting for you with the step that stopped it and Try again. The call page says which limit stopped an automatic analysis, with its numbers. Settings > Team lets an owner, admin or C-level person set the lead's view of call analysis (with a confirmation before evidence), the organization's default type and every team's type, and a team lead set the type of their own teams. The rotated performance logs are in the support bundle. A server-only call with no transcript lines no longer waits up to 4 days for a quality file before its copy leaves the PC.
- **Windows: sign-in is required, as on the Mac.** Signed out, the window now shows only Sign in to Pacenote (email and password, Continue with Google, a new account, the forgotten password and the two-step code all work there, and the first-run guide comes after it; on a first run the screen installs the speech engine first, since the sign-in runs on it). Nothing with your calls, tasks, search, projects or settings opens before that, whichever button, `pacenote://` link, tray item, notification or second start asks for it, and the app itself refuses to list or open calls while signed out, not only the window. A link waits up to 3 minutes for the sign-in and then opens once. Signing out, or a session the server ended, covers the window with the sign-in screen and closes every other window (the console, the Pacenote browser, the tips window with its after-call screen and the call strip); the next sign-in starts at Home. A running call is never cut: the sign-in screen comes after it ends, and the tips window closes then. Offline with a saved sign-in Pacenote opens as before, a build with no account server opens without a sign-in, and your calls and files stay on this PC when you sign out (the organization's Company playbook copy is removed, as before) (PB-445).
- **Windows: Outlook calendars in Up next.** Settings > Outlook calendar connects one or more Microsoft accounts (Outlook.com or Microsoft 365) in your default browser, with read-only access to the calendars and nothing else. Their calls show in Up next next to Google's, with the same rules (all-day, cancelled and declined events left out, recurring meetings as their occurrences, the Teams link opened in its place, one meeting in two calendars shown once), and the offer to start tips, the team calendar and the phone calendar take them too. The access stays in Windows Credential Manager; Disconnect removes it from this PC. The card appears once the Pacenote build has its Microsoft app registration (PB-456).
- **Windows: with two or more call languages, each phrase reaches the transcript sooner, and the tips with it.** The speech model used to go through every phrase twice, once to tell its language and once to write it; now one pass serves both, for exactly that phrase, and the language is still checked on every phrase. With one language, on the Mac, and with an older speech engine nothing changes (PB-459).
- **Windows: one true list of what Windows still lacks against the Mac of 0.36.3.** `docs/parity.md` now has a row for every Mac change from 0.35.0 to this version with its real Windows state and the file that proves it, and a section Missing for 0.36.3 with 35 gaps, each with its card (or no card yet) and a size. Rows that said Done too early now say Done in part with the gap (for example the phone preparation, H21 and H22, is not on Windows, and the phone calendar still reads 36 hours, not a week). The Windows pages `docs/en/windows.md` and `docs/uk/windows.md` list the same gaps; no code changed (PB-448).
- **Fixed on Windows: two account checks at once no longer fail.** When Settings and another part of the app read your plan at the same moment, one of them could stop with "the core did not answer"; each now writes its own temporary file, and a busy file only keeps the plan it already had.
- **Tips that stop in a call come back.** When the tips engine died during a call, the call went on without tips and
  nothing said so. Now Pacenote starts it again once by itself: it knows what was said and which tips you already have,
  so nothing comes twice. If it stops again, a notice says so, with Try again. The recording, the transcript and the
  notes never wait for it (Windows).
- **Windows: an organization project keeps its storage mode after a change of accounts (PB-331).** As on the Mac, the
  mode this PC agreed with the server and the moves waiting for you are kept per account, and a mode the organization
  sets holds for every member: a project's card says so and offers only that mode, and Pacenote never moves a project
  against it. Settings > Storage lists the moves under Waiting for you with one button, Review the move. Files on this PC
  still move only after your choice, and nothing moves while the server cannot say which mode the organization set.
  Setting the organization's mode for everyone is on the Mac for now.
- **Windows: a colleague's file never runs a program.** A file opened from the Team tab opens in its own app only when it is
  a document, a table or a picture (md, txt, json, csv, pdf, png, jpg, docx, pptx, xlsx). A script, a shortcut, a program
  or a document with macros is not opened, and Pacenote says why.
- **Fixed on Windows: calls and files on the Pacenote server open again (G8, A20a).** A colleague's files on the Team
  tab, an own call kept on the Pacenote server alone, rebuilding the list of such calls, and the choice of where new
  projects are kept got none of what the window sent, so they always failed ("Could not open the call").
- **Fixed on Windows: a call gets its notes after Pacenote was closed before them.** When Pacenote was closed right
  after Stop, while the end of the transcript or the notes were being written, or was stopped by force, nobody wrote
  the notes later. Now Pacenote writes them at the next start, once, one call at a time and never during a call. Only
  the calls such a run left without notes get them: older calls without notes are not touched. If it fails three
  starts in a row it stops trying, and the call's page has Make meeting notes, which every call without notes now
  has. In a project on the Pacenote server alone such a call stays on this PC until its notes are written and
  uploaded; its page says so and offers Send without notes. After 30 days it leaves without notes. The page of a call
  opened from the server says how to delete it, and opening a call gives a rebuilt list its real title.
- **Fixed on Windows: a move between storage modes never strands a call, and says why it cannot start.** A project
  kept on the Pacenote server alone could be moved to the server with a copy while a call still waited on this PC to
  be uploaded (closed before its upload, or killed during the call); that call then never reached the server or the
  project's folder. Such a move now waits until the call is finished and sent and says so, and a call already left
  behind this way, notes written later included, is sent at the next start and then put into the project's folder. A
  project the wizard makes in a server mode tells the server its mode instead of asking you to review a move. One waiting call no longer blocks the moves of every other project, and a move
  that cannot start or stops says why (calls waiting here, the server's backup copy not made yet, the server not
  answering) instead of one sentence for all.
- **Fixed on Windows: a call closed before its first contact with the Pacenote server is uploaded.** When Pacenote was
  closed right after a call of a project kept on the server alone, the call had no record on the server, so its transcript waited on this PC at
  every start and nothing said so. Now the record is made first and the files follow, also for a project that has moved
  to the server with a copy since; what still waits is asked again every 5 minutes and named in the log.
- **Fixed on Windows: the calls of a project kept on the Pacenote server with a copy on this PC reach the server.** Only
  the files a move had sent were there: a call recorded later stayed on this PC, nothing said so, and a project the
  wizard made in this mode sent nothing at all, your own files included. Now each call goes up after it ends and joins
  the read-only copy when it is finished (no longer offered to continue, its notes and rating written). Calls recorded
  before this version are sent at the next start.
- **Fixed on Windows: a call that starts while files go to the Pacenote server gets its tips.** In a project kept on the
  server with a copy on this PC, a call started right after Pacenote was opened could have its first files made read-only
  by the upload that was still running. The tips then stopped at once and the whole call had none. A call that runs now
  stays out of the read-only copy until it is finished. Files an earlier version made read-only are given back,
  Continue call works for such a call, and a call that runs is never removed from this PC or replaced by the server's
  older copy.
- **Fixed on Windows: storage says what is left.** A move cut when Pacenote closed is named at the next start and can be
  continued from the project's storage card, which also counts the files that still wait for the server. A call deleted
  everywhere no longer stays on Home. The check before a move back to this PC no longer counts every file as an expired
  recording. A lock file of a recording is no longer sent to the server.
- **Fixed on Windows: a new project starts where Settings > Storage says new projects are kept**, as on the Mac (a
  folder the wizard makes; an existing folder still needs the move). Home no longer says "Notes ready" for a call
  kept on the server alone that has no notes, the account card says "this PC", and the wizard's folder choices are
  one per line with a plain example path.
- **Windows: Pacenote server alone, as on the Mac (G8, M2).** Where this project is kept, the first-run choice and the
  default for new projects offer Pacenote server alone, and a new account is suggested it. Its calls record into a
  temporary folder and leave this PC only after a verified upload; a call whose transcript a quit or a crash left
  unfinished stays until Pacenote has finished it and uploaded the rest. When you move a project that is already on this
  PC, its files are uploaded and also stay here; on the Mac you can then remove them.
- **Fixed on Windows: Home shows a call kept on the Pacenote server alone as one after its files left (G8, M2).** When
  a pass removed a call from this PC, Home kept the old row, and its page tried to open the files that were gone. Home
  now reads its calls again after every pass.
- **Fixed on Windows: the notes of a call kept on the Pacenote server alone are uploaded at once (G8, M2).** While the
  call could still be continued (60 minutes), the notes and the other files written after the call stayed on this PC
  only, and nothing uploaded them before the next call or start. Now they are uploaded right after the call, and the
  call leaves this PC when Continue call is no longer offered.
- **Fixed on Windows: Delete everywhere takes every version of a call off the server (G8).** With a copy on this PC,
  Delete everywhere deleted only the newest version of each file, so the replaced archive of the call's text and older
  versions stayed on the server for 30 days. Now it deletes every version the server lists for the call, checks that
  nothing of the call is left before it removes the files here, and keeps everything when the server's list cannot be
  read. The lock file of a call's recording is no longer uploaded. A call of a project on the Pacenote server alone
  that is still on this PC gets the same delete, and a call whose files already left this PC says how to delete it:
  keep the project on Pacenote server and a copy on this PC, then choose Delete everywhere.
- **Fixed on Windows: the storage choice shows one option per line (G8).** In Where this project is kept and the
  first-run choice the three options ran together in one paragraph with lines across the text.
- **Windows: What the server keeps (G8).** Settings > Projects > Where this project is kept has What the server keeps
  for a project on the Pacenote server: the calls that still have files there and a count of the project's other files.
  A deleted call is not listed, so you can see that Delete everywhere took its files off the server. It only reads.
- **Windows: a project kept on the Pacenote server alone records and reads its calls (G8, M2).** A project another computer put on Pacenote server alone records into a temporary folder; after the call its files are uploaded and leave this PC only once the server has read back each one and the file has not changed since, as on the Mac. Nothing is removed without network, during a pause or on a refusal, and Pacenote tries again every 5 minutes. Such calls stay in the list (rebuilt from the server if its index is lost), their page brings the transcript and notes back from the server and is read only there, a call waits on this PC until its quality rating is written and uploaded, and the search, the quality judge and the usage numbers read them too. Choosing this mode in Settings comes next.
- **Windows: Not uploaded and the watched copy (G8).** Settings > Projects > Where this project is kept now has Not uploaded: the project's own folders and files that never leave this PC, with patterns, a folder of the project, the two size limits and Restore defaults. For a project kept as the server and a copy on this PC, Pacenote watches the folder: a copy file changed outside Pacenote is restored from the server with your version kept for 30 days, a new own file is uploaded, and own files removed from the folder are listed with Keep. The watcher waits during a call, on low battery and on a metered network.
- **Windows: where projects are kept, the first part of the rest (G8, A20a).** Home asks once where your projects should be kept and moves them only after Move now; Settings > Storage keeps the default for new projects on your Pacenote account and shows a project another computer moved. Deleting a call of a project kept on the server asks Export first or Delete everywhere. A colleague's call in the Team tab lists its files on the Pacenote server; opening one keeps it only while the page is open, and a recording plays in Pacenote's own player.
- **Fixed on Windows: moving a project to the Pacenote server no longer stops at "incomplete" (G8).** With Sync to Pacenote server off, calls recorded before the move had no record on the server, so their transcripts, notes and recordings could never be uploaded. Once you confirm the move, Pacenote now sends those calls first; the check before the move says how many, and Sync to Pacenote server stays off. A call removed from your list, marked not to sync, recorded with another account or that may still be continued is left as it is, and the move names each such call and why. Nothing is removed from this PC when a call could not be sent.
- **Fixed on Windows: Pacenote updates its own files of a call in the read-only copy (G8, M3).** Naming the speakers, the quality rating and the Notion and Google Meet records failed in a project kept on the server with a copy on this PC, because Windows does not replace a read-only file. Pacenote now makes only its own service files of the call writable for the change. Rewrite notes of a call in the copy now says plainly that the notes cannot be rewritten on this PC, before any AI request, instead of failing after it.
- **Fixed on Windows: Delete everywhere works in a project kept on the server with a copy on this PC (G8, M3).** The copy is read-only, so Pacenote could not note that the server had deleted the call: it said nothing was deleted and left the files on the PC. After a delete the copy also no longer brings part of the call back from the server: every file of the call is deleted on the server first, and without network or on a refusal nothing is deleted on the PC. A file that is in use (a recording open in a player) keeps the call in the list with the reason, and Delete everywhere again finishes.
- **Fixed on Windows: the start cleanup of a project kept on the Pacenote server alone runs (G8, M2).** The app refused that step at every start, so temporary call files left by a crash were not looked at. It now runs while you are signed out too: it asks the server nothing.
- **Windows: what you change on your phone shows on this computer.** A task you tick, a task, a decision or a risk you edit and a note you add on the phone now come to Windows, as on the Mac: in On you, the Tracker and the call page, within 2 minutes while the window is open, or at once with Refresh in the Tracker. The phone's note stands at the end of the call's notes under "From your phone" and stays there when the notes are written again.
- **Windows: an edited decision or risk and rewritten notes go to the server by themselves.** They used to wait for Sync now. An opened call page also sends what changed, and after a start the calls of the last 30 days that waited (no network, the app was closed) are sent. A call stopped before anything was recorded is never sent (PB-335).
- **Fixed on Windows: clearer words when a move stops and at the end of a call.** A move to the server that stops says why in words, not as a code, and a notice shown at the start is in the window's language. After End call the window says Call ended, and the line about a late transcript no longer moves the End call button.

## 0.36.4 (2026-12-30)

- **Mac and Windows: the load of a call reaches the author with Help improve Pacenote (PB-465).** `call_ended` now says how the computer coped with a call, only as ranges and fixed words: how fast the speech was transcribed and the longest queue, the share of the call on battery and the battery used per hour, the average power (Mac), the worst memory pressure, the most swap in use (Mac), the memory class of the computer, the load mode and its reason, and which speech model (never its path). Before, the server dropped the battery and energy values and every transcription speed value, because the app's names and ranges were not the server's. A contract test now compares the app's list with the server's on every machine. PRIVACY.md and the guide name the new data.
- **Mac and Windows: a Light call with one language spends less of the speech model on language checks (PB-466).** To offer a change of the call's language, the recorder checks the spoken language of every third phrase, and of every phrase for a minute after one phrase sounded like another language; on a 17 minute call on battery that took about 17 percent of the speech model's time. In Light load mode with one call language, after the first 3 minutes only one phrase in 16 is checked (about 4 percent), and every phrase is checked again at once when a phrase is decoded unsure, comes out in another script or is heard as another language. A real change of language is still offered, at the latest about 16 phrases and 20 seconds of that language later. Full mode and calls with several languages are unchanged.
- **Mac and Windows: the call window stops drawing endless animations on battery, in Light mode and when it is covered (PB-467).** The ring at the recording dot, the five sound level bars and the blinking dot redrew the window all the time. In a 30 second test of an idle call window they took 2 to 5.6% of a processor core in a headless browser (0.1 to 0.9% with them off). Now they stand still, as under Reduce motion, in Light mode, on battery, and while the window is covered (Mac), minimized or hidden, and move again when none of that holds. Listening and Paused stay easy to tell apart without motion: the state word (read by VoiceOver), a filled or hollow dot and the timer colour.
- **Mac: after an app update the components and the right speech model arrive while you stay signed in (PB-461).** The background update of Pacenote's Python and packages waited for the storage worker, which runs as long as you are signed in, so it waited until a sign-out and the lighter speech model this Mac wanted came only after that. Now the worker is stopped when no upload is in flight, the update runs, and the worker starts again. Preparations, notes and a call still hold the update as before. An update that has waited over 24 hours writes one line to the log with the name of what holds it.
- **Mac and Windows: a Light call no longer keeps the Local AI engine in memory (PB-462).** In Light load mode a call embeds no lines, but the built-in embedding engine (up to 0.94 GB) stayed loaded until late in the call. Now, as soon as the call says it runs Light, Pacenote lets the engine go: it quits about 20 seconds after its last use and the app no longer wakes it every minute. What still needs it during the call (a search of the project, a Company context search, Prepare now) starts it again and it goes after use; the check after the call works as before and lets it go after 40 seconds. Full calls are unchanged.
- **Mac: the speech model no longer takes more and more memory during a call.** The recorder's memory used to grow by 0.7 to 1.6 GB over a call, because the speech engine kept the memory it no longer needed for later. That leftover memory is now limited by the Mac's memory (256 MB on an 8 GB Mac, 512 MB up to 16 GB, 1 GB above), set right after the model loads. In a 12 minute test on a 32 GB Mac the recorder peaked at 2.9 GB instead of 3.7 GB (and at 2.2 GB with the 8 GB Mac's limit), with the same transcript and no measurable change in speed. The log has a short line with the engine's memory numbers a few times per call. Windows is unchanged (PB-463).
- **Mac: the performance log sees all processes (PB-464).** Up to 0.36.3 the log read only a sixteenth of the Mac's process list, so the recorder and the other parts of Pacenote were missing from most lines and Pacenote's own load looked smaller than it was. A part whose name could not be read once is now asked again at the next readings. Logs from 0.36.3 or older are not comparable with the new ones (see DEVELOPMENT.md).
- **Mac: the stall log no longer counts the Mac's sleep, and names the cause better (PB-470).** A wait of the main thread that crossed a sleep or began right after a wake is written as one "crossed sleep" line instead of a stall. Each stall line now also says how long the main thread itself ran during the wait, so a report tells work in the app from an app the system did not run, and the stack of a 30 s stall keeps 40 frames instead of 15. `tools/stall_report.py --groups` counts the stalls by screen, hour, last action, main thread time, call and, with a `pmset -g log` file, closeness to sleep and wake.
- **Mac: a Daybook list always opens inside the visible screen.** When a window stood partly below the screen's bottom edge and a button of it was under that edge, its list (the block menu of the Meeting Sheet, its method menu and every other list of Daybook, one shared code) opened above the button but still partly under the edge. Now the list is kept inside the visible screen; its keys, VoiceOver labels and rows do not change (PB-447).
- **Mac: Prepare also at the bottom of the Day screen's preparation form.** On a call's own page in Daybook, the same Prepare button (same text, same action, same disabled rule and hint) now stands after everything in the form, so you press it where you finish instead of scrolling back to the coloured head. The head's Prepare stays and is still the only button Return presses. If the preparation cannot start or stops with a message, the page scrolls up to it. While a preparation runs the form is replaced by the progress as before, and the Expert steps do not change (PB-457).
- **Fixed: your quick reply no longer carries the other side's sentence under your name.** With the other side on speakers, the microphone hears them again, and when you answered less than a second after they finished, your line in the transcript began with their sentence and took the time they started ("Our budget for the pilot is $12,000. Okay, great." for your "Okay, great."). Now such a line keeps only your own words, at the time you said them, and is placed after their line. In doubt the line stays whole, so none of your words is lost (also when the echo is a line of only one or two words, which looks the same as your own repeat); a line that is wholly an echo is still left out, and a reply that repeats their words after they finished stays as you said it. How the microphone is recorded does not change (PB-442).
- **Mac: Help > Demo call and Demo presentation say when they could not open, instead of an empty white window.** If the demo page does not load, its script does not start or it still shows no text after two looks a few seconds apart, the window now says "The demo window could not open. Copy diagnostics and paste it into your bug report." with the Copy diagnostics button instead of staying white. The reason is written once to `logs/app.log` as an error domain and numbers only (the page's error count, file and line number, no text), and every demo open writes one line of such numbers, so the cause of the white window can be found (PB-444). A check that opens both demos for real showed that they draw the same with the Pacenote components absent and present, so the demo does not need them; a demo page that loaded and then stopped answering still stayed white with no line in `logs/app.log`, and now it also gets the message, at most about 12 seconds after the page loaded (PB-446).
- **A move to the server no longer stops as "incomplete" for ever.** Moving a project to the Pacenote server stopped with "The move stopped: incomplete", and Continue gave the same at once. Now a stopped move says why in words, with counts and what to do: calls that are not on the server yet (by name), files that did not upload, files from Google Drive that did not arrive, or a project folder that is not there or cannot be read now (an unmounted disk, an offline cloud folder). The same words, never a code, stand in the stopped window, after Continue and in the line of Settings > Storage, and each place names its own button: Continue in the Mac window, Try again in Settings > Storage, and on Windows choose where to keep the project again and press Move this project. A file you removed before it was uploaded no longer holds the move; a file in a call's `.work` folder with a name Pacenote does not know stays on this computer, is never sent or removed, and the end of the move says how many stay. A move that ended shows "Move done" with a check and the number of files on the server, no longer the check before moving. Nothing of yours is changed or removed by this (PB-438).
- **Fixed: one press of Move this project moves a project to the server, also with Sync to Pacenote server off.** The move stopped at once because the project's calls were not on the server yet: with Sync off (the default) they were never sent, and the sweep at launch takes only the last 30 days. Now, after you confirm the move, Pacenote first sends the calls of this project that are not on the server yet (their details and notes, as Sync sends them), all of them whatever their age, oldest first, with "Sending calls to the server: N of M" in the window, and then the files go; the confirmation says so. The organization's rules and your rights apply as in the usual sync. A call you keep off the server (Don't sync), removed from the server or deleted on another device, or removed from your list of calls, is not sent by the move: it stays on this computer, and the end of the move names it. The calls come from the project folder, also calls another computer recorded there. A call that cannot be sent (no connection, refused by the server, too large) does not hold the others: the stopped move names each call that waits with what to do, and Continue tries only those again; a call that is still being recorded or finished waits the same way. The project's Sync switch is not changed. Stop, a quit or a call in the middle sends nothing twice and loses nothing, and no file of yours is changed or removed (PB-438).
- **The last minutes of a call are no longer lost after a quit.** When Pacenote quit or crashed before the end of a
  call was transcribed, the next start threw that audio away if the transcript was not where it had been: a call moved to
  another project, a project folder on a drive that was offline, or a transcript that could not be written. Now the call
  is finished where it is, or the audio waits for a later start; only a call you deleted loses it, and it no longer
  comes back when you delete it while it is being finished (Mac and Windows).

## 0.36.3 (2026-12-28)

- **Fixed: a quick answer stays below your question in the transcript.** A quick answer of the other side was written above your question, because your line waits up to 3 s for a possible echo while theirs is written at once; the notes, Ask about this call, the call page and the live tips read that order. Now a line of the other side that comes in while an earlier line of yours still waits is written right after it, so the transcript, the transcript with speaker names and the tips get those lines in time order (lines spoken over each other can still come out of order). Such a line can reach the tips about 3 s later; any other line is written at once as before. Rows already written never move, markers such as paused, muted and call started keep their place, and an earlier part of a continued call stays as it was (PB-440).
- **Fixed: with no AI signed in, Pacenote says so and opens Settings > AI, instead of a raw error.** With the components installed and no AI signed in (for example the ChatGPT account signed out of Codex), Call memory and an answer in the tips window showed "Codex: not logged in with ChatGPT", the notes after End call said they could not be written with a log path, and Help > Ask about Pacenote said "The answer is not available right now". Now each of them says "No AI is connected: sign in to one or add a key in Settings > AI." with Open Settings > AI; the notes notice adds that the transcript is saved and the notes can be made later on the call page, and Ask about Pacenote still shows a built-in help card when one matches. A failure of a signed-in AI (a limit, no credit, a rejected key, a timeout) keeps its own sentence, and the raw text goes to the log only. The notice of other failed notes no longer names a log file. The Meeting Sheet's preparation form checks the size, the sources and the project folder list again when it is opened again and when the components are installed, so "(The sheet engine stopped (code 127).)" no longer stays after the install (PB-430).
- **Fixed on the Mac: signed out, no window shows your calls.** Without a session the sign-in window was shown, but Help > What Pacenote can do > Try it opened Home with every call, note and transcript of the Mac (and Transcribe and Search), and Pacenote > About Pacenote opened Settings. Now every window with calls, tasks, search, projects, people, preparations or settings checks the sign-in itself, whichever menu, button, link, shortcut, notification, Dock drop or Try it asks for it, and shows the sign-in window instead. Nothing with calls opens while the saved session is still being read; the window you asked for opens once it is known. Signing out, or a session the server ended, closes all of these windows, not only Home, Settings and the welcome tour, and a question that was open in one of them no longer brings back the menu bar panel with Up next. About Pacenote signed out shows the standard About panel with the version. A live call keeps working as before, and a file dropped on the Dock waits for the sign-in and then opens once, like a pacenote:// link (PB-443).
- Set up organization, step Teams and leads: a long list of teams now scrolls, so the title, the new team row and the buttons stay in the window (PB-433).
- **Fixed on the Mac: Ask about this call searches the project of that call.** Once Call memory had been opened, Ask about this call on the page of a call of another project still searched the first project and showed its question, answer or error. Now every Ask about this call opens Call memory with the project of that call, also when the window is already open. A new project, from that button or from the Project field, clears the question, answer and error of the one before, and an answer that comes back after the project changed is never shown. A call whose project is not in the Project list chooses no project, so you pick one. Search from the side bar or with Command F keeps the project you chose last (PB-436).
- **Fixed on the Mac: the Delete call window opens tall enough to show every place.** The window was only the title, one sentence and the buttons, with the list of places and the ticks out of sight, and the result view kept that height. The window now fits its list (up to 520 pt, then it scrolls) and grows when the loading line turns into the list and into the result. The update prompt's list of changes got the same sizing (PB-428).
- **Fixed on the Mac: the sample call shows its four lines.** On first run the sample call (Sample kickoff) and its Transcript said "The transcript has no lines yet", because the call page read only lines that carry a language, like "(en)". The call page, its Transcript, the Day page and the call analysis now read a line without a language too (a line with a language reads exactly as before), so sample calls made by earlier versions show their lines as they are, and no call file is changed. New sample calls are written with the language (PB-429).
- **Mac: a ticked task kept on this computer shows under Done and All.** With Notion not connected, ticking a task in Tasks made it vanish: Done said "No open tasks" and All listed open ones only, so a task added with New task could not be found again. Done and All now list ticked tasks of a call and added by hand, they can be ticked back there, and an empty Done says "No done tasks yet". Tasks of a deleted call stay out of every filter (PB-431).
- **Mac: in a narrow window the notice "Call analysis is available" and Meeting name in Plan a call read as words.** At the smallest window width the title of a Home notice was cut to one or two letters per line; it now wraps by words and the buttons go under the text when the row has no room (all Home notices). Meeting name keeps room for a few words, and When moves to its own row when they do not fit side by side. At the usual width nothing changes (PB-435).
- **Help menu > What's New in Pacenote shows the news.** The menu item opened the top of Settings > Help, and the list of changes stood far below it. It now opens Settings > Help scrolled to What's new and marks it for a moment, also when Settings is already open on Help or on another tab. The other ways to open Help still open its top (PB-437).
- **Fixed: Move up and Move down in a Meeting Sheet block menu now move a block past the next block you see (Mac).** A block next to a hidden empty block (one that shows only when something is found) seemed not to move, because the move swapped with the hidden one. Also, after you delete the only fact of a block, the Undo line is scrolled into view instead of staying above the visible part of the sheet (PB-432).
- **Fixed: your reply is no longer taken for an echo of the question (Mac and Windows).** Without headphones the microphone hears the other side too, and Pacenote removes that echo from the transcript. It compared letters, so a real answer in similar words was removed as well ("Yes. I will send the security questionnaire answers and the SOC 2 report by Friday" after "Can you send the report and our security questionnaire answers together?"), and the promise was missing from the notes. Now a line of yours goes only when the other side said nearly all its words at the same moment; a new date, day, number, name, yes or no, or promise always keeps it, and so does a short reply said over the other side ("Yes."). In doubt the line stays, so now and then an echo can appear twice. The log counts every removed line with the reason and score, without its words, and the Mac's system check keeps those lines (PB-434).
- **Fixed on the Mac: without the components Pacenote says they are not installed, with an Install components button.** Search, Review follow-up on the call page, Prepare, and the preparation form's Sources and project folder showed a system error such as "The file python doesn't exist." or "The sheet engine stopped (code 127)", and "Looking for related items..." never ended; Help > Ask about Pacenote said "The answer is not available right now. Try again in a moment." although the text next to it promised the built-in help. One check now runs before any of them starts, and each place says "Pacenote's components are not installed on this Mac yet." with Install components, which opens the same install window Home and Settings > Components use; Ask about Pacenote adds that the built-in help comes with the components, and the text next to it says so too. Other failures of these places say a short sentence; the error class goes to the log, never to the window (PB-430).
- **Fixed on the Mac: a long notice no longer makes Home and Settings taller than the screen.** A longer notice (for example after a call whose notes could not be written) grew Settings from 692 to 2112 pt and Home from 925 to 2072 pt, and closing the notice did not bring the size back. The windows now keep the size you gave them, the notice text wraps inside the window, and a Home size saved too tall is cut to the screen at the next start (PB-439).

## 0.36.2 (2026-12-27)

- **Prepare my call from the phone (Mac side, second part of the phone app).** When your phone asks for a preparation, your Mac now takes the request, prepares the Meeting Sheet the way it does when you press Prepare (your AI route, project folder, memory and evidence), and tells the phone it is done. While the Mac is open and signed in it asks the Pacenote server every 10 seconds (the server can change the interval) and when it wakes from sleep, never during a live call. It never opens a dialog for a phone request: if the preparation needs a choice from you (no AI set up), the AI has no credit, another preparation or a call is running, or you are signed out, the phone is told which of these it was, with no text from your call or sheet. The sheet is uploaded for the phone by the same rules as before (no Verbatim, no researched pages); for a call with no project, or a project with Sync off, it is prepared on the Mac only and the phone says so. The preparation shows in Up next like one you started. Needs the server's phone preparation switch (off by default); with an older server the Mac asks once every 10 minutes and nothing else changes (PB-363).
- **The phone holds a week of your calls.** With Show my calls on the phone on, your Mac now sends the events of the calendars you ticked from 3 hours ago to 7 days ahead (it was 36 hours), at most 300, the nearest first, so you can ask for a preparation of next week's call from the phone. Home, Up next, auto start, the tips and the team calendar still look 36 hours ahead. The wider read runs only while the switch is on, never during a live call, and at most every few minutes. When a Google calendar does not answer, the phone keeps the events it had and no prepared sheet is taken off it. Fixed on the Mac and on Windows: the server refused every calendar with an event because the event key was too short, the upload went to the wrong address and its fields had other names; now a Mac and a PC of one account make the same key and the phone gets the calendar (PB-384).
- **A preparation the server made from your phone is shown on the Mac, not taken in (Mac side, fourth part of the phone app).** When the Pacenote server prepared a call after you tapped Prepare on the server on your phone, the call's page and the Up next card now say "A preparation from the phone exists" with an Open button, which opens that call's page of the phone app in your browser (it shows the server's preparation when your Mac has uploaded no sheet of its own for the call; otherwise it shows your Mac's). Your Mac never takes it in as its own sheet and never overwrites its own: the choice is yours. Once your Mac prepares the same call later, its result wins and the line goes away. A request you chose the server for is not claimed by your Mac. Nothing shows while the server's switch for preparing on the server is off, and nothing shows until the server lists its preparations to the Mac (a server part that follows). Fixed for Prepare my call from the phone: the Mac read the server's list of requests under the wrong name and sent its claim with a field the server refuses, so no phone request reached the Mac; it now uses the server's names.
- **Mac: the Dev app opens in Daybook.** A fresh Dev install starts in the Daybook style, and once, after the update, a Dev app on Volya moves to Daybook. A style you pick after that (Volya again too) is kept, and the mode (light or dark) never changes. The standard Pacenote app stays on Broadsheet.
- **One vocabulary on the Mac, Windows and in the docs: the prepared document is the Meeting Sheet everywhere.** The texts, the tips window and the docs said Brief in one place and Meeting Sheet in another (the Ukrainian texts said бриф); now it is Meeting Sheet in English and in Ukrainian, with Prepare and Refresh as the verbs. Windows and the shared tips window never say Mac: "Signed in with this Mac", "This Mac only" (now "This computer only"), "Transcribed on this Mac" and the like say this computer. A list of terms is in `docs/en/vocabulary.md` and `docs/uk/vocabulary.md`, and a test finds the forbidden words in the string files and the docs. Names of files, settings and keys are unchanged (PB-408).
- **Mac: Ask your Mac connects.** With "Let apps use my AI routes" on, signed in and awake, the Mac now keeps one connection to the Pacenote server for your apps' asks, in a background process of its own, and answers them on your routes. Switch off, sign-out, another account, sleep and quit close it within 5 seconds, waking up opens it again, a dropped connection comes back after a pause that grows to a minute, and a stop by the server (the switch is off there, another copy took over) holds until you turn the switch off and on. Settings > Account > Apps says in one line whether it is connected. Keys and the sign-in token reach the process only over its private pipe, the Keychain is never read on the main thread and never with a prompt during a call, and with the switch off (the default) nothing runs. Revoking a token from the server deletes its key on this Mac. Only the Claude key is offered to apps for now (PB-385).
- **Mac: Ask your Mac has a daily number of asks per token.** Each app token may make up to 500 asks in the last 24 hours on this Mac; the next ask is refused with a sealed "rate limited" answer that says when a place frees up, calls no model and spends nothing, and a retry of a known ask is never refused or counted. The count survives a restart (PB-412).
- **Mac: the button that deletes a call is red.** In Delete call... both Delete call and Delete everywhere (the second form of the window) now have a red fill with readable text in every style, Light and Dark, so you see that it destroys something before you press it. Cancel stays the default for Return (PB-398).
- **Fixed: a file you excluded from sync stays out of project memory (Mac and Windows).** Project memory read every file of the project folder, also the ones the project's sync exclusions keep on this computer, so their text could show up in search and in a preparation. It now skips every file the project's exclusion list hides (the default patterns too, such as `logs/`, `log/` and `*.log.*` files), and a file you exclude after it was read leaves project memory on its next update; remove the pattern and it comes back. Pacenote's own call files are never hidden by a pattern (PB-422).
- **Fixed: a small file sent to the Pacenote server no longer stays waiting for ever when the server's last answer was lost (Mac and Windows).** If Pacenote stopped or the network dropped right after the server took the file, the next try started a new version, the server refused it as out of date and the file was never marked as kept there. Pacenote now remembers the upload it started and, on the next try, finds the file it already sent (or sends the same file again), so nothing is uploaded twice and nothing is lost (PB-421).
- **Fixed on the Mac: a password reset with an empty code says what to do, and Show password is read as itself.** Pressing Set password and sign in with no code now shows "Enter the 8-digit code from the email." instead of repeating the field's name, and VoiceOver names the eye button Show password or Hide password instead of Password (PB-419).
- **Release tooling: a script for the clean macOS VM smoke test (script only, not run yet).** `tools/release/vm_smoke/vm_smoke.py` takes a DMG, makes a VM with the free tool Tart for macOS 14.4 and then the latest macOS (one at a time), installs the app, tries to walk onboarding to its Done step (written, not verified; it never starts the practice call) and writes a report. It checks the free disk first and refuses with the number it needs, deletes only the VMs it made, and has a dry run. No VM was made and nothing was downloaded; the live run is not verified (PB-213).
- **Mac: the call side is read when the recording clock is a headset with a mono microphone.** When nothing plays in the first 3 s of a recording, the helper takes a sound output as its clock: the built-in one, or, on a Mac without it, the default output. If that output also had inputs (a USB headset), nothing of the other side was recorded. Now the helper finds the call side among the headset's inputs by their channel layout. With a stereo headset microphone the layout cannot tell them apart, so nothing is recorded from that side, as before, and the log says so: the user's own voice is never written as the other side. Macs with built-in speakers were not affected (PB-358).
- **Mac (Broadsheet): the letters of the big numbers and words no longer touch.** On Home, in the preparation, in Call setup and in Statistics the big numbers and words (the titles too) were set too tight; they are now set less tight. The big heading of the empty tips window follows. Other looks do not change (PB-397).
- **Fixed on the Mac: the Meeting Sheet's Readiness tab no longer shows a note about a feature that is not built yet.** The "Team readiness" card with "Designed now, built later" is gone, in English and Ukrainian (PB-396).
- **Fixed: My focus no longer says "Not found" for a field the same sheet answers.** A field such as Budget, Decision maker or Next step now takes the answer from another block of the sheet (the qualification, the action items), with that fact's source, when the preparation is built; the fields nobody answered are one line ("Not found: Red flags") instead of one warning each (the answer is filled by the engine on Mac and Windows, the one line is on the Mac sheet; PB-399).
- **Fixed on Windows: checkboxes in Settings stand on the same line as their text.** Switch to the next AI, Remember my projects and the other ticks no longer sit apart from their label, and a long label wraps beside the box. Text fields keep the label above the field.
- **Fixed on Windows: the Insights chart of minutes by day shows the real heights and readable day labels.** The chart's columns shared a class name with the progress bars (speech engine install, speed test), so every column was 8 px high and the labels were cut. The chart has its own class now; the progress bars look as before (PB-392).
- **Fixed: the Google sign-in note no longer says the app is in Google's review.** Verification is not submitted yet; the note now says Pacenote is in beta and not yet verified by Google, so the "hasn't verified this app" screen is expected, and keeps the Advanced, Go to Pacenote steps (PB-411).
- **Fixed on the Mac: Home > View brief opens the brief.** It opened the call's Setup tab; it now opens the call's page on the Meeting Sheet tab. Opening the call by its name still opens Setup (PB-391).
- **Fixed: the no-call-audio warning no longer clears after a tap rebuild that heard nothing (Mac and Windows).** The recorder counted the call channel's silence from the rebuild, so the warning went away and the log said non-zero samples again although only zeros arrived. It now clears only when real sound arrives, and at once when it does (PB-410).
- **Fixed: a project that came back from the server can move there again (Mac and Windows).** The way back leaves the server's version of a differing service file beside yours; the next move waited for that file for ever and stopped. It now stays on this computer (PB-390).
- **Fixed on the Mac and on Windows: the phone shows a held call's notes on its calendar event.** A call started from a calendar event (Up next, the menu bar, auto start, the meeting offer) now goes to the Pacenote server with the event's key, the same key the phone calendar upload makes, so the phone links the call to its event. Pacenote keeps the event's calendar id and start with the call on this computer when the call starts; a later move or delete of the event does not change it, and only the key leaves the computer (no event id or title). A call without an event, a call recorded before this version and a call of a private project (or a private call) send no key, and a call already sent is not sent again because of this (PB-388).
- **Mac: Settings > Account > Apps (the screen for apps that use your AI routes, off by default).** A one-time window explains what leaves the computer, then the screen holds the main switch "Let apps use my AI routes", one switch each for your Claude account and your ChatGPT account (the question runs on this Mac through the official tool you signed in to; Pacenote never reads that sign-in; no switch for Gemini), "Apps may use my API keys", the list of app tokens with make (Touch ID, shown once) and revoke, the routes and the monthly ceiling of each token, what your key limit counts (this Mac), and the asks of the last 24 hours without any text. Settings > Usage gets a Clear holds button. English and Ukrainian (PB-371).
- Projects kept on the Pacenote server: a deleted or moved call that was still waiting leaves nothing behind and is never uploaded later, an edit to an old call opened from the server goes up as a new version (or shows as not synced and stays on this Mac), and a call's files leave this Mac only after its final quality file (the AI judge's result included) is confirmed on the server too, or after 4 days when the judge never finishes.
- **Mac diagnostics: what loads the computer, in a call and outside it.** The performance log (`logs/perf.jsonl`) used to run only during a call. Now it also covers the 5 minutes after End call (the notes and the analysis) and, the rest of the time, every minute in which Pacenote uses 15% of a core or more. Each line also says how busy the whole Mac is and how much of that is not Pacenote (no other program is named), the GPU's load, the app's main thread alone, and per part of Pacenote the disk traffic, the wakeups and the energy. Every call leaves one line in `logs/perf-calls.jsonl` with its averages and peaks, what was on and how the speech model kept up; it stays long after the 5 s lines have rotated away. Numbers and fixed words only, as before: no titles, names or paths. An AI command line tool Pacenote starts (Claude Code and what it runs) is counted as Pacenote's own load, as the part `helpers`. A call the app was quit in still leaves its line. `tools/perf_report.py` turns an export into one report. Windows follows with its performance log.

## 0.36.1 (2026-12-24)

- **Mac: the window no longer freezes every 10 minutes with project memory on.** The app read every page of each project's Notion copy on the main thread at each 10 minute check, at launch and before each memory update: 0.4 to 2.9 s without a reaction to clicks. The read is in the background now.
- **Mac: the list of languages of a call is readable in Daybook.** Opened from the coloured head of a call, the names were white on a light ground; the lists for another project and another series had the same fault.
- **Mac: Open the Meeting Sheet opens the sheet.** On the card of a running call the button opened Get ready again, also after the preparation was done; now it shows the ready sheet, first the one beside this call's transcript (so a call started without a plan never opens another call's sheet), and Prepare again stays in the menu bar.
- **Mac and Windows: load mode Automatic, Full or Light, and "Transcript is N s behind".** Settings > Components > Load mode on the Mac (Settings > Load mode on Windows). Light skips the search by meaning over the call's lines during the call and transcribes longer phrases, and on Windows it names the voices after the call (on the Mac the voices stay live in every mode); on the Mac, Light chosen by hand also uses the lighter speech model. Automatic turns Light on at the start of a call when the computer transcribes slower than the bar, on battery under 20%, when it runs hot (Mac) or is short of memory, and the tips window says so once. When the transcript falls more than 10 s behind, the tips window and the Mac menu bar panel say by how much (PB-354).
- **Fixed on the Mac: Delete everywhere removes all of a call's files from the Pacenote server.** In a project kept on the server, deleting a call left its brief and the archive of its service files (every saved version) on the server. The server step now lists the project's files and deletes every version of this call's, holds the project's uploads meanwhile, and fails with Retry, never "deleted", when the list cannot be read in full or a file stays; Retry finishes after the call itself is gone and its files are in the Trash. Another call of the same day, a preparation and the project's own files stay. A project kept on this Mac sends the same single request as before (PB-361).
- **Mac: "Use this for all my projects" asks once, in one window, and moves everything in the background.** It used to open a "Check before moving" window for each listed project at every start, with no reason, no count and no way to stop. Now one window lists all projects of the list, all ticked, with the total size and count from the dry runs, what your rules leave out and a note per project where it matters (for example a folder synced by Google Drive). One button moves all ticked projects one after another in the background, with no question per project; progress and failures are in Settings > Storage, and a move stopped by a quit offers Continue there. Not now or closing the window ends the asking: nothing opens again at a start, and "Use this for all my projects" in Settings > Storage opens the window again. The question before files are removed from this Mac is asked once for all moved projects. A list saved by an older version is asked about once the same way (PB-372).
- **Mac (Daybook): you choose the colour of a project.** Settings > Projects > a project (and a workspace) has a Colour row: blue, green, terracotta, plum, mustard, brown, or Automatic. The call card, the day and week, Calls, series, tasks and statistics show every call of the project in it, past and coming, at once. One project now has one colour even when a call holds its slug instead of its name; an old colour file is folded once, and the two extra shades (second blue, second green) are no longer given. When you give a project the automatic colour of another one, that other one moves to a free colour, if there is one; a workspace and a project with the same name keep their own colours; in Dark the colours to choose have a light edge (PB-373).
- **Fixed on Mac: the notes of a call are written after a quit.** When Pacenote quit during a call, or quit or crashed after End call and before the call's notes were written, nothing wrote them later. Now the end of the call leaves a mark, and the next start writes the owed notes once the transcript is complete, one call at a time, never during a live call, with the project's AI permission and After the call way at that time; a failure is tried again at the next start, at most 3 times, and then the call page says so with Make meeting notes. Continued calls and calls that lost their recorder are covered too, and a call kept on the Pacenote server alone stays on the Mac until its notes are written and uploaded. Calls that ended before this version are not touched. A call never has two notes runs at once, also across a restart: the next start, Make meeting notes and Rewrite notes wait for a run that is still writing instead of paying for a second one, and a call that stayed empty gets no notes (PB-377).
- **Daybook: a wide tips window has two panes (preview).** From 768 px the tips (the current one, the earlier ones, what they need) stay on the left and Speech, Brief, Transcript and Tasks are tabs on the right; the head, the question field and Help stay one row. The divider moves by mouse and arrow keys, a double click resets it, one button hides the right side, and the place, the last tab and the hidden side are remembered. A narrower window keeps the tabs as before.
- **Fixed: speakers are named during the call again.** On the Mac voices are always named live, as in 0.35.1. On Windows a call that started slow (for example while the computer was busy with other work) used to keep the voices off for the whole call. Now the speed is checked over the last minute of speech (without the first decodes after the model loads), voices wait only after a slow stretch that holds, and they come back after a calm minute: the lines held meanwhile get their speakers in order, a little at a time, without slowing transcription (at most 4 switches per call). A call on a busy computer no longer saves its speed for the next call or the model choice. While voices wait, the Speakers bar says why, Who said this offers the invited people at once, and a name you gave a line by hand stays (Mac and Windows, PB-378).
- **Mac and Windows: every language everywhere a content language is chosen.** Brief language is always shown in the preparation, with a search over every language, the call's languages on top, then your recent ones; the default is the call's first language and a pick by hand is kept with the call, also when the preparation is opened again or runs again. The project wizard offers every language for the project and the client, and a new project starts with the first language of Settings > Transcription, not the interface language. The tips window's "Tips in" is there for every call: the call's languages as buttons and More for the whole list with a search, and a language you pick there stays when the call language changes. The organization card has the same list. Tips, the brief, its update before the call, a rehearsal and call analysis keep a language such as Polish or German instead of switching to English or Ukrainian, Search calls answers in the language of the calls it found, and calls in Cantonese or Hawaiian are read with their language; fixed labels that exist only in English and Ukrainian show in English (PB-381).
- **Mac, Daybook: menus in Daybook's own look.** The three dots, the filters and the chips open under their button with Daybook's colours, rows of at least 32 px, a tick for the chosen value, submenus and a scroll for long lists, instead of the system menu; Esc, a click outside, Up, Down, Home, End, Return and Space work, and the focus goes back to the button. The call page's three dots are grouped (notes, ask and series, open or copy, this call, then Delete call and Delete from server in red) and no longer offer Connect HubSpot when no CRM is connected. The same menus are now in the speakers of a call, the tasks, the preparation, the Meeting Sheet, the menu bar panel and the buttons of Settings; they work with VoiceOver and Tab, inside a popover too, and close when another window takes the keyboard. Right-click menus, the plain lists in the forms of Settings and the other styles are unchanged (PB-379).
- **Mac, Daybook in Dark: one blue.** The main button and the selected call used two slightly different blues; now it is one, as in Light. Links and thin marks keep their lighter shade.
- **Mac: a project memory update never outlives the app.** An update left running by an earlier run of the app is ended at launch and before the next update, updates end when the app quits or installs an update, a call, the time limit or a gone app stop even one long database step, and relabeling no longer scans the whole store per piece (PB-382). A very large store written before the file limits is shortened first, and relabeling goes on after the last finished file instead of starting again, so every update moves forward.
- **Windows diagnostics: this PC's hardware and a performance log during calls.** The support bundle's versions.txt now names the PC (model, processor, memory, cores, Battery Saver), during a call logs\perf.jsonl gets a line every 5 seconds in the Mac's shape (CPU and memory per part of Pacenote, load, power source, memory load; numbers and fixed part names only), and the call's CPU time is one line in logs\app.log at the end.

## 0.36.0 (2026-12-24)

- **Windows: the tips engine no longer overwrites the AI usage ledger.** The monthly spend counter now has its own file, `state/spend.json` (as on the Mac), and `state/spend-ledger.jsonl` is only appended to. A counter an older build wrote into the ledger is carried over once for the current month. The spend guard also never replaces a file it cannot read: it keeps the count in memory instead (PB-360).
- **Mac and Windows: the AI spend ledger is read in small steps and rotates by month.** The menu bar poll used to parse the whole `state/spend-ledger.jsonl` (about 10 MB for a long-time user) every few seconds to check the monthly limits; now only the new lines are read after the first pass. On the first check of a new month the file is renamed to `spend-ledger-YYYY-MM.jsonl` and a new one starts; nothing is moved, deleted or rewritten. Settings > Usage still shows past months, the month totals and limits are the same as before, and the engine's own limit checks follow the same files (PB-341).
- **Diagnostics: the speech model's work per minute of a call.** The recorder log now gets a `perf 1m:` line once a minute during a call: decode seconds, decodes, retries by kind (temperature, language, script), language detector passes, mean phrase length and how busy the model was in percent. Numbers only, no text; it adds no extra pass over the audio (Mac and Windows; on Windows temperature retries show as n/a for now) (PB-344).
- **Less background work during a call.** The recorder now checks the list of microphones every 30 s and right after a microphone stops or changes, instead of every 4 s, and the tips engine reads the call's status when it changes or once a second, instead of about 7 times a second. Tips come as fast as before. A newly plugged microphone can take up to 30 s to appear in the tips window's Mic menu (Mac and Windows).
- **Windows: a lighter recorder during a call.** The recorder now runs at a lower priority so the call app and the browser stay smooth, the speech model uses 3 or 4 threads (never more than before; 3 on PCs with fewer than 6 physical cores), and the window no longer redraws its clock every second while it is hidden or minimized (PB-356).
- **A computer without headroom names the voices after the call.** When the speech model is measured at more than 0.3 s of work per second of speech, no voice print is computed during the call, so transcription keeps the processor; after End call, once the end of the call is transcribed, the other side's lines get their speakers (the voice prints take at most 25 s after End call) before the notes, and a voice your library knows is still named by itself. A computer with headroom names voices during the call as before (PB-355).
- **Mac: the system audio warning no longer fires on the first partial window.** The audio helper warned "system audio at N% of real time" whenever a 10 s window held less than 130000 frames, which also hit the first window after a pause or a tap rebuild (all six warnings of a research run were such windows). It now warns only when the previous window also had frames and no tap build fell in the window, with the text "WARNING system audio at N% of real time for 10 s (frames, callbacks, expected rate, peak): part of the call audio is lost"; the first window is an info line "system audio started (N s in this window)", and every tap build logs its cause (PB-357).
- **A plain notice when speech to text is slow on your computer.** When the speech model is slower than our limit, Settings > Components > Speech model and the start banner before a call say so, with one button for the light model and one that keeps the accurate one; the answer is remembered. Settings no longer says the model "keeps up" when Automatic fell back to a faster one. Windows says the same in its speed test step, without a button because it has one live model (PB-343).
- **Mac: a Mac that transcribes slower than speech uses a faster speech model.** When Large v3 Turbo is measured slower than speech (real-time factor over 1.0) and no faster model passed the accuracy check, calls use the fastest verified model (today Small) instead of letting the transcript fall minutes behind; `setup.log` names the model and why, and Settings > Components can still choose another (PB-342).
- **Mac: the speech models now have measured accuracy.** A Mac measured each model on our reference calls (word error rate, Ukrainian, English and mixed): Large v3 Turbo 12.0, 4.1 and 0.6 %, Large v3 Turbo q4 12.0, 4.1 and 0.0 %, Small 20.9, 5.2 and 3.9 %. Large v3 Turbo q4 passes the accuracy check, is listed in Settings > Components and is kept by itself only on a Mac where it is measured faster than Large v3 Turbo and Large v3 Turbo is too slow; otherwise Large v3 Turbo stays. A q4 not measured yet is measured first (by the speech check, or by the first call on it if it was already downloaded), and the next pick follows that measure; a Mac slower than speech keeps using its measured Small until then. Small does not pass and is still only the model for a Mac slower than speech. Large v3 Turbo q8 is gone from the list (it does not exist on Hugging Face). After the update the speech check runs once more on each Mac, because the models that may be picked changed (PB-342).
- **Fixed on Windows: your plan is right after you sign in again.** When a sign-in ended by itself and you signed in again, Pacenote could say "Your plan is being checked" and work as Solo for up to 6 hours. It now reads your plan again at once.
- **Fixed on Windows: Compare plans, a closed feature and the choice of what to record open over the window.** They used to appear at the very bottom of the page, so the button looked dead. Every feature in Compare plans now has its Ukrainian name.
- **Windows: a change made on your phone stays.** When you ticked or edited a task, a decision or a risk of a call on the phone, a later sync of the same call from Windows could put the old value back on the server. Now the newer change stays. Windows does not show changes made on the phone yet.
- **More room for the speech model while the transcript is behind.** When the transcript falls behind, matching the call's lines to the fact book and cards by meaning now waits too (before, only live translation did), and the log says when it waits and when it resumes. On the Mac a project index pass also no longer runs at the raised priority that a call, a preparation or a Meeting Sheet build gives the Local AI engine.
- Fewer short freezes of the app with the tips window open after a call: the menu bar panel is no longer laid out while closed, the calendar is read off the main thread, the meeting-end check runs only during a call, an open Meeting Sheet no longer re-reads its file every 5 seconds, and the freeze log names the screen that is really on show.
- **Project memory: large data files no longer slow it down for days.** A table or data export (.csv, .tsv, .json, .jsonl, .xlsx, .log, .txt) is kept up to 200 000 characters and any other file up to 2 000 000: the header and first rows stay searchable and the file stays known, the rest is never read. Transcripts, notes, decisions and tasks are never cut. A store built before this heals by itself in small steps inside the pass budget, keeps every passage a fact quotes, and is then compacted once while no call is on, so the file on disk gets smaller; `logs/evidence.log` shows the counts and sizes, no file names (PB-359).

## 0.35.1 (2026-12-24)

- **Diagnostics: the Mac's hardware and a performance log during calls.** The export's versions.txt now names the Mac (model, chip, memory, cores, Low Power Mode). During a call logs/perf.jsonl gets a line every 5 seconds with CPU and memory per part of Pacenote, the load, power source, thermal state and memory pressure (numbers and fixed part names only, never a process name or a path), End call writes the call's average energy to app.log, and an unresponsive stretch over 30 seconds logs the top frames of the main thread once. Windows follows in a later card (PB-344).
- **Calls no longer slow down while project files are indexed.** The recorder used to index new and changed project files in the middle of a call, next to the speech model; now it never does (Mac and Windows). HELP NOW still finds the files indexed before the call, and the files changed before or during the call are indexed after End call (on the Mac once it is on power) (PB-339).
- **Project memory: a pass has a time and CPU budget, stops for a call and no longer locks the store.** A pass on a large project could run for days while other project memory commands failed with "database is locked". A pass now ends cleanly after 30 minutes or 15 CPU minutes (the model server included) once it did some work, and the next pass goes on from there; it stops within a few seconds in every phase when a call, a preparation or a Meeting Sheet build starts and keeps what it finished. Embedding runs outside the store's write, opening a current store no longer writes, the write-ahead log is checkpointed between steps, and on the Mac `logs/evidence.log` shows the start, one progress line a minute and the end with its reason (PB-347).

## 0.35.0 (2026-12-24)

- **Mac: a rare crash while a window was drawn is fixed.** The interface words were read by two parts of the app at the same moment, before they were fully loaded, and Pacenote could close by itself. It could happen in every style.
- **Windows: the team's calls by people and days, with comments.** In the Team tab people are buttons (one, several or everyone), and the calls show as a list, a day with a column for each person, a week or a month. Where your organization has it turned on, a lead comments on a colleague's call, on a moment, a task, a decision or a risk, with replies; Who can open it gives other people Open, Comment or Edit; and Shared with me lists the calls opened to you, also when you lead nobody. The person who held the call sees the comments on their own call page. Tested on recorded-shape answers, not on a real server.
- **Windows: a colleague's call reads like your own.** A team lead saw the notes as raw text (`###`, `[14:05:16]`) across the whole window. Now the notes have headings and lists in a column that is easy to read, the time stands after each line, the tab with the participants is called People, and "auto" no longer shows as a kind of call, there and on the Mac.
- **Mac: Settings in the Daybook look.** Settings has a plain menu of groups on the left and one page on the right. What a setting does is behind the "?" next to its name; texts about money, privacy and consent stay on the page. Pacenote is ready lists only what needs a fix. No setting moved or changed its default, and search finds them as before. The other looks stay the same.
- **Mac: New project in the Daybook look picks from every language.** The project takes up to five languages and the client one, from the same list as a call. The buttons of the window have one height, one of them filled.
- **Mac: the first launch in the Daybook look.** The steps stand on quiet plates, and the small print is behind the "?" of the title.
- **Mac: the language of a call is seen and chosen before it starts.** In Daybook a button next to Start call names the call's languages, on the day and in the preparation; the menu bar shows them under the next call in every style, and the preparation of the other styles has Call language. The whole list with a search is one click away: up to five languages, the first is the main one and Make main changes it. The hint says where the choice came from. Output language in the preparation is now called Brief language.
- **Mac: a call with no language chosen anywhere starts in Ukrainian and English.** It used to start in Ukrainian only. Languages set in Settings > Transcription, on a series or during a call stay as they are.
- **Windows: the call language next to Start call.** A button beside Start call shows the languages of the call and opens the whole list the speech model knows, with a search, up to five at once and the main one first. The choice is kept for the project (a switch in the tips window too); until you choose, a call starts with the project's languages, else Ukrainian and English, not the language of the window. The same list is in Transcribe a recording, New project and Settings > Projects (the project's and the client's languages).
- **Daybook: the tips window shows one thing at a time (preview).** A slim coloured head with the time, language, microphone, pause, proactive tips and End call, then tabs: Tips, Speech, Brief, Transcript, Tasks (Questions and Deal when the call has them). One big tip with the earlier ones folded, the question field and Help at the bottom. Everything the window could do is still there; no other style changes.
- **The call language is always in sight, with the whole list.** During a call the language button in the tips window never hides. Its menu now has every language with a search; tick up to five at once, choose the main one, or switch with Only this. For the first 16 seconds of a call a line says "This call is in English" with Change and close, also on the compact card. Mac and Windows.
- **Daybook: the calls of your team by day, week and month (preview).** For a team lead, Calls has a switch Mine and Team. Team shows a column for each person on the day, cards on the week and the number of calls with the people on the month; one or several people can be chosen. A colleague's call opens in the look of your own calls, with the notes in the same blocks.
- **Daybook: comments on a colleague's call and who can open it (preview, waits for the server).** Write to the author or only for yourself, about the call or one of its items, and see who will read it before you send. Who can open it gives a person or the team the right to open, comment or edit, and an editor can change the next steps, decisions and risks. Nothing of this shows until the organization's server has it.
- **Daybook: comments on your own call (preview, waits for the server).** What your lead wrote stands on the call's page, under the decision, task or risk it is about or below the lists, and you can answer there. Who can open it is on the head of the call. Without call sharing in your organization the page stays as it was.
- **Daybook: Team follows the organization of the side menu (preview).** The choice that filters your calls now also says whose team you see; All organizations shows the people of all your teams together.
- **Daybook: first launch and switches (preview).** The buttons of the permissions step show their whole text, also in Ukrainian, and switches have clean round ends.
- **Mac: Daybook, a new look with a Day screen (preview).** Settings > General > Appearance has a fifth style. In it Home is your day: a menu on the left, the week and the day as a time line in the colours of your projects, and one open call on the right with its next step. Two calls at the same time stand side by side and Pacenote asks which one you join. Calls is a plain list by day, with the details in the hint. With more than one organization the menu starts with the choice of organization for Calls (the day always shows every call); Console and, for Pacenote staff, Platform stand at the bottom next to Settings, and a low window folds them into More. Preparing a call happens in the same window: Quick on the call's page next to the day, Expert on the whole window with Meeting, Sources and Sections, the next part and Prepare at the end of each, and the people of both sides in two columns with an arrow, a cross and a drag. The other screens take Daybook's colours and keep their layout for now. Every other style looks as before, and nobody is moved to Daybook.
- **Mac: the page of a past call in Daybook (preview).** The notes stand next to the conversation: next steps, what was decided, what is still open and the risks with their times on the left, the transcript with a search field on the right, and the recording's player under both when the call was recorded. A click on a time or on a line shows the words and plays from there; everything else the page could do is in "...". The other styles keep their page.
- **Mac: Tasks in the Daybook look.** Tasks stand under Overdue, Today, This week, Later and No date, with the call, the owner and the day quietly on the right. All filters are in one menu; Refresh and Connect Notion are under the three dots.
- **Mac: Statistics in the Daybook look.** Three numbers, the minutes by day in the colours of your projects and the calls of the chosen time; what a number is compared with is in its hint.
- **Mac: a series in the Daybook look.** The next call on top, then what is left open, what changed since last time and the past calls.
- **Fixed on the Mac: Google Meet record on the call page names the voices again.** For a call kept in its own folder, "..." > Google Meet record saved the participants but named no voice and suggested no names, because it looked for the transcript in the wrong folder. The reading after End call was not affected.
- **Windows: another meeting's Google Meet record no longer names the voices of a call.** As on the Mac, the meeting code is kept with the call and looked up in the Google calendar for older calls; without a code a Meet record is taken only when it is the only one at the call's time. Otherwise the call page shows up to 6 meetings with their time and participants and asks which one it was (or None of these), and the reading after End call writes nothing.
- **Mac: another meeting's Google Meet record no longer names the voices of a call.** Pacenote now keeps the meeting code with the call and looks it up in the calendar for older calls. Without a code it takes a Meet record only when it is the only one at the call's time; otherwise the call page shows the meetings with their time and participants and asks which one it was.
- **Windows: you stay signed in to Pacenote.** When several parts of the app used your account at the same time (Settings, call sync, the calendars, the move to the server), the app could sign you out by itself some minutes later. Your sign-in is now renewed in one place, a long upload gets its next access while it runs, and an answer that comes late never signs you out of a newer sign-in or back in after you signed out.
- **Windows: Settings follows a sign-in at once.** After you signed in to Pacenote, Settings > Notion still said "sign in first" until you opened Settings again. Notion, the Company playbook, the Team and Phone calendars, Who viewed my calls, a project's organization part, the organization line under Privacy and the Team tab now update when you sign in or out.
- **Mac: usage statistics after a 429 and at every account switch.** When the server asks to wait (429, Retry-After), the app now keeps the events in its queue and sends them after that time, also after a restart, without loss or repeats. Signing in sends nothing and signing out makes one try for the leaving account (never two requests each): the other events go with the next batch, and one account's events never go with another account's sign-in. The app log says how many events wait (PB-338).
- **Mac: a file that cannot go to the server no longer keeps the upload repeating every 5 minutes.** For a project kept on the server, a file that must stay on this Mac (a voice print, a lock, a link, a file that is gone, a file of a local project) is no longer counted as waiting; a file that keeps failing is tried again after 5 minutes, then less often, at least once an hour, and Home shows it as not synced with the reason. The files stay on this Mac, and the upload log names the project and, for each file, its kind, its call and a reason code, never a file name (PB-332).
- **Mac: your own calls of an organization project stay in your list after they are on the server.** Once every file of a call was confirmed and wiped on this Mac, the call dropped out of Recent calls and All past calls under the organization filter, and the organization project was missing from the project filter. The call now stays listed under its organization and project, opens from the server copy, and calls already hidden this way come back without a new upload; another account's calls are still not listed. The app log counts how many calls it lists from the server copy (PB-328).
- **Mac: an organization project keeps its storage mode after a change of accounts.** The mode this Mac agreed with the server and the switches waiting for you are now kept per account (the old ones go to the account signed in), so a second account's default no longer asks to move a project at every sign-in. A mode the organization sets holds for every member; files on this Mac still move only after your choice. A switch that waits for you, or a move that stopped (with its step and code, never retried by itself), shows in Settings > Storage under Waiting for you with one button (PB-331).
- **Mac: a team lead can add tasks and comments to a member's call.** On a colleague's call page the tasks block has Add task (text, owner, date) and Comment under each task; the rest stays read only and the header says so. The member sees the lead's tasks on their own call page with "Added by" and the lead's name, edits, ticks or declines them (a declined item is folded away, never deleted, and can be brought back). The member's notes, transcript and own tasks never change. Without a connection the lead's text is kept and sent again with the same id. The organization's owner can turn it off in Settings > Team (on by default).
- **Mac: the lead's page of a team call shows the notes as blocks, not raw Markdown.** A colleague's call now has the blocks of your own call page (decisions with who made them, next steps with the owner and the date, risks, open questions, questions during the call, in short, topics), read only; the rest of the notes is in What was discussed, older notes show as formatted text. One Analysis tab holds the call's numbers and its analysis, the header says whose call it is and lists the participants by side, and the length is one rounded number everywhere (PB-329).
- **Mac: less periodic work on the app's main thread around the tips window.** The app's status poll (every 2 s, every 10 s on battery) now passes on only what changed, so Home, Up next and Transcribe are no longer redrawn on every poll when nothing changed. The meeting-end check now reads the call's state and asks macOS who holds the microphone in the background, and with no call it reads nothing. A finished call's tips window refreshes every 2 s only while something still arrives, every 10 s after two quiet minutes, and stops once quiet 21 minutes after the end (after the last Google Meet names); clicking the window or the end of the transcript's tail refreshes it again. The after-call summary is sent to the window only when it changed, and more of the app's periodic work is timed, so a slow step is named in the log (PB-333).
- **Mac: a call stopped before anything was recorded leaves no trace on the server.** End call during the speech model load no longer registers the call in the project workspace or sends it to the server; you see one line, "Nothing was recorded", and the files stay on your Mac. A call with audio but no recognized speech stays as it was (PB-335).
- **Live translation: a missing local model is asked about once per call, a failed route logs its cause, and you get one quiet note when nothing translates.** A project that allows only the model on this Mac never reaches an API for translation; the status line says "Live translation is unavailable" until a line is translated again (PB-337).
- **Switching where a project is kept waits during a call, on low battery and on a metered network.** The worker's switch between storage modes (server, server plus copy, this computer only) now starts no new download and removes no new local file while a pause holds, waits between files and goes on by itself; nothing is flipped or deleted on the server because of a pause (PB-279).
- **Call analysis says why it did not run, and can be run by hand.** On the Mac the Analysis tab names the limit a call missed with the measured value ("Too few of your own lines for an automatic analysis: 7 of 10", or the call's minutes against 3) and offers Analyze anyway for the own-lines limit. On the Mac and Windows a run by hand is stopped only by the 3 minutes, own lines are counted by the microphone label in either language and not those you moved to another speaker (PB-336).
- **Mac: a storage engine that cannot start is restarted 3 times at most, then you see one notice.** If the engine that moves and uploads project files kept ending right after its start (for example a missing Python package), every later action started it again without end. Now it is restarted at most 3 times and Pacenote says once that the files wait, with Try again; the build check now also reads every engine module's imports against the packages the app installs (PB-348).
- **Call folders: a file whose name is already taken in the call folder now moves too, with a `.conflict-2` suffix, instead of staying in `live/` and being retried at every start.** Nothing is overwritten or deleted; a pass that moved nothing is logged once a day, not at every launch (PB-349).
- **Local AI log: no more BrokenPipe tracebacks.** When a request to the built-in embedding engine times out and the app leaves, the engine no longer prints a traceback and no longer runs the model for a request whose client is already gone; it writes one summary line (`client_gone`) when it quits. Project memory's progress line also survives a closed channel, and the pass goes on (PB-350).
- **Windows: moving a project to the Pacenote server waits during a call, on low battery and on a metered network.** The core now tells the storage worker the same three conditions as the Mac (a call, battery under 20% where 20% and an unknown level run, a metered network); the window shows the pause and the move goes on by itself (PB-279).
- **Windows: the Tracker, adding commitments to Notion or HubSpot tasks, and On me in the call window.** The Tracker in the window's top bar lists your tasks, decisions and risks of every project with the Mac's filters and groups, your colleagues' items of organization projects too, and New task. Settings choose the Notion person, conditions, tick, due date and project values, and the HubSpot queue, type, priority and due days. Add to Tracker and Add to HubSpot tasks work on your commitments in On you, and the automatic add after a call (off until you turn it on, as on the Mac) comes with Undo. The tips window's On me shows your open tasks and earlier commitments during a call, and Hide here hides a commitment on this PC. Tested on recorded-shape Notion and HubSpot answers, not on a real workspace.
- **Windows: project memory takes your choices, hidden and deleted calls.** The Prepare card shows the related evidence from project memory before you prepare, and you can leave it out or untick single items (the next sheet with the same title remembers that). Remove from this list on Home hides a call from Home and from project memory, with Show again in Settings > Project memory. Documents a sheet can no longer open and Notion pages the local copy lost are left out, a deleted call is forgotten, and a change the memory could not take at once goes again by itself. Ask about your calls now finds passages in the project index first; the index is updated after each call's notes, with Reindex now in Settings > Project memory.
- **Windows: your Notion and HubSpot tasks in On you.** Turn them on under Notion and HubSpot in Settings (for Notion, choose the tasks database; Pacenote takes the Mac's defaults from it). Home's On you then shows the open tasks next to your commitments with an N or HS badge; a tick writes Done or Completed with Undo for 8 seconds, Remove moves a Notion page to the trash or deletes a HubSpot task after the 8 seconds, and a commitment linked to a task follows Notion or HubSpot both ways. Tested on recorded-shape Notion and HubSpot answers, not on a real workspace.
- **Windows: the rest of an organization project.** Move... takes a project with its calls to another organization (a refused move or one without network changes nothing, and a second run finishes an interrupted one); an empty shared card offers Copy from this PC; the card and the Meeting Sheet say when someone else changed the card since your last prep; a linked project has Current state, Sources, File index (search by words) and History with Restore, and the call page offers to update the state after a call with decisions or risks. Settings > Company playbook keeps each team organization's playbook on this PC (hourly, never during a call, removed at sign-out) for HELP NOW, typed questions and tips (G4).
- **Windows: call analysis after every call, Sales, delete and the lead's view.** Analyze each call after it ends runs the analysis once after the notes (on when your organization has set a standard, off in a personal space, until you change it; a call that has a run is not analyzed again). Sales scores a call by its sales method. Delete analysis removes every run of a call from this PC, never while one is under way. A team lead sees a call's standard and score in the Team tab, a colleague's Analysis on a click, and Average score by person in the overview, at the level the organization chose; a private call never shows its analysis (C13).
- **Windows: tip cards counted, a fresh settings snapshot after an AI change, and the weekly usage count.** As on the Mac, Help improve Pacenote counts each tip card the tips window shows by its type (never its text), takes the settings snapshot again after an AI change or an install, and sends the weekly count of the local usage log; Show what is sent shows it. A two-step code after Continue with Google now counts as a Google sign-in.
- **Mac: the upload of a call waits during a call, on low battery and on a metered network.** For a project kept on the server, no new file or call archive starts during a call, on battery under 20% (20% and an unknown level run) or on a metered network; what is confirmed stays, the rest stays pending and is sent by the next pass when the pause ends. The app tells the worker all three conditions for as long as it runs, so the move between storage modes pauses for them too (PB-279).
- **Windows: Continue with Google for the Pacenote account (preview).** Settings > Pacenote account signs in with Google as on the Mac: the browser opens Google, Pacenote gets only your email, name and picture, apart from the Google accounts of the calendar; an email that already has a password account asks for that password once to connect Google to it.
- **Windows: Compare plans and the closed-feature panel.** Settings > Pacenote account and a closed feature open Compare plans as on the Mac (planned prices, trial, what each plan includes, switch with a confirm step, start a team from the personal space). Start call, Prepare, Transcribe, search, Ask, call series, ticking a Notion task, follow-up, Google Drive upload, recording and rehearsal now respect the plan: a closed one says why and what to do, and nothing starts.
- **Windows: an organization's usage policy and the daily settings snapshot.** When an organization's admins share usage, Settings > Privacy names it under Help improve Pacenote and usage for work there goes whatever the switch says, as on the Mac; the policy comes only from the plan the server signed. Once a day a settings snapshot (types and counts only) and the sign-in events (never the email) are counted like the rest.
- **Windows: the Google Meet record names the voices after a call.** Allow Meet record under a Google account in Settings > Google. After a call started from a calendar event with a Meet link, Pacenote reads the meeting's participants and, when transcription was on in Meet, Meet's transcript 1.5 to 20 minutes after the end, saves them in a `.meet.md` file next to the call and names the unnamed voices the way the Mac does (never your own name; the voice library does not learn from them). The call page's Google Meet record reads it on a click. Built and tested on recorded-shape Meet answers, not yet on a real meeting.
- **Windows: transcribe a link (preview).** Transcribe a recording on Home takes a YouTube, Google Drive, Dropbox or direct link once you install the optional Link downloader there (yt-dlp, 24 MB, checked before every use). The link's title and date fill the call's, the download is deleted afterwards, and Stop now ends the transcription at once (W15, parity A17).
- **A tip that updates an earlier one keeps its place.** The new tip now takes the old card's place instead of appearing as a new card at the bottom, and "The search found otherwise" waits while the answer it disputes is still on screen (PB-316).
- **A thread's search no longer fails when the local model is not running.** If the preparation way is a model on your computer (Ollama) and it cannot be reached, the search tries the next way switched on in Settings > AI, and the search's record keeps which way it switched to (the tips window does not show it yet). When only the local model is switched on, it never goes to an API.
- **Windows: the Correct context button in the tips window.** The strip under the header shows it during a call, as on the Mac: it puts `/context` in the question field and Enter sends the correction (PB-312).
- **Windows: the call analysis summary no longer stops mid sentence.** A summary over 200 characters now ends at the last full sentence that fits (an abbreviation like e.g. or a decimal like 3.5 does not count as a sentence end), or at a word end with an ellipsis when no sentence fits. The analysis now asks the AI for a summary of whole sentences within 200 characters.
- **Fixed: one person twice in What matters.** The Participants line names a person once, in the fullest spelling, when the calendar writes the name another way ("M. Carter" and "M Carter", "Emily R." and "Emily Ross"); two people who only share a first name stay two.
- **Mac: a task or decision edited on your phone comes to the Mac.** When the server has the phone edit step on, the same pull that brings a tick now also brings a changed text (and owner or due day). The edited text shows in the Meeting Sheet and the call's items after one pull, and in the Tracker for a task not yet in Notion (a task, decision or risk already in Notion keeps its old text there and in the Tracker for now), and the Mac keeps the server's revision so its next upload is the same item with the new text. A change you make on the Mac with the current revision wins over an older phone edit; a Mac change made before it saw the phone's edit loses on the server and the Mac takes the newer text on its next pull. A task edited on the Mac keeps its identity, so a phone edit made in the meantime is not deleted. A decision or risk is written into the call's lists as a call-page edit, with who made each decision kept.
- **Mac: notes added on your phone come to the Mac.** A note you add on the phone after a call (when Pacenote's server has this step on) is read by the same pull as other changes and added once to the end of the call's notes as a section "From your phone, <time>"; the Mac then confirms it and owns it. In M1 it stays in the local notes file, in M2 and M3 the next upload of the notes carries it. Nothing is added twice (after a crash or with two Macs), the notes file is never created from a phone note, and a note for a call this Mac does not have waits on the server. Rewriting the notes keeps the phone notes. English and Ukrainian.
- **The quiet is counted from the last sound.** Pacenote counted a side's silence from the loudest moment of the last 15 seconds, so it started about 15 seconds late: a hang-up stopped the call about 45 seconds later (now about 33 seconds, measured on Windows), and "Can't hear the call" and "Not recording" came 15 seconds after their 45 and 60 seconds. They now count from the last sound, and sound that stops arriving altogether counts as quiet too. A muted microphone and a paused call still never count as quiet. Mac and Windows.
- **Mac: changes made elsewhere reach the Mac sooner.** Pacenote now reads the server for changes to your calls' tasks, decisions and risks in every organization you are in, your personal workspace included (before, only organizations with organization projects), every 2 minutes while the app is in front and every 10 minutes in the background, and also when the app comes to the front or the Tracker or a Meeting Sheet window opens. The Tracker has a **Refresh** button to read at once. A change made on another device shows on the Mac within one read, and the Mac's next upload no longer undoes it.
- **Windows: the Pacenote browser.** Prepare opens a page in Pacenote's own private window and Add this page to sources reads it (a LinkedIn profile with the detail pages you tick), contacts removed, as on the Mac.
- **Windows: What's new.** After an update, Home shows what the new version brought to Windows, once, and Settings > Help lists every version, as on the Mac.
- **Windows: Delete call takes the call out of HubSpot too.** A call logged to HubSpot can lose its call activity there and, if you tick it, the notes and tasks Pacenote made for it; anything changed in HubSpot since stays, as on the Mac.
- **Windows: move the data folder.** Settings > Data folder moves the settings, logs, speech engine and models to another folder at the next start, overwriting nothing, as on the Mac.
- **Windows: Delete call can take the Notion pages the call made.** Made from this call lists the decision and risk pages written to Notion from the call; they stay unless you tick the box, and then go to Notion's trash with the call, as on the Mac.
- **Windows: the follow-up email learns from your corrections.** What you ask Revise to change and the lines you edit by hand are kept on this PC; a correction made on two or more calls goes into every new draft, and the Follow-up tab says how many it used, as on the Mac.
- **Windows: HubSpot (preview).** Settings > HubSpot connects a portal with a Service key, kept in Windows Credential Manager. Prepare adds a "From HubSpot" page to the brief (the company, the open deal, the contacts, recent activity and open tasks), and the call page links the call (by the participants' emails or a contact you find) and has Update HubSpot: a note, the Call, the deal's next step and a follow-up task, written only after you look at the rows, with Undo within 24 hours.
- **Windows: local copy of Notion (preview).** Settings > Notion > Turn on the local copy keeps a read-only Markdown copy of the Notion pages Pacenote can see in your work folder's `_notion`, updated every 2 hours in the day and never during a call, as on the Mac.
- **Windows: Google links read into the brief (preview).** Settings > Google > Allow reading Google links lets Prepare read the Google Docs, Sheets and Slides links of a call (its context, sources and invitation) through your account and use their text as sources, kept on this PC.
- **Windows: export of a Meeting Sheet and Google Doc export (preview).** The sheet has an Export tab, as on the Mac: PDF (printed by the system's Edge, no print dialog), Google Doc, Word, Markdown or Copy as rich text, with sources as footnotes or a link next to each fact, and all blocks, a choice, or For a colleague without My focus and Red lines. A call's Export... can now make a Google Doc too. A Google Doc is made in your own Drive and opened for you; nothing is sent to anyone.
- **Windows: the call's recording in your Google Drive (preview).** Settings > Google Drive asks Google once, in the browser, for access to the files Pacenote makes only, then copies each recording (by itself after the call, or with Copy to Drive on the call's page) to My Drive > Pacenote > the project, with the transcript next to it if you want. A moved Pacenote folder keeps getting the calls; a deleted one is offered anew. The original stays on the PC.
- **Windows: where a project is kept (preview).** Settings > Projects moves a project to the Pacenote server with a copy on this PC and back, after a check of what moves; the project memory of your last 90 days follows, each call's memory goes to the server after the call, and Export builds a zip from the server.
- **Windows: organization projects (preview).** In Settings > Projects a project links to an organization project, sets its calls private by default, edits the shared project card and changes colleagues' decisions, tasks and risks where the server allows, as on the Mac; invites stay in Console.
- **Windows: calls on the phone (preview).** Settings > Google Calendar > Phone sends the ticked calendars' upcoming events and the Meeting Sheet of a prepared call to your account for the Pacenote phone web app, as on the Mac; off until you turn it on.
- **Windows: the team calendar (preview).** Choose in Settings > Google Calendar > Team which calendars your team lead sees (only the title, time, number of people and call link of each event); a lead's Home shows the team's recent calls and the Team calendar, as on the Mac.
- **Windows: the Team tab for a lead (preview).** A team lead or C-level sees the calls of their people by period and person, searches them, opens a colleague's call read only and sees an overview of numbers per person, as on the Mac; Settings shows who viewed your calls in the last 90 days. Nothing of the team's calls is kept on the PC.
- **Windows: project memory (preview).** Settings > Project memory keeps a memory of each project on the PC as the Mac does: it is updated after a call's notes, after files in the project folder change and hourly while the PC is idle and plugged in, never during a call, with Update now, Pause updates and Delete memory. A preparation's Meeting Sheet lists the related items from it, and live tips and the call's notes use it too. The background update sends nothing to an AI.
- **Windows installers (preview): one version, data kept on uninstall.** The Prod and Dev installers now take their version from the latest release in this changelog (the version the Mac ships) instead of a fixed 0.1.0, and the uninstaller names where the data stays (`%APPDATA%\LiveTips`, `Documents\Pacenote`, the Credential Manager key); docs describe the unsigned SmartScreen step (PB-290).
- **Windows: Rate tips on some calls.** Settings > Privacy has the Mac's switch: with Help improve Pacenote on, your AI scores a prepared call's tips a minute after its notes, one call at a time and never during a call; the scores stay on this PC.
- **Windows: the first screen checks this PC.** Before anything installs, the welcome step runs the system check quietly and offers Copy diagnostics when something is not right, as on the Mac.
- **Windows: the main window opens again.** Since the stall watch came in, the window could open empty: the page tried to replace a part of the app that is read-only. The page no longer touches it; the app times its own commands instead, so a slow window still names its last action.
- **Windows: a slow window leaves a trace.** When the window is busy for more than a quarter second, `logs\app.log` says how long, on which screen and after which action, as on the Mac, so a report can name the cause.
- **Windows: fix the speakers on the call page.** The Transcript tab names the speakers, merges two that are the same person, sets Team or Client and Remember this voice, and moves a line to the right person with Said by..., as on the Mac.
- **Windows: the offer to start tips knows your calendar.** When a Google Calendar call begins and another app (a browser with Google Meet too) uses the microphone, Home and a notification offer "Start tips for <the call>?", and Start tips starts it for that event.
- **Windows: Delete call also removes the call's Notion page.** A page Pacenote made goes to Notion's trash; on your own page only Pacenote's section goes and the page stays. A page Pacenote cannot confirm is left for you to open in Notion, and if Notion refuses, nothing is deleted.
- **Windows: Delete call also deletes the copy on the Pacenote server.** For a call that was sent to the server, Delete call... offers to remove that copy first; if the server refuses, nothing is deleted.
- **Windows: recording starts when the other side speaks.** Start call > Start recording has the Mac's When the other side speaks (the default) and Right away; while the call waits, Start now in the tips window, the call strip or the main window starts it.
- **Windows: End call ends the call at once.** What is still to transcribe is finished in the background and you can start the next call; the notes follow once it is done, and a quit meanwhile is finished at the next start. A call whose recorder stopped by itself ends too.
- **Windows: Start from Up next opens the meeting in the right place.** The event's Meet, Teams or Zoom link opens where this series opened before, with Wrong place to pick another; the call keeps the event, so one meeting is recorded once and the time advice counts to its end.
- **Windows: Settings > AI, every AI of the Mac (preview).** Choose the AI of the preparation, the call and after the call from the Claude API key, your Claude or ChatGPT account, an OpenAI or Gemini key or a local model through Ollama; paste the OpenAI and Gemini keys there (kept in Windows Credential Manager), sign in to the accounts from there, and set the automatic switch with its order. A dot shows the health of the AIs, with a line for a rejected key, no credit, a limit or a job with no AI, and the OpenAI and Gemini models come from the providers' own lists (W16, parity B2, B3, D4, F5, F6, F7, F9).
- **Windows: monthly limits per AI key and the call agent (preview).** Settings > Spending sets a monthly limit for the Claude, OpenAI and Gemini keys with an alert share; a notice comes at the share and at the limit, where Pacenote stops using that key until next month. Settings > Call agent installs the Claude Agent SDK (pinned, each package checked) so one agent per call can look through your project, on your Claude API key (W16, parity F8, the call agent).
- **Windows: an update that brings a new recorder helper no longer asks to install the speech engine again (preview).** When only the recorder's files changed (for example the call recording helper), Pacenote copies them in place when it opens, so Start call stays on and nothing is downloaded.
- **Windows: the call's page in Notion (preview).** Settings > Notion connects your workspace in the browser through the Pacenote server, as on the Mac, and makes a Pacenote page with a Meetings database (or uses the ones it made before); under Advanced you can paste an integration key and choose the Meetings database instead. After a call, once its notes are written, the call's page with the summary, decisions, action items and the transcript goes to that database, and Home shows Open in Notion or why it was not written. The access stays in Windows Credential Manager; only text goes to Notion.
- **Windows: Help improve Pacenote.** Settings > Privacy has the Mac's switch, on by default as there: event names and numbers (the app's start, the call's end with its tips, asks, ratings and AI use per role), never the words of a call; Show what is sent shows the batches waiting in Explorer.
- **Windows: two-factor sign-in in Settings and Windows Hello before the saved sign-in.** Settings > Pacenote account turns two-factor sign-in on with an authenticator app (the key to type, the first code, 10 recovery codes shown once with Download and Copy), replaces the phone, makes new recovery codes and turns it off with a current code or a recovery code, as on the Mac. Ask for Windows Hello when Pacenote opens your account keeps the saved sign-in closed after each start until face, fingerprint or PIN confirms it is you.
- **Windows: the tips window's buttons work, notices and questions come in the window, and settings like the Mac's (preview).** Rating a tip (with a reason), editing, hiding or pinning a card, Said, Shorter, the agenda and the On you list, naming a speaker, correcting the context, the Questions tab and opening a tip's source now work in the tips window, and your ratings and edits are kept on the PC so the tips learn from them as on the Mac. What Pacenote has to tell you comes as a notice in the window (no AI way, the engine stopped, the notes failed with Try again, a shortcut taken, a muted microphone), and End call or Quit during a call asks first. Settings has Tips (how often, the agreement check, hedges, speakers, hiding from screen sharing), Your names, the Call agent, Spending limits, Start at sign-in and the look (W15, parity B12, B13, B23, C7, D16, H2, H3, H9).
- **Windows: the call's copy on the Pacenote server.** With Sync to Pacenote server on for a project (Settings > Projects, off by default) and your account signed in, the call's notes, decisions, tasks, risks, Meeting Sheet and numbers go to the server after the call, never the audio, the transcript or the tips; the call page says whether it is synced, with Sync now and Don't sync this call (W15, parity C10).
- **Windows: the call page's agenda, edited.** The Summary shows the agenda with how many points were discussed; a click moves a point's state on and its lines can be changed, removed or added, as on the Mac (W15, parity E2).
- **Windows: Change project of a call.** The call page's Change project... moves the call with its notes, tips, recording and tasks to another project and takes it out of its series, as on the Mac (W15, parity D14).
- **Windows: the web console in the app.** Settings > Pacenote account > Console opens the console in its own window with a one-time link, signed in with this PC's session, as the Mac's Console tab (W15, parity G6).
- **Windows: the Local AI model.** Settings > Local AI installs bge-m3 (about 590 MB, checked file by file); it then runs on the PC when a call needs it, for the said check in the call's numbers and topic matching, and stops after 10 idle minutes (W15, parity B16, first part).
- **Windows: the styles of the Mac app.** Settings > General picks Broadsheet, Roadbook or Volya next to the mode, for the main window and the tips window at once (W15, parity H13).
- **Windows: call analysis on the call page (preview).** Analyse with... scores a call against a standard on your own AI and keeps the runs with the call, as on the Mac (W15, parity C13, own analysis).
- **Windows: search in Settings (preview).** A Search box on top of Settings (Ctrl+F) keeps only the cards with your words (W15, parity H3).
- **Windows: the compact tip card (preview).** Settings > Live tips during a call > Compact card opens the call as a small card under the camera; Expand or the end of the call opens the full window, as on the Mac (W15, parity B11).
- **Windows: call series by hand (preview).** The call page shows the call's series and picks earlier calls into it, takes one out or renames it; the brief reads the series, as on the Mac (W15, parity D13).
- **Windows: battery mode (preview).** On battery the window's checks run 5 times less often and stop while the window is hidden, as on the Mac (W15, parity H14a).
- **Windows: ask your calls in plain words (preview).** Ask next to Search the calls answers from the project's transcripts and notes with one quote and the moment, as the Mac's Call memory (W15, parity C6).
- **Windows: On you on Home (preview).** What you promised on recent calls and what others promised you, ticked done there, from the project's commitments register (W15, parity B14, E4).
- **Windows: Start call has the interview and transcript types and the audience (preview).** A regular meeting starts with the type, audience and role of its last call (W15, parity D1).
- **Windows: Decisions and Risks on the call page, edited row by row (preview).** The Summary shows the call's lists by the same rule as the Mac and lets you change, remove or add a line (W15, parity E2).
- **Windows: the PM dictionary and the suggested "heard as" variants (preview).** Settings > Dictionary keeps the words the transcript gets wrong and shows the spellings found in past calls, with Add and Dismiss, as on the Mac (W15, parity A8b, PB-255).
- **Windows: the tray menu says the call and the month's spend (preview).** Its first lines say whether a call is running (with its title) and this month's Claude spend against your limit, as the Mac's menu bar panel does (W15, parity B10).
- **Windows: the Dev label (preview).** The Dev line shows a small Dev label next to its name, as on the Mac (W15, parity E8).
- **Windows: Transcribe a recording (preview).** Home turns an audio or video file into a transcript like a call's, on this PC, with the same speech model and voices; it joins your calls (W15, parity A17).
- **Windows: a transcribed recording shows its title in the calls list.** It showed the file's name (W15).
- **Windows: Continue call (preview).** For 60 minutes after a call ends, Home and its call page offer Continue call: the same transcript goes on with live tips and the notes cover the whole call, as on the Mac (W15, parity A16).
- **Windows: Home says when a call will be recorded and transcribed only (preview).** With no Claude key and no Claude Code, Home says so before the call, with Connect AI, as on the Mac (W15, parity D17).
- **Windows: the first run shows the microphone's state live (preview).** The microphone step says whether Windows lets apps use the microphone and updates as you change it in privacy settings; the key step always has the key field, to replace a saved key (W15, parity H6).
- **Windows: the call type is kept per meeting (preview).** The type picked in the tips window starts the next call of the same meeting, and Reset lets Pacenote decide again, as on the Mac (W15, parity B26).
- **Windows: Insights (preview).** This week on Home opens Insights as on the Mac: a period with its comparison, four numbers, minutes by day (a day selects its calls), the calls of the period, how they went, the period in short and this month's Claude spend (W15, parity E3).
- **Windows: pacenote:// links (preview).** A call link opens that call's page, a start link opens Home with the title filled in (it never records by itself), an invitation link says to answer it on the Mac for now, and a damaged link opens nothing. Pacenote registers the links for your Windows user, no administrator rights (W15, parity D15).
- **Windows: Help and diagnostics (preview).** Settings > Help and diagnostics asks about Pacenote in plain words from the guide, runs a system check (Windows, speech engine, recorder, speech model, audio helper, microphone access with a fix button, the AI way, disk space), copies a short diagnostics text and saves a support bundle zip. Your user folder and anything like a key are cut, no transcript is in it and nothing is sent (W15, parity E8, F10, H11).
- **Windows: export, delete and rewrite on the call page (preview).** Export... makes a Word or Markdown document from the notes, with the sections you choose and the text editable first, saved where you say. Delete call... moves the call's files to the Recycle Bin and takes its tasks out of the tracker. When you rename the speakers after the notes were written, Rewrite notes writes them again with the new names. The follow-up email works without your own key through Claude Code and can be revised by an instruction such as "shorter" (W15, parity A14, C3, C5, C11).
- **Windows: the Meeting Sheet, projects and preparing during the call (preview).** Prepare in Start call now builds the Meeting Sheet as on the Mac: Quick (what you know and the sources, one per line) or Expert (meeting type and blocks, which sources can be read, whether they fit one pass, Research a site), with your Claude key or Claude Code signed in on the PC; a failure says what is missing. The sheet shows its blocks (correct, add or remove facts, order and hide blocks, settle facts the sources disagree on), the readiness with its actions, the brief (tick its checklist or correct the whole text) and earlier versions; a line says how old the brief is and how many files changed, and Refresh rebuilds it. Projects come to Windows: a picker and New project in Start call (a folder per project, the projects folder made by itself), Settings > Projects with Remove from the list (the folder stays), and Prepare with no project offers one. During a call, Prepare now / Prepare again rebuilds the sheet with what was said so far while recording and tips go on, and a meeting already recorded in another window is not recorded twice (W13, parity D2, D3, D5, D6, D12, B15, B21, B25).
- **Windows: the call strip stays clickable on top of the tips window (preview).** When the two overlap, the strip now keeps itself above the tips window instead of going under it after a click there; its place stays where you put it.
- **Windows: record the call, Sales mode, presentations and rehearsal (preview).** Record on Home (Sound, or Sound and screen) records the call next to its transcript: the computer's sound mixed with your microphone, and the screen or one window (the call's window found and preselected, the others in a picker with previews), in HEVC or H.264 through Windows' own capture and encoders, with pause, change of source and stop in the main window and the tips window. Settings > Call recording holds the default, the quality, the microphone and the consent text, said aloud or copied for the meeting chat. The call page plays the recording inside the window. Sales mode tracks a qualification method during the call and shows the Sales section on the call page (criteria you can correct, the next step, the deal's risks); Settings > Answer cards keeps ready answers. Meeting > Presentation reads a PowerPoint deck (`.pptx`, with the speaker notes), plans the talk's times and owners (Your talk), follows a running PowerPoint slide show, and Rehearse walks the slides with a clock, asks the hard questions and scores your answers. PDF and Keynote decks are not on Windows (W14, parity A18, A19, A20, A20a, B17, B18, B19, B20).
- **Windows: Google Calendar and Up next on Home (preview).** Settings > Google Calendar connects one or more Google accounts in your browser with read-only calendar access (the token stays in Windows Credential Manager, nothing goes to the Pacenote server), and you tick which calendars to read (the main one is on). Home shows Up next from 3 hours ago to 36 hours ahead with Now, "in N min", Start (the call takes the event's title) and Missed for 2 hours after a call that was never recorded; it refreshes every 5 minutes and says why it is empty (no account, calendar access not allowed, Sign in again, every calendar off). All-day, cancelled and declined events are left out, and one meeting in two accounts shows once.
- **Windows: a call no longer stops when another program reads its status (preview).** On Windows the recorder could end mid-call with "Access is denied" when a scanner or another app had the call's status file open at the moment it was updated; it now waits a moment and goes on.
- **Windows: the speech engine updates cleanly, follows the proxy and can be removed (preview).** An update rebuilds the packages from the lock in a stage folder and swaps them in whole, so a package the new lock dropped is gone; if any step fails or the app is closed half way, the old Python and packages are put back untouched and calls start again once the update has finished; a proxy setting it cannot use is named in one sentence; downloads use `HTTPS_PROXY`/`HTTP_PROXY` or the Windows proxy, time out, and a network failure is one sentence naming the host ("check the connection or the proxy"); the free disk is checked before an install (needed and free MB are named); the shell gets `pn_engine_info` (Python, lock, size, downloaded models) and `pn_engine_remove` (Python, packages and models, never during a call, a speed test or a preparation; settings, calls and logs stay) (PB-291).
- **Windows: copy or save the notes of a call, and the window language per line (preview).** Under the notes of the last call and of an earlier call opened from Home, Copy puts their Markdown on the clipboard and Save as Markdown saves a `.md` file where you choose, as on the Mac. The interface language is kept per line (Prod and Dev separately) and the tips window of the next call follows it; buttons the Mac also has now use the Mac's own English and Ukrainian words (C3, H12).
- **Windows: a page for every call, search across calls and a follow-up email (preview).** Every call in Home's recent list opens its call page: Summary (length, lines, tips and HELP NOW, and the notes), Transcript (find words in it), the Tips shown during the call, and Follow-up, which writes a draft email to the people on the call with your Claude key; edit it, copy it or open it in your mail app, nothing is sent. Open folder shows that call's files. Home also shows This week (calls, minutes and tips of the last 7 days) and Search the calls, which finds words in the transcripts and notes of all your calls on the PC, nothing sent (W10, parity E1, E2, E3, C5, C6).
- **Windows: sign in with your Pacenote account, and no Claude key of your own is needed (preview).** Settings > Pacenote account signs in with email and password (a new account with the emailed code, a forgotten password, the two-step code when it is on), shows your plan, a trial's days left and what the plan keeps closed, and Home says when you are signed out or the plan has no live tips. The plan is checked on the PC against the server's signature, offline nothing is taken away, and the session stays in Windows Credential Manager. Without a Claude API key, live tips, the notes and the follow-up email go through Claude Code on your own Claude account, as on the Mac, and Home, the end of the call and the call page no longer ask for a key then. Google sign-in comes later.
- **Windows: speaker names by voice (preview).** Install adds the voice model (about 26 MB, checked against a pinned SHA-256); a call then splits the other side into speakers by voice, the tips window lets you name them, and the names teach the voice library that stays on the PC. Calls work without it.
- **Windows: Local AI in Settings (preview).** One card shows what runs on this PC: the meaning search model and the backend its hardware allows (the CPU today; a GPU is named), Ollama with its models, and that live tips always use the cloud AI.
- **Windows: hanging up ends the call, and a meeting app on the microphone offers to start tips (preview).** When Zoom, Teams or a browser meeting has held the microphone and then lets go, and the computer's sound has been quiet for 20 seconds, the tips window asks "The meeting has ended? Stopping the call in 5 s" with Keep recording and Stop now, plus a notification; a webinar you only watch, an in-person call or a question you answer with Keep recording never stops the call. With no call running, Zoom or Microsoft Teams taking the microphone shows a notification and a Home banner with Start tips and Not now, once per meeting; Pacenote never records by itself. Both are in Settings > Meetings, on by default. The meeting-end rule of the Mac (PB-269) now lives in the shared core too (D9, D10).
- **Windows: a real main window (preview).** A first-run guide (welcome, speech engine with progress, speed test in plain words, microphone check, Claude key you can skip, ready; it resumes where you stopped), then Home with Start call and your recent calls (title, date, length), Settings (key, speech engine with Remove, updates, English or Ukrainian interface, About) and the call's notes drawn inside the window from the local markdown, in the Pacenote look, light and dark; the tray follows the language. A problem is said in plain words of the chosen language, with the technical text folded under Details (PB-295).
- **Pacenote for Windows (preview, not released yet).** A Windows client over the same core: it installs per user without administrator rights, installs and updates its speech engine (Python and packages checked against pinned SHA-256), picks the speech model by a speed test, records the microphone and the call's sound without a virtual driver (`audiocap.exe`, WASAPI), shows the Mac's tips window on top and hidden from screen sharing, runs the tips engine and the notes after the call with the Claude key kept in Windows Credential Manager, and updates itself from a signed feed per line once the line has an update key. Prod and Dev install side by side. See docs/en/windows.md; what is not on Windows yet is in docs/parity.md (W4).
- **Windows: a blocked or dead microphone is named (preview).** When the Windows privacy setting blocks the microphone, the main window says so during the call and names the Settings page (`audiocap.exe` reports it as its own error, exit code 3, instead of silence) and the microphone is tried again within a minute; a microphone that gives only digital zeros for 60 s gets its own warning, a quiet room never does. A microphone check for the main window lists the inputs, measures the default one for 1.5 s and opens Settings > Privacy & security > Microphone (PB-293).
- **Windows: the transcript talks about your PC, not a Mac (preview).** The live transcript header says "Windows default input (follows a plugged-in headset)" or "the built-in microphone", and the microphone markers in the transcript say "the built-in" instead of "the Mac's". The Mac texts are unchanged (PB-292).
- **Windows: updates for both lines (preview).** Prod and Dev now ship with their own update keys. The app looks for a signed update by itself at start and every 12 hours (installing stays your click), and `win/app/scripts/publish-win.mjs` puts a line's installer and feed next to its Mac download: Prod on pacenote.bodco.pm/win/, Dev on the Dev server. The download page shows a Windows button for a line once it has a Windows release.
- **Windows: a brief before the call (preview).** Under Start call, Prepare writes the call's brief, your update, the cards and the fact book with your Claude API key, from your earlier calls of the same title and what you type about the call; the brief shows in the window, is kept in the call's folder and joins the call you start with the same title, so the tips use it. A brief made for another title never joins. The preparation is the core's (`livetips_m0.prepcall`, the Mac's Claude API way), not new code in the Windows shell.
- **Windows: a call strip, your own call shortcuts and every tip button (preview).** During a call a low strip stays on top, hidden from screen sharing, with Show tips, pause, HELP NOW, microphone and End call; a click on it never takes the focus from the meeting, it moves by the bar at its left end, keeps its place for the next call and comes back onto the screen when a display is unplugged. Settings > Call shortcuts changes the HELP NOW, pause and microphone keys: keys another action or another app already uses are refused with the reason, a change during a call works at once, and the tips window and the strip name the new keys. Rating a tip, Shorter, Said and a typed `/context` correction now reach the tips engine as on the Mac instead of being only logged; the Correct context button is not in the Windows tips window yet.
- **Windows: shortcuts, pause and the end of a call (preview).** While a call runs, Ctrl+Alt+H asks HELP NOW, Ctrl+Alt+P pauses or resumes the tips and the transcript and Ctrl+Alt+M turns the microphone off or on, from any app; the tips window names these keys and opens at the top right of the screen without taking the focus from the meeting; Pause in the tips window now works. After the call the main window shows its length, lines, tips and HELP NOW count (counted on the PC, written to `<call>.quality.json` as on the Mac) with Open notes and Open folder, and the tray has Open last call folder.
- **Windows: no dead controls in the tips window.** Controls Windows cannot serve yet (the preparation strip with Correct context, the project bar, the Meeting Sheet and switching calls) are hidden; HELP NOW or a question with neither a Claude API key nor Claude Code says so in the window (and names the logs when the tips engine did not start or stopped); the window keeps its size and place per line and stays on a visible monitor (PB-294).

## 0.34.2 (2026-12-22)

- **The preset can be changed in Quick.** Get ready > Quick > Setup > Change has a Preset list next to Project, with the shared presets and your own; before, it only named the preset and a change needed Expert. Quick stays Quick, and the series remembers your choice.
- **Tips repeat the previous answer less.** A tip on a question already answered is recognised when the AI names the topic in other words or marks the repeat as urgent; a question with a new name or number still gets its own tip (PB-316).
- **Hanging up stops the call sooner.** After the meeting app lets go of the microphone, the call now stops once the system sound has been quiet for 20 seconds instead of 60 (about 45 seconds after you hang up in all, measured on Windows). A webinar or a recording that keeps playing still never stops the call. Mac and Windows.
- **app.log says why a meeting did not open on Start call.** Pacenote now writes what it found on this Mac (Chrome profiles, the Google Meet app, the ways it offered) and why it opened nothing (no calendar event, no meeting link, the setting is off), so a missing "Where to open the meeting" panel can be traced from one call.
- **A call stays with the account that made it.** On a computer where more than one Pacenote account signs in, a call is synced only by the account that was signed in when it ended; before, a change of account sent the last 30 days of calls again as the new account's own. A call from before is checked with the server, and one whose owner cannot be told waits for Sync now on its page. Home on the Mac lists the signed-in account's calls; the files stay where they are.
- **Call files upload again for projects kept on the server.** The upload program missed a library (cryptography) and ended at start; it is installed with the next component update, Settings > Components checks for it, and the call page says when uploads cannot start.
- **Fix: a name added to the other side stays.** A person you add to (or take off) the other side in Expert preparation is kept with the call, in the sheet, the preparation and Start call, and an added name comes back from the prepared sheet after Pacenote restarts; calendar invitees still fill the list, and one person written two ways stays one chip.
- **Mac: Choose file works in the Console tab.** Console > Organization > Playbook (and any page with a file field, in the Console tab or the in-app browser) now opens the macOS file panel.
- **Preparation follows the call language.** The brief and the cards and facts the live tips are made from are now in the language the call starts with, also when that language was picked in the tips window after an Up Next call or a series call was saved; before, such a brief could come out Ukrainian for an English call. The interface language never decides it, and an Output language you choose still wins (PB-315).
- **Call notes: "next Wednesday" is one date everywhere.** Said on a Monday, it is the Wednesday two days later in Action items as in Promises; an action item no longer got the Wednesday a week later, on Windows and on the Mac.
- **Call notes: a weekday said with its day of the month is that one date.** "Thursday the 7th" said on December 21 is written as Thursday 2027-01-07, not as the next Thursday with "the 7th" left behind it ("2026-12-24 the 7th (2027-01-07)"), in Decisions, Action items and Promises, on Windows and on the Mac.
- **Call notes: the heading is the call's title as you typed it.** The notes started with the file name's lowercase words ("Call notes: weekly sync with northwind"); now they take the title from the transcript ("Call notes: Weekly sync with Northwind"), on Windows and on the Mac.
- **Commitments from a call in its own folder reach the project's register.** The tips engine wrote them next to the call's transcript, so Home's On you never listed them (W15).
- **Refreshing a Meeting Sheet no longer fails with "the built sheet is invalid".** When the clean-up dropped one of two facts the sources disagreed on, the other still pointed at it and the whole refresh was thrown away; the conflict now goes with its partner and the fact is marked to check.
- **A preparation no longer waits about 2 minutes at 2% on a big project memory.** The check that the memory file is not damaged read the whole file before every preparation (about 2 minutes on a store of several GB); it now runs in the background update, at most once a day and after a failed check, and a preparation only reads its result. The memory step's time limit now starts once the memory is open, so a big memory still gives its related items instead of none, and the build shows "Reading project memory" while it picks them (PB-289).
- **A language the call does not allow is offered in the tips window.** When about 20 s of recent speech is in another language (Ukrainian on an English-only call), the window says "Sounds like Ukrainian." with Add Ukrainian, Switch to Ukrainian and Not now; Add and Switch apply at once like the language menu (and are kept for the project's next call), the lines heard in it since then are transcribed again in that language, and each language is asked at most once per call (PB-267).
- **A short "Yes, by Friday." now counts as a date promise.** An agreement word followed only by a deadline ("Sure, by the 15th.", "Так, не пізніше п'ятниці.") now shows the "no dates" limit or the Sheet's red line, once a call; "Sure, on Friday", "Yes, by email", "Yes, by Friday we'll know more", a goodbye such as "Так, до завтра!" and a line that also says "I'll ask the team" or "let me think about it" do not (PB-286).
- **HubSpot safe mode: Pacenote reads HubSpot and writes only what you confirm.** Settings > Integrations > HubSpot > Tasks has a Safe mode switch, on for a new install and off if you already tested a HubSpot key. While it is on, a new task, a tick, Remove of a task, a note and the HubSpot step of Delete call wait in a list with Confirm and Skip; Confirm sends the write once (also after a restart) and only to the account it was made for, a confirmed note or task of a call goes into that call's sync log (so its Undo and Delete call find it, one whose call was deleted meanwhile is dropped, and one whose call is being deleted is not sent), Skip drops it, and other writes are not made (PB-212).
- **The call page tells the truth about who can open a call kept on the server (PB-308).** For a non-private call of a project on the Pacenote server (or the server with a copy on this Mac), the Organization line now follows your organization's policies: whether your team lead can open the transcript and the recording, that every opening shows in Who viewed my calls, the Meeting Sheet only when your organization shares it, and that tips are never visible. A project kept on this Mac only keeps the old text.
- **The account's storage default stays This Mac only until you choose one (PB-311).** Turning on project storage modes no longer saves a default on the server by itself: a default left on this Mac by an earlier build, or one you never confirmed, is dropped instead of being sent, and the account default reads as This Mac only. A default you confirm in Settings > Storage or on the first-start screen is still saved on the server, and a default chosen on another Mac still applies here. Existing projects do not change.

## 0.34.1 (2026-12-18)

- **Choosing where each project is kept (this Mac only, the Pacenote server, or the server with a read-only copy) is now on by default (PB-122, SX3 F8, PB-285).** `features.sx3` is on unless the config sets it to `false`. Your existing projects stay on this Mac only and nothing moves without your choice; an app below the server's minimum version still writes no server data and says "Update Pacenote". README and the user docs no longer say the modes are not available yet, in English and Ukrainian.
- **A project on the Pacenote server gets its graph there, and the move checks it first (SX3 F5).** After every call the worker uploads the call's graph (nodes, edges and your own edits) right after the call's files, not only through the command line. Moving a project from this Mac to the server first uploads the local graph, compares the counts with the server's answers and reads your edits back; the mode flips only when they match (a call whose file is not confirmed yet waits, a changed file is listed and read again). After the move the 90-day backfill runs once per project: your own calls of the last 90 days without a local reading are read newest first within your daily limit and uploaded, resumable (every upload after a call starts it again until it is done, also for a project this Mac moved to the server earlier), and the move screen shows how many are read. An edit whose item the server does not have yet is kept and sent again once that call's graph is accepted, so it no longer holds the move. Older calls stay on request. The local store is not removed yet; the staging server proof is still to do.
- **Calls stay with their notes after a storage switch, and replaced versions are shown where they really are.** After a switch back to this Mac (or between the server modes) the call history now follows the call files, so Home no longer says "Transcript only" and the call page no longer offers to make notes that are already on disk. Settings > Storage > Replaced versions shows the real size and folder and has an Open folder button. When Pacenote restores a file you changed outside it, a notice names the file (or the count) and shows your kept version in Finder (or opens the Replaced versions folder). Pacenote's own late writes to a call's service files (such as the quality file) are no longer taken for outside edits. The Get ready window shows why the preparation failed (offline) instead of staying at "0% Starting", and a double click on New call opens one window.
- **A recording of a project on the Pacenote server plays inside Pacenote, and opening an old call brings back only that call.** Play on the call page (and a colleague's opened recording) now uses Pacenote's own player window for sound and video instead of the Mac's default app: Music had imported a permanent copy of the decrypted recording into the Music library, outside every Pacenote folder. Show in Finder is hidden while the recording is not on this Mac. Opening the call page of a project on the server used to bring back the files of every call of the same series on the same day; now only the opened call's own files come back, they are never uploaded again, and the next upload pass removes any copy whose page is gone. The follow-up panel no longer shows "[Errno 2] No such file or directory" when the call's files were just wiped: it says the call is on the server, and the upload pass waits while a draft is being written.
- **A question the prepared material does not cover can ask the Pacenote server during a call (projects kept on the server).** The question is sent with no wait: the tip is never held for it, an answer that comes within 0.8 seconds is used, and when the server is slow, unreachable or its access has run out, the tip uses the local material and the call goes on with no message. Preparation, the app and the server now use the same two mode words (`prepare` and `live`). Projects kept only on this Mac make no request.
- **The server keeps where a project is kept, and the organization's rule reaches every picker (SX3 F4, PB-282).** The mode of a project and the account default are saved on the server (this Mac only caches them), so a second Mac with the same account sees the same mode: a project in This Mac only with an empty folder follows the server to the Pacenote server mode, every other difference shows on the project's storage page as a waiting switch that you confirm, and a new server project the server did not hear about is sent at the next start. When an organization forbids This Mac only, it stays in the new project and project storage pickers as a disabled row with the reason and the days left, the project page shows the banner with the server's own end date, and the first-start screen says that such projects stay as they are. The storage page of a project kept on the server with a copy on this Mac now shows how many of your own files were removed from the folder but are still on the server, and Review files opens the list with Delete from server and Keep for each (that list could not be opened before). The migration and mode switch screens were already live and are unchanged.

## 0.34.0 (2026-12-18)

- **A preparation no longer waits about 2 minutes at 2% on a big project memory.** The check that the memory file is not damaged read the whole file before every preparation (about 2 minutes on a store of several GB); it now runs in the background update, at most once a day and after a failed check, and a preparation only reads its result. The memory step's time limit now starts once the memory is open, so a big memory still gives its related items instead of none, and the build shows "Reading project memory" while it picks them (PB-289).
- **Connect with Notion no longer hangs.** A connect or Reconnect whose browser never comes back (a closed tab, a consent left open or cancelled, a server that does not answer) now ends on its own after 2 minutes with an error and Try again; Cancel shows next to the spinner and stops it at once, also with a workspace already connected; the menu next to the workspace (Reconnect, Disconnect) works in every state, Disconnect removes both the Notion connection and a pasted integration key from the Keychain, and Reconnect with another Notion account replaces the old one (PB-297).
- **A language the call does not allow is offered in the tips window.** When about 20 s of recent speech is in another language (Ukrainian on an English-only call), the window says "Sounds like Ukrainian." with Add Ukrainian, Switch to Ukrainian and Not now; Add and Switch apply at once like the language menu (and are kept for the project's next call), the lines heard in it since then are transcribed again in that language, and each language is asked at most once per call (PB-267).
- **Speaker names stay stable for the whole call.** Two speakers whose closest saved voice is the same person become one speaker (also at the end of the call, so the notes show no extra "Speaker N"); with exactly one external participant in the invitation, a new voice that sounds like no saved person is named after them without asking (taken back if a second unknown voice speaks before you confirm, or if the voice later turns out to sound like a saved voice of another person); any other unnamed voice is "the client" or "a colleague" in tips, answers and notes, never another person's name (PB-254).
- **Project search indexing keeps to its CPU budget and can use the Neural Engine or the GPU.** On Apple Silicon the meaning model (bge-m3) moves from the CPU to CoreML when its half precision copy `model_fp16.onnx` is in the model folder (Components does not install it yet) and gives the same vectors for short lines and chunk-sized texts alike, so existing indexes stay valid; while CoreML answers, the indexer (the model server and the pass together) sleeps after each batch to stay within 15% of one core (on the CPU model it keeps the earlier pacing, so indexing does not get slower); it writes `gentle: indexer cpu` to `logs/index.log` once a minute; a brief or a transcript still being written is indexed once it has settled for 2 minutes, not on every change (PB-273).
- **Red lines and limits now catch your own promises, once per point, and a closing card comes 5 minutes before the end.** A red line about prices, hours or dates warns when you name an amount, hours or a date as a promise (a refusal such as "I can't promise a date yet", a question, or putting the answer off such as "I will come back with a date" never uses the point up, and a plain number such as "24/7", "version 2.5" or "by 1.5 seconds" is no date, and a date counts for any work you promise, such as "we'll add SSO by Friday", never for a reply, a review, a quote or a plan to think it over, such as "we'll come back to you next week", "we'll confirm by Monday" or "I'll ask the team tomorrow"), also when the sheet is Ukrainian and the call English (before, such a red line never matched); on a client call your own words are also checked for new scope without an estimate, long work without a price, actions on the client's production and self-blame before an RCA ("no charge" or "without a CR" is no excuse); the sheet's My focus cards ("Phase 2") show again; the best outcome card is never spent in the first 10 minutes; and 5 minutes before the planned end, or once both sides say goodbye (the first goodbye when the end is not known), one card lists our promises with their dates, theirs and the sheet points not covered (PB-252).

- **Dev build: Help no longer points at the Prod website and console.** The user guides inside the Dev app (the source of Help > Ask about Pacenote) now name the Dev console and update feed, and links to pages the Dev line does not have keep only their text; the Dev app builds from the same code again (PB-278).

## 0.33.0 (2026-12-16)

- **The transcript spells the call's names right more often.** The Meeting Sheet now makes a glossary of the product, client, vendor and tool names that goes to the transcription model even when the brief has no "Names and aliases" section, and Settings > Transcription suggests "heard as" variants found in the project's past calls ("Moov" heard as "Move"): until you click Add only the correct word helps the model and the transcript text is not changed (PB-255).
- **The Dev build is now a separate app from Prod.** Dev gets its own bundle id, folders (`LiveTips-dev` in Application Support and, with a work folder, `<work folder>/Tools/LiveTips-dev`), Keychain items and update feed, and a small "Dev" label next to the mark on Home (Prod is unchanged, no label); on its first launch Dev copies, never moves, the settings of an old Volya install of the same Mac and says so once, and asks for one new sign-in (PB-278).
- **A faster speech model is used only when it is as accurate.** The speech speed is now measured as a real-time factor on about 30 s of reference speech (again after an update that changes the models); above 0.6 (0.4 on battery) Automatic takes a quantized Large v3 Turbo only when its word error rate on our Ukrainian, English and mixed test calls is within 1 point, otherwise Large v3 Turbo stays and the transcript may lag a little (Small is a manual choice only). Settings > Components > Speech model says why. When more than 20 phrases wait, live translation pauses until the transcript catches up, and the usage log's call_ended gets the call's real-time factor and longest queue as buckets (PB-271).
- **Matching by meaning does less work during a call and frees its memory sooner after it.** Call lines are embedded together every 6 seconds instead of one by one (a question of the other side goes at once), and not at all while the call has no fact or card to match (HELP NOW embeds the recent lines when pressed); the built-in meaning search model now quits within a minute after the call once nothing uses it, instead of after 10 minutes. The semantic summary line in the log gives the batches and the skipped lines (PB-272).
- **Onboarding and the service windows laid out like the rest of the app (PB-9, layouts R6).** The onboarding steps
  (permissions included), the sign-in window, the What's new window after an update, the Components window and the
  What to install list now use the current layouts in every style, Light and Dark. Roadbook, Classic and
  Broadsheet: a left-aligned head in the style's display face with the step or version as its meta line, flat blocks
  under a rule instead of rounded grey cards, square framed fields with mono labels when signing in, the buttons on a
  rule at the bottom, and an error that belongs to no field (an install that failed, no Python, a refused sign-in, the
  server out of reach) on a tinted block with a bar in the danger colour. Volya: white cards, the rounded progress bar,
  rounded fields, a Volya title and the states in What to install as chips with their word. Same steps, texts, checks, buttons
  and window sizes; dialogs drawn by macOS are unchanged, and Settings > Components and Settings > Help > What's new
  keep the Settings layout. The `d3-onb-*` and `d3-whatsnew` sheet pictures and the onboarding pictures of the app gate
  change once. For the design pass and the screenshot QA before the release,
  `LT_SHEETSHOTS_ONLY=pb9 LiveTips --render-sheet-shots <out>` draws these windows in all four styles, Light and Dark,
  English and Ukrainian. A plain `--render-sheet-shots` run (the gate) also draws each of these 20 screens once,
  rotated over the four styles, Light and Dark, English and Ukrainian, so the design pass has pictures after every
  gate (new `pb9-*` shots, no baselines yet). On every onboarding step the primary button sits in the same footer
  slot with the status line under it: on What to install, "Install selected" or "Continue without extras" moved there from the list, and an
  install error, the loader or the missing-Python hint is a banner above the footer, so the button never moves. The
  required parts heading gives the size and the usual minutes while a part is still to install (also after a failure,
  before Retry) and says "Required · can't be removed" once all is installed. The permission rows, the folder's
  "why" line and error, and Copy diagnostics next to Retry and in the Components window come along in the new layouts. In the sign-in window "Quit Pacenote" and the policy links move to their own rows when one row does not
  fit (Ukrainian), instead of clipping. The shot pictures show a neutral example folder on the folder step. Tests:
  `tools/tests/test_service_layouts_pb9.py`, CoreChecks `shotRotationPB9` and `serviceLayoutRulesPB9`.
- **Stand-ups and 1:1s get fewer tips.** The tips window takes the call type from the series and the calendar: client calls and rehearsals keep all tips; client stand-ups, internal dailies and PM stand-ups show a tip only when you are named, asked or it is your turn (no risk or question cards); a 1:1 shows no live tips and keeps the speech card, the agenda and HELP NOW. Change the type in the window's menu and it is kept for the whole meeting series, with a reset; hidden cards still go into the notes (PB-250).
- **Pacenote uses less battery when you are not looking at it.** Home, Settings, the Meeting Sheet, Get ready and the upcoming call page stop refreshing while their window is hidden or covered and refresh 5 times less often on battery; the menu bar check runs every 10 s instead of 2 s on battery with no call. On battery a call no longer asks for a missing local translation model every minute, and a stall line in `logs/app.log` names the periodic task that ran (every repeating timer of the app has a name). `call_ended` now says whether the call ran on battery and gives its average power as a range (PB-274).
- **Show my calls on the phone (first part of the phone app).** A new switch in Settings > Integrations > Calendars (off by default) with a Show on my phone box per calendar sends your own upcoming events, and the Meeting Sheet of an upcoming call you prepared (never the Verbatim text, researched pages or the brief; not sent for a project kept on the server, the phone reads that project from the server), to your Pacenote account for the coming phone web app; nothing is sent until you turn it on, a sheet you take back (switch off, sign-out, calendar unticked, project sync off, private or moved to the server) is deleted from the server, and PRIVACY says so.
- **The recorder no longer crashes after a call ends.** It used to end with "mutex lock failed" in the log (and a macOS crash report) after the transcript was saved; it now flushes its output and exits without running the speech libraries' shutdown code. The transcript and the speaker names were and stay complete (PB-265).
- **A webinar no longer stops by itself while it still plays.** The call now stops when the meeting ends only if the meeting app let go of the microphone and the system sound has also been quiet for 60 seconds (a webinar holds no microphone); otherwise app.log says "microphone released but system audio is playing, not stopping". The macOS speech service no longer counts as a meeting app (PB-269).
- **The upcoming call page no longer freezes the app.** It reloaded the Meeting Sheet and redrew the whole page every 5 seconds (about 4 s busy out of every 4.5 s); now the sheet file is watched by its stamp, the page changes only when the sheet really changed, and then only the changed blocks are redrawn (PB-270).
- **"Дякую за перегляд!" no longer fills the transcript.** Subtitle credits Whisper invents on room noise ("Дякую за перегляд", "Thanks for watching", "Продовження буде") are dropped on any short line whatever its loudness, on a longer line when the decode is unsure, and when one repeats within a minute on the same side; short real replies ("Дякую", "Bye") and a clear "Дякую за увагу" stay. The recorder log gives the count at the end of the call (PB-275).
- **Settings, the menu bar icon and the floating strip no longer freeze for a second or more, and the app log names the cause.** Settings' 3 second "is a call live" checks read the recorder's status file on the main thread; they now use the last status the menu bar poll saw, and the menu bar icon is redrawn only when it changes. A stall line in `logs/app.log` now adds the last action before it ("stall: main thread busy 612 ms (screen settings, last action update.live_check 598 ms)"), and `tools/stall_report.py` lists the stalls per action (PB-264).
- **The call languages you pick in the tips window are kept for the project's next call.** A switch to English and Ukrainian during a call becomes that project's default (a series or Up Next call takes it too when the switch came later), and the tips are told the call's languages instead of English; a project with an English client starts with English first and keeps your other Settings languages instead of English only, and a set such as English and Ukrainian reaches the recorder in its order (PB-266).
- **A call where only you talk now starts.** In standby your own speech starts the recording on an online meeting (the calendar event has a Meet, Zoom or Teams link, or a meeting app was using the microphone when you started), never from chatter in the room; the last 120 s of both sides are kept and transcribed (was 30 s); the tips window says "Waiting for the call, recording starts when someone speaks", the floating controls get Start now, and after 30 s of your speech the window asks "You are speaking, start recording?" (PB-268).
- **Live transcription keeps up on slower Macs.** Pacenote measures how fast this Mac transcribes and, when Large v3 Turbo has no headroom (never a heavier model on battery than on power), uses the lighter Small model (a Mac updated from an earlier version is measured once after the update, in the background; a file transcription keeps the full model); Settings > Components > Speech model shows the model, its measured speed and lets you choose it. When phrases wait during a call, each side's waiting phrases are transcribed together in longer pieces instead of queueing, so the transcript stays close to live and nothing is lost (PB-263).
- **End call ends the call at once, also when the transcript is behind.** The call shows Call ended (saved) as soon as its audio is saved instead of after up to a minute; the last minutes are transcribed in the background ("Finishing transcript" on the call page, the notes follow), the next call can be prepared and started meanwhile and gets the speech model first, and a quit keeps the audio still to transcribe and finishes it at the next launch (PB-262).
- **The agenda no longer flickers and ticks an item only with proof.** The model changes an item's state at most once per 2 minutes (your clicks still apply at once), an item is marked discussed only when the words of its outcome are found in the transcript, otherwise it stays raised. A checklist line indented under an item now counts as a point of that item, not as a separate item (PB-253-B).
- **The time coach uses the real time budget.** The call's planned time now comes from the Meeting Sheet's internal decision, a line on the call ("we have 20 minutes", "I need to leave at 3"; "I have some time" adds 15 minutes), the calendar, then the setting; "Anything else?" no longer says the call may be ending before 85 % of it unless both sides said goodbye, and at 60-70 % one card lists the goals still without an owner or a date (PB-253).
- **The agenda window shows the points of a list item with a covered mark, "k of n", and the time left from the real budget.** An item such as "3 to confirm" opens into its points; the "N min left" card counts from the call's budget (sheet plan, said time) and uses the calendar end only without one; the owner and date card at 60 to 70% shows like any other card (PB-253).
- **Slow answers from the local model no longer switch matching by meaning off for the call.** A line the model did not answer in time is skipped and does not count toward the breaker (a call had 83 timeouts and no hits); matching goes off only when the connection is refused, the model is missing or hard errors repeat, comes back by itself, and the project index waits while live lines time out (PB-258).
- **An agenda item that is a list keeps its points.** The Meeting Sheet now asks for the points of an item such as "3 to confirm" and keeps them with the item in the sheet and its agenda file; the brief and the live agenda strip are unchanged for now (items without points are unchanged).
- **A fact card for every agenda point.** The Meeting Sheet now asks, per agenda point, for the options, what exists and what to decide, and the call shows one card with those lines when the point comes up (once; the agenda strip is unchanged).
- **Prepared cards of the Meeting Sheet fire on meaning.** An "ask now" or red-line card used to fire only when the call
  said two or three of its exact content words; with Local AI on, a paraphrase now fires it too (once per call), and the exact words stay the fallback.
- **A prepared fact the client contradicts is no longer repeated.** When someone on the call says the opposite of a Meeting Sheet fact or prepared answer ("today in live it is the same" against "fixed on Dec 5"), one orange tip says at once that the prepared answer no longer holds, with an honest sentence to say, and for the rest of the call (part 2 too) no tip, answer, card or risk states that fact again; an answer you asked for (HELP NOW, a typed question, a folder search) and the "still open" checkpoint card are still shown, without it. When you say the opposite of what the project search just found ("the templates are hardcoded" against "editable in the Admin Panel"), one tip shows it once. Who said it comes from the transcript, and a participant disagreeing with your proposal (scope, plan, estimate) contests nothing. A prepared HELP NOW answer card that states the claim is not shown; the model answers instead (PB-251).
- **The Meeting Sheet catches up with the day before the call.** In the hour before a prepared call, a call of the same
  project held after the sheet was built (an internal sync, a rehearsal's coach lessons, which change only the speech) is laid into the sheet: changed
  facts are marked, the team's decisions and the planned length are applied, and the header says "Updated at hh:mm from
  <call>"; it reuses the sheet and costs a few cents. A stand-up's My update starts from yesterday's calls with the
  overdue Tracker items on one line, a sheet no longer says files could not be read when they were readable, and a key
  document (SOW, annex, change log) that was not opened keeps the sheet at Almost (PB-249).
- **Call notes are checked against the transcript.** Each decision and action item is looked up by its quote and moved to Unclear when the transcript does not hold it or no quote was given (an answer with no quotes at all is asked once more, then keeps no item); action items lose repeats and status lines, "tomorrow", "Friday" or "ASAP" become dates and a due that is no date ("within two weeks") moves to Unclear, "Speaker 2" or a company as owner becomes "us" or "them"; the notes have one Decisions and one Action items (a list written twice is joined and checked whole), their date, length and participants come from the transcript, and an internal call's notes are in Ukrainian with an optional English Client recap (PB-256).
- **Promises are checked too.** Every promise of the notes is looked up in the transcript by its quote like decisions and action items: one the transcript does not hold, or without a quote, moves to Unclear; a found one gets its time, repeats (also of an action item) and status lines go, "tomorrow", "next week" or "Tuesday" become dates (a quoted phrase stays as said, with its date after it), and the owner is a named person of the call or "us"/"them". An owner who is nowhere in the call (not among the people of the Meeting Sheet, including its tracker and facts, not on the notes' participants line, in the transcript, your names or the project names) becomes "us" or "them" in action items too, and when the Meeting notes step fails the full lists still get this clean-up (PB-259).
- **Copy diagnostics is easy to find.** It is now in Settings > About and Settings > Components, next to Retry on every failed component, next to Fix on the cards that say a call cannot start, and under the audio helper error when a call does not start (the helper messages now point to Settings > About instead of the Help menu); after a click it says what was copied and that it can be pasted into the bug report (PB-243).
- **The disk image shows how to install.** Opening the DMG shows a window with Pacenote on the left, Applications on the right, an arrow and "Drag Pacenote to Applications" (Ukrainian under it), instead of a plain folder. It is made by `tools/make_dmg.py` without Finder and checked by `tools/check_dmg.py` (PB-244).
- **"Can't hear the other side" now also covers a call that was never heard, and standby keeps 30 s.** Call audio that is pure digital silence for 45 s while the sound output is in use is now reported in `status.json` (`call_audio`) and the log, in standby too, and after the start it shows "Can't hear the other side" even if the call was never heard at all. Standby also now keeps all 30 s of speech it counts toward the automatic start (it kept 20 s), and `transcriber.log` records when each side's first audio, first sound, first speech and first line arrived, to find out why a tester saw the other side's lines only after speaking (PB-245, cause still open).
- **Closing phrases invented on silence or noise ("Дякую за увагу!", "Thank you for watching", "До зустрічі") no longer land in the transcript.** They are matched as a phrase family in six languages and dropped when the line is short and quiet and Whisper says no speech or is unsure about a line with little speech; said in a normal voice they stay, and the recorder counts the dropped ones per call (PB-246).
- **A recorded rehearsal no longer pollutes the project's memory.** A call titled "Rehearsal ..." (or "... rehearsal") adds nothing to the commitments and decision registers, project memory, What changed, the live project search or the next preparation's sources; the coach's debrief is kept as lessons that the next preparation of the rehearsed call applies, and a phrase the coach asked to drop is removed from the speech. Older rehearsal records are listed by `livetips_m0.rehearsal_cleanup` and removed only with `--apply --owner-ok`; until then the tips' open items, the Tracker and a series' open commitments already skip them (PB-247).
- **Fewer and fresher live cards.** One card per topic for 10 minutes (a card on the same point takes the earlier
  one's place), no tip once the talk moved on (an open question to you shows late for 2 minutes at most), risk cards only
  for project money, deadline, scope, access or dependencies and never for everyday causes (none on dailies and
  stand-ups), "❓" only on real questions, no project search card for small talk or with no answer, "the client"
  instead of "Speaker 4" on cards (PB-248).

- **One window is picked by pointing at it.** Choosing One window opens the macOS window picker: hover a window, click it, and exactly that window is recorded (not another window of the same app); Cancel changes nothing. The list stays for VoiceOver, Option on Change, Choose from a list in the recording menu, and when the system picker fails (PB-186).
- **Tip quality is measured on every call of the owner's Mac.** With the hidden `qualityEveryCall` switch on, every
  call of 5 minutes or more gets the judge, and a call over the day or week cap is judged that night (01:00 to 06:00,
  with its own cost cap and log) instead of skipped. On every Mac a rehearsal never takes the real call's slot, a tip
  counts as used when the PM said something close to it within 60 s (checked on this Mac only), and a weekly summary
  per call type is written to `state/quality-weekly.json` (PB-257).
- **An app that is too old for the server now says "Update Pacenote".** When the server refuses an old version (HTTP 426), sync stops cleanly and the account and sync lines show "Update Pacenote" (Ukrainian: "Оновіть Pacenote") instead of "HTTP 426" (PB-122, SX3 prerequisite).
- **An app that is too old for the server now says "Update Pacenote".** When the server refuses an old version (HTTP 426), sync stops cleanly and the account and sync lines show "Update Pacenote" (Ukrainian: "Оновіть Pacenote") instead of "HTTP 426" (PB-122, SX3 prerequisite).
- **A new Pacenote account no longer reuses the previous account's keys.** Notion, HubSpot and AI keys are now kept per
  account; a different account signing in is asked "Use them / Start clean" (default Start clean), sign-out keeps keys
  for that account only, and Settings > Account has Remove all Pacenote keys. One-account setups see no change (PB-189).
- **Project memory no longer retries the same error every 15 seconds.** A failed index run is tried again after 30 s,
  1 min and 5 min, then waits until the components change; no run starts while components install, and the messages
  point to Settings > Components instead of Terminal commands.
- **Usage analytics no longer stall behind one refused batch.** A batch the server refuses for good (403, 404, 405, 410, 422) no longer holds back the newer ones, and every send is written to logs/app.log (host, status, event count, never the content).
- **A failed preparation names the real cause.** A missing API key, Claude Code not installed or signed out, no credit and no network each get their own line for the AI used, the call's card shows "No brief for this call" with Retry and Start anyway, and the spend ledger row carries the reason.

## 0.32.0 (2026-12-10)

- **A Notion page that is not a database can be a destination.** The database pickers in Settings > Integrations >
  Notion (Meetings, Tasks, Risks, Decisions, and Tasks database under My tasks in On you) now list the pages Pacenote sees below the databases. Picking a page
  makes the table inside it, with the same layout Connect with Notion makes, uses it and says so. With no database
  shared, the list says that Pacenote writes into a Notion table and offers your pages for it. After Connect with
  Notion, a shared page (not only a shared database) is offered too.
- **New Notion pages show up without reconnecting.** The list of what Pacenote sees was loaded once and kept, so a
  page shared later appeared only after a reconnect. It now reloads each time a picker or the Notion settings open,
  and there is a Refresh button. Notion shows Pacenote only the pages shared with it, so the picker says that plainly
  and offers Choose pages in Notion, which reopens the Notion connect page and keeps your chosen databases.
- **Pacenote offers to move itself to Applications.** Started from the disk image, from Downloads or from a
  temporary location macOS made, it offers to copy itself to the Applications folder and open the copy, because from
  those places it cannot update itself. The copy is checked before it is used, the original stays where it is, and
  nothing is deleted (an older copy in Applications goes to the Trash, after a question).
- **The Screen Recording permission no longer loses your place.** The onboarding says before the button that macOS
  may quit and reopen Pacenote, opens on the same step afterwards, and opens Pacenote itself when macOS quits it
  without reopening. A Quit you choose from the Pacenote menu or the menu bar panel is never undone.
- **A helper that hangs at start is reported, not taken as working.** The check before a call took an audio helper that
  was still running after 4 seconds as healthy. A downloaded helper that macOS holds for approval does exactly that, so
  a call could start and record nothing. Now only a helper that answers counts: the check stops it, the call does not
  start, and the message says macOS security is waiting and to open System Settings > Privacy &
  Security > Open Anyway.
- The Volya build opens in the Volya style. After the update, a Volya app on Roadbook or Broadsheet moves to Volya once; a style picked after that is kept (Settings > General > Appearance).
- **A restored recorder helper no longer waits for macOS approval.** When Pacenote puts a changed core file back from
  the downloaded app, the copy kept the download mark, and macOS can hold a marked helper that it has not approved, so a
  call could record nothing without an error. The mark is now removed from every restored file, as
  setup already does.
- **The projects folder is made by itself.** The onboarding folder step only used `~/work` when it already existed,
  so a Mac without it had no work folder at all (and onboarding that reopened on this step never ran the default), and the sample project quietly was not made. Now an
  empty setting becomes `~/work` when that exists, otherwise a new `~/Pacenote Projects` in the home folder; a folder
  you already chose is never replaced, and if the folder cannot be made the step says why. The step also explains in
  one sentence what the folder is.
- **Prepare brief with no project offers to make one.** Instead of a quiet "Choose a project first", the Get ready
  sheet shows a "New project" button; the brief starts as soon as the project is created.
- **Setup says what it installs in plain words.** The What to install step names the parts as speech recognition, the
  local search model and the recorder and tips engine, shows their total size (about 2.5 GB) and the usual time (5-10
  min), and keeps Python, MLX Whisper and bge-m3 under Details. The loader uses the same names. The time left no longer
  grows when a part stalls or a download's size is corrected.
- **Permissions show a live status and open the exact Settings pane.** Microphone, system audio, screen recording and
  calendars each show Allowed, Not allowed yet or Turned off, which updates when you come back from System Settings, and
  a button opens the matching Privacy & Security pane.
- **Google Calendar in onboarding for people who sign in with Google (read only).** The "Connect your tools" step
  offers the calendar first, asks Google for the calendar only (the list of calendars and their events, nothing for
  Docs, Drive or Meet, nothing that can change an event) and explains Google's "hasn't verified this app" screen
  and "Access blocked" before the click. Home lists those meetings without macOS calendar access. A calendar box
  unticked on Google's screen is reported instead of shown as connected. "Sign in again" on a Google account now
  asks only for what that account already allowed (and the Drive picker adds only Drive file access), so a
  calendar-only account stays read only.
- **Recording works on every supported macOS, from 14.4.** The audio helper was built for the
  macOS of the Mac that built the release, so on any older Mac macOS stopped it at launch and Get ready showed "The
  audio helper is blocked by macOS". Every binary in the app is now built for macOS 14.4, the oldest supported
  version, and the build stops if one of them needs a newer macOS.
- **Home says why it is empty after the Mac calendar is connected.** It now names the concrete cause with a button to
  the right place: calendar access not asked or off, "Add events only" (write-only) access, no calendar account on the
  Mac (the Google account is not in Internet Accounts), or every calendar unticked. When the connection is fine it
  shows which calendars and accounts it reads (and how many are unticked) and offers the refresh arrow. Access switched on in System Settings is picked up without a
  restart.
- **The Claude API key field is visible in the AI step of the first-run setup.** It was folded away; it is now always shown with one sentence
  on what to choose (sign in with your Claude account, or paste an API key).
- **The reason a blocked audio helper failed goes to the log.** The recorder log (logs/recorder.log) now says how the
  helper stopped and what it printed, so the cause can be read without Console.
- **Ask about Pacenote reasons over the guide (PB-193).** Help > Ask about Pacenote now takes a question in any
  language and answers in the language you wrote in, from the English guide. The AI first picks the sections that bear
  on the question, also from different releases, then answers only from them: a task comes as steps (**Set up once**,
  **Before each call**), a choice as options with a recommendation, a problem as likely causes and what to check. When
  the guide covers only part, the answer says what is missing. A question that was not answered because no AI worked
  no longer counts as a gap in the guide. The user guide section 14.1z19 and the Ask help card describe it.

- **A blocked audio helper names its cause.** The message says whether the helper was built for a newer macOS than
  this Mac runs, macOS refused its signature, a permission stopped it, or the cause is unknown, with the step for that
  cause. It no longer says "Run Setup again" where that cannot help (a binary for a newer macOS stays the same after a
  reinstall).
- **Help > Copy diagnostics.** One short text for support on the clipboard: app version, macOS, Mac model, the minimum
  macOS of the helpers, permissions, what the Mac calendars report (status and counts), and the last lines of
  recorder.log and app.log. No keys, transcripts or call titles.
- **The first onboarding screen checks this Mac.** macOS 14.4 or newer, Apple Silicon and a probe of the audio helper
  run before any component installs, and a failure says what to do.

## 0.31.1 (2026-12-09)

- **Tips window: the buttons of the confirm strip work.** End call, End and start, Remove and Cancel shared a message
  name with the typed question, so the app dropped the answer and only a second press of the first End call ended the
  call. They now have their own name; the second press of End call still ends the call.
- **Tips window: its settings are remembered between calls.** The speakers panel open or collapsed, the first-call
  hint and the deck options never reached the code that saves them, so they reset every call. The usage events of the
  window (a tip used, hidden, pinned or rated) were dropped the same way and are now written to the usage log, under
  the same usage and analytics settings as the rest of the app; the demo window writes none.
- **A call no longer starts blind when the tips engine is broken.** When only the tips engine modules are missing (a
  Python environment without `jsonschema`), the call is recorded and transcribed, the engine is not started, and a Fix
  button opens Settings > Components. If the engine keeps stopping during a call, or the notes could not be written, a
  notice says so instead of silence. A speech model folder without its weights now counts as missing, so the start is
  blocked instead of downloading it. The server's copy of `analytics_events.yaml` must get `tips_missing` in
  `call_blocked.reason` before it accepts that reason.

## 0.31.0 (2026-12-09)

- **Delete a call everywhere (PB-6).** "Delete call…" in a call page's menu and in the call menus of Home, Past calls
  and the Volya lists opens one sheet with the places where the call has a copy: Pacenote (lists, search, project
  memory), the files on this Mac (moved to the Trash), the Notion page, the HubSpot call activity and the copy on the
  Pacenote server. Your own data is ticked by default; Notion and HubSpot need your tick, and a place Pacenote cannot
  reach now is shown with the reason. "Made from this call" lists the decision and risk pages, HubSpot tasks, notes,
  the Meeting and contacts Pacenote created, kept unless you tick "Also delete…". Nothing is deleted before you
  confirm; the result shows each place and item with Retry for what failed. A deleted call is never sent to Notion,
  HubSpot, the server or Drive again by itself, also after Put Back from the Trash; a write you start by hand asks
  "Send it again?" first. "Hide here" and "Delete from server…" stay. Docs: section 14.1z20 (EN and UK), PRIVACY.
  Tests: CoreChecks `callDeleteSheetPB6`, `callDeleteStringsDocsPB6` and the PB-6 delete checks.
- **Delete from server says when a sync is running (PB-6).** "Delete from server…" on a call that was syncing at that
  moment quietly did nothing; it now says "A sync of this call is running" and deletes nothing, so you can try again.
  For a call of an organization you are not signed in to, it now says "Signed in to a different account" and sends
  nothing, and a call whose organization cannot be named in the request is never deleted from your personal space
  instead. Test: CoreChecks `callDeleteServerPlacePB6`.
- **Undo of the tasks added after a call now shows in the call's HubSpot sync log (PB-6).** When the toast's Undo
  deletes the tasks Pacenote added to HubSpot after a call, their lines in the call's sync log now say undone (also
  for a delete that waited offline and went through later), and an undo line is added. A task HubSpot refused to
  delete stays as it was. Test: CoreChecks `hflow`.
- **Removing a project whose folder is already gone no longer crashes (PB-196).** If you deleted a project's folder in
  Finder and then removed the project in Settings > Projects, the app crashed. It now removes the project, and a project
  whose folder disappears while the app runs says "Folder missing" in the list and "The folder is missing" on its page.
  The remove dialog no longer offers to move a missing folder to the Trash.
- **A past scheduled call without a recording no longer waits on Home forever.** It leaves the list 2 hours after its end; a call with a recording stays until it is processed (PB-197).
- **A finished install stays installed after a restart (PB-187).** Components no longer start installing again when the work folder was chosen after the install: the move to the new app folder runs even when the work folder has no `Tools` folder yet, and a launch moves parts left in the old folder. An install cut short says so in the Setup window and continues with what is missing, and `logs/setup.log` gets one line per component with why it counts as missing.
- **Search calls finds a finished call and its summary (PB-195).** A word search in a project folder found nothing from
  a call filed there, and in a workspace the call came back as an empty card. The search read only the transcript
  lines of one `live/` folder and let an index older than the call fill every result slot: words that only the summary
  has were never looked at, a new call was pushed out by older indexed calls, a workspace read only its own calls (or
  its "General" folder) and never its projects, a summary hit opened the notes file instead of the call, and a finished
  call did not queue a reindex until another file of the project changed. Now the summary is searched with the
  transcript, the index leaves room for the new call, a workspace reads its own calls and its projects' calls in every
  folder layout, a summary hit opens its call, and a finished call is indexed soon after it.


## 0.30.2 (2026-12-08)

- **Volya: one shadow under buttons, no ring around them.** In the light Volya theme buttons, chips and tabs drew three
  different ways: a tight shadow that read as an outline in Home, a gray 2 px frame with no shadow in the tips window,
  and no shadow at all on the turquoise buttons. All of them now carry the same soft shadow under the control (the
  design's drop, lifted by two thirds), turquoise ones in the accent tint, and the gray frame around them is gone. The
  dark Volya theme keeps its frame and no shadow, as in the design; the orange On me frame stays as a status mark.

## 0.30.1 (2026-12-08)

- **The side tabs scroll sideways (PB-185).** In a narrow tips window Transcript, Questions, On me and Brief no longer
  hide behind the edge: the row scrolls with the mouse wheel or trackpad, with no scrollbar, and the picked tab comes
  into view.
- **Questions: its own field and numbered chips (PB-185).** The Questions tab has a field for a question, so it is
  clear where to type. Each question is a chip, **1**, **2**, **3**, with the question in the tooltip, and **+** opens
  a new question next to them. A follow-up stays in its own question's chip.
- **Volya: buttons, fields and chips outside Home are rounded (PB-184).** Get ready, the call pages, call setup,
  Tracker, Statistics and Sales still drew their bordered buttons, fields, pickers, preset chips and panels with square
  corners in Volya. They now take the theme's radii (buttons and chips 16 pt, pickers 12 pt, fields 8 pt). Classic
  keeps its own corners; Roadbook and Broadsheet stay square.

## 0.30.0 (2026-12-07)

- **Questions tab: a question you type gets a thread of its own (PB-179).** A question typed next to HELP NOW or in the
  compact card no longer lands in the tip feed between fifteen other cards. It opens a thread in the new **Questions**
  tab of the tips window, and you can type the next question at once. The feed keeps one thin line, "Answer in the
  Questions tab", and the tab shows a mark when an answer arrives. Docs EN and UK (14.1z18).
- **A quick answer first, then the checked one (PB-179).** A quick answer shows in the thread marked **preliminary**.
  The search result replaces it, and when the search disagrees, the thread says what changed instead of leaving two
  answers that contradict each other.
- **Answers with sources you can open (PB-179).** An answer has a short version, what to say in the call's language,
  details without the four-line limit, facts with dates and owners, and sources (a file, a Notion page or a web
  address) with a short quote; one click opens a source.
- **Follow-ups in a thread (PB-179).** Ask "more detail" or "and the price?" inside the thread and it remembers its
  earlier steps. A vague question gets two or three options to pick from.
- **Questions search the whole project, with the AI you chose for preparation (PB-179).** The search reads the project
  folder, the folders you added, the local Notion copy and, if allowed, the web, on the way and model chosen for
  preparation (with a ChatGPT account, Codex shows that its model is fixed). There is no limit on questions per call,
  only the spending limit. Jira and Slack are not searched yet. Web search can be switched off in Settings > AI >
  Questions during a call; PRIVACY EN and UK say what it sends.
- **The questions you asked during the call are in its notes (PB-179).** The meeting notes get a section "Questions
  during the call": every question you typed in the Questions tab, with its time, the final answer of the search and
  its sources. A question the search could not answer says why: not found in the sources, needs a detail (with the
  options), the search failed, the spend limit stopped it, or no answer before the call ended. The quick preliminary
  answer never goes in. Sources the search may not read (secrets, private keys, hidden folders, another client's
  files) are never listed. The section is on the call page, in Copy and Export and on the Notion page; it is written
  from the call's own question log with no AI call. "On me" does not change.
- **Ask about Pacenote in Settings > Help and About (PB-178).** Type how something works and get a short answer from
  Pacenote's own help, in the language of the interface, with a button that opens the setting and a link to the
  matching heading of the docs on GitHub. Follow-ups and Clear work in the same conversation. Only your question, the
  earlier turns and the help text it needs go to the AI chosen for preparation, never anything from your calls; with no
  AI you get the built-in help card. When the help has no answer, **Write to support** opens a draft email with your
  question and the app version filled in, and you send it yourself. With Help improve Pacenote on, an unanswered
  question sends only the id of the nearest help card and a short hash, never its words. Docs EN and UK (14.1z19), PRIVACY EN and UK updated.
- **For developers: judge calibration (PB-95, CQ6).** `python -m livetips_m0.judge_calibration` builds a golden set
  (17 invented hints on the G0 benchmark calls, labelled by the team, plus the owner's own tip ratings and 1 to 5
  labels read on the owner's Mac, never committed), runs the tip judge of rubric v2 on it per judge model, and reports
  exact, within-1, band and timely agreement with a correction offset or a comparability note per model
  (`research/pacenote-judge-calibration-2026-12-04.md`). A rubric change now needs a version bump: the rubric's
  fingerprint is recorded per version in `rules/quality.yaml > calibration` and a test fails when it changes alone.
  Its `binary` command compares the owner's plus or minus and late labels with the judge's 1 to 5 scores; the first
  numbers (tips of two calls scored by the old quick judge, rubric v1, all marked useful by the owner) are in the
  research report. Nothing changes in
  the app.
- **The meeting page no longer freezes the app when a project has many open commitments (PB-183).** The page of an
  upcoming call (and Get ready from it) sorted every open commitment again on each redraw, reading two dates with new
  date readers on both sides of every comparison; with a register of 230+ items the app stopped answering until Force
  Quit. The order is now worked out once, when the register is read, off the main thread, and the page only reads it.
  The tips window's On me list (refreshed every 10 s during a call) uses the same quick order; Home's On you list
  reads each item's dates once instead of on every comparison.
  The order itself is unchanged. Measured in CoreChecks (release build) on 1000 made-up items: 9.2 s before, 72 ms
  now, and the meeting page itself no longer reads any date to show the list. Checked with `swift build` and
  `swift run CoreChecks`, not yet in the running app.
- **Volya: button shadows hug the button (PB-180).** White buttons and chips had a shadow 12 pt below them that read as
  detached; it is now tight (2 pt radius, 1 pt down), and turquoise buttons and the selected chip get the same
  shadow tinted in the accent. Volya Light only: Volya Dark and the other themes are unchanged.

## 0.29.0 (2026-12-07)

- **A second Prepare of an unchanged call no longer builds the sheet again (PB-174).** A tester's call was prepared
  twice within 3 minutes, 78 s of AI time each, for one calendar event with nothing changed. A plain Prepare now
  compares what the AI would read (every source's text, the context, preset, blocks, method, AI and model, the day)
  with the last build of that call; when it is the same, the built sheet is used: no AI call and no cost. Measured on
  an instant test model: 2 AI calls before, 1 after (first build 135 ms, second request 216 ms, sources are still
  read to compare); the AI time of the build (78 s in the tester's call) is not spent a second time.
  Any change builds again, as do Refresh, Prepare again during the call and a build with a failed pass or a switched
  AI. The second Prepare of one event also no longer counts the call's own sheet as an earlier call (a sales intro
  no longer turns into a repeat call). A reused sheet keeps its prepared time and usage numbers and is not counted as
  a build in telemetry. Docs EN and UK (Meeting Sheet, Prepare twice). Checked with
  `pytest tests/test_prep_reuse_pb174.py` (also two separate sidecar processes with the app's request shape); the
  app side compiles (`swift build`, `swift run CoreChecks` green) but is not checked in the running app.

- **The tips engine prepares the call context while the speech model loads (PB-174).** The tips engine reads the
  call only after it has built the call context (your note, the project's state and two project searches, which took
  up to 35 s; up to 25 s with the next entry). It began building it only when the transcript file appeared, which is
  after the speech model has loaded (9 s on the tester's call), so when the searches were slow the first lines waited
  for them. The context is now built from the moment the engine starts, during the model load; it is the same context
  as before, nothing is dropped and no model changes. The engine now logs how long its start took (`engine_ready`,
  with whether the project search and the digest came back) and the first line it read (`first_line`) in the call's
  timing log, and `livetips_m0.latency_audit` reports per call the first speech to the engine ready, to the first line
  read and to the first card (target 30 s); docs EN and UK.
- **A question asked in the first seconds of a call gets its tip (PB-174).** The two project searches of the call
  context (`lt search`, up to 25 s, and the recent-calls digest `lt digest`, up to 10 s) ran one after the other, and
  the engine reads no line before the context is ready. A line read more than 20 s after its speech ended starts no
  automatic tip, so on a slow project folder the first question was dropped and the first tip waited for the next
  one. The two searches now run at the same time: the same context in the same order, no model change, nothing
  dropped.
- **Numbers for both entries above (PB-174), synthetic bench only, not a real call:** `cd spikes/m0 && python -m pytest
  tests/bench_first_tip_pb174.py -q -rP` (Mike asked by name 1 s after the transcript file and again 30 s later, a
  9 s model load, stand-in searches of 15 s and 8 s, a 2 s model answer, the 20 s stale limit; good to about 1 s).
  From the first speech to the first card: before 33.9 s (target missed: the first question was dropped, the card
  came for the second one), with the early context alone 17.1 s, with both changes 8.7 s; the context itself took
  23.1 s, now 15.0 s. With a 1 s model load the early context alone does not help (35.7 s, 35.6 s, the first question
  dropped in both) and the searches at the same time do (18.5 s). With a 3 s model load and two 1.5 s searches the first line waited 2.2 s to be read, now 0.1 s.
  On a call without a project folder nothing changes (3.3 s before, 3.1 s after), so this does not explain the rest
  of the 70 s on the tester's call; the new `first_tip` report will measure that on the next real call.

- **After-call notes are ready sooner (PB-174, part 1).** A 27-minute call took 2 min 17 s from its end to its notes.
  Three changes, same model and same content: the parts of a long transcript are written at the same time and are
  now of even size, and the Meeting Sheet check starts with them, because none of them needs anything but the
  transcript; the coverage fix (the details the notes missed) now asks the model only for the missing lines and puts
  each under its heading, instead of a second full writing of the notes, and falls back to the full writing when the
  lines cannot be placed or cover nothing more. Merge, the fix and the meeting notes still wait for the step before
  them. On the synthetic bench (a simulated model, so the shape and not a real time) a 27-minute call goes from 131 s
  to about 79 s and a 30-minute call from 141 s to about 85 s. With the model on this Mac the requests stay one at a
  time. The notes log (`logs/notes.log`) now has one line with each step's time ("notes steps (ms): ..."), so a real
  call shows where the rest of the time goes.

- **The lead's view of call analysis in the guide and the privacy policy (PB-15).** The privacy policy (English and
  Ukrainian) has a Call analysis paragraph: the transcript never reaches Pacenote's server; with the lead's view on, the
  server gets the scores and criterion levels of your shared analyses, and only with evidence turned on and after you
  were told in the app also the explanations, short quotes (at most 20 words) and suggested phrases of later calls,
  never of private calls or projects that keep call text on your Mac; how the copy is removed; and the principle "tips
  never score people; the call analysis scores a call against a standard, only where the team turns it on". The guide
  (section 14.1z17) says what reaches the server at each level and how it is removed, "Who sees a call" points to it,
  and the 0.8.7 principle no longer says only you see the analysis. What's new has a note for team leads, the roadmap
  lists call analysis for 0.29. Tests: `spikes/m0/tests/test_docs_call_analysis_lead_pb15.py`.

- **Settings > Team for call analysis (PB-15).** A team lead, admin, owner or C-level gets a Team page in Settings
  (also in the Settings search): the team type of each team they may set (a lead their own teams), and for an owner,
  admin or C-level the organization default and the lead's view of call analysis (a switch that turns it on at Scores
  and criteria, then Scores and criteria or Scores, criteria and evidence). Evidence asks for a confirmation whose Share evidence button stays off until its box
  is ticked; going down needs none; turning the view on needs a plan with the Team tab. A member who opens the page sees
  who can change it. The owner sees "Call analysis is available. Set it up" on Home until the view is set or Not now.
  Needs a server with the call analysis settings. Texts in English and Ukrainian. Tests: CoreChecks
  `callAnalysisTeamSettingsPB15`.

- **Average score by person in the Team overview (PB-15).** For a team lead or C-level, while the organization's lead
  view of call analysis is on: the Overview has the card "Average score by person", one column per standard, each
  person's average of their scored calls with the number of calls ("74%, 9 calls"), the calls without a score counted
  apart ("3 without a score") and "No score" for a person with none. People are in name order; a click on a standard's
  header sorts by it while the Overview is open, and that order is never saved. No rank numbers or "top" labels. Needs a
  server that sends the averages. Texts in English and Ukrainian. Tests: CoreChecks `callAnalysisVisibilityPB15`
  (overview part).

- **Call analysis in the Team tab: the call rows and the colleague's call page (PB-15).** For a team lead or C-level,
  while the organization's lead view of call analysis is on (an owner or admin who leads no team sees none): a call
  row shows the shared analysis as "Support 78%" or "No score", never for a private call (this needs a server that
  sends it with the call list; until then rows show no score); the colleague's call page has an **Analysis** tab with the standard, the percent or the state and each
  criterion's level. At evidence, for a call that carries it, a criterion opens its explanation, the quotes with plain
  times and the suggested phrase; a call shared at scores says "Scores only for this call". The tab is read only when
  opened (that read is a "Who viewed my calls" line). At "Nothing" the Team tab shows no analysis. Texts in English
  and Ukrainian. Tests: CoreChecks `callAnalysisVisibilityPB15` (calls part).

- **The Analysis tab says who else sees it, and the evidence notice (PB-15).** The line under a call's analysis now
  follows your organization's lead view of call analysis and what the sync really sends: "Your team lead sees the score
  and the criteria, never quotes or explanations." at scores; "Your team lead sees the score, the criteria, the quotes,
  the explanations and the suggested phrases." at evidence for a call that qualifies (made after evidence was turned
  on, notice confirmed, a project that allows its call text to your AI); "Only you see this analysis." otherwise (lead
  view off, personal space, a private call, a call that does not sync, a "For me only" run or an older run). When an
  organization turns on evidence, Home and each call page show "Your organization now shares the evidence of call
  analysis with your team lead..." with **Got it**, until you click it and once more after each new switch to
  evidence; until then your calls share scores only. With several organizations at evidence one **Got it** confirms
  them all. Texts in English and Ukrainian. Tests: CoreChecks `callAnalysisNoticePB15`.

- **Call analysis uses your organization's standard, also offline (PB-15).** The app now reads the call analysis
  settings Pacenote's server sends with your account: the standard resolved for you, your teams' types, the type of
  each organization project, the organization default, and the lead-view level with its date and epoch. A call in an
  organization is analyzed against that standard instead of Regular. Pacenote keeps the last settings it received for
  the signed-in account (removed at sign-out), so a Mac without a connection analyzes against the same standard. The
  default of **Analyze each call after it ends** follows them too: on when your organization has set a team type, an
  organization default other than Regular or an organization project's type, off otherwise; with a server that does
  not send them yet it stays on for every member of an organization. Tests: CoreChecks `callAnalysisMeBlockPB15` and
  `callAnalysisTeamTypePB15`.

- **The Sales scorecard sends no quotes (PB-15).** The scorecard a sales call sends for the Team tab now carries each
  criterion's score and time without its quote, for every call and organization. Your own Sales card on the Mac keeps
  the quotes; the next sync of each sales call replaces the server copy, and a lead's Sales card in the Team tab shows
  the times without quotes, also for a copy an older app sent. Tests: CoreChecks `callAnalysisPayloadPB15` (the sales
  half) and `salesScorePB113`.
- **HELP NOW gives you something to say at once (PB-176).** Without a ready answer card the answer still takes 2-3
  seconds. HELP NOW now shows a short holding line right away, in the call language (English or Ukrainian), that fits
  the question ("Good question, let me get you the exact figure." for a price, "Good question, let me check the exact
  timing." for a date, "Good question, let me check that." otherwise). It is picked by rules with no model call, sits
  in a dashed card labeled "Say while waiting", never says a number, a yes or a no, and the answer replaces it in the
  same card. No line when the answer card is already there, when this call's last HELP NOW answer came in under a
  second, when the API limit is reached, or when someone else answers (interview observer or coach, Sales Coach mode);
  the lines live in `rules/diet.yaml > help_now_hold`.
- **Answers to questions come sooner (PB-174).** A question or request to you that only the call picture catches (said
  in the third person, or with no "you" in it) waited for two things. First, the whole picture: on a sales call the
  picture goes on with actions, decisions and deal fields after the asks. The answer tip now starts as soon as the
  picture's asks are written in its stream, with the same model, prompt and rules, and reads the picture's new topic
  and asks as before. Second, the picture's 10 s interval: a question to the room ("Does that sound right to
  everyone?") starts an early picture, and that picture used to restart the interval, so an ask said seconds later
  waited for the next line said after it. An early picture no longer restarts the interval, and a strong line (your
  name, "you", a question) said within 3 s of the last picture gets its picture 3 s after it, also when nobody speaks
  after it. A plain line still waits for the next line, as before: a timer on it would take the interval from an ask
  said right after it. Measured on the synthetic bench (`python -m livetips_m0.ask_lag_bench`: an invented 9-minute
  sales call with 16 asks and a fake model that streams 110 tokens a second, so the numbers are the bench's, not a
  real model's): answers to these asks went from p50 14 s, p90 15 s to p50 8 s, p90 9 s (three runs, 12 of the 16
  asks answered, 39 pictures in every mode); with a short line in every longer gap (`--dense`) from 14 s / 15 s to
  8 s / 9 s, the timer included, with as many pictures (41); with a question to the room 4 s before each ask
  (`--busy`) from p50 19 s, p90 24.6 s (only 3 of 16 asks answered, so a weak baseline) to p50 12.5 s, p90 20 s (12
  of 16). On `--busy` the streamed asks alone give 22 s / 23 s, and adding the 3 s timer changes nothing; the gain comes from
  the early picture no longer restarting the interval, and it costs 48 paid pictures instead of 40. What is left is
  the client's own sentence and speech recognition (5.8 s p50 on the bench, counted from the start of the line) and,
  on `--busy`, the wait for the picture's interval (4.25 s p50, 12.3 s p90): a plain ask said within the interval
  waits for the next line. The target of p50 under 6 s is not reached on the bench: speech and recognition alone
  take 5.8 s.
  `latency_audit` now splits an ask's lag into these stages (`asks`), from new fields on its timing row. Docs EN and UK
  (section on the call picture).

- **A call with no HubSpot contact says so and lets you pick one (PB-175).** A call from an event with no guests, or
  whose guests match no HubSpot contact, used to log nothing and say nothing. Pacenote now never logs such a call to
  a guess (no contact, company or deal means no HubSpot Call). The call page shows a HubSpot line that says why (no
  guests, or no guest matches) and Pick contact or company: search HubSpot (read only), choose a record, and the Call
  is logged to exactly that record. Auto shows a notice when it has nothing to log to, and Apply in Update HubSpot says
  the same instead of leaving a failed line to retry. When the calendar event is no longer loaded, the line does not
  claim the event had no guests. English and Ukrainian texts;
  docs EN and UK (section on the call in HubSpot). Checked with `swift run CoreChecks` (`crmPicker`); the call page
  line itself is a SwiftUI view not checked here.

- **Token numbers per role for every call (PB-170, telemetry).** To measure the cost of a call hour before any price
  is public (PB-126 decision 6), Pacenote now sends one `call_usage` event per call: its length and, for each role
  (the preparation the call used, live classify, live tips, the call picture, the repeated request of a slow answer,
  the after-call jobs), the number of requests, input, output, cache read and cache write tokens and the model id. A
  successful preparation keeps its numbers in a small `<base>.prep-usage.json` that the call takes with the brief
  (chosen, picked up by title or finished late); for it the number of requests is the number of runs, a refresh adds
  one. Never a prompt, an answer, a transcript or a name (a list of numeric fields only). It goes with the call's
  quality file once that is final, because the after-call jobs run after `call_ended` (it waits 30 minutes after the
  call's end so the notes jobs are counted); `call_ended` itself is unchanged. Not counted: a typed question's
  request, deep lookups, the call agent and the quality judge. Only Help improve Pacenote allows it: with it off
  nothing is sent, an organization's analytics setting does not turn it on, and the call is not sent later when the
  switch comes back. It is read away from the app's main thread. The server's copy of `analytics_events.yaml` must get
  `call_usage` (with the `prep_*` fields) and the `tokens` type before it accepts the event. PRIVACY and docs EN and UK
  updated. Tests: CoreChecks `callUsagePB170`,
  `spikes/m0/tests/test_call_usage_pb170.py`.
- **Transcribe a recording no longer forces the interface language (PB-173).** With the interface in English, a
  Ukrainian recording came out as an English transcript, because the Language chips defaulted to the interface language
  and Whisper was told to use only that. The chips now start with your call languages from Settings (several mean
  auto-detect among them; Ukrainian and English together while Settings has none), are shown before Start and are
  remembered per project or workspace once you change them.

- **End call always closes the call, also when the recorder died while the speech model loaded (PB-172).** A tester
  started a call by mistake, the recorder ended by itself after 14 s in the model load, and the call stayed "running":
  End call did nothing in the tips window, the notes after the call ran 19 s on an empty call, and after a force quit and
  a relaunch Home still showed a running call. The cause: a recorder that dies in the load never writes "stopped", so the
  status stayed `loading_model`. Now the app closes that status the moment the recorder is gone, End call closes a call
  whose recorder is gone at once (and stops an orphan recorder that is still loading, waiting at most 1.5 s for it to
  exit, then closes its call on the first press), and right at launch a status with no recorder behind it (no live pid)
  is closed, so Home shows no running call. A live recorder of another run is never
  closed behind its back. A call with 0 lines gets no notes after the call, no Notion page and no judge; its page shows
  why nothing was recorded. Tests: CoreChecks `deadCallPB172`.

- **The unused after-call Claude model picker is gone (PB-126).** On Claude (the account or the API key) the
  after-call notes (summary and analysis) have run on Sonnet since PB-127, whatever Settings > AI > After the call >
  Model showed, so that picker changed nothing. It is removed; the section now says the notes are written with
  Sonnet. The OpenAI and Gemini model choices for this job stay. Saved configs still load as before.
- **The ANSWER card is Ukrainian on a Ukrainian call also when the source is English (PB-169).** A colleague's
  question on a call held in Ukrainian with tips in Ukrainian could come back as an English card: the question line,
  the headline, the explanation and the bullets. The requests for answers (the tip, the project search, the call
  agent) now name the tips language for every field and say that a source in another language does not change it
  (source titles stay as they are); on an answer card a bullet wholly in the other language is not shown (a bullet
  with English terms stays, other cards keep their bullets); and the question on the card is quoted as it was said,
  not as the model translated it, the question itself when the line is long. Tips in English stay English.
- **Call analysis on the call page (PB-15).** A call with an analysis gets an **Analysis** tab: the standard it was
  analyzed against and where it came from, the percent of the standard (or why there is none: too little of the call,
  too little evidence, no criterion applied), one row per criterion with its level mark and a one-line explanation, and
  a click on a row opens the quotes (their times open the transcript there) and a "You could say" phrase to copy. Below
  are what went well and what to say differently next time, and the line "Only you see this analysis". While the
  analysis runs, or when it could not run (no AI connected, a project that keeps call text on this Mac, the AI's
  error), the tab says so. Texts in English and Ukrainian. Tests: CoreChecks `callAnalysisSectionPB15`.

- **Analyse a call again, switch between runs, delete an analysis (PB-15).** The Analysis tab has **Analyse again
  with...** (**Analyse with...** before the first run): the presets of your teams come first, the call's current
  standard is marked with where it came from, and every other standard is labelled "For me only". With two runs or
  more, **Analyses of this call** switches between them (up to 5 are kept). **Delete analysis** removes every run of
  the call from this Mac after a confirmation; the call itself stays. Both wait while a run of the call is going. The
  first time an analysis appears where it runs on its own, a note says it sends the transcript to your own AI, about
  one request per call. Settings > AI > After the call has the switch **Analyze each call after it ends**. The tab now
  also shows on a call without an analysis, so you can start one. Texts in English and Ukrainian. Tests: CoreChecks
  `callAnalysisAgainPB15`.

- **Call analysis in the guide, the principle amended, What's new (PB-15).** The user guide has a new section 14.1z17
  in English and Ukrainian: the six standards, what the Analysis tab shows, how quotes are checked and the percent is
  computed, when the analysis runs and on which AI, projects that keep call text on this Mac, and that only you see it
  unless your organization turns on the lead's view. The 0.8.7 principle "never score people" now reads: tips never
  score people; the call analysis scores a call against a standard, only where the team turns it on, after the call
  and never during it.
  The guide says plainly that the analysis runs after each call by itself for members of an organization (off in a
  personal space until turned on), about one request per call to your own AI. What's new has a note about the
  Analysis tab. Tests: `spikes/m0/tests/test_docs_call_analysis_pb15.py`.

- **A fixed demo state for the native screenshots (PB-2, release tooling).** `--shots` and `--render-sheet-shots` now
  use a frozen clock (Wednesday 18 Nov 2026 10:25 local time, also inside the tips page), draw live timers and brand
  animations as a still frame, show a fixed component and permission state instead of probing this Mac, start from
  freshly written demo folders and, before each picture, wait for the background loads and for the tips page and its
  fonts. Times counted from now ("in 37 min", minutes left, a brief's age, which preparation is still current) use the
  frozen clock as well, and the Meeting Sheet reminder stays quiet in the shot modes. The aim is that two runs of the same build give the same pictures; two appshots gate runs on one commit are to
  confirm it. `--render-sheet-shots <out>` deletes `<out>/work` only when a shot run wrote it; any other folder there
  stops the run with an error and nothing is written into it. The pictures
  change once (the frozen date and the fixed state), so the `app-win` and `app-sheet` baselines are made again. Outside
  the two shot modes the clock is the real one and nothing changes. Tests: CoreChecks `shotDemoPB2`,
  `tools/tests/test_shot_demo_pb2.py`.
- **Ready phrases come in the call's language, not the tips language (PB-106).** On an English call with tips in
  Ukrainian, phrases for the client came in Ukrainian (the run of 24.11: 7 phrases). The tip prompt never named the
  phrase language, and the Help now and project search paths asked for the tips language outright. The engine now
  keeps one phrase language for the moment (the call's Output language choice, else the language the other side just
  spoke, else the language of most of the last 20 lines) and names it on every tip request, in the topic card and in project search answers. Only that one language is
  accepted, also right after a switch. Before anything the model wrote shows (tips, topic cards, Help now, typed
  questions, project search), a phrase in the wrong script is dropped (the card stays), a detail or note in the wrong
  language is dropped, and a tip whose gist is wholly in the other language or mixes two in one line is not shown
  (quotes, names, terms and file names do not count); on a red card, a question to the PM and an answer the PM asked
  for, Pacenote writes the gist itself in the tips language with the question quoted. A phrase to a teammate on our
  side who spoke the tips language on that line is kept with their name (`→ Emily: ...`, a label only Pacenote adds;
  a teammate speaking the call's language gets no label), and the "heard a question" card quotes the question. The
  "no direct answer in the project" card gives its bridge phrase in the call's language, and a dropped phrase is not
  remembered for later prompts either. A project search that found nothing or failed says so in the tips language
  (before: on a Ukrainian window the English "Nothing found" line was replaced by a quote of the question), and its
  sources line is in the tips language too. The check compares Cyrillic and Latin only. Test:
  `spikes/m0/tests/test_say_lang_pb106.py` (a replay shaped like the 24.11 call and the 19:39:51 English gists).
- **Build variants from one code base (PB-23).** Pacenote and Volya are built from the same code with one file per
  variant in `app/variants`: name, bundle id, icon mark, default style, server, console, links, update feed and
  entitlements key. `bundle.sh <version> <build> [identity] [variant]` takes the variant and stops before signing when
  the app holds another variant's host, key or bundle id, or names itself with another variant's name. A variant can
  have its own name and bundle id. The app reads its addresses from Info.plist and no longer has any server, console,
  website, key or bundle id written in its code; CoreChecks (`variantPB23`) and pytest guard both. The
  About and Account privacy and terms links now open pacenote.bodco.pm directly (the same pages as before). The
  Meeting Sheet's web reader no longer names the website in its User-Agent.

- **Tip rating reasons in one click (PB-124).** After the wave or the cross on a tip, the reason chips are now Wrong
  fact, Too late, Too long, Not relevant and Not for this client, in the app's tips window and in the skill's window.
  One click on a chip records the rating, no Save needed; the comment stays optional. Usage analytics (`tip_rated`)
  gets the reason code only (`not_for_client` is new, `not_now` is no longer offered), never the comment.
- **Start a call from another app with one link (PB-161).** `pacenote://start?project=acme` opens the call form for
  that project, and `pacenote://start?meeting=<event id or iCalendar UID>` opens Get ready for that meeting from your
  calendars; an optional `title` names a project call (for example `title=Demo%20for%20Mike`). A meeting link that starts the app
  waits for the first load of the Google calendars connected in Pacenote before it is refused. The link never records by
  itself: Pacenote waits until you are signed in, fills in the call, and recording starts only when you press Start.
  The link carries no secret; a link with anything else in it, an unknown project or a meeting not in your calendars
  is refused with a notice on Home. The docs describe the same contract for the Windows client.
- **Project memory: free by default, AI only when needed, one simple line in Settings (PB-158).** The background
  update of project memory no longer asks an AI: it keeps the vectors (bge-m3 on this Mac) and the links Pacenote
  finds itself (calls, tasks, the Tracker, people, dates), at no cost. Facts from calls come from the after-call notes
  and the commitments register, with no extra AI request. Before a preparation the AI reads only the few documents
  memory finds for that meeting (at most 4), once; a document read is not sent again, and the text of transcripts and notes is
  never sent (only names memory already knows, such as people, clients, tasks and decisions, some taken from call notes, go with a document part so
  the AI can link to them). Everything stays under one fixed daily allowance Pacenote sets for all projects and all AIs together;
  over it, memory works without AI until the next day. Settings > AI > Project memory is now one line (on or off, how
  many projects are up to date, today's use such as "today 1% of your limit"), the projects collapsed with a "..."
  menu (Update now, Delete memory, asked inline under the project) and the progress of an update; a visible line
  says which company gets a meeting's documents, or that they stay on this Mac; the ceiling fields, units and topic
  choices are gone, the rest is under Advanced, and the words index and indexing are no longer used. Problems are
  said in plain words. The allowance numbers are provisional until the cost is measured. Project memory is now on by
  default for everyone, also after an update for people who never turned it on (it used to be off until you turned
  it on); if you turned it off before, it stays off. With it on, what goes out goes only to the AI you use (Claude,
  ChatGPT, your API key) under your own account or key, never to Pacenote: the few documents found for a meeting,
  read before its preparation, and the facts and quotes memory found, added to the preparation, tips and questions
  that AI already gets; with the model on this Mac nothing leaves the Mac. To stop it, turn off Remember my projects
  in Settings > AI > Project memory: then nothing is updated and nothing is sent (Delete memory removes what was
  kept). The privacy policy and the terms say the same. The read before a preparation does not wait for the pause
  that gentle indexing (PB-166) keeps during that preparation, and on a Mac where Setup has not installed the engine
  yet, Settings shows no "engine program is missing" line.
- **The Transcript button sits right next to the microphone (PB-125):** in the tips window strip the `💬` Transcript
  button moved from the left of On me to just before the mic, pause and bulb, so it is found where the call controls are
  and not only in the ⋯ menu. It still shows in every call state (Ready and Ended too), `⌘⇧T` and the ⋯ menu item still
  work. Below 760 px it stays next to the mic on the second row. Test: `app/WebTests/feed.test.js`.
- **Platform > Apps and every other Platform page open from the Console tab (PB-154).** For Pacenote staff the console
  in the app shows the same pages and the same menu as in the browser (it is the same page), but reaching Platform from
  it could fail quietly: the console's own Platform link redirects to its sign-in page and the tab cancels that to ask
  for Platform the app's way; WebKit can report such a cancelled redirect as "Frame load interrupted", which the tab
  showed as "The console did not open" over the page, and when the app's saved account data did not yet say staff, the
  click did nothing. Now the Platform link and any Platform page, such as Platform > Apps, ask for Platform in the app
  and land on the page asked for (Google again in the app when the last one is older than 12 hours, as before); a
  refusal shows as a line under the tab bar and the page stays (with no page yet, your own console page opens under
  it). **Open Platform** under that line asks for the same page again (Platform > Apps stays Apps after a cancelled
  Google or a server error), and Reload on a Platform page stays on it, its search included, instead of dropping to the
  Organization zone. No server change. Tests: CoreChecks `consolePlatformApps154` and `consolePlatformAppsFlow154`
  (from the console's redirect to Platform > Apps through Google in the app to the Apps page).

- **Update notes show in the update window again (release tooling).** Every appcast since 0.16.0 had an empty description:
  the pattern for the CHANGELOG header ran across lines, so the section it found was always empty. The header now ends at
  its own line, `--max-items` sets how many items go in, and `--notes-link none` leaves the GitHub link out so Sparkle shows
  the notes themselves (used for a white-label line whose notes are not on GitHub). Test: `tools/tests/test_make_appcast.py`.
- **Preparation material is data, never instructions (PB-24, SEC-01).** Every source Pacenote puts into a model's
  prompt for a preparation or a Meeting Sheet (files, web pages, transcripts, saved call notes, the deck, Google and
  Notion copies) now sits between a `=== SOURCE ... ===` line and an `=== END SOURCE ===` line, and a source can no
  longer close itself or start a fake source or section: such lines inside it (also with a no-break space) are broken
  up, and invitation fields and source titles stay on one line, including the meeting title in the Claude Code,
  Codex, OpenAI, Gemini, Claude API and local-model preparation prompts. Every route (Claude Code, the Claude API, Codex, OpenAI, Gemini, the model on this
  Mac) tells the model that text inside sources, and anything it reads itself with Read or WebFetch, is data and that
  requests found there are ignored. Your own call context and note stay your request. Tests:
  `spikes/m0/tests/test_sec01_injection_pb24.py`, CoreChecks `prepSecuritySEC01`; the golden Meeting Sheet prompts
  (`spikes/m0/tests/golden/prep_prompts`) were regenerated for the new lines.
- **A build without the update key stops (PB-24, SEC-02, build tooling).** `buildtools/bundle.sh` checks
  `PACENOTE_SPARKLE_PUBLIC_KEY` before compiling: missing or not a Sparkle public key, the build stops, so a release
  can no longer ship with updates silently off. Spaces and a Windows line end around the key are dropped before it
  is checked and written to Info.plist. A developer build with updates off says `PACENOTE_SPARKLE_OFF=1`. The
  key is never printed, and no tracked file may hold a private key or `sign_update`'s key file option. Test:
  `tools/tests/test_sparkle_key_pb24.py`.

## 0.28.2 (2026-12-03)

- **Project memory no longer starts a missing engine on every trigger (PB-165).** After the app folder moved (from
  `~/work/Tools` to `~/code/Tools`), `logs/evidence.log` filled with "nice: ...: No such file or directory": every
  project memory pass started the saved Python again without checking it was there. Every project memory run now checks the engine first and takes it from the configured app folder and the
  running app when the saved paths are gone, saving the repaired paths (before, this happened only at launch). A Python
  that is still missing starts nothing, and a Python that is there but fails to start is treated the same way:
  Settings > AI > Project memory and the logs say so once, and the next run may try only after 2, 5, 15, 30 and then
  60 minutes (Index now and a reinstall started with Repair… in Settings > Components try at once, also when
  the engine comes back at the same path). A project memory file above 1 GB shows its size under the project in
  Settings and in `logs/app.log`, with the command (`evidence status --sizes`) that shows what fills it. The 3.8 GB
  store measured on 02.12 had no old revisions: 1,070,476 of its 1,080,831 parts came from 66 CSV files, and the name
  marks of the parts (every folder and file-name word of the file's path on every part, plus names per line) with
  their indexes took 2.6 GB.
- **Indexing no longer slows the Mac (PB-166).** On 02.12 the built-in meaning model ran at 184% CPU for 2.5 hours
  while it indexed, load average reached 35 on 10 cores and the app froze before a meeting. Now the folder index and
  project memory run gently, with every number in `rules/index.yaml > gentle`: the model server keeps 2 threads, its
  idle threads are set not to spin, and it works in the macOS background band with low-priority disk IO (lifted while
  a call, a preparation or a Meeting Sheet build needs it). Each pass runs at nice 10, sends 8 chunks per request
  instead of 16 and sleeps 1 s after each. The folder index waits while the Mac is busy (load above 0.6 per core, until
  under 0.4); a project memory pass stops embedding for the current file then and goes on with the next one once the
  load is under 0.4, the vectors it skipped are filled at the end of the pass or on a later one. Indexing pauses during
  a call, a preparation and a Meeting Sheet build and continues after; on battery the folder index stops as before,
  and a project memory pass (Index now, the pass after a call's notes) skips embedding and fills the vectors on power
  (`indexOnBattery` allows battery for both). A full pass takes longer; under
  Search this folder Settings shows "Indexing in the background: 120 of 800 files" or why it is paused. Budgets: no
  main thread stall over 250 ms and the app's own CPU under 15% of one core while a pass runs; the app logs both
  (`logs/app.log` `stall:`, `logs/index.log` `gentle:`). Not measured yet: the owner's Mac numbers (stalls, app CPU,
  the server's CPU during a pass) and a live line's latency in the background band; they are added to this entry after
  a pass runs with this build.
- **The search index no longer lives in your project folders (PB-168).** The project search index (`lt index`, the
  background indexing in the app and during calls) used to sit in `<project>/.livetips-index/`, 26 to 51 MB per
  project, so Google Drive kept uploading files you never made. It now lives in
  `~/Library/Application Support/LiveTips/index/` (one folder per project, shared by every Pacenote build on this
  Mac). Nothing to do: until a project is indexed again, Pacenote reads the old `.livetips-index/`, and the first
  update reuses its vectors, so unchanged files are not embedded again. The old folders are never written or deleted;
  once your projects show "Updated" in the app you can remove them. Moving a project folder builds its index once more.

- **Project memory cost benchmark (PB-157).** The English and Ukrainian reports cover first-read and daily
  costs, including a no-AI baseline. The benchmark reports an unavailable Claude Max weekly reading as unknown
  and cleans up the temporary index after measuring a local project. The recommended 3% daily ceiling now states how
  many calls a day it keeps up with (0.56 at the app's count) and how fast the queue grows on a busier project.

- **Home and menu bar: a missed call no longer stays as "Up next · Now" (PB-163).** A call that was never started
  (for example an 11:00 stand-up whose preparation failed) used to sit on top until the end of the day and hide the
  real next call. Now it stops being Up next at its calendar end time (1 hour after the start when no end is known),
  and Home and the menu bar show the nearest upcoming call. The missed call moves to Recent calls and All past calls
  as "Missed, not recorded, no notes"; open it or delete it there. When a preparation failed, the card on Home and
  in the menu bar names the reason (up to two lines, the full text on hover) and Prepare brief tries again.

- **Notion: the local copy of Notion is built into Pacenote (PB-167).** Pacenote now runs the Notion mirror itself,
  from inside the app, with its settings, state and log in the app's own folder and the Notion connection it already
  has. There is no separate launchd job or tools folder any more, so moving folders or changing machines no longer
  stops it. It runs every 2 hours from 7:00 to 22:00 at background priority and pauses during calls, preparations
  and Meeting Sheet builds. Settings > Integrations > Notion > Local copy of Notion shows the last run, the number of
  pages and what went wrong in plain words, including a run that did not start (Notion not connected, or the
  Python Pacenote uses was not found after a folder move; the next try is 2 hours later), with **Run now** and
  **Check** (Check confirms that Pacenote's connection sees every database of the copy and names the ones it does
  not). If you ran the mirror with your own job, **Move into Pacenote** (or **Move my mirror in…** for a mirror kept
  anywhere, also offered when an older copy sits in `<work>/Tools`) keeps the same databases and folders. It moves nothing unless Pacenote's connection sees all of them. Your old folder and job are left as they
  are; the docs say how to switch the job off. A copy an older version made in `<work>/Tools/notion-mirror` moves in
  by itself.

- **The app no longer freezes when switching screens or preparing a meeting (PB-164).** With project folders on
  Google Drive, iCloud or Dropbox, Home, the menu bar, call pages, Get ready, the tips window and the Transcribe window
  could stop responding for seconds while the cloud folder synced. They now read their files in the background and
  show the result when it is ready, so clicks and scrolling stay smooth. Your settings are read once and again only
  when they change, and the tips window stops its live updates when no call is running. Turning Private or Don't
  sync on or off while the call is being sent to the Pacenote server is no longer undone when the sending ends: the
  call goes again with your choice, and nothing more is sent with the old one, also when the app has to renew its
  server sign-in in the middle. Moving a call to another project during the call and Refresh in the Meeting Sheet
  no longer read files while you wait. If the change cannot be saved on the
  Mac, the switch goes back to its saved position. A call whose sync file a cloud folder is still syncing waits and
  is sent once the file can be read, instead of starting over as a new call. Delete from server on such a call now
  says it could not read the call instead of quietly doing nothing, and a Transcribe result opens only once the
  transcript is read, so saving or exporting it right away never gives an empty file. Opening a call page no longer
  waits for its Google Drive transcript copy or its server sync to read files, Show tips no longer reads the call's
  status while you wait, and Save as Markdown or Word in the Transcribe window saves in the background and tells you
  when the file could not be saved (Markdown failed silently before). Starting a call (from Home, a call page, Get
  ready, Up next, the menu bar, the switch to the next call) shows Starting at once and does every file step of the
  start in the background: finding the preparation, the people of earlier calls, the recorder's files and log, the
  meeting lock and the Notion decisions refresh; the call's status is read in the background every second during the
  call. Renaming a call while its recording uploads to Google Drive no longer loses the upload's Drive link (the next
  upload could send the same recording again), and the upload reads the recording in the background. The app now
  writes one line per call page switch to `logs/app.log` ("call page: switch 84 ms"), and
  `tools/stall_report.py --rest` and `--switches` check a measured window against the limits (no stall of 250 ms or
  longer at rest, 20 switches each under 200 ms). The app now also writes a heartbeat once a minute while it watches for
  stalls, and `--rest --screen home` (or `transcribe_window`, which the Transcribe window now reports as its screen)
  needs a 10 minute window that the heartbeats cover: an empty log or a short window says NO DATA instead of PASS. The settings and the project list are read from memory on the main
  thread (a background refresh every 2 seconds keeps them current), so the app no longer even checks `config.json` on
  a cloud folder while you wait, and writing to its own log no longer does either. A project list that a cloud folder
  is still syncing no longer hides all your projects until the file changes. Transcribe waits for a call from the
  moment the call starts, not one status poll later. The stop signal and transcript existence check at call end,
  the transcript and agenda lookups for Prepare again, agenda saves from the call page, and opening the Transcribe
  log now run in the background. A Meeting Sheet refresh keeps newer edits visible while they are being saved.
  While project memory indexes in the background, the index's 15 second check, the start of the local AI engine
  (it waited up to a second for an answer) and the index's log no longer run on the main thread, and a paused index
  continues only after that start. Whether this ends the repeated stalls seen while indexing is measured after merge.
  Before and after stall measurements follow after merge on the owner's Mac.
## 0.28.1 (2026-12-03)

- **Live tips: the "moved on" rule now checks meaning, not only words (PB-139).** The rule that hides a late tip
  when the talk has moved to another topic (still off by default, `rules/diet.yaml > moved_on`) used to treat the same
  subject in other words ("Let us talk about money" after a pricing tip) as a new topic. Now, before it hides a tip,
  the built-in local AI on your Mac compares the tip with what was said after it; if any line is still on the same
  subject, the tip is shown. No API cost, nothing leaves the Mac, and if the local AI does not answer within half a
  second the tip is shown at once, without waiting for it. The rule stays off until it is measured: a new bench
  (`python -m livetips_m0.moved_on_bench`) counts wrongly hidden tips and late tips still shown on labeled cases, and
  on replays run with the rule on (`python -m livetips_m0.replay --moved-on`) it counts checks per call hour, how
  many found the local AI down or late, and the check's time. Its cost is zero (local model). Nothing changes in a
  call while the rule is off. Measured on the real local AI with 48 labeled cases in English and Ukrainian: the first
  threshold (0.6) would have hidden 23 of 24 same-subject tips; the new one (0.4) hides none of them and still hides
  14 of the 24 tips whose talk really moved on, in about 0.1 s per check. The rule stays off: 0.4 was picked on these
  same cases, and they are hand-written, not real calls.
- **The agreement card reads only what the call notes recorded (PB-153).** With Agreement check on, the after-call
  notes now record for each action item its kind (decision, assumption, target or proposal), the condition as said,
  the due date and the transcript quote they rest on, and keep them in the commitments register. During a call the
  check only compares these fields with what the other side says: no card from a misread word ("ask Mike if the
  budget is approved", "середовищі", "четвертого", "by 3 decisions"). Items recorded before this version give no card.
  A condition the notes wrote in another case or spacing than the action item still counts as that item's condition.
  A proposal gets its own ready reply, and a date card shows the due date the notes recorded. A one-word condition
  ("if approved") said again hides the card, and the recorded fields survive linking a task to one from an earlier
  call and the same task kept in two registers. The setting and its default stay as they were.
- **Own build keeps its settings folder (PB-155).** `AppPaths.support` now picks its folder under
  `~/Library/Application Support` from the app's bundle id (`SupportFolder` in `LiveTipsCore`): the default bundle id
  `io.github.example.livetips` (or an empty id) keeps `LiveTips`, while any other bundle id uses
  `LiveTips-<last part of the id>` (for example `io.github.bodco.pacenote` uses `LiveTips-pacenote`). `LT_SUPPORT_DIR`
  still takes precedence, and the Settings > General footer shows the build's bundle-id folder name (while Show in
  Finder opens the active config path). The live tips engine also receives `LT_SUPPORT_DIR` from `AppPaths.support`
  when project memory is enabled, so it reads the project memory store from Application Support instead of the app
  root. Nothing is moved or deleted on disk; an existing `LiveTips-pacenote` folder is used as is.
- **The app runs its own engine, not an older copy's (PB-156).** When the settings pointed at the engine of another
  Pacenote.app left in another folder, a new version kept running the old engine: project memory stayed Not indexed
  yet, the Notion page was not written and new engine features did not run. At launch Pacenote now replaces an engine
  or Python inside another app copy with its own (a developer checkout stays), checks the engine's version against the
  app's, logs a mismatch to `logs/app.log` and shows Version mismatch in Settings > Components.

## 0.28.0 (2026-11-30)

### The big one: project memory

Pacenote now keeps a map of each project, not just an index of text pieces. This changes how it finds context for
your calls.

**Before 0.28.0.** Call preparation looked through the project's sources (files, Google Drive, Notion, earlier call
transcripts) for pieces whose words matched the meeting, and handed them to the AI. Each piece stood alone: a fact
that did not use the client's name or the meeting's words did not make it into the brief. During the call, HELP NOW
saw only the brief and the live conversation.

**Now:**

1. **A project map on your Mac.** Pacenote reads the sources and transcripts once and builds a map of people (every
   way their name is written, so two Mikes are not mixed up), companies, projects, tasks, decisions, risks and dates,
   and who said or promised what. Every fact and every link keeps its source, the exact quote, when it was first and
   last said, and how sure the reading is.
2. **Search by meaning and by links.** Pacenote first finds pieces by words and by meaning, then follows the links up
   to two steps: client, project, release, integration, open risk. A fact that never names the client or the
   meeting's topic, but bears on it, now reaches your brief. An optional rerank by closeness to the meeting is
   included; it did not help on the benchmark, so it is off by default.
3. **Search knows time.** Documents keep versions: when a file changes, the old statement is marked replaced, and
   preparation does not present yesterday's agreement as current. A fact that rested on a removed or hidden source
   goes with it.
4. **Clients do not mix.** When one project folder holds several clients, one client's facts never reach another
   client's preparation.
5. **You see and choose.** The Meeting Sheet shows the related facts with their source and date: keep, remove or
   open the source. Nothing enters the brief silently.
6. **During the call.** HELP NOW and typed questions answer from project memory too: what was decided last time, who
   owns it, which date was named. The lookup runs over the prepared context with no new AI request, so answers are
   not slower (lookup p95 about 93 ms). When the other side says "we agreed" and the agreement was different (with a
   condition, for another date, or a target rather than a promise), a quiet card shows what was agreed, whether the
   condition holds, a ready reply and the sources. This agreement check is on by default; turn it off in Settings >
   AI > Tips > Agreement check.
7. **After the call.** The notes are compared with what is already known: what is new, what changed, what
   contradicts something said before.
8. **One task across calls.** A task named on several calls stays one record with its history. Topic summaries and
   questions over the whole project history are there too.
9. **Measured.** On three real calls: 9 of 9 facts that can be found only through links, 19 of 20 on the general
   set. The benchmark is small; your own calls are the real test.
10. **Private, capped, your choice.** The map lives only on your Mac. The cheapest model of your route reads the
    sources, with ceilings per pass, per day and for all projects; a cloud AI is never swapped for another one, only
    for the model on your Mac. Project memory is off until you turn it on in Settings > AI > Project memory: turning
    it on is the consent to index, and off means nothing is indexed.

### All changes in 0.28.0

- **Project memory is turned on in Settings (release).** Settings > AI > Project memory now shows also while project
  memory is off, so Use project memory turns it on there (before, only `"features": {"evidence_store": true}` in
  `config.json` did) and back on after it was turned off. Turning it on starts the worker at once, without a relaunch.
  It stays off by default: turning it on is the consent to index.
- **A quiet card when the other side contradicts an earlier agreement (PB-149).** On by default; turn it off in
  Settings > AI > Tips > Agreement check (with it off nothing of the check runs in a call). The commitments register now keeps
  the kind of an agreement (a decision, an assumption or a target) and its condition when one was said ("if we get
  the API credentials"); older items read as before. When the other side says "we agreed this would be ready by
  Friday", "you promised" or "by Friday" (also in Ukrainian) and the register says otherwise, the tips window shows
  one card "Possible mismatch with what was agreed" ("Можлива розбіжність з домовленістю"): the agreed wording, the
  condition and whether it is known as met, a ready reply in the call's output language and the sources (the call
  and its date, the call notes). It comes for an unsaid condition, a target or "we will try" taken as a promise, or
  another weekday or date ("by Tuesday"; one day in two formats, "12/5" and "5.12", is the same day); no card for a question or a request, for their own promise or someone
  else's ("I'll review the API docs by Friday", "As agreed, I will send you the API docs": a date alone counts only
  when it is on you), for a plain "you said" with nothing binding ("You said the API docs look fine"), for an opinion ("We agreed the API docs are useful") or a denied agreement ("I don't think we agreed ..."), when it matches or nothing is found,
  never an invented condition (a courtesy such as "send the deck if it helps", "if you'd like" or "якщо хочете" is
  no condition, nor is an indirect question or a request such as "ask Mike if the budget is approved" or "let us
  know if ..."). Weekdays and months are read as whole words, never by their first letters, so "середовищі",
  "середини", "четвертого" or "by 3 decisions" never give a date card, while "до середи", "до четверга" and "by
  December 3" still do. The item and the day are read from the part of the sentence that holds you, never
  from a question, so "You promised the API docs. We also need the invoice by Monday." (or with a comma, or "by
  Monday?") says nothing about the API docs' day, and "You promised the pricing page" finds "send the pricing page if
  Mike approves the budget". A condition is written only when the call said most of its words, and it shows as met
  or not met yet only when one register item is that condition (else "not confirmed"). The lookup is on your Mac
  with no AI request; the card keeps the brief's rules and Tip frequency and comes once per item a call (also over both parts of a continued call), and cards
  about two different items both show. The check reads every register of the project (`live/commitments.jsonl` and
  each call folder's), so with call folders an item of an earlier call is found too, and an item done or dropped in
  any of them gives no card; the same agreement recorded on two calls of a series counts once, so it still gives its
  card; where a call writes its tasks and ticks is unchanged.
  Analytics counts it as `agreement_mismatch` (shown, Said it, rated). Not yet: project memory documents as a source
  and the condition in the evidence store.
- **Continue an ended call with live tips (PB-130).** A call ended too early (End call by mistake, Meet dropped you
  and Pacenote stopped it by itself, or an Up next switch that did not start the next call) can be continued for 60
  minutes, while no other call has started: Continue call in the menu bar panel and on that call's page. Part 2 goes
  into the same transcript after a `--- call continued HH:MM:SS ---` line, the tips engine reads part 1 as context
  only (no tip again on a part 1 line), the recorder does not repeat part 1's window commands (a pause, a language
  switch, SOS), a fresh tips window opens with part 1's tips as history (part 1's ended window is not
  reused), the tips window timer counts from part 2, and the second end rebuilds once
  over the whole call: one set of notes, the same Notion page updated in place (one section, one transcript sub-page,
  the old one to the Notion trash), decisions, risks and tasks not added twice (a new part 2 decision that looks like
  a part 1 one still gets its own page), one server call with the recorded time
  of both parts, analytics with `call_resumed`. A part 2 recording is a separate "(part 2)" file in Drive. No notice
  after any end, only the button; after an app restart within the hour it is offered when the call's state could be
  restored (not for a call that was still recording when the app quit or restarted). A restart during part 2 still
  sends the server the recorded time of both parts. A part 2 that runs past the hour keeps part 1 for the rebuild,
  and one that stopped while the app was closed is finished at the next launch. Continue asks for the same as a new call: signed in (with two-factor setup when the organization
  requires it) and the live tips plan open; otherwise it is refused with the same reason. Like a new call it also
  waits while another start or a background Python update runs, and it is refused when another app on this Mac runs
  that meeting's call. The Volya menu bar panel has the button too. The Sales qualify reminders keep part 1's pace
  (no reminder again at once after Continue), and the tip rating of a continued call runs once, over the whole
  call's minutes. A call that is never
  continued works as before.
- **The standard build opens in Broadsheet (PB-152).** The default style is now a build setting: the standard Pacenote
  build starts on Broadsheet, another build can start on Roadbook or Volya. A fresh install and a config without a
  style take the build's style, and the default tag in Settings > General > Appearance sits on it. Once, after this
  update, a config on Roadbook moves to the build's style (Broadsheet in the standard build); pick Roadbook again and
  it stays. Light, Dark or Same as the Mac never changes. Each style looks as before. For builders:
  `PACENOTE_DEFAULT_STYLE` (roadbook, broadsheet, volya) in `bundle.sh` writes `PNDefaultStyle` into Info.plist.
- **Calls package 0.2.0: calendar, brief freshness, call end and sync, AI routes (PB-145 stage 2).** The shared
  package another Mac app builds on now also has: the calendar of the day a host app gives, with meeting ids in
  Pacenote's format (a Google event is "g:" + its id + "@" + its start), so both apps see and lock the same meeting;
  the rules that say whether a call's brief is still fresh and which call it belongs to (moved from the app, the same
  rules); a "call ended" event the host app handles after a call, with the call's sync going only through the host's
  own server client (nothing tied to one server); and the AI routes, where a host app's job tries a model on this Mac
  first (when the job can run on it), then a signed-in Claude or ChatGPT account, then an API key, with a report of
  which route answered. The account sign-in stays in the host app. **Nothing changes in Pacenote:** it keeps its own
  AI order (Settings > AI), its brief freshness and its Home "prepared" rules now come from the package unchanged,
  and the notes after a call write one line to the app log saying which AI wrote them. The sample host app uses the
  calendar, the routes and the call end. The package README (English and Ukrainian) and its CHANGELOG describe 0.2.0.
- **Project memory in call preparation: an optional rerank, off by default (PB-150).** Behind the flag
  `evidence_store`. With the team setting `rules/evidence.yaml` `prep.rerank: true` (a preparation request's
  `features.evidence_rerank`, true or false, wins over it; the app does not send that key yet) the related evidence
  is ordered by how close each item is to the call before the block is cut to its size, on your Mac with the bundled
  embedding model and the vectors already stored, with no AI request and never during a call. Without the model or
  the vectors the order stays as before. On the G0/G3 benchmark with vectors it did not help (hop facts 9 of 9
  became 8 of 9, v1 stayed 19 of 20, 5.8 ms p95 for the step; one unsaved run per side), so it is off by default
  and nothing changes for you. The rerank moves an item by at most 0.45 of a rank point, so items more than 0.9
  apart never swap; closer ones can, whatever their kind. The benchmark has `--prep-vectors` and `--rerank on|off` to measure it.
- **Calls package, first slice: one call per meeting also across apps (PB-145 stage 1).** A new versioned Swift
  package, `Packages/PacenoteCalls` (version 0.1.0, its own CHANGELOG, README in English and Ukrainian), holds the
  call parts another Mac app uses with the same implementation: what a host app provides (storage root, user, org,
  server client, log) instead of reaching into the app's state, a lock so no call runs twice for one calendar meeting
  when Pacenote and a host app are both open, and the rule that a start from a host app opens only the live tips
  window. Pacenote uses the package for both (no second copy): when another app already runs a meeting's call, Start
  says "This meeting's call is already running in <app>. End it there first." (English and Ukrainian); the meeting
  is free again when that call ends or that app quits. Nothing else changes in Pacenote. A sample host app,
  `Samples/HostSample`, builds against the package on every tools test run; the README says how a host app uses a
  tagged version (`calls-vMAJOR.MINOR.PATCH`). The Meeting Sheet views, the tips window and the call engine are not
  in the package yet (next slices).
- **Project memory after the call: what changed, and a repeated task updates the old one (GraphRAG G5, PB-55).**
  Behind the flag `evidence_store` (off by default); with it off the notes, the task register and the follow-up email
  are exactly as before. With it on, once the notes are written Pacenote compares the call with what project memory
  knew before it, on this Mac with no AI request and no network, only within the call's client and without the
  call's own files. A task that repeats exactly one open task of an earlier call (same person, same client, close text
  or the same reference such as "item 13", same "agreed" or "we will try") joins that task instead of becoming a new
  one and takes this call's due date unless you set one by hand (the latest due you set on either task wins, also
  after a later text or owner change of this call's task, and a due you cleared stays clear); a "we will try" never
  becomes an agreement. The
  meeting notes get a **What changed** section on the call page: updated tasks, new tasks, possible matches that were
  not joined and why, and decisions that may replace earlier ones, each with a quote and its source; a line that rests
  only on notes says "(from notes)". The follow-up email gets the same changes as short sentences. The app's Tracker
  window does not show the join yet (same as G1's joins). On the G0 benchmark (variant C) duplicates fall from 5 to 2
  and wrong task identities from 4 to 1, with 0 false agreements and 0 other-client items. An earlier task with no
  client that only shares the meeting title (such as "Weekly sync", which two clients can share) is joined only
  when project memory puts it on this call's client; otherwise the section lists it as a possible match. A call with
  no client is joined only in a project with at most one client folder (ordinary folders such as docs or src do not
  count) that project memory has already indexed; before the first index nothing is joined. With the flag on, the
  tasks of a call kept in its own call folder (the call window's tasks and ticks and the notes' action items) are
  also copied into the project's task register, so What changed sees them, a task ticked done in the window stays
  done, and the Tracker lists them; writing the notes again never replaces a due date or an owner you set by hand
  there, and never brings back an older change from the call folder (a due date, a done, a reopen or a text edit) over one you
  made later; this copy runs also when the notes have no Meeting notes section; with the flag off they stay next to
  the transcript as before. In What changed, "(was ...)" is the
  earlier task's due date just before this call, also when a later notes edit gave it.
- **HELP NOW answers from your answer cards at once (PB-119).** In Sales mode, when the other side's latest line is a
  question and an answer card clearly matches it (one of its subject tags, its whole title, or a competitor's name:
  "Is Northwind Analytics cheaper than you?" and the card "Northwind Analytics", "Чому ціна зависока?" and the card
  "Ціна зависока"; forms of a Ukrainian word that differ only in the ending count, so "плата" is not "план"), HELP NOW shows the card's answer right
  away, with its "We win", "They win", "Ask" or "Limit" lines and "Answer card: <title>" as the
  source: no model and no folder search, so it comes in well under the 2 second target instead of waiting for the
  search and the model. A card can still miss the question, even on its whole title ("pricing" in "Is your pricing
  page in English?", "Northwind Analytics" in "We use Northwind Analytics today, can you import our dashboards?"), so
  the model still answers as before: its answer takes the card's place, marked "updated", with no sound and no move
  of the window; a model with no answer, or with the card's own sentence, leaves the card unmarked, and a card you
  hid or edited stays so. In Coach mode the card starts with "Seller:". Without a clear card, when you or a colleague
  spoke last, on a second press on the same question, or with Sales mode off, HELP NOW works as before. The card
  itself costs nothing, so it comes even when the app's API limit is reached (then the card alone stays). As every
  HELP NOW answer before, the card and its update are never taken away by a later answer that says otherwise, are not
  counted as shown tips in the usage analytics, and the saved-call topic-gate audit keeps both as written. A new rule,
  off by default (`enabled: true` in
  `rules/diet.yaml > moved_on` turns it on), hides a tip that would be shown late (more
  than 20 seconds after its line: a red answer or a co-driver card) when the talk has already moved
  on: the other side said 2 or more lines after it, one of them opens a new subject in so many words ("Let us talk
  about...", "Moving on...", "Перейдемо до..."), one of them is a new question (not a follow-up like "And does it
  handle..."), and no line after it, yours included, is on its topic (other forms of a Ukrainian word count as the
  same word: "ціна", "ціну"). Without such a phrase the tip is shown as before, since other words on the same subject ("What does a seat
  cost?" after a price tip) do not mean the talk moved on. Only the other side's lines count toward the 2 lines,
  the phrase and the new question. A tip within
  20 seconds, a first line already on screen and warnings are never dropped this way, and "We are not moving on yet"
  is not a new subject. It is off because it compares words: the same subject in other words ("Let us talk about
  money" after a pricing tip) still counts as a new one. The latency audit now reports HELP NOW from the moment the engine reads the press to the answer written for
  the window as p50 and p95, for card and model answers apart (the model's answer that replaces a card is not a
  second press, and a model that kept the card is left out). A broken `help_now_card` rule no longer stops the tips engine: HELP NOW goes to the model.
  When the brief check (PB-107) cuts the model's whole answer, the answer card stays as it was, not marked "updated".
  The answer card goes through the same brief check as the model's answer: a sentence of the card that breaks a "do
  not" rule of the brief is cut, and a card whose whole answer breaks it is not shown (the model answers). A card that
  could not be written is never shown as one: HELP NOW goes to the model as before, and the next press can show it.
  A rating you gave the card is not carried over to the answer that replaces it.
- **Project memory in call preparation: a fact goes with its removed source (GraphRAG G3 S5, PB-53).** Still behind
  the flag `evidence_store` (off by default); with it off nothing changes. With it on, when a call is hidden, a
  document loses access, a file is deleted or you reject an item after a Meeting Sheet was built, every fact of the
  sheet that rests only on removed project memory items is taken out at once: from the sheet, from every saved
  version, and from its Markdown copy, live brief, cards, facts and agenda, on your Mac with no AI request. A fact
  that also cites another source stays as it was, and the Sources tab says "1 fact was removed with its source."
  (English and Ukrainian). A fact that disagreed with a removed fact or was replaced by it is marked "check", and
  the next Refresh still builds. The copy a call takes next to its transcript when it starts (also a call in progress) is
  not changed yet.
- **The themes have one source in git and ship as a versioned Swift package (PB-144).** The theme source (Roadbook,
  Broadsheet, Volya and the web Classic, each Light and Dark) now lives in the repo in `design/themes/`; before, two of
  its files were only in a working folder outside git. One script, `scripts/gen-theme.py`, builds from it the app's
  tokens, the tips window's CSS and the web console theme (`design/themes/web/`); a test fails when any generated file
  is out of date, and the script refuses a changed source until the package version goes up and the new version has
  its section in the package CHANGELOG. The themes and the
  shared SwiftUI pieces (cards, badges, buttons, section heads, the mark) moved into the package
  `Packages/PacenoteDesign` (version 1.0.0, its own CHANGELOG), which the app uses by path and another Mac app can use
  at a tagged version. The canvas board generator is in the repo too (`design/boards/build.py`) and takes both theme
  files it uses (`_themes.js` and the web boards' `_web.js`) from the same source. Nothing changes on screen.
- **Tips keep the brief's rules (PB-107).** On the client call of 24.11 the ready phrases named hours and dates for
  the next phase the brief said not to name (or promised to come back with a date or an estimate for it), promised "a concrete date today" for a vendor that had not answered in
  months, said "we are patching it now" and "updated yesterday" about a fix the brief gives as done that same day.
  Now the brief's "do not say" and "do not promise" items become rules every tip and answer phrase is checked
  against before it is shown (who must not be told, as in "Do not tell the client" or "Mike: do not tell him about
  it", is no topic, and a line with no topic of its own, such as "Do not name dates", makes no rule rather than a ban
  on every date; a "do not promise" item acts only on what it names, a date, "free", hours, a price, a budget or an
  estimate, so with "Do not promise a price for Phase 4" the polite "We can discuss Phase 4 on a separate call" and
  "I will send you the Phase 4 plan" stay while "We can do Phase 4 for $5,000" is cut, and an item with only a topic
  makes no rule; an item of two parts, such as "Do not promise a date for Boxwell or a price for Phase 4", is two
  rules, so a Phase 4 date is not cut for it, and "free" said in a refusal is no promise): a sentence that breaks one is cut, a card left with nothing is not shown (logged as
  `brief_rule` in the call's timing file); "today" and "yesterday" follow the date of the fact (otherwise the explicit
  date: "updated on March 12", and a version number such as "8.3" is never taken for a date); a fact done in the
  brief is never said as in progress (a negation that confirms it, "Gatewall is not in progress" or
  "Nothing on Gatewall is in progress", stays, and an adverb or another subject hides nothing: "We are currently
  patching the Gatewall servers", "Our team is still fixing it" and "Gatewall is still being updated" are cut), while a follow-up such as "I will update you on Monday" or "I will send the
  report once it is done" stays, and so does "If anything else comes up, we will fix it"; a date for other work next
  to a forbidden topic ("On Phase 4 let's talk separately, I will send the recap by Friday") is no slip, and neither
  is a value whose sentence names its own subject ("Phase 3 took 120 hours", "We spent 4 hours on Phase 2": a topic's
  number counts only next to its word) or a date for a talk about the topic ("let's meet on Phase 4 next week");
  "up to date", "to date", "out of date", "at a later date", "the date filter", "терміново" and "термінал" name no
  date ("We will keep the Phase 4 plan up to date" stays); a question passes, unless it says the forbidden hours or
  price aloud; "yesterday" is re-dated only in a sentence about the dated
  fact itself ("Stripe closed the dispute yesterday" stays), and a person the brief writes in Cyrillic is never a
  dated subject; a value the brief gives on another topic passes only in its own unit ("29 USD" never allows
  "29 hours", the numbers of a date or a clock time allow nothing), and a date is found as "15.12.2026" and
  "2026-12-15" too, a yearless one taken nearest the call ("15.01" on a November call is next January); no date is
  promised for what the brief marks as waiting on others, also when its line names the vendor and its contact
  ("No answer from David (Brightpay) yet"), a line that names what you wait for ("on the fee plan") bans a date for
  that item only ("We will set up the Brightpay vendor with you on Thursday" stays), your commitment to a date for
  the item or the vendor's answer is cut however it is worded ("I will get you the Brightpay answer by Friday", "You
  will have the fee plan by Friday", "David will get back to us with the fee plan by Friday") while your own step
  toward them stays ("I will reply to Bluebird by Friday"), one waiting line written twice is one rule, and "ready" or "live" counts only when said of the vendor or of "it", of
  the future and with a date that is not your own follow-up, so your own message stays ("I can prepare a ready text
  for Brightpay by Friday") and so does a true state next to it ("Brightpay is live, and I will send the recap
  tomorrow"); the one free item of "nothing free
  beyond X" counts only in the promise's own sentence and never in a comparison ("at no cost, like we did with X" is
  cut); a question in the brief ("Is the webhook fixed?") or a need ("must be
  fixed") is no done fact; a "do not mention" item keeps its short words ("UX-збої", "ключі на ML"), so a sentence
  about a key goal or a demo on the server is no longer cut for one shared stem; asking the vendor for a date ("I'll
  ask Bluebird for a date tomorrow", "I'll follow up with Bluebird on the date", "I'll get a date from Bluebird") and the day of your own update or note about the topic ("I will update you on Phase 4
  on Monday", "I will send you a recap on the Boxwell export by Friday") are no promised date ("We will send you
  Phase 4 by Friday" and "a recap with the release date by Friday" still are), while "Boxwell will approve it by Friday" now is, and so is our own delivery of the waiting party by a date ("We
  will ship Bluebird by Friday"; "I will remind Bluebird tomorrow" and "I will send Bluebird the recap on Friday"
  stay); only a name the brief shows as
  one (inside a sentence, in capitals, in a Ukrainian sentence or right before "fixed") becomes a done, dated or
  waiting subject, so a month, the first word of a sentence ("Client portal login fixed") or a label word ("Current
  state:", "(Stand Up)") no longer cuts "We are working on it" or re-dates "yesterday"; without the `brief_guard`
  words in `rules/diet.yaml` the guard does nothing. If a check fails on a phrase, the card goes out as it is
  and `brief_guard_error` is logged once. The headline of an answer (and of a tip whose phrase is
  gone) is checked too, since the window shows it as the line to say. HELP NOW, typed questions and the wrap check
  only lose the sentence, never the card. When the other side opens the topic of the brief's goal, a card "🎯 Your
  ask: ..." reminds you of it (not on an interview call; without a "Likely:" opener, and the people of the brief are
  no words of its topic). Text matching only, no extra AI call; without a brief
  nothing changes. On that call 9 of 66 phrases change (8 sentences cut, 1 "yesterday" re-dated) and 3 of 10
  checked headlines change (two lose the hours they named, one is cut whole and shows "Check the brief before you
  answer"); no card is dropped.
  `python -m livetips_m0.brief_guard --md <call>.app.md` checks any saved call; the words of one meaning in both
  languages are in `rules/diet.yaml > brief_guard`.
- **Project memory in call preparation: better picks for the related evidence (GraphRAG G3 S2B, PB-53).** Still
  behind the flag `evidence_store` (off by default); with it off nothing changes. With it on, the links are followed
  from the people on the invite first and from every starting point of the call (before: the first 6), the block holds
  up to 14 linked facts (was 10) and up to 3 items from one file or call (was 2), and the same quote with the same
  reason from one source is shown once, not twice. On the G0 benchmark this finds all 9 linked facts (9 of 9, B 0)
  and 19 of the 20 facts preparation needs (was 18), on the small and the scale project; the block stays inside its
  12,000-character and 20-item limits.
- **Steadier web test for the unacknowledged Tips in pick (PB-138).** The test failed once in a merge gate because the
  page drops the pick from a 4.1 s timer and the test looked at a fixed 4.5 s, a 0.4 s margin that a busy machine eats.
  It now waits for the message (up to 9 s, a timeout only) and still checks that it never appears before 4 s. Test only, no change
  for users.
- **Volya layouts for group 1: Home, the menu bar and the screens opened from Home (PB-77, step 4 of 4).** With Volya on,
  the header of Home rebuilds itself in a narrow window (down to its 680 pt minimum): first the buttons become icons and
  the problems a count, then the header takes two rows, so New call, Settings and the other actions always stay on screen,
  also in Ukrainian. The menu bar panel, Tracker, Statistics, All past calls, a series, the Team tab, the notices, the
  questions such as End call? and the AI status now have their Volya layouts too: white cards, state chips with a word
  (Ready, Needs you, Recording), filters and tabs as chips or one segmented group, and the numbers of Statistics as chips
  instead of big figures. End call is a link in the menu bar panel and a question's confirm button is never red. Same data
  and same buttons as before; Roadbook and Broadsheet are unchanged. Still on the current layouts in Volya: call pages,
  preparation, Settings and onboarding (groups 2 to 5).
- **Volya layout on the Home window (PB-77, group 1 of the app screens, step 4 of 4 started).** With Volya on, Home no
  longer keeps today's layout in new colours: the tabs are chips, the next call is one white card (the time to it and
  its state are chips, there is no big number), the rest of today is a second card, Recent calls is a white card with a
  state chip per call, and This week is the one deep blue panel (a glass card in Dark). "Nothing else today" shows
  only its one existing line, and End call is a plain link, not red. Same data and same buttons as before, only the
  layout differs. Roadbook and Broadsheet are unchanged.
- **Sales: reminders about open criteria during the call, not only near the end (PB-114).** A row of chips under
  the header shows each criterion of your method as open, partly or covered (skipped ones struck through); a click
  opens the Deal tab. A reminder with one question now comes when the client touches the topic of an open criterion,
  at a pause when you have the floor, or at 25%, 50% and 75% of the planned length for the criteria of your prep's
  plan (all criteria without a prep). None in the first 3 minutes, at most one per 5 minutes, each criterion once.
  5 minutes before the end one final card lists what is still open together with the next step: "Not covered:
  Impact, Decision. And a next step with a date". Before, the first reminder waited until 40% of the call or 10
  minutes before the end (minute 12 of a 30-minute call).
- **A card stays while it is being read (PB-120).** In the compact tips card a new tip no longer replaces the tip
  under the pointer or one shown less than 6 seconds ago. It waits (the card marks it "new", "Latest tip" opens it
  at once) and takes the card once 6 seconds have passed and the pointer is off the card. Docs: live-tips.md, the
  compact card.

- **Tip frequency in Settings (PB-121).** Settings > AI > Tips has a new "Tip frequency" choice for automatic tips:
  Fewer (at least 90 seconds between tips that do not answer a live question, and twice the usual gap between topic and
  reflection cards), Normal (45, as before), More (22, half the gaps) and Off (no automatic cards on a call, red warnings
  included; the Tips switch in the call's settings can turn them on for that call). Help Now and typed questions always
  work; on Fewer, Normal and More answers to live questions and red warnings keep their own timing. Normal changes
  nothing for anyone who does not touch it. Read at the start of a call; if the tips engine restarts during a call, it
  keeps the level and the call's Tips switch.
- **Settings shows only your current plan after you move from Solo to a team (PB-135).** Starting a team creates a new
  organization and leaves your personal space on Solo, so Settings > Account > Plan listed both Solo and Team and
  looked like two paid plans. Now it shows one plan, marked "Current plan": the organization new calls go to when it
  is a team, else your newest team, else your personal space. Compare plans opens for that same plan. Your other
  organizations are still listed with their role and plan under Settings > Account > Organizations. App side only:
  the console button in the plans window passes the organization, so the console /plans page opens on the same plan.
  The console /me page (Your use > open in the console, and the Console tab for someone who runs no team) and /plans
  without an organization still show the personal space until the server picks the same plan (server subtask).
- **Tips stop repeating the same answer (PB-105).** When the other side kept asking about one subject, a card with
  the same answer came every 10 to 30 seconds (on one client call 64 tips and answers, up to 18 on one subject). Now
  a topic that got a card in the last 3 minutes gets another only when the other side asks again with new wording or a
  new number or name ("And does it support Azure?" after a card on Okta, shown orange; a question counts as one without its "?" too, as speech to text often drops it: "Mike, what...", "So
  how...", and so does a request worded as a command: "Please walk us through...", "Поясніть..."; in a short question, "How much does it cost?" or "And the timeline?", one new word is enough, while
  "Are you sure?" or "So SSO works with Okta, right?" after a card on it stays a repeat), and at most 3 while it stays alive; past that only a direct question to you with a new number or name
  comes through (orange; the name it is addressed to, "So Mike, ...", is no new name), and a topic asked about without a break gets one orange card 3 minutes after its last shown
  one instead of being held for good; once you or a teammate (a voice on Our side) answered it aloud,
  follow-ups stop, except a new direct question to you in new words (shown orange, its "heard, searching" card
  too). "Let me check and get back to you" is no answer: follow-ups keep coming, and
  the answer of the search Pacenote started by itself is shown after such a card. A card on a topic already
  answered is never red, its short first line neither (a red first line waits the moment it takes for its topic):
  red stays for a new direct question. A warning (a new requirement, your promise, a wrong number) and a tip on
  your own line are never held and do not use up their topic, so a direct question on it right after is judged as
  a new question (the usual limits still apply). A card that says the opposite of one shown in the last minute on the same fact ("X was in Phase 2" and
  "X was not in Phase 2", or a stand-alone "yes" and "no" to one question; "No information on...", "Так само" or a search that found
  nothing are no "no" or "yes") is not shown. A "yes" and a "no" to two questions on one subject ("Can the prices
  sync?" and "Is there an annual discount?") both show, and so do two questions that name another thing ("SSO with
  Okta?" and "SSO with Azure?") and two facts that only share a stage ("Ledgerly sync
  was in Stage 4" and "Export to Bluebird is not in Stage 4"; a question said in two sentences, "Was the Ledgerly
  sync in Stage 4? Thank you.", is still one question); when the later one is the answer to your own question (always shown), the
  earlier automatic tip, "heard, searching" card or quick answer is taken away instead (on that call the
  quick answer to a typed question said "no" and its folder search said "yes" 6 seconds later, both stayed on
  screen; this holds also when the quick answer did not say "searching" and the folder search ran next to it). This covers the automatic tips, the "heard, searching" card and the answers of
  the searches Pacenote starts by itself; HELP NOW, your typed questions and anything on an interview call (with
  your role set) are never held. Two subjects of one product ("Ledgerly pricing" and "Ledgerly roadmap") are two
  topics, not one, also in Ukrainian with an English name in one of them ("Календар дзвінків і Notion" and "Тестові
  дзвінки"; only an English topic and its Ukrainian translation, "QUOKKA risk" and "Ризики Quokka", stay one; two
  shared words still make one topic: "Google Drive integration" and "Google Drive permissions");
  a search's long question is on a topic only with most of its words, and each card is judged on the one topic it
  matches best, so a new subject is not held because it shares "payment" and "status" with a 4-word topic that had
  its 3 cards (a topic of 3 words or fewer still matches a question with 2 of them). No extra AI call, tips come as fast as before. On that saved call the same cards through the new
  check give 37 instead of 64 (by the quality numbers: 33 tips instead of 57, repeats 8 instead of 27, at most 2 per
  topic instead of 9, the lag the same).
  `python -m livetips_m0.topic_gate --md <call>.app.md` shows it for any saved call; limits in `rules/diet.yaml >
  topic_gate`.
- **Project memory during the call: HELP NOW and typed questions (GraphRAG G4, PB-54).** Still behind the flag
  `evidence_store` (off by default); with the flag off nothing changes, the request the tips AI gets is byte for byte
  the one of the previous version. With the flag on, the call loads the copy of project memory its preparation saved
  (quotes with their source and date) when it starts, and HELP NOW and a typed question get the matching items as
  one more block next to the folder passages, found in memory on this Mac: no new AI request, no network, no wait.
  A question about something the preparation did not expect is looked up in the project memory in the background;
  what it finds goes into the deeper search Pacenote already runs for an unanswered question, and a repeat of the
  question gets it at once. One case gains an AI request in the background: when the folders give that deeper
  search nothing, it used to answer "nothing found" on its own and now asks the AI with the memory items. Hiding a
  call or losing access to a document during the call takes its items out before the next question, also when it
  happens while a background lookup is running; a slow background lookup on a busy Mac still delivers what it found; when the call's client scope changed since the preparation, only
  items from the call client's own folders are used. Measured on the G0 benchmark (variants A, B and C): the match adds about 0.1 ms to a question
  (0.07 to 0.12 ms at p95), 1.5% to 1.6% of the lookup's p95 on this run, inside the 5% limit. Note: the app's preparation does not save that copy yet (a
  later G3 step), so until then only the background lookup works in the app.
- **Project memory in call preparation, step 3: measuring it on your own calls (GraphRAG G3 S4, PB-53).** Still
  behind the flag `evidence_store` (off by default); with it off nothing is written. With it on, every Meeting Sheet
  build adds one line of counts to `evidence/g3-measure/<id>.jsonl` in Application Support (how ready the memory was,
  items per section, characters and tokens, selection time, items from outside the usual window, sheet facts citing
  an item; never text, names, paths or reasons). The engine can also log the usage event `evidence_prep` (counts
  only), but the app does not pass the usage log folder to sheet builds yet, so it is not written in the app. After a
  call, `evidence related --review <call>` shows the block on this Mac and records per item useful, not useful or
  wrong (wrong client, wrong fact, outdated), with no network and no AI request; `evidence measure --report` sums the
  log into the numbers that decide whether the flag is offered beyond the owner. Docs: live-tips.md, section 14.1d.
- **Project memory in call preparation, step 2: you see and choose the related evidence (GraphRAG G3 S3, PB-53).**
  Still behind the flag `evidence_store` (off by default); with it off no row appears, no project memory command runs
  and the preparation request is the same as before. With it on, Expert step 3 has a row "Related evidence (project
  memory)" that says how ready the memory is and how many items the build would add; Show items lists each item
  with why it is there, all ticked: untick an item, or the whole row to prepare this sheet without project memory.
  A source you untick in step 3 is also kept out of the block, so it never brings back a file you took out (the
  Tracker too: unticked, the block adds no Tracker or register items), and the
  series remembers your unticked items, files and the switch for its next sheet. The sheet's Sources tab shows the
  same row with its readiness, "9 items, about 3,700 tokens", and when it applies that the block did not fit the
  chosen AI, that items changed in their files after the preparation, or that items were removed (a call hidden, a
  document no longer shared, a file deleted, a fact you rejected); a click on an item shows its quote, read from the
  copy in Application Support, never from the sheet. Turning project memory off in Settings removes those copies.
  Before this step the app never turned the block on: it now sends the flag and the project's memory with each
  preparation and refresh while the flag is on, and takes them out again once it is off. All texts in English and
  Ukrainian.
- **Project memory in call preparation, step 1: related evidence in the Meeting Sheet build (GraphRAG G3 S1,
  PB-53).** Still behind the flag `evidence_store` (off by default); with the flag off nothing changes: no store is
  opened and the prompt is byte for byte the one of the previous version on every AI route (checked against prompts
  captured before this change). With the flag on, the build adds up to 20 quotes from the project memory that the
  usual sources do not already carry (other series, older calls and files, the task register), each with its quote,
  where it is, its date and a reason line built from the links, never by an AI; an AI topic summary sentence is
  marked as such for the AI, with the facts it cites. A fact first said in a file the preparation already reads is
  shown with its quote from another source. The same block goes to every AI
  route; it never pushes the usual sources out, and where it would change their plan (a full local model) it is left
  out and the sheet's sources say so. The sheet's source list gets one "Related evidence (project memory)" row saying
  how ready the memory is, and one row per item (title and reason, never the quote). The block goes only to the AI
  already chosen for preparation and holds only text of the project's own sources. Each build also keeps, in
  Application Support and never in the project folder, a copy of its items with their quotes for the live tips of a
  later step, and a list of which project files each item rests on. When you later hide a call, revoke a document,
  delete a file or reject a fact, both are cleaned when the project memory records the change (a change still
  waiting in the queue is already left out when the copy is read), and the next
  sheet of that call keeps no title or reason of an item whose source is gone, even when a kept fact still cites it.
  A sheet built with the flag on and refreshed with it off drops the block's rows, except an item a kept fact still
  cites: that row stays, with its title and reason, until the next build with the flag on.
  When the copy cannot be saved (a full disk, a folder that cannot be written), the sheet keeps its items and the
  row says "Saved for the call: no", and the live tips do not get this build's items.
  The copy is removed 30 days after the call; both go with "Delete this project's memory". The app does not send the flag,
  the project memory or the PM's choices to the build yet (a later step), so nothing changes in the app today.
- **Volya components in the code, no screen changes yet (PB-75, step 2 of 4).** The 16 shared pieces of the Volya style
  now exist, in Light and Dark: title with up to two accent words, panel (glass on Dark and inside a panel), card, chip
  and status chip (Ready, Needs you, Recording, Off, Information, Error, always with the word), button (primary,
  secondary, link, quiet, panel pair), segmented group, switch, checkbox, field (search, code, on a panel), tile, row,
  step bar, progress bar, banner (error, warning, information, Ask bar), Settings sidebar and section head, with hover,
  pressed, disabled, keyboard focus, selected, error and running states (a field shows its focus ring and its error
  border together; field edges are at least 3:1 on Light, Dark and a panel), VoiceOver labels and Reduce Motion. Nothing on
  screen changes: no screen uses them until steps 3 and 4. Colours, corners and fonts come from the style tokens, the
  spec's sizes from one table. Title accent words come from the new `Resources/i18n/accent.json` (a title without an
  entry has no accent; for now it holds only the gallery example and each screen step fills it). A gallery of all pieces in both modes is in
  the code for the Xcode canvas (the app does not show it). Volya's font files are still the follow-up of PB-74.
- **Company playbook: HELP NOW and tips answer from your company's own knowledge (PB-118, app side of PB-133).** Each
  team organization has one Company playbook on the Pacenote server (case studies, services, rates, standard answers,
  links to your site), managed by owners and admins in the console; Settings > AI > Company playbook shows, per
  organization, how many files are on this Mac and when they were updated, with Sync now and, for owners and admins,
  Manage in the console. Pacenote keeps a text copy per organization on this Mac, updated in the background when it
  reads your account and never during a call: only changed items are downloaded (ETag and version), files deleted in
  the console are deleted here, each download is turned into text on this Mac and deleted, a link is kept as its name
  and address (never opened), leaving the organization or signing out removes the copy. Added once, every call of that
  organization uses it: HELP NOW, typed questions and the auto tips on a question look there before they say there is
  no data, on this Mac only, never the internet. With nothing in it for the question, the tip says plainly that there
  is no evidence ("No evidence in the brief or the company playbook") instead of inventing a case or a rate. It is
  org-wide and kept apart from client evidence: the project's client scope stays as it is, and the playbook is never
  searched as a project folder or put in Project memory. The server sends nothing to an AI. Without a playbook, or with an
  empty one, nothing changes. **Needs the server part:** `GET /v1/orgs/{org}/playbook` and `/playbook/{item}` (PB-133); with a server
  that does not have them the playbook stays empty.
- **The floating call strip can be moved again (PB-137).** The strip with pause, mic, Record, stop and Tips now has a
  small grey grip bar at the top: drag it to put the strip anywhere on any display. Buttons never start a drag. The
  place stays while the call updates and is remembered for the next call. A strip that is not fully visible (a display was
  unplugged, or it was left over an edge) is pulled back onto the display it covers most, instead of the first one in
  the list; a strip fully visible across two adjacent displays stays where it is. For developers: the grip
  moves the strip itself from the mouse events it gets, and `--shots` now ends with a pass/fail check of the strip on the
  real controller: mouse events on the grip move it, a click on the mic presses it, a grip drag or a press dragged off the mic
  presses nothing, status updates keep the place and the next call's strip opens there. It exits with code 2 when it fails.
  `LT_SHOTS_ONLY=pb137 LiveTips --shots <dir>` runs only this check (no screenshots). The check first reproduces the bug
  on main's strip (the same content without the grip, in the same panel): no point of it may start a window drag, and
  the check fails if one can, because then the root cause is a different one.
- **Prompts in Settings: read every prompt and add your own instructions (PB-8).** Settings > General > Advanced >
  During calls > Prompts has three collapsed groups: Before the call (Brief, Meeting Sheet),
  During the call (Tips, Help now) and After the call (Notes, Summary, Recap, Follow-up email). Each row says Default
  or Your additions (with the date) and has Open: the full default text, read only and copyable, and a Your additions
  field with Save and Reset. Your additions go at the very end of that prompt on every AI (Claude, ChatGPT, Gemini,
  the model on this Mac), after its safety and language rules, with a line that those rules win, so additions cannot
  switch them off. Every brief, Meeting Sheet, notes, Summary, Recap and follow-up remembers which prompt wrote it
  (default, or your additions of a date, as they were when it started; a revised follow-up gets its own) and the call
  page shows that as a small line under the title. Each change is logged on this Mac with its date and the old and
  new text (the additions and this log stay out of Export diagnostics); product analytics get only
  `prompt_additions` (which prompt, and whether it now has additions), never the text. Without additions every prompt is exactly as before.
  Catalog `rules/analytics.yaml`: new list `prompt_id` and event `prompt_additions`. **Deploy order:** copy the
  catalog byte for byte to the server's `analytics_events.yaml` and deploy the server before this app version; an
  older server drops the new event.
- **Volya in the tips window, the compact card, after the call and the floating strip (PB-76, step 3 of 4).** In the
  Volya style the tips window (live, ready, paused, presenting, a colleague presenting, Light) is rounded: the newest
  tip is a rounded card on the light turquoise or blue surface, buttons are rounded (the main one turquoise, the rest
  white with a 2 pt frame), tabs and filters are chips with the chosen one in turquoise, and the call time, the slide
  timer and the time left are small chips instead of big numbers. **End call is no longer red** in Volya (a white
  button like Help now, and its confirmation under the header is a button in the text colour, as is every other confirmation
  that used to be red; red stays only for the recording dot and the record button). A colleague's slide shows in
  grey and mine in the accent: the badge, the current slide number and the slide track. In the split view the slide
  pane is a rounded framed card, also with the panes swapped. The compact card and the After the call view are rounded cards (glass in Dark, without
  any blur, so the window stays cheap during a call). The floating strip is 60 pt wide with 42 pt buttons of radius 12
  and an End button whose stop icon is no longer red, and the What to record picker has rounded lists, previews and a 2 pt turquoise frame on the
  chosen row. Roadbook, Broadsheet and Classic are unchanged; no new texts.
- **Volya, a new style in Settings > General > Appearance (PB-74, step 1 of 4).** Next to Roadbook and Broadsheet
  there is a third card, Volya ("Deep blue panels, a turquoise accent, rounded shapes."), for everyone, in Light and
  Dark. It brings the look of the Volya Technologies site: deep blue and white grounds, a turquoise main button,
  rounded main buttons, Home card and status pills (other cards and fields round off in steps 2 to 4), round status
  dots, and no big highlighted numbers (Home's time to the next call, the Meeting Sheet size count, the
  This week numbers and the Statistics numbers are title-sized). Volya's typefaces, Hanken Grotesk for headings and Inter for text, are wired in but their font files
  arrive in a follow-up step; until then Volya shows the system font. The tips window follows the switch at once. The Pacenote mark keeps its
  shape in Volya colours; the menu bar icon does not change. Roadbook stays the default. Screens keep today's layouts
  for now; Volya's own layouts and components come in steps 2 to 4. The style's colours come from the design source
  `design/volya/themes.volya.js` through `scripts/gen-theme.py`, which now also writes the panel, glass, tile, shadow
  and corner tokens for every style (Roadbook and Broadsheet unchanged).
- **Notion and HubSpot problems show on Home, staff see the Platform health on the Console tab (PB-13, app side).**
  When Notion or HubSpot stops working for you, an orange triangle appears on Home's top bar (red for an expired
  connection); hover it for one row per service and one action: an expired or revoked connection (401) has
  Reconnect, a rate limit (429; for HubSpot after Pacenote's retries) has Check again, an outage (5xx) has Open
  status page. A normal answer from the service takes the row away; a rate limit fades after 10 min and an outage
  after 30 min without a new failure. A Notion renewal that failed only because Pacenote's server was busy or
  unreachable does not show as expired, and a 401 on the meeting page after a call is checked with Notion once more
  before it does; the notes filled in on that page later (PB-127) count the same way. The service's row in
  Settings > Integrations says the same; a disconnected service loses its row. Scope, sharing and layout errors, this Mac's own network and a failed AI summary after the call are not shown
  there, and the Notion local copy and
  risk register do not feed it yet. Nothing of a token, key or reply is kept. For staff, the Console tab gets an orange (Warning) or red (Alarm) dot from the server's
  health check of external services (`GET /v1/console/health/summary`, at most every 15 min); without that answer
  there is no dot. **Not in this branch:** the server side of PB-13 (the 15-min check of Postmark, Notion, HubSpot,
  the API and the backup; Platform > Health; the banner; the Slack alert; its pytest) lives in the server repository
  and ships there; until it does, the staff dot never shows.
- **Word, Excel, PowerPoint and PDF files from Google Drive are read in full, and each source says what was read
  (PB-116).** A company overview in Drive that was a Word file came back almost empty: its link looked like a Google
  Doc, which Google's Docs access refuses, and the Word reader skipped text kept in content controls (a template's
  fields), so only a name came through. Now such a source says "an uploaded file stored in Drive" with Confirm in
  Google, also for a Docs, Sheets or Slides link (Pacenote takes Google's refusal of such a link as "an uploaded
  file"; any other refusal gets the same Confirm in Google); once confirmed, Pacenote downloads the file as it is
  (nothing is copied or converted in your Drive) and reads it on this Mac: Word with headings, lists, tables
  (also rows and cells inside content controls), content controls and text boxes (each read once, on its own
  lines); Excel (.xlsx) and CSV with every visible sheet by name, formulas as values and dates as dates; PowerPoint slide text with speaker notes; PDF text. The one
  exception is an old Excel .xls: Google turns it into a temporary Google Sheet in your My Drive (never next to the
  original, which is not changed, moved or shared), Pacenote reads that and deletes it at once for good, also after
  an error or a cancel; a copy left by a quit or a crash is deleted when Pacenote starts or prepares next, after 15
  minutes. This needs no new Google permission. If Google cannot open the .xls, the source says to save it as
  .xlsx. Hidden Excel and Google sheets are skipped, never read (the 0.10.0 rule), and the source says how many,
  for example "Hidden sheets skipped: 2"; an .xls on this Mac is read here the same way. A native Google Doc, Sheet
  or Slides confirmed this way is read through Google's API with every tab and every visible sheet (before: a plain
  text or CSV export, which for a Sheet is the first sheet only). Every source on the prep screen and in the
  sheet's sources report says Read in full, Cut with how much ("2000 of 5310 rows read"), or Not read with why
  (password, image, scan without text, .ppt or an Excel 95 or older .xls), in English and Ukrainian. The downloaded
  file is temporary: it waits in a folder only your Mac user can open, is read right away and deleted, also after an
  error, a cancel or a quit (leftovers are deleted when Pacenote starts); only its text stays in the project's
  `live/google` folder. A file confirmed with an earlier version is turned into that text the next time it is read,
  and its original is deleted. The privacy policy (PRIVACY.md, PRIVACY.uk.md) now says this: which Drive file types
  are read, that the download is deleted after reading, and that the temporary .xls copy is the one thing written to
  your Drive for reading.
- **Start call answers at once, and a double click starts nothing twice (PB-99).** Before, Start call froze the window
  for up to several seconds (the checks before a call ran on the screen's own thread), so it looked like nothing
  happened and people clicked again. Now Start call on Home (its main card and the "Start tips for this call" banner
  when a meeting begins), on a call's page and in Get ready shows Starting… the moment it is clicked (with a small
  spinner on all but the main card's button), stays disabled until the call starts or says why it cannot, and a second
  click does nothing; the checks run in the background. If the preparation check at the start of a call ever hangs, the
  call goes on without it after 20 s (a line in `logs/app.log`). A second click on Get ready brings the already open
  window to the front (with what was typed in it) instead of opening another one and adding the call to Up next twice.
  Opening Get ready no longer waits for the config and key reads of its background checks. A moment when the app cannot
  answer a click for more than about 350 ms (often from 250 ms) is now a line in `logs/app.log`
  (`stall: main thread busy 412 ms (screen home)`), so slow screens can be found on a real Mac.
- **Sales preparation follows the method and says what is missing (PB-112).** With the Sales call switch on, the
  Meeting Sheet asks one question per criterion of the call's method that is not known yet, and the Gaps block starts
  with one row per such criterion: "Budget: unknown, ask on the call" (or "partly known"), what is known with its
  source, what is missing, where else to look (the CRM, earlier calls of this client, their website, LinkedIn by hand)
  and the question to ask. An unknown criterion in the Qualification block reads "Unknown, ask on the call" instead of
  "Not found", so a sheet with little in the sources is a list of questions, not a wall of "Not found". Rows and
  questions go away when the criterion becomes known and follow a change of the method; your edits and deletions stay.
  A criterion you typed in counts as known (its row shows your text), a red one reads "known, a risk", and an approach
  method such as Challenger gets no rows (its criteria are your own moves). The live brief keeps the Sales-off wording
  and leaves these rows out; the method's questions stay only on the checklist and never count as answers, so a client
  question is not taken as answered and the background lookup still runs. Sales off: the preparation is the same as before. English and Ukrainian.
- **Sales calls scored by their method, plan vs fact (PB-113).** After a call with Sales on, the call page's Sales
  section scores each criterion of the chosen method 0 not covered, 1 partly, 2 covered, with a short quote (at most 20
  words) and its time, which opens the transcript line. Skip in the criterion's menu makes it N/A instead of a miss.
  Plan vs fact compares the criteria the prep had not known yet (the Meeting Sheet's Qualification block at the start
  of the call; a block prepared for another method gives no plan) with what the call reached, as a share; the next step shows its date and owner or "No next step"; Deal
  risks (by rule) and a short For the next call list follow. The Notion Sales section gets the same lines. It uses
  what the live tracker already found, no second model call. In the Team tab a team lead sees the scorecard of a
  colleague's sales call (short quotes and the kinds of deal risks; no stakeholder names, next step text, date or owner, or what is known) and plan vs fact per rep by
  week; **needs the server part:** `PUT /v1/calls/{id}/sales`, and `sales` in the call detail and `sales_plan_share` in the call list (rules/sales.yaml >
  after_call > team); with a server that does not have them the rest of the call syncs as before and the Team tab
  shows no Sales section. Sales off: nothing changes.
- **Invitation link opens the app, the app part of service emails (PB-14).** A `pacenote://invite/<id>` link (the
  Accept button the invitation email will carry) brings Pacenote forward on Settings > Account with the open invites
  fresh from the server, after sign-in if the app was closed (within 3 minutes of the click); joining stays a click on
  Join... in the app, the link never joins by itself. An invite that is no longer open (expired after 14 days,
  answered, withdrawn or sent to another email) opens Home with a notice asking the person who invited you for a new
  one, in English or Ukrainian; a damaged invite link gets the same notice, never the one about calls. The emails
  themselves (invitation, security notices, inactive account warnings, plan requests, new device sign-in, 2FA
  recovery) are server work and are not in this release.
- **Save and Cancel on a scheduled call respond (PB-134).** On the Setup tab of a call opened from the calendar, Up
  next or Home, Save now stores the call and closes the page, and Cancel puts the saved values back and closes it.
  Before, Save stored the call silently and Cancel reverted the fields but both left the page as it was, so clicks
  looked dead. If the call cannot be written on this Mac, Save keeps the page open with the changes on it and says so.
- **Pacenote's own Python and its packages update themselves after an app update (PB-131).** Before, only the recorder
  core followed a new app; a newer Python patch never reached a Mac that already had one, new package locks waited for
  someone to press Install, and yt-dlp went stale. Now, once per app version, in the background and never during a call
  or a transcription, Pacenote checks Python, the private environment, the recorder and the tips packages in that order
  and installs again only what is out of date. Python counts as current only at the version pinned in the app; the new
  one is checked next to the old one and swapped in only when it works, so a failed download keeps the Python that
  works. A failure keeps the previous version, shows the reason with Retry in Settings > Components, is written to
  `logs/setup.log` and is tried again 3 hours later. It also waits for other jobs on Pacenote's Python (a prep, the
  Notion mirror, memory). A call or a transcription started while a part installs waits for that part ("Try again in
  a few minutes"; a transcription starts by itself) and the update gives way after it; after the private environment
  is rebuilt, the recorder and tips packages are always put back first. Parts never installed are left to Setup, and a Mac using its
  own Python as the fallback keeps it. yt-dlp, when installed, is upgraded at most once a week. For the team:
  `app/buildtools/lock.sh python <3.13.x> <tag>` moves to a new Python patch (checked against the release's
  SHA256SUMS), the release step is in DEVELOPMENT.md, and a core test fails when the supported Python range or the
  lock's Python drift from `PY_VERSION`.
- **A link to a call page (PB-117).** The "..." menu of a past call page has Copy link, next to Open in Notion: it
  copies `pacenote://call/<id>` (the id is the transcript's name, so the link survives moving the call to another
  project). Paste it in Notion, Slack or a task; opening it on a Mac with Pacenote brings Pacenote forward on that call
  page, after sign-in if the app was closed (within 3 minutes of the click). A call this Mac does not have (removed, or held on another Mac) opens Home
  with the notice "This call is not on this Mac", never a system alert. New Notion pages of calls (and a page written
  again) get the same link as the last line of their Pacenote section, as text to copy. A web link for people without
  the app comes later.
- **Two-factor sign-in, the app part (PB-12).** Settings > Account > Two-factor sign-in: Turn on shows a QR code and
  the key as text for any authenticator app (Google Authenticator, Microsoft Authenticator, Authy, Apple Passwords,
  1Password; TOTP, SHA-1, 6 digits, 30 s) and is on only after the first good code. Then 10 recovery codes are shown
  once with Download and Copy; New recovery codes, Replace phone or app (the old phone works until the new one is
  confirmed) and Turn off each ask for a current code or a recovery code. Signing in with email and password asks for
  the code after the password (or a recovery code); wrong codes lock like wrong passwords; Google sign-in is not asked.
  The code prompt and the settings say what to do without the phone (a recovery code, or desk@bodco.pm for a support
  reset). After a support reset Pacenote opens Settings > Account with the setup once. When an organization requires
  it, the sign-in window shows the setup (with Sign out) and nothing else opens until it is on; a live call is never
  cut, the setup comes after it; it cannot be turned off. Optional: Touch ID or the Mac password when Pacenote starts
  with a saved sign-in (switch in the Keychain, never sent; a screen lock, the saved sign-in itself is not
  re-encrypted). **Needs the server part:** the routes in DEVELOPMENT.md "Two-factor sign-in";
  with a server that does not have them nothing changes except the new Touch ID switch. The staff Reset 2FA, the
  organization policy, the email notice and the console sign-in are server and console work.

- **An AI with no credit or quota left is caught before the call, and the notes go to another AI (PB-132).** A key
  can be valid while its account has no money left (a negative balance in Google AI Studio, an empty Claude or
  OpenAI balance), so the key check passed and the notes failed after the call. Now "no credit or quota" is its own
  state, apart from "key rejected" and "not answering"; a used-up Gemini quota shows as "quota reached".
  - **Check:** the smallest request (a one-word answer, a fraction of a cent) to each AI the preparation, the tips and
    the notes use, 60 s after launch, when Get ready opens, when a preparation starts and when a call starts; at most
    once per 30 minutes per AI. An AI found out is checked again at the next of these moments, so a top-up clears the
    warning without Check now.
  - **Before the call:** Get ready and the menu bar panel say which AI has no credit and name the one that takes
    over, or say "Notes will not be made".
  - **During and after the call:** an AI that runs out switches to the next one as a rejected key does, and the call
    page says which AI made the notes ("Notes made by Claude account").
  - **Settings > AI and the AI status icon** show the state with Open billing page.
  - What counts follows the providers' own error descriptions (Anthropic, OpenAI, Google), listed with sources in the
    docs; a short rate limit never counts. Logs and analytics name only the AI and the state, never a key, a balance
    or request text. Out of scope: the balance amount, buying credit.
- **A rejected API key is no longer offered as an AI, and you see it at once (PB-97).** Before, a Claude API, OpenAI
  API or Gemini API key that the provider rejected (HTTP 401 or 403) stayed in every AI picker, the automatic choice
  could still put a job on it, and the only sign was inside the key's details. Now a key that fails its check in
  Settings, or whose real run gets 401 or 403, is disabled in every AI picker ("OpenAI API · key rejected (401)"),
  and the jobs on it move to the next connected AI. A red banner on Home and on top of Settings > AI, a red line in
  the menu bar panel and a red dot on the menu bar icon say so, each with Fix, which opens the key. The mark clears as
  soon as the key passes its check (or a job on it answers again); a timeout or a lost connection neither sets nor
  clears it. The engine writes the status into `state/ai-routes.json` (`rejected`), the app reads it from there.

- **Tip quality is scored on a few prepared calls, on your own AI (PB-92, CQ3).** New switch Settings > General >
  Privacy > Rate tips on some calls, on by default and usable only with Help improve Pacenote on. It replaces the
  developer switch Settings > AI > Rate tips after each call, which is gone. After a prepared call of 10 minutes or
  more (enough tips and transcript, the other side speaking, not mostly muted), at most once a day and 3 times a week,
  the After the call AI saved in Settings > AI scores up to 20 tips against the transcript (useful 1 to 5, on time,
  correct, with "wrong fact" when the transcript contradicts a tip, concrete, repeated) and lists missed moments
  where a tip was needed. It never moves to another AI or the model on this Mac; an AI that is out or has a rejected
  key, economy mode or a provider near its limit skips the call. Budget guard on key routes: about $0.15 a call
  (fewer tips when the estimate is higher) and $1.00 a month, the spend shows in Settings > Usage with the other after-call work. It never
  runs during a call (a call that starts pauses it once) and stops at once when either switch is turned off. A call
  needs at least 3 shown tips of the scored kinds (tip, fact, answer), else it is skipped as "few tips". When the AI
  fails (a rejected key, no credit, or two errors in a row) the run ends at once with the scores so far, without
  further requests. Missed moments are checked against every card shown in the call, not only the scored tips; the
  call picture updates and other rows of the tips file that are not cards never count as shown tips. The
  result and the reason a call was skipped are written to the call's `.quality.json` on this Mac, and the scores
  are not shown in the app. For now the scores stay on this Mac: they go to Pacenote (as numbers and fixed codes,
  with both switches on, PB-93) only after a check of the new rubric on recorded calls turns
  `rules/quality.yaml > judge.send_scores` on. Until then the call's quality event carries only the local numbers.
  A malformed AI answer counts as one error and the run goes on; an unexpected failure ends the run as failed
  instead of leaving it running and holding a weekly slot; its log line in `logs/judge.log` names the error and the
  code lines, never the message. The privacy policy (EN, UK) now says that a scored call's transcript, up to about
  24,000 characters, goes once to that AI to find missed moments, and the switch's text says the scores stay on this
  Mac for now. Every call with a quality file now gets a final state in it, so its quality event is never left waiting: a project
  with the AI off is recorded as skipped (no AI request), a failure before the first request ends as failed, and
  calls a quit app left in the queue are picked up again 2 minutes after launch (older than 24 hours: skipped as
  expired; a run the quit cut off: ended, never sent).

- **Settings > AI: Sign in and Sign out for the Claude and ChatGPT accounts, and a Check that tells the truth
  (PB-98).** Each account row now says Signed in with a Sign out button, or Signed out in red with Sign in. Sign out
  asks first and runs the tool's own sign-out, so Claude Code or Codex in Terminal on this Mac signs out too. A
  session that was revoked (the sign-in file on this Mac still looks fine, but the last real request was refused) now
  shows Signed out, never signed in, and the provider card no longer says Account. A sign-in made in Terminal shows
  when the app gets focus or within 2 minutes, without a restart, and clears the "signed out" mark. Check no longer
  reads only the local sign-in file: it sends one tiny live request ("Reply with OK" on the smallest model) and shows
  the result with the time, or says it could not, because the tips engine is not set up.
- **Meeting Sheet: delete a fact, an agenda point or a question (PB-100).** Every item you can edit on the sheet page
  now has a trash button next to the pencil (also in the cards, My focus and a conflict on the Readiness tab). There
  is no confirm dialog: a line with Undo stays in its block for 10 seconds. A delete is kept like an edit:
  Refresh never brings the item back, and an automatic question you deleted (such as the budget question) is not
  added again. A value that replaced an older one goes together with its "was" value, and Undo brings both back.
  A delete marks its block as edited, like an edit: Refresh keeps that block as you left it, with no new or
  reworded items from the sources. If saving a delete fails, the save error shows and no Undo is offered.
- **Call language: the output language now follows the speech that was measured (PB-72).** The recorder counts the
  seconds of speech per language over the whole call, only for lines written to the transcript (on speakers the
  mic's echo of the client is not counted twice), and saves them, with the dominant language, in the call's
  `<stem>.recording.json` when the call ends and again after lines deleted in the transcript pane (deleted lines no
  longer count). The notes, Summary, Recap and follow-up default to that language instead of a guess from the language
  tags of the lines, so a call whose lines were tagged wrong still gets the right language. A switch of languages in
  the tips window keeps the seconds counted before it. A call that ends within a minute of its first speech saves no dominant language; the
  language with the most seconds is used then. Older calls keep the line tags.
- **Meeting Sheet: your own custom blocks (PB-101).** In Get ready, + Add a block now starts with New custom block and
  your library of custom blocks. A custom block has a title, an instruction (what it does on this call), its own
  sources (a file or folder, a source of the call, the transcript of a past call, a link or free text; a Markdown file
  can give only some sections, such as 1-4 by heading), an output format (Summary, Bullets, Table, Q&A, Checklist or
  Verbatim) and a length (up to 3, 6 or 12 points). The AI writes it from its own sources only; Verbatim is the
  Verbatim block itself, copied word for word and checked against the source. Save to library keeps a block for any
  call; added to a call it is that call's copy, so changes stay in the call until Update in library, and the library
  has Duplicate and Delete; if the library cannot be saved on this Mac, Get ready says so instead of Saved. Custom
  blocks move and hide like any block, several fit one call, and Refresh keeps them in place with their settings (a
  hidden one keeps its points and sources). During the call each one sits folded on top of the Brief tab in the tips
  window, next to the Verbatim blocks; Show text opens it in the scrollable reading box. Call sync never sends a custom block's settings
  (instruction, file paths, links, pasted text) or the path, link and title of its own sources, and the other blocks
  of the sheet never cite those sources.
- **Series: pick earlier calls into a series (PB-109).** The call page and call setup have **Series**: name the
  series, add earlier calls of the same project (newest first, with title, date, length and a search box) and take a
  call out. Calls with the same project and title still join by themselves, and Take out undoes that for one call. A
  call is in one series at most, calls of another project are never offered, and moving a call to another project
  takes it out of its series. Pacenote suggests calls with a similar title or the same people but never adds one
  without your click. A series you put together carries its own context like a regular one: its open commitments
  (added calls bring theirs at once, a call taken out takes its items along), the agenda points not raised, the
  standing goal and last settings, and the people of its calls; the preparation reads its calls and lists its open
  commitments first, on every preparation route (Claude, Codex, OpenAI, Gemini, local, API). A call you took out is
  no longer read by the preparation as a previous call of the meeting and its people are no longer offered. Old series
  and the series of existing commitments keep working unchanged.
- **Notion after a call: the call's own notes, no AI request (PB-127).** Sending a call to Notion no longer asks the
  AI for a separate summary, so it costs nothing and the Notion step adds 0 to the call's cost. The meeting page
  carries the call's Meeting notes: Summary, What happened, decisions, action items, risks and topics, and its
  decisions, action items and risks are the call page's own lists, word for word (your edits there included). The
  title is the meeting's name plus the topic from the notes ("Weekly sync: Release plan"). The page no longer waits up
  to 10 minutes for the notes: it is written at once with the transcript and "The meeting notes are being written",
  and the notes take that line's place when they are ready (if the app quits or updates first, or Notion refuses that
  write, it tries again after the next launch). Regenerate and a new page after a move to another project write the
  same action items as the call page too. When the notes fail, the page says so; Make meeting notes
  on the call page writes them and updates the page. The page needs only the Notion token now, no AI set for After
  the call. Decisions sent to the Notion Decisions database get Area, Door and
  Context from the same request that writes the notes, which also checks them against the project's active decisions
  for "Replaces ...?"; the write itself is plain Notion API (the automatic add after a call now waits for the notes,
  so it has them, also after Rewrite notes). Area is picked from the database's own options, kept beside the decisions
  snapshot; these register fields live in a file of their own, so editing the Meeting notes keeps them. Decisions
  from older notes get empty Area, Door and
  Context, and Trade-off, Alternatives rejected and Review trigger are no longer filled in. Model requests per call:
  one fewer for the meeting page (two when its reply needed a JSON repair) and one or two fewer for each decision added
  to the register (the spend ledger shows no
  `after_notion` or `after_decision_notion` rows any more). To see the count for one call: each after-call AI
  request in the spend ledger now carries the call's tag (a short hash, never its name), and once the notes are on the
  page, `logs/app.log` says how many AI requests the call made after it ended, by step (for example
  `ai_calls=3 (after_notes 3)` for a short call: its notes in one part, their merge and the Meeting notes). This count
  stays on the Mac; it is not sent with the usage statistics.
- **Regenerate leaves no second copy on the Notion page when a Notion error and a failed save meet (PB-63).** When
  Pacenote could not save which Notion blocks it wrote and Notion also refused to take them off again, those blocks
  stayed on the page looking like your own text, and the next Regenerate wrote the section once more beside them.
  Before each write Pacenote now keeps a small recovery note naming the blocks it is about to add; the next Regenerate
  removes the blocks left behind first and, until they are all gone, fails with a message and writes nothing new.
  It finds them by the ids Notion returned or, when even those could not be saved, by their exact text at the very
  place it wrote them, so a copy you made of that text elsewhere on the page and the old blocks of a page written by an
  older version stay.
- **Password flows described step by step (PB-110).** Nothing changes in how you sign in. Forgot password (app and
  console /login/forgot), Change password, Set a password on a Google account (no current password, Google is confirmed
  instead) and Connect Google on a password account were reviewed in the app and server code; the guide (14.1z3, EN
  and UK) now describes all four step by step, with what happens to your other devices and which email you get. New
  app checks pin the app side of each flow and that the texts they name exist in EN and UK (CoreChecks
  `passwordFlowsPB110`). Known gap: the console's own account page (/me) does not list your sign-in methods yet (only
  Organization > Members does); the guide says so, and the server fix is a follow-up task.
- **Sales: one method for the whole call and a clear Sales switch (PB-111).** A call set to General sales was prepared
  with BANT, while the live tips and the after-call summary followed General sales, so the plan and the result never
  matched. Now the method you pick is the one value of the call: the preparation (the Meeting Sheet Qualification
  block), the live tips and the after-call summary all use it unchanged. Get ready shows a Sales call switch instead of
  a small checkbox, on the page and in the compact setup, with the method picker right below it. The main list has
  four methods: Essentials (the new name of General sales, still the default), SPICED (marked Recommended, for
  discovery calls), BANT and MEDDPICC; MEDDIC, GPCTBA/C&I, SPIN, Sandler and Challenger are under More methods. Each
  method has a one-line "when to use" in the menu and under the picker. Picking a method in the Qualification block
  header (while you get ready or on the prepared sheet) changes the call's method too, before the call starts; during
  the call it is read only (the live tips keep their method). If the method changes after the sheet is prepared, the
  Qualification block says "Prepared with BANT; the call uses SPICED" with Refresh. One default
  for the call and the sheet (Essentials, was BANT for the sheet). With the switch off nothing changes for the call.
  Settings > Projects uses the same picker.
- **Console tab: Open in browser no longer says Google only (PB-11).** The hint on Open in browser and the guide
  (14.1z8) said the browser asks for Google. Since server 0.16.0 the console in the browser also signs in with email
  and password and has Forgot password?; the hint and the guide now say so. A password session opens the
  organization and your own pages; Platform still asks for Google. The guide also no longer says Platform never
  opens in the app (it does in the Console tab since 0.19.0). No change to how the Console tab signs in. The website
  privacy and terms pages (EN and UK, updated 25 November 2026, not published yet) now say that
  the account is required since 0.22.0, password sign-in keeps only an Argon2id hash, service emails go through
  Postmark, and the team view of 0.20.0 is described.
- **Meeting Sheet: a Verbatim block for text that must stay word for word (PB-102).** + Add a block now offers
  Verbatim, as often as you need it in one call. In its Settings you give it a title, a source (a file of the call,
  any file, or pasted text) and, if you want only part of a Markdown file, sections such as 1-4 by heading. The
  preparation copies the text unchanged, never through the AI, and checks the copy against the source after the sheet
  is written: if they differ (or the file is gone, or the sections are not there) the block says "Not copied" with
  the reason instead of showing text; a block with no source chosen yet says so, and the rest of the sheet still
  opens. The block moves like any other (for example first after My focus), keeps its
  place and settings on Refresh and takes the new text when the file changed. During the call it sits at the top of
  the Brief tab in the tips window, folded; Show text opens it as a large scrollable teleprompter that keeps its place
  while tips arrive. Headings, lists and emphasis are kept on the sheet page, in the tips window and in the exports.
  For a project kept on this Mac only, the block stays on this Mac: call sync does not send it. For a project kept on
  the Pacenote server it is uploaded with the call's Meeting Sheet, encrypted, visible only to you, like the rest of
  the sheet (the sheet copy a lead sees never includes it). When the next call of the series (or project memory)
  reads this sheet again (also the search during that call), it reads it without the Verbatim text.
- **Product analytics: call and tip quality events (CQ4, PB-93).** Two new events in the catalog
  `rules/analytics.yaml`: `call_quality`, one per live call once its quality file `<stem>.quality.json` is final
  (tips shown, late tips, delay p50 and p90, retracted, the PM's own ratings, open questions, type, length,
  preparation and the reason it was or was not scored; on a scored call also the average usefulness, timely, correct
  and concrete shares and the scoring AI's provider and model), and `tip_scored`, one per scored tip (20 at most:
  kind, usefulness 1 to 5, on time, correct, concrete, repeated, a reason code, delay, the PM's own rating). Only
  numbers and fixed codes; the judge's written reason, the tip text and its id stay on the Mac. The scores go only
  with Help improve Pacenote and Rate tips on some calls both on (new setting, on by default; its Settings row comes
  with the judge, CQ3); an organization's analytics policy sends the call's numbers, never the scores, and turning off Help improve
  Pacenote drops scores still waiting in the queue even for such an organization. A scoring that one of the two
  switches stopped while it waited or ran (the judge marks it `send: false`, or `why` off or analytics_off) sends no
  `tip_scored` and a `call_quality` without scores, even when the switch is back on by the next look. Each call is
  sent once (`sent` is written into the file before its events are queued). The app looks for final quality files of
  the last 14 days at launch and every hour, so a call goes within the hour after its file turns final (CQ2 writes it
  after the call ends, the judge later), also after a quit; a call whose file turned final while nothing could be sent
  is closed and never sent later. New lists `quality_skip`, `quality_correct`, `quality_reason`, `quality_rated`,
  `quality_tip_kind`, and the console sub-screen `console_analytics.quality` for CQ5. PRIVACY and TERMS (EN and UK)
  and the Help improve Pacenote text name the scores. Nothing writes `quality.json` yet: the events start once the
  local metrics (CQ2) and the judge (CQ3) are merged, so merge this after them. The server's rollup (`app.analytics_rollup`,
  migration 0013) counts both events and their values like any other: per event, and per parameter its 10 most
  frequent values with the rest as `other`, so no server code change; the Quality page (CQ5) reads the raw events. **Deploy order:** copy the catalog byte for
  byte to the server's `analytics_events.yaml` (and the research copy) and deploy the server before this app
  version; an older server drops both events as unknown.
- **Product analytics: a real preparation signal on calls (PB-89).** `call_started.has_brief` was always false in
  every version up to 0.27.2 (it read a field no call ever had), so analytics before this release say nothing about
  preparations. Now `has_brief` is true when a preparation was chosen at the start (Pacenote's own pick by title and
  time counts too), and `call_started` also sends `sheet` (quick, expert or none, the chosen preparation's Meeting
  Sheet mode) and `from` (home, menu_bar, upcoming_page, notification or sheet). The Start call form sends the place
  that opened it when that is known; a start from the tips window, or from a form opened by hand, sends no `from`
  (the list has no value for them). `call_ended` gets `brief`: none, chosen, auto (picked up by the
  engine itself) or late (a preparation that finished during the call), read from the call's own files at its end.
  The local usage log's `has_brief` is fixed the same way. Catalog `rules/analytics.yaml`: new list `brief_kind`.
  **Deploy order:** copy the catalog byte for byte to the server's `analytics_events.yaml` and deploy the server
  before this app version; an older server drops `call_ended.brief` as an unknown parameter. Copy it in the same
  step as the merge: CoreChecks and the server's pytest compare the two files.

- **Team calendar: a team lead sees the team's calls on Home (PB-115, SX1).** A team lead (and C-level on Enterprise)
  gets **My calls / Team / All** next to Recent calls on Home. Team and All add **Team calendar** (the team's shared
  events under way or in the next 36 hours, with the person's name, the number of people and Join) and put the team's calls of the
  last 14 days into Recent calls, each with the person's name; a click opens the same read-only call page as the Team
  tab, with what the role allows (the lead's own calls and shared events stay under My calls only; if loading fails,
  the lists already on screen stay, and an empty Team calendar says it could not load instead of "shared nothing"; signing out or another account signing in on the same Mac clears them at once, so the next person never
  sees the previous lead's team). Settings > Integrations > Calendars gets **Share my calendar with my team lead** (on
  by default) and a list of every macOS calendar and every Google calendar connected in Pacenote, each with its own
  **Show to my team lead** box. A ticked calendar shares all its events, an unticked one nothing, and every calendar
  starts unticked, so nothing is shared until the person ticks one. One meeting in two calendars (a macOS copy of a
  Google event) is shared when either calendar is ticked. The switch and the ticks belong to the Pacenote account: another
  account signing in on the same Mac starts with nothing ticked and sees the Home line again, and turning the switch on there never undoes your off. Only the title, start and end, the number of other
  people and the call link of a shared event leave the Mac. Events hidden with Not my call stay. There is no privacy filter: an event marked private or confidential in a ticked calendar is shared with its title like any other; only the tick decides. Onboarding mentions it,
  and people in a team get a Home line once whose **Choose calendars** opens the list; neither the line nor its
  buttons send anything. Sharing works with exactly one team organization where someone sees the person's calls; with
  two or more it shares nothing. A change applies at the next sync (within about 5 minutes), and off or unticking
  everything sends one empty set, which removes the person's events from the lead's view; signing out on this Mac sends it too (best effort, also right after launch, and no older set can land after it).
  A call link is shared only when it is a Meet, Zoom or Teams https link, and only up to its path: a Zoom passcode, a
  Google account email or Teams ids after the `?` stay on the Mac (Join may then ask the lead for the passcode). PRIVACY
  and TERMS say so (EN and UK). Just after the organizations change or another account signs in, Team calendar says
  it is loading and loads again at once, instead of saying the team shared nothing. A second Mac that never shared
  anything sends nothing, so it never empties what the first Mac shared (the docs say how two Macs that both share
  behave). **Server:** needs `PUT /v1/calendar/shared` (with `org_id`) and `GET /v1/team/calendar` in the server
  repository (contract in `docs/team/README.md`); until it has them the app shares nothing, shows an empty Team
  calendar and reports no error, and asks again only every 6 hours. A set the server refuses is not sent again for an
  hour, while a changed set still goes at the next sync. Team calendar says "1 person", not "1 people".
- **Starting a call stops a running Regenerate for good (PB-64).** Before, a call started during Regenerate ended only
  its notes step: a Notion page write or a follow-up request to the AI that was already running kept running during the
  call, and a Notion page write that was still waiting for the Notion sign-in check could start after the call began.
  Now a call start ends whatever step of Regenerate is running (notes, Notion page or follow-up), together with the
  Claude Code or Codex command a step runs, and waits until it has stopped before recording begins (a few seconds at
  most), and a Notion page write that had not started yet does not start. A Notion page stopped in the middle keeps
  its text: at worst the old and the new text stand together, and the page stays out of date.
  What was not written again stays out of date, as before; press Regenerate after the call.
- **A warning when your mic stays muted in Pacenote (PB-104).** On 24.11 the mic was muted in Pacenote 7 s into a
  call and stayed muted for 39 min with no sign of it, so the tips never heard you. Now, once the other side has
  talked for 60 s in all since you muted, the tips window and the menu bar panel show "Your mic is muted in
  Pacenote" with one Unmute button, and the menu bar icon keeps an orange dot while it is open. The warning never
  takes the focus and stays until you close it, unmute (any way) or the call ends; once closed, a new one comes at
  most every 5 min while you stay muted. A call that ends muted gets a closing line in the transcript, the meeting notes list each muted
  span under Unclear ("Your mic was muted in Pacenote until 10:39:07 (39 min)"), and a question to you from a muted
  span is "Not heard (mic muted in Pacenote)" in the call summary, not "Unanswered". It is not counted as an open
  question anywhere else either: the call page, Home and its stats, Series, the after-call screen, the Deal tab, the
  follow-up draft (which calls it not heard) and the project assistant's call facts; editing the open questions on the
  call page keeps it as it was. The notes model and the Meeting Sheet check are told which spans were muted, so a
  question from them is not called open or "Not answered" only because your words are missing.
- **Claude account usable again after signing in (PB-96).** Get ready no longer blocks the build with "Claude account
  is out right now" after you sign in again: the sign-in check (when Get ready opens, at its Check step, when you come
  back to Pacenote with Get ready open, and after Connect in the app) ends a signed-out mark on its own, no state file
  to edit. A limit or credit mark stays until its time. Get ready, its Check step and the Start call hint now show an
  AI as out only until its next check (its reset time, or 15 minutes), the same rule the preparation already used; the
  line goes away on its own within about 10 seconds of that time, with the window left open. At
  launch the jobs on the Claude or ChatGPT account stay where they are until the sign-in check answers, so Settings >
  AI no longer moves them to another AI and back (and a choice you made is kept).

- **Tasks from the after-call notes keep to the call's client (GraphRAG, PB-73).** When one project holds several
  clients, the tasks that the Meeting notes' Action items add to the register now carry the call's client, taken from
  the client scope of the call's Meeting Sheet (PB-70), just like the tasks written during the call. A later call
  for another client never joins them with its own tasks or suggests them as the same task, even when both
  series share a title such as "Weekly sync". The Tracker of the other client's call leaves them out too: a Tracker
  item now belongs to the client it was written with (during the call or from the notes), and only an item without
  one is placed by its series, call name or text as before; the folder search and project memory follow the same
  rule. When both clients have a task with the same text, the other client's one no longer hides the call's own one
  from its Tracker, and the preparation's "Kept to" note counts every Tracker item it left out. A call without a Meeting Sheet, or one where the
  preparation could not tell the client, works as before. The GraphRAG benchmark now reads a call's Tracker the way
  the preparation does, within that scope: the other client's "item 13" in a call's Tracker drops from 4 to 0, and
  no other number changes.
- **Project memory, step 4: topic summaries and questions over all time (GraphRAG G2 S4, PB-87).** Still behind the
  flag `evidence_store` (off by default); with the flag off nothing changes and nothing new is sent. With it on and
  AI reading on, a pass ends by grouping what it read into topics (one client per topic, the same topics every time
  for the same sources) and writing a short dated summary of each new or changed topic with the after-call model,
  inside the same per-pass and daily ceilings, paused by a call like the rest of the pass. "Topic summaries: only
  when asked" leaves them to a preparation or a question about a topic. Every summary sentence names the facts it
  comes from; a sentence without one is dropped, and a summary is never counted as a source or as a confirmation.
  A sentence is shown only while every fact it names is allowed for the call that asks: hiding a call, a document
  that lost access, a deleted file or a file skipped for one preparation hides the sentences written from it (the
  other sentences of the topic stay) until the topic is summarised again, and a replay of an earlier call never
  sees a summary written after it. A call for one client never gets another client's topic, not even a sentence
  that names only shared facts, nor a summary written from a line about another client of that call (also when
  that client got its folder after the summary was written: the new folder clears the summaries that read those
  files until they are written again), and a sentence that states a fact of a decision the PM marked as replaced is
  not shown. New commands for the app and the skill: `evidence topics` (summarise now) and
  `evidence global` (a topic's summary and its dated timeline; never during a call). The benchmark now evaluates
  every gold row: the timeline of "What happened with SSO since October?" finds 3 of its 4 facts in order (the
  fourth is said on a call with no link to SSO); no future, client or excluded fact leaks, and on the small set a
  summary sentence written before a call was hidden is filtered out at question time.
- **Project memory, step 3b: which AI reads the sources and how much it may spend (GraphRAG G2 S3b, PB-103).**
  Nothing changes for the PM: the evidence store stays behind the flag `evidence_store` (off by default), no setting
  is shown and no AI is asked while the flag is off. With the flag on, indexing is its own AI job (`evidence`): the
  cheapest model of the chosen AI reads the sources (Claude Haiku, GPT-6 Luna, Gemini 3.5 Flash-Lite, the Codex
  default, Claude Code's smallest model or the model on this Mac) and the after-call model will write topic summaries,
  as the owner decided on 24.11; the models are listed in `rules/ai.yaml`. When that AI is not connected, out or at its
  monthly limit, indexing moves only to the model on this Mac, never to another cloud AI. A cut answer from OpenAI or
  Gemini is now paid once (the second, longer request those providers make for other jobs is off for indexing) and is
  split into smaller parts instead; the model on this Mac gets exactly the 2,000-token limit and says when it cut an
  answer. Every pass stops before the request that could cross the per-pass, per-project-day or all-projects-day
  ceiling (dollars, percent of a plan's 5-hour limit, or minutes on this Mac), pauses when a call starts and stops a
  request in flight within 2 seconds. An opt-in setting goes on with the model on this Mac at the per-pass ceiling
  (off by default); a daily ceiling always ends the pass; a missing local model stops the pass with "off". The
  settings the PM picks in the app are honored: "Use AI to read sources" off sends no project text to any AI, the
  PM's own ceilings and local overflow apply, and with the model on this Mac off in the chain indexing never moves to
  it (an AI that is out or at its monthly limit then sends nothing). A pass on a paid API never runs on a model whose price
  Pacenote does not know: it stops with "off" before the first request, and the cost estimate marks it unpriced with
  no amount instead of $0. Spending is counted on the model that actually answered. `run.py --extract <route>` now also records precision,
  recall and the multi-step and paraphrase answer rates of a real AI's extraction next to its size and cost; it has
  not been run on a real AI yet, so the estimates still use the assumed 500 output tokens and 2,000-token catalog.
  It replaces the recorded answers only when the whole run finished on the chosen AI, so a run stopped at a ceiling
  or by an error leaves the fixture as it was.
- **Tip quality numbers on every call, on this Mac (PB-91, CQ2).** After each call Pacenote writes the call's quality
  file (`<call>.app.quality.json` in the call folder's `.work/`): how late the tips came (lag from the line that
  triggered them to the moment the card first appeared, its short first line included, p50 and p90, how many over
  20 s, for every card and for the engine's own tips and fact cards alone, HELP NOW answers and the wrap-up not
  counted), how often a topic came back (repeats per topic), what you did with the tips (ratings, pinned, hidden, the
  questions you typed, Shorter presses, HELP NOW; the app's own context refresh is not a question) and the questions
  to you (open at the end, not heard while muted). It is counted from the call's own files with no AI, no cost and no
  network, in the background after the tips engine ends, so the notes do not wait for it. The file stays on this Mac
  (call sync does not send it) and moves with the call. Its numbers go with product analytics as `call_quality`
  (PB-93) only once the file is final, which needs the call's scoring decision from the judge step (CQ3); until then
  nothing from it is sent. The tips window now keeps a per-call list of the cards you hide or pin (`.actions.jsonl`,
  a short hash of each card's id and the time, never the text). These are the "before" numbers for the live tips
  work; `python -m livetips_m0.quality --md <call>` measures a saved or replayed call the same way. Nothing changes on
  screen.
- **Project memory in the app, behind the same flag (GraphRAG G2 S5, PB-88).** Still off by default; with
  `"features": {"evidence_store": true}` in `config.json`, Settings > AI gets a Project memory row: one line saying
  that project text goes to the AI provider chosen for indexing and what the first index is estimated to cost (not
  available yet until AI reading is calibrated), the off switch, the AI used for indexing (it never falls back to
  another cloud AI, only to the model on this Mac), ceilings per pass, per day and for all projects a day, topic
  summaries, Pause, and per project its status, Index now and Delete. Each project keeps one memory through a rename
  or a folder change. A pass runs after a call's notes, 10 minutes after folder changes, hourly while the Mac is idle
  on power, or on Index now, and never during a call. Hiding a call, a document that lost access and the supersede
  click reach the memory at once, also during a call. A Notion page the Notion mirror can no longer read (its
  database no longer shared, or deleted or unshared, found on a full mirror run) leaves the memory the same way as
  a Google document that lost access, and comes back once the mirror reads it again. The Tracker snapshot includes the HubSpot tasks already loaded
  (keyed by portal and task, so a task linked to a commitment stays one task), and deleting the memories of projects
  no longer in Pacenote asks first. A hide, unhide or lost access that happens while a pass runs is not undone by
  that pass (also when the app quit while the pass ran: at launch the current lists go again), hide, unhide and
  lost-access requests of a project go one at a time so a newer list always lands last, Delete is unavailable while
  that project's pass runs, deleting a project's memory keeps its list of
  documents that lost access, a pass queued before a call waits until the call ends, and a project added since
  launch gets its memory at its first hide, sheet, folder change or pass instead of at the next launch. Indexing set
  to the model on this Mac (also through "same as after the call") stays on it when that model is removed or
  missing, so project text never moves to a cloud AI (once AI reading lands, that pass stops with "Local model not
  installed"). Indexing that follows the AI of after the call also stays on that AI when after the call moves to
  another AI by itself (a key removed, an account signed out or a new one connected), so project text never goes
  to a provider not chosen for indexing. A pass the engine skipped as busy no longer counts as a pass for the hourly
  idle check. With the
  flag off nothing changes.
- **Project memory, step 3a: how an AI will read the project's sources, tested offline (GraphRAG G2 S3a, PB-86).**
  Nothing changes for the PM: the evidence store stays behind the flag `evidence_store` (off by default), no setting
  is shown and no AI is asked yet. This step adds the extraction rules (`rules/evidence.yaml`, the output schema and
  the generated skill section), the prompt with a fixed cacheable start and a catalog that never holds a name only
  another client may see, the check of every answer (each quote verbatim at its lines, a hedge word anywhere keeps a
  promise a proposal, notes never confirm), the cache that never reads an unchanged part again (after an edit
  elsewhere in the file, a revert or a move) and the indexing pass, all driven by a fake AI in tests. The G0 benchmark
  now replays a checked-in extraction of its test project: answers written offline for the test, not by a real AI.
  With it, C answers 5 of 6 questions that need linked facts (B: 0), modality is right on every modality question,
  and no fact said only in notes counts as confirmed. An answer item of the wrong shape (a missing key, a wrong
  type, lines that are not two numbers) is dropped on its own, an answer without one of its three lists gets the one
  repair retry, a known task is named in the catalog only as the part's own client sees it, and a cached part keeps
  every item even when one of its passages runs over 60 lines. The benchmark run fails when a recorded answer does not
  parse, when the recording has no gold hash to check, or when no B result exists to compare C with. Sending text to a
  real AI, the spending ceilings and the per-AI models come in step 3b (PB-103).
- **Project memory, step 2: a harder benchmark for it (GraphRAG G2 S2, PB-85).** Nothing changes for the PM; the
  evidence store stays behind the flag `evidence_store`. The G0 benchmark gets a second gold set of 39 questions
  (questions that need two or three linked facts, other wording and another language, replays as of a past date, a
  task closed and a decision superseded later, a reverted file, excluded, deleted, revoked and hidden sources, a
  client folder with no call yet), a seeded 2 MB set of distracting project text, and two new variants over the store:
  B (text search over every call and file) and C (B plus the store's entities). With the flag on, the store's search
  also ranks by meaning when the caller passes a query vector from the bundled local embedding server (preparation
  only, never during a call). Its gate also asks every question the way a call does (now, with the PM's exclusions)
  and checks that nothing from another client or an excluded source comes back; a failing gate makes the benchmark run
  exit with an error.
- **Project memory, step 1: a local evidence store behind a flag (GraphRAG G2 S1, PB-84).** Off by default (feature
  `evidence_store`), nothing changes for the PM yet. With the flag on, `python -m livetips_m0.evidence` keeps one
  SQLite file per project in Application Support (never in the project folder): every file, call, note, the
  commitments register and the Tracker snapshot as dated revisions and snippets with quotes and locators, decisions
  with stable ids that survive "Add to Notion", the PM's supersede and reject edits, and a search that applies the
  call's client, hidden calls, revoked documents, deleted files and a replay date before ranking. A hidden call or
  revoked document is never searchable or embedded, even while a pass or a rebuild runs, and a renamed or moved file
  takes the client of its new path. A client folder created later also covers the calls and Tracker items that
  already named that client. A commitment of another client stays out of the search even after it moved to another
  project or was joined to a task of this client, the same rule the folder search already applies; such a joined
  task keeps its own name and status for this client, and the other client sees only its own mention. A Tracker item takes the name and status of each new snapshot,
  and a replay date shows the ones it had then. A claim the PM rejected is not shown in an entity's timeline either.
  A fact a revoked document states stays out of the search after the clean-up too, even when another file says the
  same, and the clean-up first applies any hide or revoke still waiting in the queue. A replay date never shows a
  decision or risk that a later version of its notes, `decisions.md` or Notion links file added, and a decision
  removed from its notes is no longer shown as current. No model, network
  or embedding request is added (vectors only from the bundled local server when it runs). LLM extraction, topic
  summaries and the settings row come in the next steps.
- **Preparation no longer mixes in another client's facts (PB-70).** When one project folder holds several clients,
  Pacenote first decides whose call it is (the other side's company, else the call's title, matched to the client
  folders of the project, such as `docs/acme` and `docs/globex`; the call's own folder must match a company of this
  call or of an earlier preparation, so a project with only topic folders is never scoped). The preparation and the
  search during the call then leave out the other clients' files and earlier calls, their Tracker items, and their
  lines and sections in the decisions and the Current State page. Items without a client stay, a file or folder you
  add by hand is always read, and when the client is not clear nothing is hidden, in the preparation and during the
  call alike. Not yet scoped: the tools of the optional call agent. On the G0 benchmark: facts of the other client in
  the preparation 11 -> 0, in the live search 4 -> 0, with the same coverage.
- **One task across calls in the commitments register (GraphRAG G1, PB-51).** A task named again on a later call joins
  the older item instead of becoming a new one when both have the same Notion page or HubSpot task in the same
  project and not of two different known clients (for now in the register's migration only: a new item gets its page
  or task later), or the same explicit reference ("item 13", "пункт 13"; not a bare "#1") for the same person in the
  same project and the same known client; an item's client comes from every mention joined into it, so an item that
  already holds an Acme mention never joins or is suggested for Globex's task. A call's client is the one its
  preparation decided (PB-70 client scope), so two calls both called "Weekly sync" but scoped to Acme and to Globex
  never join or suggest each other's item 13. Without a known client the same reference in one meeting series is only
  a suggestion, so Acme's item 13 and Globex's item 13 never merge even when both meetings are
  called "Weekly sync". A similar task without an ID or a reference is a suggestion too until the PM confirms it; the
  PM can reject a suggestion or undo a link and that pair is never joined again (an undo gives each item back its own
  status, due date and done, and what was done on either while joined stays with it), and the PM's latest edit gives the
  joined item its wording. Names follow the aliases of the voice library the app keeps; people who only share a first
  name are at most a suggestion. A "we will try" promise is a proposal, not an open commitment; "try to", "maybe" and
  "if possible" count only when they open the task ("send the deck by Friday, maybe earlier" and "fix the crash when
  users try to export" stay agreed, and so does quoted text such as "fix the 'try to login' banner"), and `python -m livetips_m0.commitments agree <live folder>
  <id>` makes a proposal open (Rewrite notes moves a proposal to the renamed speaker like an open task). The first write
  migrates the register by appending events only (in about a second for 1000 items, never closing or reopening a
  task), and `python -m livetips_m0.commitments rollback <live folder>` undoes every migration it holds; an older app
  ignores the new events, and moving a call to another project no longer hides a task joined from another call. On
  the G0 benchmark duplicates went from 6 to 5 (0 once the PM confirms the 8 suggestions), wrong identity from 5 to 4
  and "we will try" kept as agreed from 2 to 0: [docs/en/bench/g0-baseline.md](docs/en/bench/g0-baseline.md). Joins
  and proposals apply to the engine's register (tips and the skill); the app's Tracker window does not read them or
  show the suggestions yet.
- **Team/quality: a call context benchmark for GraphRAG (G0).** No change for users. `spikes/m0/bench/g0` replays three
  invented calls (two clients that both have an "item 13") through the current preparation, live lookup and
  commitments register, offline and without a model, and prints one table: preparation coverage and scope leaks,
  live answer rate and lookup latency, duplicates, cross-client items and "we will try" items kept as agreed. The
  baseline of the current code and how to rerun it: [docs/en/bench/g0-baseline.md](docs/en/bench/g0-baseline.md).
- **Team/quality: two engine tests no longer fail on a busy Mac (PB-43).** No change for users. The streamed gist
  test and the orange rate test replayed the demo call at 40 times wall time, so a loaded machine (a parallel
  `swift build`) aged the lines past the 20 s freshness limit or spread two tips past the rate window. They now
  run on a call clock the test moves line by line, as the golden replay does (PB-5); the rate test is back on the
  normal 45 s window, and a new test checks that a slow machine gives the same tips and timings. The command-line
  replay keeps its own small test (files written, an old output folder starts clean).
- **Research this website (2026-11-22, G6):** a link to a company's site now has a Research this website button in
  Sources, in Expert and in Quick. It shows a plan first (pages ordered by the call goal and type, 15 pages
  by default and up to 30, a cost line for your AI route, and the reason for every page left out), then reads the
  ticked pages one by one with progress and Cancel. Every AI route reads the same stored copy of a page. Copies are
  kept in the hidden `.work/web/<host>` folder inside the call folder, which Google Drive may sync. The page budget uses
  square - and + buttons, the cost sentence has its own line, the page list no longer scrolls inside the page, and a line
  explains why more pages cannot be ticked when the budget is reached. In Quick, the summary line says how many pages
  of the site were read, and the link field placeholder is shorter. Once a read is finished or cancelled,
  the panel shows only the result: the plan controls, the page counter and the cost estimate are hidden, and a page that
  could not be read has an x instead of a tick. Failures to plan a site are worded in your language, and the route name
  reads as a label in the cost and privacy lines. A redirect is followed only to a page robots.txt allows, two reads of
  one site no longer stop each other, nothing is read while a call is being recorded (a call that starts stops a read in
  progress), and if the reader ends early the pages already read are kept with a message and Read again. Planning
  follows the same redirect rule as reading, and a call that starts also stops a plan in progress; Cancel and a
  starting call make no further request, even inside a redirect or a robots.txt lookup. Removing a website while it is
  being planned or read stops the work first. Empty and cut pages are carried from the research into the built report
  (an empty page is listed and never sent to the model, a cut page is reported as truncated), and a website read
  automatically at build time follows the same private-address and redirect rules as the crawler. In Quick, the
  pages read are counted per site. The reason a page is ranked
  is worded in your language, a private address is reported as such (not as robots.txt), also when it is
  wrapped in an IPv6 6to4 address, and nothing from
  researched pages is sent to Pacenote by call sync: every fact the AI wrote while it had those pages (whatever
  source it names, also after you edit it or remove the page and refresh), the Gaps notes that repeat such a fact,
  a question for the call made from such a fact (Add question on its gap, or Keep both, ask on the call on its conflict),
  the meeting goal when the AI wrote it from those pages, their titles, addresses and quotes (only the site name goes),
  and the sheet's refresh history stay on this Mac. A link to
  another site found on the pages is suggested under its address; the site's own link text shows only in the
  suggestion and is never saved as the source's title. Call sync sends every link source without its query, fragment
  or login, where a token may sit. The plan footer says that Google Drive may sync the copies to colleagues.
- **Quick prep takes a link (2026-11-22, FB7):** the Sources line of Quick has a Link to add field, so a link no
  longer needs Expert.
- **The call language is kept in the transcript (2026-11-21, PB-30, FB1):** with Ukrainian + English, English speech
  of the other side no longer comes out translated to Ukrainian, mixed, or in Icelandic or Russian. With two or more
  languages, each line is written in the language spoken; the main one is the language spoken most so far (after the
  first minute of the call), not the first in the list. A language outside the set is written in the main language
  and the line is marked `translated_from` in the call's `.timing.jsonl`; Russian is never written (redone in the
  main language, also a short "Пока."; even when English is the main one). A short reply in another language keeps
  its own language. On a one-language call the language is forced (no detection), so no marker. Whisper's stop-phrases on silence ("Дякую за перегляд!", "Thank you for watching", "Bye") are dropped when
  the line is short and its speech is near-silent; the same words in a normal voice are kept. Rules: `rules/asr_filters.yaml`.
  A marked line that is still Russian or in a wrong script is translated in the background (a local model through
  Ollama first, else the AI route from Settings > AI, which the app passes to the recorder for the call, when the call
  may use the AI; a local answer that is still Russian or in a wrong script falls through to that route; text only,
  never audio; the live recorder never waits, 15 s per request): the translation replaces the line in the live
  transcript at once (tips window and tips engine) and in the saved file when the call ends, and `.timing.jsonl` keeps
  the original and `translated_from`. A call request cannot set the translation command (it comes only from the app's
  `config.json`). The text goes only to the AIs you allowed for live tips (the same chain and exclusions: never the
  Gemini account or the model on this Mac through the route), and only when the app launches the recorder for that call with
  permission: without it, whatever `config.json` or the environment holds, only the local model is used and the recorder
  gets no key. A translation of several lines is saved as one row, and in the live pane it changes the row of its own
  channel (you or the other side), even when the row is read after the translation, and even when the recorder dropped
  an echo of your mic in the same second (the writer publishes each row's id when it appends the row). With no route the marked line stays. A short out-of-set phrase now uses the call's
  main language (not the previous line's); "Субтитри зроблені спільнотою" and "Subtitles by" are dropped only on
  near-silence, like the other stop-phrases. Every line of a Latin-script language outside the set (French, Spanish,
  German...) is translated, also when the foreign text is in the call's own script (French marked as English) and Whisper was sure of it: the model answers
  SAME when the line is already in the target language, and an answer that only repeats the text is not used (the
  next route is asked, else the line stays marked). The local model is used only on this Mac (redirects included,
  never through a proxy); a model server elsewhere gets the text only with the call's permission. Two identical rows
  from one speaker stay two lines in the live view, and the end-of-call rewrite does not add a translated row to the
  tips engine a second time, nor drops it when the engine first reads the file after the rewrite. A line from outside
  the set is translated into the language it was written for (the main one), also when Whisper wrote it in the
  other language of the call (French with English as the main one, written in Ukrainian letters); Ukrainian heard as
  Russian stays Ukrainian. A failed translation is logged with its route and the reason (a timeout, an exit code,
  a bad answer), never with the text.
  A marked row now ends with the language the speech was in, ` (← fr)` (the start of the row is unchanged), and the
  transcript pane shows "translated from fr" next to it, whether the translation succeeded, the model said SAME or no
  translator answered. When the saved transcript is replaced at the end of the call, the pane reloads the new file
  (by its identity, also when it is longer) instead of adding it again or reading it from the old offset, and the tips
  engine keeps each row's own id and speaker when one speaker's translated line matches another speaker's words in
  the same second (rows already read are matched by their place in the file, also when the engine joined mid-call,
  and a row from before the join never gives its id to a later row with the same words).
  Belarusian or Bulgarian heard on a call is marked and translated into the call's main language, Ukrainian or
  English, also when Whisper wrote it in Cyrillic on an English call (the model answers SAME when it was Ukrainian
  after all); Ukrainian heard as Russian still stays unmarked. A translation that is still in another language of the
  same script (a French paraphrase instead of English), or only keeps part of the original ("Bonne soirée" for
  "Passez une bonne soirée"), is not used: the next route is asked, else the line stays marked.

## 0.27.2 (2026-11-23)

- **End call shows that it is working (2026-11-23):** after End call the window only changed the status word, and the
  End call button stayed as it was. Now the button reads Ending… with a spinner in the Pacenote look and cannot be
  pressed again, the status line has the same spinner, and the compact card shows it too, until the call has ended.
- **The Speakers chevron is no longer under the close button (2026-11-23):** in the side panel the close cross sat on
  the Speakers bar's chevron, so opening the speakers was hard to hit. The bar now keeps that corner free, as the tabs do.
- **Why a call did not stop by itself, in app.log (2026-11-23):** Stop the call when the meeting ends now writes what it
  saw (the app holding the microphone, when it let go, the question, the stop), and End call pressed by hand writes why
  the call had not stopped yet. It decides exactly as before.

## 0.27.1 (2026-11-23)

- **The HubSpot key list includes Leads when you use them (2026-11-23):** Settings > Integrations > HubSpot listed ten
  scopes and never the two Leads scopes, so a key made from that list failed on Leads. With Leads turned on, the list
  and Copy list now add `crm.objects.leads.read` and `crm.objects.leads.write`, and Test checks the Leads scope. The
  guide has the key step by step with every scope and what it is for. Meetings, Calls, Emails and tasks need no scope
  of their own: they use the contacts scopes.
- **Site: Report a problem (2026-11-23).** pacenote.bodco.pm has a Report a problem link in the footer and on the
  Download page, to the beta feedback form.

## 0.27.0 (2026-11-23)

- **Gemini now requires an API key.** Pacenote removed Google account sign-in through Antigravity CLI because
  Google's terms prohibit access through third-party apps and Google can suspend accounts. If you selected
  that route, Pacenote switches the saved choice to Gemini API and shows a one-time notice with a link to
  the Gemini key in Settings > AI. The fallback chain keeps the other providers in their existing order.

- **Cancel setup and model downloads.** Pacenote shows the estimated download size and free disk space before
  installing. Use Cancel during setup, add-on installation, or an Ollama model pull to stop the transfer and
  clean up partial downloads. If an Ollama pull fails, Retry resumes from the partial files Ollama saved.
  Cancelling a retry also removes partial files saved by earlier attempts for that pull.

- **A Transcript button and the call language in the tips window strip (2026-11-22, PB-49, PB-33):** the transcript was
  reachable only through On me (hidden when it had nothing) or the ⋯ menu. The strip now has a Transcript icon left of
  On me in every call state: it shows the panel, a second click closes it, and `⌘⇧T` does the same. On the compact card
  the icon sits before Expand and opens the window on the transcript. Next to mic, pause and the bulb there is a
  call-language chip (`UK`, `EN`, `UK+EN`) in every live call. It opens a menu with one row per language and a mixed
  row; the pick changes only what the recorder listens for, from the next phrase, for this call only. The call's
  output language still follows the language mostly spoken. The tips-language switch from the entry below moved into that menu
  (shown for a mixed call as "Tips in") and the code prints `UK` or `EN` instead of the Cyrillic `УК`. Below 760 px the
  strip is two rows (status and exit above, views and call controls below) instead of wrapping by accident. A switch
  shows a divider in the transcript. If the recorder does not confirm within 4 seconds, the chip goes back and says so.
  The success message appears only after the recorder confirms, a mixed row never lists more than three languages, and
  `⌘⇧T` is ignored while an input method is composing text. Switching to one language names both call and tips in the message.

- **Call notes, Summary, Recap and the Notion page follow the language of the call (PB-32, FB2):** they were written
  in the language most transcript lines were tagged with, so a Ukrainian call tagged mostly `en` by mistake got English
  notes, and the Notion page knew only English and Ukrainian. They now use one call language: your choice for the
  call, else the dominant language of the call (the language of most transcript lines until the recorder reports
  one, so a call tagged wrongly is not fixed by this change alone), never the interface language. A call in another language (Polish,
  German...) gets the text in it with English headings and labels. Notes already written are not changed. The tips
  window no longer falls back to the interface language when the call has no language set.
- **Output language on the call page (PB-32, FB2):** a call with two or three languages (each at least 10% of the
  call) shows an Output language menu and a Regenerate button under the status lines. Choosing a language only
  remembers it for this call. Regenerate writes the notes, Summary, Recap and an existing follow-up
  draft again in that language, rewrites the Summary, Recap and meeting notes on the Notion page in place (the Summary property too;
  blocks outside the Pacenote section and the transcript page stay, the transcript is never uploaded again; always the call's own page, never a second page;
  the Notion line turns current only after Notion took the write), names a step that failed (meeting notes, Notion, follow-up) so you can retry it, asks first for a call over one
  hour, and a line says which language each text was written in and which is out of date. A one-language call shows nothing.
  Regenerate archives only the Notion blocks Pacenote itself wrote (it remembers the ids Notion returned for its own writes,
  from the first wrap-up on); a paragraph you typed inside the section stays and does not keep the page "out of date". On a
  page written before this change the old blocks are kept, the new text goes in above them, a message says so and asks you to
  delete the old ones and press Regenerate again. Regenerate writes the Notion page with that one writer only (the
  Decisions, Open questions, Risks and Action items sync does not run after it, so a paragraph you typed under a heading
  stays), and a Notion error halfway leaves the old and the new text both on the page and a retry writes it once. Regenerate
  does not start while any call is recording, not only this one, and a call that starts during Regenerate stops it (the
  notes run ends, no Notion or follow-up step starts after it, a line says so and the rest stays out of date). On a page
  written before this change, the old blocks keep the Notion line out of date on every Regenerate until you delete them,
  not only on the first one. When the record of Pacenote's Notion blocks cannot be saved, that run takes its new blocks off
  the page again and reports the error, so a retry leaves one copy, not two. The languages the recorder spent speech time on can be
  given as seconds or as shares. A follow-up revision still running is waited for before the draft is rewritten. The brief and its
  refresh name the call's output language in the model request, and a project config saying "brief in Ukrainian" no
  longer overrides it.
- Follow-up email drafts use the call's output language. If the project's client language differs, the Follow-up
  tab and inspector offer that language before the first draft. Write again asks before replacing the draft.
  A draft intentionally written in the client's language stays current when the call’s output language changes.
- **The Meeting Sheet and the brief are written in the call language (2026-11-21, PB-32 S4):** the Sheet, Quick and
  Expert prep and the brief no longer follow the interface language or a remembered Sheet language. They use the first
  language chosen in Start call (else the Settings transcription language, else English). The "Sheet language" field is
  gone for a one-language call; a call with two or three languages shows **Output language** (only those languages,
  this call only). A Sheet or brief can now be written in any language of Start call, not only English and Ukrainian.

- **The tips language switch only appears on a mixed call (2026-11-21, PB-32 S5):** the UK/EN button in the tips window
  showed whenever the call language differed from the interface language. A one-language call now has no switch: tips
  stay in the call language. A call with two languages in Start call keeps the switch, and it cycles through those
  languages.

- **The call is logged in HubSpot (H2).** Update HubSpot has a new Call row: a HubSpot Call with the title, start
  time, duration, direction, outcome, participants, the call page's Summary, the next steps, and a link back to the
  call, associated with the matched contacts, company and open deal. Applying again, even while Auto runs, updates the
  same Call instead of adding a second one, and Undo removes a new Call or restores the old values (it changes nothing
  if the key was switched to another HubSpot account in between). A create that gets no answer is checked in HubSpot
  three times over a few seconds before it is reported as failed. Transcript text is
  never sent. A call's HubSpot link now remembers its HubSpot account: after the key changes to another account, or
  for a call linked before this version, nothing is written and Update HubSpot offers **Relink**. Relink takes the
  attendees only from the calendar event the link was made for, never from another meeting at about the same time
  (it could be another customer's); without that event it finds the company by its saved name. Relink waits for a
  Call being written for the same call, and a Call written for the old account is never stored in the new link. The company, deal
  and contacts linked with Refresh in Start call now go to the recorded call started from that window, so Auto and
  Update HubSpot find them (before, the call showed "not linked"). Refresh saves the link with the preparation the call
  will use (the one you chose, else the planned one) and starts from that preparation's own link after you pick
  another one. The link goes with the call only when Pacenote knows it is this call's: Refresh was pressed for the
  call's calendar event, or you chose the preparation yourself. A title or a time is never enough, so two "Renewal"
  calls of different customers never share one; a call without a calendar event and without a chosen preparation, or
  started another way, stays unlinked. A preparation Pacenote found by itself does not count as chosen, also when
  you press Start again after a start failed. A new
  switch in Settings > Integrations > HubSpot, **Log the call in HubSpot automatically after it ends**, is off by
  default and logs only the Call. The HubSpot integration design is in `docs/specs/hubspot-crm-integration.md`.

- **Contacts, companies and leads of the call in HubSpot (H3).** Update HubSpot matches each invitee by email, then
  by name inside the company of their own email domain, and reuses what exists. On a call with people from several
  companies, each person is matched and created in their own company. Missing contacts, missing companies and, if you
  turn Leads on, a Lead are shown as unticked rows with the name, email and company filled in. A contact already in
  HubSpot without a Lead also gets a Lead row. The invitees come only from the calendar event the call's link was
  made for, never from another meeting at about the same time or with the same title. Apply creates them before the Call, so the Call is associated with
  them, and Undo removes them, only in the HubSpot account Apply wrote to: if the key now opens another account, Undo
  sends nothing and says so. The same check runs before the review looks anyone up: with the key on another account
  no invitee email is sent there and the call asks to be relinked. If the call is relinked to another account while
  Apply or the automatic run is making its people, they are not added to its Call or saved on its link (they stay
  for Undo), also on a call that has not been logged in HubSpot yet. A Call logged earlier is associated with the new people too, and if that fails the
  error is shown instead of "Updated" and the next Apply tries again. A call with people from several companies is
  associated with every company. An existing email or domain is never duplicated. Four new switches in
  Settings > Integrations > HubSpot, all off by default, create contacts, the company or Leads automatically after
  the call; automatic Leads never create a contact by themselves. If HubSpot refuses the Lead lookup, the contact and
  company rows still show with the error. Leads need the scopes `crm.objects.leads.read` and `crm.objects.leads.write`. The job title comes
  from the project's client team table (the calendar has none); without a match it stays empty.

- **HubSpot deals (H4).** Update HubSpot now shows the deal the call is linked to, with a menu to pick another open
  deal, and suggests next step, close date, stage and qualification fields from the call, each with the evidence from
  the call page and a checkbox. A field with no evidence is not suggested. The stage is chosen from the portal's own
  stages of the deal's pipeline instead of typed text, and never moves to Closed won or Closed lost. A stage is
  suggested only when the call reports that its own milestone happened ("we sent the contract" for Contract sent),
  never from a negated, planned, agreed or requested one ("the contract was never sent", "we will send it", "we agreed
  to send it", "they asked for it") or a nearby one ("we reviewed the contract", "we presented the demo" for Proposal
  sent). The action must refer to the stage's own thing: "we sent the proposal and reviewed the contract" and "we
  sent the proposal for the contract" suggest Proposal sent, not Contract sent, and "we sent the contract template" or
  "we sent the pricing sheet for the contract" suggest no stage. A doubtful or alternative report ("we discussed
  whether they sent the contract", "we sent the contract, or maybe just the pricing sheet") suggests no stage either.
  Quotes are shown
  only to you and are never sent to HubSpot. Apply updates the deal once and Undo restores the old values. Picking
  another deal clears the old suggestions at once, and Apply waits until the new deal is read. When you move the call
  to another deal or to No deal, Apply also moves the HubSpot Call off the deal Pacenote linked it to; deals a person
  added in HubSpot stay, and Undo takes the new deal off the Call and links the old deal again (a deal that was
  already on the Call stays). Picking a deal that someone already added to the Call in HubSpot never makes it
  Pacenote's, so a later No deal or another pick leaves that association. The Call is updated first, then the old deal is
  taken off, then the new deal is linked, so a failure at any step (the Call update, the removal or the link) reports
  the error, leaves nothing outside Undo, and applying again finishes the move. Applying the same call again keeps the close date it
  suggested. A failed read of the company's deals or the stages says so with **Try again** instead of an empty list.
  The deal preview, Apply and Undo first check that the call is linked in the HubSpot account of the current key.

- **HubSpot tasks in Tracker and On you (PB-17).** Settings > Integrations > HubSpot > Tasks shows your open HubSpot
  tasks in On you, the Tracker and the call window's On me tab (the tasks on the call's deal, company or contacts), with
  whose tasks, the queue, and the type, priority and default due date of new tasks, and a live "N tasks match now"
  check. **Add to HubSpot tasks** on an item on you makes a task linked to the call's contacts, company and deal, or
  links an open task with the same words on that deal. On a call with people from several companies, the task goes
  on every company, as the Call does. A tick sets Completed with Undo, Remove deletes the task after
  the 8 second Undo, and tasks closed, reopened or deleted in HubSpot follow in Pacenote. The automatic add after a
  call is off by default; with Notion tasks set up too, you choose where new tasks go. Transcript text is never sent.
  Two adds of the same item never make two tasks, a call with only a contact links a task of that contact only, and a
  call without a CRM link always makes a new task. Changes go only to the HubSpot account the task came from (queued
  offline changes are dropped when the key opens another account, and Undo of a tick never writes to another
  account), and a refused Remove or Undo gives the task and the item back with the reason. A busy HubSpot (5xx) keeps
  the change queued; a queued change HubSpot refuses later says so with Retry, also when the task list cannot be read,
  and refused queued ticks give the item back as HubSpot last had it; several queued changes of one task are sent in
  order, so an older tick HubSpot was busy for never lands over a newer reopen. A call linked to HubSpot records in
  another account (or before Pacenote kept the account) gets no task and asks you to press Relink in Update
  HubSpot on the call page first. Ticking, removing or deleting (call page) an item linked to a HubSpot task updates the task from every list,
  also when the task is not in your lists; Undo or a refused delete gives a completed item back completed, with its
  date. A task deleted in HubSpot unlinks its item even after you completed it, also with more than 80 linked items.

- **Meetings and follow-up emails on the HubSpot timeline (H5).** Update HubSpot has two more rows. **Meeting**
  (ticked by default) adds the call page's Summary, Decisions and Next steps to a HubSpot Meeting associated with the
  matched contacts, company and deal. If HubSpot's own calendar sync has meetings near the call (on one of the call's
  contacts, within 15 minutes), nothing is written to any of them on its own, even when the title or the start
  matches (the preparation the call was started with may be another invite's): Update HubSpot lists all of them, the
  ones with the call's or the calendar event's title or start first, and the notes go into the one you pick, or into a
  new Meeting. Your pick is kept with the call, and a meeting already holding this call's block is used without asking. Applying again replaces only
  Pacenote's block for this call and keeps any text around it. **Email** appears once the follow-up draft has been
  written in the app, is never ticked for you, and records the email you sent as a HubSpot email engagement (Pacenote
  still sends no mail); an email HubSpot already logged is never changed, it only gets the missing associations. No
  automatic switch for either. Undo of a Meeting takes back only Pacenote's block and keeps notes added in HubSpot
  after Apply; if that block itself was edited in HubSpot since (its text or a link in it), it is kept as it is and
  Undo says so. A Meeting Pacenote created is read again before Undo deletes it: if someone added notes to it in
  HubSpot since, the Meeting stays with their notes, only Pacenote's block goes, and Undo says so. Undo also
  removes the associations Pacenote added, a failed write leaves nothing half done (an association HubSpot would not let it take back stays in Undo), and transcript text is never sent. The
  meetings to pick and Undo belong to the HubSpot account they came from: Relink to another account drops them, and
  they never write to a record of the new account with the same id. Relink and Undo wait until a write of the
  same call that is still running has finished, so that write's ids never end up in the new link and never overwrite it.

- **HubSpot sync settings and a sync log per call (H6).** Settings > Integrations > HubSpot has a new Sync group: a
  live check of the key and its scopes, one Write automatically switch per object (all off by default), field mapping
  with HubSpot's own properties as defaults, and owner mapping from Pacenote users to HubSpot owners. Calls, Contacts
  and companies, and Tasks are the existing switches (the Call, the H3 contact and company switches, and the after-call
  tasks switch), so each object has one switch; Deals are kept for later, and Meetings are never written
  automatically. Field mapping applies to the Call, the follow-up task of Update HubSpot, the deal fields and new
  contacts and companies; tasks in Tracker and Meetings keep HubSpot's own properties, because Pacenote reads them
  back. Update HubSpot now ends with the call's sync log: what was written (the note, the Call and its deal, people,
  the Meeting, the Email, deal fields, tasks), when and the result, with Retry for a failed write and Undo of the
  latest write for 24 hours unless the record was changed in HubSpot since. Auto, Retry and Apply of the Call take
  turns, and Auto writes nothing if you turned it off while it waited. A field cannot be mapped onto the Call's dedupe
  id, an owner, a status or a property another field writes. Undo restores exactly the properties that were written
  and only while HubSpot shows no change after Pacenote's write (a Meeting keeps its own check of Pacenote's block).
  Both Undo buttons (right after Apply and in the log) go the same way, change nothing once their time has passed,
  after an edit in HubSpot, or when the key now belongs to another HubSpot account. When an Apply fails, the log names
  the record whose request failed, so Retry reopens that row (a deal whose fields are all set to Don't write is
  skipped, not blamed). If the sync log itself cannot be saved, Update HubSpot says so next to the HubSpot result, and
  for Auto a notice says so. A sync log file that cannot be read is kept as it is, never replaced by the new lines,
  and the window says so. A note written before a Call that was relinked during the same Apply keeps its line in the
  log. Retry writes only to the HubSpot account the failed write was meant for: after you connect another account or
  Relink the call, even while that write was still being sent, it sends nothing and says so. When HubSpot does not
  answer a scope probe, the live check says the check is not complete instead of showing everything as fine.

## 0.26.4 (2026-11-20)

- **A new organization project includes the person who made it (2026-11-20):** in New project > start a new
  organization project, you were added only if you ticked yourself, and you could not tick yourself. The project
  was then linked to one you were not on, and every call of it failed to sync with "Pacenote server 422: invalid
  fields: org_project_id". You are now always on the organization project you start. A project still linked to one
  you are not on says so in plain words: ask the owner to add you, or unlink it in Settings > Projects >
  Organization.
- **Privacy, terms and the guide follow the required account (2026-11-20, B13):** the account has been required
  since 0.22.0; PRIVACY, TERMS and the guide (14.1z3) now say so, describe Continue with email, the password kept
  only as an Argon2id hash on the server, Sign-in methods, and the service emails sent through Postmark.

## 0.26.3 (2026-11-20)

- **The side panel of the tips window works again (2026-11-20):** since 0.26.0 the Transcript, On me and Brief panel
  stayed empty, the On me button and the Transcript and Brief menu items did nothing, and the question field at the
  bottom of the tips was gone. The new inline questions took over the question field by mistake; they now have their
  own place.
- **The side panel opens and closes as you expect (2026-11-20):** in a narrow tips window, On me and the Transcript and
  Brief menu items now widen the window and show the panel next to the tips instead of covering them. The panel has a
  Close button: in a wide window it hides the panel, in a widened one the window goes back to its width. A second click
  on On me closes it too.
- **The meaning search engine sleeps between uses (2026-11-20):** the built-in bge-m3 engine used to stay up for good
  after it started, and one left by an earlier run of the app could hold two processor cores and about 1.3 GB of
  memory for days. Now it starts when a call, the project index or a brief needs it (about a second) and quits after 10
  minutes without work; during a call it stays up. At launch Pacenote stops an engine left by an older version. Settings
  shows "ready" instead of "not running" between uses.
- **Meeting notes, the Meeting Sheet and Notion work after a first setup that failed (2026-11-20):** when the first
  install failed and Pacenote installed its parts again in another folder, the app could keep running an older Python
  without the AI packages. Meeting notes, the Meeting Sheet and the Notion page then failed with "No module named
  'anthropic'" (or 'jsonschema') while Settings > Components said Installed. Pacenote now checks at launch, after
  Repair and after such an error that its Python has what it needs, and switches to the one it installed when that
  one works. Make meeting notes tries once more by itself; the Meeting Sheet says to press Try again. If nothing
  working is found, the message points to Settings > Components > Repair instead of a Python error.
- **Choosing the work folder during the first setup no longer breaks the install (2026-11-20):** the onboarding starts
  installing before you pick the work folder, and the app folder moves with the work folder. The move ran in the middle
  of the install, so the parts were split between two folders, and the moved Python environment still pointed at the old
  folder. Now the move waits for the install, every install step goes to one folder, the Python environment is relinked
  after a move (its libraries stay, nothing is downloaded again), the engine paths follow at once, and Settings >
  Components is checked again and repairs what is missing.
- **End call ends the call when pressed twice (2026-11-20):** pressing End call again while "End the call?" is open
  now ends the call. Before, every press opened the question again and the call went on recording.

## 0.26.2 (2026-11-20)

- **Model lists come from the provider (2026-11-20):** the model pickers for Claude, OpenAI and Gemini API keys now
  list what the provider offers, so a new model (Gemini 4 Hydrogen, for one) appears without an app update. Text
  models only, newest first. The list is read when you open a picker (at most every 6 hours), after a key test and on
  Refresh the list; the last list is kept on this Mac, and the built-in list shows until the provider has answered. A
  model without a price in Pacenote is marked "price unknown", and Usage shows "no price" for it instead of $0: its
  cost is not counted in Spending until the price table gets it.
- **A folder for every call (2026-11-19):** each call now lives in its own folder,
  `<project>/live/<date>-<title>/`. On top you see what you read: the transcript, the meeting notes, the brief and the
  preparation sheet. The working files (cards, facts, tips, sheet data) sit in a hidden `.work/` inside it, so the
  project's `live/` is a list of calls instead of hundreds of files. Calls on the same day with the same title share
  one folder. The commitments register, lessons and `sources/` stay in `live/`.
- **Calls made before move on their own (2026-11-19):** at launch Pacenote moves every old call of every project,
  workspace and its own folder into its call folder. It only moves: nothing is deleted or overwritten, a call written
  in the last minutes waits for the next launch, a file that would clash stays where it was, and running it again does
  nothing. Home, the call pages and Notion links keep working. What moved is counted in the app log (`logs/app.log`).
- **Reassign, the skill and the tools follow (2026-11-19):** moving a call to another project moves its files and
  removes the old folder only when it is empty. The Cowork skill, the recorder and the tools write into the call
  folder and still read the old flat layout.
- **Fix the speakers after the call (2026-11-20):** on the Transcript tab of a call page the name above a line is a
  menu: Rename (with "Sounds like ..." from the voice library and the project people, or a name you type), Same person
  as (merge two speakers), Remember this voice and Side Team / Client. Right-click a line for Said by... to give just
  that line to someone else, a person who has no speaker yet included. Every change applies to the whole call and the
  transcript with names is written again; the original transcript stays as it was. While a call is still recording
  the page is read-only.
- **The voice is remembered too (2026-11-20):** the recorder now keeps the voice prints of a call (never the audio)
  in its hidden `.work/` folder, only on this Mac, so a name you fix after the call teaches the voice library the same
  way as a name given during the call. Calls recorded before this version have no voice prints: their names can be
  fixed, the voices are not remembered, and the page says so.
- **Rewrite notes (2026-11-20):** after a speaker change the Transcript and Meeting notes tabs say the notes still use
  the old names, with a Rewrite notes button. AI writes the notes again from the transcript with names, on the After
  the call way, at about the cost of the first notes (counted in your spend and the call history). The old notes stay
  until the new ones are written. Open tasks of this call that you have not touched move to the new owner instead of
  getting a twin, and your own edits on the call page (decisions, questions, risks, agenda) stay. On Notion the
  Decisions, Action items, Open questions and Risks of the meeting page are updated; the TL;DR, Recap and Topics
  there keep the old text for now.

## 0.26.1 (2026-11-19)

- **What happened, at the top of the Summary (2026-11-19):** the Meeting notes of a call now start with a short
  numbered list that answers "what happened on the call?" for a colleague who missed it: each point says what was said
  or asked, what came of it, the numbers that matter and who now waits for what, the way you would retell it, in the
  call's language. It is on the Summary tab under In short, in Copy and Export, and on the Notion meeting page under
  the summary. What was discussed stays as it is.
- **What was discussed is easier to read (2026-11-19):** the points of a topic have half a line between them instead
  of running together.

## 0.26.0 (2026-11-19)

- **Meeting Sheet: blocks explained (2026-11-19):** the Blocks step (Expert, step 2) says what a block is, what happens
  to a block that is hidden or not added, and what "Only if there is data" does. Every block shows what the
  preparation puts in it, under its title, and Add a block lists every free block with what it holds instead of a
  menu of titles. Step 1 has more room between its sections.

- **Settings > Integrations in a clearer order (2026-11-19):** Notion and HubSpot are on the same level at the top
  (HubSpot is no longer under Advanced), then Google, then **Mac Calendar**, the former Calendars: the Calendar app of
  this Mac with the accounts added to macOS, so it is clear that nothing is signed in there.

- **Tips window header, speaker names and buttons (2026-11-19):** the header of the tips window (timer, On me, the
  tools, End call) spans the whole window instead of stopping at the side panel, and wraps to a second row in a narrow
  window so no button is cut off. End call is only in the header while the call runs (no second one in the title
  bar, which shows Ending… and Ended). "Who said this?" on a line of an unknown voice offers names again: that voice's
  matches, the people invited to the call, the project's people and voices from earlier calls. In Roadbook and
  Broadsheet buttons are one family everywhere: square corners, the button face of On me, no frame on a button filled
  with a colour (the yellow main button loses its ink line) and no fill on a framed one.

- **No pop-up alerts: notices inside Pacenote (2026-11-19):** messages after a call (Notion, recording, Google Drive,
  moving a call to another project, diagnostics, the app folder) no longer open a system alert on some screen. They are
  notices with a level (information, warning, error) and at most one action (Open in Notion, Open in Drive, Open
  Settings, Try again, Show in Finder). During a call and on the after-call screen a notice is a line on the card or a
  strip under the header of the tips window; outside a call it is a banner at the top of Home and Settings; with no
  Pacenote window open, a dot on the menu bar icon (red for an error, orange for a warning) and the notice in the menu
  bar panel. Information goes away by itself after 8 s, an error stays until you close it, and the panel keeps the
  last 20 under "Earlier notices". A Notion failure says what went wrong in plain words (the token, access to the
  Meetings database, its layout, no database chosen, Notion busy or down, no connection, the AI summary) and how to fix
  it; the raw error stays in logs/notion.log. A finished Drive upload offers "Open in Drive" (it said "Open in Notion").

- **Too short for Notion (2026-11-19):** a call with fewer than 5 transcript lines writes no Notion page and says "Too
  short for a Notion page: nothing was written." as information, not as an error. The call page says the same in its
  actions menu.

- **Questions where you clicked (2026-11-19):** End the call? (End call, End and start the next call from Up next,
  Cancel), Switch to the next call, Remove from Up next, unsaved changes on a call page, moving a Notion task to the
  Trash and "Write a meeting page in the new project's database?" are asked inline: a line on the card, a strip in the
  tips window, a bar in Home or Start call, or a row in the menu bar panel. When that place is not visible, the menu bar
  panel opens. Nothing modal takes the focus from your meeting app; Cancel is always the last button. A question whose
  window is closed moves to the menu bar panel. Quit during a recorded call asks in the menu bar panel (Stop and quit or
  Cancel), also for a recording left running from before a restart, and closing the panel cancels the quit. Unsaved
  changes that get no answer (the window was closed) are saved, so nothing you typed is lost. A call from Up next that
  did not start says why in a notice and stays in Up next.

- **Expand and Call ended open on the card's screen (2026-11-19):** the full tips window keeps its saved size (or
  520 x 420, never larger than the screen) and its saved place only when that place is on the screen of the card;
  otherwise it opens at the top centre of that screen. A window saved on an external monitor no longer opens there
  while the card is on the MacBook.

- **The first call after launch (2026-11-19):** while the speech model loads on a call that waits for Start, the card
  and the window say Ready with "Getting ready…" instead of a red Recording and a running timer. Start pressed while the
  model loads is no longer lost: the call goes live as soon as the model is ready.

- **End call in Ready (2026-11-19):** the card shows End call before the call starts too, so a waiting call can be
  ended from the card.

- **A local copy of Notion without Control Tower (2026-11-19, INT S3):** after Connect with Notion, Settings > Integrations
  > Notion (and the onboarding) asks "Keep a local copy of Notion?" with Turn on, Later (asks again in three days) and Not
  now. Without PM Control Tower the copy now works too: it holds the rows of Pacenote's databases and the pages you
  shared with Pacenote as read-only files in `<work folder>/_notion/`, and a database you choose later is picked up on
  the next run. With Control Tower nothing changes. Home no longer warns about a local copy you never turned on.
- **The Notion token is checked before a tool (2026-11-19, INT S3):** before the meeting page after a call, the local
  copy, the risk register and the other tools that use Notion start, Pacenote checks the connection with one small
  Notion call (at most every 10 minutes) and renews the token through the Pacenote server if Notion no longer takes it.
- **Connect your tools (2026-11-19, INT S3):** a new optional onboarding step before Ready connects Google (calendars),
  Notion and HubSpot in one place, with Skip. Everything there stays in Settings > Integrations.
- **Docs (2026-11-19, INT S3):** the guide (section 14.1z14), the READMEs, notion-mirror's README and the privacy
  policy (EN and UK) describe Connect with Notion, what the Pacenote server sees (the tokens only while it finishes the
  connection or renews them, never stored) and the local copy without Control Tower.
- **Connect with Notion (2026-11-19, INT S2):** Settings > Integrations > Notion connects through Notion's own
  consent in the browser, signed in with your Pacenote account, instead of a pasted integration key. You pick the
  workspace and the pages Pacenote may see; the token is kept only in this Mac's Keychain (the Pacenote server sees it
  only while it finishes the connection and when it renews it, and keeps nothing). Pacenote then makes a "Pacenote"
  page at the top of the workspace with a Meetings database (and Tasks, Decisions and Risks with the Tracker module),
  or, when Notion shows databases you already have, asks whether to use those instead. Databases you chose before
  are never replaced. The connection has Reconnect, Disconnect and a link to manage the access in Notion; when Notion
  stops accepting the access, the page asks to connect again. The integration key still works and moved under "Use an
  integration key instead".

## 0.25.0 (2026-11-19)

- **Release QA fixes (2026-11-19):** the compact card now shows a risk and "Decided earlier" like a tip (the quiet
  "Done?" stays in the full window), and its tips keep moving while End call asks. A Transcript call no longer sends
  the Sales mode that its form hides. The upcoming call's status follows the sheet's readiness (it said "Not ready" in
  the ready colour), a readiness check whose block is not in the sheet is shown as skipped, not passed, and "Who decides
  is known" has its name. Expert step 1 shows the calendar switch only when the call has an event. A name at the end of
  "Participants: ..." no longer keeps the full stop ("Sarah Lee."), while an initial ("Sarah M.") does. Statistics in
  Ukrainian keeps its title on one line and puts the period buttons on their own row when the window is narrow, with a
  decimal comma. "Start without prep: ..." lost the space before the colon.

- **Expert steps 1 to 3 in the look of the boards (2026-11-19, R3c-2):** the steps on top are numbered squares, a
  passed step is ticked and the open one is underlined; the main button shows Return (↵). Meeting: the calendar
  switch with its note, Meeting name, When and Project in one row, the kind of meeting as chips with their mode and
  the suggested preset under them, What matters on this call, Who is on the call with Our side on the left (framed
  chips without avatars, the arrow points to the other side; the same in Quick), then Sheet language and Remind me.
  What to prepare: My focus on top, the shown blocks to drag, the hidden ones crossed out with their eye to bring them
  back, + Add a block, and on the right Ready means and Save as my preset right on the page (no dialog). Sources: two
  tiles (drop or choose files, paste a link or text, with "What can I add?"), In this sheet with the count and size,
  rows with the type and size in mono and an access mark, a folder's days as a short menu under its row, the
  LinkedIn card with its ways as chips and the form in two columns, and the folder's suggestions at the end.

- **Expert steps 4 and 5 in the look of the boards (2026-11-19, R3c):** on Will it fit? the count is large
  ("~236K of ~200K tokens one pass reads") over a bar that marks where one pass ends, with Runs on under it. When it is
  too much, the choice is made right on the page, next to the biggest sources and their share: build in 2 passes,
  summarize big sources first, remove sources or use a route with a bigger window. The separate "What to do" dialog is
  gone; Build the sheet still waits until a plan is picked. Building shows the pass, the share in large figures with the
  stage, a thick bar (yellow while it runs, orange when it stopped, green when done) and the sources as rows of type,
  title and a status mark, with Retry and Skip on a source that could not open. Done says how long it took, on which
  route, how many passes and how many sources were read or skipped, and shows the sheet's readiness next to "Open the
  Meeting Sheet". When the route is out and another one is ready, the footer offers "Build on" that route next to Try
  again.

- **Start a call and Quick prep in the look of the boards (2026-11-19, R3b):** the Start a call / Plan a call form is
  now flat numbered sections (01 The call, 02 Context, 03 the call type, 04 Preparation: Meeting Sheet) under a heavy
  rule, with labels in mono capitals and square framed fields in Roadbook and Broadsheet. Sales mode moved next to the
  call type it changes. Options closed show what is set in one line ("Sound and screen · when the other side speaks ·
  tips without asking"); open, they are a plain list of label and control. Without a project the form says the call goes
  to My calls and that there is no Meeting Sheet to prepare. The buttons read Cancel on the left, then Save for later,
  Prepare (Prepare again once the sheet is built) and Start call. In Quick prep the date is in mono capitals (during a
  call: how long it has run), the People, Sources and Setup rows have square status marks, and building shows the share
  in large figures with the spinner, a yellow bar and the time left, with a note that the window can be closed. A built
  sheet shows its readiness, how long it took and how many sources were read, then Start call. When the build fails
  because the AI route is out and another one is ready, Quick prep now says so and offers "Build on" that route, as
  Expert already did.

- **A compact tip card under the camera (2026-11-19, theme pass, stage 4):** Settings > General > Advanced > Calls has a
  new choice, "Live tips during a call": Classic window (as before) or Compact card. The card is a small panel at the top
  centre of the built-in screen, just under the camera (under the notch, or under the menu bar), so your eyes stay near
  the lens. It shows one tip at a time: the question, the key line, the detail and the source, with Mute, Pause, Help
  now, Expand and End call in its top row. With more than one tip, "Previous tip" and "Latest tip" page through them; a
  tip that arrives while you read an older one does not replace it, the card marks it "new". The card grows and shrinks
  with the tip and keeps its top edge in place; drag it by the strip at the top, and a new call puts it back under the
  camera. It never takes the focus from Zoom or Meet. Expand opens the full tips window for the rest of the call, and the
  end of a call opens the full window for the after-call screen. The floating call controls work as before.
- **Live tips read as key, detail and source (2026-11-19, theme pass, stage 3):** a tip now has one strong key line,
  a quieter line of detail under it, the ready phrase in quotes and, at the bottom, where it comes from ("from Release
  plan · Nov 14"). The AI writes the source with each tip, and when it leaves it out Pacenote names the documents of the
  facts the tip used. In the tips window the newest tip sits on a lighter surface with a yellow mark on the left in
  Roadbook (a rule on top in Broadsheet) and slides in, unless Reduce motion is on; the transcript reads quieter than
  the tip, Help now is an outlined button, and End call is in the window's header with the same question as before.
  When someone asks a question, the question is the small line and the answer is the key. The live-tips skill's window
  shows the same order. Tips written before this version still show their context and source.

- **Who decided, next to each decision; Get ready and the call page redrawn (2026-11-19, theme pass, stage 2):** the
  call notes now name who made each decision ("**Emily Clark**: the export ships on Tuesday"), and the call page, the
  export, the server and the Notion decision register (Stated by) carry the name; older notes without names read as
  before. The call page's Summary puts Decisions (with who decided), Next steps (with the owner and the date) and Risks
  first, with a follow-up card beside them: whether the draft is there, whom it goes to, and "Review follow-up", which
  opens the draft. The draft offers "Copy follow-up" and "Open in Mail"; nothing is sent. The Tasks tab is now Next
  steps. In Get ready the switch at the top ("Quick" / "Expert · all settings") is the one way into Expert, the link
  under the form is gone, the line asks "What matters today?", and Cancel, Start without prep and "Prepare brief" sit in
  a band at the bottom.
- **Roadbook and Broadsheet redrawn, Home acts on the brief (2026-11-19, theme pass, stage 1):** Roadbook moves to a
  warm paper ground in Light and a warm graphite in Dark, and its yellow now fills only the main button (framed in ink in
  Light), so the countdown on Home stands out by its size instead of a yellow plate. Broadsheet gets a lighter graphite
  Dark with a brighter violet for the main button and a lighter one for links. "Not ready" is orange text with a mark,
  without the orange plate. Classic is no longer offered in Settings > General > Appearance; whoever was on it starts on
  Roadbook. On Home the main button of the next call follows the brief, not the clock: without a brief it is "Prepare
  brief" (with how long a preparation usually takes, once there are a few) and "Start without prep" next to it; while
  the brief is prepared the button shows its progress and "Start call now" stays one click away (the brief joins the
  call when it is ready); with the brief ready it is "View brief" and "Start call"; once the meeting has begun it is
  "Start call" with what it opens, for example "Google Meet and live tips". Prepare brief still opens Get ready. In
  Broadsheet the next call's name is the headline, with the countdown and readiness on the line under it. Later today
  shows quiet marks. The header's "Call now" is now a quiet "New call ⌘N", which opens Get ready for an untitled call.
  On first launch the AI step is marked "Start here" with Connect AI, and a call that starts right now has a button.
- **Settings: what is needed on top, the rest under Advanced (2026-11-18, layouts R5):** every Settings pane now shows
  only what most people need, with everything else in one collapsed Advanced at the bottom. Each pane remembers
  whether its Advanced is open, and the search in Settings still finds every setting, opening Advanced when it has to.
  General starts with a "Pacenote is ready" card: the account, the AI, the microphone, the sound of the call, the
  screen when calls are recorded with the screen, Notion's meeting database and the components, with Fix next to
  anything that is missing. Settings > AI is three cards, Claude, ChatGPT and Gemini, each with Connect, and one line
  that says which AI Pacenote really uses (a job no connected AI can do, like the tips with only the AI on this Mac, says
  "nothing connected" and the card asks you to fix it). Under Advanced, Runs on shows the AI that really does each job,
  marks the best connected one as recommended and greys out the ones that are not connected. An invitation waiting for you shows the organizations at the top
  of Account. When you connect Notion, Pacenote asks right away which database the
  meeting notes go to, so a call no longer ends without a place to write its page. Transcription now sets the
  languages new calls start in and holds Who is speaking (moved from AI). HubSpot is under Integrations > Advanced.
- **Call pages laid out like the boards (2026-11-18, layouts R2):** the page of a past call and of an upcoming call now
  follow the call page boards in every look, Classic included. On top a bar with Back, what the page is ("Past call ·
  3rd in this series", "Upcoming call") and the actions: Ask about this call and Export on a past call; when the call
  starts, Start without prep and Get ready (or Start call) on an upcoming one. Then the date line, the call's name, the
  project, how the call ended or whether it is ready, and the people. A past call lists its state in lines under the
  name: Notion, consent, recording, the Pacenote server and the organization (with the Private switch), each with its
  own actions. The tabs have a line under the open one and their counts. Sections have a heavy line over their name
  instead of cards. Summary shows In short and Topics next to Decisions, On you, On them and Risks, every time a link
  into the transcript. The follow-up email is now a tab of the call page (Option-Command-I still opens it), with who it
  goes to and what it is written from. A call without notes says what it has and makes them with one button. The
  Sales tab shows the qualification, the next step and the objections side by side. On an upcoming call, Setup has
  The call, People, Preparation and More settings; a call without a Meeting Sheet shows Quick prep and Expert prep side
  by side; Tasks and Earlier calls follow the same layout.
- **Upcoming call Setup, tasks and risks finished (2026-11-18, layouts R2):** Setup on an upcoming call now says where
  the call opens (Google Meet, Zoom or Teams and the browser profile or app), lists both sides of the call, with a link
  to change them in Quick prep, has its own Recording section (record this call, video or audio, the quality, upload to
  Google Drive) and shows above Save which AI runs the preparation, the tips and the summary. On a past call, Tasks shows
  the due date of each commitment on the right, Decisions and Risks show Add on the row you point at, and adding a risk
  to the project register asks first.
- **Tracker, Past calls and Series laid out like the boards (2026-11-18, layouts R4):** the Tracker has a Back bar, the
  sync line, a large title with New task, tabs with counts, the filters as bordered menus (workspace, project, call,
  owner, status), Find, column heads and groups (Overdue, This week, Later; on Decisions and Risks the open ones, then
  Closed), each with a short line on where the data lives. All past calls lists the calls by week: the date, the name
  with its project and series, what came out of the call and the state of its notes, with Summary, Follow-up and Series
  on the row you point at. A series page shows the next call, what changed since last time, the open commitments of the
  series with how long they are open, the questions that stay open, the decisions call by call and the decision
  register.
- **Statistics laid out like its board (2026-11-18, layouts R4):** Home > This week > Statistics is now a full page:
  the period (today, this week, last week, this month, 30 days or your own dates) as one row of buttons, the projects
  or a workspace, and four big numbers against the period before: calls, time on calls, prepared calls (and how many
  started without a Meeting Sheet) and the busiest day. Minutes on calls are bars by day, stacked by project; click a
  day to see only its calls, click it again to go back. On the right: how the calls went (your share of the words,
  calls without a decision, questions left open, decisions per call with and without a Meeting Sheet), the period in
  short (average and longest call, sales calls) and AI this month (API spend against your monthly limit and the
  accounts' usage). A call in the list opens its page.
- **Tracker fixes (2026-11-18):** a task kept on this Mac whose call transcript is gone now shows the call's name
  ("Release checklist review"), not a run-together key. Without Notion, the Decisions and Risks tabs no longer offer
  New decision or New risk and say that they need Notion; decision dates read "18 Nov".

Also in this release, the fixes prepared as 0.24.1:

- **Setup installs everything in one go, with no Terminal or browser (2026-11-18):** Pacenote now downloads its own
  Python 3.13 (about 25 MB, checked by its SHA-256) instead of using whatever Python is on the Mac; a Python you
  already have (3.10 to 3.14) is used only when that download fails. Before, a Mac with Python 3.15 from the Python
  website could not install the tips engine at all. The libraries install at exact versions checked by hash, and a new
  Pacenote version brings them up to date by itself. One Install puts the whole base in place: speech recognition,
  the Whisper model, the tips engine, the meaning search model (bge-m3) and speaker identification. A part that fails
  no longer stops the parts after it, and the window says which package failed and why. One loader shows the part
  being installed, MB of MB, the percent and the time left, in the onboarding, the Components window and wherever a
  call waits for it.
- **Accounts install their own program when you connect them (2026-11-18):** Claude Code is no longer in the list of
  components. Connect a Claude account and Pacenote installs Claude Code and opens the sign-in in your browser;
  connect a ChatGPT account and it installs Codex the same way. The sign-in runs from the app, never in Terminal; if
  the program asks for a code, a field in Pacenote takes it. With an API key nothing extra is installed.
- **The onboarding goes on where you left it (2026-11-18):** an onboarding you did not finish (for example after a
  restart for a permission) opens again at the same step at the next launch, and the install keeps going.
- **Preparation and notes on an API key without Claude Code (2026-11-18):** with a Claude API key and no Claude Code,
  the preparation and the Meeting Sheet now run on the key. Before, they failed with "Claude Code is not installed"
  and the working key was then marked as out.
- **What matters on this call, in the Meeting Sheet too (2026-11-18):** Quick and the first step of Expert have the same
  "What matters on this call" field as Start call, so the goal, the people and the open questions reach the brief and
  the tips.
- **A call starts only when it can work (2026-11-18):** without speech recognition, the Whisper model or the tips
  engine a call does not start: every start button says what is missing and offers Install with the loader in place.
  With no AI connected a call is recording and transcript only, with Connect AI next to it. End call while the speech
  model is still loading stops at once, and a call with no line says "Nothing was recorded" with the reason. The
  meaning search model and speaker identification only make a call better: when one is missing, Pacenote offers it
  without getting in the way.
- **Logs a support look can read (2026-11-18):** the app keeps its own journal (logs/app.log: calls started and ended,
  the readiness answer, onboarding steps, AI switches, installs, Notion pages that were not written and why) and the
  full output of every install (logs/setup.log). Every run starts with a header (date and time zone, versions, Python
  and its packages, macOS, the call), logs are appended and rotated by size. Help > Export diagnostics saves one zip
  with the logs, the state, the versions and the components to a folder you choose, with the home folder written as
  ~ and nothing that looks like a key. The anonymous usage data now also says which install step failed and why,
  how long the speech model took to load, whether a call recorded any line, and which AI really did a job after a
  switch; never call text.
- **"Ollama is not running" was not about Ollama (2026-11-18):** the meaning search model built into Pacenote now says
  that it is not installed or still starting, instead of an Ollama message.
- **A known voice of a participant is named right away (2026-11-18):** when a voice on the call clearly matches a person
  in your voice library and that person is a participant of this call (typed in Start call or on the calendar event,
  also in another spelling such as "M. Turner" for "Mike T."), Pacenote names the speaker by itself after about 4
  seconds of speech, instead of asking after 15 seconds or only for names used earlier on the same meeting series. A
  voice of someone who is not on the call, an unsure match or a name already given on this call is still asked.
- **Speaker identification installs again for new users (2026-11-18):** the speaker model was replaced upstream by a
  copy without part of its settings, which gave different voice prints, so the install refused it as a checksum
  mismatch. Pacenote now downloads its own copy of the original model (github.com/bodco/live-tips, release
  models-wespeaker-1), with the upstream file only as a fallback; saved voices keep matching.

- **The AI of each job follows what is connected (2026-11-18):** with only one AI connected, for example a Claude API
  key, the preparation, the tips and the work after the call now all run on it. Before, the preparation and the
  notes stayed on the Claude account even when it was not connected, so a new user with just an API key saw the
  wrong AI in Settings > AI. When you connect an account (Claude or ChatGPT) later, it becomes the AI for the
  preparation and the work after the call; tips stay on an API key while you have one. A choice you make yourself
  stays while its AI is connected.

## 0.24.0 (2026-11-18)

- **Updates: a window while Pacenote runs, one click to install (2026-11-18):** Pacenote now looks for a new version
  every hour while it runs (not only at launch and every 12 hours), so a new release opens the update window within
  the hour. Install and restart works with one click: a spinner shows Downloading… and then Installing…, and Pacenote
  restarts into the new version by itself; before, the first click only started a download you could not see and a
  second click was needed. Updates always download in the background, so that switch is gone from About.

- **Home laid out like the boards (2026-11-18, layouts R1):** Home now follows the Home boards in every look, Classic
  included. The header has the tabs with a line under the open one, the organization filter, "AI ok" (a click shows
  the AI limits) or, when something needs you, the pill of things to set up, then search, transcribe, refresh,
  Settings, Plan a call and Call now (Command-N). The next call is the large block on top: when, "Next call in 37 min",
  the call, the people, Ready or Not ready with what that means, Get ready or Start call, a second bordered button and
  one link; the rest of today and tomorrow sits next to it, and See the whole week opens Coming up with every call.
  Banners (start tips for this call, a new version, an invitation, an organization to set up) stack over it in one
  shape. Under it Recent calls and This week (calls, hours on calls, prepared, AI spend this month, account limits,
  calls not transcribed yet). The live call, an empty day ("Clear until tomorrow"), no calendar and the first launch
  each have their own block. In a narrow window the columns go one under the other.

## 0.23.0 (2026-11-18)

- **pacenote.bodco.pm in the same style (2026-11-18, site, redesign block 8c):** the site has one style and mode
  (Roadbook, dark), with no switch on the page. The home page opens with
  "Your co-driver on calls." and a live picture of the tips window instead of a screenshot; the sections, the pricing,
  compare, roadmap and legal pages, the 404 page and the phone menu use the style's type, lines and corners. On a phone,
  where Pacenote cannot be installed, the home page offers to email you the link. Motion stops with Reduce motion.

- **Plans on the Pricing page and a Download page (2026-11-18, site):** Pricing opens with "Free while in beta. You pay
  only for the AI you use." and the three plans as in the app: Solo ($0, free after the beta too), Team and Enterprise
  ($0 in beta, then $12 and $29 a seat a month, with 30 days' notice), what each includes and its limits; the AI costs
  follow unchanged. The new page /download/ (and /uk/download/) shows the latest version, its size and date from the
  update feed, the four steps to install, what you need and the SHA-256 checksums; while it looks the version up it
  shows the Pacenote spinner, and without it the button still downloads the latest .dmg. Every Download button of the
  site (header, home page, footer, 404) now opens this page. On a phone it offers to email you the link.

- **A new version says so (2026-11-18):** when a new Pacenote is out, a window shows the version, what is new, Later and
  Install and restart. It comes back on every launch until you update (once per launch), never before the sign-in or
  the onboarding and never during a call (it waits for the call to end). Home has a banner at the top: the version,
  What's new, Later (until the next launch) and Install. Pacenote also checks quietly a little after every launch when
  automatic checks are on.

- **Three looks: Classic, Roadbook and Broadsheet (2026-11-18, redesign):** Settings > General > Appearance has three
  style cards and a Mode (Same as the Mac, Light, Dark); Roadbook is the default. The style changes at once in every
  window, the menu bar panel and the tips window. Buttons, badges, cards, corners, section heads, labels and page titles
  take the style's shape and fonts (Roadbook and Broadsheet are square, with lines instead of shadows); the fonts travel
  inside the app. Classic looks as before. All text follows the style's typeface now, not only titles and buttons, and
  the tips window uses the same fonts. In Roadbook the mark sits on its yellow plate (Home, the menu bar panel, the
  floating panel). The "Not ready" pill, in every style including Classic: ink on an orange plate in Light, orange
  text in Dark. Segmented choices, switches, checkboxes and the selected row in the Settings sidebar are drawn in the
  style too (Roadbook: square, the picked one on the yellow plate; Broadsheet: the picked one in ink, round switches);
  the Settings groups (Basics, During calls, Data) are text tabs with a line under the picked one. In the tips window
  the side panel (Transcript, On me, Brief tabs and the Speakers head) and the title bar (End call, Start, New call,
  the pin) follow the style. Classic keeps the system controls. This release changes how the screens look, not how
  they are laid out: Home, the call pages, Meeting Sheet, Settings and the rest keep their current layout, and the new
  layouts from the design follow screen by screen in the next releases. In Roadbook the answer card's list and the
  text on yellow buttons (Help, Start, Resume, the slide number) are dark, so they read on the yellow.
- **The mark and motion (2026-11-18, redesign):** the Route P mark in every style; its dot is blue with no call, red
  while Pacenote listens, orange while the tips are paused (also on the floating panel). A new spinner draws the P
  instead of the system wheel. The menu bar icon lost its clock and shows its states (waiting for the call, recording,
  update, near a spending limit).
- **The tips window header shows the state in its style (2026-11-18, redesign block 3):** Listening is a dot with a ring, the
  word in the recording color and five level bars; Paused is a hollow dot and the word on an orange plate, no ring and no
  bars; Mic off keeps the ring and drops the bars; Ready and Call ended have neither. The empty Listening state has the
  Pacenote mark with a ring from its dot and the bars beside it. In Roadbook and Broadsheet the answer card, On me, Resume
  and the mic switch take the style's shape and fonts. In a narrow window the bars go first, then the Deal chip. Everything
  that moves stops under Reduce motion.

## 0.22.0 (2026-11-18)

- **Sign in to start (2026-11-18):** Pacenote now needs an account. The sign-in screen comes first, before onboarding
  and Home, and comes back when the session ends (signed out, signed out by another device, a password change on
  another Mac, the account deleted). A live call is never cut: the sign-in screen waits until the call ends. Audio and
  transcripts still stay on this Mac.
- **Email and password next to Google (2026-11-18, B13):** Continue with Google or Continue with email. One form signs
  in or creates an account (the address stays when you switch), an 8-digit code from the email finishes a new account,
  and Forgot password? sets a new one with a code. After too many attempts the button waits with a countdown, and
  Send the code again waits a minute. The password is never stored on the Mac. Email sign-in shows only when the
  server can send mail.
- **One account for Google and the password (2026-11-18):** Continue with Google on an address that already signs in
  with a password asks for that password once and joins the two; nothing is merged silently.
- **Sign-in methods in Settings > Account (2026-11-18):** connect or disconnect Google, set, change or remove the
  password. The last way to sign in cannot be removed. Changing the password signs out your other devices.

## 0.21.0 (shipped in 0.22.0)

- **More sales methods (2026-11-17):** MEDDPICC, GPCTBA/C&I, SPIN, the Sandler pain funnel and Challenger join
  General sales, BANT, SPICED and MEDDIC, in Start call, Settings > Projects and the Meeting Sheet's qualification
  block. The pickers group them into Qualification, Questioning and Approach and show their names. A questioning
  method suggests the next question of its sequence; Challenger follows what you do as the seller (Teach, Tailor,
  Take control) and says what is not done yet, never a score.
- **The deal beyond qualification (2026-11-17):** in Sales mode Pacenote also follows the stakeholders (role and
  stance), the mutual action plan (steps with owners and dates), the competitors named and the prices said, in the Deal
  tab, on the call page, in Notion and in the follow-up email. New tips: who decides is not known yet, a blocker spoke,
  and a red one when your side offers more than a price limit allows. The HubSpot deal stage sets which criteria are
  asked first.
- **Battlecards and price limits in answer cards (2026-11-17):** a card can be an Answer, a Competitor (where they win,
  where you win, a question that shows your strength) or a Price limit. Older cards keep working.
- **Meeting Sheet for sales (2026-11-17):** Sales intro and Repeat call add Likely objections, Competitors,
  Stakeholders and the Mutual action plan, read the answer cards and the deal so far of the series, and warn when
  nobody is known as the decider.
- **A speech for your deck (2026-11-17):** the live-tips skill writes your talk for a deck ahead of the call ("write my
  talk", "напиши промову"): what you say on every slide, its time, the numbers and a short line, saved as
  `<project>/pacenote/speech/<deck name>.speech.md`. Prepare for a Presentation call with that deck takes it first and
  keeps your wording.

## 0.20.0 (shipped in 0.22.0)

- **Team tab for team leads and C-level (2026-11-17, server 0.12.0):** the calls of the people you see in one list with
  filters (period, person, team, project, call type, with a recording), the recurring meetings of a person (All calls in
  this series), search across the titles, summaries, decisions, tasks and risks of the calls that are not private, an
  overview by person and by week (numbers only), and a colleague's call page, read only, with Open the recording /
  transcript in Drive. A private call shows only the person, the date and the length. Nothing of the team is written to
  your Mac.
- **Who viewed my calls (2026-11-17, server 0.12.0):** Settings > Account lists who opened your calls in the last 90 days.
- **Series key (2026-11-17):** a synced call carries a coded key of its recurring meeting (made on your Mac with a
  secret kept in the Keychain), never its title, so a team lead can see one person's series.

## 0.19.2 (2026-11-17)

- **Product analytics covers the rest of the app (2026-11-17):** the Google file picker, What to record and an
  organization project's page count as screens; speed now also covers the answer to a question or HELP NOW, starting a
  recording, a minute of transcription, the notes after a call, search, sync both ways, a project's file index and
  opening the Meeting Sheet; errors by code now also come from recording, transcription, Notion, the calendars, the
  local model, HubSpot, the file index, export to Google Docs, the Pacenote browser, updates, and a switch to another AI
  (with the AI it switched to). A tip says which AI gave it. As before, a code from a fixed list, never the message.

## 0.19.1 (2026-11-17)

- **A recorded call stops when the meeting ends (2026-11-17):** hanging up in the meeting now ends the call also when
  you record it (screen, video with sound or sound only), started before or during the call, and when the macOS screen
  recording runs. Before, the system service that captures the Mac's sound held an input for the whole recording and
  looked like a meeting app that was still on, so the call never stopped by itself.

## 0.19.0 (2026-11-17)

- **A failed preparation says so during the call (2026-11-17):** when the preparation for the call you just joined
  fails, the tips window and the live card on Home now say "The brief could not be prepared" with the reason and Try
  again, instead of "No brief, Prepare now" as if none had been started. The reason also goes to the build log.
- **Compare plans and change plan in the app (2026-11-17, server 0.11.0):** Settings > Account > Plan opens every plan
  with its planned price (struck through, $0 in the beta), trial, what it includes and its limits. Owners and admins
  switch an organization's plan there, after a step that says what is added and what turns off; a smaller plan applies
  only when the organization fits and otherwise names what does not fit. On Solo, **Start a team** creates a team
  organization on Team or Enterprise and opens its setup. A closed feature now leads to these plans.
- **Your use (2026-11-17, server 0.11.0):** Settings > Account > Your use shows your own last 30 days (active days,
  calls, hours) with Open my overview in the Console tab.
- **Console tab for everyone signed in (2026-11-17):** someone who runs nothing in an organization, Solo included, gets
  their own page there (use, plan, plans).
- **Platform in the Console tab for Pacenote staff (2026-11-17, server 0.11.0):** two tabs, Organization and Platform.
  Platform opens in the app on a Mac signed in with Google within 12 hours; older, the app asks Google again itself and
  opens Platform right after, instead of sending you to the browser.
- **Product analytics (2026-11-17, server 0.11.0):** Help improve Pacenote sends which screens and features you use,
  errors by code and speed every hour instead of a weekly count, each event checked against a fixed list
  (rules/analytics.yaml, the same as the server's). Signed in, it is linked to your account; your organization's owner
  and admins see your usage totals, never the events. An organization can turn it on for its work, and Settings >
  General > Privacy names it. The weekly count of earlier versions keeps going next to it for now. Show what is sent shows both. Sign-in now sends a hash of the Mac's
  hardware id, the same as in analytics. Joining an organization says in one line that it can see your usage totals, not
  your calls. PRIVACY updated.

- **Refresh calendars by hand (2026-11-17):** a round arrow next to Coming up on Home (also ⌘R) and in the menu bar
  panel refreshes the calendars at once: macOS is asked to sync its calendar accounts now and connected Google accounts
  are read again, so a meeting added a minute before it starts shows up in time to get ready. Calendars still refresh
  by themselves (Google every 5 minutes, Mac calendars when macOS syncs them).
- **Usage log counts what it missed (2026-11-17):** 19 events the app already tried to log were not on the list of
  allowed events, so they were never written: optional components picked or removed, projects added with the wizard or
  removed, What's new shown and closed, the practice call, spending alerts per provider, calls pulled from the server,
  a transcript copied to Drive, and the organization project card, registers, current state, file index, history and
  wizard. They are written now, with the same rule as every other event: names and small numbers only, never the words
  of a call, names or titles.
- **Signed plan info (2026-11-17, B3, server 0.9.0):** Pacenote now gets what your plan opens in each of your
  organizations from the server, signed by the server, keeps it on your Mac and checks the signature every time it
  reads it: a plan file edited on the Mac or copied from another Mac or account does not count. It asks again at
  launch, after you sign in, when your organizations change, every 6 hours and right after the server answers that a
  plan or a quota closed something. Offline nothing is taken away: the last plan info stays. Nothing changes in the app
  yet: on every plan all features on your Mac stay open.
- **Your plan in Settings > Account (2026-11-17, B3):** a new Plan section shows the plan of your personal space and
  of each organization, the beta mark (planned price struck through, $0 until further notice, 30 days' notice before
  anything costs money), a trial when the plan has one, and the plan's limits. Owners and admins get **Request another
  plan**, which opens the organization's Plan page in the console. A quiet line says when the plan info is old.
- **A closed feature shows why (2026-11-17, B3):** if a plan ever closes a feature, its entry stays with a lock and
  the plan that has it, and opening it explains what to do instead of starting; a limit close to running out shows in
  orange, a limit that ran out says when it resets, and "Turned off by your organization" marks a rule of the
  organization. Today every feature on your Mac is open on every plan, so nothing looks different.
- **Plan and quota answers (2026-11-17, server 0.9.0):** the app asks the server for the new shape of plan and quota
  answers, so the organization card, project context, policy and teams still say "needs another plan" when the plan
  closes them.
- **Help improve Pacenote goes to the Pacenote server (2026-11-17):** the weekly batch goes to the Pacenote server
  without signing in, not linked to your account; when the server cannot be reached it goes to the Cloudflare Worker
  as before. What is sent does not change. PRIVACY updated.

## 0.17.2 (2026-11-17)

- **Manage organization opens the Console tab (2026-11-17):** Manage organization in Settings > Account and Open the
  console in the organization setup now open the organization's page in the Console tab, already signed in, instead
  of the browser. Open in browser in the tab still opens it in your browser; when you are signed out of Pacenote the
  buttons open the browser as before.

## 0.17.1 (2026-11-17)

- **Stays signed in after the Mac sleeps (2026-11-17, server 0.8.1):** if the Mac went to sleep right after Pacenote
  renewed its sign-in, the server could see the old sign-in come back and sign this Mac out ("The server ended this
  session"). The server now accepts it once within 15 minutes and keeps you signed in.
- **Console tab: Platform opens in the browser (2026-11-17):** for Pacenote staff, the Platform link in the Console tab
  now opens the console's Platform zone in your browser (it asks for Google there) instead of quietly coming back to
  your organization.
- **Project state, sources and history (2026-11-17, smoke test):** the history under the project state and sources
  shows your own change at once, without Reload; an owner change in a register item shows the person's name, not an
  id; the diff of a first project state no longer shows an empty removed line.

## 0.17.0 (2026-11-16)

- **Organizations in the app (2026-11-16, B6b, server 0.6.0):** invites show on Home and in Settings > Account
  (Join... asks whether new calls go there, Decline); Settings > Account lists your organizations with your role and
  plan, where new calls go, who sees your calls there, and Manage organization (the console in your browser) for
  owners, admins, C-level and team leads. A call keeps its organization; calls of an organization you leave come back to
  your personal space. Recent calls and All past calls get an organization filter (with more than one) and a project
  filter.
- **Who sees a call, private calls (2026-11-16, B6b):** the call page and the Meeting Sheet say "Visible to your team
  lead", "Visible to leadership" or both. An organization's call can be Private (a manager sees only that it happened
  and how long), on the call page or for a project's new calls; when the organization turned private calls off the
  switch is locked, a private call stays private, and a call marked private is never sent visible by itself.
- **Move a project (2026-11-16):** a project's page moves it with its calls to another of your organizations or back
  to your personal space, after a warning that its earlier calls move too and follow that organization's rules on who
  sees calls. Private calls stay private.
- **Organization projects (2026-11-16, D38, Enterprise):** a project's page links it to an organization project you
  are on; linking turns its sync on and its new calls go to that organization. Being on a project shows nobody your
  calls.
- **Colleagues' changes to decisions, tasks and risks survive the next sync (2026-11-16, D40, server 0.7.0):** every
  synced decision, task and risk now has a stable id and the version this Mac last saw, so when a colleague on the same
  organization project changes a task's status, owner or due date in the project registers, your next sync keeps it
  instead of overwriting it. Each call sends its lists once more after the update; an item a team lead deleted stays
  deleted.
- **Colleagues' changes come back to your Mac (2026-11-16, D40, server 0.7.0):** when someone on the same organization
  project changes a task's status, owner or due date (or a decision's or risk's status) in the project registers,
  Pacenote picks it up within about 10 minutes and at launch, and your call page and Home show it. A task given to you
  shows as yours.
- **Shared organization project card (2026-11-16, D40, server 0.7.0):** a project linked to an organization project
  shows the shared card on its page: what it is, the goal, the client, key people, terms, rules, languages, audience
  and who is on the project. Anyone on the project can change it; if someone saved meanwhile, your changes stay on top
  and nothing is overwritten silently. The Meeting Sheet says "Project card changed by Emily since your last prep" when
  someone else changed it. The preparation still reads your own card.
- **Colleagues' decisions, tasks and risks in the Tracker (2026-11-16, D40, server 0.7.0):** for a project linked to
  an organization project, the Tracker also shows the decisions, tasks and risks from your colleagues' calls on it, each
  with "from Mike's call, Nov 12" and who changed it last; their calls themselves stay theirs. A task's owner, the
  call's author and the author's team lead can tick a task, change its status, owner and due date; the author and the
  lead change a decision's or risk's status and can delete an item for everyone (right-click a row). Everyone else
  reads. If someone changed the item meanwhile, nothing is overwritten: the list comes back fresh and you try again.
- **Set up an organization (2026-11-16, D39):** after the upgrade the owner gets "Acme is ready. Set it up" on Home
  (and Set up... in Settings > Account): the name, moving your projects in or a new one, invites, teams and leads, and
  the policy; the people steps can wait for the console.
- **New project (2026-11-16, D39):** Settings > Projects > Add > New project... is a short window: the name and
  where its calls go (your personal space or a team organization, where you can link it to an organization project
  you are on or, if you make them, start a new one and pick its people), a new folder in your workspace or one that
  exists, a project card (what it is, the client, the goal, languages, terms), and links to where things are. Every
  step after the first can be skipped. A project's page now has the card too.
- **Sample project (2026-11-16, D39):** the first start makes a "Sample project" with a made-up client, three people,
  a short sample call with one decision and one task, so Home and the call page are not empty. It never goes to the
  server until you rename it or change its card; Remove takes it out. Add > Sample project brings it back.
- **Small fixes (2026-11-16, organizations smoke test):** the Join window's own button no longer has "..."; coming back
  to the app checks for new invites (at most every 10 minutes), so an invite sent while Pacenote is open shows without
  a restart.
- **Remove a project asks first (2026-11-16):** Remove project from Pacenote opens a short window; the project folder
  stays on your Mac unless you tick "Also move the project folder to the Trash".
- **Home shows the call's sentence again (2026-11-16):** a Recent calls card said "No notes yet." for calls whose notes
  have only the TL;DR (the sample call among them); it now shows the TL;DR's first sentence.
- **Safer preparation (2026-11-16, SEC-01):** the preparation and the Meeting Sheet build can no longer read the
  folders with keys and tokens or another project's folder, and lost ls, head and wc. Pages are fetched only from links
  you typed in the call context, never from Google (Google files are read through your account) or from a host found in
  an invite or a source found automatically; a sales preparation fetches only the company's own domain. Claude Code
  older than 2.1.163 is refused with how to update it.
- **Console tab (2026-11-16, server 0.8.0):** owners, admins, C-level and team leads of a team organization (and
  Pacenote staff) get Console next to Home and Tracker: the web console inside the app, signed in with this Mac's
  Pacenote account through a one-time link, no Google. The session lives while the app runs and ends when you sign out
  or this Mac is removed; links that leave the console open in your browser; the staff Platform zone still asks for
  Google in the browser.
- **Project state, sources, file index and history (2026-11-16, D40, server 0.7.0):** a project linked to an
  organization project shows its current state (markdown up to 8 KB, with the exact changed lines shown before you
  send), its sources (Drive, Notion, links), a file index of the Drive files in Sources with search, and the history
  of the card, state and sources with Restore. After a call with decisions or risks, the call page offers "Update the
  project state?" with this call's lines added and the diff before anything goes.
- **Tracker (2026-11-16):** the Call filter keeps a fixed width, so a long meeting title from Notion no longer pushes
  Owner and Status off the screen.
- **Privacy and terms (2026-11-16):** the "Organizations (later)" part now says who will see what: your team lead and,
  on Enterprise, leadership; people on a linked organization project see the decisions, tasks and risks of your calls
  in it (never the calls themselves), and share a project card, project state, list of sources and file index with a
  change history. Private calls and your personal workspace stay private. Department heads are gone (teams only).

## 0.16.2 (2026-11-16)

- **Less work for the project index (2026-11-16, hotfix):** when a file changes, Pacenote now embeds again only the
  parts whose text changed; the rest keep their vectors, and a moved or renamed file costs nothing. Before, one edited
  line re-embedded the whole file, so busy projects kept the Mac's fans running for hours in the background. The
  first change of each file after the update still embeds it in full once. The built-in local AI now uses two
  processor cores instead of four, and indexing runs at background priority, so it gives way to everything you do.

## 0.16.1 (2026-11-16)

- **First update through Pacenote (2026-11-16):** 0.16.1 is the first version that 0.16.0 installs by itself:
  Settings > About > Updates, the line on Home or the dot on the menu bar icon. Nothing else changes for you; the
  interface strings left over from the old setup are removed.

## 0.16.0 (2026-11-16)

- **Setup in seven steps (2026-11-15, D3):** the first screen says what Pacenote does before, during and after a
  call. The AI step shows what happens when your AI is out: the other provider, the model on this Mac, then the
  rules only. "What to install" lists the required parts (ticked, already installing, with their sizes) and the
  optional ones, nothing ticked: the local AI model, the call agent (only with Claude, with what it does and costs)
  and the link downloader. A new step, "Your calls", sets Quick or Expert, when tips speak up, call recording and
  the consent line. The last step offers a practice call: a sample conversation in the tips window, nothing
  recorded or saved.
- **Settings > Components (2026-11-15, D3):** a new pane in More. It shows how much space Pacenote takes on this Mac,
  measured, and what is free. Optional parts can be removed: Remove... says what changes and how much it frees.
  Removing the local model moves the jobs set to "On this Mac" to the next AI in your chain; the Ollama app stays.
  Required parts are locked, with Check again and Repair. Nothing is installed or removed during a call. About
  keeps the app's signature and a link here.
- **What's new, for you (2026-11-15, D3):** after an update Pacenote shows once what changed since the version you
  last saw, only what applies to you, and a setup step you have not done yet (choose the optional add-ons right in
  the window). Not after a fresh setup. Every change: Settings > Help > What's new, also in the Help menu.
- **Updates from inside Pacenote (2026-11-15, D3):** Pacenote checks for a new version at launch and twice a day,
  downloads it in the background and asks before it installs and restarts: Settings > About > Updates, a line on
  Home and a small dot on the menu bar icon, or Pacenote > Check for Updates. Never during a call: no checks while a
  call is live, and "Install after the call" waits for it to end. Updates are signed (Sparkle 2, EdDSA). Versions
  before 0.16.0 have no updater, so 0.16.0 itself is installed by hand.
- **Setup and What's new, smoke fixes (2026-11-15, D3):** "What to install" no longer cuts off its header; the AI
  chain on the AI step shows each step on two lines instead of breaking words; the consent switch on "Your calls"
  sits at the row's end; parts that are not installed show their expected size instead of "0 MB"; Settings >
  Components says "Checking" while it looks; people who closed the setup with "Set up later" before 0.16 also get
  What's new. Ukrainian texts name Settings sections in Ukrainian.
- **No freeze after an update (2026-11-16):** after a reinstall macOS may ask to allow Keychain access; Pacenote no
  longer waits for that answer on its main thread, so Home, the menu and Quit keep working while the prompt is open.

## 0.15.0 (2026-11-15)

- **Search in Settings (2026-11-15, D2):** a search field on top of the Settings sidebar (Command-F). Type a word in
  English or Ukrainian, "key", "мова", "Notion", and the sidebar lists the matching settings with where they live; a
  click or Return opens the pane and the group and marks the row for a moment.
- **Settings > General, Projects, Integrations, lighter (2026-11-15, D2):** General has three groups, Basics, During
  calls and Data, one at a time. Recording consent moved to Call recording, next to the rest of recording. Projects
  is a short list: the tick, the name and one line (Notion, Sales, answer cards, what is off); a click opens the
  project's own page with In Notion, Sales, answer cards and what leaves this Mac. Found folders are one line with
  Review. Integrations is one list with a Connect button where nothing is set up; Notion and HubSpot pages show one
  group at a time, and only Connection until a token or key is set.

## 0.14.0 (2026-11-15)

- **Get ready, lighter (2026-11-15, D1):** Quick is now three short lines, People, Sources and Setup, each with a dot
  that turns orange only when something needs you, and Change to open it in place. The size shows as "Fits in one
  pass" (tokens only in the tooltip), and the long note about Quick and Expert defaults is gone. During a call the
  one-line field asks "What changed?". Expert steps are Meeting, What to prepare, Sources, Check, Build.
- **Who is on the call (2026-11-15, D1):** Their side and Our side sit next to each other. Names no longer break into
  syllables: each chip keeps the name on one line (a long one ends with "…") and chips wrap as whole chips. Drag a
  person to the other side, or click the arrow on the chip. You stay on Our side. On an internal call everyone is on
  Our side; elsewhere a teammate is recognized under a short spelling ("Emily C.", "E. Carter"), one person written two
  ways is one chip, and two short names that lost their comma are two people.
- **Settings, minimal (2026-11-15, D2):** the sidebar is grouped (You, Calls, Connections, More) with small icons, the
  pane header is a title and one line, and Settings > AI shows one group at a time: Access, Jobs, Limits, On this Mac,
  Advanced.

## 0.13.3 (2026-11-15)

- **Tasks of older calls: Delete and the full menu (2026-11-15, L5):** a call from before the commitments register
  shows the tasks of its notes or live picture. Their menu had only Edit and Copy text. They now have the same menu as
  the other tasks (Mark done, Move to On you or On them, Change owner, Set due, Delete) and a checkbox. The first
  change puts that task into the register, so a deleted task stays deleted and no longer comes back from the notes.
  Editing or adding one task no longer hides the call's other older tasks.

## 0.13.2 (2026-11-15)

- **Moving a call: a clear message when Notion hides the page (2026-11-15):** when a call moves to another project and
  its Notion page, decisions or risks are not shared with the Pacenote integration, Notion answers "not found" and the
  app showed that raw error. It now says what to do: open the page in Notion, ••• > Connections, add the Pacenote
  integration, then move the call again.

## 0.13.1 (2026-11-15)

- **Calls sync at launch again (2026-11-15):** for projects with Sync to Pacenote server on, the app is meant to send
  the calls of the last 30 days a few seconds after launch. It checked the account before its saved sign-in was read,
  so it skipped every call, and calls reached the server only after a call ended or when its page was opened. The
  launch sync now waits for the sign-in.

## 0.13.0 (2026-11-15)

- **Consent record of a call (2026-11-15, B8 part 2, step 1):** the app now keeps what happened with the recording
  consent: said (macOS spoke the message), posted (the message was copied for the meeting chat) or off. The call page
  shows it under the title; older calls show "Consent: not recorded". Only the mode and the time are kept, in the
  call's tips file on your Mac; nothing goes to the server yet. The spoken message now starts before the copy reminder
  instead of after it.
- **Consent in the live-tips skill (2026-11-15):** new `consent` block in the skill's `settings.yaml`, off by default.
  When on, the skill shows the consent message in the chat at the start for you to paste into the meeting chat and
  records it as posted; when off, it records off. The skill never sends, says or posts the message itself. The call
  page shows the skill's record the same way.
- **Privacy and terms for the next server data (2026-11-15, B8 part 2, step 2):** PRIVACY, TERMS, the website and
  Settings > Account > What goes to the server now say that, for synced projects, 0.13.0 sends the consent record
  (said, copied or off, and when; never the message) and the call's numbers (tips shown and rated, HELP NOW, your share
  of the talking, Meeting Sheet topics that came up; never the text of tips). Participants' names, whether they are
  from your company and how long each one spoke are not sent yet; their email addresses are never sent. The consent
  record only notes that a message was said or copied, not that anyone agreed. What goes to the server now lists
  risks too.
- **Consent and call numbers on the server (2026-11-15, B8 part 2, step 3):** for projects with Sync to Pacenote server
  on, a call now also sends its consent record (said, posted or off and when; "unknown" for calls before 0.13.0) and
  its numbers: tips shown, tips rated useful and not useful (the last rating of each tip), HELP NOW presses, your share
  of the words (calls over 50 words), and how many Meeting Sheet questions were answered or partly answered out of
  all. Never a text. Participants are not sent. Calls already on the server send this once with their next sync.

## 0.12.3 (2026-11-15)

- **Automatic Notion adds follow your edits (2026-11-15):** "Add automatically after each call" for Decisions and
  Risks now writes the same list the call page shows: your edit first, then the Meeting notes, then what was caught
  live. Before, it took the last live picture, so it could miss the decisions and risks of the notes or bring back an
  item you had removed. The preparation and the call agent read earlier calls' decisions and promises by the same rule.

## 0.12.2 (2026-11-15)

- **One list of decisions per call (2026-11-15, L1-L2):** the Decisions tab and its count, Summary (Meeting notes, its
  Copy and Export), Home, the call export, the follow-up email, CRM, series memory and the Pacenote server now show the
  same decisions. They come from the first of: your edit on the call page, the Meeting notes, what was caught live
  during the call, the older notes sections. Your edits on the Decisions tab now reach Summary and the server, and
  editing risks or open questions no longer freezes the decisions that the notes bring later.
- **Risks in the Meeting notes (2026-11-15, L3):** new call notes have a **Risks** section (what may go wrong and what it
  depends on), on the Summary tab, in its Copy and Export and on the call's Notion meeting page. The Risks tab follows
  the same rule as Decisions, so a call where no risk was caught live now shows the risks from its notes. Risks go to
  the Pacenote server with the call (needs server 0.4.0; an older server skips them), your edits too. Open questions
  in the notes no longer mix in risks.
- **Tasks from the Meeting notes (2026-11-15, L4):** when a call's notes are written, their Action items are added to
  the call's tasks (On you, On them). A task the call already has (same person, similar text) is kept as it is and only
  gets the due date from the notes when it had none; a task you deleted or edited is not brought back. Home, the
  follow-up email, CRM and the export read the same tasks, and the Pacenote server now gets each task with its owner,
  status (open, done, dropped) and due day.

## 0.12.1 (2026-11-15)

- **Sync status on the call page (2026-11-15, B8):** for a project that syncs to the Pacenote server, the call page shows
  a line under the header: synced (with the time), syncing, not synced yet or the error with **Sync now**, not synced for
  this call (with **Sync this call to the server**), or deleted on another device.
- **Delete one call from the server (2026-11-15, B8):** the call page's menu has **Delete from server…** while signed in
  and the server has a copy. It removes the call's notes, decisions, tasks, Meeting Sheet and Drive links from the server
  and the call is not sent again; the files on this Mac and in Google Drive stay.
- **Export your server data (2026-11-15, B8):** Settings > Account > **Export server data…** saves a zip with
  `export.json` (every call and part on the server) and a readable Markdown file per call. Needs Pacenote server 0.3.0.
- **Server storage limit (2026-11-15, B8):** when your plan's storage on the server is full, the call page's sync line says
  so with the limit instead of a bare error.
- **"Decisions 1" for a call without decisions (2026-11-15):** a line in the call notes that only says there are none
  ("No decisions were made", "Немає") no longer counts as a decision on the call page, and such lines are not sent to
  the server as decisions or tasks.

## 0.12.0 (2026-11-15)

- **Your calls on the Pacenote server, per project (2026-11-15, B8b):** with a Pacenote account (Settings > Account),
  a project can send its calls to the server: Settings > Projects > the project's menu > **Sync to Pacenote server**.
  Off by default for every project, so a client's or an employer's calls stay on the Mac unless you turn it on. What
  goes: the call's title, start, length, type and audience, the call notes as the summary, decisions, tasks, the
  Meeting Sheet and the links to the recording and the transcript in Google Drive. What never goes: audio, video, the
  transcript, names from the transcript and the live tips. A call goes after it ends, again when its notes or Sheet
  change (on its page or at the next launch, last 30 days), and only the parts that changed. No network just waits for
  the next time. A call deleted on another device is not sent again.
- **Texts about the server match 0.12.0 (2026-11-15):** Settings > Account now says which calls go to the server and how
  to turn it on per project, instead of "in the next version"; About > Your data no longer says nothing goes to the author
  (the weekly usage numbers, if on, and the server for projects you turn on). PRIVACY EN/UK describe what 0.12.0 sends;
  participants' names and the consent record are not sent yet.
- **Drive links open as the right account (2026-11-15):** Open folder in Drive (Settings > Call recording) and Open in
  Drive / Open transcript on the call page now open in the Chrome profile that has the Google account the recordings go
  to, with that account selected. Before, they opened in the browser's current profile, and with another account there
  Google showed "You need access".

## 0.11.0 (2026-11-15)

Was 0.10.2 until signing in to the Pacenote server was added; everything below ships together.

- **Google Drive: your folder stays yours, and the transcript can go with the recording (2026-11-15, B7b):**
  Settings > Call recording > Google Drive shows the folder the recordings go to, with **Open folder in Drive** and
  **Use default**. To keep recordings on a shared drive or show them to your lead, move or share the Pacenote folder in
  Google Drive: Pacenote keeps writing into it by its id (marked "Shared drive" when it is on one), and no longer makes
  a second "Pacenote" in My Drive after a move. If the folder is deleted, in the trash or the access is gone, the call
  page says "Folder not available" with **Create a new folder**; no network only delays the upload. New: **Transcript in
  Drive** (Off by default, With the recording, For every call): a `.md` file next to the video, named like it, with the
  title, date, duration, project, participants and the lines with speaker and time; no tips, notes or Meeting Sheet. It
  is updated in place when the call is renamed or its transcript changes; renaming a call also renames its recording in
  Drive. An organization can require the transcript (shown as "Required by ..."). The test commands of the Drive spike
  are gone.

- **Pacenote account, optional (2026-11-15, B7):** Settings > Account (new, at the top) signs you in to the Pacenote
  server with Google. The sign-in asks Google only for your email, name and picture, separate from the Google accounts
  that give calendars and Drive, and keeps no Google token. The server's own tokens stay in the Keychain. The page shows
  your workspace and plan, the Macs signed in to your account (sign one out, or sign out everywhere) and Delete server
  data, which destroys your content key on the server at once; calls on the Mac and files in Drive are not touched.
  It also says what goes to the server and what never does. Nothing about calls is sent yet: that is the next version.
  Without signing in nothing changes.
- **Privacy policy and terms (2026-11-15):** [PRIVACY](PRIVACY.md) and [TERMS](TERMS.md) (EN and UK) describe the
  Pacenote account and server: what it keeps now (your account and devices), what it will keep once calls are sent,
  what never goes there (audio, video, transcripts, voice prints, live tips), where it is (EU), encryption with a key of
  your own, deletion, and that you or your organization are responsible for what you send.
- **Docs: Pacenote for teams, Stage 1 rewritten (2026-11-15):** [docs/team](docs/team/README.md) (EN and UK) now describes the
  Pacenote server as decided and built: what goes to the server and what never does (no audio, video or transcripts),
  Google sign-in, organizations with owner, admin, member, team lead and department head, who sees what, encryption
  per person, the API with its built and planned parts, and the build plan. The CRM design from October moved under
  Stage 2.
- **Meeting Sheet: a likely goal and a cleaner sheet (2026-11-14, Q):** when no source and no setting states the
  meeting's goal, the AI writes its best guess, marked "Likely: ...", and orders the facts of each block from it. The
  header has no meta lines any more (the meeting type, an empty "Our side"); the goal stays on top. A fact that repeats
  one in an earlier block is dropped (never your own facts, both sides of a conflict or a qualification criterion; two
  facts with different numbers are kept), a "Not found" line goes when its block has real facts, and a block with only
  "Not found" lines is not shown: Conflicts and gaps lists what is missing and a line under the blocks names them.
  Measured on 15 real calls: repeats per sheet 5.1 to 3.9, empty blocks rated 2.6 to 3.6 of 5, the share of the
  call's topics the sheet had an answer for unchanged.

## 0.10.1 (2026-11-14)

- **Every way into a preparation opens the Meeting Sheet (2026-11-14, owner):** "Start a call now" on Home (⌘N), "Start
  a call" in the menu bar menu and "Try it" for calls in Features opened the old call form. They now open the Meeting
  Sheet in Quick, with a Project row at the top (marked "Needs you" until a project is chosen) and "Start without
  prep" for a call that starts right away. "Plan a call" opens the Meeting Sheet in Expert at the Meeting step, with
  Save to keep the call in Up next without preparing it. Get ready for a call without a project opens Expert at the
  Meeting step, where the project is chosen, instead of the old Prepare form. The setup of an upcoming call and every
  form show the same "Preparation: Meeting Sheet" block. During a live call the old form stays: it is the one that can
  switch to another call.
- **Co-driver cards: names as spoken, topic cards in your language, "heard" only for questions (2026-11-14):**
  the tips AI shortened or anglicized names it heard (it wrote a short English name for a longer one); it now keeps
  every name exactly as the transcript spells it. Topic cards (📌) are written in the language of the tips window,
  and always start with 📌. A "heard, searching" card no longer appears for a statement: it needs a question mark or a
  question word.
- **Quick, done: facts are trimmed again (2026-11-14):** the short sheet in Quick showed long facts in full and in the
  default style; they are back to three lines in the body style.

- **A call can move to another project (core, 2026-11-14):** moving a call takes all its files (transcript, the
  skill's twin, preparation, tips, notes, Notion links, judge, recording parts) from one project's folder to the other,
  together with its tasks in the commitments register, Home's history, the series memory (the next call of the series
  starts in the new project) and the search index. Nothing is copied or deleted; if a file with the same name is
  already there, nothing moves, and a failed move puts back what had moved. During a call the project changes at once
  (the Notion page and Home use it) and the files follow after the call, once nothing writes next to the transcript;
  files written later (notes, judge) follow for 30 minutes. The commitments register gets a new event, "move"; the
  skill reads it the same way. The buttons to do it come next (0.10.1, A3).
- **Change a call's project from the app (2026-11-14):** the project on the call page is now a picker (the same list as
  in Quick and Expert), and the page's "…" menu, Home > Recent calls (right click) and the menu bar during a call (click
  the project name) have "Change project…". A call started without a project shows "Project: My calls · Change" under
  the tips window's header. In Notion the call's meeting page gets the new Project and Workspace on the same page, and
  so do the decisions and risks it made; nothing is duplicated. When the new project keeps its meetings in another
  Notion database, Pacenote asks first and only then writes a new page there (a new summary) with a "Moved to" link on
  the old one.
- **Prepare again during a call opens the Meeting Sheet (2026-11-14):** "Prepare again" and "Prepare now" in the tips
  window, on Home's live card and (new) in the menu bar during a call open the Meeting Sheet in Quick, in its own window
  next to the tips: change the goal, the sources or the preset, then Prepare. What was said so far joins the sources and
  the tips switch to the new sheet when it is ready. "Prepare again with the same setup" runs the last setup at once.
- **Quick asks for the basics (2026-11-14):** Quick now has the meeting's name, date and time, and both sides' people,
  the same fields as Expert's Meeting step, and an Add button for sources. With no sources it no longer says "Ok": it
  says what the sheet will rest on (the meeting details, the project and your note) and marks the row "Thin".
- **Help improve Pacenote is on by default (2026-11-14, owner):** new installs start with it on, and the last
  onboarding step says what goes (event names and numbers once a week, never the words of a call, tip texts, your
  edits, names or files) with the switch to turn it off. An update switches it on once and says so at the next launch,
  with the way to turn it off (Settings > General > Privacy); if the usage log itself is off, sharing stays off. What
  Pacenote learns from your edits and ratings never leaves the Mac. PRIVACY and the docs say the same. Events the app
  already logged but the usage log did not accept (call recording, moving a call, the meeting-end prompt, Google Picker
  copies) are now written.

## 0.10.0 (2026-11-12)

- **Tips window title bar follows the theme (2026-11-12, owner):** after a switch to the dark theme the title bar of
  the tips window stayed white, with a white pin circle. Its colours (the bar, the pin, Start and End call) are now
  resolved again whenever the window's appearance changes.
- **Co-driver: tips work as a prompter and answer anyone's questions (2026-11-12, owner):** after the Meeting Sheet
  the tips window showed almost nothing during calls (1, 4, 1 and 0 tips on four calls of 12 November, against 8 to 21
  the day before): the tips AI answered only questions put to you by name and skipped the rest as "not asking the PM",
  even when the answer was in the project state. Now, on by default:
  - **Any question on the call** (to you, to someone else or to the room) gets an orange card with the answer from
    the brief, the sheet, the project state or a quick search of the project folders. When none of them holds it, a
    card says at once "Mike asks: ..., heard the question, searching the project", and the answer replaces it in place
    a few seconds later; when the project has no direct answer the card says so, gives the nearest known fact and a
    sentence to bridge ("Let me check and come back to you today"). The same question is searched once.
  - **A point to react to:** when someone makes a proposal, raises a doubt or a problem, a card gives you a short
    paraphrase to check you understood, a counter-question, or the fact that confirms or contradicts it (at most one
    every 90 seconds, never twice on one topic).
  - **Prompter on every new topic:** when the talk moves to a new topic and stays there, a card says where the topic
    stands by your sources (status, numbers, owners, what was agreed and what is open) and one thing to say or ask;
    it is not shown when the sources hold nothing on the topic or another card just covered it (at most one a minute).
  Turn it off with `codriver: false` in the sidecar config to get the earlier behaviour.

- **Your own words in the transcript (2026-11-12, owner):** Settings > Transcription > Dictionary. Each row is the
  correct word and, optionally, what the transcript hears instead (comma-separated), for example "Lumenfield" heard as
  "Lumen field". The correct words go to the transcription model first, before the brief's terms; each "heard as"
  variant is replaced by the correct word (whole word, any case) before a line is shown, saved or sent to the AI for
  tips, in live calls and in recordings transcribed after the call.
- **Speakers block folds (2026-11-12, owner):** the Speakers block of the tips window has a large chevron on the right
  of its header and is collapsed by default, showing only "Speakers · 12, 9 to name". Open it to name the voices; the
  choice is remembered for the next calls.
- **Account usage without waiting for a job (2026-11-12, owner):** the AI status popover said "usage not reported" for
  the Claude and ChatGPT accounts until a real job ran. Now Pacenote asks each account with one tiny run ("Reply with
  OK" on the smallest model, no call text): 60 seconds after launch, every 30 minutes with no call and no preparation,
  and when you open the popover with numbers older than 10 minutes, at most once per account in 10 minutes and never
  for an account that is signed out or at its limit. Each account's line ends with "updated HH:MM". The ChatGPT probe
  keeps its own session log only to read the limit numbers and then removes that one file; real jobs are unchanged.
  The probe's tokens are logged as account usage, without a price.

- **Compact mode removed (2026-11-12, owner):** the tips window no longer has Compact mode / Full window in the ⋯ menu,
  the Control-Option-T shortcut (Settings > Shortcuts, the menu bar and the onboarding list it no more) or the small
  always-on-top strip, in a regular call and in presentation mode alike. A window last closed as the small strip opens
  at the normal size, and a key once set for it is forgotten.
- **Stand-up preparation is never empty (2026-11-12, owner):** a stand-up built with Quick had only the invitation:
  the earlier stand-ups, the Tracker and the project state were not read, and "My update" said that "the call context
  mentions an email" instead of an update. Now every build (Quick, Expert, Up next, also when the series remembers its
  sources) adds, ticked and with the reason in Sources: the last 1-3 calls of the series (notes first), the Tracker
  (your open items and what you wait for from others; for a workspace call every project of the workspace and every
  folder added), the project state, the digest and the recent commits of the folders. Stand-up lines are your own
  short update (since last time, today from the Tracker items due today or overdue, blockers, whom to ask); a sentence
  about the sources is dropped, and On me today and Waiting on others fall back to the Tracker. During the call the
  "My update" card shows only real lines, or your open Tracker items when the sheet has none.

- **Folders are sources in the Meeting Sheet (2026-11-12, owner):** a project folder added to a preparation (Quick,
  Expert Sources, Add folder in Start call, or remembered by the series) no longer shows "a folder, not a file" with
  Needs you. It is a source of its own: the preparation reads its files changed in the last 7 days, newest first,
  within the size budget (the newest 5 when nothing is that fresh), and the row says, for example, "12 recent files for
  the preparation (last 7 days) · 340 searchable during the call". The Size step counts only the files taken, the
  sheet's Sources and report list the folder with its counts and the files read. During the call the search looks
  through the whole folder, older files too, from the index built at call start. The days are in Settings > Meeting
  Sheet (Folders: read files changed in the last N days), and each folder row in Expert Sources can have its own.

- **No homework in the brief (2026-11-12, owner):** a brief made on the ChatGPT account asked the PM to "confirm
  the date of the previous meeting" and to "verify" a list of things before the call, although there is nowhere to
  look them up. Now an unknown takes the most likely reading, becomes a question on the call when it matters for the
  goal, or is left out. "Needs confirmation" appears only when two sources really conflict (at most 3, the likely
  reading first), and the speech has no "[check]" marks. Applies to the ChatGPT account, OpenAI, Gemini and the model
  on this Mac; the rule is in rules/live_prep.yaml for every way.
- **One AI chain for every job and a limit status icon (2026-11-12, owner):** when the AI chosen for a job is out, the
  job goes to the next connected AI in one list you order in Settings > AI > If an AI is out (arrows and a checkbox
  per AI; default Claude account, ChatGPT account, Claude API, OpenAI API, Gemini API, Gemini account, model on this
  Mac). It now switches on real failures while the job runs too: a usage limit, no credit, a quota error, a key that is
  not valid, signed out; never on a short rate limit or a timeout. An AI out until a known reset time ("try again at
  12:48 PM") is left alone until then, otherwise tried again every 15 minutes, and the job goes back to your choice
  once it answers. Tips never use the model on this Mac or the Gemini account; for the preparation, after the call and
  typed questions the model on this Mac is the last step. A Meeting Sheet build moves a failed pass to the next AI and
  finishes. Every switch shows: in the tips window, on Home, as a notification outside a call and in the sheet's
  report. A new icon on Home and in the tips window header turns red when an AI your jobs use has reached a limit and
  orange when it is close (95% of an account, $1 left of an API's monthly limit); hover it for each AI's jobs, status
  and usage (accounts in percent with the reset time, APIs as "$X left of your $Y monthly limit"). A healthy AI reads
  "OK" ("AI: OK" on the icon), never "working". The ChatGPT account shows "{pct}% used, resets at {time}" for the
  5-hour window and "{pct}% of the week", read from each run's own Codex session log, which Pacenote then removes (that
  file only). A reached limit and its reset time are kept, so the icon is red from launch and clears itself at the reset
  time; the Claude account says "usage appears after the next Claude run" until it has reported once, and every Claude
  Code run of the app (preparation, its checker, Meeting Sheet, the call's lookup, after the call) now reports it.

- **Meeting Sheet, ready for real calls (2026-11-12, owner):** a call prepared in 0.9.7 (a brief, no sheet) shows
  Start call as the main button again, Get ready next to it. The AI route question never opens a pop-up over the call;
  Not now or Stop ends the build cleanly (no "Building 0%" that blocks Prepare), and Stop while Google links are read
  really stops. Editing a fact keeps what Pacenote wrote that this version does not show yet ("was X", facts that went
  away, when a source was checked). The call notes appear first, the Meeting Sheet check is added when it is ready.
  A silent robots.txt, a slow page or a Claude Code run that prints nothing for 4 minutes no longer hangs a build (a
  clear error instead), and a web page longer than the limit is marked as cut in Sources. A readiness check about a
  block hidden for this meeting says "skipped: block hidden". A reminder is not sent again after Pacenote restarts,
  the "sheet is ready" notification opens the call's Meeting Sheet, and a "·" typed alone as a person no longer
  closes the wizard.

- **Confirm in Google opens Google Picker on the file (2026-11-12, owner):** a linked Drive file that is not a Google
  Doc, Sheet or Slides (a PDF or Word file behind a `/file/d/` link) shows No access with **Confirm in Google**. The
  button now opens Google Picker on that one file; after you confirm it, Pacenote reads only that file, keeps its copy
  in the project's `live/google` folder and the source turns Access ok. No new Google permission: Pacenote uses the
  same "files you create or pick" access as the export to Google Docs, never access to all of your Drive. In a build
  without Google Picker set up the button opens the file in the browser and says so in one line; the source stays No
  access.

- **Meeting Sheet replaces the brief, beta (2026-11-12, owner):** preparing a call now gives one document, the
  Meeting Sheet, and a readiness check, instead of a brief. It lives on the upcoming call's page in its own tabs:
  Setup, Meeting Sheet, Readiness, Sources, Versions, Tasks, Earlier. Every call type except Transcript is prepared
  this way; there is no switch back. Briefs of past calls stay readable, marked "Prepared before Meeting Sheet".
  Eight presets pick the blocks: Sales intro, Upsell, Repeat call, Client sync, Internal or presentation, Stand-up,
  Interview and Blank, plus your own presets.
- **Quick and Expert (2026-11-12, owner):** Get ready opens one of two ways into the same sheet. Quick is one screen
  that repeats the series' last setup (preset, sources, size, route, live) with "Anything special today?" and
  Prepare; it is the default for a series that already has a sheet, internal calls, stand-ups and client syncs. Expert
  is five clickable steps (Meeting, Blocks, Sources, Size, Build) for a new external domain, a sales intro or a
  presentation. Switch between them in the header; Settings > Meeting Sheet sets which one opens.
- **Sources with access shown before the run (2026-11-12, owner):** one panel for everything you add: files (drop
  or Choose files), a pasted link or text, a folder, the deck. Every source shows its access at once, with an icon and
  a word, not only a colour (Access ok, No access, Not supported, Checking access) and the fix next to it: Connect Google or
  Notion, Confirm in Google, Paste the text, Retry, Open in the browser. A link typed into the goal or "Anything special
  today?" is offered with **Move to Sources**; nothing is moved silently. "From the project folder" suggests files
  with the reason (same contact, title match, fresh, newer version, used by the previous sheet), and none is ticked
  for you. Earlier calls of the series, open commitments and the project state come in as sources too. PDF,
  PowerPoint (in the show's order), Excel, Word, CSV, Markdown and text are read the same way for every AI route.
- **Size in tokens, and a choice when it is too much (2026-11-12, owner):** before the run the Size step shows the
  total in tokens against the chosen model's window (from the providers' documentation), the biggest sources and
  "Fits in one pass", "Close to the limit" or "Too much for one pass". When it is too much, you choose: two passes, summarize the big sources first,
  remove sources, or a bigger route. Nothing is cut silently, and the Sources tab says afterwards what was read in
  full, summarized, skipped or not opened, and why.
- **The sheet is built on every AI route (2026-11-12, owner):** Claude account, Claude API, ChatGPT account,
  OpenAI, Gemini and the local model all get the same sheet contract and give the same structure. The route is the
  one in Settings > AI > Preparation; if it cannot run, Pacenote asks before using another one (in the build view
  and on the call page, Use / Not now, never a pop-up), and a queued run without you or a run during a live call
  switches, writes so in the report and shows a notice. Never silently.
- **Facts with sources (2026-11-12, owner):** every fact carries the number of its source, a quote, page, slide,
  line, cell or the exact web page, and the date it was checked. A hover shows them, a click opens the source.
  What was not found says "Not found" instead of a guess. Statuses: found, Not found, Check, Conflict, Old (older
  than 6 months, Settings > Meeting Sheet), Edited. When two sources disagree, both values are shown with their
  sources; when both are dated and differ, the newer one wins and the older one is marked old ("was X").
- **Your edits survive Refresh, and every version is kept (2026-11-12, owner):** edit any fact in place (it becomes
  "edited"), add, hide, move or remove blocks, regenerate one block, pick the qualification method (BANT by default,
  SPICED, MEDDIC, general) in the block's header. Refresh rebuilds the sheet but never touches what you edited, and a
  banner says what is new, changed and gone, with Accept all and Compare with the previous version. Versions keeps
  every earlier sheet; "Use this version" brings one back without deleting anything.
- **Readiness with quick actions and a reminder (2026-11-12, owner):** Ready, Almost (with the number of gaps) or
  Not ready, in bright orange in both themes when it is not ready. Each gap has its action: add a question, find
  again, mark checked, drop this check, assign an owner, add a source. An unknown or red Budget adds a question for
  the call by itself. A macOS notification 30 minutes before the call (Off, 15, 30, 60 or 120 in Settings) says
  whether the sheet is ready, with Open the gaps.
- **Export with sources, and PDF (2026-11-12, owner):** Export the sheet to PDF (new), Google Doc, Notion, Word,
  Markdown or Copy, with the sources as footnotes or as links next to each fact. All blocks, a choice of blocks, or
  "For a colleague" without your own blocks (My focus, Red lines). Nothing is sent to anyone.
- **Pacenote browser and LinkedIn options, beta (2026-11-12, owner):** a LinkedIn link in Sources gets its own card:
  Save to PDF, Open in Pacenote browser, Paste the text, Fill in by hand (role and company, location, experience,
  other; all optional) or Skip. The Pacenote browser is a separate window with its own session that lives only in
  that window (Pacenote never signs in for you and keeps no passwords); you open a page and press **Add this page to
  sources**. For a LinkedIn profile you see the plan of detail pages first, one page at a time with pauses. Only the
  profile's sections are kept (no ads, "People you may know", activity or viewer analytics), emails and phone numbers
  are removed before anything is saved. A website gets a crawl plan you can see (the same site, depth 2, up to 15
  pages, sign-in, cart and policy pages skipped) and respects robots.txt.
- **Live from the sheet (2026-11-12, owner):** during the call the window takes the sheet directly. Questions become
  a checklist and an **Ask now** card when their topic comes up (never one you already asked); in a preset without an
  Agenda block (Repeat call, Sales intro) the questions are also the agenda strip, shown once; Red lines warn only
  when you sound like promising something on the list; facts answer with their source number "[2]"; Best outcome is
  checked before you close ("Before you close"); Structure and roles gives the slides with a colleague's backup text.
  A stand-up sheet gives one small "My update" card and a compact window, without Sales or slides. After the call the
  notes get a "Meeting Sheet check": each question answered, partly or not, the best outcome reached or not, and what
  to ask in the follow-up.
- **The folder search during the call works on every AI route (2026-11-12, owner):** a question the sheet does not
  answer searches the sheet's facts, the sheet's files and the project folders on the Mac, and the model of any route
  answers. Claude Code no longer reads the folders by default. The folders are read once in the background when the
  call starts, so HELP NOW and a typed question are not slower than in 0.9.7 (the search itself has 1 second); the
  call's own transcript and the files Pacenote generates (briefs, sheets, cards) are not searched.
- **Prepare during a call refreshes the sheet (2026-11-12, owner):** Prepare again while the call is live refreshes
  the call's Meeting Sheet with the transcript so far as a source. If the refresh fails, the previous sheet stays and
  the window says so.
- **Prepare without Claude Code (2026-11-12, owner):** Prepare was greyed out unless Claude Code was installed. Now
  it works whenever any AI route is ready (Claude account or API, ChatGPT account, OpenAI, Gemini key or account,
  local), and the hint names the route of Settings > AI > Preparation and another one that is ready.
- **Settings > Meeting Sheet (2026-11-12, owner):** which way Get ready opens (by the rules, always Quick, always
  Expert) and the rules themselves, My focus (up to 7 fields shown at the top of every sheet), when a fact is old
  (6 months), the reminder (30 minutes) and your presets: rename, duplicate, delete with confirmation. "Save as my
  preset" is on the Blocks step.

- **Presentation mode as in 0.7.5 (2026-11-11, owner):** one window by default, the slide on top and the tips below;
  **Expand** puts the slide cards beside the tips in a window twice as wide, **One window** goes back. The 0.7.5
  controls are back: Start / Pause, Previous / Next, Auto (the slides turn by the schedule with a beep), Trim, Sound,
  Reset, My slides / All slides, the talk minutes, Swap sides, the time bar with a segment per slide and the run report
  at the end. The countdown per slide stays. Keynote and PowerPoint still move the slides; the speech no longer does
  and "Move to slide N?" is gone. The tips under the slide are the usual ones.
- **The slide text is your speech (2026-11-11, owner):** a new skill module, `talk.md`, says how the text of every
  slide is written: what you yourself say, in the first person, the point first, sized to the slide's time, never a
  retelling of the slide. Claude and the ChatGPT, OpenAI and Gemini ways follow the same module.
- **Decks read as the show plays (2026-11-11, owner):** PowerPoint slides in the presentation's order (not by file
  name), hidden slides left out (and skipped when following PowerPoint or Keynote), the speaker notes read; a text plan
  cut on one heading level only, so a subheading no longer becomes a slide; a folder-only preparation passes up to 8
  speech documents to the talk; Claude writes a deck of more than 30 slides in passes of 20.
- **The preparation takes what matters, not what comes first in the folder (2026-11-11, owner):** with a whole folder
  added, ChatGPT, OpenAI, Gemini and the local model read it in alphabetical order (with dates in the names, the
  oldest first) until the room ran out, before the project config and the Current State; a file you added was cut at
  20,000 characters and the "cut" mark was lost, so the model never knew; the deck never reached these ways. Now the
  call context, the deck and the files you add come first and whole; then the project config, decisions, Current State
  and the 14-day digest; then the folder's files dated in the last 14 days or naming the call, the best match first.
  Archived and hidden folders, generated call files and older versions of a document (v2 next to v3) are left out. A
  source that does not fit is compressed section by section with a visible mark, never cut at the end. The cloud ways
  get 280,000 characters instead of the local model's 120,000.
- **The brief says what the preparation read (2026-11-11, owner):** one line under the brief's title, on every way:
  "Preparation context: 18 in full, 3 compressed, 40 skipped (budget), 460 excluded by filters, deck: used", with a
  warning when a file you added was compressed or not opened, when recent files about the call did not fit, or when a
  presentation's deck did not reach it. The whole list (taken, compressed, skipped, excluded, read or not read by
  Claude) is in `<call>.context.json`; prep.json keeps the counts.
- **A presentation's talk on every way, with your colleague's text as a backup (2026-11-11, owner):** ChatGPT,
  OpenAI and Gemini now write the slide talk of an attached deck too (before, only Claude did). Every slide gets its
  text, numbers and likely questions, your colleague's slides as well: in the tips window they stay folded under
  "Take this slide" during the colleague's block and open when you take over. No cards come from them.
- **Slides no longer jump back (2026-11-11, owner):** in a two-presenter call the slide jumped between 18 and 1
  dozens of times: the other side's words moved you into the colleague's section without asking, and back. Now a
  slide you set by hand (or Keynote / PowerPoint) holds for 90 seconds, and the other side's words move only one
  step forward, into a colleague's section right after the current one.
- **Cards for the other side ignore your colleagues (2026-11-11, owner):** an "on the other side" card fired when a
  colleague on the call said the trigger. A speaker marked as your team no longer fires it.
- **The agenda knows "raised" (2026-11-11, owner):** items that were discussed but not decided went back to "not
  raised", so a call that covered all 11 items showed none. Now such an item is "raised, not decided" in the window,
  on the call page and in the summary.
- **Whisper knows the call's words (2026-11-11, owner):** besides the names, the transcription now gets the names and
  product terms of the brief (HubSpot, AI, Fireflies...), so they come out right more often.

- **Preparation on the ChatGPT account shows where it is (2026-11-11, owner):** the bar sat at 25% for the whole
  6 minutes, because the account sends each part of the preparation whole, not as it writes. Now it says "Waiting for
  ChatGPT: the brief, step 1 of 4 · 2:40", moves on with each of the four steps and creeps forward while it waits.
  The kept run's folder in prep-runs is one folder again (the model name "codex/default" made a nested one).
- **The call stops when you hang up (2026-11-10, owner):** closing Zoom, Teams or Meet left Pacenote recording music
  and videos until End call. Now hanging up stops the call within a few seconds, the way Notion stops its notes: the
  meeting app (Zoom, Teams, Meet in the browser or the Meet app) closes the microphone, and that is the signal. Mute,
  silence or walking away do not stop it, the meeting app keeps the microphone open then. In case the guess is wrong,
  the tips window and a notification say "The meeting has ended? Stopping the call in 5 s" with Keep recording;
  Pacenote's own recorder does not count, a call without a meeting app is never stopped. Settings >
  Integrations > Calendars > "Stop the call when the meeting ends".
- **Tips window or Home, not both (2026-11-10, owner):** opening the tips window closes Home, and Home in the tips
  window closes the tips window; the call goes on and Tips brings the window back.
- **"Not ready" is bright orange again (2026-11-10, owner):** it had turned brown in the light theme (amber #B45309).
  Text is now #E8590C (light) / #FFA940 (dark), dots and pills #FF8A00 / #FFA826. A test
  (`tools/tests/test_theme_pending.py`) fails if it gets dark, dull or red again.
- **Text can be selected and copied (2026-11-10, owner):** in the tips window a drag over a card promoted it and the
  next tip redrew the window, so a line could not be selected to paste into the ask field. Now a drag that selects
  text is not a click, and a new tip waits up to 20 seconds while text is selected. On the call page and the upcoming
  call page the title and every text can be selected and copied.
- **The model decides when to search the project (2026-11-10, owner):** on a handover call, "давай мені по К2" got a
  line from the brief marked answered, and a question to the PM ("what did you find on payments?") got nothing,
  although the answers were in the project folder. There is no rule on the PM's words now: a typed question is read
  as an instruction in the moment of the call, and the answer or a tip can ask for a search of the project in the
  model's own words. When the answer is already given, that search runs quietly and its card comes only when it found
  something.
- **The preparation says what you already know and what is open (2026-11-10, owner):** the brief adds "What you
  already know" (recent work and findings on the project, also Claude's research you may not have read, with sources)
  and "Open by topic" (known, unclear, and the questions that follow from the gaps, worked out from the material, not
  copied from a list). It gets the files changed in the project folder in the last 7 days. Claude ways of the
  preparation only.
- **Earlier calls reach the preparation again (2026-11-10, owner):** the digest of recent calls read only `<stem>.md`
  and skipped the app's `<stem>.app.md`, so every preparation since the app started recording said "0 calls". It now
  reads both.
- **The last minutes card is readable (2026-11-10, owner):** "N min left" listed every open agenda item in one cut
  comma line. Now it shows how many are left, the first three as a short list and "+N more in the agenda", which opens
  it; the recap below it is smaller.
- **Mute in the floating controls (2026-11-10, owner):** a microphone button between Pause and Record turns your
  microphone off and on, the same as in the tips window.
- **No Notion dialog after a call (2026-11-10, owner):** "Meeting page created in Notion" no longer opens a window
  after every call; the link is on the call page. A failed write still says so.

## 0.9.6 (2026-11-09)

- **The folder index waits for power and skips generated folders (2026-11-09, owner):** a full index of a project
  with benchmark output ran 3 hours on four cores, on battery. Now the index starts only on mains power; when the Mac
  goes on battery, a running `lt index` saves what it has embedded and stops, and the project continues once you plug
  in (`defaults write io.github.example.livetips indexOnBattery -bool true` turns this off). `runs`, `_judge`,
  `worktrees` and `wt-*` folders are never indexed, and each project root or extra folder can list more in a
  `.livetipsignore` file (a small subset of .gitignore: `private/`, `/docs/old/`, `*.log`). Changes inside skipped
  folders no longer start a reindex. A long first build saves every 5 minutes, so a stopped one continues where it
  was instead of starting over (rules/index.yaml: skip_dir_globs, ignore_file, power, checkpoint_s).
- **Start call opens the meeting (2026-11-09, owner):** starting a call from the calendar also opens its Meet, Teams or
  Zoom link, in the place this series used before: a Chrome profile (found by its email, so the same profile with
  another folder on another Mac still works), the Google Meet app of a profile, the Teams or Zoom app or the default
  browser. A new series asks once in a small panel; after that it opens at once with "Opened in ..." and Wrong place,
  which offers the other places and moves the wrong one to the end. Meet links get the chosen account
  (`authuser`). Nothing is set up per project. Settings > Integrations > Calendars: Open the meeting when I start a
  call (on by default) and Forget all. The call-start offer, made when the meeting is already on, never opens it again.
- **One row per meeting (2026-11-09, owner):** the same meeting invited to two connected accounts showed twice on Home
  and in the menu bar. The same link and start now make one row (the attendees are not compared; without a link, the
  same calendar UID and start); it keeps the details of both copies, and a brief or a hidden state made on either copy
  stays.
- **Theme (2026-11-09, owner):** Settings > General > Theme: Same as the Mac (default), Light or Dark, for every window.
- **Call agent, beta (2026-11-06, owner):** an opt-in Claude agent for the whole call (Settings > AI > Call agent),
  built on the Claude Agent SDK. A question the brief does not answer goes to one agent session that remembers what
  it already found and the lines it has seen. Besides reading and searching the project folders it has Pacenote's own
  tools: the brief and the fact book, the call so far, the folder index and earlier calls of the project. Read-only:
  no shell, no web, no writes, no skills or settings of your own. It uses the Claude API key only, never the Claude
  account. On a 30 minute test call with five questions: $0.11 on Sonnet, about 6 s an answer ($0.01 on Haiku),
  against $0.33 and about 11 s for the Claude Code search. A budget per call ($1 by default); when it fails, is off or
  is spent, the 0.9.5.4 search answers. Needs the optional Call agent component (about 320 MB).
- **Background searches of the call agent, beta (2026-11-06, owner):** a second switch under Call agent, off by
  default. When the other side asks you something the brief does not cover, the agent looks it up on its own, at low
  priority, and a card appears only when it found the answer; a "not found" never shows. Your own question always goes
  first and stops a background search in flight. Its own share of the call ($0.25 and at most six searches by default,
  part of the agent budget), at most one a minute, never the same question twice. Economy mode switches it off
  explicitly, also in the middle of a call (the log says why a search was skipped).
- **Shared tools (2026-11-06):** the call agent now also takes the open promises, the active decisions (the register
  snapshot plus decisions from calls after it, the newer one wins) and the project's current state with its date,
  besides the brief, the call so far, the folder index and earlier calls. The same read-only tools serve the
  preparation (below), so both see the project the same way; an empty source says "(no data)" instead of guessing.
- **Research preparation, beta (2026-11-06, owner):** three switches in Settings > AI > Preparation (beta), only on the
  Claude ways of the preparation (the Claude account and the Claude API key). *Pacenote tools
  first*: the preparation takes the last calls, promises, decisions and project state from those tools before it
  searches the folders. *Check the facts*: after the brief is written, a separate check on Haiku looks for the source
  of every number, date, owner and decision; a claim with no source gets "(unverified)" at the end of its line, and a
  claim a newer source says otherwise is corrected in place with a short note, for example "The pilot starts November
  16 (corrected per the decision Nov 3)". Nothing is removed; the original brief stays next to it
  (`<base>.brief.preverify.md`) and the check writes `<base>.verify.json`. *Research in parallel*: the preparation
  splits the research into 3 to 5 topics and gives them to at most five read-only helpers. On the API key a preparation
  with these features has its own limit ($1.50 by default). Economy mode keeps the tools and the check on Haiku and
  turns the parallel research off. *Pacenote tools first* is on by default: in our measure it made the preparation
  8-30% cheaper at the same quality; the check and the parallel research stay off by default.
- **Home shows a preparation for a call that has already begun (2026-11-06, owner):** Get ready > Prepare for a
  call whose calendar time had started closed the form and Home kept the plain "in progress" card, so the
  preparation running in the background was invisible. A running or waiting preparation now shows on the card.
- **Menu bar: the economy switch is a leaf icon (2026-11-06):** with its label the footer wrapped ("Econom / y on")
  and cut the month's spend; a filled green leaf means on, the state is in the tooltip and for VoiceOver.
- **Monthly limits per AI provider (2026-11-06, owner):** Claude, OpenAI and Gemini each get their own monthly limit
  and alert share (80% by default) in Settings > AI; only providers with a key are shown. At the alert share a
  notification comes once a month and the menu bar icon turns orange; at the limit Pacenote stops using that key until
  the next month (Claude can move to the Claude account with auto-switch on). The spend is the one in Usage.
- **Economy mode (2026-11-06, owner):** switched by hand, also during a call (the leaf in the menu bar, or its own
  section in Settings > AI), and it now means the least API money: where an account's plan can pay, it pays. At once,
  also during a call: the call agent answers on Haiku with small limits ($0.05 a question, at most $0.25 a call), the
  background searches stop, the deeper folder search runs on the Claude account instead of the key (signed out: the
  folders are searched on the Mac and the tips model answers), typed questions go to the tips model. From the next
  call: live tips on the cheapest model of their way. From the next job: the preparation and the after-the-call jobs
  move from the Claude or OpenAI key to the Claude or ChatGPT account when it is set up; without one the
  after-the-call jobs take the cheaper model and the preparation stays as it is; Gemini stays on its key. The monthly
  limits apply as before. The leaf shows whenever there is an API key.

## 0.9.5.4 (2026-11-06)

- **Questions dig into your folders on every AI way (2026-11-06, owner):** with tips on OpenAI, Gemini or a ChatGPT
  account, a typed question or HELP NOW with no ready answer gave a bridge sentence and stopped: the deeper search ran
  only through Claude Code. Now it runs on every way. When the preparation runs on Claude, Claude Code reads the
  folders as before; otherwise Pacenote searches the project folder and every folder added to the call itself and the
  preparation's model answers from the passages, as a new card. The quick answer also searches the added folders
  (before, only the project folder), and HELP NOW gets passages for the open question.
- **Typed questions use the preparation's model (2026-11-06, owner):** a question you type in the tips window is
  answered by the model set for the preparation (Settings > AI, for example Sonnet or GPT-6.1 Sol) instead of the
  fast tips model, when that way answers in seconds (a Claude or OpenAI key, Gemini API). With a Claude or ChatGPT
  account or the Gemini account the question stays on the tips model and the deeper search uses the preparation's way.
  If that way is out, the tips model answers.

## 0.9.5.3 (2026-11-05)

- **Tips read like a person talking (2026-11-05, owner):** tips were telegrams (a 7-word label, a 12-word phrase) and
  had to be re-read. Now the first line is a plain sentence about what is happening ("Mike asks who signs off
  security"), a new quieter line says why it matters and what the brief says, and the phrase is 1-3 natural sentences
  you can say as is. Facts are full lines of up to 16 words. The compact window still shows only the phrase
  (rules/diet.yaml limits, new `why` field in the tip schema).
- **Long tips get a smaller font (2026-11-05, owner):** when the phrase and its context are long, the main card uses a
  smaller font instead of filling the window.
- **Hide the main card (2026-11-05, owner):** the window menu has Hide the main card. All tips then go to one feed,
  newest on top, with the question above each; a click on a row still opens it big, and Show the main card in the
  feed header brings it back. The choice is kept on this Mac; the compact window always keeps the main card.
- **Recent calls fill the width (2026-11-05, owner):** the three cards on Home now share the full width of the blocks
  above them instead of sitting at their minimum width on the left.
- **"Not ready" is amber in the light theme (2026-11-05, owner):** the not-ready colour read as pale red on white; it
  is now amber (B45309, 5.0:1 on white) on Home, the call pages and the call controls. The dark theme is unchanged.

## 0.9.5.2 (2026-11-05)

- **No Risk card for your own words (2026-11-05, owner):** a risk you say yourself is no longer a card in the feed
  during the call; you just said it. It still goes to the call picture, the Risks section of the summary and the risk
  register. Risks the others say still get their quiet card.
- **A strong line holds the topic (2026-11-05):** one line of the other side that matches a fact very closely (0.18
  above the small-talk floor, `semantic.yaml > fact_window > line_strong`) now shows the fact at once instead of waiting
  for a second line or a matching minute. A replay of three recent calls added one fact (a long technical discussion
  that was missed) and no new noise.
- **Meeting notes on the call page (2026-11-05, owner):** a past call's Summary tab is now readable meeting notes:
  a short summary, Decisions, Action items and Open questions, and 4-8 topics with a one-line outcome and a few points,
  every item with its time; a click on a time opens the transcript there. Garbled names are fixed from the project's
  names, doubtful ones go into one Unclear line instead of "heard ..." in the text. Copy puts the notes on the clipboard
  with their headings and lists (Markdown and rich text), Export sends them to Word, Markdown, Notion or Google Docs.
  They are one more request after the full notes (about $0.05 to $0.10 a call) and are kept as the
  `## Meeting notes` section at the top of `<call>.notes.md` (rules/notes.yaml, schema 2). Older calls show Make
  meeting notes. The former Summary is the What was discussed tab, unchanged.
- **The meeting page in Notion carries the Meeting notes (2026-11-05, owner):** the summary, decisions, action items as
  to-dos, open questions and topics, with bold names and times. The app starts the notes and the page together, and the
  page waits for the notes (up to 10 minutes) instead of a separate short wrap-up.
- **Export looks the same everywhere (2026-11-05, owner):** headings, lists with their indents, bold and italic now
  reach Word, Google Docs and Notion as real headings and lists, not `##` or `**` (Word's Heading styles in the .docx,
  which Google Docs keeps; Notion headings, bold text and nested bullets). Edit before you export has Preview, the
  document as it will look, and Edit Markdown. With Meeting notes, Decisions, Tasks and Risks start unticked.
- **Fixed: a recording of one window had no call sound (2026-11-05):** macOS gives no sound with a one-window
  capture, so only your microphone was in the file. The call's sound now always comes from its own stream (the whole
  system sound, Pacenote's own sounds left out), whatever the picture is: a window, a screen or none.
- **Naming a speaker, redesigned (2026-11-05, owner):** one sheet for the speaker card, a named chip and "Unknown voice"
  in the transcript: the name with the people of this meeting listed inside the sheet (no system dropdown over the
  controls), their side next to each, and Team or Client as two clear choices, now also when you give a line to
  someone. Picking a known person sets the side; a new name asks for a side before Save.
- **The who-is-speaking sheet saves by itself (2026-11-05, owner):** no Save button: a click on a person whose side is
  known saves at once; otherwise a click on Team or Client does. Click the name again to change it. Fixed: a click on a
  name chip closed the sheet before anything was saved (the chip was redrawn and counted as a click outside).
- **Where the offered names come from (2026-11-05, owner):** the names are chips in groups that say why each is there:
  Sounds like (the voice match, with its %), On this call, Invited to this call, Project people. The voice library
  stays behind "N more from your voice library" (or shows when you type), so an invitation of 3 people offers those 3,
  not a crowd. The recorder now sends the source of each name (`known_src`, additive; older windows ignore it).
- **Tips window icons (2026-11-05, owner):** pause, play, stop and Home in the top bar are one family (16 px, rounded,
  the same weight); Home has the size of the other tools and no longer sits apart.

## 0.9.5.1 (2026-11-05)

- **Fixed: the Record this call card (2026-11-05):** in the tips window's ready state, Off, Sound and Sound and screen
  were drawn as a thin line with the labels over the text below (the card used the class name of the agenda bar). They
  are a segmented control again. With no call window open yet, the card shows the screen from Settings instead of
  "Choose what to record".
- **Floating call controls (2026-11-05, owner):** Tips is the button to find without looking, a filled blue tile; Home
  stays first but quieter. The Record button opens an AppKit menu at the pointer: the SwiftUI menu drew nothing in the
  strip, so the button was missing (also in the menu bar panel).

## 0.9.5 (2026-11-05)

- **Floating call controls as a vertical strip (2026-11-05):** the panel is a narrow strip with the Pacenote mark on
  top (its dot: green while transcribing, orange when paused, red while the call is recorded), then Home, Tips,
  pause/resume transcription, one Record button and End call. The Record button opens a menu: record the sound and
  screen or the sound only; while recording, pause or resume, record another window, stop only the recording (the call
  goes on) or end the call and save. No running time in the strip or the menu bar: it is in the tips window. The call's
  name is in the mark's tooltip; right-click the mark to hide the strip.
- **Menu bar panel redesign (2026-11-05):** the call is a full-width card with Show tips, Record and End call; the calls
  ahead are rows with their time and state; actions have icons and shortcuts; the money and Help (with Quit) are in
  the footer.
- **Prepare the recording before the call (2026-11-05):** the tips window's ready state has a Record this call card
  (Off, Sound, Sound and screen). For the screen it shows exactly what will be recorded (a small picture, the app,
  the window and its size) with Change; the recording starts with Start listening, nothing is asked at the last second.
- **What to record, redesigned (2026-11-05):** Windows and Screens on the left, on the right a live picture of the
  selected window or screen with its size, and Show on screen, which draws a blue frame with the name around the real
  window for a moment (the frame is never recorded), to tell two similar windows apart.

- **Call recording (2026-11-05, off by default):** save the call's sound, or the sound and the screen, on this Mac in
  `<project>/video/`, to watch a call again (for example the other side's reactions). Start call > Record the call
  (Off, Sound, Sound and screen) for one call; Settings > Call recording > Record every call for all. In the call the
  tips window's top bar has Record, then the time with Pause and Stop; Stop and Record again make a second part. A whole
  screen (the main one or another monitor) or one window (asked when the recording starts, or the call's window found
  by itself), switchable during the call; Pacenote's own windows and sounds are never recorded. The call's sound and
  your microphone in one track. Light (1280 px, the default), Standard (1920 px) and Sharp (2560 px), HEVC (the
  default, about 200 MB an hour at most with Light; Google Drive plays it) or H.264, with the most an hour takes shown
  in Settings. The file is written as it goes and saved when Pacenote quits. Never sent to an AI.
- **Recordings to Google Drive (2026-11-05):** Upload to Google Drive on the call page, or every recording after the
  call, into My Drive > Pacenote > <project> of the account you choose (`drive.file`, Pacenote sees only what it made);
  resumable, it goes on after a dropped connection or a restart. The call page shows the recording: length, size,
  Play, Show in Finder, Open in Drive.
- **Screen recording permission in onboarding (2026-11-05):** asked together with the microphone and the system audio
  (optional), so a recording never stops to ask; Settings > Call recording shows it and asks again.
- **Recording consent names the recording (2026-11-05):** when the call is also recorded, Settings > General > Recording
  consent says or copies its second message ("transcribes and records this call"), also when the recording starts
  later in the call. PRIVACY updated.
- **Call pages redesign (2026-11-05):** the pages of a held and an upcoming call are built from Home's cards: a header
  card with the actions on the right, counts on the tabs, Summary in two columns (topics with times and quotes; the next
  call, agenda progress, open questions), On you and On them side by side with others grouped by person, a transcript
  grouped by speaker with speaker filters. Fixed: topic titles showed stray stars and were cut at 10; Decisions falls
  back to the call notes.
- **Menu bar while recording (2026-11-05):** during a call the P stays as it is and only its small dot turns red.
- **Floating call controls (2026-11-05):** a movable panel above other windows while a call is running, with the
  transcription state, Home, Tips, pause/resume transcription and End call. Active sound or video recording has
  separate pause/resume and Stop and save controls. On by default; turn it off in Settings > General or the panel menu.
  Its position is remembered. With the panel on, the menu bar uses only the icon; the timer is in the panel.
  macOS determines menu bar order; Settings explains how to move the icon with Command-drag.

## 0.9.4.1 (2026-11-05)

- **Fixed: tip rating (2026-11-05):** a click on the amber wave or the red cross opened "What was off?" and hid it at once,
  and the rating was not counted. The window kept the rating only on a temporary copy of the card, and the next state
  update replaced it. The rating now lives in the feed (it survives updates and a rebuild of the card, with the reasons
  and the comment), so the box stays open until Save or Skip and the mark is kept.
- **Documentation for 0.9.4 (2026-11-05):** README and the guide (English and Ukrainian) now cover the three ways to the
  AI (Claude, ChatGPT, Gemini), the Gemini account through Antigravity CLI with its warning, plan B, OpenAI prompt
  caching, Settings > Usage, the measured prices with a link to the pricing page, rating tips and learning from ratings
  (edits.jsonl schema 2), one person with many names, Meet naming the voices and Help improve Pacenote. The guide has a
  section about the new website (14.1r) and the privacy section names where text goes. PRIVACY and TERMS link to
  pacenote.bodco.pm and TERMS covers the Gemini account and the website. DEVELOPMENT.md describes how the website is
  built and published, the telemetry Worker (what it validates, deploy, looking at the data) and the shared learning
  fixture.

## 0.9.4 (2026-11-05)

Includes 0.9.3, which was not released on its own.

- **Rate tips (2026-11-05):** each card ends with a green check (useful), an amber wave (fine, but off the point) and a
  red cross (not useful), own icons of one stroke width. After the wave or the cross: reason chips (Off topic, Late,
  Wrong fact, Too long, Not now) and an optional comment. The tips engine reads them during the call (STATE.pm_ratings:
  fewer of a kind off topic, shorter after too long, the comment wins; red tips and facts are never muted), the skill
  gets them as before (tip_feedback).
- **Learning from ratings and a richer corrections log (2026-11-05):** ratings join edits.jsonl; a tip rated down on
  two or more calls is a standing lesson for the tips of every next call and for every preparation. Every line now
  carries surface, call type, the way to the AI per job, app and rules versions (rules/learning.yaml, schema 2; the
  shared fixture covers ratings).
- **One person, many names (2026-11-05):** Settings > Speakers > Voice library > Names keeps the primary name and other
  spellings; Merge into asks which name stays, either one or a fuller one. Earlier transcripts are not rewritten.
- **Google Meet names the voices after the call (2026-11-05):** the Meet record is read by itself after End call (1.5 to
  20 minutes later). With Meet's transcript, voices are matched to participants by time; without it, the participants
  are offered first and the one-voice, one-participant case is named. The call page's Google Meet record does the same.
- **Help improve Pacenote (2026-11-05, off by default):** Settings > General > Privacy sends the usage log's event names
  and numbers of whole days once a week, with a random id per Mac, to the author's Cloudflare Worker (app/telemetry).
  Never call text, comments or names; Show what is sent opens the next batch. PRIVACY updated.

## 0.9.3 (released as part of 0.9.4)

- **Gemini API (2026-11-04):** Settings > AI has a third tab, Gemini, with a key (aistudio.google.com/apikey, a project
  with billing on: Google may use free-tier content to improve its products and does not use paid-tier content).
  Gemini can run the preparation, the tips and the work after the call, with a model per job: Gemini 3.5 Flash-Lite
  (fast, the default during the call), Gemini 3.8 Flash (balanced, the default for the preparation and after the
  call), Gemini 4 Argon. The classic streaming API is used: no stored interactions, no tools, no files.
  Spending counts Gemini prices, with the rises Google announced (Argon from 1 December 2026, Flash from 1 January
  2027). livetips_m0/gemini_provider.py, geminiprep.py, rules/ai.yaml > gemini.
- **Plan B through Gemini (2026-11-04, off by default):** Settings > AI > Automatic switching has "Use Gemini when
  Claude or ChatGPT is out". When the chosen way has no credit, hits its plan limit or has a bad key, the job goes to
  Gemini (tips, preparation and after the call), and goes back as soon as the chosen way answers. The text of the call
  then reaches Google, which is why it is a switch you turn on. A chosen Gemini never falls back to another provider.
- **Gemini account (2026-11-05):** the preparation and the work after the call can run on your Google account
  through Google's Antigravity CLI (`agy`): your plan pays, no API key. Settings > AI > Gemini shows the sign-in and
  the account's models (default Gemini 3.8 Flash, medium). Each request runs in an empty folder with no file, shell or
  write access, and Pacenote removes agy's own copy of the conversation afterwards. Not for tips during a call: a
  request takes 20-30 seconds. With plan B on and no Gemini key, the account takes over those jobs. When it is chosen,
  a red warning says that Google's Antigravity terms forbid use through third-party software (the account may be
  suspended) and let Google use and review the conversations, with a link to the terms.
- **Usage: AI through API keys (2026-11-04):** Settings > Usage shows every provider with an API key (Claude,
  OpenAI, Gemini): spend by stage (call preparation, live tips, after the call, total) and by model with requests and
  tokens, for today, the last 7 days (the default), this month or chosen dates. The preparation through the OpenAI or
  Gemini API now counts its cost (it was logged as $0), and each preparation line in the spend ledger names its model.
  The Claude and ChatGPT accounts are paid by their plans and are not counted.
- **Developer: provider bench (2026-11-04):** `tools/provider_bench.py` replays 5 invented meetings
  (Fixtures/bench, American names only) through Claude, OpenAI and Gemini variants and compares cost, latency and tips.
- **OpenAI prompt caching (2026-11-04):** on the OpenAI API route the blocks Pacenote marks for caching (the call's
  rules, brief and facts during the tips) now carry explicit cache breakpoints (30 minutes, renewed by every read), the way
  Claude's `cache_control` works. Cache writes are billed apart from ordinary input and are shown in the cost; a model that
  rejects the cache settings is asked once more without them. livetips_m0/openai_provider.py, cost.py (GPT-6 prices).

## 0.9.2 (2026-11-04)

Includes the Google accounts work of 0.9.1 (never released on its own) and the fixes from the audit of a
live call.

- **Google verification submitted (2026-11-04):** the Pacenote OAuth app passed Google's branding check and its data
  access (5 sensitive scopes, none restricted) was submitted for review. Until Google approves it, the sign-in still
  shows "Google hasn't verified this app" (Advanced, then Go to Pacenote) and the 100-user cap applies. The privacy
  page has a Google user data section with the Limited Use statement. No app behaviour changed.
- **Fewer lost and wrong tips with OpenAI (2026-11-04):** an answer that ran past the output limit after a complete
  JSON is kept (the rest is cut) instead of being thrown away; without a complete JSON it is asked once more with a
  larger limit. A tip with stray tokens in another script is dropped. run.json now names the route and the model each
  role really used (it showed the Claude ids while the tips ran on OpenAI), and the request log keeps the reasoning
  tokens, the cut and the retry. rules/ai.yaml.
- **Card hygiene (2026-11-04):** a "your turn" card is no longer shown by its trigger (the PM decides when to speak);
  a card with only regex triggers no longer fires by the meaning of its text; a card shows by meaning once per call;
  `lt prep-check` warns about one-word triggers the recorder ignores and `--fix` moves them to `words`.
  rules/semantic.yaml.
- **Facts follow the topic, not one line (2026-11-04):** a fact card also matches the last minute of what the other side
  said, so a point made over several lines gets its fact; it is not shown when you just said it yourself, when the
  last minute is about something else, or a second time on the same topic (a question still gets it).
  rules/semantic.yaml > fact_window.
- **A ready answer to a statement (2026-11-04):** when the other side states something (a claim, a doubt, a pain)
  that the prepared material answers with a ready answer, proof or caveat nobody said yet, a 🟠 tip gives it, at most
  2 in 10 minutes and once per topic; off in interviews. rules/triggers.yaml > answer_in_primary, rules/diet.yaml.
- **The main document in the preparation (2026-11-04):** the files you add to a call are named to the preparation as
  the primary document: each of its sections gives a fact or card marked primary, its "what is missing" points and
  ready answers stay whole sentences, and "Needs confirmation" keeps only conflicts it does not resolve. The run of a
  preparation keeps the names of the files it read and searched (never their content). An agenda item to agree or
  decide is no longer ticked done without a clear yes from the person who decides. rules/agenda.yaml, sweep.md.
- **Google calendars folded (2026-11-04):** Settings > Integrations > Google shows each account's calendar list
  folded, with how many are on; click to open it.
- **Developer: local layer replay (2026-11-04):** `tools/replay_local.py` replays the recorder's facts and cards on a
  recorded call with the same thresholds and model; on the Mac it reproduces a live call item by item.

- **Call notes in the call's language (2026-11-04):** the notes after a call (and the call page Summary made from
  them) are written in the language the call was held in, taken from the transcript, not in the app's interface
  language. rules/notes.yaml.
- **Start a call now (2026-11-04):** the arrow with Plan a call is part of the blue button now, not a loose chevron.
- **Fix: preparation through the OpenAI API (2026-11-04):** with GPT-6.1 Sol (the default for the preparation and after
  the call) every request failed at once with "OpenAI: HTTP 400": Sol and Astra do not accept the lowest reasoning
  setting the app sent. They now get the lowest one they accept, a model that still refuses it is retried once, and the
  error line says which setting was refused (never the request text).
- **Google accounts (2026-11-04):** Settings > Integrations > Google connects one or more Google accounts, like Notion
  workspaces (sign-in in your browser; tokens in the Keychain; Remove revokes them). Their calendars show on Home and in
  Coming up next to the macOS ones, without doubles (the same event from Internet Accounts shows once); the main calendar
  of each account is on, the others can be ticked. A Google Docs, Sheets or Slides link in a call's setup, or a document
  attached to the invitation, is read through your account before the brief is made, also when the document is private.
  Export has Google Docs (a new doc in the chosen account). A past call's "..." menu has Google Meet record: the
  participants and, when transcription was on in Meet, the Meet transcript, saved next to the call. Rules: google.yaml.
- **Resizable tips window (2026-11-04):** drag the border between the tips and the side panel (Transcript, On me,
  Brief) to make either wider; drag the bottom edge of the open agenda to show more or fewer items. Both are kept;
  double-click goes back to the default.

- **OpenAI model per job (2026-11-04):** Settings > AI has an OpenAI model for the preparation, the call and after the
  call, each with its Claude counterpart and price: GPT-6 Luna (fast, like Haiku, the default during the call), GPT-6.1
  Terra, GPT-6.1 Sol (like Sonnet, the default for preparation and after the call), GPT-6 Astra, and the older GPT-5.4
  mini. The preparation no longer shows Claude models when it runs on the OpenAI API. Spending counts the GPT-6 prices.

- **Home call cards like the mockup (2026-11-04):** the live call and the next call are big white cards: what the
  call is on the left (live timer, lines and tips so far, project, people, the brief state in green or orange), one
  big action on the right (Show tips, Get ready, Start call) with one link under it; the live card also has Prepare
  again / Prepare now and End call. Coming up sits in a white card too.

## 0.9.0 (2026-11-04)

- Live agenda: stable same-call identities survive rewording and reordering; all manual states and the current
  item survive. Ambiguous legacy matches stay open. Restore the previous agenda after an ordinary refresh.
  Repeated context corrections no longer overwrite the suspended agenda with an empty one. Situation results
  apply their revision check and derived state atomically; model requests do not hold the state lock.
- Offline fact-quality audit separates development and held-out calls, reports lost useful facts, and requires
  human-reviewed labels before recommending a threshold. Semantic evaluation reads actual fact books when present.
  Runtime semantic thresholds are unchanged: increasing the cosine threshold discarded useful recorded facts.
- Latency audit reports audio-to-transcript, first gist and final response separately; missing audio timing is
  excluded from audio latency and UI paint is explicitly unmeasured.
- The agenda ID markers on checklist lines no longer show in the brief view on the call page and in the brief window.

- **Live tips reliability:** suppress expired automatic requests before generation, streaming and final output;
  repeated transcript lines cannot trigger twice. Context corrections from the live window rebuild preparation,
  invalidate old model responses and clear the obsolete agenda. Preparation checks participant/goal/source conflicts
  and includes live essentials. Exact completed/skipped agenda questions survive ordinary refreshes.
  Noncritical repeated topics share a card; manual answers and red warnings remain separate. Interviewer tips
  ask follow-up questions rather than answering for the interviewee. Backchannels alone no longer trigger the
  situation model. Rules: diet.yaml and live_prep.yaml. Use Correct context, type the correction, then Enter.
- **Live tips reliability, review fixes (2026-11-04):** the interviewer gets answer tips to questions the other side
  asks them again; only an automatic statement that would answer for the interviewee is held back. A correction
  reaches the tips even when the brief cannot be remade, is sent once in the cached brief block instead of with every
  request, and a failed or cancelled remake brings the old agenda back with its states; answers, the speech card and
  the brief are no longer hidden by it. Old speech still moves the agenda and the brief reload, it only starts no
  tip; a line without timing ages from when it arrived. A late red warning still shows (up to 40 s, marked late).
  The same non-red gist within 5 minutes is dropped (9 of 31 tips of a recent discovery interview).

- **Call pages (0.9.0, 2026-11-03):** an upcoming call has its own page in Home (from its name on Home, on Coming up
  or in the menu bar): Setup (what kind of call, what matters, files, the rest under More settings; changes apply
  only on Save and leaving with unsaved changes asks), Brief, Tasks (on you, waiting on others, decided last time)
  and Earlier calls, with Get ready or Start call on the right. A past call has tabs: Summary (in short, what was
  discussed, for the next call, open questions, the agenda), Decisions, Tasks, Risks, Transcript and Sales for a
  sales call. "Add to Tracker" replaces "Add to register"; nothing goes there without a click unless auto-add is on.
- **Export (0.9.0):** a past call exports to Word (.docx), Markdown (.md) or a Notion page in the meetings database,
  with the sections to include and the whole text editable before it goes out. Edits change only the export.
- **Tracker (0.9.0):** one screen with the tasks, decisions and risks of every project, filtered by workspace, project,
  call, owner, status and text, grouped (overdue, this week, later; waiting for your OK, confirmed; open). It reads
  what is in Notion from the local Notion mirror and the call commitments kept on this Mac; no new register, no
  schema change. Settings > Modules turns it off.
- **Prepare now / Prepare again during a call (0.9.0):** a strip under the tips window header shows the brief and
  remakes it in the background from what was said so far plus the project files. Recording and tips keep going; the
  new brief replaces the old one at once and the old one is kept as the previous version. The skill does the same on
  the PM's words. Contract: rules/live_prep.yaml.
- **Menu bar panel (0.9.0):** the same soft Ready / Not ready pills and the same one main button as Home; the call name
  opens its page.
- **Claude and ChatGPT side by side (0.9.0, 2026-11-03):** Settings > AI and the onboarding have two tabs, Claude
  (Claude Code sign-in, Claude API key) and ChatGPT (ChatGPT account through Codex, OpenAI API key). The OpenAI API can
  now prepare calls too, not only give tips and write the notes after the call, so every job can run on either
  provider. Contract: rules/ai.yaml.
- **Not ready is orange (0.9.0):** a call that is not prepared shows a clear orange, not brown.
- **New Home (0.9.0, 2026-11-03):** Home shows what is next and what already happened, nothing else. The
  next call has one main button (Get ready, Start call, or Start call that only records without Claude) and one link
  under it; the rest of today and tomorrow is a Coming up line with Ready / Not ready, a "..." menu and Undo for a hidden
  call; Recent calls are three cards with one sentence from the notes and the number of decisions and tasks. Colours
  follow the call's state, not the project. The status line and Finish setup became one pill in the header, shown only
  when something needs you. This week's numbers moved to Settings > Usage, "What Pacenote can do" to Settings > Help,
  On you to the Tracker screen. A call can start without a project: it goes to the app's own folder ("My calls").
  Docs 14.1m.

- **ChatGPT account through Codex, alongside Claude:** onboarding and Settings > AI offer browser sign-in through
  the official Codex CLI and a separate account route for preparation, live tips and after-call jobs. API-key
  login is rejected for this route; OAuth credentials stay with Codex. Preparation uses a context pack built
  by Pacenote and writes the brief, speech, cards and facts without giving Codex file or tool access. Ephemeral,
  read-only CLI jobs do not load user config or switch providers automatically. Contracts: rules/ai.yaml;
  setup and account/API limits: README.md and README.uk.md.

- **OpenAI API for live tips and after-call work:** Settings > AI accepts an OpenAI key in macOS Keychain and
  offers OpenAI API for those two jobs, using GPT-5.4 mini with streaming Responses, no stored responses, token
  accounting and the existing live-call spending limits. Preparation can use Claude Code, the local model or the
  ChatGPT account route.
  OpenAI does not auto-switch providers; Claude Code deep folder lookup is disabled for OpenAI live tips, while
  local project search stays available. Contract: rules/ai.yaml; setup and limitations: README.md / README.uk.md.

- **On me is yours only, and Home from the call window (2026-11-03):** other people's promises from earlier calls no
  longer sit among yours with "on X" and a disabled tick: they are a folded "Waiting on others" group by person, can be
  ticked when done (closes them in the register) or taken over with Mine, and never count in On me. A house button next
  to More opens Home (also Command-0); it hides in a very narrow window.
- **Agenda: Skipped, and the list keeps its scroll (2026-11-03):** a click now goes not raised, now (blue), done
  (green), skipped (crossed out, for an item that is not relevant); a skipped item is never reminded, never carried
  into the next call and shows as Skipped on the call page. The opened agenda shows a legend of the four states and
  no longer jumps back to the top a second after you scroll (it was rebuilt on every update).
- **Two real calls reviewed (2026-11-02), docs 14.1l:** the agenda takes up to 20 checklist items with the full text
  on a click and for the model, and skips brief lines that only point elsewhere; interview follow-ups no longer stop
  after the PM's "mhm" and come again every 150 words of a long answer, as open questions for hiring and discovery
  interviews alike; "Anything else?", "my list is closed" or a typed "what did I forget" give one red tip with what
  the agenda and "Decisions to obtain" still miss, checked against the whole transcript; Proactive switched on during
  a call now changes the model's rules; a card found by meaning no longer fires on the PM's own words and comes back
  after 15 minutes at the earliest; HELP NOW shows a raw folder snippet only when nothing else matched, without
  Notion page ids. Also fixed: rules/recording.yaml was not valid YAML.

- **Pushbacks and "why do we need this":** two reactive tips in the PM mode, not only in sales calls
  (rules/triggers.yaml). `scope_pushback`: the other side pushes back on an estimate, a term, a price or the scope; the
  tip acknowledges, names what drives the estimate and offers the choices, never a number. `value_doubt`: the other
  side doubts the work is needed or has forgotten why it is in the plan; the tip gives the reason from the Decision
  register, the brief or the answer cards, the value in the client's terms, and for work the client cannot see what it
  protects and what skipping it costs later. The preparation adds "Likely pushbacks and value questions" to the brief
  (not in a sales call, which keeps "Likely objections"). Off for interviews. Docs 14.1k.
- **"Can't hear the other side" waits for your silence:** it shows only after you have been quiet for 15 s and no call
  audio came for 45 s (never during your own talk); "Not recording" after 60 s with no sound at all (rules/recording.yaml).
- **Tips window, "Can't hear the other side":** the red strip stays with Check audio and Details, but it no longer
  hides the brief, the agenda and the tips (a pause or a long monologue of the PM is not a broken call), and the list
  no longer jumps back to the top when the strip comes and goes.
- **Tips window, the big card:** an answer stays big for 3 minutes, any other card for 5; older cards all go to the
  list below instead of one old answer covering newer tips. Your speech too leaves the big place after 5 minutes and
  has Collapse (docs 14.1l).
- **Tips window, On me:** the tab did not open when an open item from an earlier call was on someone else (two
  interface strings had the same key); any failing part of the window no longer stops the rest and is logged in
  `logs/window.log`.
- **Tips window:** the big card and the earlier cards scroll together; in a short window the bottom of the big card
  and every card below it were cut off.
- **Start call:** Rehearse shows only for Presentation calls; until the talk is prepared it is greyed with an (i) that
  says how to prepare it (attach the deck, press Prepare).

## 0.8.8.1

- **Decision conflict tip:** the reminder sentence said "decision 1" (its number in the snapshot); the rule now asks
  for the decision itself, never its number (rules/decisions.yaml).
- **Add all on the call page:** the last decision of "Add all" still ran the "Replaces?" check; now none does.
- **Ukrainian:** the reasons under Decisions and Risks and the HubSpot hints named the Settings path in English
  ("Settings > Integrations"); they say "Налаштування > Інтеграції" now.

## 0.8.8

The decision register, automatic add after a call, and the Workspace property (rules/decisions.yaml):

- **Decisions to Notion:** Settings > Integrations > Notion > Databases has a Decisions row (the Control Tower
  Decisions database). The call page has "Add to decision register" on each decision and "Add all N"; Pacenote writes
  Decision, Date, Area (from the database's options), Context, Source, Status Active, Stated by, Project and Workspace,
  and the optional fields only when they were said. "In register" with a link after the write, also for risks.
- **Replaces an earlier decision:** after an add, a contradiction with an active decision of the project is offered as
  "Replaces <old, date>?"; only the click sets Superseded and the Supersedes / Superseded By links.
- **Add automatically after each call:** one switch each under Tasks, Risks and Decisions, all off by default; the
  0.8.6 tasks switch moved there with its value. Written once per call and text (`<stem>.notion.json`), never for a
  hidden call.
- **Workspace property:** next to the Project property of every database; meeting, task, risk and decision pages get
  the project's workspace. A workspace's value is set on its card in Settings > Projects.
- **Active decisions:** a local snapshot `<project>/pacenote/decisions.md` before a preparation and a call; the brief's
  "Active decisions" section, the series view, and a new quiet tip `decision_conflict` when someone contradicts one.
- **Usage log:** `decision_added`, `decision_superseded`, `auto_added {kind, n}`.
- **Keychain:** all keys are kept in one Keychain item, so after an update macOS asks once, not once per key (the first
  start of 0.8.8 still asks once for each key saved before, to move them).

## 0.8.7.2

After hands-on testing on the Mac:

- **Update HubSpot window:** it grew to 1572 pt and Apply and Undo were below the screen; it now opens at 560 by 520.
- **CRM row in Start call:** Refresh worked only after a brief existed, so the first brief never had the CRM snapshot;
  the snapshot now goes where Prepare will write the brief, before the first Prepare.
- **Follow-up draft follows the call page:** when the PM corrected a decision on the call page, the draft still used the
  transcript's version; the corrected call picture now wins (rules/followup.yaml).
- **Follow-up panel buttons:** "Write again" was cut and "Open in Mail" broke into two lines in the 380 pt panel; the
  "never sends" line is under the buttons now.
- **Home window minimum size:** below about 640 pt the call page was cut on the right; the window keeps at least 640
  by 480. In a narrow Home window Search and Transcribe become icons and the buttons keep one line (Ukrainian above all).
- **Presentation mode in a short window:** the slide card pushed Ask and Help out of the window; the card scrolls now.
- **Demo call:** shows the Speakers block and a short transcript, as a real call does (the pane was empty).
- **Notion database picker:** while the list was still loading it said "No database with this name"; it shows progress
  and fills in without reopening.
- **Help > Welcome tour:** the onboarding can be run again from the Help menu too (it was only in the menu bar panel).

## 0.8.7.1

- **No freeze after an update (Keychain):** after a new build macOS asks "allow access" for each saved key, and the
  app read the keys on the main thread from Home, so the whole app (Home included) hung until the prompt was answered.
  Presence checks now read only the Keychain item's attributes (no prompt), the keys are read once off the main
  thread at start and kept in memory, the Settings key tests run in the background, and Home opens when that is done.
- **Call page to Notion, one sync at a time:** an edit made while a sync was running started a second one on the same
  page, which could write the bullets twice; the running sync now starts the next one when it ends. A page Notion
  cannot find (not shared with the integration) or a refused token is said in words, not as the raw API reply.
- **Update HubSpot:** Apply is off after a successful write (a second click wrote the note and the task twice) and
  comes back after Undo; an Undo that fails says how many changes are still in HubSpot instead of "Undone".
- **Home starts at Home:** Home from the menu, the Dock or Command-0 on a closed window opens Home itself, not the
  call page or series left open last time (screenshots of Home showed a series for the same reason).
- **Call window tabs in one row:** with the Deal tab the side pane had four tabs and the fourth went to a second row;
  the tab row now holds any number of tabs. The tip card's actions wrap in a narrow window ("Hide" was cut in
  Ukrainian at 380 px).
- **Start call footer in Ukrainian:** "Start call" and "Save for later" no longer break or cut; the Rehearse caption
  wraps instead and is shorter ("Лише для презентацій"), "Save for later" is "Відкласти".
- **Settings > Projects in Ukrainian:** the scan result and "folders inside" were English only.

## 0.8.7

- **Windows without tabs (A):** no window ever joins a tab group, whatever "Prefer tabs" says. The call page, a
  series, a transcript and Statistics open inside Home with Back and Command-[; the follow-up email is the call page's
  right panel. Call memory is 640 by 520 with the last call's project chosen and the last three questions.
- **One source for the numbers (B):** Home's week and Statistics count the same calls (hidden calls never count);
  projects are matched by key, so "Orbit" and "orbit" are one; the week runs Monday to Sunday; a Sales calls filter.
- **Home hero (C):** with no call ahead Home shows what is due on you today, else the last call of the past 3 days,
  else one small line; an empty Later is hidden.
- **Series and commitments (D):** "Since last time" shows only changes; open commitments are grouped by owner with a
  "new" tag; a report of done work ("set up", "sent") is no longer a commitment (rules/commitments.yaml).
- **Editable call page (E):** Edit on the call page changes decisions, items on you and on them (text and due date),
  open questions and risks; the change is a new call picture line and an `edit` event in the register, and the call's
  Notion page is updated at once with a status line and Retry. Risks go to the Risks database chosen in Settings.
- **Settings > Integrations (F):** General, Projects, Integrations, AI, About. Integrations has a card each for
  Notion, Calendars and HubSpot. Notion: one Meetings, Tasks and Risks database for all projects, the project as a
  property, Fill from project configs; per-project meeting databases migrate to the most used one with a one-time
  note. Projects get In Notion, Sales with a method and Answer cards. No field is focused when Settings opens; model
  ids are in tooltips. Haiku is the default tip model for new installs.
- **Start call (G):** an empty "What matters" with a hint, Prepare and Start call in the footer, Sales in Options with
  the method and its description, a CRM line with Refresh.
- **Sales mode (H):** an option on top of any call type, with General sales (default), BANT, SPICED or MEDDIC from
  rules/sales.yaml. A Deal tab and a "BANT 2/4" chip in the call window, sales tips (objection, qualify, pain, next
  step, competitor, buying signal), answer cards per project, a sales part of the brief with company web search (only
  the company's name or domain), a Sales section and a scorecard on the call page and in Notion.
- **HubSpot (I):** a service key in the Keychain, Test, the list of scopes with Copy list; a local snapshot of the
  company, deal, contacts and activity next to the brief; Update HubSpot after a call with checkboxes, Apply and Undo
  for 8 seconds. Nothing is written without a click; the transcript is off by default.
- **Small things (J):** the follow-up is written when the panel opens; only the due date is red in On you, the
  project is not repeated, the filter is a "Project" pop-up.
- **What Pacenote can do (L):** a page in Help, the menu bar and on Home for the first 14 days, with Try it and how
  often each feature was used; buttons that depend on a condition stay visible, greyed out with the reason (Rehearse,
  Series, Add to risk register, Update CRM); the demo calls are always in Help; the welcome tour can create the
  folder structure, offers to continue without Claude honestly and shows the three shortcuts, which come back once
  on the first call; How Pacenote works links to the new page.
- **Local usage log (M):** event names and numbers only (rules/usage.yaml), one file a month in the app's folder,
  12 months kept, a switch in Settings > General > Privacy. A server sink can be added later behind the same interface.
- **Finishing (31.10):** call page rows edit in place (double-click or Return, Esc cancels) with Edit, Copy text and a
  menu (Move, Change owner, Set due date, Delete, Save as answer card), "+ Add" per section, agenda state chips, Notion
  sync 2 s after the last change with "Synced to Notion · 5 s ago" or Retry; the follow-up panel on Option-Command-I
  (a sheet in a narrow window); Integrations pages with Back and Command-[; database pickers with search, the project
  property and In Notion values picked from Notion (no ids shown), several relation pages per project; Start call
  in one scroll with a date field, a language pop-up, slide tiles with their first words and the brief as a status
  line; Transcribe languages as chips with More; Series pill in Recent; answer cards as a list, indexed, used first
  by Ask and HELP NOW in Sales mode; HubSpot page with matching, owner, what is read and written, qualification
  fields; welcome tour with a picture of the audio permission, add-ons in plain words and an Install Python button;
  Connect Claude on Home; conditional buttons explain themselves everywhere; the system-audio tap is rebuilt once
  when it hears only silence for 45 s while the Mac is playing sound.
- **Docs:** a review of the guides against the app (tip model, settings paths, hotkeys, Home, after-call notes).

## 0.8.6

- **Call window title bar (A):** the pin is back (Always on top, remembered; Option-Command-T); a taller title bar
  with 24 pt buttons on the traffic lights' line; "Ending…" is translated.
- **Transcribe a recording (B):** a file or a link (Google Drive, YouTube, Vimeo, Dropbox, direct) becomes a
  call-format transcript on this Mac, with the voices told apart after the pass; Speakers card, a player, Save to a
  project, Add to Notion, Markdown and Word. Waits while a call is live. Recent marks File or Link.
- **Settings > Notion (C):** the Keys tab is folded into Notion: connection, meeting pages (per project for projects
  without a config), your tasks, the local copy.
- **Notion tasks in On you (D):** off by default; one list with commitments on Home and in the call window's On me,
  ticks and Remove (Notion trash, Undo) both ways, Mine on any line, items typed in On me, commitments sent to Notion
  by hand or after each call, linked items synced (register ops link and unlink).
- **Notion tasks, after the first look (30.10):** global settings and "Projects in Notion" are separate sections with
  an (i) on every setting; several Notion values per project; a workspace shows once; a period filter (edited in the
  last day, week, 2 weeks, month or all time); a new condition starts on an unused property; Refresh says what is
  missing; people come from the database when the integration cannot list users; On you has Show all.
- **Notion tasks without a person (30.10):** "On me means" is optional (Anyone): a PM who keeps the database alone
  sees every task within the conditions; new tasks get no person.
- **Ollama on demand (30.10):** a job on this Mac starts Ollama by itself and waits for it; downloaded models show
  and can be chosen while Ollama is stopped.
- **Agenda line opens (30.10):** a click on "Agenda N of M" shows every item with its state; a click on an item
  moves it on (not raised, now, done).
- **Fixes (30.10):** a model already downloaded counts as installed while Ollama is stopped (no second 16 GB); one
  green for every status check; a gap and a line under the Settings header.
- **Optional add-ons (E):** Ollama, the local model and the Link downloader in one pattern: Settings, About and an
  optional onboarding step; never part of readiness, never installed during a call.
- **Speakers above the tabs (F):** chips and an open card for an unnamed voice on Transcript, On me and Brief.
- **Recording:** "Can't hear the other side" now says to switch the sound output and back when the call is in a
  browser (it reconnects its audio).

## 0.8.5

- **Start call, the same order for every call:** block 1 (title, date, time, call type, audience, language) and
  block 2 (project and context) never move; the type section is always last, so switching the type changes only it.
- **Presentation block:** attach a PDF, PowerPoint, Keynote file or a text outline (or paste the talk as text, or
  drop the file). The deck is read once (text and a thumbnail per slide) with a progress line; speakers, who
  presents each slide (click a slide or type "5-9 Ann", "1, 14 all", "10-13 me"), the duration from the calendar or
  your own, Q&A at the end and the talk time it leaves. Errors say why and give one action.
- **Your talk, slide by slide:** after Prepare every slide is a card you edit in place (what to say, numbers, Q&A,
  can skip, a one-sentence short version, the time budget). A colleague's slides are one quiet group. A banner
  says whether the talk fits its time. Edits save as you type.
- **Prepare again:** Keep my edits (default) or Rewrite everything; the deck file can be replaced first. One
  previous version is kept (Restore previous version) and Review changes shows what was rewritten or kept.
- **Presentation mode in the tips window:** a slide rail with thumbnails, a countdown per slide with +30 s, one
  line Plan · Elapsed · Behind, one quiet advice that updates in place (skip a "can skip" slide, or say only the
  short version of the longest ones), numbers in bold, the audience's question as one card, Previous and Next.
  The slide follows Keynote or PowerPoint (app only, Automation permission) or your speech: it asks "Move to slide
  N?" (Enter yes, Esc no) before moving. No tips during a colleague's slides, then one "your turn" card. A
  Presentation call always has Presentation mode in the ⋯ menu, with an empty state to attach a deck. Compact
  presentation is a 380 px column.
- **Shortcuts:** Control-Option-S presentation mode; Control-Option-Left and Right and Control-Option-= (+30 s)
  only while presenting, so they never take keys from a window manager. Compact (Control-Option-T) and proactive
  tips (Control-Option-L) keep their keys. All can be changed in Settings.
- **Rehearsal:** three entry points (next to Start call, in Home's Are you ready, in the Presentation block with
  the last result), an intro, a run-through of your own slides with a timer each, 4 questions from Claude playing
  the client with the reason for each, one at a time, and a result. Apply to talk proposes shorter text and better
  answers; you review them in Your talk before they are saved. Nothing is recorded.
- **After the call:** right after End call the tips window shows the decisions, what is on you, the open
  questions, the series and the follow-up. Write draft, then change it in your own words ("drop the pricing
  line", "shorter") or by hand; Copy or Open in Mail, never sent for you. Home's Recent rows show Summary,
  Follow-up and Series on hover and with Tab; the Series pill explains why calls are linked.
- **Learning from your corrections:** every instruction and edit (follow-up, talk, rehearsal changes, brief) is
  logged; a correction you made on two or more different calls is applied to every next preparation or draft by
  itself, a single one stays with its meeting (rules/learning.yaml, the same rule in the skill).
- **Recording problems are a state, not a tip:** after 30 s without any audio, or without the call's audio, a red
  strip, the reason, Mic and Call levels and one action (End and restart, or Check audio). It clears by itself.
- **Fixes:** the tips window offers the voice library's suggested names again (one click, the side kept); a
  preparation still running when the call starts is recognised by the call's title and day, so its progress shows
  and its files join the call when ready; a deck attached during the call gives a basic talk at once.
- **Voices:** a speaker named on the call takes only that person's voice (the library decides when a line is
  clearly someone else's), renaming a speaker to another known person moves the old person's lines back, and
  Settings > Voice library can merge two entries of one person ("Maria H." and "m.holosovska" into "Mariia H.");
  the merged spelling then names the kept person everywhere (rules/voices.yaml).
- **Prepare again for every call:** once the brief is ready, Prepare first becomes Prepare again (asks first, keeps the
  previous brief); a presentation opens Your talk with Keep my edits. Home's Up next card has it too.
- **Ready for a colleague's Mac:** Claude Code is a component like Python (checked in Settings > About > Components,
  installed by one button in onboarding or there; preparing calls needs it whichever way pays), the skill's
  preparation instructions travel inside the app, onboarding and About explain the "Open Anyway" of a beta that
  is not notarized yet, and the DMG's "Read me first" says it all in English and Ukrainian.
- **One preparation, one call:** a preparation finished before a held call of its series ended belongs to that
  call; the next call of the series is not shown as prepared by it. Home's Later badges and actions line up.
- **Your speech, point by point:** each point of the speech is a line that opens to its full text, ready to read
  aloud (the brief keeps it as "> " lines under the point; the skill and the window use the same format). The Brief tab
  opens those points the same way. Preparing a call uses the newest copy of the skill's instructions (an older copy
  was found first, so the full texts were never written).
- **Tips window:** a card picked from Earlier shows Back to latest (or pick the newest card again) to return to the
  automatic order; the speaker name popover opens upward near the bottom of the window. Call settings: the Done
  bar is separated from the form.
- **Transcript:** any line can be deleted again (two clicks, Restore undoes it), as in 0.7; applied after the call.
- **Languages:** choosing Ukrainian or English during a call means that language only, as at the start (English
  and Polish lines no longer slip into a Ukrainian call); a line that comes out in a language outside the call's
  set is recognised again in the main language.
- **Voices:** the voice library learns only from a speaker you named and only from the lines that sound like
  that speaker, so one mixed-up call no longer blurs a person's voice for the next calls.
  How close a voice must be to join a speaker or to merge two speakers now grows with the number of lines behind
  them (one line's voice print is noisy), so two similar colleagues stay apart. With no voice match, the name
  popover offers the people of the meeting series and the calendar event.
- **Ukrainian and names transcribed better again:** a call started from the app now gives Whisper the same short
  prompt the skill always gave (the first names of the people and the title, in the call's language); without
  it Ukrainian and names came out worse.
- **Meeting page:** a quote inside the summary no longer stops the Notion page (the JSON is repaired or asked
  again), and Send last call to Notion in the menu works after the app restarts.
- **Preparation on this Mac (Ollama):** Settings > AI > Preparation can run on a local model (gemma4:26b by
  default): the app gathers the call's material into one pack and the model writes the brief, the cards and the
  facts; free, nothing leaves the Mac (rules/ai.yaml > local).
- **What a preparation costs, measured:** five runs of one real preparation (docs 14.1g): Sonnet through the API
  key $0.77 in 3 minutes, Opus $2.57 in 6, the Claude account the same work from the plan, the local Gemma 4 26B
  free but thin. Sonnet through the key is the recommended default.
- **Plan B when Claude is down:** with "Use it when Claude does not answer" (on by default) the preparation and the
  after-the-call jobs run on the model on this Mac when neither the Claude account nor the API key can run. Tips
  during a call stay on Claude. Settings: "Instant search in your materials" (was Local AI) says what bge-m3 does.
- **Local models everywhere a job can use them:** Settings > AI shows Ollama's state with one action (Get Ollama,
  Start Ollama, Install Gemma 4 26B with progress); the installed models appear in the model lists of Preparation
  and After the call, both of which can now run On this Mac.
- **Local preparation in three passes:** notes of each earlier call, then the brief section by section, then the
  speech with full texts and the cards and facts, to come closer to a Claude brief. The digest and the file check
  that Claude Code was refused are now made by the app around it; a person in the invitation who has left the
  project is named as not expected.
- **Every preparation kept for comparison:** a full preparation starts clean (the previous one's files move to
  prep-runs) and keeps its files with run.json (route, model, time, price, tokens); tools/prep_compare.py lines them up.
- **Transcript call type and a Tips switch:** a Transcript call records and transcribes with no tips; the summary,
  the meeting page and the follow-up come after it as usual. Call settings has Tips on/off before Proactive tips,
  for any call (rules/meeting.yaml > tips; the skill reads `@@SET tips`).
- **Every Claude model turns thinking off its own way:** Sonnet 5.5 needs "between_tools", Haiku 5.5 "disabled",
  Opus 5.5 adaptive thinking at low effort; on such a 400 the request goes once more in the form the model asks for
  and the model keeps it (the follow-up draft failed, and Haiku or Opus as the tip model would have failed every tip).
- **Speakers in the transcript:** the top of the Transcript tab lists every voice of the call, as in 0.7: named or
  not, what an unnamed one said last, Team or Client in one click, and one-click names. An unknown voice is grey
  like Speaker N (it was purple, as if a client); a line given to a person takes that person's colour.
- **Full call notes for the next preparation:** after every call the app writes <stem>.notes.md (topics with quotes,
  every question and its answer, decisions, action items, promises, facts and numbers), checked for lost numbers,
  keys, addresses and questions, with the PM's names and the project's terms to correct garbled words. The next
  preparation reads the newest call in full and the older ones from their notes (rules/notes.yaml).
- **Bluetooth headsets:** with AirPods or another Bluetooth headset as the default input, Pacenote records you
  from the Mac's built-in microphone and leaves the headset to the call app (a second app on a Bluetooth mic, and
  every restart of it, made the headset cut in and out for the call too). A chosen input in the Mic menu still wins.
- **What each stage costs:** every model request (live tips, the meeting page, the after-call drafts, the judge)
  and every preparation adds one line to `state/spend-ledger.jsonl` (stage, route, model, tokens, price; never
  the text), and `<stem>.prep.json` keeps the preparation's price, time and tokens.
- **Skill and app behave the same:** the time line, the advice and "Move to slide N?" are computed once by the
  recorder (rules/presentation.yaml, a shared fixture checked in Python and in the window); slide sync from
  Keynote or PowerPoint is marked app only.

## 0.8.4

- **Engine quality (ub-mode), nothing changes on screen:** the tips engine, live mode, the AI providers, the
  after-call jobs, the built-in embedding engine, the Notion mirror and the keepalive hook are split into small
  tested functions. Every function of the shipped engine is under CRAP 10 (the developer bench tools excepted);
  a replay of a synthetic call pins the tips, and a fake Notion pins the mirror, so the split could not change
  what they do.
- **Fixes:** a request to the built-in embedding engine whose body is not a JSON object gets an error reply
  instead of a dropped connection; one malformed line in the PM's corrections no longer stops the after-call
  summary.

## 0.8.3

- **Cheaper tips on the API key:** the earlier minutes of the call are now read from Claude's prompt cache
  instead of being paid in full on every request (about 8% less per call in an A/B replay of a recorded call).
- **Fix:** after the rename the app could keep pointing at the removed "Live Tips.app" for its tips engine; the
  engine now follows the app at every launch.
- **Engine quality (ub-mode):** the AI routing module is split into small tested pieces (every function under
  CRAP 10, 94% of mutants killed); a missing key or a missing Claude Code now shows up in Settings > AI.

## 0.8.2

- **Settings > AI is the one place for Claude.** Access once for the whole app: your Claude account (Claude
  Code sign-in, the plan pays) and the API key (moved here from Keys). Then each job picks its way and its
  models: preparation (Claude account by default), during the call (API key; the Claude account is there too,
  marked "not recommended", with the reason), after the call (Claude account by default: summary and Notion
  page, follow-up email, call memory, rehearsal, the tip judge).
- **Automatic switch** (on by default): when the chosen way is out (no API credit, the app's monthly limit, the
  plan limit, signed out, Claude Code missing), the job goes the other way; the chosen way is checked again
  before the next job (during a call every 2 minutes) and the job goes back as soon as it answers. Settings > AI
  shows what is out and why, with Check now. Shared with the engine in `state/ai-routes.json`.
- The call form no longer has its own tip model. The after-call summary now uses the "After the call" model
  (it used the tip model).

## 0.8.1

- **Tips window, three tools in the top bar** after On me: microphone (crossed out in red when off), pause (turns
  into a Resume button; the recording dot and the timer turn grey) and a bulb for proactive tips (tinted blue when
  on). Each has its shortcut in the tooltip, an `aria-label` and `aria-pressed`.
- **New shortcut Control-Option-L** for proactive tips, listed in Settings > General > Shortcuts; the choice is
  remembered for the next call.
- **About** no longer shows the old product name.

## 0.8.0 (Pacenote)

Pacenote, "your co-driver on calls": a new brand, a new tips window, Home, one call form, a
four-step onboarding, and new features before, during and after the call. Built in seven phases (F0 to F6):

### F6: after the call

- **Call page:** a click in Recent opens what the call left: decisions, on you and on them, open questions, the
  agenda, the risks; with the follow-up email, the transcript, the series, Notion and Finder. The tips window offers
  the call page and the follow-up email when the call has ended.
- **Follow-up email:** a draft in the client's language to edit, copy or open in Mail. Nothing is sent.
- **Call memory:** Home > Search calls (Command-F), one project at a time: an answer, a quote and Jump to the moment
  in the transcript.
- **Series page:** what changed since last time, open commitments, questions open for several calls, decisions call
  by call.
- **Statistics:** how much you spoke, questions left open, calls without a decision, decisions with a brief and without.
- **Risks:** a quiet Risk card during the call, a Risks section after it, "Add to risk register" (Notion) only after
  you confirm.
- **Rehearsal** of a presentation without recording: steps with timers, 4 client questions answered in writing, a score.
- **Fixed:** Call settings during a call allow one or several languages, as the call form does (in 0.7 only one).
- Shared rules: `rules/followup.yaml`, `rules/risks.yaml`, `rules/rehearsal.yaml` (rules 0.3.0).

### F5: agenda, commitments, brief freshness, call-start offer

- **Agenda as a contract:** the brief's checklist is the agenda; the call picture marks the item being discussed and
  the ones done, a click on the agenda bar sets a state by hand. The Notion page gets an "Agenda" section, and items
  not raised go into "What matters" of the next call of the series.
- **Commitments register:** what you took on and what others promised your side, kept per project in
  `live/commitments.jsonl` (append only), written by the app and the skill alike. Home > On you lists your open items
  from every call (overdue first) with tick, Copy, Open the call and Not a commitment; Up next shows what is still
  open in the series. A later call that says an item is done shows a quiet "Done?" card; only Mark done closes it.
- **Brief freshness instead of overnight preparation:** "Brief is 2 days old · 3 changes since" on Home, Later and
  in the call form, with Refresh: an update of only the sections the changed files touch. Never by itself.
- **Start tips when a call begins:** with Zoom, Teams or a browser call on and a calendar call starting, a quiet
  notification and a Home banner offer to start tips; nothing records by itself (Settings > Calendars).
- Shared rules: `rules/agenda.yaml`, `rules/commitments.yaml`, `rules/freshness.json` (rules 0.2.0); the skill's
  SKILL.md and references follow them.

### F4: forms, brief, onboarding, Settings

- **One call form for three jobs:** Start call, Prepare and Plan a call share one window (project, title, time
  from the calendar, call context with folders and files, one brief line with one action). Audience, call type,
  languages, mic, proactive tips, tip model, recording, Public call and the Cowork request sit under Options.
  The buttons follow the job: Prepare, Start call (or Prepare first, Save for later), Save or Switch for a plan.
  The separate Prepare sheet on Home is gone; Home opens the same form.
- **The brief reads like a document:** prepared and for-the-call times in the header, a line is edited in place
  with a click, checklist lines are real checkboxes saved to the file; Edit the whole text and Show in Finder in
  the menu. Edits are logged as before (the original stays in .brief.orig.md).
- **Onboarding in four steps** (permissions, folder, Claude, done) with a progress bar and Back. Speech
  recognition installs in the background from the first step; the footer shows its progress or what failed.
- **Finish setup on Home:** small cards for what is still missing (the speech engine, your name, calendars, the
  Notion token); each can be hidden.
- **Settings:** keys show Connected, Saved or the error, with Replace, Test and Remove in a menu; AI starts with
  this month's spend and a Balance link; About lists the components with Check again and Install or repair;
  How it works moved to the Help menu; the calendar accounts fold away once calendars are there.
- **Every native screen in English and Ukrainian:** Settings, the setup window, calendars, Notion setup, shortcuts,
  the language picker (language names follow the interface language), alerts and notifications. The prompts to
  Claude stay in English on purpose (see DEVELOPMENT.md, Names).

### F3: Home

- **Home answers "what is next and am I ready":** Today with the day's calls and time on calls, Plan a call and
  Start call on top. Up next is one big card: the call (or the live one with its timer and Show tips), the project,
  people and platform, then **Are you ready?**: the brief (ready and when, preparing, or Prepare), what is still on
  you from the last call of the series, questions left open last time, overlaps with another call (Skip hides it on
  Home only). One verdict: Ready, Mostly with what is left, or Not prepared. Then Start tips for this call and Edit setup.
- **Later:** the rest of today and the next day, one row each: time, call, project and people, one badge and one
  action; Set up, Start now, Show in Calendar and Hide in the row's menu.
- **Right column:** On you (what you took on in the last two weeks, from the call picture; a tick hides it here
  until the commitments register in F5), This week (calls, time on calls, prepared X of Y and a Monday to Friday
  chart, no dollars; Details opens the full statistics), Recent (call, date, "2 decisions · 1 on you · 1 open
  question"; a click opens the Notion page or the transcript, the rest in the context menu).
- **Status line:** Claude, Notion and calendars with a dot, red only when something is wrong; spending appears only
  as a warning near the monthly limit. Dollars are left to Settings > AI (also gone from the statistics).
- Home and the statistics in English and Ukrainian.

### F2: tips window

- **New tips window** (Concept A "Focus"): one card answers "what do I say now" (hero), older cards one line each
  under Earlier, the agenda as a bar on top, On me, the next call when it is 10 minutes away, Ask and Help. Wide
  windows show Transcript, On me and Brief on the right; narrow ones open them as a sheet. Light and dark, English
  and Ukrainian, no emoji, no colored stripes.
- **The call summary is no longer a card in the middle of the call:** it feeds the "N min left" card 5 minutes
  before the calendar end (not raised agenda items and a recap to say aloud) and the summary after the call.
- **Cards:** Said it (moves it to Earlier as Answered), Shorter (asks Claude for one sentence), Pin, Edit, Hide.
  A click on an Earlier line makes it the hero; Esc goes back.
- **Speakers inline:** a "New voice" banner over the transcript, a click on any name opens Name + Client/Team.
  "Forget speaker names" is in the menu, the transcript follows the latest line by itself.
- **Window menu:** Pause, Mic off, Compact mode, Presentation mode, Transcript, Brief, Forget speaker names, Switch to
  next call, Call settings. Call settings is a native window: call type and role, audience, language, microphone,
  proactive tips, the call's name, background opacity, always on top, hiding from screen sharing, interface language.
  Text size with Cmd + and Cmd -.
- **Compact mode** (Control-Option-T): a strip with the timer and the hero's phrase, on top, still hidden from screen
  sharing. Control-Option-M turns the mic off or on. Both can be changed in Settings > General > Shortcuts.
- **Title bar:** the Pacenote symbol and the call's name, End call; no pin.
- **Check for updates** asks GitHub for the latest release and offers the download.
- The old window (`app/Resources/prompter.html`) is removed from the app; the skill's live-transcriber keeps its own.

### F1: foundation

- **Design tokens** (`PacenoteTheme.swift`, the same values as the web `tokens.css`): colors for text, accent,
  status and recording, radii, spacing, type sizes.
- **Three button styles only:** primary (one per window, Return), secondary, tertiary for actions in rows.
  The capsule buttons, the soft blue buttons and link-style main actions are gone; disabled buttons dim.
- **Contrast and size:** no text under 12 pt (the 10 pt captions are 12 pt now), captions in the darker grey
  from the tokens, status colors from the tokens instead of system red, green and orange.
- **Menu bar panel** instead of the system menu: the next call with its readiness, Start tips, Open brief or
  Prepare, two more calls, Open Home and Start a call, this month's spend and the last call; during a call the
  call card with Show tips, Pause and End call (asks first), Help now and this call's cost. Settings in the
  header, Setup, Welcome tour and About under Help and About, the demo windows with Option. Closes on Esc and
  on a click outside.
- **Home ⌘0 and Start a call ⌘N** are also in the app menu.
- **Screenshots:** the panel between calls and during a call.

### F0: rebrand

- **New name: Pacenote**, "Your co-driver on calls" / "Ваш штурман на дзвінках". The bundle identifier,
  the `LiveTips.app` file, folders, settings, the CLI, `.livetips-index/` and the `live-tips` skill keep
  their names, so permissions, calls and folders carry over.
- **Icon and menu bar.** The "Route P" icon (light) drawn at build time; the menu bar shows the Pacenote
  template and, while recording, the elapsed time. No binary assets in the repository.
- **Interface in English and Ukrainian.** A string catalog (`app/Resources/i18n`), the same switch as the
  tips window (Settings > General > Interface language), no restart. In 0.8.0: the menu, onboarding, About,
  window titles, alerts and notifications; the other screens follow with their redesign.
- **macOS names and permission texts** per language (`InfoPlist.strings`, en and uk).
- **First launch:** a splash with the icon, the wordmark and the tagline before the setup steps; the last
  step offers a demo call or Home.
- **About:** icon, wordmark, version with build and macOS, Check for updates (opens the releases page).
- **Notion:** sections and the transcript page say Pacenote; the last block of a meeting page is
  "Notes by Pacenote · transcribed on device" in the page's language. The skill does the same and still
  recognizes the older "Live Tips" sections.
- **Tips window title** is the call's name, without the product prefix.
- **Screenshots:** the shot mode renders every screen in English and Ukrainian (`-uk` files) and the splash.
- **Checks:** CoreChecks verify that both catalogs have the same keys and placeholders, no long dash, no emoji.
