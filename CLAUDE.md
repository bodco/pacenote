# Pacenote: working rules for Claude (and any coding agent)

Pacenote is Bohdan's own product: a call co-driver. A short brief before a call, quiet tips during it, notes after it.
Audio stays on the computer; only text goes to the AI. Beta. The owner is Bohdan (PM); Claude is the co-maintainer.

Keep this file current: when the layout, the commands, the process or a rule changes, update this file in the same
change. Check it at every release. `AGENTS.md` only points here, so there is one copy of the rules.

## Hard rules
1. **Nothing leaves without the owner's word.** No commit to `main`, no push, no release, no site publish, no server
   deploy unless Bohdan says so in the current message. When the `pacenote-ship` skill is available, run it for any
   commit, push or release: it asks about scope, checks, screenshots and sub-agents first.
2. **Nothing is deleted without his explicit OK** (files, branches, records, Notion pages).
3. **Secrets by variable name only.** Values come from the owner's secrets file at run time. Never print a key, token
   or password, never put one in a commit, a log, a QA artifact or a reply.
4. **No em dash (U+2014) anywhere**: code, docs, commits, UI texts, replies. Use a hyphen, a comma or a new sentence.
5. **Example names are American only** (Mike, Emily). Never use Ukrainian first names in docs, code, fixtures or
   mockups: they can match real colleagues.
6. **Language.** Chat with Bohdan, internal notes, audits and handoffs: Ukrainian. Repo, site, README, CHANGELOG,
   commits, release texts: English, with a mirrored Ukrainian version (`README.uk.md`, `docs/uk/`) that says the same.
7. Before a commit, check that the staged files hold no secrets, QA artifacts, call transcripts or private files.

## Where things are
- This repo (`bodco/pacenote`, historical names `live-tips`, `LiveTips.app` stay on purpose, see `DEVELOPMENT.md`,
  section Names):
  - `app/`: the macOS client (SwiftUI, menu bar). Builds and GUI checks only on a Mac.
  - `recorder/`: the Python core (audio, transcription, diarization, tips engine). New logic goes here or to the
    server, not into Swift or the Windows shell.
  - `win/` (from W2): the Windows client (Tauri 2 shell over the same Python core). The W2 spike code stays in the branches `win/w2-spike` and `win/w3`, never in main
    (a local `win/spike/.venv` is only a developer's Python for debug builds, ignored by git).
    `win/app/` is the shell (React + Vite + TS, Rust in `src-tauri/`), `win/lines/{prod,dev}.json` hold only the
    Windows values of each line; name and server URLs come from `app/variants/`. In `win/app`: `npm test`,
    `cargo test` in `src-tauri` (after `npm run line:dev`), `npm run build:prod` / `npm run build:dev` (NSIS, per user).
    `win/component/` pins the speech engine the shell installs on first start (`python.json`: python-build-standalone
    with SHA-256; `core.lock`: packages with hashes, from `core.in`); update both only with
    `node win/app/scripts/lock-core.mjs` (`python <version> <tag>` for Python), never by hand.
    `win/component/voices.json` pins the voice model for speaker names (downloaded into `<data>\models` by `setup.rs`).
    `win/component/ytdlp.json` pins the optional Link downloader (yt-dlp.exe for Transcribe a recording from a link, installed into
    `<data>\linkdl`; a newer one only with `node win/app/scripts/lock-core.mjs ytdlp <version>`, check it at every release).
    `win/component/localai.json` pins the Local AI model (bge-m3 int8, installed from Settings > Local AI into
    `<data>\models\bge-m3-int8`); `embed.rs` starts the core's `embed_server` on 127.0.0.1:11435 when a call needs it.
    `win/audiocap/` is the Windows `audiocap.exe` (Rust, WASAPI; `cargo test` there, `-- --ignored` for the real
    devices); `stage-core.mjs` builds it into the installer, the shell copies it to `<data>\bin` with the recorder.
    `win/media/` is `pnmedia.exe` (Rust: call recording with Windows Graphics Capture, WASAPI and Media Foundation,
    the window list and previews, PowerPoint follow and slide pictures through COM; `cargo test`, `-- --ignored` for
    the real screen and encoders), staged and copied the same way. Build both with `CARGO_TARGET_DIR` set when C: is full.
    In `win/app/src-tauri/src`: `call.rs` starts and stops the recorder (`control/start.json`), `keeper.rs` starts a tips engine that
    died in a call again once (then a notice with Try again), `tips.rs` runs the
    tips window (the Mac page, staged into `public/tips` by `stage-core.mjs`, never edited there), the tips engine
    and the notes, `secret.rs` keeps the Claude key in Credential Manager, `ai.rs` the OpenAI and Gemini keys (`/openai_api`, `/gemini_api`) and Settings > AI through the core's `livetips_m0.ai_setup` (routes per job, the switch, health, model lists; its plan `state/ai-plan.json` reaches every AI child through `tips::ai_env`, the card is `src/aiview.tsx`; F8 spending alerts and limits come from the same module), `agent.rs` installs the call agent's component (claude-agent-sdk from `win/component/agent.lock`, pinned on top of core.lock by `node win/app/scripts/lock-core.mjs agent`; the rows of both live in W15's Spending and Call agent cards, `src/spendagent.tsx`), `session.rs` is the only place that spends the Pacenote session's refresh token (op `refresh` of `livetips_m0.pn_account`, one at a time; every step that needs the server runs through `session::run`, gets no refresh token and asks for an access token on its pipes with `livetips_m0.shell_access`), `account.rs` keeps the Pacenote account's session there
    (`<credentialTarget>/pacenote_session`) and runs the core's `livetips_m0.pn_account` (sign-in, signed entitlements,
    checked with `ed25519_pure.py`; Continue with Google is `account::google` over the core's `livetips_m0.gcal idtoken`, only `openid email profile`, then op google, G1; compare plans is `src/plans.tsx` over ops plans, choose_plan, start_team, and the per-feature gates `src/gate.ts` with `GateHost`, G3); its op `console_handoff` opens the web console in the window `console` (`pn_console_open`), `speakers.rs` pushes `<stem>.speakers.json` to the tips page, `server.rs` runs one step of a core module against the
    Pacenote server with the saved session (`livetips_m0.server_step`; the Team tab `src/team.tsx` over
    `livetips_m0.team_calls`, its people, Day, Week and Month `src/teamview.tsx` with `src/teamdays.ts`, comments and Who can open it
    `src/callshare.tsx` with `src/sharing.ts` over `livetips_m0.call_share`, only where GET /v1/me has `call_sharing`; a lead's tasks and comments on a member's call (PB-451, `src/leaditems.tsx` over `livetips_m0.lead_items`, steps of `team_calls`; they show on the server's own `enabled` and `can_add`, never on `call_sharing`, and the member's "From your lead" is `LeadMember` on the call page) and a colleague's call in blocks (`src/teamblocks.tsx` over `livetips_m0.team_call_notes`, sent with the `call` step as `page`); Settings > Team (PB-455, C13: the lead-view level, the default and the team types; PB-451: the owner's `lead_items` switch) `src/teamsettings.tsx` over `livetips_m0.team_settings`; the team and phone calendars `src/teamcal.tsx` over `livetips_m0.calendar_share`, their 5-minute sync
    `start_calendar_worker` (the phone's set reads 7 days, `gcal events` `ahead_h`); Prepare my call from the phone (PB-453, H21, H22)
    `phoneprep.rs` over `livetips_m0.phone_prep` (poll, claim, report outside a call with Show my calls on the phone on,
    the preparation through `run_prep` under the Prepping slot; the "A preparation from the phone exists" line `src/phoneprep.tsx`,
    `pn_phone_prep_notices`, `pn_phone_prep_open`); an organization project's link, shared card and registers `src/orgs.tsx` over
    `livetips_m0.org_projects`; its move, Copy from this PC, the card's line since the last prep and the shared context
    (`livetips_m0.org_context`) in `src/orgctx.tsx`; the Company playbook's copy `livetips_m0.company_sync`, run hourly
    by `company.rs`, which also gives the call its `company_playbook` block), `sx3.rs` where a project is kept and its graph on the server (`livetips_m0.sx3_drive`, one SX3
    worker op per run; the dedup key in `<credentialTarget>/sx3_dedup_key`; `src/storage.tsx`; the sync exclusions and the M3 copy's lists `livetips_m0.sx3_local` in `src/storagefiles.tsx`; the M3 folder watcher `m3watch.rs`; M2's temporary workspace `livetips_m0.workspace_m2` (`m2.rs`: where a call records, register, the 5-minute passes) and the own calls whose files left this PC `livetips_m0.m2_calls` (rebuild, open; `pn_m2_open`); the first-run choice, the account default and the server's mode per project `livetips_m0.storage_prefs` in `src/storageprefs.tsx`; a colleague's call files from the server `livetips_m0.remote_open` in `src/team.tsx`, played by `slice7::pn_play_opened`), `evidence.rs` runs project memory (the core's
    `livetips_m0.evidence.app`: its passes, call-active.json, the live and notes blocks, hidden calls, revoked documents, the
    forget of deleted calls, the wizard's preview and choices with the rules in `evidence/lists.py`; Settings in `src/memory.tsx`,
    the wizard row `src/evidencewiz.tsx`) and the project index behind Ask (`livetips_m0.project_index`), Local AI rows come
    from `livetips_m0.local_ai`; without a Claude key the AI goes through Claude Code (route `code`, `tips::ai_route`), `hotkeys.rs` holds the call's
    global shortcuts (Ctrl+Alt+H, P, M by default, changeable in Settings and kept in `<data>\state\shortcuts.json`,
    registered only while a call runs), `strip.rs` the floating call strip (its page is `strip.html` + `src/strip.ts`),
    `prep.rs` adopts the chosen preparation into the call (`livetips_m0.prepcall adopt`) and checks its base and
    brief; the window's Prepare is `src/prepare.tsx` with its state in `src/prep.ts`. From W13 every Prepare is the Meeting Sheet:
    `sheet.rs` runs the core's `livetips_m0.sheetcall` (prepare, draft, find, view, edit, version, sameday, site, presets,
    adopt), `livetips_m0.projects` (`projects.json`, the wizard, PB-208) and `livetips_m0.freshness` (age, brief edits);
    `livetips_m0.call_lock` holds one call per meeting (D2) and `livetips_m0.prepfail` names a failed preparation (PB-192);
    in `win/app/src` `sheet.ts` holds the sheet's shapes and helpers, `sheetview.tsx` the sheet, readiness, brief and
    versions, `projects.tsx` the picker, wizard and Settings list, `liveprep.tsx` Prepare now / again in the call, and
    the words are in `src/i18n/sheet.en.json` and `sheet.uk.json`. `meeting.rs` lists who holds the
    microphone (`audiocap.exe sessions`) into `state/mic-holders.json` for the meeting-end rule (D10, the rule itself
    is `recorder/src/meeting_end.py`, run by the recorder) and offers to start tips when a meeting app takes the
    microphone or a Google Calendar call begins while it is held (D9, `calendar_offer`). `calls.rs` lists the calls and reads notes by id, `history.rs` runs the
    call page, search and follow-up one-shots of the core (`livetips_m0.call_history`, `followup`); in `win/app/src`
    `callpage.tsx` is the call page (PB-400: Back, the head with Follow-up and the three dots, Summary, Tasks, Transcript,
    the side column; the notes shown without their Decisions and Risks, `call_history page` > `notes_shown`),
    `meetingpage.tsx` the call's page before it (Preparation, Tasks, Earlier calls; Home's call forms keep only `PrepareEntry`, their calendar event lives in `prepdraft.ts`), `search.tsx` This week and the search, `history.ts` their data shapes. `gcal.rs` keeps the Google
    Calendar accounts (refresh tokens in Credential Manager, `<data>/google/accounts.json` without secrets) and runs
    the core's `livetips_m0.gcal` (sign-in, events, Up next places); the page parts are `src/UpNext.tsx` (Home) and
    `src/GoogleCalendar.tsx` (Settings). `mscal.rs` keeps the Outlook calendar's Microsoft accounts (PB-456, rules/microsoft.yaml:
    refresh tokens in `<credentialTarget>/microsoft/<email>`, `<data>/microsoft/accounts.json`, the public client id baked in from
    `PACENOTE_MS_CLIENT_ID`, without it nothing about Outlook shows) and runs the core's `livetips_m0.mscal` (sign-in); its events
    come through the `microsoft` part of `gcal events`; the page part is `src/Outlook.tsx`. `notion.rs` keeps Notion (the OAuth pair in `<credentialTarget>/notion_oauth`, a
    pasted key in `/notion_token`, choices in `<data>/state/notion.json`), runs the core's `livetips_m0.notion_link`
    (Connect with Notion through the server, token check and refresh) and after the notes `livetips_m0.wrapup_notion`
    with `<data>\bin\lt` and NOTION_TOKEN in that child only; the page part is `src/Notion.tsx`. `notionmirror.rs` runs the Notion local copy (`livetips_m0.notion_mirror` over the staged
    `notion-mirror/mirror.py`, config and state in `<data>\notion-mirror`, the copy in `<work>\_notion`); the page part is `src/NotionMirror.tsx`. `hubspot.rs` keeps the HubSpot Service key (`<credentialTarget>/hubspot`) and runs the core's `livetips_m0.hubspot` (test, search, link, view, plan, apply, undo; the snapshot in `sheetcall.prepare` with PN_HUBSPOT); the page parts are `src/HubSpot.tsx` (Settings card, the call page's Update HubSpot). `tasksrc.rs` runs the PM's Notion and HubSpot tasks of On you (parity E4: the core's `livetips_m0.task_sources`, the Mac's `notionTasks` and `crm.tasks` settings, caches `state/notion-tasks.json` and `state/hubspot-tasks.json`); the page parts are `src/tasksources.tsx` with the helpers in `src/taskrows.ts`; E4 part 2 adds the core's `livetips_m0.task_flow` (Add to Tracker and HubSpot tasks, the automatic add after a call `tasksrc::after_call`, the call window's On me `tasksrc::call_tick` with `ext-tick` and `onme-remove`, the Tracker rows), the Tracker screen `src/tracker.tsx` with `src/trackerrows.ts`, and the Settings pickers and the after-call toast `src/taskflow.tsx`. `gmeet.rs` reads the Google Meet record after a call with a Meet link (the core's `livetips_m0.gmeet`: `<stem>.meet.md`, the voices named_by meet; 1.5 to 20 minutes after the end, the Meet scope by a second consent, `pn_google_allow_meet`, the call's event and its `meetCode` remembered in `state/meet-events.json` for the call page's `pn_meet_read`; which conference it was follows the Mac's MeetPick, and an unclear one is a question answered by `pn_meet_pick`); the page parts are `src/GoogleMeet.tsx`. `drive.rs` copies a call's recording to
    Google Drive through the core's `livetips_m0.gdrive` (the D7 accounts with drive.file added by a second consent,
    `gcal::signin` with `extra`; folder ids in `<data>/drive-folders.json`); the page part is `src/Drive.tsx`. `sheetexport.rs` exports a Meeting Sheet
    (`livetips_m0.sheet_export`; the PDF is printed by the system's Edge headless; a Google Doc through `livetips_m0.gdocs`),
    the page part is `src/sheetexport.tsx`. Google links of a preparation are read by `livetips_m0.gdocs` (`read_links`) from
    `sheetcall.prepare`, with the accounts that allowed them in `PN_GOOGLE` (`gcal::links_env`); `src/GoogleLinks.tsx` allows it. The Google Desktop OAuth client is baked in at build time from
    `PACENOTE_GOOGLE_CLIENT_ID` and `PACENOTE_GOOGLE_CLIENT_SECRET` (secrets file, read by `build-line.mjs`); without
    them the build has no Google sign-in. Slice 7 (W14): `rec.rs` runs a
    recording (pnmedia, the consent, the `pnrec` player scheme), `modes.rs` the deck, talk, rehearsal, Sales and answer
    cards one-shots of the core (`livetips_m0.deck`, `talk`, `rehearse`, `sales`, `answer_cards`, `recording`),
    `slice7.rs` their commands and the call hooks; in `win/app/src` `modesview.tsx` and `modes.ts` their screens, with
    the words in `i18n/modes.{en,uk}.json`. `npm run build:<line>` signs updates only
    for a line with `updaterPubkey`, the private key by the name in `signingKeyVar`; `scripts/feed.mjs` writes the feed,
    `scripts/publish-win.mjs <line> [--go]` puts the installer and the feed next to the line's Mac download (release only).
    In `win/app/src`: `notes.tsx` is the notes view (Copy, Save as Markdown); `i18n/` holds the window's own en/uk
    strings, and a string the Mac has comes from `app/Resources/i18n` by the keys in `i18n/shared.json` (picked by
    `vite.config.ts` at build time).
    W15: `winact.rs` sends the tips window's actions to the core's `livetips_m0.window_actions` (ratings, card edits,
    agenda, On you, EditLog `edits.jsonl`), `notices.rs` is the notice and question center (`notices.tsx` draws it),
    `settings.rs` reads and writes `<data>\settings.json` through `livetips_m0.app_settings` (schema
    `rules/settings.schema.json`, the AppConfig names) and the Run key for start at sign-in, `diag.rs` runs
    `livetips_m0.diagnostics` (check, redacted text, support bundle), `links.rs` registers and parses `pacenote://` links (the CallLink and StartLink contract), `aijobs.rs` builds the AI one-shots outside a call
    (Ask about Pacenote `docs_ask`, follow-up with revise and its lessons `livetips_m0.followup_learn`) on the key or Claude Code; the call page's Export and Delete
    run `livetips_m0.doc_export` and `livetips_m0.call_files` (`w15callpage.tsx`; its Notion step `livetips_m0.call_delete_notion`, the page remembered by `notion.rs` after the write; its HubSpot step `livetips_m0.call_delete_hubspot` through `hubspot::delete_step`), Change project `livetips_m0.call_move` (`callmove.tsx`, `pn_call_move`), the call's server copy `livetips_m0.call_sync` (`sync.rs`, `callsync.tsx`, `pn_call_sync`, `pn_project_sync`; the project's `serverSync` in projects.json), changes made on the phone `livetips_m0.call_pull` with `phone_notes` (`pull.rs`, `pn_pull`, `src/pulled.ts`, event `pn://calls-pulled`), Settings cards are `w15settings.tsx`
    and `w15help.tsx`; Insights is `stats.tsx` over `livetips_m0.call_stats` (`pn_stats`), the meeting launcher
    `livetips_m0.meeting_launch` (`pn_open_meeting`), `callkind.rs` the call type kept per series (`state/call-kinds.json`) and the Start call setup of a regular meeting (`state/call-setups.json`), `calllang.rs` the call languages last picked per project (`state/call-langs.json`, `pn_call_langs`; the list and rules `src/calllang.ts`, the picker `calllangview.tsx`), Continue call `livetips_m0.resumable_call` (`continue.tsx`, `pn_continue_offer`), Transcribe a recording `livetips_m0.transcribe_file` (`transcribe.rs`, `transcribe.tsx`; a link through `recorder/src/fetchlink.py` with the pinned downloader, `linkdl.tsx`), the PM dictionary `livetips_m0.pm_dictionary` (`pn_dictionary`, `dictionary.tsx`), the call page's Decisions and Risks edit `livetips_m0.call_page_edit` (`calllists.tsx`), Home's On you over the commitments register `livetips_m0.register_view` (`onyou.tsx`, `pn_register`); call series by hand `livetips_m0.call_series` (`series.tsx`, `pn_series`); the call analysis `livetips_m0.call_analysis_run` (`callanalysis.tsx`, `pn_call_analysis`, `analysis.rs`: the run after every call, Sales, delete; the lead's view `livetips_m0.call_analysis_team` through `team_calls`, `src/teamanalysis.tsx`); `power.rs` and `src/pagetimer.ts` are battery mode (the window's page timers; PB-354: `power.rs` also writes the load mode's signals `state/power.json` and keeps the choice Automatic / Full / Light in `asr_model.json` > `load_mode` through `pn_power` `load`, the card `LoadModeCard` in `w15settings.tsx`); `perf.rs` writes `logs/perf.jsonl` during a call; two-factor setup is `twofactor.tsx` over `pn_account`'s `two_factor_*` ops, and `hello.rs` the Windows Hello lock of the saved session (`pn_account_lock`); `signin.rs` is the sign-in gate (PB-445, the Mac's WindowGate): signed out `timed_commands` refuses every command but `OPEN_SIGNED_OUT`, `signin_watch` in `lib.rs` tells the page (`pn://signin-gate`) and closes every other window (`signin::CLOSE_SIGNED_OUT`), a first run installs the engine on the sign-in screen (`pn_setup` is open), and the page is only `src/signinscreen.tsx` until `src/signingate.ts` says open (a new command is closed signed out until it is named there with a reason); What's new is `livetips_m0.whats_new` over `rules/whatsnew-windows.yaml` (`pn_whats_new`, `src/whatsnew.tsx`; at a release its items get the release's version); `browser.rs` is the Pacenote browser (E5: a private WebView2 window, ExecuteScript through `webview2-com`, the plan `livetips_m0.sheet.browser`, the capture `sheetcall capture`; `src/browser.tsx` in Prepare); `datafolder.rs` is the data folder and moving it (H10: `line::data_dir` follows `location.json` in `%APPDATA%\<dataFolder>`, the move runs at start; `src/datafolder.tsx`); `analytics.rs` runs the core's `livetips_m0.analytics` (Help improve Pacenote, `pn_analytics`, the hourly send; the organization's signed policy from `pn_account` rights as `--policy`, `remember_policy`, and the daily `snapshot`, forced by `snapshot_soon` after an AI change or an install; tip_shown by `analytics tips` from the call loop; the local usage log `usage/YYYY-MM.jsonl` and its `weekly` schema-1 batch, the Worker from `line.telemetry`, G7). The end of a call: a saved call with a tail ends for the window at once and its after-call work waits for the recorder (the call loop in `lib.rs`), `livetips_m0.call_tail` closes a dead call's status and says at start whether a quit left a tail (`transcriber.py --finish-tails`); standby is `control/go` (`call::request_go`); owed notes (a run that stopped between the transcript and the notes) are the core's `livetips_m0.notes_owed` (marks in `<data>\state\notes-owed\`, shared with the Mac), run by `notesowed.rs`: marked by the call loop, cleared by `write_notes_as`, written at start by `write_left_notes`, the page's Make meeting notes `pn_notes_make` and `pn_notes_owed` (`MakeNotes` in `w15callpage.tsx`); `src/launch.tsx` opens an Up next meeting in its place (`pn_open_meeting`). The call page's speakers: `livetips_m0.call_speakers` (view, plan) and `recorder/src/fromfile.py edit` through `pn_call_speakers` (`speakers.rs`, `src/speakers.tsx`). `stall.rs` is the stall watch (a probe a second to the main thread, `logs/app.log` lines for `tools/stall_report.py`), the commands timed at the shell's `invoke_handler` (Tauri 2's invoke is read-only: never wrap it in the page), with the page's screen and long tasks from `src/stallwatch.ts` (`pn_ui_mark`; `tests/main.test.tsx` renders `main.tsx` with a read-only invoke). `judge.rs` is the quality judge's queue after a call (`livetips_m0.quality_judge`, QualityJudge rules, `shareQuality` in settings.json, `logs/judge.log`). `apps.rs` is Ask your computer (PB-454, the Mac's AppsLinkSupervisor and AppsKeyVault): one `livetips_m0.apps_link serve` while signed in, awake (`PowerRegisterSuspendResumeNotification`) and switched on, its needs answered over stdin only, the executor's keys and each request key in `<credentialTarget>/apps/<account hash>/...`, tokens made and revoked after Windows Hello (`pn_apps`); the rules are the core's `livetips_m0.apps_shell` and the card is `src/apps.tsx` (Settings > Account > Apps, words in `i18n/apps.{en,uk}.json`).
    The window's frame (PB-449, the Mac's Daybook): one layout for every look, a style changes only colours, type and
    corners (`tokens.css`, `data-style`). `src/daybook.tsx` holds the side menu (the Mac's names and order), the
    shared parts (menu, card, chip, time line item, the main and side columns, `StepList` and `StepChips` of the first
    start and the New project window, PB-452) and `menuMove` (DayMenuPlan);
    `src/daybook.css` its layout; `src/callsscreen.tsx` the Calls screen; `src/palette.ts` the project palette.
    Home is the Day screen (PB-403, the Mac's DayBoard): `src/dayhome.tsx` (the next call, This week's time line, the
    same-time question) over the core's `livetips_m0.day_plan day` (`day_op`: strip, lanes, standing, opening; `join`
    keeps the choice in the Mac's `<data>/day-choices.json`) through `pn_day_plan`, the events from `pn_upnext` with
    `aheadH` to the end of the week; the call form, Plan a call and Transcribe a recording are Home's forms
    (`HomeForm` in `screens.tsx`, opened by Start a call now or New), On you is on Tasks (`tracker.tsx`).
    PB-402: the call form and Plan a call are one (`HomeFormCard`: the call's fields, `PrepareEntry` to the call's page, a failed start
    from `Ctx.startProblem` at the bottom); the preparation itself is `PrepareForm` in `src/prepare.tsx` on `meetingpage.tsx` (Quick,
    Expert, Prepare in the head and again at the end); what is typed lives in `src/prepdraft.ts` (Quick/Expert, the opened calendar
    event), so Expert, Back from the call's page and a call that did not start keep it; a Prepare on every
    ahead row of `DayLine` is `TimeItem`'s `action`.
    The day rules of DayPlan, DayDue, ProjectKey and ProjectColours are the core's `livetips_m0.day_plan` (vectors of
    DayPlanChecks); a project's colour is picked in `src/projectcolour.tsx` through `pn_project_colours`
    (`day_plan colours`, the Mac's `<data>/project-colours.json`). The line's `defaultStyle` (from `app/variants`,
    `line::Line.default_style`) reaches the core as `PN_DEFAULT_STYLE`; `app_settings.resolved_style` is the Mac's
    resolvedStyle, so the Dev line opens in Daybook once, and `tips::look_in` gives the tips window the same look.
    Settings (PB-404, the Mac's menu of groups): `src/settingspanes.ts` is the one table (groups, pages, `ENTRIES` = the list of
    settings with their page and selector, `parseTarget` for a link such as `openSettings("ai.spend")` or the event
    `pn://goto` with `settings:<page or setting>`); `settingsshell.tsx` draws the menu, the page and the mark;
    `settingssearch.tsx` is the search field; a new card needs an entry in `ENTRIES` and a page in `Settings` (`screens.tsx`),
    and `tests/settingspanes.test.ts` keeps the schema's keys and defaults. `aiview.tsx` keeps the AI page (Advanced).
    User docs for Windows: `docs/en/windows.md`, `docs/uk/windows.md`.
  - `rules/`: shared behavior of the app and the Cowork skill. `rules/generated/` is generated: never edit by hand.
  - `docs/en`, `docs/uk`: user docs, always changed together. `CHANGELOG.md`: user-facing changes.
  - `skill/`: the Cowork skill `live-tips`. `tools/`: build, appcast, screenshot and test tools.
- Server: separate repo `bodco/pacenote-server`. Website: built output in `bodco/pacenote.bodco.pm`; its page sources
  live in the Control Tower site project (`npm run build:pacenote`), never edit the built site.
- The white-label line for Bohdan's employer lives in separate private repos. Never touch it, never push to it, unless
  Bohdan says "promote to Volya" in the current message.
- Plans and handoffs (not in git, on the owner's Google Drive): `work/Bodco/Pacenote/research/`. Start with the latest
  `handoff-pacenote-*.md` and `plan-pacenote-crossplatform.md`. The claude.ai project "Pacenote" holds copies.

## Branches
- Never commit straight to `main`. Work in a feature branch (`feature/...`, `fix/...`, `docs/...`, `win/...`).
- The Windows spike works in its own branch with code in `win/spike/`; spike code never goes to `main`.
- `team/*` branches belong to the agent team (dispatcher, gate, merge scripts). Do not rewrite or delete them.

## How a change is made
1. Read the current code and docs first (`CHANGELOG.md`, `DEVELOPMENT.md`, `docs/en/roadmap.md`, the latest handoff), then make
   the smallest change that does the job.
2. A bug fix comes with a test that fails before the fix and passes after it.
3. Run exactly the checks Bohdan chose. Typical: Mac: `swift build` and `swift run CoreChecks`; core and tools:
   `pytest tools/tests` and the recorder tests; Windows: the core tests and the `win/` build. Say plainly what was not
   checked ("not verified"), for example Swift changes while the Mac is off.
4. `CHANGELOG.md`: one entry per user-visible change (Unreleased section).
5. Docs EN and UK in the same change.
6. If the site structure changes, update its sources in the Control Tower site project and rebuild; publishing only on
   Bohdan's word.

## Platforms
- Development happens on Windows (native clone on `C:`, Claude Code); WSL2 only for scripts and the SSH build on the
  Mac. Mac builds, GUI QA, signing, notarization, Sparkle and releases run on the Mac when it is on.
- Every new Mac feature goes to the parity checklist `docs/parity.md` (from W3).
- The app must adapt to the hardware (first-run benchmark, model choice: MLX, CUDA, OpenVINO or CPU int8).
- The Python core runs on Windows too. File locks and process checks go through `spikes/m0/livetips_m0/filelock.py`
  (`lock`, `try_lock`, `locked`, `pid_alive`); no top-level `fcntl`, `resource`, `termios` or `pwd`; never `os.kill(pid, 0)`
  (on Windows it terminates the process); `os.killpg` only behind `hasattr`; tests signal themselves with
  `signal.raise_signal`. `tests/test_windows_portability.py` guards this.
  A rewrite of a call's service file (`.work/`) goes through `call_layout.replace_service`: the M3 copy is read-only
  and Windows never replaces a read-only file; a visible file of the copy (the notes) is never made writable.
- The speech backend comes from `transcriber.new_whisper(cfg)`: MLX on the Mac, faster-whisper on Windows
  (`recorder/src/whisper_fw.py`, rules `windows` in `rules/asr.yaml`). Never build `Whisper(cfg)` directly. On Windows
  the shell copies the recorder into the line's folder (`%APPDATA%\<folder>`) like the Mac app does, so `ROOT` is that
  folder there too.

## Reply format
Short: what was done or found, then the changed files or the diff, then risks and questions for Bohdan. If a request
is ambiguous, touches many files or public things (release, site), ask first.
