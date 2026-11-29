# PB-130: Calls › Continue an ended call with live tips

Status: spec, implementation plan and test plan (no product code in this step). Date: 26.11.2026.
Feature: Calls: after-call tools. Notion task: PB-130 in the Product Backlog.

Sources read for this document: the task brief of the team plan (`private/team/plan.json`, keys `PB-130-SPEC` and
`PB-130`) with the owner decisions of 26.11, and the code on this branch (base `192e299`), cited as `file:line` in
the implementation plan.

The Notion page: its text (decisions, acceptance criteria, out of scope, technical notes) was read from the team's
snapshot of the page taken at its creation (`private/team/runs/q-0034.log`, created and last edited 26.11 10:48 UTC;
it lists four decisions, the task brief seven). The acceptance criteria in section 1.8 cover every acceptance line of
the page as read in that snapshot; the map from page line to AC is at the end of 1.8. A later edit of the page is not
seen here.

---

# Part 1. Spec (Product)

## 1.1 User story

As a PM whose call ended too early (I pressed End call by mistake, Meet dropped me and Pacenote stopped the call by
itself, or I tried to switch to the next call and the next call did not start), I want to continue the same call with live
tips, so that I get one transcript, one set of notes and one Notion page for the whole conversation instead of two
broken halves.

## 1.2 Context

Today an ended call is final. `End and restart` in the tips window (`PrompterController.restartCall`) starts a **new**
call with the same settings: a new transcript file, a new set of notes, a new Notion page section and a new server
call. A PM who rejoins the same meeting after a drop therefore gets two calls of one conversation, and the second
half has no tips context of the first. Continue call fixes this for the short window after an end.

## 1.3 Rules (owner decisions of 26.11, as rules)

R1. **Window.** Continue call is offered for the last ended call for 60 minutes after it ended, and only while no
other call has started since. Any call start (Start call, Up next, a calendar auto start, End and restart) ends the
offer for good. The offer is shown in two places: the menu bar panel and the call page of that call.

R2. **One rebuild at the second end.** When the continued call ends, everything after the call is rebuilt **once**
over the whole call (part 1 and part 2):
- one set of notes (`<stem>.notes.md`) over the whole transcript;
- one Notion meeting page, updated in place: the Pacenote section is replaced in place, the transcript sub-page is
  replaced by one sub-page with the whole transcript (the old one goes to the Notion trash), no second
  "Pacenote: summary (HH:MM)" section and never two transcript sub-pages;
- decisions, tasks and risks of the call are not duplicated in Notion, HubSpot or the register;
- the server copy (CallSyncService) stays one call;
- analytics count one call, with a resumed count.

R3. **Same transcript file.** Part 2 is appended to the same transcript file after one resume marker line with the
time. No second header. The tips file and the other per-call files (`.tips.jsonl`, `.inbox.jsonl`, `.timing.jsonl`,
`.speakers.json`, the register) continue. The recorder gets the file to continue in the start request as
`resume_file`.

R4. **Tips on part 2 only.** The tips engine reads part 1 as context only: it knows what was said, but it never
shows a tip, card or answer started by a part 1 line.

R5. **Recording part 2.** An audio or screen recording made during part 2 is a separate file of the same call, named
"(part 2)" (Drive: `2026-11-26 14.52 Weekly sync (part 2).mp4` for a call that started at 14:30 and was continued
with a recording that started at 14:52; the time in a Drive name is the start of that recording file, as today) and
uploaded to Drive as such when Drive upload is on.
Part 1 and part 2 recordings are never stitched. "Part 2" here is the **call part** (1.4), not the count of recording
files: a part 2 recording is "(part 2)" even when part 1 had no recording or had two recording files.

R6. **No notice after an automatic stop.** When MeetingEndWatch stopped the call, Continue call adds no notice, no
banner, no system notification and no sound. Only the button is there. (This feature adds no notice after any end;
existing after-call notices such as "Recording saved" are unchanged.)

R7. **Where it works.** Continue call is offered after End call (tips window, menu bar, floating controls),
after an automatic stop by MeetingEndWatch, and after a switch to Up next **while the next call has not started**
(see 1.5 F3). After an app restart within the 60 minutes it is offered only when the call's state can be restored
from disk (`state/last-notion-call.json` and the new `state/resumable-call.json`, see 2.2); otherwise it is hidden.

Out of scope: merging two separately started calls; MeetingEndWatch thresholds or empty-call protection; stitching
recording parts into one file.

## 1.4 Terms

- **Part 1**: the call from its start to the first end. **Part 2**: from Continue call to the second end. A call may be
  continued more than once (part 3, part 4); each continue follows the same rules and the window is counted from the
  latest end.
- **Resumable call**: the last ended call while R1 holds.

## 1.5 Flows

**F1. End by End call.** The PM presses End call. The recorder stops; the after-call chain runs as today (notes,
Notion page, judge, auto-add after 40 s, server copy after 120 s, recording to Drive). The call becomes resumable for
60 minutes. The menu bar panel shows Continue call under the start buttons; the call page shows Continue call in its
header actions.

**F2. End by MeetingEndWatch.** MeetingEndWatch stops the call (`MeetingEndWatch.stop`). Same as F1, with no notice of
any kind from this feature (R6).

**F3. End by a switch to Up next.** The PM chooses "End current call and start this…". The live call ends (it becomes
resumable for a moment), then the next call starts, which ends the offer (R1). The button is offered only when the
next call did not start: the switch failed (`notifySwitchFailed`) or got stuck (`sw.stuck`). After the next call ends,
the earlier call is not offered again; the next call is the resumable one.

**F4. Continue.** The PM presses Continue call (menu bar panel or call page).
1. The app checks the rules (R1, the transcript file still exists, no recorder running, then the start gates of a
   normal start in `launch`'s order: the live tips module, the account (signed in, the required two-factor setup
   done) and the readiness check). If any fails, the button is gone or shows the reason (1.7); a closed module or
   account gate refuses before anything is held or changed (fix round 4: Continue skipped the first two).
2. The button is offered only once the part 1 tips engine has exited (it exits about 5 s after the recorder wrote
   "stopped", and is stopped at 25 s at the latest, as today). Until then the panel shows the disabled state
   "Finishing the call…". Reason: the part 1 engine ends only when it reads "stopped" in `state/status.json`; a new
   recorder rewrites that file at once, so a part 1 engine still alive would follow part 2 and tip twice. After the
   click the button shows "Continuing…" until the recorder reports a state.
3. The recorder opens the same transcript, appends the resume marker and records on. The tips window opens on the
   same call (same title, same tips file; part 1 tips stay visible as history).
4. The tips engine starts with part 1 as context only (R4).
5. Consent, when turned on in Settings, is said or copied again (new participants may have joined).
6. A recording starts only if armed (Settings > Record every call, or the tips window choice); it is part 2 (R5).
7. Part 1 after-call work that has not run yet is held: the automatic add of tasks, risks and decisions (40 s timer)
   and the HubSpot tasks do not run for part 1 if the PM continued before they fired. A held add is never dropped and
   runs **exactly once**: at the end of the continued part the hold moves from `state/resumable-call.json` into that
   call's entry in `state/resumed-rebuilds.json`, and the entry runs it once: after the rebuild at the second end;
   through a 40 s delay when part 2 recorded 0 lines (a part 2 engine ran and writes the register at its end); at once
   when the recorder refused the resume or the start failed (no engine ran). Every release goes through one
   test-and-clear step, so a second path finds nothing to run (2.7). Work already running (notes, Notion page, judge,
   server copy) finishes; its result is replaced at the second end.

**F5. Second end.** End call, MeetingEndWatch or an Up next switch ends part 2.
1. The resume marker and part 2 lines are in the transcript; the footer line "end of recording" is written again.
2. Notes are written again over the whole transcript (one set).
3. The call's Notion page is updated in place: Summary property, the Pacenote section and the transcript sub-page.
   If part 1 made no page (Notion off, too short, failed), a page is written now as for a normal call.
4. Tasks, risks and decisions are added once, matched against what part 1 already added.
5. The server copy of the call is updated (same call), the recording part 2 goes to Drive when upload is on.
6. The call is resumable again for 60 minutes (F4 again gives part 3); the button is enabled once the rebuild runs of
   steps 2 to 4 have returned (ok or not, 2.5).

**F6. App restart within 60 minutes.** On launch the app reads `state/resumable-call.json`. When it is younger than
60 minutes, its transcript exists, no other call started after it (the file is removed by every start) and the call's
project is still known, the button is shown. Otherwise the file is removed and the button is hidden. Pending entries
of `state/resumed-rebuilds.json` resume first (they own any held auto-add, 2.7); the cleanup of
`state/resumable-call.json` runs a held auto-add only through the same test-and-clear step, so it never runs twice.
(fix round 9) A continued part whose end is not written yet is open (`ResumableCall.partOpen`: the recorder's status
of this call counts more continues than the state, or the app's own Continue of it is under way). While a part is open
the state is the only copy of part 1, so neither the window passing nor this launch cleanup removes it, and no button
is shown. At launch an open part whose recorder is no longer live (it stopped while the app was closed) gets its
second end there, from the kept state; a live one is finished by its End call as before. The orphan finish runs once
per part.

## 1.6 UI states and texts

Keys are new in `app/Resources/i18n/en.json` and `uk.json` (both added together).

| State | Where | EN | UK |
|---|---|---|---|
| Offered | menu bar panel row, call page header button | Continue call | Продовжити дзвінок |
| Offered, tooltip | both | Continue "{title}" with live tips. Available until {time}. | Продовжити "{title}" з підказками. Доступно до {time}. |
| Previous part's engine still finishing (at most 25 s after the end), or the call's second-end rebuild still pending | both (button disabled) | Finishing the call… | Завершуємо дзвінок… |
| Starting | both (button disabled) | Continuing… | Продовжуємо… |
| Failed to start | notice (error level, it is a reply to the PM's click, so R6 does not apply) | Could not continue the call: {why} | Не вдалося продовжити дзвінок: {why} |
| Transcript gone | notice on click | The call's transcript was moved or deleted, so it cannot be continued. | Транскрипт дзвінка перенесено або видалено, тому його не можна продовжити. |
| Not offered | both | (no button, no text) | (no button, no text) |

Menu bar panel: the row sits right under Start call / Plan a call, with the play icon variant `arrow.clockwise`, and
it is shown only when not live. Call page: a secondary button next to Ask and Export, only on the page of the resumable
call. The 60 minute limit is shown only in the tooltip; the button disappears at the limit without a notice.

**Resume marker** (a service line in the transcript, the same form as the mute and pause markers, `Writer.marker`):

- EN: `--- call continued 14:52:07 ---`
- UK: `--- дзвінок продовжено 14:52:07 ---`

The language follows `ui_lang` of the start request, as every service line does. The text differs from the pause line
("resumed after the pause" / "продовжено після паузи") so the two are never confused.

## 1.7 Edge cases

| Case | Behavior |
|---|---|
| Another call started after the end | Offer ends for good (R1). `state/resumable-call.json` is removed at the start of any call. |
| Window expired (60 min) | Button disappears on the next panel refresh (2 s timer) and the call page refresh; no notice. A click that races the limit is refused by the same check (no start). |
| Notion page of part 1 not found at the second end (deleted, no access, 404, or in the Notion trash) | Wrapup reports `page_gone` (2.6); the app then writes the page once as for a normal call (find by date, else create), with the settings of this call (2.5). One live page results; nothing is written to a trashed page. |
| Notion page of part 1 never written (off, too short, no token) | Second end writes the page as for a normal call, over the whole call; the too-short rule counts part 1 + part 2 lines. |
| Offline at the second end | As today: Notion, server copy and Drive fail with their usual notices and retry paths (fill queue, sync sweep, Drive queue). The transcript and notes are local and complete. The rebuild entry ends when the runs return, failed or not, so Continue is not held back by being offline (2.5). |
| Recorder already running (a call is live) | No button (R1). |
| Signed out, two-factor setup required, or live tips closed by the plan | Continue is refused before anything is held, as a new call: the sign-in window with the `gate.title` reason, or `lock.callClosed` (F4.1). The call stays resumable until its window ends. |
| Previous tips engine still running | Button disabled ("Finishing the call…") until it exits (at most 25 s, then it is stopped). |
| Second end while part 1 notes or the part 1 Notion page write still run | The second-end chain waits for both (notes process ended, page write returned) and then rebuilds; it never runs the "no page" path while a part 1 page write is in flight. |
| Part 2 recorded 0 lines | No rebuild: part 1 notes and page stay; the held part 1 auto-add (tasks, HubSpot, risks, decisions) runs once from the call's `state/resumed-rebuilds.json` entry after 40 s (the part 2 engine writes the register at its end first; today's separate 40 s timer is not scheduled for this end); the marker stays in the file; part 1 `.named.md` stays (it is removed only at the first part 2 row, 2.3); the call stays resumable. An Up next start 0.4 s later removes `state/resumable-call.json`, which no longer holds the hold, so nothing runs twice. |
| The recorder refused `resume_file` or the Continue start failed | Failure notice (it answers the click); no rebuild; the held part 1 auto-add runs now, once, from the entry; the call stays resumable. |
| The offer ends (window passed, another call started, the call hidden or deleted, launch cleanup) while the part 1 auto-add is still held in `state/resumable-call.json` | Only possible before the continued part's recorder exit has moved the hold (2.7). The held auto-add runs once through the test-and-clear step before the file is removed; for a hidden or deleted call it is dropped, as `NotionAutoAdd.afterCall` does for a hidden call today (`NotionDecisions.swift:46`). |
| Continue pressed while the call's second-end rebuild is still pending | Not offered: the button shows "Finishing the call…" until the call's `state/resumed-rebuilds.json` entry is gone (step 3 done), so a part 3 never runs alongside the rebuild of part 2. |
| Part 1 page written, but its `notionURL` never reached `CallHistory` (app quit in between) | The second end first reads the `page_id` of `<stem>.notion-blocks.json` and, when present, runs the `--page --fill --resumed` path on it; only without a recorded page id does it take the no-page path. So `find_page` never finds the part 1 page and appends a second section and sub-page. |
| The app restarted during part 2 (orphan finish) | The orphan finish runs the second-end chain (it reads `resumed` from the status), never the normal one. It posts no `callEnded`, so it writes the whole call's recorded time and continue count into the call's history record itself and sends the server copy again 120 s later (fix round 5, T27). |
| The app restarted during a call never continued, then the call ended in the orphan finish | Not resumable: the call's request is not in memory after a restart, so the orphan finish of a normal call writes no `state/resumable-call.json` and no button shows (fix round 5: the safe choice, written down here instead of a state rebuilt from the status). |
| Part 1 had no transcript file | Not resumable (nothing to continue). |
| Part 1 has a file with 0 lines (header only) | Resumable. The marker follows the header. |
| Part 1 notes still being written at Continue | They finish; the second end rewrites them over the whole call. |
| Part 2 notes fail | Part 1 notes stay on disk and on the Notion page; the transcript sub-page is still replaced; the page is not set to "notes failed". |
| The call was moved to another project between parts | The offer follows the moved file (`callMoved`); part 2 writes to the new path. |
| The call was hidden or deleted from Home | Offer ends. |
| Part 1 had a recording, part 2 too | Two files; Drive names "...mp4" and "... (part 2).mp4". |
| Part 1 had no recording, part 2 has one | Drive name "... (part 2).mp4" (it is the recording of call part 2). |
| The PM stopped and started the recording during part 1 (two part 1 files), part 2 records | Part 1 files keep today's names ("...mp4", "... (part 2).mp4", already uploaded, never renamed); the part 2 file is "... (part 2, file 2).mp4" because "(part 2)" is taken in this call (2.9). |
| Speakers off in part 2 (or the speaker model fails) | The stale part 1 `.named.md` is removed when the first part 2 row is written, so the notes read the whole transcript (2.3). Part 1 names are not shown on part 2 rows. |
| App quit during part 2 | Same as a quit during any call (orphan finish); the second end chain runs on finish. |
| App quit or update during the second-end rebuild | The rebuild is recorded as pending at recorder exit and runs again at the next launch (2.5). |
| MeetingEndWatch during part 2 | Works as in part 1 (it watches the new part). |

## 1.8 Acceptance criteria (the page's lines, made testable)

- [ ] AC1. After End call, the menu bar panel and the call page of that call show Continue call.
- [ ] AC2. After MeetingEndWatch stops a call, the button is shown and no notice, banner, notification or sound comes from this feature.
- [ ] AC3. After a failed or stuck Up next switch the button is shown; after a successful switch it is not.
- [ ] AC4. The button is hidden 60 minutes after the end, and at once when any other call starts.
- [ ] AC5. After an app restart within 60 minutes the button is shown when `state/resumable-call.json` and the transcript are valid, hidden otherwise.
- [ ] AC6. Continue appends to the same transcript file: one header, one resume marker line with the time in the window language, then part 2 lines.
- [ ] AC7. The tips file and the per-call files continue (same paths); the tips window opens on the same call.
- [ ] AC8. No tip, card or answer is started by a part 1 line; the engine has part 1 lines in its history.
- [ ] AC9. At the second end there is one notes file, rebuilt over the whole transcript.
- [ ] AC10. The Notion meeting page is updated in place: one Pacenote section, one transcript sub-page with the whole transcript, Summary updated.
- [ ] AC11. Decisions, risks and tasks of part 1 are not added again at the second end (Notion, HubSpot, register).
- [ ] AC12. The server has one call for the whole conversation (the same server call id is updated), with the recorded duration (part 1 + part 2, without the gap), and every later sync (timer, launch sweep, notes rewrite) keeps that duration after `state/resumable-call.json` is gone.
- [ ] AC13. Analytics: one `call_started`, one `call_resumed` per continue, and `call_ended` of part 2 carries `resumed`.
- [ ] AC14. A part 2 recording is a separate file named "(part 2)" in Drive (by call part, also when part 1 had no recording), uploaded when upload is on.
- [ ] AC15. A normal call that is never continued gives a byte-identical transcript and the same Notion output as before.
- [ ] AC16. EN and UK texts exist for the button, its states and the marker; the docs (EN, UK) and CHANGELOG (Unreleased) say what Continue call does.
- [ ] AC17. Continue call starts the recorder and the tips engine on the same call: the start request is the stored part 1 request (the original `callRequest`) with the renamed title and the same project (`slug`, `project_dir`), call type, audience, brief and prep, Meeting Sheet, languages, participants, context and Sales settings; the only added key is `resume_file`. The same holds after an app restart (the request is read from `state/resumable-call.json`).

Page line to AC (numbered as the page's Acceptance criteria list): 1 (offer, 60 min, hidden while live or after
another start) AC1, AC4; 2 (same call, original callRequest) AC17; 3 (same file, marker, sidecars) AC6, AC7; 4 (part 1
as context only) AC8; 5 (one rebuild, page in place, no duplicates) AC9, AC10, AC11; 6 (one server call, analytics
resumed count) AC12, AC13; 7 (recording "(part 2)") AC14; 8 (End call, MeetingEndWatch, Up next, restart) AC1, AC2,
AC3, AC5; 9 (CHANGELOG and docs) AC16; 10 (tests) section 3. AC15 (a normal call is unchanged) is added by this spec.

## 1.9 Readings beyond the seven decisions (for the reviewer)

These follow from the decisions or from the code, but the decisions do not state them word for word:
- Up next (R7 vs R1): after a successful switch the next call has started, so the offer ends; the "after a switch to
  Up next" case holds when the next call did not start.
- R6 is read as: this feature posts nothing after any end; existing after-call notices stay as they are (for example
  the Notion "too short" result through `notify(notionResult)`, `CallEngine.swift:776`, or "Recording saved"). The
  page says "After an automatic stop by MeetingEndWatch: no notice or notification, only the button", which this
  reading meets; `MeetingEndWatch.stop` posts nothing itself, and its "Stopping in 5 s" notification comes before the
  stop and is removed by `hideAsk`. Settled.
- A held part 1 auto-add is never dropped (F4.7): Continue only moves it later.
- Consent is said or copied again at Continue when it is on (new participants may have joined).
- Analytics: one `call_started`, a `call_resumed` per continue, and one `call_ended` per part (minutes of that part),
  so totals over parts stay right and calls are counted by `call_started`.
- Server duration is the recorded time without the gap; Home keeps today's first-to-last-line span.
- Live timers during part 2 (menu bar, Home, call setup, meeting sheet, tips window) count from Continue
  (`resumed_at`), not from the part 1 start, so they never include the gap (2.9).
- "(part 2)" in decision 5 is read as the call part, not the number of recording files.
- The Continue button waits for the part 1 tips engine to exit (at most 25 s).
- Decision 3 on the page names the part 2 file "(part 2)" for the case "if part 1 had an audio or screen recording";
  this spec also names a part 2 recording "(part 2)" when part 1 had none (R5). The design is kept small (2.9) and
  covered by T21.

---

# Part 2. Implementation plan (Tech lead)

All line numbers are on `192e299`.

## 2.1 What the code does today

- **Start.** `CallEngine.start` (`app/Sources/LiveTips/CallEngine.swift:172-310`) logs `call_started`
  (`:173`, `:196`), resets the counters (`:229`, `:238-239`), writes `control/start.json` (`:209-214`) and starts
  `transcriber.py --from-control` (`:216-233`). Its 1 s poll adopts the prep (`:262`), starts the tips engine from the
  start of the file (`:264`), starts the recording and consent (`:266-270`), restarts a dead engine with
  `fromStart: false` (`:272-276`) and on recorder exit runs the after-call chain (`:277-305`).
- **Recorder file.** `recorder/src/transcriber.py:5376-5386` builds the file name from the start time
  (`<YYYY-MM-DD-HHMM>-<slug>.app.md` in `live/<date>-<slug>/`) and the sidecars from it. The header is built at
  `:5459-5476` and `Writer` (`:947-964`) opens the file in append mode and writes the header in its constructor;
  `Writer.marker` (`:996-1001`) writes `--- text HH:MM:SS ---`; `Writer.close` (`:1075-1084`) rewrites translated rows
  over the whole file (`_rewrite`, `:1039-1052`) and writes the footer (`:6236`). Row seqs come from
  `itertools.count(1)` (`:5628`), published as `row` events in `.timing.jsonl` (`:5624`).
- **Request safety.** `load_request` (`:5130-5160`) drops `REQUEST_BLOCKED` keys and `*_url` (`:5119`, `:5151-5154`).
- **Speakers.** `SpeakerTracker` (`:4218`) starts empty and writes `<stem>.speakers.json`; `finalize`
  (`:4911-4930`) rewrites `<stem>.named.md` from the whole transcript with this run's clusters only.
- **Tips engine.** `startSidecar(file:status:fromStart:)` (`CallEngine.swift:416-498`) passes `--from-start` or not
  (`:480`). `LiveRun.__init__` (`spikes/m0/livetips_m0/live.py:224-256`) without `from_start` skips the file
  (`skip_existing`, `:214-218`) and marks the skipped rows' seqs as read (`:231-242`); `engine.history` stays empty,
  `Engine.on_line` (`engine.py:921-940`) is the only way lines enter it.
- **After the call.** `writeToNotion` → `writeToNotionNow` (`CallEngine.swift:765-872`) starts the notes first
  (`writeCallNotes`, `:530-573`, which returns early when `<stem>.notes.md` exists, `:534`), then
  `wrapup_notion` without `--page`. `wrapup_notion.run` (`spikes/m0/livetips_m0/wrapup_notion.py:1035-1091`) then uses
  `find_page` (±20 min on the Date property, `:517-534`) and `write_to_page` (`:665-677`, always appends a new
  "Pacenote: summary (HH:MM)" section and a new transcript sub-page) or `create_page` (`:986-998`). With `--page` it
  calls `regenerate_page` (`:919-983`), which replaces the recorded section in place (block ids in
  `<stem>.notion-blocks.json`, `_owned_path` `:718`) and never touches the transcript sub-page. `transcript_page`
  (`:422-430`) returns the sub-page but its id is not stored.
- **Notes fill.** `fillNotionNotes` (`CallEngine.swift:612-634`) runs `wrapup_notion --page <url> --fill`; a failed fill
  stays in `state/notion-fills.json` (`NotionFillQueue`, `:593`) and is retried at launch (`:597-607`).
- **Auto-add.** `notionTasksAfterCall` (`:889-894`) runs `NotionAutoAdd.afterCall` 40 s later
  (`NotionDecisions.swift:45-54`): tasks (`NotionTasks.swift:304-313`: register items with empty `notionPage`),
  HubSpot tasks, risks and decisions (`decision_notion.py:252-256`, `risk_notion.py:47-50`: dedupe by
  `notion_links.get`, the key is the normalized exact text, `notion_links.py:31-35`).
- **Register.** The engine writes the call's commitments at its end (`commitments.record_call`, `commitments.py:346-363`);
  `same_slot` (`:97-102`) merges an item of the same call, owner and similar text.
- **Server copy.** `CallSyncService.start` observes `CallEngine.callEnded` and syncs 120 s later
  (`CallSyncService.swift:36-44`). The state is per transcript path (`CallSync.statePath`), `clientCallID` is derived
  from the device and the transcript path (`:309`) and the call is a `PUT /v1/calls/<clientCallID>` when its hash
  changes (`:336-337`). Duration is `rec.minutes` (first to last transcript line, `HomeData.swift:299`) (`:323`).
- **History.** `CallHistory.recordEnd` (`HomeData.swift:323-333`) updates a record of the same file in place.
- **Recording.** `CallRecorder.begin` (`CallRecorder.swift:244`) numbers parts per transcript (`nextPart`, `:133`,
  `:356-361`, file `<stem>.recording-<n>.mp4` from `RecordingFiles.partPath`, `RecordingCore.swift:109-112`);
  `DriveRecordings.fileName` (`DriveRecordings.swift:166-171`) already names part n "(part n)".
- **End watch.** `MeetingEndWatch.tick` keys a call by its tips file (`MeetingEndWatch.swift:52-53`); `stop()`
  (`:87-93`) calls `CallEngine.stop`.
- **Up next.** `performSwitch` / `finishSwitch` (`MenuBar.swift:1116-1150`) end the call and `launch` the next one
  (`:1037-1090`), which calls `CallEngine.start`.
- **Restart state.** `rememberLastCall` (`CallEngine.swift:506-512`) is written only inside the Notion path after its
  guards (`:797`) and holds five fields; `restoreLastCall` (`:514-525`).
- **Analytics.** `AnalyticsTracker.callStarted` / `callEnded` (`AnalyticsTracker.swift:319-346`); the event catalog is
  `rules/analytics.yaml:170-172` (props outside the catalog are dropped by `clean()`).

## 2.2 Data that must persist between part 1 and part 2

New file `state/resumable-call.json`, written by the app at every recorder exit it started in this run (before the
after-call chain; the orphan finish of a call never continued writes none, see 1.7), removed
at every call start that is not a Continue, when the window passes, when the call is hidden or deleted, and updated by
`callMoved`. A pure value type `ResumableCall` in `LiveTipsCore` (new `ResumableCallCore.swift`) holds it and the rules,
so CoreChecks can test them.

| Field | Source today | Why |
|---|---|---|
| `file` | `st.file ?? lastFile` (`CallEngine.swift:279`) | the transcript to continue (`resume_file`) |
| `ended_at` | recorder exit time | the 60 minute window |
| `end_reason` | `stop()` caller: `end_call`, `meeting_end`, `up_next`, `orphan` | R6 and analytics |
| `request` | `callRequest` (`:193`), with `renamed` applied to `title` | same call type, audience, languages, project, sales, participants, context |
| `api_allowed` | `start(apiAllowed:)` closure capture | the engine and the after-call chain need it after a restart |
| `project_config`, `project_root` | `:198-199` | Notion and engine |
| `call_id`, `live_event_id` | `currentCallID`, `liveEventID` | Up next and Home do not show the call twice |
| `parts` | list of `{started, ended, lines}` | cumulative lines (NotionGate, Home, nothing-recorded) and the recorded duration (copied to `CallHistory`, see below) |
| `tips_usd`, `tips` | `liveSpent`, `liveTips` | cumulative cost line (`lastCall`) |
| `resumed` | count of continues | analytics only (2.8: the server gets one call, no count) |
| `held_after_call` | true when Continue cancelled the part 1 auto-add timer or removed the call from `waitingForNotes`; written to this file **before** the timer is cancelled | lives here only from Continue to the continued part's recorder exit; at that exit it moves into the call's `state/resumed-rebuilds.json` entry and this file is rewritten with `false` (2.7) |
| `resumed_n` | the recorder's `status.resumed_n` (2.3) | the continue count the recorder accepted; `resumed`, the engine's `--context-until-marker` and the recording `callPart` all use it |

Kept where they already are (no copy): the Notion page URL in `CallHistory` (`notionURL`); the Pacenote section block ids
in `<stem>.notion-blocks.json`, **extended** with `transcript_pages` (every sub-page id this call created, the current
one last) and `footer` (2.6; `set_owned` keeps these keys, 2.6); the server call id and hashes in
the call's `CallSync` state (same transcript path gives the same `clientCallID`, so the same server call); the recording
part numbers in `<stem>.recording.json` (`RecordingMeta`); the decisions, risks and tasks written in `<stem>.notion.json`.

`state/resumable-call.json` is short-lived (removed at the next start and after 60 minutes), so nothing that a later
sync, a relaunch or Home needs may live only there. Durable copies kept with the call:
- **Recorded duration.** `CallHistory.Record` (`HomeData.swift:288-301`) gets `recordedSeconds: Double?` and
  `resumed: Int?` (both optional, old `history.json` decodes as today). `recordEnd` (`:323-333`) gets them as
  arguments on a resumed call: `recordedSeconds` is the sum of the part lengths (each part from its start to its end,
  from `ResumableCall.parts` plus the part just ended), `resumed` the continue count. A normal call leaves both nil.
- **Pending rebuild.** `state/resumed-rebuilds.json` (one entry per transcript: the `ResumableCall` snapshot of 2.5,
  `held_after_call`, the kind (`rebuild`, `held_only_delayed` for a 0-line part, `held_only_now` for a refused or failed
  start) and the next step to run) is written at the recorder exit of every continued part, before step 0 of 2.5 and
  **before** `state/resumable-call.json` is rewritten with `held_after_call: false` (2.7). For a 0-line part or a
  refused or failed start the entry is written only when `held_after_call` was true. The entry is removed when its
  auto-add step has run. At launch, entries younger than 24 hours resume from their step (the fill queue entry of step 2
  covers the page as today); older ones are dropped with a log line (their held auto-add still runs once through the
  test-and-clear step, 2.7, so a hold is never lost by age).

`state/last-notion-call.json` keeps its role (Send last call to Notion) and is not read or written by Continue:
`resumable-call.json` always carries the project config and the title (renamed applied), so no fallback is needed, and
calling `rememberLastCall` at every recorder exit would change Send last call to Notion for calls never continued
(AC15). (Fix round 5: the earlier text asked for both; the code does neither, on purpose.)

## 2.3 Recorder `resume_file` contract (`recorder/src/transcriber.py`)

Request key `resume_file` (absolute path). Accepted only when all hold, else the recorder logs
`resume_file refused (<why>)` and exits with status `error` and `errors: ["resume refused: <why>"]` (it never falls back
to a new file silently, the app shows the failure notice):
- the path resolves (no symlink escape) to a file inside `<project_dir>/live/` (the same `project_dir` of the request);
- the name ends with `<stem_suffix>.md` of this request (`.app.md` from the app) and is not a sidecar (`.named.md`,
  `.notes.md`, anything in `.work/`);
- the file exists and starts with `# Live transcript:` (EN header) or the UK header line.

Then:
- `out = resume_file`; the sidecars come from `call_layout.sidecar_of(out, ...)` as today (same paths).
- `started` for the file name is not used; `status.started_at` is the original start read from the header
  (`- Start:` / `- Початок:`), `status.resumed_at` is now, `status.resumed = true`, `status.resumed_n` the count of
  this continue (2.4: the number of `resumed` events already in `.timing.jsonl` plus 1).
- The `Writer` gets `header = ""`. The marker (text `L("дзвінок продовжено", "call continued")`, same form as
  `Writer.marker`) and the `resumed` event in `.timing.jsonl` are appended **before the first status with `file` is
  written** (`:5409`), not when the `Writer` is made (`:5459-5476`), so an engine that sees the file also sees the
  marker (2.4).
- **Language first.** `L()` reads `UI["lang"]` (`transcriber.py:1676`), which today is set only at `:5458`, after the
  status at `:5409` and after Whisper loads. The `UI["lang"]` line moves up, before the marker is written (a pure
  function of `cfg["ui_lang"]`, so moving it changes nothing for a normal call); without the move the marker comes out
  in the default language (UK) for an EN window. T6 checks both languages. Since `Writer.marker` writes
  `--- text HH:MM:SS ---\n`, the line matches the existing service line form that the transcript readers and
  `transcript_blocks` (`wrapup_notion.py:397-419`) already treat as a marker. A blank line goes before it so the part 1
  footer and the marker are separate lines.
- Row seqs continue: `line_seq = itertools.count(last_seq + 1)` where `last_seq` is the largest `seq` in the existing
  `.timing.jsonl` (0 when none). Without it part 2 row 1 reuses part 1 seq 1, which the engine already marked as read
  (`live.py:242`) and would skip.
- Speakers: `SpeakerTracker` loads the existing `<stem>.speakers.json` (names, sides, overrides, merges) as known
  clusters with no voice prints, and numbers new clusters after the largest `S<n>` of part 1; the voice library still
  names a known voice. `finalize` then names part 1 and part 2 rows. Without this part 1 names are lost from
  `.named.md` and part 2's `S1` can be another person.
- Stale `.named.md`: on an accepted `resume_file` the recorder deletes `<stem>.named.md` just before it writes the
  first part 2 row, whatever the speakers setting (not at resume: a part 2 with 0 lines keeps the part 1 file, which
  still matches the transcript). `make_notes` reads `.named.md` whenever it exists (`callnotes.py:590-592`), and the
  part 2 run rewrites it only when it built a `SpeakerTracker` (`transcriber.py:5479`, only when `status["speakers"]`
  is `"loading"`) and `finalize` found clusters (`:4922-4923` returns without writing otherwise). Deleting it first
  means the file is either rewritten over both parts or absent, so the notes fall back to the whole transcript and
  never silently cover part 1 only. The cost: with speakers off in part 2, part 1 names are not in the notes (the
  transcript has the raw labels), which is the same as a call recorded with speakers off.
- The translation rewrite in `close()` reads the whole file but replaces only rows recorded in `self.replaced` (this
  run's rows), matched by row text and occurrence. A part 2 row cannot be byte-identical to a part 1 row: every row
  starts with its wall-clock second and part 2 starts after part 1 ended. No change needed.
- Everything else (standby, mute, pause, prompter) behaves as a normal start.
- **Inbox from its size (fix round 2).** `.inbox.jsonl` continues too and keeps everything part 1's window wrote. A
  normal start reads it from byte 0; on resume `begin_resume` takes its size before the first status (and before the
  window is launched), and the recorder's inbox poll (`read_inbox`) starts there. Without it part 1's pause and resume,
  language and mic switches, SOS and Start were applied again in part 2 (service lines after the marker, a part 1 that
  ended paused started part 2 paused). Part 1's line edits were applied at part 1's close, so nothing is lost. A
  language or mic switch made in part 1 does not carry into part 2: part 2 starts from the call's start request, as a
  normal start does, and the PM switches again in the window if needed (a choice, kept simple on purpose). The app
  writes nothing to the inbox before it spawns the recorder. T25 checks it.

App side (`CallEngine.start`, `:209-214`): `req["resume_file"] = file` only on Continue.

## 2.4 Engine context-only mode (`spikes/m0/livetips_m0/live.py`, `engine.py`)

New flag `--context-prior` (LiveRun `context_prior=True`), passed by `startSidecar` **only from `CallEngine.resume`**
(the first engine of a Continue). The dead-engine restart at `CallEngine.swift:272-276` keeps today's behavior (empty
history, file size boundary): giving it context with empty `tipped_lines` and `sit_asks_tipped` could tip again a
question tipped just before the crash, which today's restart cannot do. A dead engine restarted **during part 2**
also gets no context (same rule; part 2 is then tipped like any restarted call).
- after the boundary is set (below), the rows before it are parsed with `parse_line` and appended to `eng.history`
  through a new `Engine.add_context(lines)` that takes the lock and appends, with no `_every_fifth_line`, no detector,
  no situation, no wrap and no tip route (`engine.py:921-940` is not called);
- `add_context` also sets `sit_last_line = k-1` (today `-1`, `engine.py:838`) and a new `context_until = k-1`. Without
  it the first situation round sends all of part 1 as `new` (`_situation_round`, `:2575-2577`: every history line with
  an id above `sit_last_line`) and `_apply_situation` (`:2588-2600`) runs primer, asks, commitments, risks and
  conflicts on part 1 speech. With it the first round's `new` holds part 2 lines only and part 1 goes in the context
  part of the request (the last 12 lines, `:2580`), which also avoids one large request at the start of part 2;
- one guard on the paths that carry a `Line`: `_ask_line` (`:2732-2744`) returns `None` when
  `line.line_id <= context_until` (this also stops the deep search and proactive answer that `_asks_to_tips` starts
  from it, `:2724-2730`); and `_submit_tip` (`:1213-1221`), which every tip route passes (it already drops a line in
  `tipped_lines` with outcome `dup_line`), drops a line at or below `context_until` the same way with outcome
  `context_line`. `_maybe_primer` (`:2285`) is only ever called with `new[-1]`, a part 2 line, and goes through
  `_run_tip` directly (`_run_primer`), so the line guard does not apply to it; its topic is kept from repeating part 1
  by the seeded topics below;
- the card paths that carry no line id are kept from repeating part 1 by seeding their "shown" sets from the part 1
  tips file at start (the same `.tips.jsonl`, read once): `risks_shown` from `kind: "risk"` cards (key = the gist
  without the "Risk: "/"Ризик: " prefix, first 60 chars, lowercased, as `_risk_cards` builds it, `:2945`, `:2954`),
  `commit_proposed` from `kind: "commitment_done"` cards (their `id`, `commitment_card`, `:678-682`),
  `conflicts_shown` from `kind: "decision_conflict"` cards (the card holds the title only inside its gist
  "DD.MM decided: <title> (who)", `:184-192`; step 4 either adds a `title` field to the card or parses the gist;
  to verify in step 4), `cd_primer_topics` from the primer tips (route `primer` with its `topic`; the field that
  carries the topic in the written tip is to verify in step 4). In addition `_risk_cards` (`:2941-2954`) skips a risk
  whose source time `r["t"]` is at or before the time of the last context line; a risk without `t` is not skipped by
  this rule (it falls back to the seeded set). A part 1 risk that never got a card (the PM said it, `:2949`) may still
  be told again only if the model reports it with a part 2 time, which is then new speech;
- to verify in step 4 (not read for this plan: `parse_line`, `read_lines`, `feed`): the exact shape of `Line` built
  from a row; the rule below is the target;
- line ids: `parse_line(raw, self.n, ...)` runs before `self.n += 1` (`live.py:324`, `:375`), so a run numbers lines
  from 0. Context lines get ids `0..k-1` (the ids a `--from-start` run would give) and `LiveRun.n` starts at `k`, so the
  first part 2 line gets id `k`; `h.line_id <= line.line_id` comparisons (`engine.py:1015`, `:1587`) keep part 1 before
  part 2; `t_s` is the row time, so the 120 s windows (`:1644`) see part 1 as old;
- the context boundary for the first engine of a Continue (`startSidecar` passes `--context-until-marker` only from
  `CallEngine.resume`) is the last `--- call continued HH:MM:SS ---` marker (EN or UK) in the file, not the file size
  when the engine attaches: rows before the marker are context, rows after it are live even if they were written
  before the engine started (the recorder writes the status with the file before Whisper loads,
  `transcriber.py:5409`, so this is rare, but the marker makes it exact).
  **The marker must exist before the engine can look for it.** Today the status with `file` is written at
  `transcriber.py:5409` and the `Writer` (which would write the marker) is built later (`:5459-5476`). So on an
  accepted `resume_file` the recorder appends the marker line to the transcript and a
  `{"event": "resumed", "n": <n>, "after_seq": <last_seq>}` line to `.timing.jsonl` **before** it writes
  that first status (the `Writer` is then built with `header = ""` and writes no second marker, 2.3). **The recorder
  owns the count:** `n` is the number of `resumed` events already in `.timing.jsonl` plus 1, and the first status
  carries it as `status.resumed_n`. The app starts the engine from its poll only once the status has `file`, so it
  reads `resumed_n` from that same status and passes `--context-until-marker <resumed_n>` (1 for part 2, 2 for part 3);
  it also sets its `resumed` count (analytics, `callPart`, 2.2) from it. A refused resume or a failed start writes no
  marker and no `resumed_n`, so it never moves the count and no engine waits for a marker that never comes. The
  engine waits, as
  `wait_for` does for the file (`live.py:205-211`), until the transcript holds the n-th marker line and
  `.timing.jsonl` holds the `resumed` event with that `n`; it never takes an earlier part's marker (a part 3 engine
  that saw only part 2's marker would treat part 2 as live).
  The boundary moves **both** tails, not only the transcript: `t_md.pos` is the byte just after the n-th marker line,
  `rows_seen` counts the rows before it, and `t_tm.pos` is the byte just after the n-th `resumed` event (not after the
  last part 1 `row` event: part 1 events such as `translated` written at close can follow the last row event, and
  reading them as live is the mismatch `live.py:239-241` warns about). The seqs marked as read are those of the row
  events before that anchor (`skipped_seqs`, `live.py:290-307`, up to the anchor offset). Today `skip_existing`
  (`live.py:214-218`, `:232`) puts the timing tail at file size, so the `row` events of part 2 rows written before the
  engine attached would be lost and those rows would wait for a seq. A dead-engine restart keeps the file size as the
  boundary, as today;
- the brief, cards and facts reload as today (same sidecars);
- **situation and Sales state are seeded from the part 1 tips file** (the same single read of `.tips.jsonl` as the
  shown sets above), only with `--context-prior`. Today a new engine starts with `situation = None` (so the first
  round sends `PREVIOUS STATE: {}`, `engine.py:2627`, and the published picture drops part 1's On me and asks) and
  `_setup_sales` builds a fresh `SalesTracker` (`engine.py:883`) with an empty `fired` set (`sales.py:182`) and an
  empty deal. `_sales_step` (`engine.py:2698-2709`) then fires again, in part 2, every once-per-call Sales tip of part
  1: `qualify` and `stakeholder` once `elapsed_s` passes 40% of the planned time (`sales.py:324`, `:370`; `elapsed_s`
  is counted from the new engine's `t_started`, `engine.py:859`), and objection, signal, competitor and `price_limit`
  tips whenever the model reports a part 1 item from the context lines. Seeding:
  - `SalesTracker.fired` gets the `uid` of every part 1 tip with a `sales` key (`_tip`, `sales.py:304-309`: the uid is
    `sales-<kind>-<key>`), so no part 1 Sales tip fires again; a new key (a criterion first reached in part 2) still
    fires once;
  - the deal state comes from the last `kind: "deal"` record (`item()`, `sales.py:285-293`): `criteria[]` mapped back
    to `self.deal` by `key` (`state`, `what`, `quote`, `t`), and `objections`, `next_step`, `signals`, `competitors`,
    `price_talk`, `limit_breach`, `stakeholders`, `mutual_plan`, `stage`, `stage_crm` as they are. `item()` does not
    carry `pm_fixed`, so step 4 adds `pm_fixed: [keys]` to the record (an added key, the Deal tab ignores unknown
    keys; to verify in step 4) and restores `pm_fixed` from it; a part 1 record without it restores no PM fix (the
    criteria state is still restored, but the model may move a fixed criterion again);
  - the recorded seconds of the earlier parts (`ResumableCall.parts`, passed as `--prior-seconds`) are added to the
    `elapsed_s` that `_sales_step` passes to `sales.tips` (`engine.py:2706`, the only reader of `t_started` besides
    its set at `:859`); `t_started` itself is not moved. So the 40% rule means the same as in part 1. Note that
    qualify asks only the first unknown criterion in focus order and stops there even when that tip already fired
    (`sales.py:327-336`), as today;
  - `eng.situation` comes from the last `kind: "situation"` record with the envelope keys removed (`schema_version`,
    `engine`, `kind`, `t`, `at`, as `_publish_situation` adds them, `engine.py:2694`), so `changed` (`:2690`) compares
    like with like and the first round's `PREVIOUS STATE` is part 1's picture. `sit_asks_tipped` is seeded with the
    `(t, what[:40])` keys of that record's `asks`; an ask the model carries over from it is also stopped by the
    `context_until` line guard in `_ask_line` (it finds the line by `t` in history, a part 1 line, `:2732-2744`);
  - a dead-engine restart gets none of this seeding (the same rule as the context, above): it keeps today's behavior.
- the agenda is restored from the tips file only as far as it is today on a restart; no new card is fired for a part 1
  line.

## 2.5 Second end: rebuild once (app)

New `CallEngine.afterResumedEnd(file:)`, called from the recorder-exit block (`:277-305`) instead of the three calls
at `:301-305` when the call was continued (`resumed > 0`), and from `finishOrphan` (`:956-991`) when the status file
says `resumed: true` (the orphan path today runs the normal chain at `:984-988`, which would append a second section).
Not called when part 2 has 0 lines or the recorder refused the resume (1.7); in those cases the planner returns one
step, the held part 1 auto-add (from a `held_only_*` entry, 2.2), when `held_after_call` is set, and nothing otherwise
(2.7). For a continued part the recorder-exit block schedules none of today's three calls at `:301-305`, so today's
40 s timer never runs next to the entry's auto-add.

**The chain works on a snapshot, never on `CallEngine`'s live fields.** At recorder exit the app builds the
`ResumableCall` value of this call (request with the renamed title, `project_config`, `project_root`, `api_allowed`,
parts, totals) and passes it as `afterResumedEnd(call: ResumableCall)`. The chain can take minutes (step 0 waits for
part 1 work), while an Up next switch starts the next call 0.4 s after the recorder exits (`finishSwitch`,
`MenuBar.swift:1144`) and `start()` replaces `callRequest`, `projectConfig` and `renamed` (`CallEngine.swift:193-199`,
`:238`) and `launch` removes `state/resumable-call.json`. So:
- `writeToNotionNow` (`:787-815`) is split: a new `writeToNotion(file:lines:call:)` takes a `CallContext`
  (request, project config, project root, title, api allowed) and reads nothing from `CallEngine`'s fields; today's
  `writeToNotion(file:lines:)` builds that context from the live fields and calls it, so a normal call is unchanged.
- `rememberLastCall`, the notes rewrite (step 1), the page fallbacks (step 2), auto-add (step 3) and the judge (step 4)
  all take their settings from the snapshot.
- The snapshot is also what `state/resumed-rebuilds.json` stores (2.2), so a relaunch resumes with the same settings.

0. **Wait for part 1 work.** Before step 1 the chain waits until `CallEngine.notesInWork` no longer holds the call's
   notes (`:645`; `rewriteCallNotes` refuses while they are in work, `:701`) and no part 1 `wrapup_notion` run of this
   call is in flight (a new per-file set like `notionFills`, `:588`, also covering `writeToNotionNow`). Only then is
   `notionURL` read, so a part 1 page that is still being written is never followed by a second page.
1. **Notes.** Run callnotes with `--rewrite` over the whole transcript (the path of `rewriteCallNotes`, `:695-753`,
   with `syncNotion: false`). Read for this plan: `make_notes` reads `<stem>.named.md` when it exists, else the
   transcript (`callnotes.py:590-592`; the resumed recorder deleted the part 1 `.named.md` and `finalize` rewrote it
   over both parts or left it absent, 2.3, so it is never part 1 only), writes the
   notes file only after every step ran (`:619-620`, an exception before it returns `ok: false` from `main`,
   `:643-648`, so the part 1 notes stay), and `_register_tasks(..., rewrite=True)` (`:525-533`) records the notes' items
   through `record_notes`; an item of this call that the register already holds is not added again, because
   `_CallRecord.add` skips any item with the same id or the same slot (`same_slot`: same call, owner and similar text,
   `commitments.py:312-317`, `:97-102`); `migrate_owners` only moves owners and is not what prevents duplicates. To verify in step 8: that `--rewrite` also works when no notes file exists yet
   (part 1 notes failed).
2. **Notion page.** On notes done (or failed): the page is the call's `notionURL` in `CallHistory`, else the
   `page_id` recorded in `<stem>.notion-blocks.json` (a part 1 page whose URL never reached `CallHistory` because the
   app quit in between, 1.7). When there is a page, run
   `wrapup_notion --page <url> --fill --resumed` (the `fillNotionNotes` path, `:612-634`, plus the new flag). The fill queue (`state/notion-fills.json`) is a plain
   list of transcript paths, so it carries no flag: a fill of a transcript that holds a resume marker always runs with
   `--resumed` (`ResumableCall.isContinued`), which makes a relaunch retry the same mode (Dev step, fix round 0). With no page, run
   `writeToNotion(file:lines:call: snapshot)` with the cumulative lines. If the page is gone, wrapup answers
   `{"ok": false, "code": "page_gone"}` (2.6); today a 404 never reaches the "not found" raise at
   `wrapup_notion.py:1070-1071`, because `http()` (`:47-49`) raises `"GET /pages/x -> 404: ..."` first, and a trashed
   page comes back as 200. The `fillNotionNotes` callback (`CallEngine.swift:612-634`) today looks only at `ok` and keeps
   the queue entry; it gets a branch: on `code == "page_gone"` it removes the fill queue entry, clears the call's
   `notionURL` in `CallHistory` and runs `writeToNotion(file:lines:call: snapshot)` once (find by date, else create).
   Any other failure keeps today's retry. The pure planner (`ResumableCall.afterEndSteps`) has the matching step so
   CoreChecks can test it.
3. **Auto-add** (`NotionAutoAdd.afterCall`), once, after the page (decisions use its URL as source), through the
   test-and-clear release of 2.7. It runs no earlier than 40 s after the part's end (the entry's `at`): the part's tips engine
   writes the register when it exits, up to 25 s after the recorder, which is what today's 40 s delay waits for; with a
   fast or failed notes step the add would otherwise miss part 2 items (Dev step, fix round 0).
4. **Judge** (`runJudge`) over the whole call, as today.
5. **Server copy** via `CallEngine.callEnded` (unchanged observer, 120 s), and the Drive upload of part 2
   (`CallRecorder.callEnded`, unchanged).

`writeCallNotes`' early return at `:534` stays for normal calls (AC15). Each step that finishes updates the call's
entry in `state/resumed-rebuilds.json`; step 3 done removes it (2.2). A step is done when its run returns, ok or not:
a failed notes rewrite keeps the part 1 notes (1.7), and a failed or offline page run (step 2) leaves its retry to the
fill queue entry (or the no-page path's usual notice) as today, so step 3 still runs and the entry still goes. The
entry, and with it the disabled "Finishing the call…" state, therefore lasts only as long as the runs take, never the
whole window because Notion is offline.

## 2.6 Wrapup replace mode (`spikes/m0/livetips_m0/wrapup_notion.py`)

New flag `--resumed`, valid only with `--page`:
- the page check: with `--resumed`, the `GET /pages/<id>` at `:1069` is wrapped: a `RuntimeError` whose text has
  ` -> 404:` or `object_not_found`, a page without `id`, or a page with `in_trash` or `archived` true (Notion returns a
  trashed page as 200; not run against the live API in this step) gives `res["code"] = "page_gone"`, `ok: false`, and
  nothing is written. Without `--resumed` today's behavior stays (AC15);
- the section: `regenerate_page` as today (replaces the recorded blocks in place, keeps the PM's blocks, renames the
  heading to the page language);
- **the block record keeps keys it does not own.** Today `set_owned` (`:741-751`) writes a fresh body of `page_id`,
  `ids` and `legacy`, and it is called by the first write (`_record_first_write`, `:754-760`), by Regenerate (`:897`)
  and at the end of `regenerate_page` (`:974`). Every part 1 notes fill (`--page --fill`), every Regenerate by the PM
  and the section step of the same `--resumed` run (which comes before `replace_transcript`) would erase the new
  `transcript_pages` and `footer` keys. Change: `set_owned` reads the current body and, **only when its `page_id`
  is the same page**, carries over every key other than `page_id`, `ids` and `legacy`; `legacy` keeps today's rule
  (dropped when not passed); a body of another page is not carried over (a page change starts a fresh record). Reading
  a broken file carries nothing over (as today's readers treat it). `read_owned` and `read_legacy` are unchanged;
- the transcript sub-page, new function `replace_transcript(page_id, title, plain, md)`. A meeting page can hold the
  sections and sub-pages of **several calls** (`write_to_page`, `:665-677`, appends one per call, for example after End
  and restart, 1.2), and the sub-page title does not identify the call (`tr_app` + " · " + the call title, `:675`;
  `transcript` + " · " + the page name, `:996`; two parts of one meeting often share the title). So the sub-pages this
  call may trash are only those it can prove are its own:
  1. this call's sub-pages: every id in `transcript_pages` of `<stem>.notion-blocks.json` (for this `page_id`) that
     is still a non-trashed `child_page` of the page. A page of an older version without the key: the first
     `child_page` after the last top-level block whose id is in this call's recorded `ids` (`read_owned` returns a
     set, `:722-728`, so the position comes from the page's children order), and not by `_generated_section` (which takes the last section on the page, `:696-715`, possibly another
     call's), whose title starts with `TXT[*]["transcript"]` or `TXT[*]["tr_app"]` (both languages). With neither a
     record nor this call's section on the page, nothing is trashed;
  2. create a new sub-page with the whole transcript (`transcript_page`, `:422-430`: one POST with the first 90 blocks,
     then appends of 90) and append its id to `transcript_pages` at once (before any trash), then move every sub-page
     found in 1 to the trash (`PATCH /pages/<id> {"in_trash": true}`, one request each) and remove each trashed id
     from the list. New first, trash after: a failure in between leaves the stray id in the list, and the next run
     trashes every listed id except the one it just created, so the page converges to exactly one sub-page of this
     call; a sub-page of another call is never touched;
  3. the API places a new child page at the end of the page, after the footer; the footer blocks (`footer_blocks`,
     `:219-222`, two blocks) are deleted and appended again after the new sub-page. Their ids are not recorded today
     (`add_footer` drops the append result), so they are found by shape: a `divider` directly followed by a gray
     paragraph whose text starts with the footer text of either language (`TXT[*]` footer key), the last such pair on
     the page. `add_footer` also records the two ids in `<stem>.notion-blocks.json` (`footer` key) from now on, and the
     id wins when present. Order after the move: section, transcript heading, PM blocks that were before the old
     footer, PM blocks that were after the old footer (not moved), new sub-page, footer. The only order claimed and
     tested is that the new sub-page comes after the section and the footer is last;
  4. not found (step 1): the same create, nothing to trash.
  Chosen over replacing the old sub-page's content in place: that needs one DELETE per transcript row (about 600 for a
  one-hour call, minutes at Notion's rate limit) with no record of where a failed run stopped. Cost of the choice: the
  sub-page id changes, so a link someone copied to the old sub-page leads to the trash;
- `write_to_page` and `create_page` record the sub-page id they create (`transcript_pages: [id]` added to the record
  right after their `transcript_page` call, `:675`, `:996`; the record itself is first written by
  `_record_first_write`, `:674`, `:995`; `read_owned` ignores unknown keys), so part 1 pages written after this
  change are found by id, and the carry-over above keeps the key through fills and Regenerate;
- `--fill` without notes and with `--resumed`: the section is left as it is (part 1 notes stay), only the transcript is
  replaced; the result says `notes: failed`.
- Never calls `find_page`, `write_to_page` or `create_page` with `--page`.

## 2.7 No duplicate decisions, risks and tasks

- **Decisions and risks** (`decision_notion.write_one`, `risk_notion.write_one`): before creating, compare the title
  with every entry of the same kind in this call's `<stem>.notion.json` using `commitments.similar` (word share 0.6,
  `commitments.py:56`) on `notion_links.norm` text; a match is `existing: True` and the link gets the new text as an
  alias key (so a third run matches exactly). Only for `--from-call` of a continued call (the transcript has a resume
  marker), and only against the entries recorded before this run started (`notion_links.continued_keys`): a normal
  call, a click on one decision and two different items of the same run keep today's exact rule (fix round 1: the
  first version matched on every call, so two different decisions of a normal call that share most words gave one
  page, against AC15). Fix round 3: each part 1 page is taken once per run (`notion_links.continued_pool`): an exact
  text of this run's list takes its page first, and a page a similar text took (with all its alias keys) leaves the
  pool. Before, the rebuilt list "Use Stripe for EU payments" (part 1, again) plus "Use Stripe for US payments" (new
  in part 2) matched both to the part 1 page, so the new decision was never added. Tests:
  `test_one_part1_item_is_taken_once`, `test_a_reworded_part1_item_is_taken_by_one_item_only`.
- **Tasks** (Notion and HubSpot): items come from the register; the rewrite (2.5 step 1) and the engine's part 2
  `record_call` both go through `_CallRecord.add`, which skips an item of the same call, owner and similar text
  (`same_slot`, `commitments.py:317`), so a reworded part 1 item is not added again. An item that already has
  `notionPage` or `crmTask` is skipped as today (`NotionTasks.swift:310`).
- **Part 1 auto-add held**: Continue first writes `held_after_call: true` to `state/resumable-call.json`, then cancels
  the 40 s timer of part 1 when it has not fired yet (a `DispatchWorkItem` kept on `CallEngine`, `:890`). Continue also
  removes this transcript from `NotionAutoAdd.waitingForNotes` (`NotionDecisions.swift:51-61`, private today: a new
  `NotionAutoAdd.cancelWaiting(file:)`; it holds calls whose decisions wait for their notes, sent by `notesDone`), so
  part 1 notes finishing during part 2 send nothing; `held_after_call` covers them too.
  **One owner at a time.** The hold is in exactly one file at any moment:
  - from Continue to the continued part's recorder exit: `state/resumable-call.json` (`held_after_call: true`);
  - at that recorder exit (also from `finishOrphan`, and from the failure handler of a Continue start that never
    launched the recorder), in this order: (1) write the call's `state/resumed-rebuilds.json`
    entry with `held_after_call` copied from the state file (a `rebuild` entry always; a `held_only_delayed` or
    `held_only_now` entry only when the flag was true); (2) rewrite `state/resumable-call.json` with
    `held_after_call: false`. A crash between (1) and (2) leaves the flag in both files; the test-and-clear below still
    runs the add once.
  **The entry owns it.** When the call has an entry in `state/resumed-rebuilds.json`, only the entry's own step runs the
  add; `onRemove` and the F6 cleanup then only clear the flag in `state/resumable-call.json` and run nothing (this is
  the crash case between (1) and (2): the flag in both files, and the run must come after the rebuild, never before).
  **Test-and-clear.** Every release goes through one function on the main queue, `ResumableCall.takeAutoAdd(file:by:)`:
  a caller other than the entry's step gets false whenever an entry exists; otherwise it removes the auto-add step from
  the entry (or clears the flag in `state/resumable-call.json`), writes the file atomically, and returns true only to
  the first caller. Only a
  caller that got true runs `NotionAutoAdd.afterCall(file:)` (which parks the decisions again in `waitingForNotes`
  when the notes are still in work, `:51-53`, so nothing new is needed for that case). The release runs at:
  - a `rebuild` entry: step 3 of the rebuild (2.5), once, covering part 1 (held) and part 2 items in one run;
  - a `held_only_delayed` entry (part 2 with 0 lines): 40 s after the exit, because the part 2 engine writes the
    register at its end, which is what today's delay waits for (`NotionDecisions.swift:44`); today's own 40 s timer
    (`CallEngine.swift:890`) is not scheduled for a continued part;
  - a `held_only_now` entry (refused resume, failed Continue start): at once, no engine ran;
  - `ResumableCall.onRemove` (another call starts, the window passes, the F6 cleanup) only while the flag is still in
    `state/resumable-call.json`, which after the exit it no longer is. (fix round 9) The window passing and the F6
    cleanup never remove the state while a continued part is open (`ResumableCall.mayRemove`, F6): for them the flag
    is in the state only before Continue starts a part; another start still removes it. So an Up next start 0.4 s after part 2 ends
    (`finishSwitch`, `MenuBar.swift:1144`) removes the state file and runs nothing; the entry's step runs the add once.
    A hidden or deleted call drops the hold without running it (`afterCall` already returns for a hidden call, `:46`;
    a deleted call has no transcript).
  At launch the entries of `state/resumed-rebuilds.json` resume before the F6 cleanup of `state/resumable-call.json`,
  and both go through `takeAutoAdd`, so the two paths give one run, the entry's, after the rebuild.
  **One writer at the exit.** `state/resumable-call.json` and the entry are written only by the recorder-exit block of
  `CallEngine` (and `finishOrphan`, and the Continue failure handler); the MenuBar `callEnded` observer only reads the
  state (2.10), so no second writer can put the flag back after (2). The pure planner (`ResumableCall.afterEndSteps`,
  `ResumableCall.onRemove` and `takeAutoAdd` over in-memory state) returns the auto-add step in each of these cases, so
  CoreChecks test them (T20b).

## 2.8 CallSyncService and analytics

- Server: no new call. Same transcript path, same `clientCallID` (`CallSyncService.swift:309`: it is set once and
  stored in the call's sync state, so the second sync reuses it even if derivation ever changed), so the second sync is
  a `PUT` of the same call with the new hash (`:336-337`). The only change: at `:323` the duration is
  `rec.recordedSeconds` from the call's `CallHistory` record (2.2) when it is set, else today's `rec.minutes`. It is
  read from the durable record on every sync (the 120 s timer, the launch sweep, `rewriteCallNotes` at
  `CallEngine.swift:746`), never from `state/resumable-call.json`, so a sync after that file is gone sends the same
  duration and the hash does not change because of it.
  The resumed count is not sent to the server (decision 2 puts it on analytics; no server contract change).
- Analytics (`AnalyticsTracker.swift:319-346`, `rules/analytics.yaml:170-172`):
  - Continue sends no `call_started`; it sends a new `call_resumed {n: count, gap_min: minutes, end_reason: code}`
    when the first status with `resumed_n` arrives (`n` is that value); a refused resume or a failed start logs none;
  - `call_ended` of each part keeps `minutes` of that part only (so the sum over parts is the call's recorded time) and
    gets `resumed: count` (0 omitted) on parts 2 and later;
  - the call's org (`callOrg`) is kept for part 2; a new `AnalyticsTracker.callResumed(n:gapMin:reason:)` resets
    `callCounts` and the `first_tip` timer as `callStarted` does (`:324`), but keeps `seenTips`, so part 2's
    `call_ended.tips` counts part 2 tips only and part 1 tips replayed from the tips file are not counted again;
  - catalog lines added in `rules/analytics.yaml` (`call_resumed`, `call_ended.resumed`, and the closed list
    `call_resumed.end_reason: [end_call, meeting_end, up_next, orphan]` that every `code` parameter needs); `rules/generated/` is
    regenerated by its tool, never edited by hand.
- `UsageLog`: `call_resumed` with the count only; `rules/usage.yaml` gets the line `call_resumed: [n]` next to
  `call_ended` (`:17`).
- Quality: `rules/quality.yaml:24` says `tips_shown` equals `call_ended.tips`. The tips file holds both parts while
  part 2's `call_ended.tips` counts part 2 only, so the comment and the check become: `tips_shown` equals the sum of
  `call_ended.tips` over the call's parts.

## 2.9 `CallEngine.start` on Continue: each side effect

New entry `CallEngine.resume(_ r: ResumableCall, onReady:)` that calls a shared start body with `resume: r`:

| Side effect | Normal start | Continue |
|---|---|---|
| `call_started` (`:173`, `:196`) | yes | no (`call_resumed`) |
| `currentCallID`, `liveEventID` | from the model | from `r` |
| `callRequest`, `projectConfig`, `projectRoot` | request | `r.startRequest()` (below), `r.project_config`, `r.project_root` |
| `resume_file` in `start.json` | no | yes |
| counters `liveSpent`, `liveTips` | 0 | 0 for part 2 (the poll at `:258-259` keeps the maximum of the engine's per-run values, and the new engine starts at 0); the call totals are `r.tips_usd + liveSpent`, `r.tips + liveTips` where a call total is shown (`lastCall`, `recordEnd` cost) |
| `SpendDays.add` at the end (`MenuBar.swift:121`) | the call's tips cost | the part 2 cost only (`liveSpent`), so part 1 is not counted twice |
| `CallHistory.recordEnd` cost and lines (`HomeData.swift:327`) | the call's | the call totals (part 1 + part 2), since it overwrites |
| `lastLines` | 0 | part 2 count; cumulative = `r.lines + lastLines` where used (NotionGate `:776`, `recordEnd`, `lastCall`, nothing-recorded `:1136`) |
| `adoptPrep` (`:262`) | yes | no (the sidecars are already next to the transcript) |
| tips engine | `--from-start` | `--context-prior --context-until-marker <status.resumed_n> --prior-seconds <earlier parts>`, no `--from-start` |
| recording (`:268`) | if armed | if armed; the local file number continues as today, the Drive name follows the call part (below) |
| live timers | since `started_at` | since `resumed_at` (below) |
| consent (`:269`) | if on | if on, again |
| `EvidenceService.callStarted` | yes | yes |
| `IndexService.pause`, Local AI hold | yes | yes |
| MeetingEndWatch | keyed by the tips file | no change: `tick` sets `callKey = ""` whenever no call is live (`MeetingEndWatch.swift:51`), so part 2 gets a fresh key and `done` resets (`:53`) |
| tips window | opened by `launch` | opened by `resume` with the same `CallFiles` |

The gates of `launch` (`MenuBar.swift:1042-1056`: `ModuleGate.allow("live_tips")`, `gatedToSignIn()`, then the
readiness check) run on Continue too, through the pure `ResumableCall.startGate` and the same `call_blocked` events;
`transcriptOnly` continues as a
transcript-only part.

**Start request (AC17).** A pure `ResumableCall.startRequest()` in `LiveTipsCore` builds the Continue request: the
stored part 1 request (the original `callRequest`, saved in `request` with the renamed title, 2.2) plus
`resume_file = file`, nothing else added, removed or changed (same `slug`/`project_dir`, call type, audience, brief and
prep, Meeting Sheet, languages, participants, context, `sales`). `CallEngine.resume` sends exactly that dictionary to
`control/start.json`, so the recorder and the tips engine run on the same call settings; after a restart the request
comes from the decoded file. Tested by T24.

**Recording names by call part (R5).** Today `CallRecorder.open` (`CallRecorder.swift:356-361`) picks the file number
`max(nextPart ?? 1, meta.parts.count + 1)` and `DriveRecordings.fileName` (`DriveRecordings.swift:166-171`) takes
"(part n)" from the local file number. That gives no "(part 2)" when part 1 had no recording (the file is
`.recording.mp4`) and "(part 3)" when part 1 had two recording files. Design:
- the local file number is unchanged (internal, unique per transcript);
- `RecordingMeta.Part` (`RecordingCore.swift`) gets an optional `callPart: Int?`, written by `open` from the call part
  (`resumed + 1`, read from `CallEngine`'s current `ResumableCall`) only when the call was continued; nil otherwise,
  and old metas decode as nil;
- the Drive name moves to a pure function in `LiveTipsCore`, `RecordingNames.driveName(title:part:all:)`: when
  `callPart` is nil, today's rule (AC15); when `callPart >= 2`, " (part N)" with N the call part, and when that name is
  already used by an earlier file of the same call in the meta (part 1's second file is "(part 2)" today, or a second
  file in call part N), " (part N, file m)" with m the file's order inside call part N (from 2). Part 1 files keep their
  names (they may already be in Drive; nothing is renamed). `DriveRecordings.fileName` calls it. The date and time in
  the name stay today's: the start of that recording file (`p.started`, `DriveRecordings.swift:170`), so a part 2 file
  of a call started at 14:30 and recorded from 14:52 is "2026-11-26 14.52 Weekly sync with Northwind (part 2).mp4".

**Live timers.** The recorder sets `status.started_at` to the original start (2.3) so Home, history and the transcript
keep one call. The live timers read `status.resumed_at` when it is set, so they show the time of the current part and
never the gap: `MenuBar.swift:1165`, `HomeWindow.swift:782`, `CallSetup.swift:1016`, `MeetingSheetPrep.swift:132`
(they parse `EngineStatus.startedAt` today) and the tips window timer (`feed.js:733`, `startedAt` from
`s.resumed_at || s.started_at`). `EngineStatus` gets `resumedAt` and a new computed `liveSince` (`resumedAt ??
startedAt`, parsed once), used in the four Swift timers. `Prompter.swift:214` is not a timer: it checks that the brief
was made before the call, so it keeps the original start (fix round 1: the tips window was missed and Prompter was
listed by mistake).

## 2.10 UI

- `ResumableCall.offer(now:, state:, isLive:, switching:, transcriptExists:, enginePending:, rebuildPending:) -> Offer?`
  in `LiveTipsCore` decides visibility and the disabled "Finishing the call…" state (previous engine alive, or a
  pending `state/resumed-rebuilds.json` entry of this call); the menu bar panel model (`MenuBarPanel.swift`, near the start rows `:120-130`) and the call page header
  (`CallPage.swift:946-948`) read it on their refresh.
- The state is written by `CallEngine`'s recorder-exit block before it posts `callEnded` (2.7, one writer), so it
  exists before the `MenuBar` `callEnded` observer (`MenuBar.swift:111-124`) runs `finishSwitch`; the observer does not
  write it. `launch` (`:1037`) removes it on success (not on a failed start), through `onRemove`;
  `notifySwitchFailed` leaves it.
- No notice is posted by this feature on any end (R6).

## 2.11 Order of work (small steps, each green on its own)

1. `ResumableCallCore.swift` in `LiveTipsCore` (state, window, offer, recorded seconds, the `afterEndSteps` planner
   with the snapshot and `page_gone`, `onRemove`, `takeAutoAdd`, `startRequest`) + `RecordingNames.driveName` +
   CoreChecks (T1 to T5, T13, T13c, T20b, T21, T24).
2. Recorder: `resume_file` validation, no header, marker, seq continuation, original `started_at`, `resumed_at`,
   stale `.named.md` removal at the first part 2 row + pytest (T6 to T9, T10b).
3. Recorder: speakers preload on resume + pytest (T10).
4. Engine: `Engine.add_context` (history, `sit_last_line`, `context_until`), the line guard, the shown-sets seeded from
   the tips file, the risk source-time rule, the situation and Sales seeding (`fired`, deal, `pm_fixed`,
   `--prior-seconds`), `--context-prior` and `--context-until-marker` (both tails) only from Continue + pytest (T11,
   T11b, T12).
5. Wrapup: `set_owned` carry-over; record `transcript_pages` and footer ids; `--resumed` with `page_gone` and the
   call-scoped `replace_transcript` + pytest with the fake Notion (T13b, T14 to T16b).
6. Decisions and risks similar-match dedupe + pytest (T17, T18).
7. App: write/remove `state/resumable-call.json`, `CallEngine.resume`, side effects table, auto-add hold (flag
   written before the cancel), `cancelWaiting`, the hold moved into the `state/resumed-rebuilds.json` entry at every
   continued part's exit (entry first, then the state file with `false`), every release through `takeAutoAdd`
   (`held_only_*` entries, `onRemove`), `status.resumed_n` read for the engine flag and the count,
   `RecordingMeta.Part.callPart`, `EngineStatus.liveSince` in the four Swift timers, `resumed_at` in the tips window timer (`feed.js`).
8. App: second end chain (`afterResumedEnd(call:)`, `writeToNotion(file:lines:call:)`), the page from `notionURL` or
   the recorded `page_id`, `page_gone` branch in the fill callback, fill queue `resumed` flag, the `rebuild` entries
   of `state/resumed-rebuilds.json` and their launch resume (before the F6 cleanup), the offer held back while an entry
   is pending.
9. App: buttons in the menu bar panel and the call page, i18n en+uk.
10. `CallHistory.Record.recordedSeconds`/`resumed`, server duration from it, analytics and usage catalogs, quality
    rule + CoreChecks (T19, T20).
11. Docs EN/UK (`docs/en/live-tips.md`, `docs/uk/live-tips.md`), CHANGELOG (Unreleased).

## 2.12 Risks

- **Notion sub-page.** The new sub-page lands at the end of the page; the footer is moved after it. A link copied to
  the old sub-page leads to the trash. Pages from older versions without a recorded id rely on this call's recorded
  section plus the title match; with neither, the old sub-page is left (two sub-pages, never another call's trashed).
- **Held auto-add and a broken state file.** The hold lives in `state/resumable-call.json` during part 2 and in
  `state/resumed-rebuilds.json` after it; a corrupt or unreadable file (T5) loses it, and part 1 tasks, risks and
  decisions are then not added automatically (the PM can still add them from the call page). Both files are written
  atomically (temp file and rename) to keep this rare. A double run is prevented by `takeAutoAdd`, not by the fuzzy
  dedupe of `afterCall`.
- **Engine guard coverage.** The line guard covers the paths with a `Line`; risks, conflicts, commitments and primers
  rely on the seeded sets and the risk source time; Sales tips rely on the seeded `fired` set. A part 1 item the model
  restates with a part 2 time is treated as new speech. A PM's Deal tab fix made in a part 1 run from before this
  change (no `pm_fixed` in the deal record) is not restored as fixed.
- **Rewording of decisions and risks.** The similar-match (0.6 word share) can miss a strongly reworded item (a
  duplicate) or merge two close but different items (a missing one). The test covers the American example pairs; the
  threshold stays a named constant.
- **Speakers across parts.** Loading names without prints means part 2 relies on the voice library to match a part 1
  person; a person not in the library gets a new `S<n>`. The PM can merge on the call page as today.
- **Part 1 work overlapping part 2.** A part 1 notes run or Notion write still running at Continue finishes later and
  its output is replaced at the second end; a part 1 Notion fill landing during part 2 is harmless. The judge of part 1
  and of the whole call both write `.judge/`; the later wins.
- **Seq continuation** depends on `.timing.jsonl` being intact; a missing file restarts at 1, and the engine then
  must not mark part 1 seqs as read (it reads them from the same file, so both are empty: consistent).
- **Up next vs R1.** After a successful switch the offer is gone by R1; the decision 7 case "after a switch to Up next"
  holds only when the next call did not start. Recorded as the reading of the two decisions, not a new product choice.
- **Trashed page shape.** `page_gone` for a trashed page relies on Notion returning `in_trash`/`archived` true with
  200; this is from the API docs, not run here. T16b covers both shapes with the fake; M1 or a manual check with a
  trashed page confirms it once against the live API.
- **Duration.** Home's `minutes` (first to last line) includes the gap; Home shows the span, the server gets recorded
  seconds. A reviewer may prefer one number in both; Home is unchanged in this task.

---

# Part 3. Test plan (QA, written before code)

Fixtures use American example names only (Emily Carter, Jacob Miller, Olivia Brooks, Ryan Hayes) and the title
"Weekly sync with Northwind". Times are fixed (`2026-11-26 14:00`), the clock is injected. Python tests live in
`spikes/m0/tests/` (they import `recorder/src/transcriber.py` the way `test_row_seq_pb30.py` does); Swift checks are
CoreChecks functions in `app/Sources/CoreChecks/` against `LiveTipsCore`.

## 3.1 One test per acceptance line

| AC | Test | Kind | What it checks |
|---|---|---|---|
| AC1 | T1 `resumableOfferAfterEndCall` | CoreChecks | state with `end_reason end_call`, 5 min after: `offer` is non-nil for the panel and for the call page of that file, nil for the page of another file |
| AC2 | T2 `resumableOfferAfterMeetingEnd` | CoreChecks | `end_reason meeting_end`: offer non-nil and `offer.notice == nil` (the type carries no notice for any reason) |
| AC2 | M2 (manual) | manual | see 3.3 |
| AC3 | T3 `resumableOfferUpNext` | CoreChecks | `up_next` with `switching == true` or a later start: nil; switch failed (state kept, no start): non-nil |
| AC4 | T4 `resumableWindowAndOtherStart` | CoreChecks | 59:59 offered, 60:00 not; any `callStarted` after `ended_at` removes it; `isLive` hides it |
| AC5 | T5 `resumableRestore` | CoreChecks | decode from JSON (written by the encoder); missing transcript, older than 60 min, corrupt JSON, missing `request`: nil and the file is marked for removal |
| AC6 | T6 `test_resume_appends_marker_no_header` | pytest | run the recorder start with `FakeWhisper` twice: second with `resume_file`; the file has one `# Live transcript:` line, one `--- call continued HH:MM:SS ---` (EN) after the part 1 footer, part 2 rows after it; UK run gives `--- дзвінок продовжено HH:MM:SS ---`; the EN marker is already EN in the file at the moment the first status with `file` is written (checked from a status hook, so the language is set before the marker, not only by the end of the run); the first status has `resumed_n: 1`, and a second resume of the same file gives the second marker and `resumed_n: 2`; a refused resume writes no `resumed_n` |
| AC6 | T7 `test_resume_file_refused` | pytest | path outside `project_dir/live`, a `.named.md`, a missing file, a file without the header, a symlink out: status `error`, no new file, no byte appended |
| AC7 | T8 `test_resume_sidecars_continue` | pytest | `status.tips_file`, `inbox_file` and `.timing.jsonl` are the part 1 paths; `.timing.jsonl` part 2 row seqs start after the largest part 1 seq |
| AC6 | T8b `test_resume_translation_rewrite_keeps_part1` | pytest | a part 2 row is translated at close: the part 2 row changes, the part 1 bytes before the marker are unchanged |
| AC7 | T9 `test_resume_started_at_original` | pytest | `status.started_at` equals the header start; `resumed: true` |
| AC7 | T10 `test_resume_speakers_preloaded` | pytest | part 1 `.speakers.json` with S1 "Emily Carter", S2 "Jacob Miller": after part 2 `.named.md` names part 1 rows and the new cluster is S3 |
| AC9 | T10b `test_resume_removes_stale_named_md` | pytest | part 1 left a `.named.md`; part 2 runs with speakers off (no `SpeakerTracker`) and one row: after the run `.named.md` does not exist; with speakers on and no clusters found it does not exist either; with speakers on and clusters it holds part 1 and part 2 rows; a part 2 with 0 rows leaves the part 1 `.named.md` byte-identical |
| AC8 | T11 `test_context_prior_no_tips_on_part1` | pytest | the **real** `Engine` with a fake model provider, through `LiveRun(..., from_start=False, context_prior=True)` and `--context-until-marker`, on a file with 20 part 1 rows (including a direct question from Olivia Brooks to the PM), the marker, then 3 part 2 rows; the part 1 tips file holds one risk card "Risk: Northwind budget may slip". The fake's situation reply holds an ask on Olivia's part 1 line (its `t`), the same risk with a part 1 `t`, the same risk with no `t`, a topic change and a done commitment already proposed in part 1. Expected: `eng.history` has the 20 lines with ids 0..19 and `sit_last_line == 19`; the first situation request's `new` holds the part 2 lines only (ids 20..22) and its context holds part 1 lines; zero new tips, risk, conflict, commitment or primer cards in the tips file; no deep search or proactive answer started; then a fresh ask on a part 2 line of Ryan Hayes gets exactly one tip |
| AC8 | T11b `test_context_prior_sales_and_situation_seeded` | pytest | the T11 setup with Sales on (planned 30 min, the clock pinned at part 2 start and `--prior-seconds 1200`, so `elapsed_s` is 1200 s, past 40%); the part 1 tips file holds a `sales-objection-<key>` tip, a `sales-qualify-<criterion>` tip, a `kind: "deal"` record (one criterion `known`, one objection, stakeholder Emily Carter as decider, `pm_fixed` with one key) and a `kind: "situation"` record with an open ask; the fake's first part 2 situation reply re-reports the same objection, the same criterion and Emily Carter. Expected: zero new tips with a `sales` key whose uid was in part 1; the first deal record of part 2 still has the criterion `known`, the objection and the stakeholder; the PM-fixed criterion is not moved by the model; the first situation request's `PREVIOUS STATE` is the part 1 situation without `schema_version`, `engine`, `kind`, `t`, `at` (not `{}`); no answer tip for the carried-over ask. Then a part 2 reply that makes the part 1 qualify criterion `known` (so the next criterion in focus order is the first unknown one) gives exactly one new `sales-qualify` tip, for that next criterion. Without `--context-prior` (a dead-engine restart) the tracker is fresh, as today |
| AC8 | T12 `test_context_prior_restart_keeps_seq` | pytest | a part 2 row with seq continuing after part 1 is read (not skipped as already read); with `--context-until-marker`, a part 2 row written after the marker but before the engine attached is live: its `row` event is read from `.timing.jsonl` (the line gets that event's seq, checked by value, not only that it reaches the engine) and it reaches the engine; part 1 rows before the marker are not; a part 1 `translated` event written after the last part 1 `row` event (at close) is before the `resumed` anchor and changes no part 2 row; (part 3) a file with part 1, marker 1, part 2, marker 2, part 3 and `--context-until-marker 2`: part 1 and part 2 are context, part 3 is live; with `--context-until-marker 2` on a file that still holds only marker 1 the engine waits and treats nothing as live until marker 2 and its `resumed` event appear; pytest of the recorder: on resume the marker and the `resumed` event are in the files before the first status with `file` is written; a dead-engine restart (no `--context-prior`, no marker flag) keeps today's behavior: empty history and the file size boundary on both tails |
| AC9 | T13b `test_rewrite_notes_reads_both_parts` | pytest | `make_notes(rewrite=True)` with a fake model on a transcript with part 1, marker, part 2: (a) with a `.named.md` over both parts, the prompt text holds named part 2 rows after the marker; (b) speakers off in part 2, so no `.named.md` (removed at the first part 2 row, T10b): the prompt is read from the transcript and holds part 2 rows; (c) a stale part 1 only `.named.md` left by hand is the case T10b prevents, recorded here as the reason. One `.notes.md`; a model failure leaves the part 1 notes file byte-identical |
| AC9 | T13 (app) `resumedEndUsesRewrite` | CoreChecks | the pure planner `ResumableCall.afterEndSteps(call:, resumed: true, hasPage: Bool)` lists notes with `rewrite`, then page `--page --fill --resumed` (or the normal write when no page), then auto-add (the held part 1 add and part 2 in one run), in this order; `resumed: false` gives today's steps; a `page_gone` result gives one normal write step and drops the fill entry; with no `notionURL` but a `page_id` in `<stem>.notion-blocks.json` the page step is `--page <that id> --fill --resumed`, never the no-page write |
| AC10, 1.7 | T13c `resumedEndUsesSnapshotAfterSwitch` | CoreChecks | snapshot of call A ("Weekly sync with Northwind", project `northwind`, database A); then a start of call B ("Pricing review with Emily Carter", project `contoso`) changes the live fields; the planner's no-page and `page_gone` fallback args (title, project config, database, root, api allowed) all come from snapshot A, none from B |
| AC10 | T14 `test_wrapup_resumed_replaces_section_and_subpage` | pytest | fake Notion (a stub of `wrapup_notion.notion`; step 5 checks whether `test_wrapup_lang.py` already has one to reuse): part 1 run of `create_page`, then a part 1 notes fill (`--page --fill`, as in production) and a Regenerate (`--page`), then `--page --fill --resumed` with a longer transcript: after the fill and the Regenerate the record still holds `transcript_pages` and `footer`; after the resumed run one heading_2 section, the old section blocks deleted, exactly one non-trashed `child_page` of this call holding the whole transcript (part 1, marker, part 2), the old one `in_trash`, the footer last, no extra page in the database, no new "Pacenote: summary (HH:MM)" heading. (b) The trash PATCH fails once: the run leaves two sub-pages and both ids listed; the next `--resumed` run leaves exactly one non-trashed sub-page of this call. (c) The page also holds an earlier call's "Pacenote: summary (HH:MM)" section and its "Transcript (Pacenote) · Weekly sync with Northwind" sub-page (same title as this call's): after the resumed run that section and sub-page are untouched and not trashed |
| AC10 | T14b `test_set_owned_keeps_unknown_keys` | pytest | `set_owned` on a record of the same `page_id` keeps `transcript_pages` and `footer`, drops `legacy` when not passed (as today); on a record of another `page_id` carries nothing over; a broken record file carries nothing over |
| AC10 | T15 `test_wrapup_resumed_finds_subpage_without_record` | pytest | a page from an older version (no `transcript_pages` in the record, section ids recorded): the first matching sub-page after this call's section is replaced; a sub-page after another call's section is not; with none found a new one is created and recorded |
| AC10 | T16 `test_wrapup_resumed_notes_failed_keeps_section` | pytest | `--resumed --fill` with no notes: section blocks unchanged, transcript replaced, result `notes: failed` |
| AC10, 1.7 | T16b `test_wrapup_resumed_page_gone` | pytest | fake Notion answers `GET /pages/<id>` with (a) HTTP 404 `object_not_found`, (b) 200 with `in_trash: true`, (c) 200 with `archived: true`: result `ok: false`, `code: page_gone`, and the fake records no write (no PATCH, no POST, no DELETE); without `--resumed`, (a) still raises as today |
| AC11 | T17 `test_decisions_similar_not_duplicated` | pytest | the transcript has a resume marker; `<stem>.notion.json` has "Ryan Hayes owns the pricing page update"; part 2 notes say "Ryan Hayes will own the pricing page update": `--from-call` creates 0 pages, writes the alias key; a different decision is created |
| AC11 | T18 `test_risks_and_tasks_not_duplicated` | pytest | same for a risk (the transcript has a resume marker); register: part 1 item for Emily Carter plus a part 2 `record_call` with a similar text of the same call gives one item; the notes rewrite (`record_notes`) of a reworded part 1 item gives one item too; an item with `notionPage` is not offered to the Notion tasks add, and a part 1 item of Jacob Miller with `crmTask` set that part 2 rewords keeps its `crmTask` and gets no second register item (so no second HubSpot task) |
| AC12 | T19 `callSyncResumedSingleCall` | CoreChecks | a sync state saved after part 1 (`clientCallID`, `callID`, hashes) is loaded for the part 2 sync: the planned request is `PUT /v1/calls/<the stored clientCallID>`, no state with a new id is made; `ResumableCall.recordedSeconds` for part 1 20 min, gap 10 min, part 2 15 min is 2100 s; a `CallHistory.Record` with `recordedSeconds: 2100` and `minutes: 45` gives `durationS` 2100 in `callBody` with no `ResumableCall` present (the state file removed), the same hash on a second sync, and a record without `recordedSeconds` gives today's `minutes * 60`; an old `history.json` without the new keys decodes |
| AC13 | T20 `analyticsResumeEvents` | CoreChecks + pytest | the catalog in `rules/analytics.yaml` has `call_resumed` and `call_ended.resumed`, `rules/usage.yaml` has `call_resumed`, and the `rules/quality.yaml` tips rule sums `call_ended.tips` over parts (pytest reads the yaml); CoreChecks of the pure event builder: resume gives one `call_resumed` with `n` from `status.resumed_n` (a status without it, a refused resume, gives none), no `call_started`; part 2 `call_ended.tips` counts part 2 tips only |
| AC2, AC11, 1.7 | T20b `orphanResumedUsesSecondEnd` | CoreChecks | the pure planner gives the second-end steps for an orphan finish with `resumed: true`; for a part 2 with 0 lines, a refused resume and a failed Continue start it gives no rebuild and exactly one step, the held auto-add, when `held_after_call` is set (none when it is not), with the 40 s delay for the 0-line part and no delay for the refused or failed start, and today's own 40 s timer is not in the steps of a continued part; at a continued part's exit the plan writes the entry (with the flag) before it rewrites `state/resumable-call.json` with `held_after_call: false`; `ResumableCall.onRemove` gives the held auto-add for removal by another call start, by the window passing and by the launch cleanup **only while the flag is still in the state file** (before its exit; since fix round 9 the window passing and the launch cleanup wait while part 2 is open, T30), and nothing for a hidden or deleted call; `takeAutoAdd` returns true once and false on every later call, also when a crash left the flag in both files; (case U) part 2 with lines ended by an Up next switch, then `launch` removes the state file: `onRemove` gives nothing and the entry's step 3 runs the add once (one `afterCall` over the whole sequence); (case U0) the same with a 0-line part 2: one `afterCall` after 40 s, none from `onRemove`; (case L) a pending `rebuild` entry at launch plus the F6 cleanup of a state file that still holds the flag (crash between the two writes), with the cleanup called first: the cleanup gets false and runs nothing, and the one `afterCall` is the entry's step 3, after steps 1 and 2; (case F) step 2 returns a failure (offline): step 3 still runs once, the entry is removed and `offer` is non-nil again; the encoded state has `held_after_call: true` before the timer cancel step in the Continue plan; a `state/resumed-rebuilds.json` entry left at step 1 (app quit) gives steps 1 to 3 at launch with the stored snapshot, an entry older than 24 hours gives only the held auto-add (when held); `offer` is nil (state "Finishing the call…") while the call has a pending entry |
| AC17 | T24 `resumableStartRequest` | CoreChecks | the pure builder `ResumableCall.startRequest()` on a stored part 1 request (title "Weekly sync with Northwind", renamed to "Weekly sync with Northwind and Contoso", `call_type`, `audience`, `slug` `northwind`, `project_dir`, brief and prep paths, Meeting Sheet, `langs`, `me_lang`, participants Emily Carter and Jacob Miller, context, `sales` keys): the result equals the stored request with `title` set to the renamed title and `resume_file` added, and has no other added, removed or changed key (no `call_started`, no new start time); the same check on a `ResumableCall` decoded from the JSON the encoder wrote (the restart case); a state file without `request` gives nil (as in T5) |
| AC14 | T21 `recordingPart2Name` | CoreChecks | `RecordingNames.driveName` for call "Weekly sync with Northwind" started at 14:30, continued with a recording started at 14:52 (the time is each file's own `started`): (a) part 1 one file from 14:30, call part 2 one file: "2026-11-26 14.30 Weekly sync with Northwind.mp4" and "2026-11-26 14.52 Weekly sync with Northwind (part 2).mp4"; (b) no part 1 recording, call part 2 one file (local `.recording.mp4`, `callPart: 2`): "2026-11-26 14.52 ... (part 2).mp4"; (c) part 1 two files (14:30 and 14:40 after a restart of the recording), call part 2 one file (local `-3`): "2026-11-26 14.30 ...mp4", "2026-11-26 14.40 ... (part 2).mp4" (part 1's, unchanged), "2026-11-26 14.52 ... (part 2, file 2).mp4"; (d) a never continued call with two files (`callPart` nil): today's names; (e) an old meta without `callPart` decodes |
| AC15 | T22 `test_normal_call_byte_identical` | pytest | golden (`test_continue_normal_golden_pb130.py`, fix round 3): a normal FakeWhisper `main()` run without `resume_file`, a fixed clock, EN and UK, driven up to the audio capture (the live loop needs the Mac's audio), gives the same transcript file name and bytes (the header) and the same first status as the golden recorded on the recorder of `284d600` (before PB-130; `record()` in the test writes it), with no marker, no `resumed` keys; rows go through the `Writer`, which PB-130 does not change; `wrapup_notion` without `--resumed` makes the same Notion calls as before (recorded call list of the fake) |
| AC15 | `test_normal_call_keeps_two_similar_but_different_items` | pytest | (fix round 1) the real `--from-call` runs of `decision_notion` and `risk_notion` on a call with no resume marker: three pairs that `commitments.similar` matches ("Use Stripe for EU payments" / "... US payments" and two more) give one page each; `test_continued_call_from_call_keeps_new_similar_items_apart`: on a continued call a reworded part 1 item gets no page, two new similar part 2 items get one each |
| AC10 | `test_resumed_run_converges_after_a_failed_subpage_add` | pytest | (fix round 1) a 130-block transcript: the second add to the new sub-page fails; the partial sub-page is already listed in `transcript_pages`, and the next `--resumed` run leaves exactly one live sub-page of this call |
| 2.9 | feed test "the call timer of a continued call counts from resumed_at" | node | (fix round 1) a status with `resumed_at` gives `startedAt` from it; without it, from `started_at` |
| AC6, 2.3 | T25 `test_resume_never_replays_part1_window_commands` | pytest | (fix round 2) a part 1 inbox with pause on and off, a language and a mic switch, SOS, Start and a final pause: `begin_resume` gives its size and `read_inbox` from there gives nothing; a line the window appends in part 2 is read, a half-written one waits; a normal start reads all seven lines from 0; `main()` on resume takes the offset of this call's inbox before the first status |
| F4.1 | T26 `startGate` | CoreChecks | (fix round 4) a closed live tips module refuses with `lock.callClosed` and never runs the sign-in check (it opens a window); a required sign-in or two-factor setup refuses with `gate.title`; both open gives nil |
| AC12, 1.7 | T27 `historyAtPartEnd` | CoreChecks | (fix round 5) an orphaned part 2 (restart during the part) gives the history record 20 + 15 min = 2100 s and `resumed` 1 from a snapshot that keeps part 1's request and project; a call never continued gives nothing (the record stays as today), and so does a part 2 whose part 1 state is lost (its 15 min are never written as the whole call); the part ends at the status file's last write by the recorder, read before a dead recorder is marked stopped, never later than now (`orphanEnd`) |
| F4.2 | T28 `offerPage` | CoreChecks | (fix round 5) while Continue starts, another call's page shows no button (the page check runs first), that call's page and the menu bar panel show "Continuing…" |
| F4.2 | T29 layout parity (`test_continue_layouts_pb130.py`) | pytest | (fix round 7) every menu bar panel layout (the standard body and, after main is merged, the Volya style's `volyaBody` in `Volya/VolyaMenuBar.swift`, PB-77) has the Continue row right under its not-live Start call row, and every call page header with Ask has the Continue button; fails on main's `VolyaMenuBar.swift` until the row is added there (merge note below) |
| AC2, AC12, F6 | T30 `partOpen` | CoreChecks | (fix round 9) part 2 runs past 60 min from part 1's end: while the status of this call counts more continues than the state (or the app's own Continue of it is under way) the part is open, and neither the expiry cleanup nor the launch cleanup removes the state; another start and a hidden or deleted call still end the offer; after the part's end is written the expired offer goes as before; the kept state gives the whole call's snapshot (2 parts, part 1's request); the orphan finish runs once per part; at launch an open part with a stopped recorder is finished there, a live one is kept; the glue check in `test_continue_gates_pb130.py` reads `CallEngineContinue.swift` and fails on the round 8 code (no open part check in `offerEnds`, `continueOffer`, `continueCall`, `continueAtLaunch`, `orphanPartEnded`, `partEnded`) |
| F4.1 | T31 gate parity (`test_continue_gates_pb130.py`) | pytest | (fix round 9) every known start gate on the start path of `MenuBar.swift` (`launch` and main's `launchRefusal`, `launchChecked`) is also on the Continue path (`AppDelegate.continueCall`, `CallEngine.continueCall`); a fixture of main's start path shows the check names the PB-99, PB-131 and PB-145 gates while Continue lacks them (merge note below) |
| AC12, AC13 | T32 judge once, whole-call minutes (`ResumableCallChecks.swift`) | CoreChecks | (fix round 11, main's PB-91 and PB-92) `judgeWholeCall` queues the rebuild's judge only while part 1 has no judge result (none or `queued`); `wholeCallMinutes` sums the part and the earlier parts, capped at 1440 |
| AC7 | T33 fresh tips window (`test_continue_gates_pb130.py`) | pytest | (fix round 12) `AppDelegate.continueCall` opens the tips with `fresh: true` and `openTips` skips its reuse branch when fresh, so part 1's ended window (feed `ending`, `callEnded`, "New call") is never brought forward for part 2; a fixture of the round 11 code fails the check |
| AC16 | T23 i18n and docs | gate | the i18n check (keys in en and uk), `em_dash_lines` lint on added lines, docs EN/UK both changed (manual review in the Review step) |

### Merge note (fix round 7): the Volya menu bar layout

Main has a second menu bar panel layout for the Volya style (PB-77, `app/Sources/LiveTips/Volya/VolyaMenuBar.swift`,
chosen by `t.style == .volya` in `MenuBarPanel.body`). This branch forks before it, so the Continue row exists only in
the standard body. When main is merged, add the same row in `volyaBody`, in the not-live branch right under
`volyaRow(L("menubar.startCall"), ...)`:

```swift
if let o = model.continueOffer {        // PB-130: Continue call, only when not live
    volyaRow(Self.continueTitle(o), "", icon: "arrow.clockwise") { $0.continueCall() }
        .disabled(!Self.continueReady(o)).help(model.continueTip)
}
```

T29 fails on the merged tree until this row is there. The call page has one layout on main (no Volya `CallPageView`),
so its button needs nothing. In the merge of `HomeWindow.swift`, the live card's `since` stays `status.liveSince`,
which the Volya Home layout reads through `li.since`.

### Merge note (fix round 9): main's start gates on Continue call

Main has three more start gates than this branch: PB-99 (`CallStartState.shared.starting`: a start from Home or Get
ready is running), PB-131 (`ComponentRefresher.shared.holdStart()`: the background update holds the start) and PB-145
(`MeetingCallLock`: one call per meeting on this Mac, held by the app or a host app). Main moved them into
`launchRefusal` and `launchChecked`. Continue call (`CallEngine.continueCall`) must pass all of them, in launch's order,
before anything is held (F4.1). When main is merged:

1. In `CallEngine.continueCall`, before `ResumableCall.startGate`: `if CallStartState.shared.starting != nil { return L("call.starting") }`.
2. After the sign-in gate and before `readiness()`: `if let hold = ComponentRefresher.shared.holdStart() { return hold }`.
3. After `readiness()` and before the `holdOnContinue` step (so a refusal holds, cancels and changes nothing), with
   `s.liveEventID` as the calendar event (the state keeps part 1's `liveEventID`): when no call
   runs here and `MeetingCallLock.key(calendarEventID: s.liveEventID)` is not nil, release a stale
   `CallEngine.meetingLock`, then `MeetingCallLock.acquire(key:holder: L("app.name"))`; a failure returns
   `L("call.heldElsewhere", ["app": ...])` (or `call.heldElsewhere.unnamed`) and holds nothing. On success keep it as
   `meetingLock` once `begin` returned nil; a failed `begin` and a refused resume (`continueFailed`) release it.
   Main's recorder exit already releases `meetingLock` at every part's end.
4. `begin(request:apiAllowed:resume:onReady:)` takes main's `preflighted:` too (Continue passes false: it runs
   `verifyCore` and the audio helper itself, as `start` does without the PB-99 preflight), and keeps main's other
   start steps (PB-118 playbook stop, PB-132 credit check, PB-92 judge interrupt, PB-121 tip frequency) for both
   kinds of start; only `call_started` (usage and analytics) stays off for a continued part.

T31 fails on the merged tree until steps 1 to 3 are in. The fix round 9 step could not run `git merge` (it needs the
owner's approval in this sandbox), so this wiring is written here and checked by T31 instead of being made now.
Fix round 11 (main merged by the harness): steps 1 to 4 are in `CallEngine.continueCall` and `begin`, the Volya row
above is in `VolyaMenuBar.swift`, and T31's self-test now checks a fixture of the Continue path before the merge.
Merged with main's PB-92 judge queue (`runJudge(file:why:request:tips:)`): the rebuild's judge step queues the whole
call only while part 1 has no judge result yet (`ResumableCall.judgeWholeCall`: no `judge` section in
`<stem>.quality.json`, or one still `queued`); a part 1 already judged, skipped or failed is not judged again, so a call
keeps one cap slot, one budget and one `call_quality`. The quality facts (PB-91) and the judge's `--minutes` of a
continued part are the whole call's recorded minutes (`wholeCallMinutes`), `call_ended` keeps the part's; a refused
Continue writes no quality facts. CoreChecks T32. Main's PB-114 qualify reminder fires on an adjacent topic, a pause
or a time window, at most one per gap: a continued call keeps that pace (`SalesTracker.seed_qualify` from part 1's last
qualify reminder in the tips file: the gap counts from it and the windows it had reached stay used up), T11.

## 3.2 Proof that the tests fail on the old code

T6, T8, T10b, T11, T11b, T12, T14, T14b, T16b, T17, T19, T20b, T21 and T24 run on `192e299` first and must fail (no
`resume_file`, seq restart, stale `.named.md` kept, no `context_prior` and part 1 sent as new to the situation round,
Sales tips fired again and an empty deal and situation in part 2, no `--resumed`, `set_owned` drops unknown keys, no
`page_gone`, exact-text dedupe, no `recordedSeconds`, no held auto-add planner, Drive name from the file number, no
start request builder). The Dev step records the failing output in its note.
T22 must pass on both.

## 3.3 Manual checks (live, by the owner or QA on a real Mac; the agent never starts the app, L33)

- **M1. Live Meet rejoin.** Start a call in a Meet with a second account (Jacob Miller), talk 3 minutes, leave Meet so
  MeetingEndWatch stops the call; rejoin within 5 minutes; press Continue call in the menu bar panel; talk 3 minutes,
  ask a direct question; End call. Check: one transcript with one marker, tips only for part 2 lines, one notes file,
  one Notion page with one section and one transcript sub-page holding both parts, one server call with the summed
  duration, no notice at the automatic stop.
- **M2. No notice after MeetingEndWatch.** Same as M1 up to the automatic stop: no banner, no dot on the menu bar icon,
  no system notification, no sound from Continue call (the existing "Recording saved" notice may appear when a recording
  ran, as today).
- **M3. App restart.** End a call, quit Pacenote, start it again within 60 minutes: the button is there; move the
  transcript in Finder and relaunch: the button is gone.
- **M4. Drive.** With Drive upload on, record in part 1 and part 2: two files in Drive, the second named "(part 2)" with the time its recording started.
- **M5. Up next.** Switch to an Up next call: no Continue button for the first call; end the second call: the button
  is for the second call only. Then continue a call and end part 2 with an Up next switch: the first call's page is
  rebuilt under its own title and database, not the next call's.
- **M6. Trashed page.** End a call, move its Notion page to the trash, Continue, end part 2: one new page in the
  database with the whole call, nothing written into the trashed page.

Screenshots of the button states are taken only by the harness gate (appshots), never by the agent.

## 3.4 Gate

`gate.steps_for_diff` for the diff (Swift build, CoreChecks, the pytest files above and the existing suites
`test_live*.py`, `test_wrapup_lang.py`, `test_decisions_088.py`, `test_meeting_risks_0122.py`, `test_row_seq_pb30.py`,
`test_translate_round*_pb30.py`), plus the lints (em dash, names). Browser tests only with the `CHROME` headless shell.
