# Smoke checklist: first run and the main scenarios

A living, manual checklist. Run it on a real Mac before every release candidate and after any change to onboarding,
setup, recording or the tips window. Nothing here is automated on purpose: these are the things the tests cannot see
(macOS permissions, a real microphone, a real install, the look of a window). When a bug is found by hand, add a line
here and a row to [regression-inventory.md](regression-inventory.md); when it can be tested, add the test and say which.

Rules: use a Mac that has never run Pacenote (or a fresh macOS user), never your own account and real calls. Example
people are Mike and Emily. Do not paste a log into a ticket without reading it for private data. Never start a
browser or the installed app from an agent for this list; it is for a person. (UI runs by an agent use an isolated build and
a local server only, see [test-plan.md](test-plan.md), section 5.)

## 0. Before you start (every run)

- [ ] Record the build: version, the Sparkle channel, macOS version of the test Mac, chip (Apple silicon or Intel).
- [ ] The test Mac is on the oldest macOS we support (14.4) for the release-gate run; a second run on the newest macOS.
      A Mac older than the Mac that built the release is the case that failed in 0.31.x (audio helper blocked).
- [ ] Fresh state: no `~/Library/Application Support/LiveTips` (the historical name stays), no work folder from an earlier run, microphone and
      screen recording permissions reset (`tccutil reset All <bundle id>` or a new macOS user).
- [ ] Install the release build the way a tester does (the downloaded app into Applications, first launch from Finder,
      not from Terminal).

## 1. Install and first launch (macOS 14.4 and later)

- [ ] The app opens without "damaged" or "unidentified developer" (signed and notarized).
- [ ] No crash dialog at launch; the menu bar icon appears.
- [ ] The Welcome screen shows, in the language of the Mac (English or Ukrainian), with no raw key like `onb.welcome.title`.
- [ ] Quit and reopen on the Welcome screen: it comes back on the same step (an unfinished onboarding resumes).

## 2. Onboarding steps, in order (Welcome, Permissions, Folder, AI, Install, Calls, Tools, Done)

Permissions
- [ ] Microphone: the macOS prompt appears once; after Allow the row turns ready.
- [ ] Screen and system audio recording: Pacenote opens the right pane of System Settings; after allowing, the app asks
      to restart; after the restart onboarding returns to the Permissions step (not to Welcome, not finished).
- [ ] Deny a permission, continue: the next screens still work and the missing permission is named where it matters.

Folder
- [ ] Pick a work folder in the home folder. A sample project appears once (not on every launch).
- [ ] Pick the work folder AFTER the components finished installing (back to this step): the install stays "installed"
      after a relaunch (PB-187), nothing downloads again.

AI
- [ ] Continue without a key works (button says so) and the app stays usable.
- [ ] With only a Claude API key (no Claude Code installed): preparation does not fail with "Claude Code is not
      installed" (0.24.1).

Install (components)
- [ ] One Install brings Python, the recorder core, speech recognition, the Whisper model, the tips engine, search model
      and speaker identification. Progress shows the part, MB of MB, percent.
- [ ] A part that fails does not stop the others; the reason and Retry are on its row; `logs/setup.log` has a line per part.
- [ ] Cut the network in the middle, then reconnect and press Install: it continues with what is missing.
- [ ] Quit the app in the middle of an install, reopen: the Setup window says it was cut short and continues.
- [ ] Settings > Components shows every part as Installed after the install, also after a restart.

Calls, Tools, Done
- [ ] The Calls step explains the recording options; Tools can be skipped; Done offers the practice call.

## 3. Get ready (the first call)

- [ ] Get ready reaches "ready" with no "The audio helper is blocked by macOS" (the minos gate, PB-200). If it shows
      blocked: open `logs/recorder.log`, it says how the helper stopped.
- [ ] Start a practice call with a YouTube video playing: the transcript shows lines from the video within a few
      seconds and the tips window is open; the line count grows.
- [ ] Mic and system sound both work (the two channels in the transcript); the status is not "Recording" with a frozen timer.
- [ ] End call from the tips window: one press opens the confirm strip, End call ends it, Cancel keeps recording.
- [ ] After the call: notes are written (Summary, decisions, tasks) in the project folder; the call page opens.
- [ ] Break the engine on purpose (rename a Python package of the tips engine): the call still records, a notice says the
      engine is off and a Fix button opens Settings > Components (not a silent blind call).

## 4. Main scenarios after onboarding

Home and calls
- [ ] Home lists a calendar meeting (connect a Google calendar); a past meeting without a recording leaves the list 2 hours
      after its end.
- [ ] `pacenote://start?project=<slug>` opens the call form for that project and never starts recording by itself.
- [ ] Search calls finds a word that only the summary has, and a call filed in a project folder.

Projects
- [ ] Settings > Projects: add a project, delete its folder in Finder, then remove the project: no crash, the page says the
      folder is missing.

Tips window
- [ ] Narrow window: header and speaker bar are not cut off; the side panel (Transcript, On me, Brief) has content and the
      question field at the bottom stays.
- [ ] Open the speakers panel, collapse the first-call hint; next call the same state is remembered.

Delete and privacy
- [ ] Delete call: the sheet lists the places with a copy; nothing is deleted before Confirm; Notion and HubSpot need a tick.
- [ ] Audio stays on the Mac and only text goes to the AI (PRIVACY.md); spot-check with a network monitor during a call.

Update
- [ ] An older build offers the new release; Install and restart works with one click.

## 5. After the run

- [ ] Write the result in the table below (date, build, macOS, who, passed or the list of failures with ticket ids).
- [ ] Every failure becomes a backlog task and a row in the regression inventory (symptom, cause, what catches it).

| Date | Build | macOS and chip | Who | Result |
|---|---|---|---|---|
| (add a row per run) | | | | |
