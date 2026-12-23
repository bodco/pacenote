# PB-29 (B11): PWA for the phone: calendar, Meeting Sheet, notes, tasks and "Prepare my call"

Status: spec only (task text: "SPEC ONLY, NO PRODUCT CODE", no code before the owner's OK). Nothing in this document changes the app, the server, PRIVACY or
TERMS until the owner approves it. The decision list is in section 11. Proposed PRIVACY wording (section 5.4) is text
inside this spec; `PRIVACY.md` and `PRIVACY.uk.md` are not edited in this step.

Sources read for this spec, all on this branch (main `8f4b688`), and how far: `PRIVACY.md` (in full);
`docs/en/roadmap.md` and `docs/uk/roadmap.md` (the "On your phone" line only); `docs/team/README.md` (the open question on
B11 only); `research/pacenote-server-sot-spec-2026-11-25.md` (PB-122: lines 1 to 300 in full, the decision list near
lines 975 to 1030, grep hits elsewhere; its section 12 and the rest of the decision list were not read); `TeamCalendar.swift`
and `TeamCalendarSync.swift` (header and field lists); `CallSyncService.swift` (`start`, `sweep`, `pull`, `sync`, `run`,
`push` as far as the sheet part, and every caller of `sync(`); `PacenoteServer.swift` (the endpoint paths and the console
handoff names only); `PrepRunner.swift` (`start`, its first 50 lines, and the function list); `AutoStart.swift` (a grep for
notifications only); `CHANGELOG.md` (console entries by grep). Fix round 1 also read `docs/en/live-tips.md` lines
2945 to 2955 (Verbatim), 3097 to 3101 (researched pages) and the Don't sync hits (2466, 3741, 4156), `PRIVACY.uk.md:24`,
and PB-122 lines 690 to 715, its decision 19 (near line 1025) and its ADR 13 grep hits (43, 420, 514, 518). The CoreChecks tests were not read, so no statement below
says what an existing test covers.

## 0. Not verified in this step

- **The server code is not readable from this worktree** (the server lives in its own repository). Everything said below
  about the server is taken from the app's side of the API (`PacenoteServer.swift`, `CallSyncService.swift`), PRIVACY and
  the PB-122 spec. Before phase 1, the server author confirms: how sessions work (bearer token or cookie, lifetime,
  refresh), whether the API host can serve static files and a service worker with the headers in section 4.2, how
  `/v1/devices` records activity, the background job runner (needed for reminders), and the Postgres row-level security
  pattern for new tables.
- **The private roadmap (B11, D22) is not in this repository.** The task text quotes it: preparation stays on the Mac by
  default, the server prepares only when the Mac is unreachable or the request comes from the phone, a Haiku-class model
  by default and Sonnet for important calls. This spec follows that text and does not know more than it says, with one
  deliberate narrowing: "otherwise on the server" is met through a confirm tap on the phone ("Prepare on the server"),
  never by the server starting on its own (section 4.4, decision 4). A fully automatic server run is decision 4(c), a
  separate mode behind a flag that is off by default.
- **Platform rules are not verified** (no web access in this step): iOS web push only for a PWA added to the Home Screen
  and from which iOS version, whether iOS lets a PWA ask for notification permission only after a tap, Android install
  prompts, push services' payload size and encryption limits, and what Apple and Google see of a push (metadata). Every
  such statement below is marked "to verify" and checked before phase 1 (a search of the current Apple and Chrome
  documentation).
- **No model IDs, prices or quotas are given.** Models are the named parameters `PN_PWA_PREP_MODEL_FAST` and
  `PN_PWA_PREP_MODEL_STRONG`; the daily cap is `PN_PWA_PREP_DAILY_CAP`. Cost is estimated only as a formula (section 4.6).
- **The size of the phone audience** (how many users, how many prepare from a phone) is unknown. Nothing here is sized on
  a guess.

## 1. Summary

- **What.** A web app (PWA) served by the Pacenote server, installable on iOS and Android, signed in with the same account.
  Phase 1 is read-only: the next calls (calendar), the Meeting Sheet and brief of an upcoming call, the notes after a call
  and the tasks. Then "Prepare my call" and push notifications.
- **The hard fact the user story runs into.** Today the server has no calendar of the person and no sheet for a call that
  has not happened. The only calendar on the server is the opt-in team-lead set (ticked calendars, five fields, one team
  organization). A call row, with its sheet, exists only after the Mac synced a recorded call. So for a PM "on the road"
  the phone would show nothing about tomorrow's call. The Mac has to upload two new things: the person's own upcoming
  events (owner only) and the prepared sheet for an upcoming event (decisions 2 and 3).
- **Preparation routing.** The phone asks the server; the server offers the request to the person's Mac; if no Mac is
  online or none claims it within a short time, the phone asks the person "Prepare on the Pacenote server?", and the
  server prepares only after that tap. The result always says which one did. The server never starts a preparation on
  its own. The server's preparation is
  weaker (it sees only what was synced, never transcripts, folder files or the project memory) and it is the first place
  Pacenote's own AI account would be used (decision 4), so PRIVACY changes before it ships.
- **Privacy rule.** The phone shows only what the person already synced to the server. A private call, a call of a
  project with Sync off and anything marked "Don't sync" is not there, and the app says so in plain words instead of an
  empty page.
- **Phases.** P0 server groundwork and the decisions; P1 read-only (own data); P2 push; P3 "Prepare my call" on the Mac
  path; P4 the server path on the person's tap; P5 first write actions (tick a task), only if wanted. Section 8.

## 2. Current state in the code

### 2.1 What the server holds about a person today

| Data | Source in the code | Reaches the server when | Phone-readable today? |
|---|---|---|---|
| Account, orgs, devices | `PacenoteServer.swift`: `/v1/me`, `/v1/devices`, `/v1/auth/*` | at sign-in | yes: same login |
| Call row: title, start, duration, type, audience, language, project, consent record, numbers | `CallSync.callBody`, `PUT /v1/calls/<clientCallID>` | `CallSyncService.sync`: 120 s after a call ends, at launch (`sweep`: calls of the last 30 days that are not hidden), when notes or the sheet change | yes, after the call only |
| Summary (the call notes), decisions, tasks, risks | `push`: parts `summary`, `decisions`, `tasks`, `risks` | with the call row; tasks carry stable ids (D40) | yes |
| Meeting Sheet | `push`: part `sheet` (`CallSync.sheetBody`); Verbatim blocks and researched pages left out (Verbatim: `docs/en/live-tips.md:2950`; researched pages: `:3099`, PB-102) | with the call row | yes, without those parts |
| Brief (`.brief.md`) | not sent today; PB-122 would upload it as a file, not decided | never | no |
| Transcript, recording | Drive links only (`assets`) | | no |
| Sales score | part `sales` (PB-113) | for a non-private sales call | owner only |
| Calendar | `TeamCalendar.sharePath = /v1/calendar/shared`, fields `title`, `start`, `end`, `attendees`, `link` only | only for ticked calendars and only when exactly one team organization has someone who sees your calls; sent to the team lead, not back to you | **no: nothing of a personal calendar is on the server** |
| Tasks outside calls | Tracker and Notion are read on the Mac only | never | no |

Two consequences. (1) A call row is created by a call that was recorded: `sweep` walks `CallHistory.shared.records`, which
are calls that exist as files. A meeting that is only on the calendar has no row, so no sheet, no brief and no
preparation on the server. (2) Sync is per project and off by default (`Sync to Pacenote server`), plus per-call Private
and Don't sync. The phone inherits all of that: an unsynced project is invisible to it.

### 2.2 How the Mac and the server talk today

- The Mac pushes. The only pull is `CallSyncService.pull()`, which reads `/v1/sync` of every organization, the personal
  workspace included (PB-321: every 120 s in front, 600 s in the background, on activation and when the Registers or a
  Meeting Sheet window opens; before: every 600 s, organizations with organization projects only). There is no channel by which the server can ask the Mac to
  do something, and 10 minutes is too slow for "Prepare my call now".
- `TeamCalendarSync` shows the pattern for a small, opt-in, replace-the-whole-set upload every 5 minutes and every 6 hours
  when unchanged. It is the model for the calendar upload in decision 2.
- `PacenoteServer.swift` has `/v1/devices` (name, app version, last activity), which the Mac can reuse as "is this Mac
  alive" (section 4.4).
- Local reminders for a call already exist on the Mac: `AutoStart.swift` posts macOS notifications for calendar events.
  A phone reminder is therefore new, and it must come from the server (the phone cannot see the Mac's calendar).

### 2.3 Preparation today

`PrepRunner` runs on the Mac with the person's chosen AI route (Claude, ChatGPT, Gemini, local model) and reads the
project folder, earlier calls, the Tracker, the HubSpot snapshot and the project memory (PB-52 and PB-53, evidence store
that never leaves the Mac). The server has none of these inputs except the synced rows of section 2.1. PRIVACY promises
that text leaves the Mac only for AI services "you set up with your own keys or accounts", and the server ADR 13 (as quoted in PB-122) says "nothing in AI on the server". Server-side preparation breaks both and needs a new owner decision.

### 2.4 The web precedent

A web console already exists (`/v1/console/handoff`, Console tab, PB-154). The app opens it with a handoff so a signed-in
person does not sign in twice, and Platform pages need a Google sign-in younger than 12 hours. The PWA reuses the same
account, the same two-factor step and the same device list; it does not invent a second login (section 4.1).

## 3. Goals and non-goals

Goals:

- G1. Installable on iOS and Android, from a link, no app store, no new account.
- G2. Read-only first: calendar, Meeting Sheet (and brief if decision 3 allows), notes after the call, tasks.
- G3. "Prepare my call" that says where it ran (Mac or server) and what the server version could not see.
- G4. Push: preparation ready, call reminder. Nothing readable in the push itself (decision 5).
- G5. Nothing new is shown or stored beyond what the person synced, plus the explicit new uploads of decisions 2 and 3.
- G6. Live calls and the Mac's preparation do not depend on any of this. No new network call on the tip path.

Non-goals: a live-tips view on the phone, recording or transcription on the phone, voice prints, the team-lead views
(decision 6), editing the Meeting Sheet, an app store app, offline write queue, any use of the person's Google, Notion or
HubSpot tokens on the server (they stay in the Mac Keychain).

## 4. Design

### 4.1 Hosting, sign-in and sessions

- **Served by the Pacenote server**, as static files plus the JSON API under `/v1/`, so the phone talks to one origin.
  Recommended path: `/m/` on the API host (decision 8), manifest `start_url: /m/`, `display: standalone`, one service worker
  scoped to `/m/`.
- **Sign-in is the existing one**: Google or email and password, with the two-factor step when the account has it. The
  PWA never sees a Google token of the person's calendars. A successful sign-in registers a device row named "Phone (web)"
  with the browser's family and the date, visible in Settings > Account > Devices and removable there; "Sign out
  everywhere" ends it. Session type (cookie or bearer) is a server fact to verify (section 0); the recommendation is an
  `HttpOnly`, `Secure`, `SameSite=Strict` cookie plus a CSRF header on every write, so a token is never readable by script.
- **Re-authentication.** Opening Prepare, and any later write action, asks for the session to be younger than a parameter
  `PN_PWA_RECENT_AUTH_MIN`; otherwise the same sign-in page. No Touch ID rule applies (that is Mac only).
- **Same rules as the API**: every row is read through the signed-in user's row-level security; the PWA calls only
  `/v1/m/*` endpoints that return the phone's allowlisted fields (4.3), never the full call rows.

### 4.2 Install and the service worker

- Manifest: name Pacenote, icons from the existing design tokens, `display: standalone`, theme and background colors from
  `design/themes/web/` so the PWA matches the console.
- The service worker caches only the app shell (HTML, CSS, JS, icons). **It never caches API responses**: a call's content
  must not sit in a cache that outlives sign-out. Offline, the app shows the shell and "You are offline" (section 6). The
  response headers (`Cache-Control: no-store` on every `/v1/m/*` response, a strict Content-Security-Policy with no inline
  script, `X-Content-Type-Options`, `Referrer-Policy: no-referrer`) are part of the server work and are tested (section 7).
- Install help: Android shows the browser's install prompt; iOS has none, so the first screen shows a short "Add to Home
  Screen" instruction when the page runs in a browser tab (to verify the exact iOS steps and the minimum iOS version for web
  push, section 0).

### 4.3 What the phone shows and where it comes from

All read-only in P1. Each screen has an empty state (section 6) because absence has several causes.

| Screen | Content | Data | Left out on purpose |
|---|---|---|---|
| Today / Next | The next calls: title, time, who (count, no names from the calendar), project, link button, a state chip (Prepared, Not prepared, Preparing) | **new**: the person's own upcoming events (decision 2) | description, location, attachments, attendee emails (as the team calendar) |
| Call | The sheet of that call: topics, questions, goals, sources list; the brief only if decision 3 says so | the call's `sheet` part, or the **new** uploaded sheet of an upcoming event | Verbatim blocks, researched web pages (as call sync), the sales score |
| Notes | The summary (the call notes), decisions, risks of a finished call | existing parts `summary`, `decisions`, `risks` | transcript, tips, recording (Drive link is not shown) |
| Tasks | My open tasks across synced calls, with due date and status | existing part `tasks` with stable ids (D40) | Tracker and Notion tasks of projects that do not sync |
| Account | Signed-in account, this phone's session, Sign out, what the phone can see (a link to PRIVACY) | `/v1/me`, `/v1/devices` | |

"Notes" here means the call notes the Mac wrote as the summary; the server has no other notes (section 2.1). The Meeting
Sheet is the same sheet call sync sends, with Verbatim blocks and researched pages already removed on the Mac. The server
adds no other removal, and the phone endpoint returns a fixed allowlist of fields per kind, like `TeamCalendar.fields`:
a field added later is not shown by accident.

Own data only in all phases of this spec. A team lead's view of the team (calls, calendars) stays in the console
(decision 6).

### 4.4 Preparation routing: Mac first, server second

The rule of the task: the Mac prepares when it is online, otherwise the server does (after the person confirms on the
phone), and the phone says which. One rule
governs the server side: **the server prepares only for a request that carries the person's explicit choice
(`run_on_server`)**. A missing Mac, a passed claim deadline or a Mac failure never starts a server run; each only puts the
question on the phone. The automatic variant is decision 4(c), a separate mode behind the flag
`PN_PWA_SERVER_PREP_AUTO` (off by default, not built in P4).

1. **Request.** The phone sends `POST /v1/m/prep-requests` with the event id (or call id), the kind (Meeting Sheet and
   brief) and a client request id (idempotent). The server stores it as `pending` with a `claim_deadline` of now plus the
   parameter `PN_PWA_CLAIM_WAIT_S`. The request has `run_on_server = false` and no choice timestamp. Only the person's tap
   on "Prepare on the server" sets it (`POST .../choose-server`, which records `run_on_server = true` and `chosen_at`); it
   is per request, never a default, never remembered for the next request.
2. **Is a Mac online.** "Online" means a device of kind `mac` with activity newer than `PN_PWA_MAC_ALIVE_S` (the app already
   reports last activity to `/v1/devices`; a heartbeat while the app runs is added if today's activity is too coarse, to
   verify). If no Mac is alive the request moves to `awaiting_choice` with the reason `mac_offline`, and the phone shows
   the question (step 7). The server does not prepare.
3. **How the Mac hears.** The app polls `GET /v1/m/prep-requests?pending` every `PN_PWA_MAC_POLL_S` while it is running and
   signed in, and also when it wakes. No inbound connection to the Mac; no change to the live path (a poll is a small
   request outside any call). Polling stops during a live call and resumes after, so the live call is untouched. A better
   channel (the same push infrastructure to the Mac, or a long poll) is open for P3 and not needed for a first version.
4. **Claim.** The Mac sends `POST .../claim` with its device id; the server accepts the first claim (one winner) and sets
   `claimed_by`. A claim needs the person's own account: only the owner's devices may claim the owner's requests.
5. **Mac prepares** with `PrepRunner` as today (the person's route, folder, memory, HubSpot, evidence store), then uploads
   the result to `event_prep` (4.9) with the same sheet rules as call sync (Verbatim blocks and researched pages removed
   on the Mac; the brief only if decision 3 allows), and sends `POST .../complete` with `ran_on = mac`. If the Mac cannot
   prepare unattended it sends `failed` with a fixed reason code (no text): `needs_setup` (the preparation asks a choice
   only the person can make; `SheetRunner.start` is interactive unless queued, and `PrepRunner.start` can stop on a missing
   Claude Code or route), `no_credit` (`AIRoute.checkCredit`), `busy` (a preparation or a live call is running),
   `not_signed_in`, `error`. The phone shows a matching line (section 6). After `busy`, `no_credit`, `not_signed_in` or
   `error` the request moves to `awaiting_choice` and the phone offers the same "Prepare on the server" button as in step
   7; nothing runs on the server until it is tapped. `needs_setup` offers no server button (the person has to open the
   Mac). For an event with no project or a project with Sync off, the Mac still claims and prepares, uploads nothing, and
   completes with `ran_on = mac` and `local_only = true`; the phone shows `pwa.prep.onMacLocalOnly` (section 6).
   When no server button can be offered (`needs_setup`, P3 before the server path exists, the kill switch off, or
   decision 4(a)), the phone shows `pwa.prep.macNoServer` instead of the question.
   The Mac must be awake with the app running: a closed lid is "offline" (step 2).
6. **Server path.** The server prepares from its own data (4.5) and completes with `ran_on = server` only when the request
   has `run_on_server = true` (the tap of step 1), `PN_PWA_SERVER_PREP_ENABLED` is true, the daily cap is not reached and the event has a
   project that syncs. If `claim_deadline` passes with no claim, the request moves to `awaiting_choice` with the reason
   `mac_silent`; nothing runs. While it waits for the choice, a late Mac claim is still accepted and wins (the question on
   the phone is replaced by "Asking your Mac..."); once the person has chosen the server, Mac claims are refused for that
   request. `choose-server` is accepted only in `awaiting_choice`; during `pending` (before the deadline) or after a Mac
   claim it is refused, so one request never runs on both. For an event without a project or with Sync off, the phone never
   offers the server button; it shows the
   refusal line instead (section 6).
7. **The phone says which.** Always a line on the result: "Prepared on your Mac" or "Prepared on the Pacenote server, from
   what you synced (no transcripts or folder files)". While waiting: "Asking your Mac..." then, after the wait,
   "Your Mac did not answer. Prepare on the server?" with two buttons, "Prepare on the server" and "Not now" ("Not now"
   leaves the request to expire; the Mac may still claim it). Push tells the phone when it is ready (section 4.7); without push the phone polls the request.
8. **Result round trip.** A Mac result is an `event_prep` revision with `ran_on = mac` and appears on every device; once the call is held and
   synced, the call's own `sheet` part takes over (4.9). A server result is stored as
   a separate `server_prep` revision attached to the event or call, labeled as such. When the Mac later prepares the same
   call, the Mac result wins and the server revision stays in history for 30 days, never overwrites a Mac revision, and the
   Mac never imports a server revision as its own sheet (it shows "A preparation from the phone exists" with an Open
   button; the person decides). A project with Sync off has no server inputs, so a server preparation is refused for it with
   a clear line (section 6), and a Mac preparation for it is never uploaded (the phone shows `pwa.prep.onMacLocalOnly`,
   step 5).
9. **Limits.** Per user `PN_PWA_PREP_DAILY_CAP` server preparations a day (abuse and cost), one request per event at a time,
   `PN_PWA_PREP_TIMEOUT_S` for the server run, and a request older than a day is expired.

### 4.5 What the server can prepare from

Only what is already on the server for that person: earlier calls of the same series (summary, decisions, tasks, risks,
sheet), the upcoming event's five fields, the project card and state, and org project registers the person can read. Not
available: transcripts, recordings, folder files, the Tracker, Notion, HubSpot, the project memory and any web research
(no network fetches from the server in the first version). So a server preparation is a "short sheet from the last calls",
not the Mac's. The model is `PN_PWA_PREP_MODEL_FAST` by default and `PN_PWA_PREP_MODEL_STRONG` when the event is "important"
(rule in decision 14). The server never receives a key or token of the person's AI accounts; if it prepares, it uses a
Pacenote account key named `PN_SERVER_AI_KEY` (a server variable, never in the repo or the logs).

### 4.6 Cost shape

Per server preparation: input tokens (the synced rows of the last `PN_PWA_PREP_SERIES_N` calls, capped by
`PN_PWA_PREP_INPUT_CAP_TOKENS`) times the model's input price, plus the output cap times its output price. The monthly bound is
users times `PN_PWA_PREP_DAILY_CAP` times days times that per-run bound. Prices are looked up at build time and kept in one
config, not in this spec. Every server run writes an `ai_usage` row (user, model parameter name, tokens, reason) so the
cost is visible, and a server-wide kill switch `PN_PWA_SERVER_PREP_ENABLED` turns server preparation off at once (the
phone then offers no server button). Server runs happen only after the person's tap (4.4), so cost grows with taps, not
with offline Macs.

### 4.7 Push notifications

- **Channel.** Web Push (VAPID) through the browser's push service; keys are the server variables `PN_PWA_VAPID_PUBLIC_KEY`
  and `PN_PWA_VAPID_PRIVATE_KEY` (names only; never printed). Permission is asked only after a tap on "Notify me" in Account,
  never on first load. A subscription belongs to the device row, so removing the device removes it.
- **Two kinds.** `prep_ready` (a preparation, from the Mac or the server, finished) and `call_reminder` (a parameter
  `PN_PWA_REMINDER_MIN` minutes before a call that has a synced event; the person can pick none, 5, 10 or 15).
- **Payload carries no content.** Only a kind, an opaque id and a generic title ("Your call prep is ready", "A call starts in
  10 minutes"). The service worker opens the app, which fetches the real title after authentication. Reason: the push
  service (Apple or Google) relays the payload, and the call title is client data. Decision 5 offers the alternative of
  showing the title; to verify what the push services see (section 0).
- **Reminders are server-scheduled** from the uploaded events (decision 2), so they depend on the calendar upload being
  recent. If the last upload is older than `PN_PWA_CAL_STALE_MIN`, the app says so and the reminder says "Calendar may be
  out of date" (a stale calendar must not look like a free day).
- **Mac and phone reminders both fire**: if the Mac's own local reminder is on, the phone reminder is still sent (the
  person may be away from the Mac); a switch per kind in Account turns the phone one off.
- **Failure.** A push that the push service rejects as gone (the subscription is dead) deletes that subscription; nothing is
  retried forever; the phone shows the result on the next open anyway.

### 4.8 Calendar source (the key choice)

The phone needs the person's own calendar; the server has none. Options:

- **A. The Mac uploads its own upcoming events**, owner only, the five team fields plus the two keys of 4.9, from `CalendarService`
  (macOS and the connected Google calendars), a window of now minus 3 hours to 7 days ahead, only for calendars the person
  ticks under a new "Show on my phone" box in Settings > Integrations > Calendars (every calendar starts unticked, like the
  team box). Simple, no new Google scope, no new server secret. Weakness: the phone's calendar is only as fresh as the Mac's
  last upload; a closed or sleeping Mac means a stale phone.
- **B. The server connects to Google Calendar** with its own OAuth. Always fresh, works with the Mac off. Cost: a new Google
  scope and verification, the person's calendar token on the server (the app deliberately keeps Google tokens in the
  Keychain only, and the server has no access to Calendar today per PRIVACY), a heavier privacy change.
- **C. The phone reads Google in the browser** with its own sign-in. No server data, but a second Google consent on the
  phone, no reminders from the server, and Apple or other calendars are not covered.

Recommendation: A for P1 to P3 (fresh enough: upload when events change and every few minutes while the Mac runs, same
cadence as `TeamCalendarSync`), and revisit B only if "the Mac is often off" shows up in use (decision 2). A is the same
shape the team calendar already has, so most of the sending code and its tests are reused.

### 4.9 Event identity and how a prepared event becomes a call

Section 2.1 shows that today no call row exists before the call. Caller check: `CallSyncService.sync(` is called after a
call ends (`CallEngine`, `CallEngineContinue`), from the call page after a notes or sheet change, and by `sweep` over
`CallHistory` records; none of them syncs a prepared call that has not been held. So the new upload is needed.

- **`event_key`.** An opaque, stable key made on the Mac: a hash, with the person's dedup-style key or a per-account salt,
  of the calendar source key and the event's start time, so the same event keeps its key between uploads and the key says
  nothing about the event. Recurring events get one key per occurrence. The phone and every prep request use only this key.
- **`project_id`.** The server id of the event's project, sent only when the Mac knows the project and it syncs (the same
  lookup `CallSyncService.projectID` does for a call). With no project, the event is shown, but the server preparation is
  refused (no inputs, section 4.5; the phone offers no server button) and the Mac preparation is never uploaded (the
  phone shows `pwa.prep.onMacLocalOnly`).
- **Attaching to the call.** When the call is held and synced, the Mac sends the call row with the same `event_key` in its
  body (a new optional field, server change). The server links the call to the event: the Next screen then shows the call, and
  the `event_prep` revisions become the call's "preparation history" (the Mac sheet is replaced by the call's `sheet` part;
  server revisions are kept 30 days as in 4.4 step 8). Without the key (a call recorded with no calendar event) nothing is
  linked and nothing breaks.
- **Moved or deleted events.** A new upload replaces the set; an event that disappeared keeps its `event_prep` for 30 days,
  then it is deleted.

## 5. Data and privacy

### 5.1 New server data

All new tables are row-level secured like `calls` (owner only, no lead, no admin, no staff read of content), encrypted with
the person's content key where the field is content ([enc]).

| Table / endpoint | Fields | Notes |
|---|---|---|
| `my_events` | owner_id, `event_key` (opaque, 4.9), `project_id` (optional, only for a project that syncs), title [enc], start, end, attendees (count), link (https, no query, Meet/Zoom/Teams only), updated_at | replace-the-whole-set like the team calendar; deleted when unticked, on sign-out on that Mac (best effort) and on account deletion |
| `event_prep` | event key or call id, kind, `ran_on` (`mac` or `server`), sheet JSON [enc] (no Verbatim, no researched pages), brief [enc] only if decision 3(b), revision, created_at | the Mac sheet follows today's sheet rules; a server revision is separate (4.4 step 8) |
| `prep_requests` | id, owner_id, event key, kind, status (`pending`, `claimed`, `awaiting_choice`, `running_server`, `done`, `failed`, `expired`), claim_deadline, claimed_by, `run_on_server` (default false), `chosen_at`, ran_on, `local_only`, reason code, created_at | no text; reason codes are a fixed list; `run_on_server` is set only by the person's tap (4.4 step 1) |
| `push_subscriptions` | device_id, endpoint [enc], keys [enc], kinds, reminder_min | removed with the device |
| `ai_usage` | user_id, route (`pwa_server`), model parameter name, tokens, reason | for cost and the daily cap; no content |

Retention: `my_events` keeps only the latest set; `prep_requests` 30 days; `event_prep` follows the call's life, and a
preparation for an event that never became a call is deleted 30 days after the event; everything of the person goes with
"Delete my server data" and within 30 days from backups (as today).

### 5.2 What the phone can and cannot see

| Item | On the phone | Why |
|---|---|---|
| Synced non-private call: title, time, summary, decisions, tasks, risks, sheet | yes | already on the server, owner's own |
| Private call, "Don't sync" call, any call of a project with Sync off | no, with an explicit note (section 6) | never sent |
| Transcript, recording, voice prints, tips text, Verbatim block, researched pages | no | not on the server (or left out on purpose) |
| Team lead's view of other people's calls, the team calendar | no | decision 6 |
| Calendar events of unticked calendars | no | never uploaded |
| Another person's anything | no | row-level security; tested with two users |

The phone shows the person's own rows even in a team organization (a lead who is also a rep sees only their own calls on the
phone, as in the app's own Home).

### 5.3 What is new in the data flow

1. Own calendar events to the server (decision 2, opt-in per calendar).
2. A prepared sheet (and maybe brief) for an event that has no call yet (decision 3).
3. In the server path only, and only after the person tapped "Prepare on the server" for that request (the server decrypts the person's content with their content key for that one run): the synced text of earlier calls goes from the Pacenote server to an AI provider under
   **Pacenote's own account key**, which is not "your own key or account" (decision 4). This is the one change that makes a
   current PRIVACY sentence false rather than merely incomplete.
4. A push subscription (a browser endpoint) and push messages through Apple's or Google's push service (kind and opaque id
   only).

### 5.4 PRIVACY sentences that become false or incomplete, and proposed wording

Nothing is edited now. When the owner approves, these change together with the release (CHANGELOG, `PRIVACY.md`,
`PRIVACY.uk.md`, the website policy, the Settings > Account text).

1. **"Text leaves the Mac only to services you set up with your own keys or accounts"** (the "Text leaves the Mac only"
   bullet). False once the server prepares. Add at its end:
   - EN: "The one exception is preparation on the Pacenote server, only when you choose Prepare on the server in the phone web
     app for that call (it never starts on its own, also not when your Mac is off): the server sends the call
     notes, decisions, tasks and Meeting Sheets you
     already synced, with the event's title and time, to an AI provider under Pacenote's own account, never your files, your
     transcripts or your keys, and the provider does not keep or train on it (to verify with the provider's terms)."
   - UK: "Єдиний виняток: підготовка на сервері Pacenote, лише коли ви самі вибираєте Підготувати на сервері у вебзастосунку
     на телефоні для цього дзвінка (вона ніколи не запускається сама, навіть коли ваш Mac вимкнений): сервер надсилає AI-провайдеру під обліковим записом Pacenote нотатки дзвінків,
     рішення, задачі та Meeting Sheet, які ви вже синхронізували, разом із назвою й часом події, але ніколи ваші файли,
     транскрипти чи ключі; провайдер не зберігає їх і не навчається на них (перевірити за умовами провайдера)."
2. **"Audio, video, transcripts, voice prints and the text of live tips never go to the Pacenote server"** stays true. Add the
   new rows: "Your upcoming events (title, time, number of other people, call link and project only) go to the server only for the
   calendars you tick under Show on my phone."
   - UK: "Ваші майбутні події (лише назва, час, кількість інших людей, посилання на дзвінок і проєкт) потрапляють на сервер лише
     для календарів, які ви позначили в Показувати на телефоні."
   - Cross-check with PB-122 (the server source-of-truth spec): its PRIVACY list (research lines 711 to 712) proposes
     removing this sentence. Whichever lands first, the calendar line above is added to the text current then.
3. **"The server finishes the Notion connection... Pacenote reads and writes Notion only from this Mac"** and the Google
   bullet stay true as long as decision 2 is A; under B they would change (the server would hold a calendar token).
4. **"Pacenote account and server"** (the long bullet): add the phone web app. EN: "The phone web app (installable, signed in
   with your Pacenote account) shows only what you synced; it keeps no copy of your calls on the phone beyond the open page,
   and signing out or removing the phone in Settings > Account > Devices ends its access." UK: "Вебзастосунок на телефоні
   (встановлюється, вхід тим самим акаунтом Pacenote) показує лише те, що ви синхронізували; він не зберігає копій ваших
   дзвінків на телефоні, крім відкритої сторінки, а вихід або видалення телефона в Налаштування > Акаунт > Пристрої закриває
   доступ."
5. **Push notifications**: new bullet. EN: "Push notifications (optional, off until you turn them on in the phone app): the
   server keeps your phone's push address and sends, through Apple's or Google's push service, only the kind of message and an
   opaque id, never the title or text of a call. Turn them off in the app or remove the phone to delete the address." UK: "Push-
   сповіщення (необов'язково, вимкнені, доки ви не ввімкнете їх у застосунку на телефоні): сервер зберігає push-адресу вашого
   телефона й надсилає через push-сервіс Apple або Google лише вид повідомлення та службовий ідентифікатор, ніколи назву чи
   текст дзвінка. Вимкніть їх у застосунку або видаліть телефон, щоб стерти адресу."
6. **"Otherwise nothing is sent to the author (apart from ...)"**: extend the parenthesis. EN: add "the phone web app's
   requests and the server preparation you choose". UK (`PRIVACY.uk.md:24`, "Інакше автору нічого не надсилається (крім
   ...)"): add "запитів вебзастосунку на телефоні й підготовки на сервері, яку ви вибрали".
7. **Sub-processors**: the AI provider for server preparation (named in PRIVACY when chosen) and the push services (Apple and
   Google). The website sub-processor list changes the same day.
8. **Server ADR line "nothing in AI on the server" and `docs/team/README.md` open question**: marked superseded by this spec
   if decision 4 is approved. This is an ADR 13 change, the same one PB-122 ties to its decision 19 (options b and c); the
   two are decided together so ADR 13 changes once, with one consent text.
9. Consent responsibility sentence ("send to the server only what you and your organization may store there") is unchanged
   and is repeated on the Show on my phone box.

Every PRIVACY change needs the lawyer and DPA step already open in PB-122 decision 13 for any organization other than the
owner's; server AI makes that more pressing (decision 12).

## 6. UI and texts (EN / UK)

Style: short, no long dashes, example names American (Mike, Emily).

| Key | EN | UK |
|---|---|---|
| `pwa.title` | Pacenote | Pacenote |
| `pwa.tab.next` | Next | Далі |
| `pwa.tab.notes` | Notes | Нотатки |
| `pwa.tab.tasks` | Tasks | Задачі |
| `pwa.tab.account` | Account | Акаунт |
| `pwa.next.empty` | No calls on your phone yet. Tick a calendar under Show on my phone in Pacenote on your Mac. | На телефоні ще немає дзвінків. Позначте календар у Показувати на телефоні в Pacenote на Mac. |
| `pwa.next.stale` | Your calendar was last updated {ago}. Open Pacenote on your Mac to refresh it. | Календар востаннє оновлено {ago} тому. Відкрийте Pacenote на Mac, щоб оновити. |
| `pwa.state.prepared` | Prepared | Підготовлено |
| `pwa.state.notprepared` | Not prepared | Не підготовлено |
| `pwa.state.preparing` | Preparing | Готується |
| `pwa.call.open` | Open the call link | Відкрити посилання на дзвінок |
| `pwa.sheet.empty` | No Meeting Sheet for this call yet. | Для цього дзвінка ще немає Meeting Sheet. |
| `pwa.sheet.verbatimNote` | Verbatim text stays on your Mac. | Дослівний текст лишається на вашому Mac. |
| `pwa.notes.empty` | No notes on the server for this call. | На сервері немає нотаток цього дзвінка. |
| `pwa.private` | This call is private, so it is not on your phone. | Цей дзвінок приватний, тому його немає на телефоні. |
| `pwa.unsynced` | This project does not sync to the Pacenote server, so its calls are not on your phone. Turn on Sync in Settings > Projects. | Цей проєкт не синхронізується із сервером Pacenote, тому його дзвінків немає на телефоні. Увімкніть синхронізацію в Налаштування > Проєкти. |
| `pwa.tasks.empty` | No open tasks from synced calls. | Немає відкритих задач із синхронізованих дзвінків. |
| `pwa.prep.button` | Prepare my call | Підготувати мій дзвінок |
| `pwa.prep.askingMac` | Asking your Mac... | Питаю ваш Mac... |
| `pwa.prep.macSilent` | Your Mac did not answer. Prepare on the Pacenote server instead? It uses only what you synced: no transcripts or folder files. | Ваш Mac не відповів. Підготувати на сервері Pacenote? Він бере лише синхронізоване: без транскриптів і файлів із папки. |
| `pwa.prep.macOffline` | Your Mac is offline. Prepare on the Pacenote server? It uses only what you synced: no transcripts or folder files. | Ваш Mac офлайн. Підготувати на сервері Pacenote? Він бере лише синхронізоване: без транскриптів і файлів із папки. |
| `pwa.prep.serverButton` | Prepare on the server | Підготувати на сервері |
| `pwa.prep.notNow` | Not now | Не зараз |
| `pwa.prep.onMacLocalOnly` | Prepared on your Mac. This call is not synced to the server, so open it on your Mac. | Підготовлено на вашому Mac. Цей дзвінок не синхронізується із сервером, тож відкрийте підготовку на Mac. |
| `pwa.prep.macNoServer` | Your Mac did not answer. Open Pacenote on your Mac and try again. | Ваш Mac не відповів. Відкрийте Pacenote на Mac і спробуйте ще раз. |
| `pwa.prep.onMac` | Prepared on your Mac | Підготовлено на вашому Mac |
| `pwa.prep.onServer` | Prepared on the Pacenote server, from what you synced | Підготовлено на сервері Pacenote з того, що ви синхронізували |
| `pwa.prep.refusedUnsynced` | The server cannot prepare this call: it has no project that syncs to the server. | Сервер не може підготувати цей дзвінок: у нього немає проєкту, що синхронізується із сервером. |
| `pwa.prep.needsSetup` | Your Mac needs a choice to prepare this call. Open Pacenote on your Mac. | Вашому Mac потрібен вибір, щоб підготувати цей дзвінок. Відкрийте Pacenote на Mac. |
| `pwa.prep.noCredit` | Your Mac's AI has no credit left. Check Settings > AI on your Mac. | У AI на вашому Mac немає кредиту. Перевірте Налаштування > AI на Mac. |
| `pwa.prep.limit` | You reached today's limit of server preparations. Your Mac can still prepare. | Ви досягли денного ліміту підготовок на сервері. Ваш Mac усе ще може готувати. |
| `pwa.prep.failed` | Preparation did not finish. Nothing was changed. Try again. | Підготовка не завершилась. Нічого не змінено. Спробуйте ще раз. |
| `pwa.prep.serverExists` | A preparation made on the server exists. Your Mac's version is kept separately. | Є підготовка, зроблена на сервері. Версія з вашого Mac зберігається окремо. |
| `pwa.install.ios` | To install: tap Share, then Add to Home Screen. | Щоб встановити: торкніться Поділитися, потім На початковий екран. |
| `pwa.install.android` | Install Pacenote on this phone | Встановити Pacenote на цей телефон |
| `pwa.push.enable` | Notify me when a preparation is ready or a call is about to start | Сповіщати, коли підготовка готова або дзвінок скоро почнеться |
| `pwa.push.generic.prep` | Your call prep is ready | Підготовка до дзвінка готова |
| `pwa.push.generic.reminder` | A call starts in {min} minutes | Дзвінок почнеться за {min} хв |
| `pwa.offline` | You are offline. Pacenote needs a connection to show your calls. | Ви офлайн. Pacenote потрібне з'єднання, щоб показати ваші дзвінки. |
| `pwa.signout` | Sign out of this phone | Вийти на цьому телефоні |
| `pwa.session.expired` | Sign in again to continue. | Увійдіть знову, щоб продовжити. |
| `mac.settings.phoneCal` | Show on my phone | Показувати на телефоні |
| `mac.settings.phoneCal.help` | Ticked calendars send each event's title, time, number of other people, call link and project to your Pacenote account, for your phone only. Nothing is sent for an unticked calendar. | Позначені календарі надсилають назву, час, кількість інших людей, посилання на дзвінок і проєкт кожної події у ваш акаунт Pacenote, лише для вашого телефона. Для непозначеного календаря нічого не надсилається. |

Mac app work adds the `mac.settings.*` strings to both i18n files together; the web app has its own string table, with a
test that EN and UK have the same keys (section 7).

Docs: `docs/en/live-tips.md` and `docs/uk/live-tips.md` get a "Phone" section the same day; the roadmap line "On your phone"
moves from planned to done in both languages; CHANGELOG (Unreleased) names the release.

## 7. Tests that will prove it

Server (in the server repo; named here so the contract is fixed):

- RLS: a second user, a team lead of the first, an org admin and a staff role read none of `my_events`, `event_prep`,
  `prep_requests`, `push_subscriptions` of the first (a table of roles times tables, each expected empty).
- Phone endpoints return only the allowlisted fields per kind; a test adds a field to the row and asserts it is not in the
  response (like `TeamCalendar.fields`).
- Privacy filters: a private call, a Don't sync call and a Sync-off project never appear in any `/v1/m/*` response; Verbatim
  blocks and researched pages never appear in a sheet response.
- Headers: `Cache-Control: no-store` on every `/v1/m/*` response, the CSP, cookie flags, CSRF refusal on a write without the
  header.
- Prep routing as a pure function `route(requestAge, macAliveAt, claimedBy, runOnServer, now, options)` with a table of
  cases: Mac alive and claims in time (ran_on mac); Mac alive, no claim by the deadline (`awaiting_choice`, no server
  run); Mac offline without a choice (`awaiting_choice`, no server run); Mac offline with `run_on_server` set (server
  path); Mac failure `busy` (`awaiting_choice`) and `needs_setup` (failed, no server button); a late Mac claim while
  awaiting the choice (Mac wins); a Mac claim after the server was chosen (refused); `choose-server` after a late Mac
  claim or during `pending` (refused); `PN_PWA_SERVER_PREP_ENABLED` false (no server button, `macNoServer`); two devices claim at once (one
  winner); another user's device claims (refused); request expired; daily cap reached; project with Sync off (server
  refused, Mac result `local_only`).
- Invariant: no AI provider call and no `ai_usage` row exists for a request without `run_on_server = true` and a
  `chosen_at` timestamp (a test runs every routing case and checks the provider stub was never called without them). With
  `PN_PWA_SERVER_PREP_AUTO` off (the default), no code path sets `run_on_server` except `choose-server`.
- Reminders: scheduled from a fixture of events; stale calendar produces the "may be out of date" kind; a deleted device
  stops its pushes; a dead subscription is removed.
- Push payload lint: the payload for both kinds contains only `kind` and `id` and a generic title key; a test fails if any
  event title, name or text is present.
- Cost: every server preparation writes `ai_usage`; the daily cap and kill switch stop the next one.

App (CoreChecks, pure logic in `LiveTipsCore`, no UI launch):

- The calendar upload plan mirrors `TeamCalendar.plan`: nothing ticked sends no request at all; the payload has exactly the
  five team fields plus `event_key` and `project_id` (the latter only for a project that syncs); a link without a Meet, Zoom or Teams https host is dropped, and its query part is stripped; unticking or
  sign-out sends an empty set once.
- Claim logic: the poller claims only the signed-in account's requests and never during a live call. (Don't sync is a
  per-call switch on a call page, `docs/en/live-tips.md:2466`, so an upcoming event cannot carry it.) For an event with no
  project or a project with Sync off, the Mac claims and prepares, but the result upload sends nothing and the completion
  carries `local_only = true`.
- Result upload: a Mac result follows the existing sheet rules (Verbatim removed, the researched pages left out), already
  covered by `CallSync.sheetBody` tests; a new test asserts the same function is used for an upcoming event.
- i18n: the new `mac.settings.*` keys exist in en and uk.

Web (the background headless shell from `CHROME` only; if it is not set the browser tests are reported as not run):

- Manifest valid; service worker caches only the shell, and a request to `/v1/m/*` is never stored (a test lists the cache
  after browsing every screen and finds no API response).
- Every empty state of section 6 renders for its cause (no calendar, stale, private, unsynced, offline, expired session).
- EN and UK string tables have the same keys; no string contains a long dash; sample names are American.
- Sign-out clears the page's memory and a back navigation does not show the previous content (no-store plus a state reset).
- Install and push on real iOS and Android devices cannot be proven by these tests; they are a manual checklist done by the
  owner before each phase's release (section 8), and the spec says so plainly.

Documentation checks: the CHANGELOG entry, docs EN and UK in sync, and a grep for long dashes in the added lines.

## 8. Phases

Each phase ships behind a flag, with rollback by switching it off; none of them touches the live call path.

- **P0. Decisions and groundwork (no user feature).** The owner answers section 11. Server check of section 0 items,
  platform rules checked (iOS push, install), legal check (decision 12). New tables behind a flag.
- **P1. Read-only phone, own data.** The PWA shell, sign-in, devices row, Today (from `my_events`), Call (sheet of finished
  calls and uploaded sheets), Notes, Tasks, the empty states. The Mac side: Show on my phone calendar upload and the upload
  of a prepared sheet for an upcoming event (if decision 3 says yes). No push, no prepare. Manual checklist on one iPhone and
  one Android phone.
- **P2. Push.** Subscriptions, `prep_ready` (used from P3) and `call_reminder`, the generic payload, per-kind switches.
- **P3. Prepare on the Mac from the phone.** `prep_requests`, poll, claim, complete, the result line "Prepared on your Mac",
  failure and expiry; the server does not prepare yet (the phone says "Your Mac did not answer" and offers Try again).
- **P4. Server path on the person's tap.** The "Prepare on the server" button, `choose-server`, the server path (4.5), the
  model parameters, the cap, `ai_usage`, the kill switch, the PRIVACY and sub-processor changes released together. The
  automatic mode (decision 4(c), `PN_PWA_SERVER_PREP_AUTO`) is not built in P4.
- **P5. Optional writes.** Tick a task done from the phone, with the same stable ids and last-write rules as `pull`. Only if
  the owner asks; not part of this spec's acceptance.

Acceptance mapping: PWA served and installable with the same account (P1); calendar, sheet, notes, tasks read-only (P1);
Prepare runs on the Mac when online, otherwise on the server after the person confirms with one tap, and says which (P3,
P4; under decision 4(a) the "otherwise on the server" part is not met); push for prep ready and reminders (P2,
P3); PRIVACY updated and only synced data shown (P1 to P4, section 5).

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Stale phone calendar (Mac asleep) | the person trusts an empty day | "last updated" line, stale banner, reminder wording (4.7); option B later |
| Server preparation is weak and looks authoritative | a worse sheet is used in a real call | always labeled "from what you synced"; never overwrites a Mac revision; Mac path first |
| Server AI breaks a PRIVACY promise | trust, legal | decision 4 before any code; PRIVACY and sub-processor change in the same release; kill switch |
| Pacenote pays for AI per request | cost grows with users | daily cap, `ai_usage`, kill switch, fast model by default (formula 4.6) |
| Push leaks a title through the push service | client data to Apple or Google | generic payload only (decision 5); to verify what the services see |
| iOS PWA limits (push only when installed, quirks, storage purge) | push unreliable on iOS | to verify before P2; the app works without push; the phone polls on open |
| Session theft from a lost phone | someone reads calls | `HttpOnly` cookie, no API caching, recent-auth for Prepare, device list with remove, sign out everywhere |
| A claim race or a stuck Mac | request hangs | one-winner claim, `PN_PWA_CLAIM_WAIT_S`, then a clear choice; expiry in a day |
| Poll adds load or touches the live path | calls slow | polling stops during a call; interval parameter; no change to the tip path (G6) |
| Sync is off by default, so the phone looks empty for most people | feature seems broken | explicit empty states (section 6), a first-run hint on the Mac about Sync and Show on my phone |
| Leaving the phone's offline state undefined | confusion | read-only, online only in v1; the offline line |
| Server code unread in this step | design mismatch | section 0; a short server check at P0 before any commitment |

## 10. Open items outside the owner's decisions

- Whether the server's `/v1/devices` activity is fresh enough to mean "Mac alive", or a heartbeat is needed (server check).
- The exact iOS and Android install and push behavior (platform check).
- Whether Sonnet "important calls" can be decided by a simple rule (decision 14).
- Where the model provider's data terms (no retention, no training) are confirmed in writing for PRIVACY item 1.

## 11. Decisions for the owner

Each has options and a recommendation. Nothing in the spec is built until these are answered.

1. **Scope of the first release.** Options: (a) read-only on the phone (calendar, sheet, notes, tasks), prepare and push
   later; (b) everything of the task in one release; (c) read-only plus push only. Recommendation: (a) then P2 to P4 as
   separate releases, because the calendar and privacy choices decide the rest.
2. **Where the phone's calendar comes from.** Options: (a) the Mac uploads its own ticked calendars (owner only); (b) the
   server connects to Google Calendar; (c) the phone reads Google in the browser. Recommendation: (a), reusing the team
   calendar's shape and limits; revisit (b) if the Mac is often off in real use.
3. **What the Mac uploads for an upcoming call.** Options: (a) the sheet only, without Verbatim and researched pages (as call
   sync today); (b) sheet and brief; (c) nothing, the phone shows only finished calls. Recommendation: (a). The brief can
   hold researched-page text and HubSpot facts (PB-122 section 2.4), so it needs its own decision (PB-122 decision 15 covers only the Verbatim block, and PB-122 may still
   add a brief upload, section 2.1 there); (c) fails the user story.
4. **Preparation on the Pacenote server (breaks "own keys only" and "no AI on the server").** Options: (a) no server
   preparation: the phone only asks the Mac and says "Mac offline"; (b) server fallback, but only after the person taps
   "Prepare on the server" in the phone prompt; (c) server fallback automatically after `PN_PWA_CLAIM_WAIT_S`, a separate
   mode behind `PN_PWA_SERVER_PREP_AUTO`. Note: (a) does not meet acceptance criterion 3 ("otherwise on the server"), so
   the criterion would have to change. Sections 4.4, 5 and 7 are written for (b). Recommendation: (b) for the first release
   (explicit, labeled, capped), and a later switch to (c) only after the PRIVACY change has been live for a while. This is
   the largest privacy decision in the spec. Any server AI is an ADR 13 change, so decide it together with PB-122 decision
   19 (where the evidence graph is built; its options b and c also change ADR 13).
5. **Push content.** Options: (a) generic text only, the app fetches the title after opening; (b) the call's title in the
   push. Recommendation: (a): the push service sees the payload, and the title is client data; accept that the lock screen
   says only "A call starts in 10 minutes".
6. **Whose data the phone shows.** Options: (a) own data only; (b) also the team lead's team view (calls, calendars).
   Recommendation: (a); the team view stays in the console.
7. **Unsynced, private and Don't-sync calls.** Options: (a) invisible, with the explicit empty-state text; (b) an
   "upload for the phone" button per call. Recommendation: (a); (b) changes the Sync promise and needs its own spec.
8. **Where the PWA lives.** Options: (a) `/m/` on the API host; (b) its own host such as a `m.` subdomain; (c) on the
   website. Recommendation: (a) for the first release (one origin, one cookie, no cross-site setup); (b) later only if
   security headers need to differ from the API's. Confirm with the server author (section 0).
9. **Session type.** Options: (a) `HttpOnly` cookie with CSRF header; (b) bearer token in the page. Recommendation: (a), so
   a token is never readable by script; depends on the server's current design.
10. **Phone offline.** Options: (a) online only, shell cached, no content cached; (b) cache the last Next screen for
    offline reading. Recommendation: (a), because a cache outlives sign-out; reconsider (b) with encrypted storage later.
11. **Claim wait and polling.** Options: (a) `PN_PWA_CLAIM_WAIT_S` about 20 s, `PN_PWA_MAC_POLL_S` about 10 s while the app runs;
    (b) a longer wait; (c) a push channel to the Mac. Recommendation: (a) as starting values (parameters, tuned in use), and
    (c) only if polling load or delay is a problem.
12. **Legal and PRIVACY timing.** Options: (a) lawyer and DPA review (PB-122 decision 13, the lawyer and DPA) before P4 and before any
    organization other than the owner's uses server preparation; (b) before P1. Recommendation: (a): P1 to P3 add no new
    AI processor, but P1 does add own-calendar upload (section 5.4 items 2 and 4), so the PRIVACY update ships with P1.
13. **AI account for the server preparation.** Options: (a) a Pacenote account key (`PN_SERVER_AI_KEY`), cost on
    Pacenote and a daily cap; (b) the person's own key stored on the server; (c) no server AI (decision 4a).
    Recommendation: (a) only if decision 4 is (b) or (c); (b) is rejected because the app deliberately keeps keys in the
    Keychain.
14. **Which calls get the stronger model.** Options: (a) the fast model always; (b) the strong model when the event has a
    synced sheet from earlier calls of the series, or an external audience, or the person taps "Important"; (c) the person
    chooses each time. Recommendation: (b) with an "Important" toggle in the prompt, named by parameters, never a model ID in
    the code path.
15. **Reminders.** Options: (a) server reminders from the uploaded events, `PN_PWA_REMINDER_MIN` default 10, per-kind switch;
    (b) none, only "prep ready". Recommendation: (a), with the stale-calendar wording of 4.7.
16. **Organization calls and server preparation.** Options: (a) server preparation only from the personal workspace's
    data at first; (b) also for organization calls, with an organization switch for owners and admins; (c) never for
    organizations. Recommendation: (a) in P4, (b) later: an organization's call content reaching an AI provider under
    Pacenote's key is the organization's decision, not the member's.
17. **Write actions.** Options: (a) none in this feature; (b) tick a task done in P5. Recommendation: (a) now, (b) only after
    the read-only release shows the phone is used.
18. **Manual device check.** Options: (a) the owner tests each phase on one real iPhone and one real Android phone before
    the release; (b) only simulators and the headless shell. Recommendation: (a), because install and push cannot be proven
    by the automated tests (section 7).

## 12. W2: the Mac takes notes added on the phone (PB-323; spec research/pacenote-pwa-phone-writes-spec-2026-12-22.md, 2.4, 2.5)

The owner reversed decision 17a on 22.12.2026 ("Так, усі три"). This section is the wire contract the Mac side of W2
uses; the server card PB-29-W2-SRV implements it. The Mac reads the call's phone notes in the same pull as other changes (the
phone's write sets the call's `updated_at`, so the call is in the next `/v1/sync` page):

- `GET /v1/calls/{id}/phone-notes?org_id=..&device=D` answers `{"notes": [{"id", "text", "created_at"}]}`: notes not yet
  confirmed that no other device has claimed (device D's own claims are listed again, so a crash is repaired). 404, 410 and
  503 `pwa_write_not_enabled` mean none.
- `POST /v1/calls/{id}/phone-notes/claim` `{"ids", "device"}` answers `{"claimed": [ids]}`; the first device wins, so two Macs
  never both take a note.
- `POST /v1/calls/{id}/phone-notes/confirm` `{"ids", "device"}` answers 2xx; M1: the row is deleted; M2 and M3: it is no
  longer listed (the Mac's next upload of the notes carries it).
- Mac order: claim, append to `<stem>.notes.md` (a `## From your phone, <time>` section with the marker
  `<!-- pn-phone-note:ID -->`), record the id and text in `<stem>.phone-notes.json`, confirm. Each step repeats safely.
  The notes file is never created from a phone note (it waits for the AI notes), a call that is not on this Mac stays on the
  server and is read once it is there (`server-sync-phone-pending.json`), and a rewrite of the notes puts the taken
  notes back from the ledger. The ledger holds the same text as the notes file and no voice data, so its server
  storage class is `upload` in `sx3/classify.py`, the same class as `.notes.md`.

PRIVACY sentence, DRAFT, not published (publishing needs the owner's word), for the time a phone note is on the server:
EN: "A note you add on the phone after a call stays on the Pacenote server, encrypted, only until your Mac has taken it
into the call's notes; then that copy is deleted from the server. The note is then part of the call's notes, which go to
the server only where your project's settings send them."
UK: "Нотатка, яку ви додаєте на телефоні після дзвінка, лишається на сервері Pacenote в зашифрованому вигляді лише доти,
доки ваш Mac не додасть її до нотаток дзвінка; потім ця копія видаляється із сервера. Далі нотатка є частиною нотаток
дзвінка, які йдуть на сервер лише там, де це дозволяють налаштування вашого проєкту."

Known limits of the Mac side (PB-323): a call kept on the server (M2, M3) whose files this Mac has already wiped is no
longer in the pull, so its phone note stays on the server until the call's files are on this Mac again; a call with no AI
notes ever has its note waiting on the server (read again every pull); the server should expire a claim (for example
after 10 minutes) so a Mac that died after claiming does not strand a note.

## 13. W3: the Mac takes a task or decision edited on the phone (PB-325; spec research/pacenote-pwa-phone-writes-spec-2026-12-22.md, 2.1, 2.2, 3.3)

Wire contract the Mac side of W3 reads (server card PB-29-W3-SRV; not verified against it when PB-325 was written): items of
`GET /v1/calls/{id}` carry `text` and one `rev`; a text edit bumps the rev, like a status, owner or due-day change.

- The Mac finds a text change by the item's key: the server's text, case and spacing ignored, differs from the key the item
  is held under (`CallSync.newText`). A server that gives no text changes nothing.
- A task: one register edit with the text, together with any status, owner or due day (`taskEvents`). A decision or risk: the
  list is written as a call-page edit (`CallPageEdit.save`, the PM level of CallLists), the open questions and the decision
  owners kept by position. An item not found in the list (edited here meanwhile) writes nothing and keeps its old rev, so
  the Mac's next push of it names the old rev, the server keeps the newer text and answers ahead, and the reread after
  that push takes it (the pull's cursor has moved on by then).
- The item moves to its new key and keeps its id and the server's rev (`CallSync.adopt`), so the next push is the same item
  with the new text and the current rev. A repeated text gets `#2`. The push answers the rev sent, so no second reread.
- A task's register id (`ItemRef.cid`) finds its item after a Mac text edit, so the push carries the same id and the rev last
  seen: current, it wins; old, the server keeps the phone's text and the Mac takes it on the reread. A decision or risk has no
  such handle: a text edited on the Mac keeps its id and the rev last seen only when exactly one item of the list is new
  and one is gone (`withIDs`, check 8c); otherwise it is a new item for the server (follow-up). That pairing can take the
  wrong item when the Mac deleted one and added another before a pull (follow-up).
- A push the server holds with another text than the Mac sent is not "confirmed" (`confirmedBySend`): it lands as the phone's.
- Not in this card: the Notion page of the call is not rewritten for a phone edit; Windows `call_sync.py` does not take the text yet.
