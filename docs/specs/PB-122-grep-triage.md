# PB-122 legal-T3: promise grep triage (app texts)

SX3 spec, section 10, "Acceptance grep": every hit of the two greps is either changed in the switch release or named
here as staying true, with the reason. This file covers the app part of the grep scope (legal-T3):
`app/Resources/i18n`, `app/Resources/tips`, `app/Resources/InfoPlist` and `rules/` (whole files exempt by the spec:
`rules/whatsnew.yaml`, past release notes, and `rules/generated/`, which follows its sources). PRIVACY, TERMS, README
and `docs/` belong to legal-T1 and legal-T2.

The CoreChecks case `promiseGrepTriage` (`app/Sources/CoreChecks/EvidenceChecks.swift`) runs both greps over these
files and fails on any hit that is not a row of the tables below. Rules for the rows:

- An i18n hit is named by its key; the row covers `en.json` and `uk.json` (UK follows its EN line).
- Any other hit is named `path: fragment`, a piece of the hit line. No line numbers: the branch is rebased.
- Status is one of `changed` (new text in this task), `stays true` (reason given) or `not user text` (code comments,
  search words, protocol values).

Wording rule of the changes (spec 10, modes addendum): a string is shown for every project, so where the truth depends on
the storage mode the text says it by mode: "kept on this Mac only" (M1), "kept on the Pacenote server" (M2, and M3 with
its read-only copy). The core of the audio promise is "audio is never sent to an AI"; voice prints keep "never leave the
Mac". No text says or implies a DPA (breakdown 2.7, answer 7).

## Findings of this task

- **`mem.consent.local` does not exist any more.** PB-158 (`b502d841`, 01.12) removed `mem.consent`,
  `mem.consent.noEstimate` and `mem.consent.local` with the indexing consent step, and `EvidenceChecks.swift:347` now
  starts the PB-158 `EvidenceText` checks. The successor line is `mem.ai.local` (the model on this Mac reads a meeting's
  documents), pinned by `T.who(route: "local")` in the same file, and `mem.help` (the memory "on this Mac"). Both are
  changed below; `EvidenceChecks.swift` pins that `mem.consent.local` stays gone and that `mem.ai.local` no longer says
  the documents stay on this Mac.
- **Dependency branches.** `team/PB-234-sx3-app-t5b`, `team/PB-237-sx3-app-t8`, `team/PB-238-sx3-app-t12` and
  `team/PB-235-sx3-app-t14` carry `en.json` and `uk.json` with no key and no value that differs from this base
  (compared key by key, both languages);
  `team/PB-237-sx3-app-t9` and `team/PB-236-sx3-app-t10` do not touch `app/Resources`, `rules/` or `EvidenceChecks.swift`.
  So this triage is complete for all six. They were not merged here (the sandbox refuses `git merge` and `git apply`);
  the order of merges stays with the Tech lead.
- **Outside this row (for their owners):** `app/buildtools/bundle.sh` writes the base Info.plist with the old
  microphone text "Audio never leaves it." (the localized `InfoPlist.strings` above override it in EN and UK);
  `docs/help/cards.yaml` (the Help catalog behind `HelpCatalog.swift`) has 19 hit lines and is in the spec's grep scope
  (`docs/`) but in no legal row; hiding `sync.call.skip` and `account.syncLater` for M2 and M3 is view code; the
  team list labels that open recordings and transcripts from the server (`team.mark.rec`, `team.drive.rec`,
  `team.drive.transcript`, decision 4) are new keys of the team list pipeline; `skill/` (the Cowork skill, in the
  spec's grep scope, `skill/SKILL.md:104` and `:359` on the stay-true list) is in no legal row and is not scanned here.
- **Known limit of the check:** a fragment row covers its whole line, so on the long one-line tables of `tips.js` a
  new promise added later to the same line passes. Re-run the grep by hand on those lines before the switch release.

## Changed: the keys and lines of the section 10 tables

| Hit | Status | Reason |
|---|---|---|
| `gate.intro` | changed | audio never to an AI; the three storage modes; the server keeps account, plan and devices |
| `account.what.never` | changed | never: voice prints (also in the speaker list), settings, keys, local usage log |
| `account.what.goes` | changed | today's list kept (with the Drive links), sent always in M2 and M3 and with sync on in M1 (open question 8); plus the call's files of 2.1 encrypted (transcript, notes, brief, sheet with Verbatim, working files with tips text and researched pages, recording) and project files except excluded; names and emails only inside the files (decision 17) |
| `settings.about.dataBody` | changed | as `PRIVACY.md:7` and `:9`, by mode; the consent sentence is kept as it was |
| `wiz.folder.sub` | changed | by mode: M1 nothing goes to the server; M2 and M3 calls and files except excluded go, encrypted; own files never moved or deleted |
| `page.has.note` | changed | where the call is: on the server, on this Mac only while its files wait (4.2); M1 stays here; a private call only the owner opens |
| `onb.calls.rec.sound.sub` | changed | kept with the call; on the server encrypted, removed from this Mac once confirmed |
| `page.rec.driveManual` | changed | the Drive status line: "Not in Drive; upload from the call page" (not a grep hit, table row) |
| `rec.set.drive.sub` | changed | Drive copy is optional, for sharing; the recording is kept with the call and leaves this Mac once confirmed |
| `tracker.localBanner` | changed | the register is kept in Pacenote: on this Mac (M1) or on the server, encrypted, owner only |
| `tracker.kept` | changed | "Kept in Pacenote" (true in every mode) |
| `tr.privacy` | changed | with a project chosen the transcript joins the project as a call and goes to the server without another click |
| `tr.nothingSent` | changed | Notion only on a click; the server copy for a project kept there needs no click |
| `rules/transcribe.yaml: privacy: The audio is transcribed on this Mac and never sent to an AI` | changed | rule twin of `tr.privacy` |
| `rules/google.yaml: copy: <project>/live/google/google-<kind>-<id>.md` | changed | as `PRIVACY.md:13`: stored with the call on the server, encrypted, owner only, not kept on this Mac after the call; M1 stays in the folder |
| `sync.call.delete.m` | changed | gone from the account at once, files from storage and backups within 30 days; the server is the only copy for M2 and M3 (export first); own files not touched; no "not sent again" |
| `account.export.sub` | changed | adds the call's files in the folder layout (not a grep hit, table row) |
| `onb.welcome.audio` | changed | speech recognised on this Mac; audio never sent to an AI |
| `home.welcome.body` | changed | same audio core |
| `how.12` | changed | same audio core; the transcript is kept with the call, by mode |
| `setup.step.recorder.why` | changed | same audio core |
| `set.audioAndVoicePrints` | changed | audio never to an AI, voice prints never leave the Mac, a recording is kept with the call |
| `page.transcript.local` | changed | "Speech was recognised on this Mac" |
| `app/Resources/tips/tips.js: onDevice: 'Transcribed on this Mac'` | changed | tips window footer, EN (no grep hit any more) |
| `app/Resources/tips/tips.js: onDevice: 'Розпізнається на цьому Mac'` | changed | tips window footer, UK (no grep hit any more) |
| `app/Resources/InfoPlist/en.lproj/InfoPlist.strings: NSMicrophoneUsageDescription` | changed | "Audio is never sent to an AI." |
| `app/Resources/InfoPlist/uk.lproj/InfoPlist.strings: NSMicrophoneUsageDescription` | changed | "Аудіо ніколи не йде в AI." |
| `rec.saved.notify` | changed | kept with the call; the Drive copy is optional |
| `rec.set.folder.sub` | changed | written here during the call, uploaded and removed once confirmed (M2, M3); the lead sees recordings through the server only by organization policy; M1 keeps the folder and Drive sharing |
| `rec.set.where` | changed | written on this Mac during the call, uploaded and removed once confirmed; M1 in `<project>/video/`; never sent to an AI |
| `call.record.help` | changed | kept with the call, by mode |
| `su.opt.record.sub` | changed | "Kept with the call, never sent to an AI" |
| `app/Resources/tips/tips.js: hint: 'Kept with the call, never sent to an AI'` | changed | tips window recording hint, EN |
| `app/Resources/tips/tips.js: hint: 'Зберігається з дзвінком, ніколи не йде в AI'` | changed | tips window recording hint, UK |
| `account.delete.sub` | changed | the server is the only copy for projects kept there: export first; own files and Drive not touched; backups within 30 days |
| `account.delete.m1` | changed | same |
| `account.notice.deleted` | changed | own files in project folders and Drive stay |
| `plans.local` | changed | everything is kept with the call, on this Mac or on the server, encrypted (not a grep hit, table row) |
| `proj.remove.keepSub` | changed | the folder stays with own files; calls and notes stay with it in M1, on the server in M2 and M3 |
| `set.removesAProjectOr` | changed | the folders and own files stay |
| `account.syncLater` | changed | the storage mode per project decides; M2 and M3 always send; M1 keeps today's summary sync, off by default (open question 8, answered 09.12: yes) |
| `team.mark.rec` | stays true | Drive label, true for a call with a Drive link; server labels are new keys (see findings) |
| `team.drive.rec` | stays true | as `team.mark.rec` |
| `team.drive.transcript` | stays true | as `team.mark.rec` |

## Changed: the revision list of section 10 and the hits read again

| Hit | Status | Reason |
|---|---|---|
| `tw.endInfo` | changed | the transcript and tips are kept with the call, in the folder or on the server |
| `account.optional` | changed | an account is needed only for projects kept on the server |
| `sync.page.deleted` | changed | "not sent again" dropped: there is no leave this call out (decision 3) |
| `sync.page.removed` | changed | same |
| `sync.line.deleted` | changed | same |
| `sync.line.removed` | changed | same |
| `set.builtInBgeM3` | changed | "Text never leaves the Mac" replaced: the text is turned into numbers on this Mac and not sent to an AI for it (the graph is on the server, 5.5) |
| `ai.group.sub.mac` | changed | "Nothing leaves this Mac" dropped (team search and the graph are on the server) |
| `team.private.page` | changed | a private call is stored, only the owner opens it |
| `mem.ai.local` | changed | successor of `mem.consent.local`: read by the model on this Mac, not sent to an AI service |
| `mem.help` | changed | memory of a project kept on the server is kept there too (not a grep hit; the "on this Mac" promise of the memory) |
| `team.privacy_note` | changed | "The transcript never goes to Pacenote" is false for M2 and M3: stored with the call, encrypted; Pacenote does not run the analysis |
| `team.lead_view_note` | changed | "stay on each person's Mac" became "stay with each person" (the call's files go to the server, owner only) |
| `wiz.orgProject.noneSub` | changed | by mode: always for M2 and M3 (no Sync switch, decision 3), with sync on for M1 (open question 8) |
| `wiz.orgProject.planSub` | changed | same |
| `apps.plan.text` | stays true | PB-162 T16 (11.2): Pacenote does not read, copy or send the sign-in of the official CLI; the plan route runs on this Mac through that CLI and the executor never touches its credentials (the Mac executor has no code that reads them) |
| `sheet.ui.sources.confirmed` | changed | the confirmed text is the Google copy (`GooglePicker.confirm`), which moves to the server with the call for M2 and M3 (`PRIVACY.md:13`): "kept in Pacenote", not "on this Mac" |
| `how.10` | changed | "nothing is sent to anyone" became "to other people": the uncovered-question fetch of 5.3 is a request during the call |
| `how.32` | changed | the transcript is kept with the call, not "saved in the project folder" |
| `rules/help_cards.yaml: limits: {en: "Audio is never sent to an AI. Text goes to the AI you set up` | changed | help card twin of the audio promise and the server by mode |
| `rules/help_cards.yaml: The file is kept with the call, on this computer or` | changed | recording card |
| `rules/help_cards.yaml: The original is kept with the call` | changed | Drive copy card |
| `rules/help_cards.yaml: limits: {en: "It cannot be undone. Your own files and files in your Google Drive stay` | changed | delete account card, twin of `account.delete.sub` |
| `rules/help_cards.yaml: what: {en: "Audio is never sent to an AI, and text goes to the AI provider` | changed | privacy card, twin of `settings.about.dataBody`; M1 sends only summaries with sync on |

## Stays true: i18n keys

| Hit | Status | Reason |
|---|---|---|
| `setup.step.voices.why` | stays true | voice prints stay on the Mac (decision 9) |
| `lai.voicesOn` | stays true | same |
| `storage.voices.sub` | stays true | same (SX3 text, app-T1) |
| `usage.toggle.sub` | stays true | the local usage log is not uploaded |
| `quality.toggle.sub` | stays true | the scores stay in the local quality file; for scoring the transcript goes only to that AI |
| `htask.footer` | stays true | HubSpot, not the Pacenote server |
| `int.hubspot.sync.autoFooter` | stays true | same |
| `crm.deal.evidence` | stays true | same |
| `crm.unverified` | stays true | same |
| `crm.row.email` | stays true | Pacenote sends no mail |
| `crm.log.unreadable` | stays true | unrelated wording (a local log file) |
| `ntset.autoAdd.i` | stays true | Notion |
| `ntset.autoAddRow.tasks.i` | stays true | Notion |
| `nlc.body` | stays true | the local Notion copy (`PRIVACY.md:12`) |
| `nmb.err.offline` | stays true | a network error of Notion |
| `account.methods.disconnect.m` | stays true | sign-in methods, not call files |
| `account.lock.sub` | stays true | the lock is in this Mac's Keychain |
| `account.2fa.offLine` | stays true | the 2FA switch state |
| `gate.offline` | stays true | a network error, not an offline promise |
| `keys.err.offline` | stays true | same |
| `rec.drive.offline` | stays true | same (the optional Drive upload) |
| `onb.chain.sub` | stays true | the AI chain moves on when an AI is offline |
| `settings.pane.keys` | stays true | keys and tokens in the Keychain |
| `keys.claude.hint` | stays true | same |
| `int.hubspot.keyFooter` | stays true | same |
| `int.keysNote` | stays true | same |
| `ntauth.hint` | stays true | same |
| `google.intro` | stays true | same |
| `onb.tools.foot` | stays true | same |
| `keys.reset.none` | stays true | keys on this Mac |
| `keys.reset.m` | stays true | the server data stays when keys are reset |
| `after.draftTo` | stays true | the follow-up is not sent by Pacenote |
| `after.neverSends` | stays true | same |
| `onb.calls.consent.on` | stays true | same |
| `feat.followup.what` | stays true | same |
| `sheet.ui.export.nothingSent` | stays true | same |
| `page.fu.reviewHelp` | stays true | same |
| `orgsetup.invite.sub` | stays true | no invite email is sent |
| `orgsetup.invite.failed` | stays true | an invite status |
| `orgsetup.projects.sub` | stays true | calls move with their files (D36) |
| `org.join.defaultSub` | stays true | personal space (D36) |
| `wiz.card.sub` | stays true | the project card is not a call file |
| `wiz.card.shared` | stays true | same |
| `proj.sample.sub` | stays true | the sample project stays local |
| `proj.leaves` | stays true | a heading over the list of what leaves this Mac |
| `gen.group.sub.data` | stays true | a heading |
| `home.transcriptSaved` | stays true | the transcript is written on the Mac first (spec stay-true list) |
| `call.whatMatters.info` | stays true | empty template lines are not sent |
| `call.delete.notSent` | stays true | the deletion gate of a call |
| `sheet.ui.custom.saveFailed` | stays true | a local library save error |
| `menubar.status.audioFailing` | stays true | recording status |
| `tips.noAudio.title` | stays true | same |
| `sys.notRecording` | stays true | same |
| `page.trackerNote` | stays true | the Tracker add is a click |
| `dec.footnote` | stays true | Notion Decisions database |
| `modules.tracker.sub` | stays true | unrelated wording |
| `again.workingHint` | stays true | unrelated wording |
| `pm.left` | stays true | unrelated wording (time left on a slide) |
| `set.activeOfferedInStart` | stays true | the folder and calls stay when a project is unticked |
| `pb.duringCall` | stays true | the playbook is not synced during a call |
| `sync.call.skip` | stays true | shown for the M1 summary sync only; hiding it for M2 and M3 is view code (pinned by SX3 T6) |
| `sync.private.off` | stays true | the M1 sync path (a private call off in the organization) |
| `sync.page.waiting` | stays true | a true status of the upload |
| `sync.page.failed` | stays true | same |
| `phonecal.footer` | stays true | PB-29 P1: says what the phone upload sends and that an unticked calendar sends nothing (the sheet goes only for a project that syncs and is not private by default; `PhoneCalendar.sheetBody` and `projectGoes` pin it) |
| `sync.page.skipped` | stays true | same (M1) |
| `sync.line.waiting` | stays true | same |
| `sync.line.failed` | stays true | same |
| `sync.line.skipped` | stays true | same (M1) |
| `page.tag.notSynced` | stays true | same |
| `callEdit.notSynced` | stays true | same |
| `storage.m1.sub` | stays true | SX3 mode text (app-T1), written for this model |
| `storage.m1.teamNote` | stays true | same |
| `storage.firstRun.sub` | stays true | same |
| `storage.toServer.m` | stays true | same |
| `storage.toCopy.m` | stays true | same |
| `storage.toCopyFromServer.m` | stays true | same |
| `storage.toServerFromCopy.m` | stays true | same |
| `storage.flagged.sub` | stays true | same |
| `storage.quota.hit` | stays true | same |
| `storage.failed.step.files` | stays true | PB-331: the switch stopped because files were kept in the project folder (`kept_files`, `conflict`); nothing was removed or overwritten |
| `storage.failed.step.folder` | stays true | PB-438: "available offline" is an instruction for a cloud folder (the move needs the project folder readable), not a promise about Pacenote |
| `storage.migrate.why.folder_unreadable` | stays true | same |
| `storage.switch.refused.folder` | stays true | same |
| `storage.migrate.callsFirst` | stays true | PB-438: a call kept off the server (Don't sync, removed, deleted elsewhere) is never registered by the move (`move_calls.call_state`, `MoveCallRegistration.choice`) and its files are never listed (`Migration(call_kept_here=...)`), so nothing of it is sent (`test_the_move_registers_every_call_of_the_project_in_order_then_every_file_goes`) |
| `storage.moveList.callsFirst` | stays true | PB-438: the batch window's line for the same rule as `storage.migrate.callsFirst`: each project's move goes through `StorageSwitchHost.launch` and `CallSyncService.registerForMove`, which never sends a call kept off the server or removed from the list (`MoveCallRegistration.plan`) |
| `storage.migrate.keptCalls` | stays true | same, and the text speaks of this move only: those files are dropped from migration.json, never uploaded by it, and left unchanged on disk; local delete never sees them (a later sync in a server mode is the existing rule, PB-122 app-T6) |
| `storage.migrate.callLeft.not_registered` | stays true | PB-438: said only for a call that still has no server id after the move's pass (`CallSyncService.registerForMove`, `move_calls`): the call itself did not reach the server; Continue runs the pass again for the calls that wait |
| `storage.migrate.callLeft.stopped` | stays true | PB-438: said only for a call the pass did not reach because Stop ended it (`stillRunning` false), so it was not sent; Continue sends it |
| `storage.migrate.callLeft.empty` | stays true | PB-438: "Don't sync" names the existing per-call switch, an instruction, not a new promise; a call marked so is never registered by the move (`MoveCallRegistration.choice`, `move_calls.call_state`) |
| `storage.migrate.callLeft.not_allowed` | stays true | same; "to keep it here" holds as the call is then never sent by the move (a later sync in a server mode is the existing rule, PB-122 app-T6) |
| `storage.migrate.keptHere` | stays true | PB-438: a .work file whose name Pacenote does not know (`migrate.is_unknown_work`) is left out of the move: dropped from migration.json, never uploaded, left unchanged on disk and counted as `kept_here` (`test_pb438_a_work_file_with_an_unknown_name_stays_here_and_does_not_block`) |
| `lead.err.later` | stays true | PB-330: the lead's own unsent text stays in `lead-items-outbox.json` on this Mac, for that account only, and `LeadItemsStore.load` sends it when the call is opened |
| `lead.notSent` | stays true | PB-330: the state of that text until the server has it |
| `storage.notSynced.now` | stays true | PB-332: a true count of files the server has not confirmed (UK "Не синхронізовано") |
| `storage.notSynced.reason.call_not_synced` | stays true | PB-332: a held file stays `pending` in the workspace manifest and the wipe takes only `downloaded` and `confirmed` entries (`Workspace._wipe`), so it is on this Mac until the server confirms it |
| `storage.notSynced.reason.flagged` | stays true | PB-332: same (a flagged file stays `pending` and is never wiped) |
| `storage.notSynced.reason.voices_not_saved` | stays true | PB-332: the speakers file waits for its voice prints, which are saved on this Mac and never leave it |
| `storage.notSynced.reason.other` | stays true | PB-332: same as `call_not_synced` |
| `excl.sub` | stays true | same (exclusions never leave the Mac) |
| `excl.removeUploaded.m` | stays true | same |
| `workspace.firstLaunch.sub` | stays true | same |
| `call.where.local` | stays true | same (a call of an M1 project) |

## Stays true or not user text: tips window, InfoPlist and rules lines

| Hit | Status | Reason |
|---|---|---|
| `app/Resources/tips/tips.js: · not sent` | stays true | `draftTo`, twin of `after.draftTo` |
| `app/Resources/tips/tips.js: neverSends: 'Pacenote ніколи не надсилає його за вас'` | stays true | twin of `after.neverSends` |
| `app/Resources/tips/tips.js: notRecording: 'Запис не йде'` | stays true | twin of `sys.notRecording` |
| `app/Resources/tips/tips.js: off: 'Запис не йде.'` | stays true | recording status |
| `app/Resources/tips/tips.js: left: 'лишилось на слайді'` | stays true | twin of `pm.left` |
| `app/Resources/tips/feed.js: never goes back over an answer already there` | not user text | code comment |
| `app/Resources/tips/feed.js: never goes back over the final one` | not user text | code comment |
| `rules/i18n/en.json: "claude_offline"` | stays true | the tips window statuses (Claude unreachable, microphone); no storage promise |
| `rules/i18n/uk.json: "claude_offline"` | stays true | same |
| `rules/ai.yaml: Nothing leaves the Mac. Chosen by hand only.` | stays true | the local model preparation sends nothing |
| `rules/analytics.yaml: network, offline, server_5xx` | not user text | an error code list |
| `rules/analytics.yaml: # never sent; S4 adds a CoreChecks case` | not user text | comment on analytics fields |
| `rules/analytics.yaml: Topic and hash only; the words stay on the Mac.` | stays true | product analytics carry no words |
| `rules/microsoft.yaml: calendar: [Calendars.Read, offline_access]` | not user text | the Microsoft Graph scope names of the Outlook calendar sign-in (PB-456) |
| `rules/call-analysis.yaml: пошук лишається в цьому` | not user text | an example phrase of a decision, not about storage |
| `rules/commitments.yaml: someone else never go to Notion` | stays true | Notion |
| `rules/commitments.yaml: call that the PM has not touched` | stays true | unrelated wording (an untouched item) |
| `rules/crm.yaml: The key lives in the macOS Keychain only.` | stays true | Keychain |
| `rules/crm.yaml: kept for offline use` | stays true | a CRM snapshot cache for a network error |
| `rules/decisions.yaml: kept offline` | stays true | same, Notion Decisions |
| `rules/google.yaml: Refresh tokens live in the macOS Keychain` | stays true | Keychain |
| `rules/google.yaml: access_type=offline` | not user text | an OAuth parameter |
| `rules/help_cards.yaml: It stays on this computer until you choose to send it` | stays true | the local usage log |
| `rules/help_cards.yaml: For now the scores stay on this computer.` | stays true | twin of `quality.toggle.sub` |
| `rules/help_cards.yaml: Voice prints stay on this computer.` | stays true | voice prints (decision 9) |
| `rules/help_cards.yaml: Keys are kept in the macOS Keychain, once for the whole app.` | stays true | Keychain |
| `rules/help_cards.yaml: Instant search finds things in your materials on this computer` | stays true | the local model and instant search run on this computer and send nothing |
| `rules/help_cards.yaml: words: {en: ["ollama", "gemma", "local", "offline"` | not user text | search words of the card |
| `rules/help_cards.yaml: The connection is kept in the macOS Keychain.` | stays true | Keychain |
| `rules/help_cards.yaml: The key is kept in the macOS Keychain.` | stays true | Keychain |
| `rules/hubspot-tasks.yaml: Transcript text is never sent.` | stays true | HubSpot |
| `rules/hubspot-tasks.yaml: the offline queue of ticks and deletes` | stays true | HubSpot queue |
| `rules/hubspot-tasks.yaml: A tick made offline waits in the queue` | stays true | same |
| `rules/hubspot-tasks.yaml: a write is never sent while` | stays true | same |
| `rules/hubspot-tasks.yaml: Made offline,` | stays true | same |
| `rules/hubspot-tasks.yaml: offline the delete waits in the queue` | stays true | same |
| `rules/notion-tasks.yaml: (shown offline)` | stays true | Notion cache |
| `rules/notion-tasks.yaml: A tick made offline` | stays true | same |
| `rules/notion-tasks.yaml: Items owned by someone else never go to Notion.` | stays true | Notion |
| `rules/prompts.yaml: on this Mac only, never sent` | stays true | the prompt additions log in the app folder |
| `rules/quality.yaml: what leaves the Mac is only event names` | stays true | quality numbers only |
| `rules/quality.yaml: before any score leaves the Mac` | stays true | same |
| `rules/quality.yaml: the reason text stays on this Mac` | stays true | same |
| `rules/quality.yaml: by bge-m3 cosine on the built-in embedd` | not user text | YAML comment (PB-257): the used-tip match runs on the local embedding server, 127.0.0.1 only |
| `rules/usage.yaml: Stays on this Mac until you choose to send it.` | stays true | twin of `usage.toggle.sub` |
| `rules/usage.yaml: Лишається на цьому Mac, доки ви самі не вирішите надіслати.` | stays true | same, UK |
| `rules/voices.yaml: the library is not touched` | stays true | the voice library |
