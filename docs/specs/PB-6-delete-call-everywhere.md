# PB-6: Delete a call everywhere (Pacenote, Notion, local files, HubSpot)

Status: **approved** (owner decisions of 04.12, section 11.2). The code step follows this note and the implementation
tasks in section 12. CHANGELOG and the UK docs are deferred to the code step (they describe a shipped change; nothing
ships here).

Owner decisions 04.12 in short: D1 Put Back does not bring a deleted call back (a Deleted calls list is a follow-up);
D2 the sheet offers to delete the pages and activities made from the call too, default keep, each listed; D3 Google
Drive is a follow-up row, off by default; D4 old Notion calls get Open in Notion only. The working decisions in 11.1
are accepted.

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

Out of scope (task text): bulk deletion of many calls. Out of scope by the owner decisions of 04.12: a Deleted calls
list that restores a call (D1, follow-up), the Google Drive row (D3, follow-up), a full Notion delete for calls
written before this change (D4).

## 2. Acceptance lines (from the task, restated)

1. Delete call on the call page and in the call lists. A sheet lists the places where this call exists, each with a
   checkbox. All ticked by default except the external systems (Notion, HubSpot), which need an explicit tick.
2. Local: the call's files go to the Trash (not erased); the call leaves every list and search.
3. Notion: the call page is archived through the connected integration. HubSpot: the logged call activity is deleted.
4. Server copy (if any) is deleted with the existing server deletion.
5. The result shows what was deleted and what failed, with Retry for failures. Nothing is deleted before the
   confirmation.
6. EN and UK strings, docs, CoreChecks for the selection logic.
7. (D2, owner 04.12) The sheet lists the pages and activities made from the call (Notion decision and risk pages;
   HubSpot tasks, notes, the Meeting and contacts Pacenote created) and offers to delete them together with the call.
   Default: keep. Each item is listed by name (by type and date for entries written before the code step).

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
| Notion pages for decisions and risks | `<stem>.notion.json` (`NotionCallLinks`, `NotionDecisions.swift:5`): pages that `decision_notion` and `risk_notion` made, one per item (`{kind: {norm(text): {id, url}}}`, kinds `decisions` and `risks`). **Not the call page**. `notion_links.put` runs only after a page was created (`decision_notion.py:270`, `risk_notion.py:56`); a match to an item already in the file returns `existing` and writes nothing new | None today. Optional extra rows in the sheet (D2, 4.4 Extras) |
| HubSpot Call | `<stem>.crm.json`: `callId`, `portalId`, `callKey`, associations (`CRMCallTarget`, `CRM.swift:147`) | The connector has `delete(type:id:)` (`CRM.swift:510`, `DELETE /crm/v3/objects/{type}/{id}`), used by Undo for a Call Pacenote created (`CRMFlow.swift:572`). `CRMPortal.verify` is required before a write |
| Pacenote server | `CallSync.State` (`callID`, `orgID`, `skip`, `removed`, `deletedElsewhere`) in the call's state file (`CallSync.statePath(transcript:)`, a file beside the call) | `CallSyncService.deleteFromServer` (`DELETE /v1/calls/{id}`): it reads the state file and returns `sync.readFailed` when the file is missing, returns `nil` (looks like success) when a sync of the call is running, and is offered only when `canDelete` (signed in **and** `CallSync.canDelete(state)`) |
| Google Drive | `<stem>.drive.json`, `DriveRecordings` uploads the recording (and optionally the transcript) to the PM's own Drive folder; `GoogleCore.deleteURL(id:)` exists | Follow-up, off by default (D3). No Drive row in this version; the ledger still blocks a new upload (4.3) |
| HubSpot tasks, notes, Meeting, contacts | The call's sync log `<stem>.crm-log.json` (`CRMSyncEntry`, `CRMSync.swift:169`): `object`, `action` (`create` or `update`), `hubspotId`, `ok`, `undone`, `revision`, `portal`, capped at 200 entries (`CRMSyncLog.maxEntries`). `applyEntries` (`CRMSync.swift:355`) marks a Meeting Pacenote created (`CRMTimeline.createdKey`) as `create` and a Meeting the PM picked and Pacenote only wrote notes to as `update`. The Undo path (`CRMUndo.run`, `CRMSyncLog.undoCheck`, `CRMSync.swift:342`) already deletes a created object only while HubSpot still has the revision Pacenote wrote | None outside Undo (8 s after Apply, 24 h from the log). Optional extra rows in the sheet (D2, 4.4 Extras) |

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
enum DeletePlace { pacenote, local, notion, hubspot, server }      // drive: follow-up (D3)
struct DeleteOption { place, exists: Bool, reachable: Bool, why: String?, defaultOn: Bool, kind: NotionKind? }
enum NotionKind { ownPage, sectionOnPMPage, unconfirmed }
enum ExtraSystem { notion, hubspot }                                // D2
struct DeleteExtra { system: ExtraSystem, type: String, id: String, name: String, url: String?,
                     reachable: Bool, why: String? }                // type: decisions, risks, tasks, notes, meetings, contacts
struct DeleteSelection { chosen: Set<DeletePlace>, extras: Set<ExtraSystem> }   // validated: see rules
```

`exists` (the call has a copy there) and `reachable` (Pacenote can delete it now) are separate. A place is listed when
it exists; it is enabled only when it is also reachable. Rules (the part the CoreChecks cover):

- **Exists**:
  - local: any file of the call exists;
  - pacenote: the record exists;
  - notion: `Record.notionURL` is set (never from `.notion.json`, which holds decision and risk pages, not the call page);
  - hubspot: `.crm.json` has a `callId`, or the call was logged (the search by `hs_call_external_id` in 4.4);
  - server: the pure `CallSync.canDelete(state)` (a `callID`, not `removed`, not `deletedElsewhere`), **without** the
    sign-in condition.
  (Drive is not a place in this version, D3.)
- **Reachable**:
  - notion: Notion connected and the page confirmed as this call's (`NotionKind` is not `unconfirmed`, 4.4 Notion);
  - hubspot: HubSpot connected and `CRMPortal.verify` passes;
  - server: signed in to the same account that holds the call's `orgID` (checked against `me`; when `me` cannot be
    read, not reachable).
  An existing place that is not reachable is shown disabled with `why` and, where it helps, a link (Settings, Open in
  Notion), so the PM sees that a copy remains. It is never hidden and never executed.
- Each place is independent: the PM may tick only Notion, or only HubSpot, and the call stays in Pacenote. Only `local`
  and `pacenote` are linked (next rule).
- Defaults: `pacenote`, `local`, `server` on (own data); `notion`, `hubspot` off, explicit tick only.
- **Extras (D2, owner 04.12)**: the pages and activities made from the call, read without network from the sidecars
  at sheet time:
  - Notion: every entry of `.notion.json` (`decisions`, `risks`), name = the item text as the file keys it, plus the
    url. An entry with an empty `id` (`notion_links.put` can write one) is listed disabled and never executed.
    Notion **tasks** made from the call's commitments are not extras in this version: the register's `notionPage`
    is set by the same `link` op for a page Pacenote created and for an existing task it matched
    (`NotionTasks.swift:276` and `:292`), so Pacenote cannot prove it made the page. They stay; follow-up F4 records a
    `created` flag first.
  - HubSpot: every `.crm-log.json` entry with `action == "create"`, `ok`, not `undone`, `object` in `tasks`, `notes`,
    `meetings`, `contacts`, the latest entry per `object/hubspotId`. The Call itself is never an extra (it is the
    `hubspot` place). Updates (a deal, a contact's fields, a Meeting the PM picked) are never extras: Pacenote did
    not make that object. Companies, leads and the logged Email are not in the owner's list and stay (follow-up F4
    may add companies and leads). Tasks the automatic HubSpot task add creates (`HubSpotTasks.afterCall`) are listed
    only if that path writes a `create` line to `.crm-log.json`; the code step reads it and, if it does not, T8 adds
    that line, so automatic and Apply tasks are listed the same way.
  - Names: the sheet reads without network. The code step adds a `label` field to new log entries (task subject,
    contact name; for a note only the type and date, never its text, as the log's "never transcript text" rule
    says). An entry with no label (written before the code step) is shown by its type and date with an Open link.
  - Exists: at least one item for that system. Reachable: the system connected (and for HubSpot, `CRMPortal.verify`
    against the entry's `portal`). An item whose `portal` differs from the connected portal is listed disabled. An
    unreadable `.crm-log.json` (`CRMSyncLog.unreadable`) shows a disabled HubSpot extras row "the sync log cannot be
    read", never an empty list.
  - Default: **keep** (off). One choice per system ("Also delete what this call made in Notion" / "in HubSpot"), with
    the items listed under it by name. A per-item tick is not in this version.
  - Independent of the parent place: the extras of a system can be deleted while the call page or Call activity is
    kept, and the other way round. An extras choice whose system is not reachable cannot be ticked.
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

Below the places, a "Made from this call" group (D2), one block per system that has extras:

- a checkbox "Also delete what this call made in Notion" (or "in HubSpot"), off by default;
- the items listed under it by name, with their type (Decision, Risk, Task, Note, Meeting, Contact) and a link to open
  each one; long lists show the first 10 and "and {n} more" that expands;
- a line under the HubSpot block: "Contacts may be linked to other calls and deals. Delete them only if they were made
  by mistake.";
- when the box is off, a line "These stay in {system}." so the PM knows they are kept.

A Delete button in the square Pacenote danger style (red fill with readable text in every style, Light and Dark;
PB-398 replaced the primary style of design B1, B2), disabled while nothing is ticked (a place or an extras box
counts); the call title is in the subtitle. Cancel is the default for Return.
Delete everywhere in the second form of the window is red too, and Return there goes to Export first.

### 4.3 Execution order, the retry journal and the deleted-call ledger

Two stores with different lives, both in `~/Library/Application Support/...`, written atomically off the main thread:

- **Retry journal** `delete-journal.json`: one entry per running or failed deletion. It holds the call key, project,
  title, the chosen places, every id each remote step needs, and the file list to trash:
  - Notion: page id and kind; for a section, the block ids and transcript sub-page ids copied from
    `.notion-blocks.json`;
  - HubSpot: `callId` and `portalId`;
  - server: `callID` and `orgID`, plus the state file path;
  - extras (D2): for each ticked system, every listed item's type, id, name and (HubSpot) portal and logged
    `revision`, copied from `.notion.json` and `.crm-log.json` at confirm time. Local may trash those sidecars in the
    same run, so Retry reads only the journal.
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
  - Extras (D2): a row with `notionExtras` stops the automatic decision and risk add for that key
    (`NotionAutoAdd.afterCall`, `NotionDecisions.swift:45`, and the manual "Add to register" on the call page ask
    "Send it again?" first); a row with `hubspotExtras` stops `HubSpotTasks.afterCall` and the CRM update from
    creating tasks, notes, a Meeting or contacts for the key without the same question. Without this, the next run
    would find no link and create the deleted pages and activities again.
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
3. **Remote first, local last.** Order: HubSpot extras, HubSpot Call, Notion extras, Notion call page, server, then
   local files, then the record and the other indexes. Extras go before their parent so a failure leaves the call
   (and its link to them) in place for Retry. A failed remote step keeps its ids in the journal; the local files are the only copy a PM cannot get back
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
  integrations (owner decision D1, 04.12: Put Back does not bring the call back; restoring is a follow-up Deleted
  calls list).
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
    not offered in this version (owner decision D1). Lifting it later means removing the key from the ledger, after which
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
    (owner decision D4, 04.12: Open in Notion only; neither the `created_by` check nor the section-only delete from
    the earlier alternatives is taken for old calls).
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
- **Extras (D2)**, only when the PM ticked the system's box; ids from the journal:
  - Notion decision and risk pages: the same rules as `ownPage` (Pacenote created every page in `.notion.json`, 3.2):
    GET first, in trash or archived is `already gone`, a live page is archived with `{"in_trash": true}`; a 404 is
    `failed` with the no-access text, never `already gone`. After each page is archived (or found gone) its entry is
    removed from `.notion.json` when the file still exists, so `notion_links.get_similar` never hands a later run a
    dead "existing" page, and the call page's "In register" marks go. The local snapshot of active decisions is
    refreshed after the step. A page may already be cited by another call or edited by the PM; the sheet's default
    keep and the item list are the protection, not a check.
  - HubSpot tasks, notes, Meeting, contacts: `CRMPortal.verify` against the entry's `portal` first (a mismatch is
    `failed`, no DELETE). Then the revision rule of Undo (`CRMSyncLog.guardUndo`, `CRMSync.swift:322`), without its
    time window: tasks, notes and contacts must still carry the logged `revision`; an object changed in HubSpot since
    Pacenote wrote it, or an entry with no logged `revision` (nothing to compare, as Undo refuses it), is
    `failed("changed in HubSpot since Pacenote wrote it")` with Open in HubSpot, never deleted. A Meeting Pacenote
    created is `revisionFree` in Undo (HubSpot rewrites its notes) and is deleted on the portal check alone; the sheet
    lists it by name, so the PM decides. To verify on a test portal at the code step: whether logging the Call or a
    note against a contact moves the contact's `updatedAt`. If it does, every contact would read as changed; the
    fallback is to list contacts disabled with Open in HubSpot (delete by hand) and say so in the sheet, rather than
    drop the revision check. **T9 status: not verified.** No HubSpot test portal credentials are available to
    the team environment, so the check was not run. The fallback is built behind
    `CallDelete.contactsByHand` (`CallDeleteExtras.swift`, off): on, contacts are listed disabled with
    `DeleteWhy.extraContactByHand` (string `call.delete.extras.contactByHand`, Open in HubSpot) and never reach the
    journal. Off is data-safe: a moved `updatedAt` gives a failed "changed" row, never a delete. **T10a status: still not
    verified** (no test portal in the team environment); the sheet draws the switched-on contact row (disabled, "Delete
    it by hand in HubSpot", CoreChecks `callDeleteSheetPB6`). Open item for QA: run the check on a test portal and turn
    the switch on if `updatedAt` moves. `delete(type:id:)` per item; a 404 after the portal check is `already gone`. Each deleted item is marked `undone`
    in `.crm-log.json` when the file still exists. A contact is deleted only when ticked like the rest, never
    merged or archived otherwise.
  - Each item is its own result line under the system's row; Retry runs only the failed items.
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
  Nothing from the transcript is sent. The extras (D2) are the same: ids only.
- The retry journal holds ids, the call title and the extras' names (a decision text, a task subject, a contact's
  name) only, never transcript text, and its entry is removed when nothing is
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
| `call.delete.busy.crm` | HubSpot is being updated | оновлюється HubSpot |
| `call.delete.confirm` | Delete | Видалити |
| `call.delete.result` | Result | Результат |
| `call.delete.done` | Deleted | Видалено |
| `call.delete.gone` | Already gone | Уже немає |
| `call.delete.failed` | Failed: {why} | Не вдалося: {why} |
| `call.delete.retry` | Retry | Повторити |
| `call.delete.trashNote` | The files stay in the Trash until you empty it. | Файли лишаються в Кошику, доки ви його не очистите. |
| `call.delete.noTrash` | This disk has no Trash. Nothing was deleted from it. | На цьому диску немає Кошика. З нього нічого не видалено. |
| `call.delete.sendAgain` | This call was deleted from {place} on {date}. Send it again? | Цей дзвінок видалено з {place} {date}. Надіслати його знову? |
| `call.delete.extras.title` | Made from this call | Створено з цього дзвінка |
| `call.delete.extras.notion` | Also delete what this call made in Notion | Також видалити те, що цей дзвінок створив у Notion |
| `call.delete.extras.hubspot` | Also delete what this call made in HubSpot | Також видалити те, що цей дзвінок створив у HubSpot |
| `call.delete.extras.kept` | These stay in {system}. | Вони лишаються в {system}. |
| `call.delete.extras.more` | and {n} more | і ще {n} |
| `call.delete.extras.contacts` | Contacts may be linked to other calls and deals. Delete them only if they were made by mistake. | Контакти можуть бути пов'язані з іншими дзвінками та угодами. Видаляйте їх, лише якщо їх створено помилково. |
| `call.delete.extras.logUnreadable` | The HubSpot sync log of this call cannot be read | Журнал синхронізації HubSpot цього дзвінка не читається |
| `call.delete.extras.changed` | Changed in HubSpot since Pacenote wrote it | Змінено в HubSpot після запису Pacenote |
| `call.delete.type.decision` | Decision | Рішення |
| `call.delete.type.risk` | Risk | Ризик |
| `call.delete.type.task` | Task | Задача |
| `call.delete.type.note` | Note | Нотатка |
| `call.delete.type.meeting` | Meeting | Зустріч |
| `call.delete.type.contact` | Contact | Контакт |

A Notion 404 reuses the existing `callEdit.err.noAccess` text. Open in HubSpot reuses `htask.open`; a failed Notion
item reuses `home.recent.notion`. The HubSpot links (`CallDelete.hubspotURL`): tasks use the task view, contacts,
notes and meetings their record page (`/contacts/{portal}/record/{0-1|0-46|0-47}/{id}`, the EU host for an EU
portal). Open item for QA: the note and meeting record pages are not verified on a test portal.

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

CoreChecks for the pages and activities made from the call (D2, owner 04.12):

15. Extras selection: from fixture sidecars, `.notion.json` decisions and risks are listed with their names and an
    entry with an empty `id` is disabled; from `.crm-log.json` only `create`, `ok`, not `undone` entries of tasks,
    notes, meetings and contacts are listed; a Call entry, a deal update, a picked Meeting (`update`), a company, a
    lead and an Email are not; an entry with no `label` is shown by type and date; a note's label never holds its
    text; an unreadable log gives a disabled row, not an empty list; both systems' boxes are off by default; the
    extras can be ticked with the parent place off and the other way round; an extras box alone enables Delete.
16. Extras execution (fake connectors): with the box off, no request touches an extra; with it on, every Notion extra
    gets GET then PATCH `in_trash`, a 404 is failed; its `.notion.json` entry is removed after success. HubSpot: a
    portal mismatch sends no DELETE; a task, note or contact whose revision differs from the log, or that has no
    logged revision, is failed and not deleted; a created Meeting is deleted on the portal check; a 404 after the
    portal check is already gone; a deleted item is marked `undone`. Retry with the sidecars in the fake Trash uses
    the journal's ids only.
17. Extras re-creation: after the extras of a key are deleted and the ledger reloaded, `NotionAutoAdd.afterCall` and
    `HubSpotTasks.afterCall` for that key write nothing; "Send it again?" Yes lifts only that system's extras.

Proof by hand (QA, no app launch from the agent): the gate's appshots for the sheet and the result states.

## 8. Phases

The phases are now the implementation tasks of section 12 (smaller steps, each about a day, tests first). In short:
selection, journal and ledger first; then the Notion `page_id` and `created` capture (so new calls get the full
delete as early as possible); then local and Pacenote deletion with the project memory purge; then the remote places;
then the extras (D2); then the sheet, menus, strings and docs last. All tasks go to one integration branch; each is
gated before the next.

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
- **Deleting something still in use (D2)**: a decision page cited by a later call, a task someone works on, a contact
  linked to other deals. Mitigation: default keep, every item listed by name, the contacts warning, a HubSpot object
  changed since Pacenote wrote it is never deleted, Notion pages go to Notion's trash (recoverable there); tests 15
  and 16.
- **Re-creation of extras**: the next automatic add finds no link and creates the pages and tasks again. Mitigation:
  `.notion.json` entries removed, the ledger's extras marks; test 17.
- **Extras the log does not know**: objects written before `.crm-log.json` existed, or pushed out by its 200-entry cap,
  are not listed and stay. The sheet lists only what it can prove Pacenote made.

## 10. What this does not change

Server data deletion (B7a) and its account-level delete; the PM's own Google Drive copies (D3: a follow-up row, off
by default); bulk deletion; the HubSpot and Notion integrations' connection settings; HubSpot companies, leads and
deal changes made from the call (kept, 4.1 Extras); the server repo (the existing `DELETE /v1/calls/{id}` is used
as is).

## 11. Decisions

### 11.1 Working decisions (accepted by Bohdan on 04.12)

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
   ledger row stays); a Notion 404 is failed with Retry; a HubSpot 404 in the verified portal with no Call found by
   external id, and a server 404 or 410 for the verified account are "Already gone"; all tasks of section 12 go in
   one integration branch and the sheet is last; "Hide here" stays as the quick action; `PRIVACY.md` and
   `PRIVACY.uk.md` get one line at the code step (Pacenote can delete a call's copies in Notion and HubSpot, and on
   request the pages and activities made from it, through the same connections).

### 11.2 Owner decisions 04.12

- **D1 (a). Put Back does not bring a deleted call back.** After a delete with Local, a Put Back from the Trash
  returns the files but the call stays out of lists, search, project memory, sync and both integrations (hidden
  record with the `deleted` marker, ledger, `forgotten` state). No unhide in this version. A "Deleted calls" list that
  can restore a call is a follow-up task.
  What it changes: 4.4 Local and Pacenote (no unhide; a ledger place is lifted only by "Send it again?"), the Put
  Back risk in section 9, follow-up F1 in section 12.
- **D2 (changed by Bohdan). Pages and activities made from the call are offered for deletion too.** The sheet lists
  them (Notion decision and risk pages; HubSpot tasks, notes, the Meeting and contacts Pacenote created) and offers to
  delete them together with the call. Default: keep. This replaces the earlier recommendation (leave them, say so,
  list them in a follow-up).
  Working decisions the team took to settle D2 (Bohdan may override):
  1. One choice per system ("Also delete what this call made in Notion" / "in HubSpot"), with the items listed by
     name under it; no per-item tick in this version. Per system fits reachability, the portal check and Retry.
  2. Only objects Pacenote **created** are listed (`.notion.json` entries; `.crm-log.json` `create` entries that are
     `ok` and not `undone`). Objects it only updated (a deal, a contact's fields, a Meeting the PM picked) are never
     deleted.
  3. Companies, leads and the logged Email are not in the owner's list and stay; follow-up F4 may add companies and
     leads. Notion tasks made from the call's commitments stay too, because the register cannot tell a page Pacenote
     created from an existing task it linked (4.1 Extras); F4 records that first.
  4. A HubSpot task, note or contact changed since Pacenote wrote it (or with no logged revision) is not deleted; its
     line fails with Open in HubSpot. A created Meeting follows Undo's rule (no revision check). Whether contacts
     always read as changed is verified on a test portal; if so, contacts are listed disabled with Open in HubSpot.
  5. The extras choice is independent of the parent place (the call page or the Call activity).
  What it changes: acceptance line 7 (section 2), 3.2 (sources), 4.1 (Extras model), 4.2 (the "Made from this call"
  group), 4.3 (journal ids, order, ledger marks), 4.4 Extras, section 5, the section 6 strings, tests 15 to 17, the
  section 9 risks (the old "Scope creep" risk is replaced), section 10, 11.1 item 6 (the PRIVACY line), tasks T8 and
  T9.
- **D3 (a). Google Drive copy as a sixth place, in a follow-up, off by default.** Not in this version: no Drive row
  and no `drive` in `DeletePlace`. The ledger already blocks a new Drive upload for a deleted call (4.3), so the
  follow-up only adds the row and the delete (the `drive.file` scope can delete what Pacenote uploaded).
  What it changes: 3.2, 4.1 (enum, exists rule, defaults), section 10, follow-up F2.
- **D4 (a). Old Notion calls: Open in Notion only.** A call written before the code step has only `notionURL`, so its
  Notion row is `unconfirmed`: disabled, with Open in Notion. Neither the `created_by` check nor the section-only
  delete (the alternatives in the earlier draft) is taken. New calls store `page_id` and `created` from the
  `wrapup_notion` output and get the full Notion delete.
  What it changes: 4.4 Notion, test 6, task T3 (the capture goes early so more calls get the full delete).

## 12. Implementation tasks

All tasks are in the **app** repo (`app/` Swift sources, `spikes/m0/` Python, `Resources/i18n/`, docs). The **server**
repo needs no change: the existing `DELETE /v1/calls/{id}` is used as is (4.4 Server). Each task is about one day or
less, writes its failing tests first (CoreChecks or pytest, numbered as in section 7), then the code, and is gated
(`gate.steps_for_diff`) before the next one starts. Every task lands on one integration branch for PB-6; nothing
reaches the PM until T10b.

| # | Task | Tests first | Depends on | Repo |
|---|---|---|---|---|
| T1 | **Selection model** in LiveTipsCore: `DeletePlace`, `DeleteOption`, `NotionKind`, exists and reachable rules, defaults, the `local` forces `pacenote` rule, a plan builder that performs no write. | CoreChecks 1, 10 | none | app |
| T2 | **Journal and ledger**: `delete-journal.json` and `deleted-calls.json` (atomic, off the main thread), `pending` marks, the step result enum, the fake executor and the order runner (remote first, local last, steps independent, Retry runs only failed steps from journal ids). | CoreChecks 4, 9, 12 (journal and ledger I/O in the main-thread check) | T1 | app |
| T3 | **Notion page capture**: store `page_id` and `created` from `wrapup_notion` on the record at both callers (`CallEngine`, `CallReassignUI`); `NotionKind` from them and `.notion-blocks.json`. Old records stay `unconfirmed` (D4). | CoreChecks 6, kind part (own, section, unconfirmed; a `.notion.json` id does not make the row) | T1 | app |
| T4a | **Notion write gate**: one gate function for every Notion write by `notionURL` (page write, fill and the `notionFillQueue` drain, Regenerate, `CallPageSync`, the output-language rewrite); the CoreCheck that lists the callers of `NotionAPI.call` and `PyTool.run` with `notion: true`; "Send it again?" lifts the Notion place. | CoreChecks 8, Notion part | T2 | app |
| T4b | **CRM, sync and Drive gates**: the ledger check in `CRMCallQueue` before `upsertCall`, in `CallSyncService.sync` and `run`, and before the Drive upload; a `local` row blocks every automatic writer; "Send it again?" for HubSpot and server. | CoreChecks 8, HubSpot, server and default-delete part | T2 | app |
| T5 | **Local files by key**: file selection with `CallReassign.belongs`, `.work/`, the flat layout, `video/`, `.judge/`; folder or per-file trash; `trashItem` only, never `removeItem`; the sidecar list pinned against the `CallLayout.sidecar` callers. | CoreChecks 2, 3, 11 | T2 | app |
| T6 | **Pacenote record and project memory purge**: hidden record with the `deleted` marker, register cleanup, Up next; `evidence forget --calls`, the `forgotten` state in `born_state` and `apply_state`, the `vacuum` purge; the app runs it after the forget. | pytest 14 (`spikes/m0/tests/test_evidence_forget_pb6.py`) | T2, T5 | app (`spikes/m0` Python and Swift) |
| T7a | **Notion place**: own page (GET, then PATCH `in_trash`) and section delete (Pacenote's blocks and transcript sub-pages, never the page); 404 is failed; `notionURL` cleared after. | CoreChecks 6, execution part | T2, T3, T4a | app |
| T7b | **HubSpot place**: Call delete with `CRMPortal.verify`, the per-call `CRMCallQueue` turn, the external-id search on 404; `callId` cleared after. | CoreChecks 7 | T2, T4b | app |
| T7c | **Server place**: `CallSyncService.deleteServerCopy(callID:orgID:statePath:)` with the account and org check, `ServerDeleteResult`, "Delete from server…" as a thin wrapper. | CoreChecks 5 | T2, T4b | app |
| T8 | **Extras model and listing (D2)**: `DeleteExtra`, reading `.notion.json` and `.crm-log.json` (created only; no Call, deals, companies, leads or Email; empty ids disabled; the unreadable log row), default keep, the journal copy of the ids; a `label` field on new `CRMSyncEntry` lines (never a note's text); a `create` log line from the automatic HubSpot task add if it has none. | CoreChecks 15 | T1, T2 | app |
| T9 | **Extras execution and their re-creation block (D2)**: Notion pages archived and their `.notion.json` entries removed, the decision snapshot refreshed; HubSpot items with the portal and revision check, marked `undone`; ledger `notionExtras` and `hubspotExtras` checked in `NotionAutoAdd.afterCall`, `HubSpotTasks.afterCall` and the CRM update. The contacts `updatedAt` check on a test portal is done here (not verified in T9, see the status note in 4.4 Extras; the fallback switch `CallDelete.contactsByHand` is built). | CoreChecks 16, 17 | T4a, T4b, T7a, T7b, T8 | app |
| T10a | **Sheet and result view**: the sheet with the places and the "Made from this call" group, the result sheet with Retry per row and per item, `Delete call…` on the call page and in the Home, Past calls and Volya lists. Visual check by the gate's appshots and Design. Open from T9: the contacts `updatedAt` check on a test portal (4.4 Extras status note) and, if it moves, `CallDelete.contactsByHand` on with the disabled contact row. | Appshots of the sheet (defaults, unreachable rows, extras listed, a result with a failed row) | T5, T6, T7a, T7b, T7c, T9 | app |
| T10b | **Strings and docs**: en and uk keys together, the `PRIVACY.md` and `PRIVACY.uk.md` line, user docs EN/UK, CHANGELOG (Unreleased). | CoreChecks 13 | T10a | app |

Order: T1; then T2 and T3 (in parallel); then T4a, T4b, T5 and T8 (in parallel); then T6, T7a, T7b and T7c; then
T9; then T10a and T10b. T3 goes early so calls recorded while the rest is built already store `page_id` and `created`; it can be
merged on its own if the owner wants that before T10b.

Follow-ups (separate tasks, not part of PB-6):

- **F1 (D1)**: a Deleted calls list in Settings that can restore a call (lift the ledger, undo the forget, show the
  files in the Trash or say they are gone).
- **F2 (D3)**: Google Drive as a sixth place, off by default, deleting the files `.drive.json` names.
- **F3**: a per-kind split inside Local (keep the notes, delete the audio), from working decision 2.
- **F4 (D2)**: per-item ticks for the extras; HubSpot companies and leads Pacenote created; Notion tasks made from the
  call, after the register records whether Pacenote created the page or linked an existing task.
