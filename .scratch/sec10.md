## 10. PRIVACY and TERMS changes (draft EN; UK text is written with the release, mirrored)

PRIVACY.md lines to replace or add, in the release that ships phase 1 (and the site pages with them). Quotes are
verbatim from `PRIVACY.md` and `TERMS.md` on main (line numbers of 25.11); the UK files get the same changes.

- `PRIVACY.md:7`, the first promise: "**Audio stays on your Mac.** Speech is recognised locally with Whisper; audio is
  not sent to any AI service." Phase 1 breaks the first sentence for recorded calls. Replace with: "**Audio is never
  sent to an AI.** Speech is recognised locally with Whisper. If you record a call, the recording also goes to the
  Pacenote server, encrypted, when sync is on for the project (below); without recording, no audio leaves your Mac."
- `PRIVACY.md:8`, "Call recording": "saves ... as a file in the project's `video/` folder on your Mac" and "It goes to
  Google Drive only when you upload it". Name the Pacenote server (encrypted, when sync is on) as the default second
  place and Drive as optional, and say that from phase 3 new recordings are saved in the app's own folder on the Mac
  (not in `video/`, 4.3) and older recordings can be removed from the Mac and opened again from the server.
- `PRIVACY.md:9`: "**Transcripts, voice prints, settings and logs** stay in your project folders, the app's folder and
  the macOS Keychain." Replace with: "**Your calls on the Pacenote server.** For each project where sync is on, the
  app also sends the call's transcript, notes, brief, Meeting Sheet, the call's working files (including the text of
  the live tips, seen only by you) and, if you record, the recording. They are
  encrypted on your Mac before they leave it, with a key of their own that is protected by your content key; the
  storage (Hetzner Object Storage, EU) holds only encrypted files. Your Mac keeps what your next calls need; older
  recordings can be removed from the Mac and opened again from the server. Voice prints (also the voice data in a
  call's speaker list), settings, keys and the local usage log stay on your Mac." With decision 18(a) add after "the
  text of the live tips": "and the web pages researched for it"; with 18(b) the researched pages stay on the Mac
  and the sentence stays as written.
- `PRIVACY.md:13`, "Google": "Copies of the documents stay in the project folder on your Mac" becomes: "Copies of the
  documents read for a preparation stay in the project folder on your Mac and are stored with the call on the
  Pacenote server, encrypted, used only for your preparations."
- `PRIVACY.md:14`, "Pacenote account and server":
  - Remove "Audio, video, transcripts, voice prints and the text of live tips never go to the Pacenote server" and
    point to the new paragraph above; say that voice prints never go.
  - "Participants' names, whether they are from your company and how long each one spoke are not sent yet; this
    policy will say so before they are." This becomes false: transcripts carry speaker names and the `.work` archive
    carries `.speakers.json` (without voice vectors, but with each speaker's side, 2.4). Replace with: "Participants'
    names, whether they are from your company and how long each one spoke are sent inside the call's files,
    encrypted, visible only to the people who may open those files. Voice prints are not sent."
  - "Participants' email addresses are never sent." Transcripts, briefs, sheets and the HubSpot snapshot can contain
    attendee email addresses from the calendar invitation and the CRM. Either the line changes to "are sent only
    inside the call's files, encrypted, visible to the people who may open those files" or the upload removes email
    addresses from the files (decision 17).
  - "Sync to Pacenote server (Settings > Projects > the project's menu; off by default)" and "Signing in alone sends
    nothing from your calls: calls go to the server only for projects where you turned Sync on." With decision 3(a)
    sync is on by default for new projects. Replace with: "Sync is on for new projects; you can turn it off per
    project or leave one call out. Signing in alone sends nothing from projects where Sync is off." With 3(c) both
    lines stay.
  - "The server and its backups are in the EU (Hetzner, Finland)": the backup bucket is in Germany (2.2). Replace with
    "in the EU (Hetzner, Finland, with backups in Germany)".
  - Deletion. Today: "deleting all your data: your content key is destroyed at once and the rest is removed within
    30 days, also from backups." The key is still destroyed at once in the live database, but the wrapped key stays
    in database backups for up to 30 days (3.1), so add: "The files of your calls are removed from the storage and its
    backups within 30 days, and cannot be read by anyone once the last backup expires." Where PRIVACY says deleting
    server data leaves the Mac copy, say instead: Pacenote shows what exists only on the server and offers to
    download it first (4.5).
  - Deleting one call. Today: "A call's page can leave that one call out, or delete that call from the server (it is
    removed at once and not sent again)." (UK `PRIVACY.uk.md:14`: "видалити його із сервера (він зникає одразу і
    більше не надсилається)".) Once its files are on the server, they are not removed at once (3.1). Replace the
    bracket with: "(it disappears from your account at once and is not sent again; its files are removed from the
    storage and its backups within 30 days)". The UK line changes the same way.
- `PRIVACY.md:11`, HubSpot: "a local snapshot next to the brief" becomes "a snapshot stored with the call, on your Mac
  and, encrypted, on the Pacenote server".
- `PRIVACY.md:16`, "Organizations":
  - Add: "If your organization turns it on, your team lead (and C-level on Enterprise) can also open the transcripts
    and recordings of your calls that are not private. Each opening is recorded and you see it in Who viewed my calls.
    Admins and Pacenote staff never open them."
  - "the files themselves never go to the Pacenote server" (the project file index) stays true for project folder
    files with decision 6(a); add "except the copies a preparation read (Google, above)". With 6(b) or 6(c) it
    changes.
  - "(not the calls, summaries, Meeting Sheets or transcripts)" for project members stays true (3.2).
- `PRIVACY.md:14`, "(never the text of tips)" in the list of numbers sent: stays true for those numbers, but the
  text of live tips now goes inside the call's working files, encrypted, seen only by you. Say so next to it.
- `PRIVACY.md:10`, "**Text leaves the Mac only to services you set up with your own keys or accounts:**": add "and
  to the Pacenote server, encrypted, for projects with sync on (below)".
- `PRIVACY.md:12`, Notion: "the read-only local copy of Notion if you turn it on (files in your work folder, never
  sent anywhere)" stays true: the local Notion copy is not a call file and is not uploaded (it is a project folder
  file only if it sits in a project folder, then decision 6 applies; with 6(a) it stays).
- `PRIVACY.md:20`, "**Otherwise nothing is sent to the author** (apart from the Pacenote account, the service emails
  and the product analytics above)": stays true; the account paragraph now names the files.
- `PRIVACY.md:21`: "Summaries and Meeting Sheets can hold confidential or personal information about them and your
  clients" becomes "Summaries, Meeting Sheets, transcripts and recordings can hold ...".
- The Verbatim block (PB-102) stays off the server, so its line in CHANGELOG and docs stays true (decision 15).

TERMS.md (`TERMS.md:12`):

- Replace "keep your own copies, your calls stay on your Mac" with: "The server keeps the copy of record of your calls
  for projects with sync on. It is in beta without an uptime promise: export your data regularly (Settings > Account
  > Export)."
- "including confidential and personal information in summaries, Meeting Sheets and (with organizations) shared
  project cards, project state and file descriptions": add transcripts, recordings and the call's files.
- Add to the organization part: the organization decides whether leads open transcripts and recordings, and is
  responsible for telling its people.
- "if the service ends, you get at least 30 days to export": stays, now including files (export becomes a zip with
  the folder layout).

Docs and README lines to update in the same release (EN and UK together; line numbers of 25.11):

| EN | UK | Today | Change |
|---|---|---|---|
| `README.md:7-8` | `README.uk.md:7-8` | "Audio is transcribed on the Mac and never leaves it" | audio is transcribed on the Mac and never sent to an AI; a recording you turn on is kept on the Pacenote server, encrypted, when sync is on |
| `README.md:44` | `README.uk.md:44` | "saved on your Mac for watching a call again" and "Upload to your own Google Drive by a click or after every call, to share it." | kept with the call on the Pacenote server, encrypted, when sync is on; from phase 3 older recordings may leave the Mac (4.2); Drive stays optional for sharing |
| `README.md:111` | `README.uk.md:112` | "your audio stays on your Mac (a call recording, if you turn it on, too, unless you upload it to your own Google Drive)" | audio is never sent to an AI; a recording goes to the Pacenote server encrypted when sync is on, and to Drive if you upload it |
| `docs/en/live-tips.md:2879` | `docs/uk/live-tips.md:2896` | "Audio and transcripts stay on your Mac." | transcripts and recordings go to the Pacenote server encrypted for projects with sync on; voice prints stay on the Mac |
| `docs/en/live-tips.md:2300` | `docs/uk/live-tips.md:2322` | "The recording stays on the Mac" | from phase 3 new recordings are saved in the app media folder, not `video/` (4.3); a recording stays on the Mac until it is evicted (4.2), then opens from the server |
| `docs/en/live-tips.md:2612-2613` | `docs/uk/live-tips.md:2631-2632` | "nothing goes to Pacenote servers" and "their titles, addresses and quotes stay on this Mac (only the site name goes, so a token in a page link is never sent)" | with 18(a) the stored pages and the full `.sheet.md` go with the call's files, encrypted, owner only; the sheet copy that others may see still leaves them out. With 18(b) the line stays |
| `docs/en/live-tips.md:2909` | `docs/uk/live-tips.md:2925` | "Participants' names are not sent yet, their emails never." | as the PRIVACY lines above (decision 17) |
| `docs/team/README.md:5-7` | `docs/team/README.uk.md:5-7` | "in Stage 1 transcripts stay with the person (on the Mac and, if they choose, in their Google Drive)" | with this spec transcripts go to the server, encrypted, for projects with sync on |
| `docs/team/README.md:14` | `docs/team/README.uk.md:15` | "Recording, speech recognition, live tips and voice prints stay on each person's Mac." | speech recognition, live tips during the call and voice prints stay on the Mac; recordings and the tips text after the call go to the server, encrypted |
| `docs/team/README.md:77-79` | `docs/team/README.uk.md:79-81` | "Transcripts stay in the project's `live/` folder in Drive" | transcripts are on the Pacenote server; the Drive copy is optional |
| `docs/team/README.md:130` | `docs/team/README.uk.md:133` | "The Mac stays the source of truth for its own calls; the server holds a copy." | the server is the copy of record; the Mac is a cache (section 12) |
| `docs/team/README.md:17` | `docs/team/README.uk.md:18` | "Audio never leaves the Mac. That is the privacy promise" | audio never goes to an AI; recordings go to the team's server encrypted, by policy (decision 4) |
| `docs/team/README.md:121-125` | `docs/team/README.uk.md:124-128` | table "What goes to the server, and what never does": audio **never**, video and transcript only the link, live tips never | audio and video: the recording, encrypted, when sync is on; transcript: yes, encrypted; live tips: the text in the owner-only `.work` archive; voice prints: still never |
| `docs/en/live-tips.md` sync section | `docs/uk/live-tips.md` | the list of what call sync sends | add the files of section 2.1 |

`docs/en/live-tips.md:1165` ("the voice library stays on the Mac") stays true.

**App text (EN and UK together).** The app makes the same promises in its own text strings, which users see at sign-in,
in Settings and on the call page. They change in the release of the phase that makes them false, in
`app/Resources/i18n/en.json` and `uk.json` (same keys), the tips window `app/Resources/tips/tips.js` (EN and UK tables)
and the macOS permission text `app/Resources/InfoPlist/{en,uk}.lproj/InfoPlist.strings`. Keys and fragments are
verbatim as of 25.11 (EN, then UK); the new wording follows PRIVACY above and is written EN and UK together.

| Phase | Key | Today (EN / UK fragment) | Change |
|---|---|---|---|
| 1 | `gate.intro` (sign-in screen) | "Audio and transcripts stay on this Mac" / "Аудіо й транскрипти лишаються на цьому Маці" | audio is never sent to an AI; for projects with sync on, transcripts, the call's files and recordings are kept on the server, encrypted |
| 1 | `account.what.never` (Settings > Account) | "Never: audio, video, transcripts, voice prints or the text of live tips." / "Ніколи: аудіо, відео, транскрипти, голосові відбитки і тексти живих підказок." | never: voice prints (also inside the speaker list), settings, keys, the local usage log |
| 1 | `account.what.goes` | "links to your recording and transcript in Google Drive" and "Participants' names do not go yet; their email addresses never do." / "Імена учасників поки не надсилаються, їхні адреси не надсилаються ніколи." | add the files of 2.1 (transcript, notes, brief, sheet file, the call's working files with the tips text, the recording), encrypted; names and emails as `PRIVACY.md:14` (decision 17); researched pages only with decision 18(a) |
| 1 | `settings.about.dataBody` | "Audio stays on this Mac. Transcripts, voice prints, settings and logs stay in your folders and the Keychain." / "Аудіо лишається на цьому Mac. Транскрипти, голосові відбитки, налаштування і логи лишаються у ваших папках і Keychain." | as `PRIVACY.md:7` and `:9` above |
| 1 | `wiz.folder.sub` (new project) | "Nothing in it goes to the server." / "Нічого з неї не йде на сервер." | the calls in it go to the server, encrypted, when sync is on; other files of the folder only with decision 6 |
| 1 | `page.has.note` (call page) | "The transcript and the audio stay on this Mac." / "Транскрипт і аудіо лишаються на цьому Маці." | say where this call is: on this Mac and on the Pacenote server, or on this Mac only (sync off or call left out) |
| 1 | `onb.calls.rec.sound.sub` | "Stays on this Mac." / "Лишається на цьому Маку." | kept with the call; on the server, encrypted, when sync is on |
| 1 | `page.rec.driveManual` | "Stays on this Mac; upload from the call page" / "Лишається на цьому Маці; завантаження зі сторінки дзвінка" | this line is the Drive status: "Not in Drive; upload from the call page" |
| 1 | `rec.set.drive.sub` | "The recording stays on this Mac." / "Запис лишається на цьому Mac." | the Drive copy is for sharing; the recording is kept with the call (on the server when sync is on; from phase 3 it may leave this Mac, 4.2) |
| 1 | `tracker.localBanner`, `tracker.kept` | "Everything here is kept in Pacenote on this Mac." and "Kept on this Mac" / "Усе тут зберігається в Pacenote на цьому Маку." and "Зберігається на цьому Маку" | the project register goes to the server as a file, owner only (2.1, 3.2): "kept in Pacenote on this Mac and, encrypted, on the Pacenote server" |
| 1 | `tr.privacy`, `tr.nothingSent` (Transcribe window), and the rule text `rules/transcribe.yaml:15` | "Nothing leaves it until you click Add to Notion." and "Nothing is sent without a click." / "Нічого не виходить назовні, поки ви не натиснете Додати в Notion." and "Без кліку нічого не надсилається." | with a project chosen the transcript joins that project's `live/` folder as a call (`TranscribeWindow.swift:377`), so with sync on it also goes to the server, encrypted, without another click; say so |
| 1 | the rule text `rules/google.yaml:42` | "kept on this Mac" (the Google copy) | as `PRIVACY.md:13`: also stored with the call on the server, encrypted, owner only (3.2) |
| 1 | `sync.call.delete.m` | "Its notes, decisions, tasks, Meeting Sheet and Drive links are removed from the server" and "The files on this Mac and in Google Drive stay." / "Файли на цьому Маці і в Google Drive лишаються." | add the call's files, removed from the storage and its backups within 30 days (as `PRIVACY.md:14`); from phase 3 the download offer of 4.5 |
| 1 | `account.export.sub` | "export.json with every call and part, and a readable Markdown file per call" / "export.json з кожним дзвінком і його частинами" | add the call's files in the folder layout (TERMS above) |
| 1 | Audio promises: `onb.welcome.audio`, `home.welcome.body`, `how.12`, `setup.step.recorder.why`, `set.audioAndVoicePrints`, `page.transcript.local`, `tips.js` `onDevice` (EN line 101, UK line 192), `NSMicrophoneUsageDescription` (both `InfoPlist.strings`) | EN: "Audio stays on this Mac.", "The sound stays on this Mac", "Audio never leaves the Mac", "audio never leaves the Mac", "Audio and voice prints never leave the Mac", "Audio stayed on this Mac.", 'Audio stays on this Mac', "Audio never leaves it." / UK: "Аудіо лишається на цьому Маку.", "Звук лишається на цьому Маці", "Аудіо ніколи не залишає Mac", "аудіо ніколи не залишає Mac", "Аудіо й голосові відбитки ніколи не залишають Mac", "Аудіо лишилось на цьому Маку.", 'Аудіо лишається на цьому Mac', "Аудіо його не залишає." | false for a recorded call with sync on. New core: "Speech is recognised on this Mac; audio is never sent to an AI", plus, where the text has room, "a recording you turn on is kept on the Pacenote server, encrypted, when sync is on". Voice prints keep "never leave the Mac". The tips window footer `onDevice` becomes "Transcribed on this Mac" / "Розпізнається на цьому Mac" |
| 2 | `team.mark.rec`, `team.drive.rec`, `team.drive.transcript` (lead's team list) | "Has a recording in Drive", "Open the recording in Drive", "Open the transcript in Drive" / "Є запис у Drive", "Відкрити запис у Drive", "Відкрити транскрипт у Drive" | with `share_recordings` or `share_transcripts` on (decision 4), new labels that open from the server; the Drive labels stay for calls that only have a Drive link |
| 2 | `rec.saved.notify`, `rec.set.folder.sub` | "Upload it to Google Drive from the call page." and "To keep recordings on a shared drive or show them to your lead, move or share this folder in Google Drive." / "Вивантажити в Google Drive можна зі сторінки дзвінка." and "Щоб записи лежали на спільному диску або їх бачив керівник" | Drive becomes optional (6.2): the lead sees recordings through the server by policy; the Drive upload stays as an option |
| 3 | `rec.set.where`, `call.record.help`, `su.opt.record.sub`, `tips.js` recording `hint` (EN line 21, UK line 114) | "Saved on this Mac in <project>/video/", "Saved on this Mac in the project's video folder.", "Saved on this Mac.", 'Saved on this Mac in the project' / "Зберігається на цьому Mac у <проєкт>/video/", "Зберігається на цьому Mac у папці video проєкту.", "Зберігається на цьому Маку.", 'Зберігається на цьому Mac у папці video проєкту' | new recordings go to the app media folder (4.3) and older ones may be removed from this Mac and open from the server; "Never sent to an AI" stays |
| 3 | `account.delete.sub`, `account.delete.m1`, `account.notice.deleted` | "Calls on this Mac and files in your Google Drive stay.", "Calls on this Mac and files in Google Drive are not touched." and "Calls on this Mac and files in Google Drive stay." / "Дзвінки на цьому Маці і файли у вашому Google Drive лишаються.", "Дзвінки на цьому Маці і файли в Google Drive не зачіпаються." and "Дзвінки на цьому Маці і файли в Google Drive лишаються." | files that exist only on the server are shown first with Download to this Mac (4.5) |
| 3 | `plans.local`, `proj.remove.keepSub`, `set.removesAProjectOr` | "Everything on your Mac: tips, Meeting Sheet, recording and the rest.", "The folder {path} stays on your Mac with its calls and notes.", "The folders stay on your Mac" / "Усе на вашому Маці: підказки, Meeting Sheet, запис та інше.", "Папка {path} лишається на вашому Маці з дзвінками і нотатками.", "Папки лишаються на Mac" | add that recordings removed from this Mac (4.2) stay on the server and open from there |
| decision 3 | `account.syncLater` | "Off by default" / "За замовчуванням вимкнено" | with 3(a): on for new projects; with 3(c): stays |

Stay true, no change (with the reason): `setup.step.voices.why`, `lai.voicesOn`, `set.removesThisPersonS` (voice
prints stay on the Mac, decision 9); `set.builtInBgeM3`, `mem.consent.local`, `ai.group.sub.mac` (the local model
and search, no server embeddings, section 5, D57); `usage.toggle.sub` (the local usage log is not uploaded);
`htask.footer`, `int.hubspot.sync.autoFooter`, `crm.deal.evidence`, `crm.unverified` (HubSpot, not the Pacenote
server); `ntset.autoAdd.i`, `ntset.autoAddRow.tasks.i`, `nlc.body` (Notion and the local Notion copy, `PRIVACY.md:12`
stays); `account.optional` (without signing in nothing is uploaded); `account.notice.out`,
`account.notice.outEverywhere`, `account.everywhere.m` (signing out deletes nothing, on the Mac or the server);
`sync.page.deleted`, `sync.page.removed`, `sync.line.deleted`, `sync.line.removed` ("not sent again" holds);
`wiz.card.sub`, `wiz.card.shared`, `proj.sample.sub` (the project card and the sample project are not call files);
`orgsetup.projects.sub` (calls move with their files, D36); `onboarding.permissions.body`, `feat.transcribe.what`,
`module.transcribe.what`, `home.transcriptSaved`, `settings.pane.recording` (recognition and recording happen on the
Mac); `module.drive.what`, `rec.drive.done`, `rec.set.transcript`, `rec.page.transcriptInDrive` (the optional Drive
copy); `proj.leaves`, `gen.group.sub.data` (headings); `after.draftTo`, `orgsetup.invite.failed`,
`call.whatMatters.info`, `ai.chain.footer` (not about where call files live); `rules/whatsnew.yaml:154` and `:155` (a past
release note). Strings that only say text goes to an AI (`onb.claude.without`) are not affected.
Also hit by the grep below and true after this spec: `how.10`, `how.32` (nothing is sent during the call or to the
client; uploads run after the call); `tracker.foot.local`, `dec.footnote`, `page.trackerNote`, `mem.useAI.off`
(decisions and the Tracker stay on the call page or go to Notion); keys and tokens in the Keychain:
`settings.pane.keys`, `keys.claude.hint`, `int.hubspot.keyFooter`, `int.keysNote`, `ntauth.hint`, `google.intro`,
`onb.tools.foot`, `rules/crm.yaml:3`, `rules/google.yaml:2`; nothing is mailed or posted for the person:
`after.neverSends`, `onb.calls.consent.on`, `feat.followup.what`, `crm.row.email`, `sheet.ui.export.nothingSent`,
`page.fu.reviewHelp`, `orgsetup.invite.sub`, `tips.js` `draftTo` and `neverSends`; recording status lines:
`menubar.status.audioFailing`, `tips.noAudio.title`, `sys.notRecording` and their `tips.js` twins; unrelated wording:
`pm.left`, `local.fallback.help`, `economy.what.jobs`, `sheet.ui.s4.reserve`, `rec.set.folder.defaultAsk.sub`,
`crm.log.unreadable`, `set.activeOfferedInStart`, `again.workingHint`, `modules.tracker.sub`,
`account.methods.disconnect.m`, `org.join.defaultSub` (personal space, D36), `rules/voices.yaml:47` (the voice
library); `tw.endInfo` (the transcript and tips stay in the project folder; text eviction is
phase 4 with decision 7 only, and then this line changes with it); `team.private.page` (a private call stays
private, 3.2); rules and skill lines about Notion, HubSpot and the local model (`rules/ai.yaml:61`,
`rules/usage.yaml:13`, `rules/analytics.yaml:61`, `rules/notion-tasks.yaml:67`, `rules/hubspot-tasks.yaml:4`, `:52`
and `:96`, `rules/commitments.yaml:102`, `rules/whatsnew.yaml:7`, `skill/SKILL.md:104` and `:359`). `rules/generated/`
follows its sources and is not edited by hand.

Not user facing, updated with the code of the phase (no promise to users): `recorder/README.md:98` and `:175`
("Everything stays on this Mac", about the recorder's network use), and the code comments `DriveRecordings.swift:4`,
`Projects.swift:30` and `CallSyncCore.swift:349` (PB-37, decision 18). The existing checks that pin related strings
stay valid: `EvidenceChecks.swift:347` (`mem.consent.local`) and `main.swift:2716` (the Verbatim block); a check that
pins a changed key is updated with it.

**Acceptance grep (each phase release, closes the class).** Before the release of phases 1, 2 and 3, run over
`PRIVACY*.md`, `TERMS*.md`, `README*.md`, `docs/`, `app/Resources/i18n`, `app/Resources/tips`,
`app/Resources/InfoPlist`, `rules/` and `skill/`:

```
grep -rniE "(stay(s|ed)?|kept|saved|lives?) (on|in) (this|your|the) Mac|stay(s)? in your|never (leave|leaves|go|goes|sent)|(leave|leaves) (this|the) Mac|not sent|not touched|nothing (in it )?(goes|leaves)|only the link|transcripts?.{0,80}server|\*\*never\*\*"
grep -rniE "лиша(є|ю)ться (на|в|у) (цьому|вашому|ваших|папці|папках|Mac|Мак)|лиша(є|ю)ться\.|лишилось на|залиша(є|ють)|не покида|не надсила|не йде|не виходить|не зачіпа|лише посилання|\*\*ніколи\*\*"
```

The step has two parts:

1. **Every key and line in the tables of this section is changed** in the release of its phase. This part carries the
   label rows the grep does not catch (the Drive labels, `account.export.sub`, `plans.local`, `account.syncLater`).
2. **Every grep hit is triaged**: changed in that release, or named in the stay-true list with its reason; a hit in
   neither fails the release. The pull request lists the hits and their status.

Exempt as whole files: `rules/whatsnew.yaml` (past release notes) and `rules/generated/` (follows its sources). UK
files follow their EN line (the same change). For the app text (i18n, tips window, InfoPlist) the tables above are the
full list as of 25.11. For PRIVACY, TERMS, the READMEs and `docs/team` the hits of 25.11 are in the tables or stay true
(`PRIVACY.md:18`, the local usage log). `docs/en` and `docs/uk` (32 and 51 hit lines on 25.11)
are not fully triaged here: the docs table above is the baseline and the phase 1 pull request triages the rest.

Lawyer questions this adds to ADR 14.5: storing transcripts and recordings makes Pacenote a processor of call content
for organizations (DPA needed before the first paying team, decision 13); employer client data (ADR 18 question 7,
still open) now includes full transcripts; lead review of recordings plus the B17 scorecard points closer to EU AI
Act employee evaluation rules.
