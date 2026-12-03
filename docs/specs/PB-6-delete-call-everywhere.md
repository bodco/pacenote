# PB-6: Delete a call everywhere (Pacenote, Notion, local files, HubSpot)

Status: design note only. No product code until Bohdan answers the decision list in section 11. CHANGELOG and the
UK docs are deferred to the code step (they describe a shipped change; nothing ships here).

## 1. Problem

Today a call leaves the app only by "hide" (the menu label is "Hide here", key `home.hide`): the record stays in
`history.json` with `hidden = true` and every file, the Notion page and the HubSpot Call stay (`CallHistory.hide`,
`HomeData.swift:495`; the class comment says "Removing a call from the list only hides it; no file is deleted"). The
server copy has its own action ("Delete from server…", key `sync.call.delete`, `CallPage.swift:1162`, `CallSyncService.deleteFromServer`, `CallSyncService.swift:432`). A call recorded by mistake, or
one the PM does not want, therefore lives on in four or five places and the PM has to clean each by hand.

Goal: one action, one sheet, the PM ticks the places, one result with Retry for what failed.

Out of scope (task text): bulk deletion of many calls.

## 2. Acceptance lines (from the task, restated)

1. Delete call on the call page and in the call lists. A sheet lists the places where this call exists, each with a
   checkbox. All ticked by default except the external systems (Notion, HubSpot), which need an explicit tick.
2. Local: the call's files go to the Trash (not erased); the call leaves every list and search.
3. Notion: the call page is archived through the connected integration. HubSpot: the logged call activity is deleted.
4. Server copy (if any) is deleted with the existing server deletion.
5. The result shows what was deleted and what failed, with Retry for failures. Nothing is deleted before the
   confirmation.
6. EN and UK strings, docs, CoreChecks for the selection logic.

## 3. Current state in the code (what exists, read for this note)

### 3.1 The call and its files

- **Record**: `CallHistory.Record` (`HomeData.swift`): `file` (the transcript path), `title`, `project`, `notionURL`,
  `hidden`, `source`. Persisted in `~/Library/Application Support/.../history.json`. `existingRecords`/`visible` are
  built from non-hidden records whose file exists (`rebuildVisible`).
- **Layout** (`CallLayout.swift`): call folder `<project>/live/<date>-<slug>/` with `.work/` inside; the older flat
  layout (`<project>/live/<stem>.md`) is still supported by `CallLayout.liveFolder`. The folder name has the date and
  the slug but **not the time**, so two calls with the same title on the same day share one folder, and a preparation
  (`prep-...`) of that day can be in it too. Deleting "the call folder" is therefore wrong in general: files must be
  selected per call key, as `CallReassign.belongs(name, key:, video:)` already does for moving a call
  ("only the files of this call: another call of the same day and title stays").
- **Recording**: `<project>/video/<stem>.recording*` (`CallReassign.places`, video branch).
- **Sidecars seen in the code** (suffixes passed to `CallLayout.sidecar`): `.notes.md`, `.tips.jsonl`, `.brief*.md`,
  `.speakers.json`, `.sheet*.json`, `.deck.json`, `.slides*.json`, `.sales.json`, `.cards.json`, `.facts.json`,
  `.digest.md`, `.named.md`, `.meet.md`, `.quality.json`, `.timing.jsonl`, `.edits.jsonl`, `.actions.jsonl`,
  `.inbox.jsonl`, `.verify.json`, plus `<stem>.judge/` and the link files `.notion.json`, `.notion-blocks.json`,
  `.crm.json`, `.crm.md`, `.crm-log.json`, `.drive.json`. The full list must be recomputed from the code at the code
  step (a CoreCheck pins it, section 7 item 3).

### 3.2 External copies

| Place | What holds it | Delete route today |
|---|---|---|
| Notion call page | `Record.notionURL` (page URL); `NotionCallLinks` (`NotionDecisions.swift`) keeps `<stem>.notion.json` with the pages made for decisions and risks (id and url per item) | None for the call page. For tasks, `NotionTasks.swift:219` already does `PATCH /pages/{id}` with `{"in_trash": true}` (and `false` for Undo), so the integration can archive pages it can reach |
| HubSpot Call | `<stem>.crm.json`: `callId`, `portalId`, `callKey`, associations (`CRMCallTarget`, `CRM.swift:147`) | The connector has `delete(type:id:)` (`CRM.swift:510`, `DELETE /crm/v3/objects/{type}/{id}`), used by Undo for a Call Pacenote created (`CRMFlow.swift:572`, "a new Call: old is empty and Undo deletes it"). `CRMPortal.verify` is required before a write |
| Pacenote server | `CallSync.State` (`callID`, `orgID`, `skip`, `removed`, `deletedElsewhere`) in the call's state file | `CallSyncService.deleteFromServer` (`DELETE /v1/calls/{id}`), only when `CallSync.canDelete`; files on the Mac stay; the call is never sent again afterwards |
| Google Drive | `<stem>.drive.json`, `DriveRecordings` uploads the recording (and optionally the transcript) to the PM's own Drive folder; `GoogleCore.deleteURL(id:)` exists | Not part of the task text. See decision 7 |
| Notion pages for decisions, risks and tasks | `<stem>.notion.json`, the Notion tasks mirror | Not part of the task text, see decision 6 |
| HubSpot tasks, notes, Meeting, contacts | `CRMFlow` Undo list (~line 698: notes, tasks, the new Call, contacts, companies, leads) | Not part of the task text, see decision 6 |

### 3.3 Everything else that reads a call (the "lists and search" of acceptance line 2)

`history.json` (Home, past calls, menu bar, stats `CallStats`, series), the Python index and the project memory
store (`EvidenceService`: a state-only pass for hidden calls via `EvidenceLists.hiddenCalls`; there is a `delete`
command in `Evidence.swift:258`, to be read at the code step), the commitments register (a call's items; the reassign
code moves them), Up next / continue offers (`CallEngineContinue.swift` already ends the offer for "hidden or
deleted"), the live scan that finds transcripts in project folders, Notion mirror, and the server copy.

### 3.4 Busy states that exist

A running call, notes in work (`notesInWork`), a Notion write (`notionWrites`), a Notion notes fill queue
(`notionFillQueue`), a running sync (`CallSyncService.running`), the per-call CRM queue (`CRMCallQueue`), a recording
upload to Drive. Deleting under any of these is a race.

## 4. Design

### 4.1 Places and the selection model (pure logic, in LiveTipsCore, CoreChecks-tested)

```
enum DeletePlace { pacenote, local, notion, hubspot, server, (drive) }
struct DeleteOption { place, exists: Bool, connected: Bool, defaultOn: Bool, note: String? }
struct DeleteSelection { chosen: Set<DeletePlace> }   // validated: see rules
```

Rules (the part the CoreChecks cover):

- A place is listed only if the call has it: Notion if `notionURL` or a `.notion.json` page id; HubSpot if `.crm.json`
  has a `callId`; server if `CallSyncService.canDelete`; local if any file of the call exists; Drive if `.drive.json`.
- Each place is independent: the PM may tick only Notion, or only HubSpot, and the call stays in Pacenote (the
  acceptance lines give each place its own tick). Only `local` and `pacenote` are linked (next rule).
- Defaults: `pacenote`, `local`, `server` on (own data); `notion`, `hubspot` (and Drive) off, explicit tick only.
- Dependencies: ticking `local` forces `pacenote` (files gone, a record pointing at nothing would be broken).
  `pacenote` without `local` means "remove from the app, keep the files": the record stays in `history.json` as
  `hidden = true` (today's hide), because it is also the ignore list: `scanDisk` adds a record for every transcript
  in a live folder that is not already `known`, so a removed record would come back at the next scan while its files
  exist (within 45 days of the call), and `EvidenceLists.hiddenCalls` builds the project memory exclusion from hidden
  records (`EvidenceService.swift:475`, state-only pass in `hiddenChanged`). So "Pacenote" never hard-removes the
  record; it hides it and adds the register cleanup. After `local` the record is kept as hidden with a `deleted`
  marker (call key, no title shown anywhere) until the project memory has dropped the call's parts (below).
- A place that exists but cannot be reached (Notion or HubSpot not connected, wrong portal, no server sign-in) is shown
  disabled with the reason, never silently skipped.
- Nothing is selected for execution before the confirm button; the sheet only reads.

### 4.2 The sheet

Opened from the call page `...` menu and the context menu of Home, Past calls and Volya lists (a new `Delete call…`
item beside the existing "Hide here"). Rows: one per place, a checkbox,
a one-line description of what goes (for Notion the page title and the page is moved to Notion's trash; for HubSpot
"Call activity with the notes and the participants' names"; for local the count and size of files and "moved to the
Trash"). A red Delete button with the call title, disabled while nothing is ticked. Cancel is the default.

### 4.3 Execution order and the journal

1. **Preflight** (main thread free: all reads off the main thread, the PB-164 pattern). Refuse with a reason when the
   call is live, notes are in work, a Notion write, sync or CRM write of this call is running; offer "try again".
2. **Snapshot to a journal** `~/Library/Application Support/.../delete-journal.json`: call key, project, title, the
   chosen places, and the ids each remote deletion needs (Notion page id from the URL and `.notion.json`; HubSpot
   `callId` + `portalId`; server `callID` + `orgID`), and the file list to trash. The journal is written before
   anything is deleted, so Retry and a crash recovery never depend on sidecars that were already trashed.
3. **Remote first, local last.** Order: HubSpot, Notion, server, then local files, then the record and the other
   indexes. Reason: a failed remote step must not lose the id needed to retry it, and the local files are the only
   copy a PM cannot get back from a remote system.
4. **Each step is independent**: one failure does not stop the others; each ends `deleted`, `already gone`, `failed(reason)`
   or `skipped`. The journal row is updated after each step.
5. **Tombstone**: when the record is removed but a remote step failed, a tombstone (call key, places left) stays in
   the journal and blocks Auto/Update/fill for that key. Without it `upsertCall` finds the HubSpot Call by key and
   recreates it when the stored id 404s (`CRM.swift:520-522`), and the notes fill could rewrite a Notion page.
   The tombstone is dropped when every chosen place is done or the PM cancels the retry.
6. **Result sheet**: a row per place with a tick or a reason, `Retry` for failed rows (runs only those from the
   journal), `Done`. The journal entry is removed when nothing is left to retry.

### 4.4 Per place

- **Local**: build the list of this call's files by key (`CallReassign.belongs` for the call folder, `.work/`, flat
  `live/`, and `video/` for `<stem>.recording*`; the `.judge/` folder). When the call folder
  holds only this call (no other call key, no preparation) the folder is moved to the Trash as one item (what the
  acceptance lines say); when it is shared, only this call's files go, each with
  `FileManager.trashItem(at:resultingItemURL:)` (not used anywhere in the app yet), and the folder stays. A volume without a Trash
  (some cloud or external disks) makes `trashItem` fail: that is reported as `failed("cannot move to the Trash")`;
  there is **no fallback to `removeItem`**. After trashing, a Put Back from Finder would bring the files back and the
  hidden record keeps the call out of the lists (decision 5).
- **Pacenote**: set `hidden = true` on the record (`CallHistory.hide` already calls
  `EvidenceService.hiddenChanged`, the state-only exclusion pass), remove the call's items from the register, end
  Up next/continue offers (`CallEngineContinue` already ends an offer for a hidden or deleted call). Project memory
  has no per-call delete: `EvidenceCommand.delete` and `EvidenceService.delete(_:)` remove the whole store of a
  project (`EvidenceService.swift:331`). So the call's parts are excluded by the hidden list and are dropped by the
  next index pass when the files are gone (to verify at the code step against `evidence/ingest.py`; if parts stay,
  a per-call purge becomes a follow-up and the sheet says "excluded from search").
- **Notion**: take the page id from `notionURL` (reuse the parser of the continued-call code,
  `ResumableCall.page(notionURL:...)` used at `CallEngineContinue.swift:291`, not a new one; a continued call has
  one page and one record for both parts, to verify) and call `PATCH /pages/{id}` with
  `{"in_trash": true}` through `NotionAPI.call` after `NotionAuth.ensureFresh`, as `NotionTasks.swift:219` does. A
  404 or an already-archived page counts as `already gone`. A 403 (page not shared with the integration) is
  `failed` with the Notion text. Notion's own trash retention is to be verified at the code step and shown in the
  sheet text only if confirmed.
- **HubSpot**: read `.crm.json`; run `CRMPortal.verify(link:connector:)` (a link from another portal fails with the
  portal mismatch error, never deletes in the wrong portal); take the per-call turn of `CRMCallQueue`; `delete(type:
  "calls", id: callId)`. 404 is `already gone`. If no `callId` is stored but the call was logged, the same search by
  `hs_call_external_id = pacenote:<id>` that `upsertCall` uses finds it. HubSpot's recycle-bin retention is to be
  verified at the code step. `HubSpotConnector.scopes` (`CRM.swift:299`) names no scope for calls, yet the app
  already writes Calls with that key; that the same key may DELETE is to be confirmed against a test portal at the
  code step (a 403 is shown as a failed row with HubSpot's text).
- **Server**: `CallSyncService.deleteFromServer`, unchanged; its string error is shown. It already keeps files on the
  Mac and stops re-sending.

### 4.5 Existing menu items

"Delete from server…" stays (a server-only action is still useful); the new sheet reuses its code, not a copy of it.
"Hide here" stays as the quick Pacenote-only action (no sheet, no journal, as today); "Delete call…" is added beside
it. Menu strings use the single character "…", as the existing keys do.

### 4.6 Threading

All file enumeration, `trashItem`, journal reads and writes run on a background queue. The code step extends the
PB-164 main-thread guard (`MainThreadFileIOChecks`, `MainThreadCallGraph`) with the new entry points so a
`removeItem`, `trashItem` or `contentsOfFile` on the main thread fails CoreChecks.

## 5. Data and privacy

- A deletion sends nothing new to a third party: Notion and HubSpot get an id, the server gets its existing call.
  Nothing from the transcript is sent.
- The journal holds ids and the call title only, never transcript text, and is removed when the work is done. Logs
  name the call by `AppLog.stem`, never by title or participants.
- Trash keeps the audio and transcript on this Mac until the PM empties it; the sheet says so. Deleting from Notion and
  HubSpot may be recoverable by their own trash for a time (to be verified); the sheet must not promise "gone forever"
  for those.
- Secrets: tokens only through `NotionAuth` and the HubSpot connector, nothing printed.

## 6. UI texts (EN / UK)

No long dashes in either language. New keys in `Resources/i18n/en.json` and `uk.json` together.

| Key | EN | UK |
|---|---|---|
| `call.delete.menu` | Delete call… | Видалити дзвінок… |
| `call.delete.title` | Delete this call? | Видалити цей дзвінок? |
| `call.delete.sub` | Choose where "{title}" is deleted. Nothing is deleted until you confirm. | Оберіть, де видалити "{title}". Нічого не видаляється, доки ви не підтвердите. |
| `call.delete.pacenote` | Pacenote (lists, search, project memory) | Pacenote (списки, пошук, пам'ять проєкту) |
| `call.delete.local` | Files on this Mac ({n} files, {size}), moved to the Trash | Файли на цьому Маку ({n} файлів, {size}), у Кошик |
| `call.delete.notion` | Notion page (moved to Notion's trash) | Сторінка Notion (у кошик Notion) |
| `call.delete.hubspot` | HubSpot call activity | Активність дзвінка в HubSpot |
| `call.delete.server` | Copy on the Pacenote server | Копія на сервері Pacenote |
| `call.delete.external` | Needs your tick | Потрібна ваша позначка |
| `call.delete.unavailable` | Not available: {why} | Недоступно: {why} |
| `call.delete.busy` | This call is still being written ({what}). Try again in a minute. | Цей дзвінок ще записується ({what}). Спробуйте за хвилину. |
| `call.delete.confirm` | Delete | Видалити |
| `call.delete.result` | Result | Результат |
| `call.delete.done` | Deleted | Видалено |
| `call.delete.gone` | Already gone | Уже немає |
| `call.delete.failed` | Failed: {why} | Не вдалося: {why} |
| `call.delete.retry` | Retry | Повторити |
| `call.delete.trashNote` | The files stay in the Trash until you empty it. | Файли лишаються в Кошику, доки ви його не очистите. |
| `call.delete.noTrash` | This disk has no Trash. Nothing was deleted from it. | На цьому диску немає Кошика. З нього нічого не видалено. |

## 7. Tests that will prove it

CoreChecks (pure logic, no GUI, no network; the repo's gate runs them):

1. Selection: defaults (own data on, Notion and HubSpot off); a place the call does not have is not listed;
   ticking `local` also ticks `pacenote`; Notion alone and HubSpot alone are valid selections; an unreachable place is disabled with a reason and never executed.
2. File selection by key: two calls the same day with the same slug in one folder, a preparation in the same folder,
   `.work/`, the flat layout and `video/`; only the chosen call's files are listed; the folder is removed only when
   empty of other calls.
3. The sidecar list against the code: every suffix used in `CallLayout.sidecar` calls is covered by the file
   selection (a new suffix fails the check).
4. Order and journal: with a fake executor, remote steps run before local; the journal is written before the first
   deletion; one failing step does not stop the rest; Retry runs only failed steps and reads ids from the journal
   when the sidecars are gone.
5. Idempotence: Notion 404 and HubSpot 404 are `already gone`; a second run after full success does nothing.
6. HubSpot: a link from another portal fails with the mismatch error and sends no DELETE (fake connector).
7. Tombstone: a failed HubSpot delete blocks `upsertCall`/Auto for that call key until retried or cancelled.
8. Nothing before confirm: building the plan and showing the sheet performs no write (fake executor records none).
9. Trash failure: `trashItem` error is `failed`, and `removeItem` is never called (fake file manager).
10. Main thread: the new code paths are in the PB-164 main-thread checks.
11. i18n: every `call.delete.*` key exists in en and uk, and no string contains a long dash.

Proof by hand (QA, no app launch from the agent): the gate's appshots for the sheet and the result states.

## 8. Phases

1. **Selection and journal** (LiveTipsCore, CoreChecks 1, 4, 8): places, defaults, file selection by key, journal.
2. **Local and Pacenote deletion** (Trash, record, register, Evidence, Up next), tests 2, 3, 9, 10.
3. **Remote deletions** (Notion, HubSpot, server) with tombstone, tests 5, 6, 7.
4. **Sheet, result view, menus, strings, docs EN/UK, CHANGELOG**, test 11.

Phases 1 to 3 can be one branch; each phase is gated before the next.

## 9. Risks

- **Shared call folder**: trashing a whole folder would remove another call's files. Mitigation: per-key selection,
  test 2.
- **Re-creation**: HubSpot's `upsertCall` and the Notion fill can recreate what was deleted. Mitigation: tombstone.
- **Wrong portal / wrong workspace**: HubSpot delete in the wrong portal. Mitigation: `CRMPortal.verify`.
- **Races** with a live call, notes, sync: preflight refusal.
- **Partial failure**: journal and Retry; the result is honest per row.
- **Trash on cloud or external volumes**: failure reported, no hard delete.
- **Rescan after Put Back**: the call reappears; documented.
- **Notion page not shared with the integration** or the PM edited it by hand: the PM's own edits in Notion are lost
  to Notion's trash; the sheet says the page, not just the content, is archived.
- **Scope creep**: decisions, risks and tasks created from the call live on in Notion and HubSpot unless decision 6 is
  taken.

## 10. What this does not change

Server data deletion (B7a) and its account-level delete; the PM's own Google Drive copies (unless decision 7); bulk
deletion; the HubSpot and Notion integrations' connection settings.

## 11. Decisions for Bohdan (each with a recommendation)

1. **Is the server copy its own checkbox?** The task lists four places plus "server copy (if any)". Recommendation:
   yes, a fifth row, on by default only when the call is on the server, because it is Pacenote's own data.
2. **What does "Pacenote" ticked without "local files" mean?** Recommendation: the same as today's hide (the record
   stays as `hidden`, which is what keeps the live scan from re-adding the call and feeds the project memory
   exclusion), plus the register cleanup; the files stay. The sheet says so in one line.
3. **Is "what exactly" (transcript, notes, recordings, from the roadmap) a per-file choice or only per place?**
   Recommendation: per place only for this version (the acceptance criteria say so); a per-kind split inside Local
   (for example keep the notes, delete the audio) as a follow-up.
4. **How is a place shown when its integration is disconnected or the portal is wrong?** Recommendation: shown but
   disabled with the reason and a link to Settings, never hidden, so the PM knows a copy remains.
5. **Local files and Trash Put Back.** Recommendation: accept that Put Back brings the files back and, because the
   record is kept as hidden, the call stays out of lists until the PM unhides it (a small "Deleted calls" list in
   Settings is a follow-up); no other safeguard.
6. **Pages and activities made from the call** (Notion decision, risk and task pages in `.notion.json`; HubSpot tasks,
   notes, Meeting, contacts from the CRM update). The task names only the call page and the Call activity.
   Recommendation: leave them, say so in the sheet ("Tasks and decisions made from this call stay"), and take a
   follow-up task that lists them in the sheet as an optional extra tick, since they may now be used elsewhere.
7. **Google Drive copy** of the recording and transcript (`.drive.json`). Recommendation: a sixth row, off by default
   like the other external systems, in a follow-up (it needs the Drive file ids and the `drive.file` scope can delete
   only what Pacenote made, which is exactly this).
8. **Delete only Notion or only HubSpot, leaving the call in Pacenote.** The acceptance lines allow it.
   Recommendation: yes, supported (the tombstone then stops Auto and fill from recreating the external copy; the PM
   lifts it with an explicit "Update HubSpot").

Stated defaults (not questions, change them only if you object): a failed journal entry is kept until Retry or Cancel and
a finished one is removed at once; 404 from Notion or HubSpot is "Already gone"; phases 1 to 3 go in one branch and the
sheet is last; "Hide here" stays as the quick action; `PRIVACY.md` and `PRIVACY.uk.md` get one line at the code step
(Pacenote can delete a call's copies in Notion and HubSpot on request, through the same connections).

Until these are answered nothing under `app/` changes.
