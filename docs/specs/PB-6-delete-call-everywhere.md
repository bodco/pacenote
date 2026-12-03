# PB-6: Delete a call everywhere (Pacenote, Notion, local files, HubSpot)

Status: design note only. No product code until Bohdan's OK on this note (section 11). The open questions in 11.2
carry a recommendation each; the recommendation is the plan unless Bohdan objects, so the code step does not wait for
every answer. CHANGELOG and the UK docs are deferred to the code step (they describe a shipped change; nothing ships
here).

Fix round 1 (review): the server step no longer depends on the call's state file (4.4 Server); the Notion row needs a
confirmed page of this call and a 404 is never "already gone" (4.4 Notion); a durable ledger, separate from the retry
journal, stops any automatic re-creation after a successful delete (4.3); the project memory gets a per-call purge,
because a hidden source is never cleaned by the next index pass (4.4 Pacenote).

## 1. Problem

Today a call leaves the app only by "hide" (the menu label is "Hide here", key `home.hide`): the record stays in
`history.json` with `hidden = true` and every file, the Notion page and the HubSpot Call stay (`CallHistory.hide`,
`HomeData.swift:495`; the class comment says "Removing a call from the list only hides it; no file is deleted"). The
server copy has its own action ("Delete from server…", key `sync.call.delete`, `CallPage.swift:1162`,
`CallSyncService.deleteFromServer`, `CallSyncService.swift:432`). A call recorded by mistake, or one the PM does not
want, therefore lives on in four or five places and the PM has to clean each by hand.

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
| Notion call page | `Record.notionURL`, set from the `url` that `wrapup_notion` prints (`CallEngine.swift:1221`, also `CallReassignUI.swift:183`). The script either **creates** a page in the Meetings DB or **appends a "Pacenote" section to an existing page** of that meeting (for example the Notion AI page the calendar made). Its JSON line has `url` and `page_id` on both paths and `created` (true on the create path, line 1167; set to false on the append path, line 1263); the app keeps only the url today. On an appended page the blocks Pacenote wrote and its transcript sub-pages are recorded in `<stem>.notion-blocks.json` (`page_id`, `ids`, `transcript_pages`, footer; `wrapup_notion.set_owned`) | None for the call page. `NotionTasks.swift:219` does `PATCH /pages/{id}` with `{"in_trash": true}`; `wrapup_notion` already archives its own transcript sub-pages and deletes its own blocks by recorded id when it regenerates |
| Notion pages for decisions and risks | `<stem>.notion.json` (`NotionCallLinks`, `NotionDecisions.swift:5`): pages that `decision_notion` and `risk_notion` made, one per item. **Not the call page** | Not part of the task text, see decision D2 |
| HubSpot Call | `<stem>.crm.json`: `callId`, `portalId`, `callKey`, associations (`CRMCallTarget`, `CRM.swift:147`) | The connector has `delete(type:id:)` (`CRM.swift:510`, `DELETE /crm/v3/objects/{type}/{id}`), used by Undo for a Call Pacenote created (`CRMFlow.swift:572`). `CRMPortal.verify` is required before a write |
| Pacenote server | `CallSync.State` (`callID`, `orgID`, `skip`, `removed`, `deletedElsewhere`) in the call's state file (`CallSync.statePath(transcript:)`, a file beside the call) | `CallSyncService.deleteFromServer` (`DELETE /v1/calls/{id}`): it reads the state file and returns `sync.readFailed` when the file is missing, returns `nil` (looks like success) when a sync of the call is running, and is offered only when `canDelete` (signed in **and** `CallSync.canDelete(state)`) |
| Google Drive | `<stem>.drive.json`, `DriveRecordings` uploads the recording (and optionally the transcript) to the PM's own Drive folder; `GoogleCore.deleteURL(id:)` exists | Not part of the task text. See decision D3 |
| HubSpot tasks, notes, Meeting, contacts | `CRMFlow` Undo list (~line 698: notes, tasks, the new Call, contacts, companies, leads) | Not part of the task text, see decision D2 |

### 3.3 Everything else that reads a call (the "lists and search" of acceptance line 2)

`history.json` (Home, past calls, menu bar, stats `CallStats`, series), the project memory store (`EvidenceService`;
the Python index `spikes/m0/livetips_m0/evidence/`), the commitments register (a call's items; the reassign code moves
them), Up next / continue offers (`CallEngineContinue.swift` already ends the offer for "hidden or deleted"), the live
scan that finds transcripts in project folders, the Notion mirror, and the server copy.

What the project memory does with a hidden call today (read in `evidence/ingest.py` for this round):

- `apply_state` (line 1043) moves the sources of a hidden call to `state='excluded'` (reason "hidden call") and back to
  `active` when the call leaves the hidden list. Text, snippets and claims stay in the store.
- `ingest` marks a vanished file `deleted` **only when its source is `active`** (line 378: "a revoked or hidden source
  stays denied when its file goes away"). So a hidden call whose files are trashed stays `excluded` with all its text.
- `vacuum` (`evidence/__main__.py:322`) purges the text, snippets, claims and edges of `revoked` sources only.
- `EvidenceCommand.delete` / `EvidenceService.delete(_:)` remove the whole store of a project, not one call.

So hiding plus trashing the files never removes the call's text from the project memory; it only keeps it out of the
results while the call stays hidden. A per-call purge is needed (4.4 Pacenote).

### 3.4 Busy states that exist

A running call, notes in work (`notesInWork`), a Notion write (`notionWrites`), a Notion notes fill queue
(`notionFillQueue`), a running sync (`CallSyncService.running`), the per-call CRM queue (`CRMCallQueue`), a recording
upload to Drive. Deleting under any of these is a race.

## 4. Design

### 4.1 Places and the selection model (pure logic, in LiveTipsCore, CoreChecks-tested)

```
enum DeletePlace { pacenote, local, notion, hubspot, server, (drive) }
struct DeleteOption { place, exists: Bool, reachable: Bool, why: String?, defaultOn: Bool, kind: NotionKind? }
enum NotionKind { ownPage, sectionOnPMPage, unconfirmed }
struct DeleteSelection { chosen: Set<DeletePlace> }   // validated: see rules
```

`exists` (the call has a copy there) and `reachable` (Pacenote can delete it now) are separate. A place is listed when
it exists; it is enabled only when it is also reachable. Rules (the part the CoreChecks cover):

- **Exists**:
  - local: any file of the call exists;
  - pacenote: the record exists;
  - notion: `Record.notionURL` is set (never from `.notion.json`, which holds decision and risk pages, not the call page);
  - hubspot: `.crm.json` has a `callId`, or the call was logged (the search by `hs_call_external_id` in 4.4);
  - server: the pure `CallSync.canDelete(state)` (a `callID`, not `removed`, not `deletedElsewhere`), **without** the
    sign-in condition;
  - drive: `.drive.json`.
- **Reachable**:
  - notion: Notion connected and the page confirmed as this call's (`NotionKind` is not `unconfirmed`, 4.4 Notion);
  - hubspot: HubSpot connected and `CRMPortal.verify` passes;
  - server: signed in to the same account that holds the call's `orgID` (checked against `me`; when `me` cannot be
    read, not reachable).
  An existing place that is not reachable is shown disabled with `why` and, where it helps, a link (Settings, Open in
  Notion), so the PM sees that a copy remains. It is never hidden and never executed.
- Each place is independent: the PM may tick only Notion, or only HubSpot, and the call stays in Pacenote. Only `local`
  and `pacenote` are linked (next rule).
- Defaults: `pacenote`, `local`, `server` on (own data); `notion`, `hubspot` (and Drive) off, explicit tick only.
- Dependencies: ticking `local` forces `pacenote` (files gone, a record pointing at nothing would be broken).
  `pacenote` without `local` means "remove from the app, keep the files": today's hide (the record stays in
  `history.json` as `hidden = true`, because it is also the ignore list for `scanDisk`, and `EvidenceLists.hiddenCalls`
  builds the project memory exclusion from hidden records), plus the register cleanup. It stays reversible.
  `local` (with `pacenote`) is the full delete: the record is kept as hidden with a `deleted` marker (no title shown
  anywhere) and the call's key goes into the ledger (4.3), which drives the per-call purge from project memory.
- Nothing is selected for execution before the confirm button; the sheet only reads.

### 4.2 The sheet

Opened from the call page `...` menu and the context menu of Home, Past calls and Volya lists (a new `Delete call…`
item beside the existing "Hide here"). Rows: one per place, a checkbox, a one-line description of what goes:

- Notion own page: the page title and "moved to Notion's trash";
- Notion section on the PM's page: "Pacenote's section and transcript sub-page; the page itself stays";
- HubSpot: "Call activity with the notes and the participants' names";
- local: the count and size of files and "moved to the Trash".

A red Delete button with the call title, disabled while nothing is ticked. Cancel is the default.

### 4.3 Execution order, the retry journal and the deleted-call ledger

Two stores with different lives, both in `~/Library/Application Support/...`, written atomically off the main thread:

- **Retry journal** `delete-journal.json`: one entry per running or failed deletion. It holds the call key, project,
  title, the chosen places, every id each remote step needs, and the file list to trash:
  - Notion: page id and kind; for a section, the block ids and transcript sub-page ids copied from
    `.notion-blocks.json`;
  - HubSpot: `callId` and `portalId`;
  - server: `callID` and `orgID`, plus the state file path.
  It is written before anything is deleted, so Retry and a crash recovery never read sidecars that may be in the Trash
  already. An entry is removed when nothing is left to retry or the PM cancels the retry.
- **Deleted-call ledger** `deleted-calls.json`: one row per call key with each place that was deleted (or found
  already gone) and when. It is **not** removed when the journal entry is. It survives success, restart and a Put Back
  from the Trash, and only an explicit PM action lifts a place from it. It is what stops re-creation:
  - HubSpot: Auto, Update and the CRM queue refuse to run `upsertCall` for a key whose row has `hubspot`. Without
    this, `upsertCall` reads the stored id, gets 404, searches by key, finds nothing and **creates a new Call**
    (`CRM.swift:516-529`). The same check covers a key with a pending HubSpot step, so a failed delete is also
    protected.
  - Notion: the page write (`CallEngine` after the call, `CallReassignUI.writeNewPage`), the notes fill
    (`fillNotionNotes`, the `notionFillQueue` drain after a relaunch) and Regenerate refuse for a key with `notion`.
  - Server: `CallSyncService.sync` refuses for a key with `server` (the state file may be in the Trash and never got
    `removed`, so after a Put Back the call would be sent again).
  - Project memory: every key with `local` is in the purge list (4.4 Pacenote).
  - **A row with `local` blocks every automatic outbound writer for that key** (HubSpot, Notion, server sync, Drive
    upload), also for places the PM did not tick. A call whose files went to the Trash is never sent anywhere again by
    itself, even after a Put Back or a cancelled Retry. (The bulk sync already skips hidden records,
    `CallSyncService.swift:128` and `:656`; the ledger also covers a single-call `sync(t)`.)
  - **Where the check sits**: at the choke points, not at each caller: `HubSpotConnector.upsertCall` callers go
    through `CRMCallQueue`; every Notion write by `notionURL` (the page write, fill, Regenerate, `CallPageSync` edit
    sync, the output-language rewrite at `OutputLanguageView.swift:126`) goes through one gate function the code step
    adds; `CallSyncService.sync` and `run`. A CoreCheck lists the callers of `NotionAPI.call` and `PyTool.run` with
    `notion: true` so a new writer that skips the gate fails.
  - **Links after a remote-only delete**: after the Notion place is deleted, `notionURL` is cleared on the record (the
    call page shows no Notion line); after HubSpot, the `callId` in `.crm.json` is cleared. The ids stay in the ledger.
  - Lifting: "Update HubSpot", "Write to Notion" or "Sync" on such a call first asks "This call was deleted from
    {place} on {date}. Send it again?"; only Yes removes that place from the ledger. Nothing automatic lifts it.

Steps:

1. **Preflight** (all reads off the main thread, the PB-164 pattern). Refuse with a reason when the call is live,
   notes are in work, a Notion write, sync or CRM write of this call is running; offer "try again".
2. **Journal entry** written (above), and a ledger row with the chosen places marked `pending` (the block for
   re-creation starts before the first network call).
3. **Remote first, local last.** Order: HubSpot, Notion, server, then local files, then the record and the other
   indexes. A failed remote step keeps its ids in the journal; the local files are the only copy a PM cannot get back
   from a remote system.
4. **Each step is independent**: one failure does not stop the others. Each ends `deleted`, `already gone`,
   `failed(reason)` or `skipped`. The journal and the ledger row are updated after each step; `deleted` and
   `already gone` set the place in the ledger for good.
5. **Result sheet**: a row per place with a tick or a reason, `Retry` for failed rows (runs only those, with the ids
   from the journal), `Done`. Cancel the retry removes the journal entry; the ledger keeps the places that were
   deleted and drops the `pending` mark of the places that were not, so Auto works again only for what still exists.

### 4.4 Per place

- **Local**: build the list of this call's files by key (`CallReassign.belongs` for the call folder, `.work/`, flat
  `live/`, and `video/` for `<stem>.recording*`; the `.judge/` folder). When the call folder holds only this call (no
  other call key, no preparation), the folder is moved to the Trash as one item (what the acceptance lines say). When
  it is shared, only this call's files go, each with `FileManager.trashItem(at:resultingItemURL:)` (not used anywhere
  in the app yet), and the folder stays. A volume without a Trash (some cloud or external disks) makes `trashItem`
  fail: that is reported as `failed("cannot move to the Trash")`; there is **no fallback to `removeItem`**. After a
  Put Back from Finder, the hidden record and the ledger keep the call out of the lists, search, sync and both
  integrations (decision D1).
- **Pacenote**: set `hidden = true` on the record (`CallHistory.hide` already calls `EvidenceService.hiddenChanged`,
  the state-only exclusion pass), remove the call's items from the register, and end Up next and continue offers
  (`CallEngineContinue` already ends an offer for a hidden or deleted call). Project memory:
  - With `pacenote` only (no `local`): today's hide, nothing purged, reversible by unhide.
  - With `local`: a **per-call purge** in the evidence package, modeled on the `revoked` path:
    1. A new command `evidence forget --calls <stems>` (the full list from the ledger, like `hidden_calls`) keeps the
       list in meta `forgotten_calls` and moves every source of those call keys to a new state `forgotten`.
    2. `forgotten` is never restored by `apply_state` (its restore branch only touches `excluded` with reason "hidden
       call"). `born_state` checks the list before the hidden list, so a file that comes back by Put Back, or a rebuild
       (`rebuild` keeps the source rows), is born `forgotten`, never `active`.
    3. `vacuum` purges `forgotten` sources the way it purges `revoked` ones (revisions, snippets, claims and edges
       left with no evidence, topic sentences that cite them; the topics go `stale`). The app runs this purge right
       after the forget, not only at the monthly vacuum.
    The sheet row for Pacenote then says "removed from lists, search and project memory". An unhide of such a call is
    not offered in this version (decision D1). Lifting it later means removing the key from the ledger, after which
    the next pass ingests the files again as new.
- **Notion**: the page id and whether Pacenote created the page come from the write itself. The code step stores
  `page_id` and `created` from the `wrapup_notion` output on the record (today only `url` is kept; both callers above
  get the fields). Three kinds:
  - `ownPage` (`created` true, `page_id` matches the id in `notionURL`): GET `/pages/{id}` first. In trash or archived
    means `already gone`; a live page is archived with `PATCH /pages/{id}` `{"in_trash": true}` through `NotionAPI.call`
    after `NotionAuth.ensureFresh`, as `NotionTasks.swift:219` does.
  - `sectionOnPMPage` (`created` false, and `.notion-blocks.json` has the same `page_id`): the page is the PM's (or
    Notion AI's) and is **never archived**. Only Pacenote's recorded blocks are deleted and its transcript sub-pages
    archived, the same ids `wrapup_notion` already removes when it regenerates; the ids are copied into the journal.
  - `unconfirmed` (a call written before the code step, so `created` and `page_id` are unknown, or the ids do not
    match): the row is shown disabled with "Pacenote cannot confirm this is the call's own page" and Open in Notion
    (decision D4).
  A 404 or `object_not_found` is **never** `already gone`: the app already reads it as "no access"
  (`CallPageSync.reason`, `CallPageEdit.swift:203`), and an integration that lost access to the page also gets 404.
  It is `failed` with the existing `callEdit.err.noAccess` text and Retry. `already gone` only comes from a Notion
  answer that shows the object in trash or archived. A 403 is `failed` with Notion's text. Notion's own trash
  retention is to be verified at the code step and shown in the sheet only if confirmed.
- **HubSpot**: read the ids from the journal (`.crm.json` at the start); run `CRMPortal.verify(link:connector:)` (a
  link from another portal fails with the portal mismatch error and never deletes in the wrong portal); take the
  per-call turn of `CRMCallQueue`; `delete(type: "calls", id: callId)`. A 404 after the portal check passed is
  `already gone` only after one search by `hs_call_external_id` also finds no Call (the reconcile path of
  `upsertCall` can leave the Call under another id); a Call found that way is deleted too. If no `callId` is stored but the call was
  logged, the search by `hs_call_external_id = pacenote:<id>` that `upsertCall` uses finds it. HubSpot's recycle-bin
  retention is to be verified at the code step. `HubSpotConnector.scopes` (`CRM.swift:299`) names no scope for calls,
  yet the app already writes Calls with that key; that the same key may DELETE is to be confirmed against a test
  portal at the code step (a 403 is shown as a failed row with HubSpot's text).
- **Server**: one server operation for both entry points. `CallSyncService.deleteServerCopy(callID:orgID:statePath:)`
  returns an explicit result:

  ```
  enum ServerDeleteResult { deleted, alreadyGone, busy, failed(String) }
  ```

  - **Ids from the journal**, never from the state file, so Retry works after Local trashed the state file.
  - **Account check before the DELETE**: the journal snapshots `me.userID` at confirm time. On every run `me` must be
    readable and have the same `userID`. A non-empty `orgID` must be one of `me`'s orgs, and the request carries its
    org query. An empty `orgID` is the personal space, as the existing code treats it (`a.orgID.isEmpty ? nil`,
    `isPersonal ?? true`), and is sent with no org query. If `meNow()` is nil, the user differs, or the org is not
    `me`'s, the result is `failed` ("signed in to a different account" or the network text) and no DELETE is sent.
    Whether `CallSync.State` records the user who sent the call is to be read at the code step; if it does, that user
    is checked too, otherwise the first run trusts the signed-in user, as today's "Delete from server…" does.
  - **Answer**: mapped by the existing `CallSync.afterDelete`. 204 means `deleted`; 410 and 404 mean `alreadyGone`,
    trusted only because the account and org check above passed.
  - **Busy**: a running sync of this call gives `busy`, shown as a failed row ("a sync of this call is running") with
    Retry. It is never `nil` and never a quiet success.
  - **State write**: the `removed` state is written with `CallSync.commit` when the state file still exists. When it is
    already in the Trash, nothing is written there, and the ledger's `server` place is what stops a resend (4.3). A
    failed state write after a successful DELETE is `deleted` with a note, not `failed`, because the server copy is
    gone and the ledger holds the fact.
  - **The old action**: "Delete from server…" becomes a thin wrapper that reads the ids from the state file and calls
    the same operation, so there is one copy of the logic.

### 4.5 Existing menu items

"Delete from server…" stays (a server-only action is still useful) and uses the operation above. "Hide here" stays as
the quick Pacenote-only action (no sheet, no journal, no ledger, as today); "Delete call…" is added beside it. Menu
strings use the single character "…", as the existing keys do.

### 4.6 Threading

All file enumeration, `trashItem`, journal and ledger reads and writes run on a background queue. The code step extends
the PB-164 main-thread guard (`MainThreadFileIOChecks`, `MainThreadCallGraph`) with the new entry points so a
`removeItem`, `trashItem` or `contentsOfFile` on the main thread fails CoreChecks.

## 5. Data and privacy

- A deletion sends nothing new to a third party: Notion and HubSpot get an id, the server gets its existing call id.
  Nothing from the transcript is sent.
- The retry journal holds ids and the call title only, never transcript text, and its entry is removed when nothing is
  left to retry. The ledger holds call keys, place names, dates and the remote ids, and stays, because it is what
  keeps a deleted call from being sent again. A call key carries the call's date and its title slug, so the ledger
  does reveal the title in short form; it stays on this Mac, is never sent and never logged. Logs name the call by `AppLog.stem`, never by title or participants.
- After a delete with Local, the call's text is purged from the project memory (4.4 Pacenote), not only hidden.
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
| `call.delete.notionSection` | Pacenote's section on the Notion page (the page itself stays) | Розділ Pacenote на сторінці Notion (сама сторінка лишається) |
| `call.delete.notionUnconfirmed` | Pacenote cannot confirm this is the call's own page. Open it in Notion to delete it. | Pacenote не може підтвердити, що це сторінка саме цього дзвінка. Відкрийте її в Notion, щоб видалити. |
| `call.delete.hubspot` | HubSpot call activity | Активність дзвінка в HubSpot |
| `call.delete.server` | Copy on the Pacenote server | Копія на сервері Pacenote |
| `call.delete.serverSignIn` | Sign in to the account that holds this call to delete the server copy | Увійдіть в акаунт, де зберігається цей дзвінок, щоб видалити копію на сервері |
| `call.delete.serverOtherAccount` | Signed in to a different account | Вхід виконано в інший акаунт |
| `call.delete.serverBusy` | A sync of this call is running | Триває синхронізація цього дзвінка |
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
| `call.delete.sendAgain` | This call was deleted from {place} on {date}. Send it again? | Цей дзвінок видалено з {place} {date}. Надіслати його знову? |

A Notion 404 reuses the existing `callEdit.err.noAccess` text.

## 7. Tests that will prove it

CoreChecks (pure logic, no GUI, no network; the repo's gate runs them):

1. Selection: defaults (own data on, Notion and HubSpot off); a place the call does not have is not listed; ticking
   `local` also ticks `pacenote`; Notion alone and HubSpot alone are valid selections; an existing but unreachable
   place is listed, disabled with a reason and never executed. Server: a state with a `callID` while signed out is
   listed and disabled (exists, not reachable), not hidden.
2. File selection by key: two calls the same day with the same slug in one folder, a preparation in the same folder,
   `.work/`, the flat layout and `video/`; only the chosen call's files are listed; the folder is removed only when
   empty of other calls.
3. The sidecar list against the code: every suffix used in `CallLayout.sidecar` calls is covered by the file
   selection (a new suffix fails the check).
4. Order and journal: with a fake executor, remote steps run before local; the journal is written before the first
   deletion; one failing step does not stop the rest; Retry runs only failed steps and reads ids from the journal
   when the sidecars are gone.
5. Server Retry without the state file: Local succeeds and Server fails (fake API 500); the state file is in the
   fake Trash; Retry sends `DELETE /v1/calls/{callID}` with the journal's `orgID` and ends `deleted`. Busy: a running
   sync gives `busy` (a failed row), never a success. `me` nil or another account: `failed`, no DELETE sent.
6. Notion: an `ownPage` that GET shows in trash is `already gone`; a 404 (`object_not_found`) is `failed` with the
   no-access text and Retry, never `already gone`; a `sectionOnPMPage` sends only block DELETEs and sub-page
   archives, never a PATCH on the page itself; an `unconfirmed` page is disabled and sends nothing; a page id that
   is only in `.notion.json` does not make the Notion row exist.
7. HubSpot: a 404 after the portal check, with the search by external id finding nothing, is `already gone`; a 404
   whose search finds a Call under another id deletes that Call; a link from another portal fails with the mismatch error
   and sends no DELETE (fake connector).
8. Ledger and re-creation: after a fully successful delete (journal entry gone), the ledger is reloaded from disk (a
   restart); Auto and Update for that key send no POST to HubSpot (fake connector), the Notion write, fill and
   Regenerate do not start, and `sync` sends nothing to the server. The same holds while a step is `pending` or
   `failed`. A default delete (local and Pacenote, Notion and HubSpot not ticked) also blocks every automatic writer
   for that key, after a simulated Put Back too. The "Send it again?" Yes lifts only that place. Server account: an
   empty `orgID` with the same `userID` sends the DELETE with no org query; another `userID` sends nothing.
9. Idempotence: a second run after full success does nothing and reports every place `already gone` or skips it.
10. Nothing before confirm: building the plan and showing the sheet performs no write (fake executor records none).
11. Trash failure: a `trashItem` error is `failed`, and `removeItem` is never called (fake file manager).
12. Main thread: the new code paths are in the PB-164 main-thread checks.
13. i18n: every `call.delete.*` key exists in en and uk, and no string contains a long dash.

Python tests for the project memory (`spikes/m0/tests/test_evidence_forget_pb6.py`, run by the gate's Python step):

14. Ingest a project with two calls; `forget` one; the purge runs. A search for a phrase only that call had returns
    nothing; no snippet, revision, claim or edge is left with that call key; the other call is untouched. Then the
    files come back (Put Back) and `ingest` runs: the sources are born `forgotten` and search still returns nothing.
    Then `rebuild`: still nothing. Then `apply_state` with an empty hidden list: the call stays `forgotten`.

Proof by hand (QA, no app launch from the agent): the gate's appshots for the sheet and the result states.

## 8. Phases

1. **Selection, journal and ledger** (LiveTipsCore, CoreChecks 1, 4, 8, 10): places, exists and reachable, defaults,
   file selection by key, journal, ledger and its checks in CRM, Notion write and sync.
2. **Local and Pacenote deletion** (Trash, record, register, Up next, evidence `forget` and purge), tests 2, 3, 11, 12,
   14.
3. **Remote deletions** (Notion with the stored `page_id` and `created`, HubSpot, the server operation), tests 5, 6, 7,
   9.
4. **Sheet, result view, menus, strings, docs EN/UK, CHANGELOG**, test 13.

Phases 1 to 3 can be one branch; each phase is gated before the next.

## 9. Risks

- **Shared call folder**: trashing a whole folder would remove another call's files. Mitigation: per-key selection,
  test 2.
- **Re-creation**: HubSpot's `upsertCall`, the Notion write and fill, and the server sync can recreate what was
  deleted, also after a full success and a restart. Mitigation: the durable ledger (4.3), test 8.
- **Archiving the wrong Notion page**: the call's url can point at the PM's own meeting page that Pacenote only
  appended to. Mitigation: `NotionKind`, never archive a page Pacenote did not create, `unconfirmed` disabled, test 6.
- **A false "already gone"**: a Notion 404 when access was lost; a server 404 under another account. Mitigation: 404 is
  failed for Notion; account and org check before the server DELETE; tests 5 and 6.
- **Text left in project memory**: a hidden source is never cleaned by the index. Mitigation: `forget` and the purge,
  test 14.
- **Wrong portal / wrong workspace**: HubSpot delete in the wrong portal. Mitigation: `CRMPortal.verify`.
- **Races** with a live call, notes, sync: preflight refusal; a sync that starts anyway gives `busy`, not success.
- **Partial failure**: journal and Retry; the result is honest per row.
- **Trash on cloud or external volumes**: failure reported, no hard delete.
- **Put Back**: the files return but the call stays out of lists, search, sync and integrations (ledger); documented.
- **Notion page not shared with the integration** or the PM edited it by hand: the PM's own edits on a page Pacenote
  created are lost to Notion's trash; the sheet says the page, not just the content, is archived.
- **Scope creep**: decisions, risks and tasks created from the call live on in Notion and HubSpot unless decision D2 is
  taken.

## 10. What this does not change

Server data deletion (B7a) and its account-level delete; the PM's own Google Drive copies (unless decision D3); bulk
deletion; the HubSpot and Notion integrations' connection settings.

## 11. Decisions

### 11.1 Working decisions (settled by the acceptance criteria; the team follows them, Bohdan may override)

1. **The server copy is its own row**, on by default when the call is on the server, because it is Pacenote's own data
   ("Server copy (if any)" in the task).
2. **Selection is per place**, not per file kind, in this version (the acceptance criteria list places). A per-kind
   split inside Local (keep the notes, delete the audio) is a follow-up.
3. **A place that exists but cannot be reached is shown disabled with the reason** and a link to Settings or Notion,
   never hidden, so the PM knows a copy remains (acceptance line 1: "lists the places where this call exists").
4. **Notion alone or HubSpot alone is a valid delete** and the call stays in Pacenote (each place has its own tick);
   the ledger then stops Auto and fill from recreating it until the PM says "Send it again".
5. **"Pacenote" ticked without "local files"** is today's hide plus the register cleanup, reversible; the files stay.
   With local files it is the full delete with the purge from project memory (acceptance line 2: "leaves all lists
   and search").
6. Further defaults: a failed journal entry is kept until Retry or Cancel and a finished one is removed at once (the
   ledger row stays); a Notion 404 is failed with Retry; a HubSpot 404 in the verified portal with no Call found by external id, and a server 404 or 410
   for the verified account are "Already gone"; phases 1 to 3 go in one branch and the sheet is last; "Hide here"
   stays as the quick action; `PRIVACY.md` and `PRIVACY.uk.md` get one line at the code step (Pacenote can delete a
   call's copies in Notion and HubSpot on request, through the same connections).

### 11.2 Questions for Bohdan (each with a recommendation; the recommendation stands unless you object)

- **D1. Local files and Trash Put Back.** Recommendation: accept that Put Back brings the files back while the call
  stays out of lists, search, sync and integrations (hidden record and ledger). No unhide for a deleted call in this
  version; a small "Deleted calls" list in Settings that can restore one is a follow-up.
- **D2. Pages and activities made from the call** (Notion decision and risk pages in `.notion.json`; HubSpot tasks,
  notes, Meeting, contacts from the CRM update). The task names only the call page and the Call activity.
  Recommendation: leave them, say so in the sheet ("Tasks and decisions made from this call stay"), and take a
  follow-up task that lists them in the sheet as an optional extra tick, since they may now be used elsewhere.
- **D3. Google Drive copy** of the recording and transcript (`.drive.json`). Recommendation: a sixth row, off by
  default like the other external systems, in a follow-up (it needs the Drive file ids, and the `drive.file` scope can
  delete only what Pacenote made, which is exactly this).
- **D4. Notion pages of calls written before this change** (url only, so Pacenote cannot tell its own page from the
  PM's meeting page it appended to). Recommendation: the row is disabled with Open in Notion for those calls; new
  calls store `page_id` and `created` and get the full Notion delete. Alternatives for old calls: (a) treat the page
  as Pacenote's own when the page's `created_by` is the integration's bot user (to verify at the code step that the
  API returns it for these pages); (b) when `.notion-blocks.json` has the same `page_id`, delete only Pacenote's
  section, never the page.

Product code starts after Bohdan's OK on this note.
