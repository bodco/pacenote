# PB-122 (SX3): Server as the single source of truth

Status: spec only (D58: no code before the owner's OK). Revision 2, 04.12.2026 (first version 25.11.2026); the open questions of 14.2 were answered on 09.12 (14.1.2). The owner
approved the target on 04.12 with the answers listed in section 14; this revision describes exactly that target. Later
the same day the owner added **three storage modes** (M1 local only, M2 server only, M3 server plus a read-only local
copy) and **sync exclusions**; that addendum overrides the decisions where they differ and is described in section 1A.
Where the text below says "server mode" or describes decisions 1 to 19, it means a project in M2 or M3; a project in M1
works as today. Nothing in this document changes the app, the server or the public PRIVACY and TERMS until the owner
gives the OK to build.

How to read the names: "decision N" is the numbered owner decision list of section 14 (the numbers did not change
between revisions); "D27", "D36" and so on are entries of the private roadmap decision log; "ADR" is the server ADR of
14.11; "G0 to G7" are the GraphRAG phases of block G; "CQ1 to CQ5" are the call-quality tasks.

Sources read for the first version: the sales pilot feedback of 25.11 (section 2, task SX3, decision D58), the sales
mode review of 25.11, the server ADR of 14.11 (B4, sections 0, 2, 6, 7, 9, 11 to 15, 17, 20), the org projects context
spec of 16.11 (D40), the B9 team calls spec of 17.11 (D47), the decision log D20 to D58, `docs/specs/PB-52-g2-evidence-store.md`,
`docs/specs/PB-53-g3-related-evidence-in-preparation.md`, `PRIVACY.md`, `TERMS.md`, `CHANGELOG.md`, `docs/en/live-tips.md`,
`app/Sources/LiveTipsCore/RecordingCore.swift`, `spikes/m0/livetips_m0/evidence/`, `spikes/m0/livetips_m0/judge.py`,
`rules/evidence.yaml`, `spikes/m0/bench/g0/`, on main `d84f227`. For revision 2 the CHANGELOG, `docs/en/live-tips.md`
and `docs/team/README.md` lines marked "(04.12)" were re-read on `c31c8b6`, and in the review fix round the recording
sizes were re-read in code on `11b593f` (`app/Sources/LiveTipsCore/RecordingCore.swift:77` `mbPerHour`, pinned by
`app/Sources/CoreChecks/main.swift:2281`: 569 MB an hour H.264, 366 HEVC, 29 sound only); no other code was re-read. The
owner decisions and the addendum were applied to the text of the first version.

**Line numbers.** Every `file:line` citation in sections 2, 10 and 12 is from main `d84f227` of 25.11 and was **not
re-verified** on 04.12 (main has moved to `c31c8b6`; the citations that were re-read on `c31c8b6` are marked "(04.12)").
The build task re-runs the greps of 2.4 and of the section 10 acceptance step on its own base before it edits anything.

Not verified: current Hetzner Object Storage and Cloud prices. **The spec gives no money figures**: every price is a
named parameter (`P_base`, `T_inc`, `P_tb`, `E_inc`, `P_egress`, `P_cx23`, `P_8gb`, `P_ipv4`, section 9.1) and every cost is a
formula over the volumes in GB and TB, which come from code-pinned recording sizes. The source to read is the Hetzner
Object Storage price page, `https://www.hetzner.com/storage/object-storage/`, which **could not be read in this step
(no web access)**; the build task fills the parameters with the date it read them. Section 9 shows the traffic between
locations in both cases. Also not verified: whether Hetzner offers all three locations, object lock and versioning in
the owner's project today, whether the base price is charged once or per bucket (9.1 gives both cases), whether Hetzner returns or checks a content checksum on upload
(S3 `x-amz-checksum-*`) and how presigned multipart upload behaves for multi-GB recordings, the real call hours of a
sales rep (the only grounded number is about 95 calls a month for one heavy user, ADR section 15), the size of the
project folders of real users (placeholder `F`, section 9), the size and query speed of a project's evidence graph in
Postgres (not measured), and PB-29 (PWA) scope (postponed, see 1).

## 0. Summary

- **Three storage modes, chosen per project** (owner addendum, section 1A). **M1 Local only**: the Mac is the source of
  truth as today, local graph, nothing new on the server, and team features (lead transcript view, project team search)
  do not include this data, which the app says. **M2 Server only**: everything below. **M3 Server plus a local copy**:
  the server is the source of truth and a full read-only copy of the project's Pacenote data sits in the normal visible
  project folder for other apps; a change made outside Pacenote is overwritten from the server. An account default and a
  one-click "same mode for all my projects" exist; an organization can forbid M1 for its projects. The bullets below
  describe M2 and M3 unless they name a mode.
- **Sync exclusions and the person's own files.** Inside a project in M2 or M3 the person can exclude folders and file
  patterns (defaults: log folders and `*.log`, large archives, files above a size limit, all named parameters, editable
  per project). Excluded files are never uploaded, never searched on the server and never seen by the team. **Pacenote
  never deletes or moves a file in the person's project folder that Pacenote did not create, in any mode**; "nothing on
  the Mac" in M2 is about Pacenote's own data.
- **The target (M2 and M3).** The Pacenote server is the single source of truth for everything a person and a team know about
  their calls and projects: transcripts, notes, Meeting Sheets (Verbatim blocks included), briefs, tips logs,
  recordings, the project register, **every file of the project folder that is not excluded**, researched pages, Google copies, the
  call working files, the evidence graph and a full-text index. Small structured data stays in Postgres as today; files
  go to Hetzner Object Storage (S3-compatible), encrypted by the app on the Mac before they reach the bucket.
- **One switch, no phases.** One release brings the modes (section 8). Existing projects stay in M1 until the person
  chooses a mode on the first start (8.0); a project that moves to M2 or M3 runs the one-time migration: it uploads all
  the project's call and project material (minus exclusions), verifies every object by checksum against the server, and
  only then does the app work from the server for that project. A Pacenote-created local original is removed (M2 only)
  only after its checksum is confirmed. There is no period in which the Mac and the server both act as the source of one
  project: a project is in exactly one mode. Testing happens during development, not as production phases.
- **In M2 the Mac keeps none of Pacenote's data permanently** (decision 7). Material is downloaded into a temporary app
  folder for preparation and for the call and wiped after the call. A call's recording and transcript stay on the Mac
  only until the server confirms (checksum) that it has them. Offline mode is dropped for M2 and M3 (M1 keeps today's
  offline behavior). Permanent on the Mac: the Keychain, settings, the local usage log, **voice prints** (decision 9), the
  M3 copy, and the person's own folder files in every mode.
- **Sync is always on in M2 and M3** (decision 3). The mode is the only per-project switch; inside M2 and M3 there is no
  "Don't sync this call" (exclusions apply to the person's own folder files, not to calls). A private call is stored on
  the server too, visible only to its owner, never to a lead and never in a colleague's search.
- **Where the work happens.** Retrieval runs on the server with no AI (full-text and graph queries pick the relevant
  material); the Mac downloads only that selection and runs the AI step with the person's own AI account
  (decision 7b). GraphRAG extraction runs on the Mac that recorded the call, with the person's own AI account; the
  extracted graph is uploaded and stored on the server; the server stores and queries it without AI; for a call the Mac
  downloads the project's graph slice into the temporary folder (decision 19). During a call a question the prepared
  material does not cover makes the app query the server. **There is no AI on the server and no server AI cost.**
- **Who sees what.** The call owner sees everything of their calls. A lead sees transcripts and recordings by policy
  (`share_transcripts`, `share_recordings`, default on for Team and Enterprise, never private calls, every view
  logged; decision 4). A person preparing in a project searches the transcripts and material of every member of that
  project (permission = project membership; decision 10). Admins and staff never open content.
- **What it overrides.** D27 ("transcripts stay on the Mac"), D30 (sync off by default), the "Mac is the source of
  truth" lines of the ADR, D50 offline, D57 "zero network on the tip path" (amended, 5.3). ADR 13 ("nothing in AI on the
  server") **stays valid**: the server stores and queries the graph but never calls a model. Section 12 lists each.
- **Before the switch.** Safety first (decision 12, 8.1): Postgres backups off the API server, a bucket copy in a second
  location, monthly restore tests, two offline copies of the master key. DPA and lawyer review before the first paying
  team (decision 13).
- **Cost.** Text is tiny (about 50 MB per heavy user per month). Recordings dominate (about 0.57 GB per hour of
  standard video) and are kept 90 days by default (decision 11): for 50 users who record every call about 3.4 TB at
  steady state, about 7.1 TB stored with text and the backup copy. Section 9 gives the cost as formulas over named price parameters
  (prices not verified, no money figures in this spec).

## 1. Problem and goals

The sales pilot (one rep for a month, then a team) needs three things the old design did not give:

1. **Nothing is lost with a laptop.** Transcripts, notes, sheets and recordings lived in one Mac's project folder.
2. **One place for the team.** A head of sales opened summaries from the server and the recording and transcript from
   Drive, two permission systems. A colleague preparing for a call could not search the team's earlier calls.
3. **A second or new Mac starts where the last one stopped**, without copying folders by hand.

Goals (SG1 to SG7; G0 to G7 always mean the GraphRAG phases):

- SG1. A copy of record on the server for every artifact of section 2.1, except voice prints (decision 9).
- SG2. Access by the same roles as today (D36, D37, D40, D47) plus the lead policies (decision 4) and project-member
  search (decision 10), always enforced by the server (clients never hold bucket keys).
- SG3. In M2 the Mac holds none of Pacenote's data permanently: a temporary workspace for preparation and the call, a
  pending area for files the server has not yet confirmed, and the voice store (section 4). In M3 a read-only copy is
  added; in M1 nothing changes (section 1A).
- SG4. One-time migration of a project's local and Drive material with no loss when it enters M2 or M3, checked by
  checksum before any local delete, and a verified way back to M1 (sections 1A.3 and 8).
- SG7. The person chooses where each project lives (M1, M2, M3), with an account default and one click for all
  projects; the person's own folder files are never deleted or moved by Pacenote, and excluded files never leave the Mac
  (section 1A).
- SG5. Search and retrieval on the server without AI, and a quality loop (G0 gold set, CQ metrics) that keeps working
  with the graph on the server (section 5.6).
- SG6. Data-loss protection of the new single copy: backups off the server, a second location, restore tests, master
  key copies (8.1), export (4.5).

Non-goals: AI on the server, a web or phone client, semantic (vector) search on the server (later, decision 10), video
retention by deal stage (SX13 builds on this spec), the lead calendar (SX1), billing for storage (B10).

**Dependency: PB-29 (PWA).** PB-29, the phone client, is **postponed until after SX3**. Wherever this spec touches the
phone (a phone or web client reading the server, the lead looking at a call away from the Mac, the same temporary
download and wipe rules on a browser, the server-side access rules of 3.2), it assumes the server API of this spec
exists first; this spec designs no phone client and no PWA storage. A phone or web client only sees projects in M2 or
M3; a project in M1 is not on the server, so it is not on the phone either.

## 1A. Storage modes and sync exclusions (owner addendum 04.12)

Numbered 1A so that the section numbers of revision 2 stay. This section overrides the rest of the spec where they
differ.

### 1A.1 The three modes

| | M1 Local only | M2 Server only | M3 Server plus a local copy |
|---|---|---|---|
| Source of truth | this Mac | the server | the server |
| On the Mac | everything, as today: the project folder with its calls, the local SQLite evidence store (G2) | the temporary workspace and `pending` files (section 4), the voice store, the person's own folder files (never touched) | as M2, plus a full **read-only** copy of the project's Pacenote data in the normal visible project folder (1A.4) |
| On the server | nothing new; today's optional summary sync (D30) stays as it is (open question 8) | everything of 2.1 except excluded files (1A.5) | as M2 |
| Graph | local SQLite store (G2, as today) | on the server, a slice in the workspace for a call (5.3, 5.5) | as M2, plus the person's own graph items as a read-only SQLite file in the copy (1A.4) |
| Team features (lead transcript and recording view, project team search, the colleagues' graph slice) | **not included**, and the app says so where the team would look (1A.6, `storage.m1.teamNote`, `search.team.m1Note`) | included by the rules of 3.2 | as M2 |
| Without the server | works as today (D50 offline with a saved session) | preparation, search and history need the server; a call still records and its files wait as `pending` (4.3) | as M2 for Pacenote; other apps keep reading the copy |

Which owner decisions apply in which mode:

| Decision | M1 | M2 | M3 |
|---|---|---|---|
| 1 one migration, checksum before local delete | runs only when the project moves to M2 or M3 (1A.3) | yes | yes, but nothing Pacenote made is deleted: it becomes the copy |
| 2, 12, 13, 14, 17 storage tree, safety, DPA, owner's projects, files as they are | not applicable (nothing new on the server) | yes | yes |
| 3 sync always on, no "Don't sync this call" | no, today's D30 sync | yes | yes |
| 4, 10 lead policies, team search | not included | yes | yes |
| 5 Drive upload optional, off by default | as today | yes | yes |
| 6 all project folder files go | no | yes, minus exclusions (1A.5) | yes, minus exclusions |
| 7 nothing kept on the Mac | no | yes, for Pacenote's own data | no: the copy stays |
| 7b retrieval on the server | no: local, as today (G3 folder walk) | yes | yes |
| 8, 19 graph on the server, no local snapshot | no: the local store is the graph | yes | yes, plus the read-only graph file of the copy |
| 9 voice prints only on the Mac | yes | yes | yes |
| 11, 16 retention and quotas | not applicable | yes | yes |
| 15, 18 Verbatim block and researched pages uploaded | not applicable | yes | yes |

### 1A.2 Choosing the mode

- **Per project**, with an **account default** (Settings > Storage) that the new project wizard preselects, and a
  one-click **"Use this for all my projects"** that sets the default and moves every existing project to that mode in one
  go (one dialog shows the number of projects, the upload and download sizes, and the projects skipped because their
  organization forbids M1). No choice per folder or per call is required.
- **Org projects** (a reading: the addendum says "per project" and does not say whose choice it is in a shared
  project; open question 11). The mode is the person's choice for **their own material** of the project: two members of one org
  project can keep it in different modes (one in M3, one in M1), unless the organization forbids M1. What one member
  keeps in M1 is simply absent from the team features (3.2, 5.4).
- **Where the mode is stored.** For a project in M2 or M3 on the server (`projects.storage_mode`: `local`, `server`,
  `server_copy`), so every Mac of the person follows it. For a personal project in M1 only on the Mac (nothing new on the
  server); for an org project in M1 the server already knows the project (D40) and also stores the mode, so admins can
  apply the policy below. The account default is a server setting (`account.default_storage_mode`, default `server`
  for new accounts; existing projects at the switch release: 8.0).
- **An organization can forbid M1** for its projects (org policy `allow_local_only`, default allowed, set by the
  organization admin). Then M1 is not offered for that organization's projects (`storage.orgNoLocal`). An org project
  that is in M1 when the policy is turned on keeps working on the Mac as before for `org_local_grace_days` (default 14, a
  named parameter) with a banner (`storage.orgNoLocal.banner`); after that, preparation for that project asks for M2 or
  M3 first. Pacenote never uploads or deletes anything without the person's choice. The person's personal projects are
  not affected.

### 1A.3 Switching between modes, and what happens to the data

Every switch is resumable, shows what moves before it starts, and leaves the project in its old mode until the last step
has succeeded. The person's own folder files (files Pacenote did not create) are never deleted or moved in any switch.

| From > to | What happens |
|---|---|
| M1 > M2 | The migration of section 8 for this project: inventory with the exclusions applied (1A.5), upload, checksum verify, ingest of the local graph store, flip. Then the **Pacenote-created** files of the project (calls, `.work`, register, the local evidence store) are removed from a plain local folder, each only after its `verified_at` (8.3). The person's own files stay in the folder and stay the source of those files: a new or changed own file is uploaded as a new revision. Nothing is removed in a cloud-synced or shared folder (4.6). |
| M1 > M3 | The same upload and verify. Nothing is removed: the Pacenote-created files stay where they are and become the read-only copy (1A.4); the local evidence store is ingested and then replaced by the read-only graph file of the copy. |
| M2 > M3 | The app downloads the project's Pacenote data that the person owns into the project folder in today's layout, checks each file against its `hmac_plain`, and marks it read-only. The dialog shows the size (recordings included). |
| M3 > M2 | A copy file whose `hmac_plain` equals a confirmed server object is removed. A copy file that differs (changed outside Pacenote) is first saved aside as in 1A.4, then removed. Own files are not touched. |
| M2 or M3 > M1 | Refused if the organization forbids M1 (1A.2), and refused while another Mac of the person still has `pending` files of the project. 1) The app downloads every object of the project **that the person owns** (own calls, private ones included, Pacenote's files, recordings not yet expired, the person's own graph items into a new local SQLite store in the G2 schema) into the project folder in today's layout. Colleagues' material of an org project is not downloaded: it stays theirs on the server. An own file that exists on the server but not in the folder (added from another Mac) is written only where no file with that path exists, otherwise next to it with " (from server)" added to the name; an existing file is never overwritten. 2) Every downloaded file is checked against its object. 3) The project flips to M1. 4) Only then is the person's material of this project deleted from the server by the rules of 4.5 (rows marked deleted and keys cleared at once, index and graph rows removed at once, bytes gone from storage and backups within 30 days). The confirmation (`storage.toLocal.m`) says that the team stops seeing the calls and lists recordings that already expired by retention and cannot come back. There is no "keep a server copy" option: that would be a second source. |
| Another Mac of the person | Follows the server setting at its next start: M2 > M3 creates its copy there, M3 > M2 removes it. A Mac that still has M1 files of a project another Mac moved to M2 or M3 runs its own migration (8.2, step 4). After M2 or M3 > M1 on one Mac, the other Macs show the project as "kept on another Mac" and hold nothing of it. |

### 1A.4 The M3 copy

- **Where.** The project folder itself, in today's layout (`live/<date>-<title>/`, `video/`, `live/commitments.jsonl`,
  `live/lessons.md`, `live/sources/`, `.work/` inside each call), so other apps and skills (for example Claude Cowork
  skills) read the paths they read today. The person's graph items are written as `live/graph/evidence.sqlite` in the G2
  schema, read-only.
- **What.** The Pacenote-created data of the person's own calls and project: transcripts, notes, sheets (Verbatim
  included), briefs, the `.work` files, the register, researched pages, Google copies, recordings, the graph file.
  **Not** colleagues' material of an org project: it stays on the server and in the temporary workspace of a
  preparation, because writing it into a folder every app can read would spread colleagues' text beyond what decision 10
  allows (open question 9). Not voice prints (voice store, 4.4). The person's own files are already in the folder.
- **Read-only for other apps.** Each copy file is written without write permission and recorded in the manifest with
  its `hmac_plain`. A file system watcher, a check at app start and a check before each preparation compare the copy
  with the manifest. A Pacenote-created file that was changed, deleted or renamed outside Pacenote is **restored from the
  server**. Before a changed file is overwritten, the changed version is moved to
  `Application Support/Pacenote/overwritten/<project_id>/` and kept `overwritten_keep_days` (default 30, a named
  parameter), and the person gets a notice (`storage.m3.restored`), so an edit made by mistake is not lost silently.
- **Edits happen only through Pacenote.** An edit (a sheet, notes, a brief) is written in the workspace as `pending`,
  uploaded, confirmed, and then the copy is updated from it.
- **New files from other apps.** A file that another app creates in the project folder, even inside a call folder, is
  not a Pacenote file: it is the person's own file, uploaded by the rules of 1A.5 and never deleted or overwritten.
- **Use by Pacenote.** The workspace reads a copy file instead of downloading it when the `hmac_plain` matches, which
  saves downloads. Preparation still runs the server retrieval (decision 7b).
- **Cloud-synced folder.** A copy written into a Google Drive for desktop or iCloud folder is synced to everyone who
  syncs that folder, as call files are today; the app says so once when M3 is chosen for such a folder.
- Settings > Storage shows the size of each copy and of the overwritten folder.

### 1A.5 Sync exclusions

- **What they cover.** The person's own files in the project folder (files Pacenote did not create), in M2 and M3.
  Pacenote's own data (calls, recordings, `.work`, the register) cannot be excluded: for a call the means is the private
  flag (3.2), for a whole project M1 (`excl.callsNote`).
- **Effect.** An excluded file is never uploaded, never indexed, never in retrieval or preparation, never seen by the
  team and does not count toward the quota. It stays in the folder untouched in every mode.
- **Defaults** (named parameters in `sync_exclude_defaults`, copied into each new project, editable per project, with
  Restore defaults):
  - folders `logs/`, `log/` at any depth, and developer folders `.git/`, `node_modules/`, `__pycache__/`;
  - files `*.log`, rotated logs `*.log.*`, `.DS_Store`;
  - archives (`*.zip`, `*.tar`, `*.gz`, `*.tgz`, `*.bz2`, `*.xz`, `*.7z`, `*.rar`, `*.dmg`, `*.iso`) larger than
    `exclude_archive_mb` (default 50);
  - any file larger than `exclude_file_mb` (default 200). Recordings in `video/` are Pacenote's data and not affected.
- **Per project.** The person adds folders (a picker) and patterns (gitignore-like: a trailing `/` for a folder, `*` and
  `**`, case-insensitive), for example `aws-logs/` or `presentments/*.csv`. The list is stored per project on the
  server, encrypted with the owner's DEK (paths are content); the Mac keeps the list it applies in its project settings.
- **Changing the list.** Adding an exclusion that matches files already on the server shows them
  (`excl.removeUploaded.m`) and, on confirmation, removes them from the server by the rules of 4.5 (index and graph rows
  at once, bytes within 30 days); the local files stay. Cancel keeps the list as it was. Removing an exclusion uploads
  the matching files on the next scan.
- **Before the first upload** the migration dry run (8.2) shows the excluded files per rule, with count and size, so the
  person can tune the list before anything leaves the Mac.

### 1A.6 Screens and texts (EN and UK)

Screens: a step "Where this project is kept" in the new project wizard; Settings > Projects > the project > Storage
(the mode and the exclusions); Settings > Storage (account default, "Use this for all my projects", copy sizes, the
overwritten folder, the voice store); the first-start screen of the switch release (8.0); the M1 notes where the team
would look (lead's team list, call page, team search). Keys go into `app/Resources/i18n/en.json` and `uk.json` together;
counts use the existing plural rules.

| Key | EN | UK |
|---|---|---|
| `storage.title` | Where this project is kept | Де зберігається цей проєкт |
| `storage.m1.name` | This Mac only | Лише на цьому Маку |
| `storage.m1.sub` | Calls and files stay on this Mac, as before. Nothing new goes to the Pacenote server. Your team lead and project members do not see these calls, and team search does not include them. | Дзвінки й файли лишаються на цьому Маку, як і раніше. Нічого нового не йде на сервер Pacenote. Керівник і учасники проєкту не бачать цих дзвінків, і пошук команди їх не охоплює. |
| `storage.m2.name` | Pacenote server | Сервер Pacenote |
| `storage.m2.sub` | Calls and files are kept on the Pacenote server, encrypted. This Mac downloads what a call needs and clears it after the call. Your own files in the project folder stay where they are. | Дзвінки й файли зберігаються на сервері Pacenote, зашифровані. Цей Мак завантажує те, що потрібно для дзвінка, і прибирає це після дзвінка. Ваші власні файли в папці проєкту лишаються на місці. |
| `storage.m3.name` | Pacenote server and a copy on this Mac | Сервер Pacenote і копія на цьому Маку |
| `storage.m3.sub` | The server keeps the original. A full copy stays in the project folder, so other apps can read it. The copy is read-only: a change made outside Pacenote is replaced by the server version. | Оригінал зберігається на сервері. Повна копія лежить у папці проєкту, тож інші застосунки можуть її читати. Копія лише для читання: зміну, зроблену поза Pacenote, замінить версія із сервера. |
| `storage.default` | Default for new projects | Типово для нових проєктів |
| `storage.allSame` | Use this for all my projects | Так для всіх моїх проєктів |
| `storage.allSame.m` | {n} projects move to {mode}. To upload: {up}. To download: {down}. Skipped, because their organization keeps projects on the server: {list}. | Проєктів, що переходять у режим «{mode}»: {n}. Завантажити на сервер: {up}. Завантажити на Мак: {down}. Пропущено, бо їхня організація зберігає проєкти на сервері: {list}. |
| `storage.firstRun.title` | Where should your projects be kept? | Де зберігати ваші проєкти? |
| `storage.firstRun.sub` | Until you choose, every project stays on this Mac as before. You can change it for each project later. | Доки ви не оберете, кожен проєкт лишається на цьому Маку, як і раніше. Пізніше це можна змінити для кожного проєкту. |
| `storage.orgNoLocal` | Your organization keeps its projects on the Pacenote server, so This Mac only is not available here. | Ваша організація зберігає свої проєкти на сервері Pacenote, тому режим «Лише на цьому Маку» тут недоступний. |
| `storage.orgNoLocal.banner` | Your organization no longer allows This Mac only for {project}. Choose where to keep it within {days} days; until then it works on this Mac as before. | Ваша організація більше не дозволяє режим «Лише на цьому Маку» для {project}. Оберіть, де його зберігати, протягом {days} днів; до того він працює на цьому Маку, як і раніше. |
| `storage.toServer.m` | Pacenote uploads {n} files ({size}) and checks each one on the server. Calls, transcripts and other files Pacenote made are removed from this Mac only after the server confirms them. Your own files stay where they are. | Pacenote завантажить на сервер {n} файлів ({size}) і перевірить кожен. Дзвінки, транскрипти та інші файли, які створив Pacenote, буде прибрано з цього Мака лише після того, як сервер їх підтвердить. Ваші власні файли лишаться на місці. |
| `storage.toCopy.m` | Pacenote uploads {n} files ({size}) and checks each one on the server. Nothing is removed from this Mac: Pacenote's files stay in the folder as a read-only copy. | Pacenote завантажить на сервер {n} файлів ({size}) і перевірить кожен. З цього Мака нічого не прибирається: файли Pacenote лишаються в папці як копія лише для читання. |
| `storage.toLocal.m` | Pacenote downloads your calls and files of this project ({size}) to this Mac, checks each one, and then deletes them from the server. Your team will no longer see them. Recordings that already expired cannot be downloaded: {n}. | Pacenote завантажить ваші дзвінки й файли цього проєкту ({size}) на цей Мак, перевірить кожен, а потім видалить їх із сервера. Ваша команда більше їх не бачитиме. Записи, строк зберігання яких минув, завантажити не можна: {n}. |
| `storage.m1.teamNote` | Kept on this Mac only: not visible to your team. | Зберігається лише на цьому Маку: команда цього не бачить. |
| `search.team.m1Note` | Projects that a member keeps on their Mac only are not searched. | Проєкти, які учасник зберігає лише на своєму Маку, пошук не охоплює. |
| `team.list.m1Note` (lead) | Some calls of this person are kept on their Mac only and are not shown here. | Частина дзвінків цієї людини зберігається лише на її Маку і тут не показана. |
| `storage.m3.restored` | {file} was changed outside Pacenote and was restored from the server. Your changed version is in {folder} for {days} days. | {file} змінено поза Pacenote, тому його відновлено із сервера. Вашу змінену версію збережено в {folder} на {days} днів. |
| `storage.m3.syncedFolder` | This folder is synced by Google Drive or iCloud, so the copy is shared with everyone who syncs it. | Цю папку синхронізує Google Drive або iCloud, тож копію отримають усі, хто її синхронізує. |
| `storage.ownRemoved.title` | Removed from your folder, still on the server | Видалено з вашої папки, але ще є на сервері |
| `storage.ownRemoved.delete` | Delete from server | Видалити із сервера |
| `storage.ownRemoved.keep` | Keep | Залишити |
| `storage.otherMac` | Kept on another Mac ({mac}) | Зберігається на іншому Маку ({mac}) |
| `excl.title` | Not uploaded | Не завантажується на сервер |
| `excl.sub` | Folders and files listed here stay on this Mac. They are never uploaded, never searched on the server and never seen by your team. Pacenote does not move or delete them. | Папки й файли з цього списку лишаються на цьому Маку. Їх ніколи не завантажують на сервер, не шукають на сервері й не показують команді. Pacenote їх не переносить і не видаляє. |
| `excl.addFolder` | Add folder | Додати папку |
| `excl.addPattern` | Add pattern | Додати шаблон |
| `excl.pattern.hint` | For example aws-logs/ or *.csv | Наприклад, aws-logs/ або *.csv |
| `excl.maxFile` | Skip files larger than {n} MB | Пропускати файли, більші за {n} МБ |
| `excl.maxArchive` | Skip archives larger than {n} MB | Пропускати архіви, більші за {n} МБ |
| `excl.reset` | Restore defaults | Повернути типові |
| `excl.count` | {n} files ({size}) are not uploaded | Не завантажується файлів: {n} ({size}) |
| `excl.removeUploaded.m` | {n} files that match this are already on the server. They will be removed from the server and from team search. The files in your folder stay. | Файлів, що підпадають під це правило і вже є на сервері: {n}. Їх буде видалено із сервера й із пошуку команди. Файли у вашій папці лишаються. |
| `excl.callsNote` | Calls cannot be excluded here. To keep a call to yourself, mark it private. | Дзвінки тут виключити не можна. Щоб дзвінок бачили лише ви, позначте його як приватний. |

## 2. Data model

### 2.1 What goes where

| Artifact | Today | After this spec | Store |
|---|---|---|---|
| Call metadata, summary, decisions, tasks, risks, Meeting Sheet JSON, numbers | Postgres, [enc] | unchanged; the sheet copy in Postgres that leads see still leaves the Verbatim block out, as call sync does today (open question 2); the Verbatim block travels only in the owner-only sheet files | Postgres |
| Transcript `<stem>.md`, `<stem>.app.md` | Mac (and an optional Drive copy) | yes | object, `content` bucket |
| Call notes, brief, `.sheet.md` and their `.app.` variants | Mac; notes as summary only on the server | yes | object, `content` |
| Meeting Sheet files **with their Verbatim blocks** (decision 15) | Mac only (PB-102) | yes, whole, like the rest | object, `content` |
| `.work/` sidecars (tips text, inbox, speakers, cards, facts, HubSpot snapshot, model and timing logs, semantic vectors) | Mac | yes, one archive per call, **as they are** (decision 17); only voice vectors are removed (2.4) | object, `content` |
| `.work/web/<host>` researched pages, `live/google/` Google copies | Mac | yes, owner only (decision 18) | object, `content` |
| Project register `live/commitments.jsonl`, `live/lessons.md`, `live/sources/` | register items only | yes (files), owner only | object, `content` |
| **Project folder files of every project** (decision 6) | Mac or the person's Drive; D40 index on the server | yes, all of them except sync exclusions (1A.5), as they are; the local files are never deleted or moved by Pacenote | object, `content` |
| Recording `.recording*.mp4`/`.m4a`, `.recording.json` | Mac, optional Drive upload | yes, kept 90 days by default (decision 11) | object, `media` bucket |
| **Evidence graph** (entities, claims, edges, snippets with source and line numbers, extractor id) | Mac, local SQLite (G2) | yes, extracted on the Mac and uploaded; stored and queried on the server (decision 19). No local snapshot in M2 (decision 8 is superseded); in M3 a read-only graph file of the person's own items in the copy (1A.4); in M1 the local SQLite store stays the graph, as today | Postgres |
| **Full-text index** of transcripts, notes and project files | no | yes, built by the server (5.1) | Postgres |
| Voice prints `.voices.json`, voice vectors inside `.speakers.json` (`centroid`, `embs`, `lib_added`), the voice library | Mac | **no, stay on the Mac only** (biometric, decision 9); removed from the uploaded archive (2.4) | Mac, permanent |
| Keys, tokens, settings, local usage log | Mac, Keychain | no | Mac, permanent |
| Google Drive recordings and transcripts | optional | an optional upload, **off by default** after the switch (decision 5); Drive files are never deleted by Pacenote | Drive |

The column "After this spec" is for projects in M2 and M3. A project in M1 keeps the column "Today" (1A.1).

Rule of thumb: rows the API must filter, list or check stay in Postgres; whole files go to object storage; the Postgres
`objects` table (2.3) is the only index of the buckets.

### 2.2 Buckets and the tree

Hetzner Object Storage has three locations (Falkenstein, Nuremberg, Helsinki); the API server is in Helsinki.

**Hierarchy (decision 2).** Inside a bucket the objects sit in a tree **organization / project / call**. Separate
buckets exist only where retention or location differs:

| Bucket | Location | Holds | Why separate | Settings |
|---|---|---|---|---|
| `pn-prod-content` | Helsinki | text artifacts, archives, project files, researched pages | kept until the call, project or account is deleted | private, versioning on, lifecycle: noncurrent versions and expired delete markers removed after 28 days |
| `pn-prod-media` | Helsinki | recordings | its own retention (90 days default, per organization override, 9.4) | private, versioning on; expiry by the server's sweep per `retention_days`, not by a bucket-wide rule |
| `pn-prod-backup` | another location (Falkenstein or Nuremberg) | nightly incremental copy of both buckets (already encrypted) and the encrypted Postgres dump | location | private, versioning on; the copy job's credentials allow put, list, head and get but **no delete**; object lock if available (to verify), at most 30 days |
| `pn-staging-*` | any | the same for staging and the development tests | never real data | |

The graph and the full-text index are in Postgres, not in a bucket (5.1), so they follow the Postgres backup.

**Tree and keys.** Names, titles and file paths are content and never appear in a key. The tree uses ids only:

```
o/<org_id>/p/<project_id>/c/<call_id>/<object_id>     objects of one call (transcript, notes, archive, recording)
o/<org_id>/p/<project_id>/f/<object_id>               project folder files (and, for org projects, shared files, D40)
```

A person's personal organization (D36) has its own `org_id`, so every object has a full path. The tree gives per-organization
and per-project listing, export, retention and deletion by prefix. It is not used for access: **access is always decided
by the server** (RLS on the `objects` row, 3.2). **Clients never hold bucket keys**: they get a short-lived presigned URL
for one object from the API after the check. When a call moves between organizations (D36: leaving an organization,
the person takes their calls) or a project moves, the server runs a **move job**: an S3 server-side copy of each object to
the new prefix (the bytes are already encrypted with the object's own key, so nothing is decrypted), a checksum check of
the copy, an update of the `objects` row, and only then deletion of the old object (and of the same object in the
backup bucket by the deletion sweep). Until the row is updated the old key stays valid; a failed move job is retried and
never leaves a call without a valid object.

The backup copy, step by step:

- **Verify.** After each PUT the copy job reads the object back with HEAD (size, and the S3 checksum if Hetzner
  returns it, to verify) and compares it with `bytes` and `sha256_cipher` of the `objects` row; without a checksum it
  reads the object once and hashes it. Only then does it set `backup_verified_at`. List, head and get are read
  rights plus put; the job never needs delete.
- **Deletions.** The copy job cannot delete. Deletions reach the backup through the server's deletion sweep (the
  same one that clears `pn-prod-content` and `pn-prod-media`, 3.1), which uses a separate delete-only credential for
  `pn-prod-backup` and writes a delete marker for each deleted object. The sweep runs nightly, so a deleted object is
  marked in all three buckets within a day; a lifecycle rule on each bucket then removes noncurrent versions and
  expired delete markers after 28 days, so the bytes are gone everywhere within 30 days (if Hetzner lifecycle rules do
  not support this, to verify, the sweep deletes the versions itself). Never a blanket 30-day expiry of current
  objects: that would delete live backups.
- **Leftovers.** If the sweep misses an object, crypto-delete still makes it unreadable once the last dump with the
  wrapped key expires (3.1); the monthly restore test also lists backup objects without a live `objects` row.


No bucket is public. The bucket credentials (`PN_S3_ACCESS_KEY`, `PN_S3_SECRET_KEY`, `PN_S3_BACKUP_ACCESS_KEY`,
`PN_S3_BACKUP_SECRET_KEY` for the copy job, `PN_S3_BACKUP_DELETE_ACCESS_KEY`, `PN_S3_BACKUP_DELETE_SECRET_KEY` for the
deletion sweep) live only in the server `.env` and the owner's secrets file. The Mac never holds bucket credentials.

### 2.3 The `objects` table

New Postgres table `objects` (RLS like `calls`, ADR 7.3):

| Field | Note |
|---|---|
| id, org_id, owner_id | UUID; `org_id` and `owner_id` from the session, never from the request |
| project_id, call_id | `project_id` always; `call_id` for call objects, empty for project folder files |
| kind | `transcript`, `transcript_app`, `notes`, `notes_app`, `brief`, `brief_app`, `sheet_md`, `work_archive`, `web_pages`, `google_copy`, `register`, `lessons`, `recording`, `recording_meta`, `project_file` |
| rel_path **[enc]** | the path inside the project folder, so the app can lay the files out the same way in its workspace (4.1) |
| rev, current | a new revision for every change; each revision is its own row with its own `object_id` (an object key is never overwritten). A revision that is no longer current is kept 30 days after it was replaced, then deleted by the nightly sweep; the current revision is kept until the call, project or account is deleted or a retention rule removes it (4.5, 9.4) |
| bytes, sha256_cipher | for the checksum confirmation (3.1) and dedup |
| hmac_plain | HMAC-SHA256, with the person's **dedup key**, of the plaintext bytes **as uploaded**: lets the Mac skip unchanged files without sending a plain hash (the server can unwrap the dedup key, 3.1) |
| stripped | true only when the uploaded bytes differ from the local file on purpose (`.speakers.json` without voice vectors, 2.4) |
| verified_at, backup_verified_at | when the server confirmed the checksum (3.1), and when the nightly copy job confirmed the object in `pn-prod-backup`. `verified_at` is the only condition of a local delete (8.3) |
| wrapped_key, key_version | the object's data key, wrapped (section 3) |
| bucket, created_at, deleted_at, expires_at | `expires_at` is set for recordings by the retention rule (9.4) |
| visibility_class | `owner_only`, `call` (follows the call: lead policy, 3.2), `project_member` (3.2) |
| origin | `pacenote` (a file Pacenote created: call files, register, graph file) or `own` (the person's own folder file). Only `pacenote` objects may ever be removed from the Mac (M2, 4.6) or overwritten in the M3 copy (1A.4); `own` files never are. **How an existing file gets its origin** (an M1 folder has no record of who wrote what): `pacenote` only when its path and suffix are in the known call layout (`VISIBLE_CALL`, `VISIBLE_PREP` and the sidecar suffixes of `recorder/src/call_layout.py`, the same list the suffix test of 2.4 keeps complete, plus `video/` recordings with a `.recording.json`, `live/commitments.jsonl`, `live/lessons.md`, and inside `live/sources/`, `live/google/` and `.work/` **only the file names Pacenote's code writes there**: in `live/sources/` the browser capture pairs `<slug>-<YYYYMMDD>-<HHMMSS>.html` and `.txt` (`CaptureFiles.base` and `CaptureFiles.folder`, `app/Sources/LiveTipsCore/BrowserCapture.swift:244` and `:228`, pinned by `app/Sources/CoreChecks/main.swift:3090` and `:3103`, read on `4f63e6c`), in `live/google/` and `.work/` the names of their writers, which the build task greps and pins in the classifier test before it edits anything); **anything unknown is `own`, including a file the person put into one of those Pacenote folders**. A file written later by Pacenote is `pacenote` by construction. `origin` governs only removal and overwrite on the Mac; `visibility_class` follows the path (2.1, 3.2), so every file under `live/sources/`, `live/google/` and `.work/` stays `owner_only` whatever its origin |

`call_assets` (ADR 6.2) keeps its Drive links for history; a new `kind = server_object` row points to `objects`.

### 2.4 The call archive and voice prints

Decision 9 keeps voice prints on the Mac only. Decision 15 uploads the Verbatim block, decision 17 uploads files as they
are, decision 18 uploads researched pages. So the old strip rules (Verbatim blocks removed, fail-closed content check,
default-deny list of `.work` files) are **gone**. One rule remains: no voice vector leaves the Mac.

**Classes.** Every file the app writes in a call folder falls into one of two classes:

- `upload`: goes to the server as it is, inside the deterministic `.work` archive (one per call) or as its own object.
- `mac_only`: voice prints only: `.voices.json`, the voice library, and the voice vectors inside `.speakers.json`.

A **suffix test** (pytest, in the build task) lists every sidecar suffix the code writes (`sidecar_of`, `sidecar` and
`CallLayout.sidecar` calls in `recorder/src`, `spikes/m0/livetips_m0` and `app/Sources`) and fails when a suffix has no
class. This is the default-deny of the old design turned into a **default-classify**: a new file cannot ship without
the author saying whether it holds voice data. The visible call files (`VISIBLE_CALL` and `VISIBLE_PREP` in
`recorder/src/call_layout.py`) are separate objects with their own kind in 2.3.

**`.speakers.json` is split.** The app rewrites it for upload from an allowlist; the vectors go to the Mac's voice store
(4.4), keyed by call id, and are merged back when that call is opened on this Mac.

**`.speakers.json` allowlist.** Top level: `clusters`, `roster`, `overrides`, `merged`, `skipped`, `rev`, `updated`,
`source`, `remember`, `edited_at`; everything else is dropped (`lib_added` today). Per speaker in `clusters`:
`name`, `side`, `seconds`, `first`, `how`, `score`, `named_by`, `sample`, `first_quote`, `last_quote`,
`suggestions`; everything else is dropped (`centroid` and `embs` today). Nested values keep a fixed shape:
`sample` only `start` and `end` (numbers); `first_quote` and `last_quote` only `t` and `text`; each item of
`suggestions` only `name` and `score` (what `VoiceLibrary.suggest` returns, `transcriber.py:3872`). The other
top-level values keep the shapes the code writes (`transcriber.py:4409-4421`, `4745-4746`, `fromfile.py:308-310`):
`roster` items only `name`, `side` and `src` (strings); `overrides` and `merged` maps of strings to strings;
`remember` a map of strings to booleans; `skipped` a list of strings; `rev` a number, `updated`, `source` strings,
`edited_at` a number. A value of another shape drops the whole key. `side` (team or client) is uploaded on purpose, and PRIVACY says so (section 10). **Residue.** Every key or field the
allowlist drops is kept, together with the voice vectors, in the Mac's voice store (4.4) keyed by call id, and merged
back into the file when the call is opened on this Mac, so a non-voice key added later is not lost at the wipe (the
suffix test of 2.4 also asks the author to name it).

The archive is built deterministically (entries sorted by path, fixed timestamps and permissions, no compression
metadata that changes between runs), so the same local files give the same bytes and the same `hmac_plain`.
`hmac_plain` and `sha256_cipher` describe the uploaded bytes; to compare a local file with the server the Mac runs the
same split first.

**Acceptance test (archive builder, pytest, development).** One call-folder fixture with voice vectors in `centroid`,
`embs` and `lib_added` of `.speakers.json`, a `.voices.json`, one unknown top-level and per-speaker key in
`.speakers.json`, and an unclassified suffix. The test builds the archive and checks the **unpacked plaintext entries
before encryption** (a search in compressed or encrypted bytes would pass by itself): no number list in
`.speakers.json`, no `.voices.json`, the unknown keys absent, the build is byte-identical twice, and the suffix test fails
on the unclassified suffix. A second test checks that a Verbatim block, pasted text, a researched page and an email
address are **present** and byte-equal in the uploaded objects (decisions 15, 17, 18), so nobody re-adds a strip by habit.

## 3. Encryption and access

### 3.1 Encryption

- Every object is encrypted on the **Mac** before upload with a fresh random key (AES-256-GCM, chunked for recordings so a
  video can be read in parts). The object key is wrapped with the owner's content key (DEK, `user_keys`, ADR 11) by the
  API and stored as `wrapped_key`. The bucket only ever holds ciphertext.
- Upload: the app asks the API for short-lived presigned URLs for a new `object_id` after an RLS check (one PUT for small
  files, presigned multipart parts for recordings, **resumable**: a restart continues from the parts the bucket already
  has), uploads directly to the bucket, then confirms with `sha256_cipher`. **Checksum confirmation:** the API checks the
  size with a HEAD request and the hash through the S3 checksum header if Hetzner supports it (not verified), otherwise
  by reading the object once in the background; only then is `verified_at` set and the object `confirmed`. The Mac
  removes a local original only after that (8.3).
- Download: the API checks access (3.2), returns a presigned GET URL (5 minutes) and the object key unwrapped for this
  viewer over TLS. The app decrypts locally into the temporary workspace (4.1). Large recordings never pass through the API.
- Deleting a person destroys their DEK (crypto-delete) in the live database at once. The wrapped DEK stays in the
  Postgres dumps, kept 30 days, so objects become unreadable everywhere when the last dump holding it expires, within 30
  days; the bucket objects are removed by the sweep within 30 days. PRIVACY says "within 30 days", not "at once".
- Deleting one call: after the choice of 4.5, the API at once sets `deleted_at` on every `objects` row of the call (every
  revision), clears their `wrapped_key`, **deletes the call's graph rows and full-text rows** (3.3) and starts no new
  download. A download already started can finish. The person's DEK stays, so this is not a full crypto-delete: bytes
  stay as noncurrent versions and in `pn-prod-backup` until the sweep and the lifecycle rules remove them, within 30 days
  (2.2). PRIVACY says so.
- `PN_MASTER_KEY` loss would now lose everything. Before the switch release: two offline copies of the master key in
  different places and a written recovery procedure (decision 12, 8.1).
- What the server can read: the API can unwrap keys (it does for leads, for project-member search and for indexing), so
  this protects against a leaked bucket, dump or backup and against staff browsing storage, not against the server
  operator. End-to-end encryption would block lead access, the full-text search and the graph queries of decisions 4, 10
  and 19.

### 3.2 Who sees what

Roles are unchanged: owner, admin, member (org); lead (team, D37); C-level (Enterprise, D37); project members (D40);
Pacenote staff (B6a). **Private calls** (decision 3): stored like every call, visible only to their owner; to a lead
only the fact and the length (D37); never in a project member's search, never in the project's graph slice for others.

| Kind | Call owner | Lead of the owner's team, C-level | Other member of the call's org project (decision 10) | Admin | Staff |
|---|---|---|---|---|---|
| Metadata, summary, decisions, tasks, risks, sheet (Postgres) | yes | yes (as today) | decisions, tasks, risks of non-private calls (D40, as today) | counts only | counts only |
| Transcript, notes (and `.app.` variants) of a non-private call | yes | **policy `share_transcripts`** (decision 4) | **yes: search and open** | no | no |
| Brief, `.sheet.md` (Verbatim included), `.work` archive (tips text, HubSpot snapshot, logs), `web_pages`, `google_copy` | yes | no (leads see the Postgres sheet copy; the brief is owner only) | no | no | no |
| Recording | yes | **policy `share_recordings`** (decision 4) | no | no | no |
| Project register files (`register`, `lessons`, `live/sources/`) | yes | no | no (members keep seeing register items of non-private calls in Postgres) | no | no |
| Project folder files of an **org project** | uploader | no | **yes: search and open** (decision 10) | no | no |
| Project folder files of a **personal project** | yes | no | n/a | no | no |
| Evidence graph items of a non-private call | yes | no | **yes, in the project slice and in retrieval** (5.4) | no | no |
| Evidence graph items of a private call | yes | no | no | no | no |
| Personal organization (D36) | yes | no | n/a | no | no |

Rules:

- **Projects in M1** (1A.1) are not on the server, so none of the rows above applies to them: their transcripts and
  recordings are not in the lead's view and their material is not in project team search or in a colleague's graph
  slice. The lead sees only what today's optional summary sync sends (D30). The app says so where the team would look:
  the lead's team list (`team.list.m1Note`), team search (`search.team.m1Note`) and the call page of an M1 call
  (`storage.m1.teamNote`). Excluded files (1A.5) are not on the server in any mode.
- **Every opening** of another person's transcript, recording or project file by a lead, C-level **or a project member**
  is a `call_views` row (D47 "who viewed my calls", with the purpose `open`) and an audit event without content.
  Material that a colleague's preparation **downloads as a selection** (5.2) is logged once per preparation per call as
  purpose `prep`, so the owner sees "used in a colleague's preparation" without any content. Search hits (the snippets a
  search shows) are not individually logged; each search is an audit event with counts only (no query text) so abuse
  can be spotted. A lead's `share_transcripts` and `share_recordings` openings are always logged (decision 4).
- Leaving an organization (D36): the person's calls and objects move to their personal organization by the move job
  (2.2); their material disappears from the old project's search and slice when the rows are updated.
- D49 (lead sees quotes up to 20 words) stays the rule for the scorecard text, shown to leads even where
  `share_transcripts` is off.
- **Colleagues' text and the person's AI account.** When a member prepares, the downloaded selection may contain other
  members' text, and the AI step runs with the preparing person's own AI account (decision 7b). So colleagues' text can
  reach that person's AI provider. This is inherent in decisions 7b and 10; PRIVACY and TERMS say it (section 10), and
  open question 3 asks whether an organization can switch it off.
- The team list is never cached on the lead's disk (D47): material a lead opens lands in the temporary workspace (4.1)
  like any other download and is wiped when the call page closes.

### 3.3 Searchable derived data on the server (index and graph)

Decisions 7b, 10 and 19 need the server to query content **without AI**, so two derived stores exist in Postgres:

- **Full-text index.** On `verified_at` of a transcript, note or project file the API reads the object, decrypts it in
  memory (it can unwrap the key, 3.1), splits it into segments and stores a Postgres `tsvector` per segment with the call,
  project, owner and visibility. No plaintext copy of the text is stored for the index.
- **Graph tables.** Entities, claims, edges and snippets uploaded by the Mac (5.5). Display text (snippet text, claim
  text, entity names) is stored **[enc]** with the owner's DEK like other Postgres text; the columns the server queries
  (normalized keys, lexemes, ids, time, visibility) are not encrypted.

Consequences, stated plainly: the lexemes of a call (its words and their positions, not its sentences) are readable by
anyone with direct database access, which is the operator; the "staff never read content" rule stays true for the staff
console, which shows counts only. Per-call delete and account delete remove these rows at once (graph and index rows are
deleted in the same transaction as `deleted_at`, so they do not wait for the 30-day sweep); backups hold them up to 30
days. Open question 1 asks the owner to accept this.

## 4. What the Mac holds in M2 and M3 (none of Pacenote's data permanently in M2)

This section is for projects in M2 and M3; a project in M1 keeps today's project folder (1A.1). Decision 7 for M2:
none of Pacenote's data (calls, transcripts, sheets, briefs, notes, the register, the graph) is kept on the Mac
permanently. There is no cache, no pinning, no eviction and no "Keep on this Mac" (M3 is the way to keep a copy). The
person's own folder files are not Pacenote's data and stay where they are in every mode (4.6). The Mac has three areas:

| Area | Holds | Lifetime |
|---|---|---|
| **Workspace** `Application Support/Pacenote/workspace/<project_id>/` | downloaded material for preparation and the call, laid out like today's project folder (`live/<date>-<title>/`, `video/`) so the engine, the skill and the tips window keep their paths; the project graph slice (5.3); the person's edits | wiped after the call (4.2) |
| **Pending** (a state of a file in the workspace, tracked in the manifest `workspace/manifest.json`) | every new or changed file the server has not yet confirmed: the call's recording, transcript, tips log, sheet edits, brief edits | until the server confirms the checksum (3.1); **never wiped before that** |
| **Permanent** | Keychain (keys, tokens, the dedup key), settings, the local usage log, the **voice store** (4.4); in M3 the read-only copy (1A.4); in every mode the person's own folder files | kept |

The manifest records per file: `downloaded` (a wipeable copy), `pending` (not yet confirmed, not wipeable),
`confirmed` (server checksum confirmed, wipeable), with `hmac_plain` and the object id. It is never in a cloud-synced
folder.

### 4.1 Where files live and how the app reads them

The workspace is the only place the engine, the skill, the tips window and the Finder-visible folder read from; it is
filled from the server on demand (in M3 from the copy when its `hmac_plain` matches, 1A.4). In M2 the project folder
(`<project>/live/...`) is no longer the home of calls after the switch, but it stays the home of the person's own files
(4.6). In M2 a person who looks in Finder sees only the workspace and their own files; Export (4.5) or M3 is the way to
get Pacenote's files out.

### 4.2 Lifecycle: prepare, call, after the call

1. **Prepare.** The app asks the server for the relevant material (5.2) and downloads **only that selection** into the
   workspace, then runs the AI step (brief, sheet, tips plan) with the person's own AI account. Saving a brief or a sheet
   writes a new revision: the file becomes `pending`, the app uploads it, the server confirms, the file becomes
   `confirmed`. Nothing is edited on the server directly.
2. **The call.** The recording, the live transcript and the tips log are written into the workspace as `pending`
   files from the first second. The graph slice and the prepared material are read from the workspace. A question
   the prepared material does not cover triggers the server query of 5.3. No network call blocks a tip.
3. **After the call** means: the recording stopped, the after-call steps the person started (summary, notes, follow-up
   drafts, graph extraction, CQ scoring) have finished or been cancelled, and every file of the call is `confirmed`.
   Then the call's files are wiped from the workspace. If a step needs the material later (extraction is deferred
   because the AI account is down, a CQ run), that step downloads what it needs into a job temp folder and deletes it
   when the job ends; a deferred step never keeps the call's files on the Mac.
4. **A prepared call that never happens.** The workspace of a prepared call is wiped when the call ends, or `W` days
   after preparation if no call happened (`workspace_max_days`, default 7, a named parameter). Unsaved edits are
   uploaded first; a file that cannot be uploaded stays `pending` (4.3).
5. **App start.** The app wipes every `confirmed` or `downloaded` file that no upcoming call within `W` days needs. It
   never touches `pending` files. A crash leaves at most the last session's workspace, wiped at the next start.
6. **Reopening an old call** (a person or a lead looking at a call page) downloads it into the workspace like any other
   material and wipes it when the page closes.

### 4.3 When the server cannot be reached, and when a quota blocks an upload

- **Offline mode is dropped for M2 and M3.** Preparation, search and history of those projects need the server. The
  first launch without a connection shows the explanation and Retry (D50 amended for M2 and M3: a saved session no longer
  gives an offline app for them). Projects in M1 work offline as today. In M3 other apps keep reading the copy offline.
- **A call can still start and finish without the server.** Recording and transcription run on the Mac (unchanged). A
  call started with no server and no prepared material runs without context and says so on the call page; a call prepared
  earlier runs with its workspace but without the uncovered-question query (5.3). Everything the call writes is
  `pending`.
- **A network drop mid-call loses nothing**: uploads are resumable (3.1); they resume when the connection is back,
  after the call.
- **A long outage or a quota block.** `pending` files stay on the Mac for as long as it takes. They are never wiped and
  never silently dropped. After 24 hours of unconfirmed files the app shows a banner ("N files of M calls are waiting for
  the server") and Settings > Storage lists them with Export. A quota block (`402`, 9.4) shows the plan limit that was
  hit; raising the quota in the staff console or deleting something releases the queue. This is the data-loss guard of
  the single-copy design (a pending file is the only copy).
- The health line (D53) shows "Pacenote server unreachable".

### 4.4 The voice store (permanent exception, decision 9)

Voice prints stay on the Mac only: the voice library, `.voices.json` per call and the voice vectors split out of
`.speakers.json` (2.4). They live in `Application Support/Pacenote/voices/`, keyed by call id, a few KB per call. They
are not in the workspace and are **not wiped** with it; a call opened later has its names and quotes from the server and
gets its vectors from this store if this Mac has them. A new or second Mac has no vectors and re-learns voices. A lost
Mac loses the voice library. Settings > Storage shows the size of the voice store and offers to delete it.

### 4.5 Export and deletion when the server holds the only copy

In M2 the server copy is the only copy of Pacenote's data, so deletion and expiry need a way out. In M3 the read-only
copy follows the server: a call deleted or a recording expired on the server is also removed from the copy (the copy is
a mirror, not an archive; the same notice and Export come first), so Export is still the way to keep something past
retention in every mode. The person's own folder files are never removed from the Mac by a server delete in any mode:
a server delete of an own file removes only the server object.

- **Export** (Settings > Account > Export): a zip with the folder layout of the person's calls and project files
  (transcripts, notes, sheets, briefs, the `.work` archives, recordings, researched pages), built from the server into
  a folder the person picks. It replaces the old "Download to this Mac first" (which assumed a Mac copy). It is the only
  way to keep a recording past its retention.
- **Delete a call or all server data**: the dialog shows what exists and offers Export first (default) or Delete
  everywhere. Without a choice nothing is deleted. Then the call's rows are marked deleted and keys cleared at once, the
  graph and index rows are deleted, and the files are removed from storage and backups within 30 days (3.1).
- **Retention**: recordings expire after `retention_days` (default 90, decision 11, 9.4). The owner gets an in-app
  notice and an email 14 days before, with the list and an Export link. Text is kept (decision 11). Plan `history_months`
  limits what the server **shows**, not what it keeps, and never deletes a file by itself.
- D44 auto-delete of an inactive account with data (365 days, two emails) now deletes files too; the emails say so and
  link to Export.

### 4.6 The old project folder, Google Drive, iCloud and shared folders

Before the switch a project folder holds Pacenote's files (calls, `.work`, the register, the local evidence store) and
the person's own files. When the project moves to M2 or M3 the migration (section 8) uploads all of them except the
excluded files (decisions 1 and 6, 1A.5). **The rule of every mode: Pacenote never deletes or moves a file it did not
create** (`origin = own`, 2.3). What happens to the local files:

- **The person's own files** stay where they are, in M2 and M3 alike. The project folder stays a **live source** for
  them: the app watches it (a file system watcher plus a scan at app start and before each preparation), uploads a new
  or changed own file as a new revision, and applies the exclusions. A file deleted locally by the person is not deleted
  on the server automatically: the project's Storage page lists "Removed from your folder, still on the server" with
  Delete from server and Keep, so a mistaken local delete cannot erase the only server copy.
- **Pacenote's files in a plain local folder, M2**: after the checksum is confirmed (8.3) they are removed from the Mac,
  as decision 1 says. The migration screen lists the count and size first and asks for one confirmation
  (`storage.toServer.m`).
- **Pacenote's files, M3**: nothing is removed; they become the read-only copy (1A.4).
- **A folder inside Google Drive for desktop, iCloud Drive or a File Provider location, or a shared D40 Drive folder**
  (detected by the known paths and the File Provider attribute): the app uploads and verifies but **never deletes**
  there, not even Pacenote's files in M2, because a delete would propagate to every other person and Mac that syncs the
  folder. In M2 those old Pacenote files stay as they were and the app writes no new ones there; the person is told
  once, and M3 is suggested for such a folder.
- **"Add files" in the app** (a picker or a drop on the project) stays as a second way in, for a file that sits outside
  the project folder: the app uploads it from where it is and **never deletes it there**; only the app's own workspace
  copy is wiped. A file inside the project folder needs no "Add files": the watcher takes it.
- A Mac that already has a file from a sync of the same folder and finds the same `hmac_plain` on the server marks it
  `confirmed` and uploads nothing (dedup between two Macs of one person).

## 5. Retrieval, search and the graph (decisions 7b, 10, 19)

Sections 5.1 to 5.5 describe projects in M2 and M3. A project in M1 keeps today's local path: G3 preparation by a
folder walk, the local SQLite evidence store (G2) for extraction and lookup, no server retrieval and no server graph.
5.6 covers the quality loop for both paths.

### 5.1 What the server stores and does (no AI)

The server never calls a model. It runs three things:

| Piece | What | Built from |
|---|---|---|
| Full-text index (3.3) | Postgres full-text search over segments of transcripts, notes and project files | built by the server from the object on `verified_at` |
| Graph (3.3) | entities, claims, edges, snippets with source and line numbers, `extractor_id`, rules version, call and project ids, visibility | uploaded by the Mac that extracted the call (5.5) |
| Retrieval | queries over the two above, always **access and time first** (visibility computed in SQL before ranking, as G2 does today), then ranking | API endpoints below |

API (names are working names): `POST /v1/retrieve` (prepare and live, 5.2 and 5.3), `GET /v1/graph/slice?project=`
(5.3), `POST /v1/graph/ingest` (5.5), `POST /v1/search` (team search, 5.4). Every one checks RLS and the visibility of
3.2; none logs query text.

### 5.2 Preparation

A person preparing for a call in a project:

1. The app sends the call's context to `retrieve`: the project, the series, the attendees and companies, the agenda
   and sheet terms, the call title, the time window. (This is text from the person's own Mac to the person's own server
   over TLS; no AI.)
2. The server runs full-text and graph queries and returns a **selection**: a ranked list of objects (transcripts,
   notes, project files, register items) and graph items with a reason (series, entity, term, recency) and with the
   owner of each, within the person's visibility (own calls, plus other members' non-private material of the same
   project, decision 10).
3. The Mac downloads **only that selection** into the workspace (a size cap per preparation, `prep_max_mb`, a named
   parameter) and runs the AI step with the person's AI account. G3's `auto_sources` (last 3 calls of the series, 7 days
   of folder files) is one of the server's retrieval rules instead of a folder walk.
4. Colleagues' items are logged as purpose `prep` (3.2).

### 5.3 During the call

- **The prepared material and the project graph slice are local.** The app downloads the **project's graph slice** into
  the workspace with the other material and loads it into a temporary read-only SQLite file in the G2 schema, so the
  live lookup (PB-52 section 11.4: in-memory snapshot, `search(mode="live")`, 150 ms budget, no query embedding) runs on
  local data. The slice has the project's non-private graph items and the person's own private ones, bounded by
  `slice_max_items` (a named parameter; beyond it the server keeps the most relevant by the call's context).
- **An uncovered question queries the server.** When a question has no answer in the prepared material and the slice,
  the app sends it to `retrieve` with `mode=live`. This is **asynchronous with a time limit** (`live_fetch_ms`, default
  800): the tip is never held for it; if the answer arrives in time and is still relevant it is shown, otherwise it is
  dropped. If the server is unreachable the query is skipped silently and the call goes on.
- This **amends D57** ("zero new network calls on the tip path"): the tip path still waits for nothing from the network;
  the uncovered-question fetch is the one new, optional, bounded call on the call's path. The effect on G4 is in 5.6.

### 5.4 Team search (decision 10)

A person preparing for a call in an org project searches the **transcripts and material of every member of that
project**; the permission is project membership. Server full-text search, no AI. Rules:

- Scope: the member's own calls and every other member's **non-private** calls of **that project** (transcripts, notes,
  project folder files, graph items). Other projects of the same organization are not searched unless the person is a
  member. Private calls of anyone are never in the results (decision 3).
- **M1 and excluded files are not searched.** Projects a member keeps in M1 and files excluded by 1A.5 are not on the
  server, so they are never in the results. The search screen says so in a footer (`search.team.m1Note`) whenever the
  project has a member who keeps it in M1, without naming the member.
- Material that is not shared stays owner-only (3.2): briefs, sheets, the `.work` archive, researched pages, the register
  files, recordings.
- A hit shows a snippet; opening the whole file is logged as purpose `open` (3.2); a preparation download is logged as
  `prep`.
- Semantic (vector) search is later and outside this spec. A lead's own search over the team (B9) keeps the Postgres
  summaries as today; whether a lead may also use the transcript index within `share_transcripts` is open question 2.

### 5.5 The graph: extraction on the Mac, storage and queries on the server (decision 19)

- **Extraction runs on the Mac that recorded the call**, with that person's AI account and cost ceiling (G2's worker and
  route), after the call. The prompt, schema, rules and `extractor_id` (`<rules_version>:<hash of the prompt prefix>:10`)
  are unchanged. Before extracting, the Mac loads the project slice (5.3) so entities and claim keys fold into what the
  project already has. There is **no server AI and no server AI cost**.
- **Upload.** The Mac sends the extraction as a delta (new entities, claims, edges, snippets with their source ids and
  line numbers) to `graph/ingest`. The server validates the schema and, because it holds the transcript, **checks each
  quote against the stored snippet text deterministically**; items that fail are rejected and counted. It merges by the
  normalized claim key and entity fold (the G2 rules), so two members extracting calls of the same project do not
  duplicate. The server never trusts a client's visibility field: it is taken from the call.
- **Revoke and hide.** Today's hide, exclude and revoke states (G2 `source.state`) become server rows: the Mac sends a
  state change; the server applies it to the call's items. Deleting a call deletes its items at once (3.1).
- **Migrated history (who extracts and what it costs).** The existing local stores upload their already extracted items at
  the switch (8.2): no new extraction cost for what is already extracted. Calls with no local extraction are extracted
  lazily **on the owner's Mac**, newest first, in the background, under that person's cost ceiling; no Mac extracts
  another person's call (a lead's AI never sees a rep's transcript through this path). The cost per call is not
  estimated here (S3 calibrates). Open question 5 asks whether this backfill runs automatically.
- **Rules version changes.** Items carry `extractor_id` and `rules_version`. When the rules change, the owner's Mac
  re-extracts its own calls for active projects on its next preparation, under the cost ceiling; the new items supersede
  the old ones for that call. Versions coexist meanwhile and the server ranks across them. A call whose owner has left
  stays at its old version.

### 5.6 Quality: G0 and CQ in this design, and what changes for G2 to G5

**Short answer.** Extraction is unchanged and still runs on the Mac, so the prompt, schema, rules, evidence model,
G0 gold set and CQ metrics carry over. What is new is a second store (Postgres) and a second search implementation
(server), plus a slice that is loaded locally for the call. Both must be measured against the same gold set.

**G0 gold set.** It stays synthetic and in the repo (D57, PB-52: never the owner's real calls) and runs wherever the
code runs (developer Mac, CI). What changes: the evidence code is split behind a small store interface
(`fold`, `find_quote`, `claim_nkey`, `visible_entities`, `search`; estimate 2 to 4 days, not measured), with the SQLite
store as the first implementation and the Postgres store as the second. G0 gets four variants on the same fixtures and
the same gold hash (a small-gold miss still fails as "fixture stale", PB-52 section 14):

1. `sqlite` (today's): the baseline, and **a product path of its own**, because projects in M1 keep the local SQLite
   store for extraction, preparation and live lookup (1A.1). It stays a release gate in its own right, not only a
   reference for the other variants; the M3 graph file (1A.4) uses the same schema and is read through the same code;
2. `server`: the extracted fixture is ingested into a staging Postgres and queried through the server search; **no column
   may regress** against `sqlite` (PB-52 G0 gate wording);
3. `slice`: the server slice is downloaded, loaded into the temporary SQLite file and queried in live mode; the same
   answers as `server` for the covered questions and the 150 ms budget met;
4. `retrieval`: for each gold question, the gold evidence is inside the server's preparation selection (recall at the
   selection size, 5.2). This is the quality number for decision 7b, which did not exist before.

**CQ1 to CQ5.** They score the person's tips and calls on the Mac, right after the call, from the workspace files
that are still there before the wipe (4.2); the scores go to the server as events (`call_quality`, `tip_scored`), never
content. Telemetry gains `store` (`server_graph`), `source_mix` (own, colleague), `retrieval` counts (selected,
downloaded, uncovered queries, time to answer), the project's `storage_mode` (so M1 and M2 or M3 quality can be compared)
and the model, route and release ids, so a regression splits by
release, route and store on the console Quality page (CQ5). These are requirements of this spec; CQ4 is not in code
on this branch (grep finds nothing). The server logs only counts and latency for retrieval, no content.

**Release gate.** The same `extractor_id` and G0 gold hash on both sides; the G0 variants above all green; CQ per release
and route on real calls catch a drop the synthetic set misses.

**What changes for each GraphRAG phase** (PB-52 and PB-53 need amendments, not new designs):

- **G2 (store).** In M1 nothing changes: the SQLite file stays the person's long-lived store. In M2 and M3 it is no longer
  the long-lived store: it becomes the **temporary** file built from the server slice (for extraction dedupe and for live
  lookup); M3 adds the read-only graph file of the copy. The store interface serves both. The state tables, revoke log and snapshot move to
  the server (5.5); the old "location flag" for evicted sources is not needed (no eviction). PB-52 gets an amendment
  for the ingest endpoint and the store interface.
- **G3 (related evidence in preparation).** Keeps its logic; its inputs come from the server selection (5.2) and the
  slice instead of a folder walk. PB-53 gets an amendment.
- **G4 (live lookup).** **No longer held.** It is built on the downloaded slice (local, read-only, in the G2 schema),
  with the bounded server fallback for an uncovered question (5.3). It is a new spec (there is none on main) and it must
  say: the slice is the project's, colleagues' items included; the fallback is never on the tip's critical path; its
  results are flagged as from the server. For a project in **M1** the same live lookup runs on the person's local
  SQLite store, with **no** server fallback (nothing of the project is on the server); the G4 spec covers both, and the
  G0 `sqlite` variant gates the M1 path while `slice` gates M2 and M3.
- **G5 (after-call links).** After G3 as planned; runs on the Mac after the call with the slice and uploads the links as
  a delta.
- **G7 (team graph).** Partly delivered by this spec: the project graph is shared between members of an org project.
  What remains for G7 is a graph across projects or an organization and semantic search.

## 6. What the migration moves

The migration is the one-time upload of section 8, run for a project when it moves from M1 to M2 or M3 (1A.3). A
project that stays in M1 is not migrated. This section lists the sources and their special cases.

1. **Local project folders**: every file of the project folder: calls (`live/<date>-<title>/`, `video/`, `.work/`), the
   register, `lessons.md`, `sources/`, the person's own files except the excluded ones (decision 6, 1A.5),
   `.work/web/`, `live/google/`.
   Per file: classify (2.4), build or split, encrypt, upload, server confirms the checksum (3.1), the manifest marks it
   `confirmed`.
2. **Google Drive data.** Recordings and transcripts that Pacenote uploaded to Drive are app-created files, so `drive.file`
   can read them. The Mac uploads its **local** copy when it still has one; only when the local file is gone does it
   download from Drive (the call's `recording.json` has the file id) and then upload. The server never gets Drive tokens
   (ADR 3.5 stays). Drive files are never deleted by Pacenote. "Upload recordings to Google Drive" stays as an optional
   share, **off by default** after the switch (decision 5); a person who had it on keeps their own setting.
3. **Local evidence stores** (`evidence/<uid>.sqlite`): the extracted items go to `graph/ingest` (5.5) with their
   `extractor_id`; the server validates the quotes against the uploaded transcripts. The local file is removed only after
   the server confirms the ingest counts. Calls with no extraction are backfilled later (5.5).
4. **Existing server data**: Postgres rows (summaries, decisions, tasks, risks, sheets, metadata) are not moved. The notes
   file and the summary row describe the same notes; the summary row stays the one the API lists.
5. **Voice prints** are not uploaded: `.voices.json`, the voice library and the vectors split out of `.speakers.json`
   move into the permanent voice store (4.4).
6. **A second Mac of the same person**: when a project is in M2 or M3 on the server, it migrates its own local files of
   that project on its next start (1A.3). Dedup by `hmac_plain` stops the same file
   uploading twice; its local copies are removed after the server confirms them. The old app on a Mac that has not
   updated is refused by the API (8.4).
7. **Recordings older than the retention.** Retention (decision 11) would delete a migrated recording older than 90 days
   right after the upload, and the server copy would be the only one. So the retention clock of a **migrated** recording
   starts at the migration date, not at the recording date (`retention_started_at`), and the 14-day expiry notice
   (4.5) applies as for any recording. Open question 4 asks whether the owner wants that grace.
8. **The Notion local copy** (`PRIVACY.md:12`, files in the work folder): not a call file and not in a project folder
   unless the person put it there; if it is in a project folder it is a project file (decision 6) and goes.

## 7. Failure and edge cases

| Situation | What happens |
|---|---|
| Server unreachable when preparing | preparation shows "needs the server"; no partial answer from memory; Retry |
| Server unreachable when a call starts or during it | the call runs and records (4.3); uncovered-question fetch skipped; files `pending` |
| Upload interrupted (app quit, sleep, network) | resumes from the parts the bucket has (3.1); the file stays `pending` |
| Checksum mismatch on confirmation | the object is not `confirmed`; the app uploads again as a new revision; the local file is kept; after 3 failures the file is flagged in Settings > Storage and a staff alert is raised |
| Quota reached | `402`, files stay `pending`, banner, never wiped (4.3, 9.4) |
| Server down for days | calls still record; `pending` grows; nothing is deleted; uploads resume (4.3) |
| Retention expires a recording | 14-day notice with Export (4.5), then deleted from the server and backups within 30 days |
| Lead opens a rep's recording on another Mac | downloads to that Mac's workspace for the viewing, logged (3.2), wiped when the page closes |
| Two members extract calls of one project | the server merges by claim key and entity fold (5.5) |
| Person leaves the organization | the move job (2.2) takes their calls to their personal organization; their material leaves the old project's search |
| Another app edits, deletes or renames a Pacenote file of the M3 copy | restored from the server; a changed version is saved aside for 30 days with a notice (1A.4) |
| Another app creates a file in the project folder (M2 or M3) | it is the person's own file: uploaded unless excluded, never deleted (1A.4, 4.6) |
| The person deletes an own file from the folder (M2 or M3) | kept on the server and listed for Delete or Keep (4.6) |
| An exclusion is added for files already on the server | they are listed and, on confirmation, removed from the server and the index; the local files stay (1A.5) |
| The organization forbids M1 while a member's project is in M1 | works locally for the grace period, then asks for M2 or M3; nothing uploads or is deleted without the person's choice (1A.2) |
| A switch to M1 is interrupted or a download fails its checksum | the project stays in M2 or M3 and nothing is deleted from the server; the switch resumes (1A.3) |

## 8. The switch release and its safety

Decision 1: one release switches over; no phases, no canary weeks, no period of two sources of truth. Testing happens
during development. This section keeps only what protects against data loss. With the addendum the release brings the
three modes; the migration below runs for each project that moves to M2 or M3, at the switch release or later.

### 8.0 The mode of existing projects in the switch release

On the first start of the switch release the app shows one screen (`storage.firstRun.title`) with the three modes, the
account default and "Use this for all my projects". **Until the person chooses, every existing project stays in M1**,
exactly as before the release: nothing is uploaded and nothing is removed without a choice. Org projects whose
organization forbids M1 follow 1A.2 (grace period, then a choice of M2 or M3). Which mode the screen preselects is open
question 10. New projects created after the release take the account default.

### 8.1 Preconditions of the release (decision 12)

All four are required **before the switch release ships** (they are built and checked during development, on staging and
then on the production server):

1. **Postgres backups kept off the API server** (an encrypted dump to a place other than the server's disk, 30 days).
2. **A bucket copy in a second location**: `pn-prod-backup` with the nightly incremental copy that sets
   `backup_verified_at` (2.2).
3. **A monthly restore test** that restores Postgres and a sample of objects (including recordings) from the backup
   location and compares checksums.
4. **Two offline copies of the master key** (`PN_MASTER_KEY`) in different places and a written recovery procedure.

DPA and lawyer review before the first **paying** team (decision 13) is a business precondition for that team, not a
build gate of the switch release; the owner's own use needs neither (decision 14).

### 8.2 The one-time migration (when a project moves from M1 to M2 or M3)

1. **Inventory (dry run first).** The app scans the project folder and evidence store and builds the manifest
   without uploading. It shows the counts and sizes ("about 2.4 GB, of which recordings 2.1 GB"), the excluded files per
   rule (1A.5), the Pacenote files that will be removed afterwards (M2 only, 4.6), and the cloud-synced folders that will
   not be touched. A dry-run command exists for the
   build task and for the owner's check before the first real run.
2. **Upload per project, resumable.** Per file: classify, build, encrypt, presigned upload (multipart for recordings,
   resumable), the server confirms the checksum (3.1), the manifest marks it. Order: projects with upcoming calls first,
   text before recordings. Paused during a call, on battery under 20% and on a metered network. A restart resumes from
   the manifest. Files added while it runs join the manifest.
3. **Verify.** The server holds `verified_at` for every object of the project, every `wrapped_key` is present, the
   graph ingest counts match the local store, and a second scan of the folders finds nothing new or changed.
4. **The project flips to M2 or M3** when step 3 is true for all its objects: the app starts working from the
   server (preparation, search, the workspace of section 4). Until then the project is in M1, exactly as before; the
   server is not yet used for it. There is no state in which both are used. Other projects of the same person flip
   independently: the addendum makes the mode a per-project choice, so the per-project flip is now settled. A second Mac of the same person that still has local files of a
   project another Mac already flipped keeps working only on its own local files for that project and does not read the
   server for it; its files upload with dedup and it flips when its own step 3 is true, then it sees the union.
5. **In M2, Pacenote's local originals are removed** only after their checksum is confirmed (8.3) and, for a plain local
   folder, after the confirmation of 4.6; never in a cloud-synced or shared folder, never in M3, and **never the
   person's own files** (`origin = own`, in any mode).

### 8.3 What protects against data loss (the whole list)

- **Checksum before any local delete.** A local original is deleted only when its object has `verified_at` set. Not
  before, never on an upload that merely returned success.
- **Resumable upload.** An interrupted upload continues; it never restarts a multi-GB recording from zero and never leaves
  a half object counted as confirmed.
- **Pending is never wiped** (4.2): a file the server has not confirmed is the only copy.
- **Only Pacenote's own files are ever removed or overwritten** (`origin = pacenote`, 2.3); the person's own folder files
  never are, in any mode (4.6, 1A.4).
- **The way back to M1 deletes nothing on the server before every download is verified** (1A.3), and an M3 file changed
  outside Pacenote is saved aside before it is overwritten (1A.4).
- Nothing else is a gate. In particular there is **no 30-day dual-keep and no wait for the backup copy** before a local
  delete (decision 1 keeps only the two protections above). The nightly copy runs anyway (8.1); whether a local delete
  should also wait for `backup_verified_at` (at most one night) is open question 6.

### 8.4 Old clients and the release guard

After the switch the API refuses a client older than the switch release (a minimum client version, with the message
"Update Pacenote"). Without it an old app on another Mac would keep acting on its own local files while the server is the
source, which would be two sources again. Material an old app created before it updates is migrated on the first start
of the new app only for projects that are already in M2 or M3 (8.2); projects in M1 stay as they are (8.0).

### 8.5 Testing during development (not phases)

All of it before the release, on staging buckets and synthetic data (no real calls): the archive and suffix tests (2.4); a
kill of the app at every step of the upload and resume; an injected checksum mismatch; a test that the wipe never touches a
`pending` file; a migrated recording older than the retention; a cloud-synced folder that must not be deleted from; the
origin classifier on a fixture folder (known call-layout files are `pacenote`, a document named like a call file
but outside the layout and every unknown file are `own`, and a file of the person's own put into `live/sources/`,
`live/google/` or `.work/` is `own` and is still on the Mac, byte-identical, after M1 > M2); a folder with the person's own files that must be
byte-identical after every switch (M1 > M2, M1 > M3, M2 > M3, M3 > M2,
M2 > M1, M3 > M1); an M3 copy file changed, deleted and renamed by another process; the default and a custom exclusion
(an excluded file never reaches the bucket, the index or a search); a switch back to M1 killed at every step; the
quota block; the restore drill of 8.1; the G0 variants (5.6); a dry run on a copy of the owner's folders only with the
owner's OK. Then the owner's own first run is the release.

## 9. Cost for 5 and 50 users

### 9.1 Inputs

| Input | Value | Source |
|---|---|---|
| Call hours per user per month, `H` | 40 (heavy), 20 (typical) | estimate; about 95 calls a month for one heavy user (ADR 15) at about 25 min |
| Text per call | about 0.5 MB with `.work` sidecars | estimate |
| Recording, standard preset, H.264 | about 569 MB per hour (1200 + 64 kbps) | `app/Sources/LiveTipsCore/RecordingCore.swift:77` `mbPerHour`, pinned by `app/Sources/CoreChecks/main.swift:2281` (`== 569`), read on `11b593f` |
| Recording, standard preset, HEVC | about 366 MB per hour | same lines (`== 366`) |
| Sound only | about 29 MB per hour (64 kbps) | `main.swift:2281` (`RecordingPreset.audioMBPerHour == 29`) |
| Share of calls recorded with video, `r` | 0, 0.5, 1 | scenario |
| Recording retention `R` | 90 days (default, decision 11) | decision 11; an organization can raise it |
| Project folder files per user, `F` | **placeholder 2 GB**, one-time plus growth | **not measured**; the dry run (8.2) reports the owner's real number first |
| `P_base`: Object Storage base price per month | **not set** | **unverified**: to be read from `https://www.hetzner.com/storage/object-storage/`; not read in this step (no web access) |
| `T_inc`: TB stored included in `P_base` | **not set** | **unverified**, same page |
| `P_tb`: each extra TB stored per month | **not set** | **unverified**, same page |
| `E_inc`: TB of egress included per month | **not set** | **unverified**, same page |
| `P_egress`: each extra TB of egress | **not set** | **unverified**, same page |
| Whether `P_base` and `T_inc` apply once per account or per bucket | both cases below | **unverified**, same page |
| `P_cx23`, `P_8gb`, `P_ipv4`: API server today (CX23), the 8 GB step (9.3) and its IPv4, per month | **not set** | **unverified**: Hetzner Cloud price page |

Only projects in M2 and M3 cost storage; a project in M1 costs nothing new. The numbers below assume every project is
in M2 or M3. **No money figure is given in this spec**: the volumes come from code (recording sizes) and estimates
(`H`, `F`), the prices are the parameters above. The build task reads the price pages and the Hetzner rule for traffic
between locations, writes each value with the date it read it, and evaluates the formulas of 9.2 and 9.3; if the result
makes storage a large share of the plan price, that is an input to the quota numbers of 9.4, not to the design. Both
traffic cases are computed below.

Stored: text and project files grow without limit; recordings reach a steady state of about `R/30` months of growth.
Monthly storage cost, with the three production buckets of 2.2: `pn-prod-content` holds `TB_c` (text and files),
`pn-prod-media` holds `TB_m` (recordings), `pn-prod-backup` holds a copy of both, so the total stored is
`2 x (TB_c + TB_m)`:

- **Base price once per account** (included volume pooled): `P_base + max(0, 2 x (TB_c + TB_m) - T_inc) x P_tb`.
- **Base price per bucket** (included volume per bucket):
  `3 x P_base + (max(0, TB_c - T_inc) + max(0, TB_m - T_inc) + max(0, TB_c + TB_m - T_inc)) x P_tb`. Replaced revisions (30 days) are text only and
negligible. The graph and the index live in Postgres (disk, not Object Storage); their size is **not measured** (the
estimate comes from the build task's staging data, S3).

### 9.2 Results (H = 40, standard H.264, recordings kept 90 days, prices as parameters)

| Scenario | Growth per month | Recordings at steady state (`TB_m`) | Stored in total with the backup copy |
|---|---|---|---|
| 5 users, sound only for every call | about 6 GB | about 18 GB | about 0.06 TB |
| 5 users, video for every call | about 114 GB | about 340 GB | about 0.7 TB |
| 50 users, text only (12 months: about 29 GB, plus `F`: about 100 GB) | about 2.4 GB | none | about 0.26 TB |
| 50 users, video for half the calls | about 570 GB | about 1.7 TB | about 3.7 TB |
| 50 users, video for every call | about 1.1 TB | about 3.4 TB | about 7.1 TB |
| 50 users, video for every call, organization raised retention to 365 days (sensitivity) | about 1.1 TB | about 13.7 TB | about 27.7 TB |

`TB_c` (text and files) is about 0.13 TB for 50 users after 12 months (29 GB plus the `F` placeholder) and about
0.01 TB for 5 users; the totals above are `2 x (TB_c + TB_m)`, rounded. The cost of each row is the formula above with
these volumes. The volumes are what the design is checked against: they grow linearly with users, `H`, `r` and `R`,
and recordings dominate.

With H = 20 every number halves. Text and project files add about 30 GB a year for 50 users plus `F`, small
next to recordings.

Egress and transfer. Monthly egress cost: `max(0, E - E_inc) x P_egress`, where `E` is the egress volume in TB.

- The nightly copy to `pn-prod-backup` is incremental: about one month's growth a month, about 1.1 TB at 50 users with
  video for every call. Whether traffic between two Hetzner locations counts as egress is not verified, so both cases:
  - **It does not count**: `E` is only downloads (below), about 0.1 TB a month at 50 users with video.
  - **It counts**: about 1.1 TB of copy plus about 0.1 TB of downloads, `E` is about 1.2 TB a month.
    5 users with video: `E` is about 0.11 TB.
- **M3 and switches add full-copy downloads.** Creating an M3 copy (M2 > M3, a second Mac in M3) or a switch to M1
  downloads the person's whole project once, recordings included: up to about 70 GB for a heavy user with video and the
  90-day rule, about 1 GB without recordings. Afterwards an M3 copy only takes each new or changed object once, which is
  about the user's monthly growth (up to about 23 GB a month for a heavy user with video). Example, 50 users all in M3
  with video for every call: about 1.1 TB a month of copy downloads, the same size as the backup copy; worst case (it
  and the backup both count) `E` is about 2.3 TB a month; a one-time wave of 50 new M3 copies adds about 3.5 TB of
  egress once.
- **Preparation and calls download text only** (a selection of tens of MB at most, `prep_max_mb`, and the graph slice),
  so they add little egress. A recording downloads only when a lead or the owner watches it or on Export (a year of video
  for a heavy user is about 270 GB without the 90-day rule; with it at most about 70 GB).
- The migration uploads (ingress; that it is free is not verified, same price page) and creates no egress.

### 9.3 Compute

- 5 users: the current CX23 (2 vCPU, 4 GB) is probably enough for signing URLs and wrapping keys; **the server now also
  builds the full-text index (decrypt, tokenize), runs graph queries and retrieval for every preparation and call**, which
  is new load. The load is not measured; the build task measures index time per MB and query time on staging.
- 50 users: plan the 8 GB step when the team plan has more than about 20 active seats, and measure the same things
  before the switch. Server-side embeddings and AI are not planned, so no GPU or large machine is needed.
- Monthly total before VAT: storage (9.1 formula, 9.2 volumes) plus egress (above) plus the server and its IPv4; per
  user, divide by the number of users. For 50 users with video for every call and 90-day retention: storage with
  `TB_c` about 0.13 and `TB_m` about 3.4, plus `max(0, E - E_inc) x P_egress` with `E` between about 0.1 and 2.3 TB
  (traffic cases above), plus `P_8gb + P_ipv4`. For 5 users: storage with the 5-user volumes plus `P_cx23 + P_ipv4`.
  The build task evaluates both with the prices it reads.

### 9.4 Quotas, retention and the staff console (decisions 11 and 16)

Today `storage_mb` is 500 for Solo, 2,000 per seat for Team and 5,000 per seat for Enterprise (ADR 10, D35, D41) and the
API answers `402` over quota. Those numbers were set for summaries and sheets only. New quotas, with two measures:
**text and files in MB** and **recordings in hours** (decision 16). Decision 16 lets the team set the starting numbers;
staff change them in the console without a release:

| Plan | Text and files (MB) | Recordings (hours stored) | Recording retention (days) | `history_months` |
|---|---|---|---|---|
| Solo | 2,000 | 80 | 90 | 12 (unchanged) |
| Team, per seat | 10,000 | 150 | 90 | unchanged |
| Enterprise, per seat | 25,000 | 300 | 90 | unchanged |

Reasoning: a typical user records about 20 hours a month, so 90 days is about 60 hours stored, and Solo gets 80 so that
a typical person who records every call is not blocked by the default; a heavy user records about 40 hours a month (about
120 hours stored), and Team gets 150. 80 hours of standard H.264 is about 46 GB (about 0.05 TB per Solo user, priced at
`P_tb` per TB once the total passes `T_inc`). Text is about 0.6 GB a year plus project files (`F`, after exclusions). Excluded files and M1 projects do not
count.

- **What counts.** Text and files: the current revision of every object of kind other than `recording` and
  `recording_meta` (replaced revisions, the graph, the index and backups do not count). Recordings: the summed duration
  (from `recording_meta`) of current recordings that have not expired.
- **Every quota is editable by staff in the admin console** (the B6a staff console): a Quotas page with the plan defaults
  (`plan_quotas`: plan, key, value) and a per-organization override (`org_quotas`), covering `text_mb`, `recording_hours`,
  `recording_retention_days` and `history_months`. A change takes effect at once, is an audit event (who, key, old,
  new) and never needs a release. An organization admin can lower the retention of their own organization or raise it up
  to the staff-set ceiling; `null` means keep.
- **At quota.** New uploads of that class are refused with `402`; the files stay `pending` on the Mac and are never wiped
  (4.3). The app warns at 80% and at 100% (in app and by email to the owner and, for an organization, the admin). Text
  and recordings have separate quotas: reaching one blocks only that class.
- **Retention** (decision 11): recordings 90 days by default, text kept, an organization can override. Expiry is by the
  server's sweep on `expires_at` (2.3). The 14-day notice and Export are in 4.5; migrated recordings start their clock at
  the migration date (6, item 7).

## 10. PRIVACY and TERMS changes (draft EN; UK text is written with the release, mirrored)

PRIVACY.md lines to replace or add, **in the switch release** (and the site pages with them). Quotes are verbatim from
`PRIVACY.md` and `TERMS.md` as of 25.11 (line numbers of 25.11, **not re-verified** on 04.12); the UK files get the same
changes. There is no per-project Sync wording for M2 and M3 any more (decision 3) and no "when sync is on" condition.

**Modes in PRIVACY, TERMS and the app text (addendum).** The replacement texts below describe a project in M2. They are
written as "for a project kept on the Pacenote server" and PRIVACY gets one short paragraph that names the three modes:
"You choose for each project where it is kept: on this Mac only (as before, nothing new goes to the server, your team
does not see it), on the Pacenote server, or on the server with a read-only copy in the project folder for other apps.
Files you exclude never leave your Mac. Pacenote never deletes or moves your own files in a project folder." Where a
line differs by mode:

- "Your Mac keeps nothing permanently" (`PRIVACY.md:9` below, `gate.intro`, `plans.local`, `tw.endInfo`): true for M2
  only; M3 keeps a read-only copy in the project folder; M1 keeps everything on the Mac as today.
- The Sync toggle, "Don't sync this call", `account.syncLater` and `sync.*` strings: removed for M2 and M3; for M1 they
  stay as today if open question 8 keeps the D30 summary sync, otherwise they go.
- `wiz.folder.sub` ("Nothing in it goes to the server"): stays true for M1; for M2 and M3 "the calls and every file in it,
  except the ones you exclude, go to the server, encrypted".
- "Offline" lines (`docs/en/live-tips.md:3706`, `:4041`): offline stays for M1 and is dropped for M2 and M3.
- `account.optional` ("without signing in nothing is uploaded"): stays true; an account is needed only for M2 and M3.
- The texts of 1A.6 are new keys and are added EN and UK together in the same release.

- `PRIVACY.md:7`, the first promise: "**Audio stays on your Mac.** Speech is recognised locally with Whisper; audio is
  not sent to any AI service." Replace with: "**Audio is never sent to an AI.** Speech is recognised locally with
  Whisper. If you record a call, the recording is uploaded to the Pacenote server, encrypted, and kept there for 90
  days unless your organization sets another period; without recording, no audio leaves your Mac."
- `PRIVACY.md:8`, "Call recording": "saves ... as a file in the project's `video/` folder on your Mac" and "It goes to
  Google Drive only when you upload it". Replace: the recording is written on your Mac while the call runs, uploaded to
  the Pacenote server (the default), and removed from your Mac when the server has confirmed it; Google Drive is optional,
  off by default, and only when you upload it yourself.
- `PRIVACY.md:9`: "**Transcripts, voice prints, settings and logs** stay in your project folders, the app's folder and
  the macOS Keychain." Replace with: "**Your calls and projects on the Pacenote server.** The app sends every call's
  transcript, notes, brief, Meeting Sheet (with its Verbatim block), the call's working files (including the text of the
  live tips, seen only by you, and the web pages researched for the call), the recording if you record, and every file of
  your project folders except the ones you exclude (they never leave your Mac). Files go as they are, including participants' names and email addresses that they contain. They
  are encrypted on your Mac before they leave it, with a key of their own protected by your content key; the storage
  (Hetzner Object Storage, EU) holds only encrypted files. The app also sends the evidence graph it extracted from your
  calls with your own AI account, and the server builds a search index of your transcripts, notes and files (the words,
  not the sentences, can be read by the server operator). A private call is stored too and only you can open it. **Your
  Mac keeps nothing permanently**: material is downloaded into a temporary folder for a preparation or a call and wiped
  after it; a recording or transcript stays on your Mac only until the server confirms it has it. Voice prints (also the
  voice data in a call's speaker list), settings, keys and the local usage log stay on your Mac."
- `PRIVACY.md:13`, "Google": "Copies of the documents stay in the project folder on your Mac" becomes: "Copies of the
  documents read for a preparation are stored with the call on the Pacenote server, encrypted, used only for your
  preparations."
- `PRIVACY.md:14`, "Pacenote account and server":
  - Remove "Audio, video, transcripts, voice prints and the text of live tips never go to the Pacenote server" and point
    to the new paragraph above; say that voice prints never go.
  - "Participants' names, whether they are from your company and how long each one spoke are not sent yet; this policy
    will say so before they are." Replace with: "Participants' names, whether they are from your company and how long each
    one spoke are sent inside the call's files, encrypted, visible only to the people who may open those files. Voice
    prints are not sent."
  - "Participants' email addresses are never sent." Replace with: "Participants' email addresses are sent only inside
    the call's files, as they are, encrypted, visible to the people who may open those files" (decision 17(a)).
  - "Sync to Pacenote server (Settings > Projects > the project's menu; off by default)" and "Signing in alone sends
    nothing from your calls: calls go to the server only for projects where you turned Sync on." Replace with: "For a
    project kept on the Pacenote server, its calls and project files go to the server, except the files you exclude;
    there is no switch to leave a single call out. A project kept on this Mac only sends nothing new. A call marked
    private is stored but only you can open it." (The sync toggle and `Don't sync this call` are removed for M2 and M3,
    decision 3; for M1 see the mode list above.)
  - "The server and its backups are in the EU (Hetzner, Finland)": replace with "in the EU (Hetzner, Finland, with backups
    in Germany)" (the backup bucket is in a second location, 2.2).
  - Deletion. Today: "deleting all your data: your content key is destroyed at once and the rest is removed within 30
    days, also from backups." Add: "The files of your calls are removed from the storage and its backups within 30 days,
    and cannot be read by anyone once the last backup expires; the search index and graph rows are removed at once."
    Where PRIVACY says deleting server data leaves the Mac copy, say instead: for a project kept on the server the server holds
    the only copy of Pacenote's data (an M3 copy is removed with it), so Pacenote shows what exists and offers Export first
    (4.5); your own files in your project folders are not touched.
  - Deleting one call. Today: "A call's page can leave that one call out, or delete that call from the server (it is
    removed at once and not sent again)." (UK `PRIVACY.uk.md:14`: "видалити його із сервера (він зникає одразу і більше
    не надсилається)".) "Leave that one call out" disappears. Replace with: "A call's page can delete that call (it
    disappears from your account at once; its files are removed from the storage and its backups within 30 days)". The UK
    line changes the same way.
  - Retention. Add: "Recordings are kept 90 days unless your organization sets another period; transcripts and notes
    are kept until you delete them. Before a recording expires you get a notice and a link to Export."
- `PRIVACY.md:11`, HubSpot: "a local snapshot next to the brief" becomes "a snapshot stored with the call, encrypted, on
  the Pacenote server".
- `PRIVACY.md:16`, "Organizations":
  - Add: "If your organization turns it on, your team lead (and C-level on Enterprise) can also open the transcripts and
    recordings of your calls that are not private. Each opening is recorded and you see it in Who viewed my calls. Admins
    and Pacenote staff never open them."
  - Add (decision 10): "In an organization project, the people preparing for a call can search the transcripts, notes
    and project files of every member of that project (not private calls, not recordings). When they prepare, the part
    they download may be sent to their own AI account. You see it in Who viewed my calls."
  - "the files themselves never go to the Pacenote server" (the project file index) becomes false (decision 6): say that
    project folder files go to the server, encrypted, visible to the members of the project for org projects.
  - "(not the calls, summaries, Meeting Sheets or transcripts)" for project members becomes: members see decisions,
    tasks and risks of non-private calls as before and now also search and open the transcripts, notes and project files
    of that project.
- `PRIVACY.md:14`, "(never the text of tips)" in the list of numbers sent: stays true for those numbers, but the text of
  live tips goes inside the call's working files, encrypted, seen only by you. Say so next to it.
- `PRIVACY.md:10`, "**Text leaves the Mac only to services you set up with your own keys or accounts:**": add "and to the
  Pacenote server, encrypted (below)".
- `PRIVACY.md:12`, Notion: "the read-only local copy of Notion if you turn it on (files in your work folder, never sent
  anywhere)" stays true unless the person keeps that copy in a project folder, then it is a project file (decision 6).
- `PRIVACY.md:20`, "**Otherwise nothing is sent to the author** (apart from the Pacenote account, the service emails and
  the product analytics above)": stays true; the account paragraph names the files.
- `PRIVACY.md:21`: "Summaries and Meeting Sheets can hold confidential or personal information about them and your
  clients" becomes "Summaries, Meeting Sheets, transcripts, recordings and project files can hold ...".
- **The Verbatim block (PB-102, decision 15).** The CHANGELOG line (`CHANGELOG.md:1043` on main `c31c8b6`, 04.12) says
  "The block stays on this Mac: call sync does not send it, and when the next call of the series (or project memory)". It
  is replaced by: "The block is uploaded with the call's Meeting Sheet, encrypted, visible only to you, like the rest of the
  sheet." (the rest of the line about the next call of the series is re-read by the build task). The docs line
  `docs/en/live-tips.md:2990` (04.12): "A Verbatim block is never saved into a preset, and call sync does not send it at
  all (not its text, pasted text, ..." keeps its first half (never saved into a preset) and loses the second; the UK
  doc and the CHANGELOG entry are changed with it. The code check that pins the Verbatim block (`main.swift:2716` on
  25.11) is updated with it. The CHANGELOG (Unreleased) line for SX3 itself is added in the build release, not in this
  spec task.
- **Researched pages (decision 18).** The docs line `docs/en/live-tips.md:2612-2613` ("nothing goes to Pacenote servers" and
  "their titles, addresses and quotes stay on this Mac (only the site name goes, so a token in a page link is never
  sent)") changes: the stored pages and the full `.sheet.md` go with the call's files, encrypted, owner only; the sheet
  copy that others may see still leaves them out. Links are uploaded inside the encrypted archive only, never into
  Postgres or logs.

TERMS.md (`TERMS.md:12`):

- Replace "keep your own copies, your calls stay on your Mac" with: "For projects kept on the Pacenote server, the server
  holds the original of your calls and project files (a copy in your project folder, if you chose one, follows it). It is
  in beta without an uptime promise: export your data regularly (Settings > Account > Export). Projects kept on your Mac
  only stay your own copies."
- "including confidential and personal information in summaries, Meeting Sheets and (with organizations) shared project
  cards, project state and file descriptions": add transcripts, recordings, project files and the call's files.
- Add to the organization part: the organization decides whether leads open transcripts and recordings and what
  retention applies to recordings, and is responsible for telling its people; project members can search each other's
  material in an org project.
- "if the service ends, you get at least 30 days to export": stays, now including files (the export is a zip with the
  folder layout).

Docs and README lines to update in the same release (EN and UK together; line numbers of 25.11 except where marked 04.12;
**not re-verified**, the build task re-runs the grep first). The Change column describes a project kept on the server
(M2, and M3 plus its read-only copy); for a project in M1 the "Today" text stays true and the new text says so by mode,
as in the modes paragraph above:

| EN | UK | Today | Change |
|---|---|---|---|
| `README.md:7-8` | `README.uk.md:7-8` | "Audio is transcribed on the Mac and never leaves it" | audio is transcribed on the Mac and never sent to an AI; a recording you turn on is kept on the Pacenote server, encrypted |
| `README.md:44` | `README.uk.md:44` | "saved on your Mac for watching a call again" and "Upload to your own Google Drive by a click or after every call, to share it." | kept with the call on the Pacenote server, encrypted, 90 days by default, and opened from there; Drive stays optional (off by default) for sharing |
| `README.md:111` | `README.uk.md:112` | "your audio stays on your Mac (a call recording, if you turn it on, too, unless you upload it to your own Google Drive)" | audio is never sent to an AI; a recording goes to the Pacenote server encrypted, and to Drive if you upload it |
| `docs/en/live-tips.md:2879` | `docs/uk/live-tips.md:2896` | "Audio and transcripts stay on your Mac." | for a project kept on the server, transcripts and recordings go to the Pacenote server encrypted; in M2 the Mac keeps nothing permanently, in M3 it keeps a read-only copy, in M1 everything stays on the Mac as today; voice prints stay on the Mac |
| `docs/en/live-tips.md:2300` | `docs/uk/live-tips.md:2322` | "The recording stays on the Mac" | the recording is on the Mac until the server confirms it, then only on the server |
| `docs/en/live-tips.md:2612-2613` | `docs/uk/live-tips.md:2631-2632` | see "Researched pages" above | as above (decision 18) |
| `docs/en/live-tips.md:2990` (04.12) | `docs/uk/live-tips.md` (same section) | "call sync does not send it at all (not its text, pasted text, ..." | the Verbatim block is uploaded with the sheet (decision 15) |
| `docs/en/live-tips.md:3706` (04.12) | `docs/uk/live-tips.md` (same section) | "With a saved session Pacenote works offline as before; a first launch without a network says so" | offline mode is dropped for M2 and M3 (decision 7): preparation needs the server; a call still records and the files wait on the Mac; M1 keeps today's offline behavior |
| `docs/en/live-tips.md:4041` (04.12) | `docs/uk/live-tips.md` (same section) | "Offline nothing is taken away. Without a connection the last plan info stays ..." | re-read by the build task against the new offline behavior (4.3) |
| `docs/en/live-tips.md:2909` | `docs/uk/live-tips.md:2925` | "Participants' names are not sent yet, their emails never." | as the PRIVACY lines above (decision 17) |
| `docs/team/README.md:5-7` | `docs/team/README.uk.md:5-7` | "in Stage 1 transcripts stay with the person (on the Mac and, if they choose, in their Google Drive)" | transcripts go to the server, encrypted |
| `docs/team/README.md:14` | `docs/team/README.uk.md:15` | "Recording, speech recognition, live tips and voice prints stay on each person's Mac." | speech recognition, live tips during the call and voice prints stay on the Mac; recordings and the tips text after the call go to the server, encrypted |
| `docs/team/README.md:67-68` (04.12) | `docs/team/README.uk.md` (same section) | "Each Mac runs Google Drive for desktop with the team folders available offline" | Drive is no longer the team's store of calls; project files and transcripts are on the server |
| `docs/team/README.md:77-79` | `docs/team/README.uk.md:79-81` | "Transcripts stay in the project's `live/` folder in Drive" | transcripts are on the Pacenote server; the Drive copy is optional |
| `docs/team/README.md:130` | `docs/team/README.uk.md:133` | "The Mac stays the source of truth for its own calls; the server holds a copy." | for a project in M2 or M3 the server is the single source of truth (the Mac holds a temporary workspace, plus the read-only copy in M3); for a project in M1 the Mac stays the source of truth and nothing new goes to the server (section 12) |
| `docs/team/README.md:17` | `docs/team/README.uk.md:18` | "Audio never leaves the Mac. That is the privacy promise" | audio never goes to an AI; recordings go to the team's server encrypted, by policy (decision 4) |
| `docs/team/README.md:121-125` | `docs/team/README.uk.md:124-128` | table "What goes to the server, and what never does": audio **never**, video and transcript only the link, live tips never | audio and video: the recording, encrypted; transcript: yes, encrypted; live tips: the text in the owner-only `.work` archive; voice prints: still never |
| `docs/en/live-tips.md` sync section | `docs/uk/live-tips.md` | the list of what call sync sends, the project Sync toggle, "Don't sync this call" | rewrite for the three modes: sync always on in M2 and M3 (decision 3), sync exclusions (1A.5), the files of section 2.1; M1 as the modes paragraph above |

`docs/en/live-tips.md:1165` ("the voice library stays on the Mac") stays true.

**App text (EN and UK together).** The app makes the same promises in its own text strings, which users see at sign-in,
in Settings and on the call page. They all change **in the switch release**, in `app/Resources/i18n/en.json` and
`uk.json` (same keys), the tips window `app/Resources/tips/tips.js` (EN and UK tables) and the macOS permission text
`app/Resources/InfoPlist/{en,uk}.lproj/InfoPlist.strings`. Keys and fragments are verbatim as of 25.11 (EN, then UK);
the new wording follows PRIVACY above and is written EN and UK together. As in the docs table, the Change column is
the text for a project kept on the server; where a string can refer to a project in M1, it says so by mode.

| Key | Today (EN / UK fragment) | Change |
|---|---|---|
| `gate.intro` (sign-in screen) | "Audio and transcripts stay on this Mac" / "Аудіо й транскрипти лишаються на цьому Маці" | audio is never sent to an AI; for projects kept on the server, transcripts, the call's files, project files and recordings are kept there, encrypted; you choose per project: on this Mac only (M1, as today), on the server (M2, the Mac keeps nothing of Pacenote's data permanently) or on the server with a read-only copy in the project folder (M3) |
| `account.what.never` (Settings > Account) | "Never: audio, video, transcripts, voice prints or the text of live tips." / "Ніколи: аудіо, відео, транскрипти, голосові відбитки і тексти живих підказок." | never: voice prints (also inside the speaker list), settings, keys, the local usage log |
| `account.what.goes` | "links to your recording and transcript in Google Drive" and "Participants' names do not go yet; their email addresses never do." / "Імена учасників поки не надсилаються, їхні адреси не надсилаються ніколи." | add the files of 2.1 (transcript, notes, brief, sheet file, the call's working files with the tips text, the recording), encrypted; names and emails as `PRIVACY.md:14` (decision 17); researched pages (decision 18) and the Verbatim block (decision 15) |
| `settings.about.dataBody` | "Audio stays on this Mac. Transcripts, voice prints, settings and logs stay in your folders and the Keychain." / "Аудіо лишається на цьому Mac. Транскрипти, голосові відбитки, налаштування і логи лишаються у ваших папках і Keychain." | as `PRIVACY.md:7` and `:9` above |
| `wiz.folder.sub` (new project) | "Nothing in it goes to the server." / "Нічого з неї не йде на сервер." | by mode (modes paragraph above): true for M1; for M2 and M3 the calls and every file in it except excluded ones go to the server, encrypted, and Pacenote never moves or deletes the person's files (decision 6, 1A.5) |
| `page.has.note` (call page) | "The transcript and the audio stay on this Mac." / "Транскрипт і аудіо лишаються на цьому Маці." | say where this call is: on the Pacenote server, and on this Mac only while its files wait for the server (4.2); a private call says "only you can open it" |
| `onb.calls.rec.sound.sub` | "Stays on this Mac." / "Лишається на цьому Маку." | kept with the call, on the server, encrypted; on this Mac until the server confirms it |
| `page.rec.driveManual` | "Stays on this Mac; upload from the call page" / "Лишається на цьому Маці; завантаження зі сторінки дзвінка" | this line is the Drive status: "Not in Drive; upload from the call page" |
| `rec.set.drive.sub` | "The recording stays on this Mac." / "Запис лишається на цьому Mac." | the Drive copy is for sharing; the recording is kept with the call on the server; it leaves this Mac when the server has confirmed it (4.2) |
| `tracker.localBanner`, `tracker.kept` | "Everything here is kept in Pacenote on this Mac." and "Kept on this Mac" / "Усе тут зберігається в Pacenote на цьому Маку." and "Зберігається на цьому Маку" | the project register goes to the server as a file, owner only (2.1, 3.2): "kept in Pacenote on the Pacenote server, encrypted, owner only" |
| `tr.privacy`, `tr.nothingSent` (Transcribe window), and the rule text `rules/transcribe.yaml:15` | "Nothing leaves it until you click Add to Notion." and "Nothing is sent without a click." / "Нічого не виходить назовні, поки ви не натиснете Додати в Notion." and "Без кліку нічого не надсилається." | with a project chosen the transcript joins that project's `live/` folder as a call (`TranscribeWindow.swift:377`), so it also goes to the server, encrypted, without another click; say so |
| the rule text `rules/google.yaml:42` | "kept on this Mac" (the Google copy) | as `PRIVACY.md:13`: stored with the call on the server, encrypted, owner only, and not kept on this Mac after the call (3.2, 4.2) |
| `sync.call.delete.m` | "Its notes, decisions, tasks, Meeting Sheet and Drive links are removed from the server" and "The files on this Mac and in Google Drive stay." / "Файли на цьому Маці і в Google Drive лишаються." | for M2 and M3 the "Files on this Mac stay" half is false: the server holds the only copy of Pacenote's data (an M3 copy is removed with it), so the dialog offers Export first (4.5); the person's own files are not touched; the call's files are removed from the storage and its backups within 30 days (as `PRIVACY.md:14`); "leave this call out" is gone (decision 3) |
| `account.export.sub` | "export.json with every call and part, and a readable Markdown file per call" / "export.json з кожним дзвінком і його частинами" | add the call's files in the folder layout (TERMS above) |
| Audio promises: `onb.welcome.audio`, `home.welcome.body`, `how.12`, `setup.step.recorder.why`, `set.audioAndVoicePrints`, `page.transcript.local`, `tips.js` `onDevice` (EN line 101, UK line 192), `NSMicrophoneUsageDescription` (both `InfoPlist.strings`) | EN: "Audio stays on this Mac.", "The sound stays on this Mac", "Audio never leaves the Mac", "audio never leaves the Mac", "Audio and voice prints never leave the Mac", "Audio stayed on this Mac.", 'Audio stays on this Mac', "Audio never leaves it." / UK: "Аудіо лишається на цьому Маку.", "Звук лишається на цьому Маці", "Аудіо ніколи не залишає Mac", "аудіо ніколи не залишає Mac", "Аудіо й голосові відбитки ніколи не залишають Mac", "Аудіо лишилось на цьому Маку.", 'Аудіо лишається на цьому Mac', "Аудіо його не залишає." | false for a recorded call. New core: "Speech is recognised on this Mac; audio is never sent to an AI", plus, where the text has room, "a recording you turn on is kept on the Pacenote server, encrypted". Voice prints keep "never leave the Mac". The tips window footer `onDevice` becomes "Transcribed on this Mac" / "Розпізнається на цьому Mac" |
| `team.mark.rec`, `team.drive.rec`, `team.drive.transcript` (lead's team list) | "Has a recording in Drive", "Open the recording in Drive", "Open the transcript in Drive" / "Є запис у Drive", "Відкрити запис у Drive", "Відкрити транскрипт у Drive" | with `share_recordings` or `share_transcripts` on (decision 4), new labels that open from the server; the Drive labels stay for calls that only have a Drive link |
| `rec.saved.notify`, `rec.set.folder.sub` | "Upload it to Google Drive from the call page." and "To keep recordings on a shared drive or show them to your lead, move or share this folder in Google Drive." / "Вивантажити в Google Drive можна зі сторінки дзвінка." and "Щоб записи лежали на спільному диску або їх бачив керівник" | Drive is optional and off by default (section 6): the lead sees recordings through the server by policy; the Drive upload stays as an option |
| `rec.set.where`, `call.record.help`, `su.opt.record.sub`, `tips.js` recording `hint` (EN line 21, UK line 114) | "Saved on this Mac in <project>/video/", "Saved on this Mac in the project's video folder.", "Saved on this Mac.", 'Saved on this Mac in the project' / "Зберігається на цьому Mac у <проєкт>/video/", "Зберігається на цьому Mac у папці video проєкту.", "Зберігається на цьому Маку.", 'Зберігається на цьому Mac у папці video проєкту' | recordings are written in the app's temporary workspace, uploaded and removed from this Mac when the server confirms (4.2); "Never sent to an AI" stays |
| `account.delete.sub`, `account.delete.m1`, `account.notice.deleted` | "Calls on this Mac and files in your Google Drive stay.", "Calls on this Mac and files in Google Drive are not touched." and "Calls on this Mac and files in Google Drive stay." / "Дзвінки на цьому Маці і файли у вашому Google Drive лишаються.", "Дзвінки на цьому Маці і файли в Google Drive не зачіпаються." and "Дзвінки на цьому Маці і файли в Google Drive лишаються." | the server holds the only copy: show what exists and offer Export first (4.5) |
| `plans.local`, `proj.remove.keepSub`, `set.removesAProjectOr` | "Everything on your Mac: tips, Meeting Sheet, recording and the rest.", "The folder {path} stays on your Mac with its calls and notes.", "The folders stay on your Mac" / "Усе на вашому Маці: підказки, Meeting Sheet, запис та інше.", "Папка {path} лишається на вашому Маці з дзвінками і нотатками.", "Папки лишаються на Mac" | by mode: in M2 say that nothing of Pacenote's data is kept on this Mac permanently (calls, recordings and files live on the server and open from there, 4.1; the Mac keeps the voice store); in M3 a read-only copy stays in the project folder; in M1 the text stays as today; the person's own folder files stay in every mode |
| `account.syncLater` | "Off by default" / "За замовчуванням вимкнено" | as the modes paragraph above: removed for M2 and M3 (no Sync setting, decision 3); kept for M1 only if open question 8 keeps the D30 summary sync, otherwise removed with its Settings row |

**Changed by this revision (were "stay true" on 25.11, now false or to re-read):** `tw.endInfo` ("the transcript and tips
stay in the project folder": by mode, see the modes paragraph above); `account.optional` ("without signing in nothing is
uploaded": still true, reworded to say an account is needed for projects kept on the server); `sync.page.deleted`, `sync.page.removed`,
`sync.line.deleted`, `sync.line.removed` ("not sent again": there is no "leave this call out" any more, decision 3, so
these strings are removed or reworded as plain delete); `mem.consent.local`, `set.builtInBgeM3`, `ai.group.sub.mac` and
`proj.leaves` (written for a local-only project memory; the graph is now stored on the server and colleagues' text can
reach the AI account of a member, 5.5 and 3.2, so each is re-read; `mem.consent.local` is pinned by
`EvidenceChecks.swift:347`, updated with it); `team.private.page` (a private call stays private: still true, and now
also says it is stored but only the owner opens it).

**25.11 stay-true list (not re-verified on 04.12, triage again in the build task).** Verdicts of 25.11 against the old
target; each key is read again against this spec and moves to the changed list if it is now false:
`setup.step.voices.why`, `lai.voicesOn`, `set.removesThisPersonS` (voice prints stay on the Mac, decision 9);
`usage.toggle.sub` (the local usage log is not uploaded); `htask.footer`, `int.hubspot.sync.autoFooter`,
`crm.deal.evidence`, `crm.unverified` (HubSpot, not the Pacenote server); `ntset.autoAdd.i`, `ntset.autoAddRow.tasks.i`,
`nlc.body` (Notion and the local Notion copy, `PRIVACY.md:12`); `account.notice.out`, `account.notice.outEverywhere`,
`account.everywhere.m` (signing out deletes nothing, on the Mac or the server); `wiz.card.sub`, `wiz.card.shared`,
`proj.sample.sub` (the project card and the sample project are not call files); `orgsetup.projects.sub` (calls move
with their files, D36); `onboarding.permissions.body`, `feat.transcribe.what`, `module.transcribe.what`,
`home.transcriptSaved`, `settings.pane.recording` (recognition and recording happen on the Mac); `module.drive.what`,
`rec.drive.done`, `rec.set.transcript`, `rec.page.transcriptInDrive` (the optional Drive copy); `gen.group.sub.data`
(heading); `after.draftTo`, `orgsetup.invite.failed`, `call.whatMatters.info`, `ai.chain.footer` (not about where call
files live); `rules/whatsnew.yaml:154` and `:155` (a past release note); `onb.claude.without` (text goes to an AI);
`how.10`, `how.32` (nothing is sent during the call or to the client; uploads run after the call: **to re-read**,
because the uncovered-question fetch of 5.3 is a request during the call); `tracker.foot.local`, `dec.footnote`,
`page.trackerNote`, `mem.useAI.off`; keys and tokens in the Keychain (`settings.pane.keys`, `keys.claude.hint`,
`int.hubspot.keyFooter`, `int.keysNote`, `ntauth.hint`, `google.intro`, `onb.tools.foot`, `rules/crm.yaml:3`,
`rules/google.yaml:2`); nothing is mailed or posted for the person (`after.neverSends`, `onb.calls.consent.on`,
`feat.followup.what`, `crm.row.email`, `sheet.ui.export.nothingSent`, `page.fu.reviewHelp`, `orgsetup.invite.sub`,
`tips.js` `draftTo` and `neverSends`); recording status lines (`menubar.status.audioFailing`, `tips.noAudio.title`,
`sys.notRecording` and their `tips.js` twins); unrelated wording (`pm.left`, `local.fallback.help`, `economy.what.jobs`,
`sheet.ui.s4.reserve`, `rec.set.folder.defaultAsk.sub`, `crm.log.unreadable`, `set.activeOfferedInStart`,
`again.workingHint`, `modules.tracker.sub`, `account.methods.disconnect.m`, `org.join.defaultSub` (personal space, D36),
`rules/voices.yaml:47`); rules and skill lines about Notion, HubSpot and the local model (`rules/ai.yaml:61`,
`rules/usage.yaml:13`, `rules/analytics.yaml:61`, `rules/notion-tasks.yaml:67`, `rules/hubspot-tasks.yaml:4`, `:52` and
`:96`, `rules/commitments.yaml:102`, `rules/whatsnew.yaml:7`, `skill/SKILL.md:104` and `:359`). `rules/generated/` follows
its sources and is not edited by hand.

Not user facing, updated with the code (no promise to users): `recorder/README.md:98` and `:175` ("Everything stays on
this Mac", about the recorder's network use), and the code comments `DriveRecordings.swift:4`, `Projects.swift:30` and
`CallSyncCore.swift:349` (PB-37, decision 18). The existing check that pins the Verbatim block (`main.swift:2716`) is
updated with decision 15; a check that pins a changed key is updated with it.

**Acceptance grep (before the switch release, closes the class).** Run over `PRIVACY*.md`, `TERMS*.md`, `README*.md`,
`docs/`, `app/Resources/i18n`, `app/Resources/tips`, `app/Resources/InfoPlist`, `rules/` and `skill/`:

```
grep -rniE "(stay(s|ed)?|kept|saved|lives?) (on|in) (this|your|the) Mac|stay(s)? in your|never (leave|leaves|go|goes|sent)|(leave|leaves) (this|the) Mac|not sent|not touched|nothing (in it )?(goes|leaves)|only the link|transcripts?.{0,80}server|\*\*never\*\*|offline|sync (is )?o(n|ff)|don.t sync|leave (this|that) call out"
grep -rniE "лиша(є|ю)ться (на|в|у) (цьому|вашому|ваших|папці|папках|Mac|Мак)|лиша(є|ю)ться\.|лишилось на|залиша(є|ють)|не покида|не надсила|не йде|не виходить|не зачіпа|лише посилання|\*\*ніколи\*\*|офлайн|без мережі|не синхроніз"
```

The step has two parts:

1. **Every key and line in the tables of this section is changed** in the switch release. This part carries the label
   rows the grep does not catch (the Drive labels, `account.export.sub`, `plans.local`, `account.syncLater`).
2. **Every grep hit is triaged**: changed in that release, or named in the stay-true list with its reason; a hit in
   neither fails the release. The pull request lists the hits and their status.

Exempt as whole files: `rules/whatsnew.yaml` (past release notes) and `rules/generated/` (follows its sources). UK files
follow their EN line (the same change). For the app text (i18n, tips window, InfoPlist) the tables above are the full
list as of 25.11 plus the changes of this revision. For PRIVACY, TERMS, the READMEs and `docs/team` the hits of 25.11 are
in the tables or stay true (`PRIVACY.md:18`, the local usage log). `docs/en` and `docs/uk` (32 and 51 hit lines on 25.11, counted with the narrower pattern of the first version, so the wider
pattern above will find more) are not fully triaged here: the docs table above is the baseline and the build pull request triages the rest.

Lawyer questions this adds to ADR 14.5: storing transcripts, recordings and project files makes Pacenote a processor of
call content for organizations (DPA needed before the first paying team, decision 13); project members searching each
other's transcripts and a member's AI account receiving colleagues' text (3.2); lead review of recordings plus the B17
scorecard points closer to EU AI Act employee evaluation rules. The owner's own projects, including work projects of his
employer, sync to his own closed server and are his decision (decision 14); the question is removed.

## 11. Recovery, and the way back to local (M1)

For a project in M2 the server copy is the only long-term copy of Pacenote's data (in M3 the copy on the Mac is a
read-only mirror, not a backup the app restores from). A release problem is handled by recovery, not by turning the
release back. A **person** who wants a project local again switches it to M1 (1A.3): every file is downloaded and
verified before anything is deleted from the server. Before a project's switch nothing was deleted and the project
still works locally (8.2, step 4).

- **Before the flip** of a project: stop the migration; nothing was removed; the project stays in local mode.
- **Bad release**: the server keeps the deploy rollback by tag (ADR 4.2); object writes are new revisions and never
  overwrite an object, and a replaced revision stays 30 days (2.3), so a release found bad within that time can go back
  to the previous revisions. A bad client release is stopped by the minimum client version (8.4).
- **Server loss**: Postgres from the off-server dump, buckets from `pn-prod-backup`, keys from the offline master key
  copies; the monthly restore test covers a sample of objects, not only Postgres (8.1).
- **A person wants their data**: Export (4.5), M3 for a standing copy, or M1 to take a project back (1A.3).
- Inside M2 and M3 there is no per-call sync switch (decision 3); the per-project switch is the mode (1A.2), and an
  organization can only forbid M1, not turn the server off. An incident switch exists on the server only to stop new
  uploads; the app then keeps files `pending` (4.3).

## 12. What this overrides and what stays valid

| Decision or document | Status after approval | Note |
|---|---|---|
| D27 (transcripts stay on the Mac; video only on Drive; server gets summaries, decisions, tasks, metadata, sheet) | **overridden for M2 and M3**, still valid for M1 | transcripts, recordings, project files and call files go to the server for projects in M2 and M3 |
| ADR 14.11 section 0.1 and section 2 table | **overridden** | replaced by section 2.1 here |
| ADR section 9 "the Mac stays the source of truth for its calls" | **overridden for M2 and M3**, still valid for M1 | the server is the source of truth; the Mac holds a temporary workspace (and in M3 a read-only copy) |
| ADR section 3 (Drive upload, `drive.file`, folder move) | amended | stays as an optional export, off by default; the server never gets Drive tokens |
| ADR section 11 (per-user DEK, crypto-delete) | still valid, extended | object keys wrapped by the DEK; derived rows deleted with the call (3.3) |
| ADR section 13 (no AI on the server) | **still valid** | the server stores and queries the graph and the index without calling any model (decisions 7b, 19) |
| D25 (leads review recordings and transcripts) | restored | through the server, by policy (decision 4) |
| D30 (sync off by default, per project, "Don't sync this call") | **overridden for M2 and M3**; for M1 open question 8 | sync is always on in M2 and M3 (decision 3); the per-project choice is now the storage mode (1A.2) |
| D34 (live tip fragments only in transit through the proxy) | still valid | the tips log is stored after the call, owner only |
| D36 (personal organization private; people take their calls when they leave) | still valid | the move job moves objects between prefixes (2.2) |
| D37 (teams, leads, C-level, admin sees no content) | still valid | new kinds follow the same visibility; private calls stored but owner only |
| D40 (org project sharing: decisions, tasks, risks; files in Drive, index on the server) | **amended** | all project files go to the server (decision 6); members search each other's material (decision 10) |
| D47 (B9 server search by decryption, team list not cached) | still valid, extended | transcripts are now searchable by project members; leads' search over transcripts is open question 2 |
| D49 (quotes up to 20 words for leads) | amended | stays the scorecard rule; the full transcript only by policy |
| D50 (account required, offline with a session works) | **amended for M2 and M3**, still valid for M1 | offline mode is dropped for M2 and M3 (decision 7); a call still records without the server (4.3) |
| ADR 10, D35, D41 (plan storage quotas, `history_months`) | amended | section 9.4, decision 16 |
| ADR 12.2 and PRIVACY ("Delete my server data" leaves the Mac and Drive copies) | amended | section 4.5: Export first; files removed within 30 days |
| D44 (auto-delete of inactive accounts after 365 days) | still valid, wider effect | now deletes files too; the emails say so |
| PB-102 (Verbatim block stays on the Mac) | **overridden** (decision 15) | the block is uploaded with the sheet; the CHANGELOG and docs lines change (section 10) |
| D57 (GraphRAG fully local, nothing new leaves the Mac) | **overridden for storage in M2 and M3, amended for their tip path**; still valid for M1 | the extracted graph is stored on the server; extraction and the AI route stay local; the tip path has no blocking network call but gets one bounded optional fetch (5.3) |
| PB-52 (G2 store), PB-53 (G3) | **need amendments** | the store interface, the ingest endpoint, the slice as a temporary file (5.6); not rewritten here |
| GraphRAG G4 (live lookup) | **unblocked, new spec** | on the downloaded slice with a bounded server fallback (5.6) |
| PB-29 (PWA) | **postponed until after SX3** | depends on the server API of this spec (1); sees only projects in M2 and M3 |
| Owner addendum 04.12 (three modes, exclusions) | **new** | section 1A; overrides the decisions where they differ |
| PRIVACY and TERMS | to change | section 10 |

## 13. Risks

| Risk | Mitigation |
|---|---|
| One server and one operator now hold every transcript, recording and project file of an M2 project, with no local copy (M3 keeps a read-only copy, M1 stays on the Mac) | the section 8.1 preconditions, restore tests that include objects, alerts (D53), Export |
| Master key loss now loses everything | two offline copies and a written procedure before the release (8.1) |
| A local original is deleted before the server really has it | `verified_at` before any local delete, resumable upload, pending never wiped, injected-mismatch tests (8.3, 8.5) |
| A lead or a colleague sees more than people expect | org policies (decision 4), never for private calls, a visible "Visible to your team lead" line on the call page, Who viewed my calls with `open` and `prep` (3.2) |
| Colleagues' text goes to another person's AI provider | stated in PRIVACY and TERMS (section 10); open question 3 |
| The full-text index and graph keys are readable at database level | 3.3: display text encrypted, only lexemes and keys readable, the operator is the only reader; open question 1 |
| Poisoned or wrong graph items from a client | the server checks quotes against the stored text and takes visibility from the call (5.5) |
| Extraction or tip quality drops with the graph on the server | G0 variants `sqlite`, `server`, `slice`, `retrieval`, the same gold hash, CQ by release, route and `store` (5.6) |
| Live fallback delays a tip | asynchronous with a time limit, never on the critical path (5.3) |
| The Mac loses a `pending` file before upload | the only copy: never wiped, banner after 24 hours, Export (4.3) |
| Storage cost grows with video | 90-day default retention, sound-only option, quotas in hours editable by staff (9.4) |
| Removing files from cloud-synced or shared folders deletes them for others | never deleted there (4.6) |
| Old app on a second Mac acts on local files | minimum client version (8.4) |
| Upload eats bandwidth | never during a call, resumable, paused on metered networks |
| Pacenote deletes or overwrites a person's own file | `origin` on every object; only `pacenote` files are ever removed or overwritten; byte-identical own-folder test across every switch (2.3, 8.3, 8.5) |
| An edit made in another app on the M3 copy is lost | the changed version is saved aside for 30 days with a notice before the restore (1A.4) |
| Sensitive files in a project folder (logs, bank files) reach the server and the team | default exclusions, per-project exclusions, the dry run lists what is excluded and what goes before the first upload (1A.5) |
| A lead or a colleague assumes team search is complete while some members keep the project in M1 | the M1 notes in the team list, search and call page (1A.6) |
| The switch back to M1 loses data | every file downloaded and verified before the server copy is deleted; refused while another Mac has `pending` files (1A.3) |

## 14. Owner decisions 04.12 and 09.12

### 14.1 Owner decisions 04.12

Bohdan answered the decision list of the first version on 04.12. Each answer below is applied in the sections named.
The addendum of the same day (14.1.1) narrows decisions 1, 3, 6, 7, 7b, 8 and 19 to projects in M2 and M3; the scope is
noted on each.

1. **Approved: the server is the single source of truth.** No multi-phase rollout and no period with two sources. One
   release switches over: a one-time migration uploads all existing local call and project material, verifies every
   object by checksum against the server, and only then the app works from the server; local originals are removed only
   after their checksum is confirmed. Testing happens during development, not as production phases. Section 8 is rewritten
   to keep only what protects against data loss (checksum before local delete, resumable upload). With the addendum the
   migration runs per project when it enters M2 or M3, and existing projects stay in M1 until the person chooses (8.0,
   8.2). (0, 8, 11)
2. **Storage is hierarchical.** Inside a bucket a tree organization / project / call; separate buckets only where
   retention or location differs (recordings, text, backup in a second location). Access is always enforced by the
   server; clients never hold bucket keys. (2.2)
3. **Sync is always on** (in M2 and M3). "Don't sync this call" is removed. Private calls are stored on the server too,
   visible only to their owner, never to a lead. (3.2, 12)
4. **(a)** Lead policies `share_transcripts` and `share_recordings`, default on for Team and Enterprise, never for
   private calls, every view logged. (3.2)
5. **(a)** Google Drive upload stays optional, off by default after the switch. (6, item 2)
6. **(c)** All project folder files of every project go to the server (in M2 and M3, minus sync exclusions; the local
   files stay). (2.1, 4.6, 6, 1A.5)
7. **Nothing is kept on the Mac permanently** (in M2, for Pacenote's own data; M3 keeps a read-only copy). Material is
   downloaded into a temporary app folder for preparation and for the call and wiped after the call; a call's recording
   and transcript stay on the Mac only until the server confirms (checksum) it has them. Offline mode is dropped (for M2
   and M3). (4, 7)
7b. **Preparation** (in M2 and M3): retrieval runs on the server with no AI (full-text and graph queries pick the relevant material); the
   Mac downloads only that selection and runs the AI step with the person's own AI account. During a call a question not
   covered by the prepared material makes the app query the server. (5.1 to 5.3)
8. **(a)** is **superseded by decision 19** (the graph lives on the server): the local snapshot is removed in M2; M3
   keeps a read-only graph file of the person's own items, and M1 keeps the local store as its graph. (2.1, 1A.4, 5.6)
9. **(a)** Voice prints stay on the Mac only. (2.4, 4.4)
10. **Team search.** A person preparing for a call in a project searches the transcripts and material of every member of
    that project (permission = project membership). Server full-text search, no AI; semantic search later. (3.2, 5.4)
11. **(b)** Recordings 90 days by default, text kept, an organization can override. (9.4, 4.5)
12. **(a)** Safety before the switch release: Postgres backups off the API server, a bucket copy in a second location,
    monthly restore tests, two offline copies of the master key. (8.1)
13. **(a)** DPA and lawyer review before the first paying team. (8.1, section 10)
14. **The owner's own projects**, including work projects of his employer, sync to his own server; it is his personal
    closed server and his decision. The open question is removed. (section 10, last paragraph)
15. **(b)** The Verbatim block is uploaded like the rest; the CHANGELOG and docs line is updated (section 10). (2.1, 2.4)
16. **(a)** Text counted in MB, recordings in hours; starting numbers set in 9.4 and every quota editable by staff in the
    admin console. (9.4)
17. **(a)** Files are uploaded as they are; PRIVACY is updated (section 10). (2.4)
18. **(a)** Researched web pages are uploaded as owner-only objects; the docs line is updated. (2.1, 3.2, section 10)
19. **GraphRAG** (in M2 and M3; M1 stays local, 5.6). Extraction runs on the Mac that recorded the call, with the person's own AI account (no server AI, no
    server AI cost); the extracted graph is uploaded and stored on the server; the server stores and queries the graph
    without AI; for a call the Mac downloads the project's graph slice into the temporary folder with the other material.
    How the G0 gold set and the CQ metrics keep working and what this changes for G4 is in 5.6. (5.5, 5.6)

Also decided: **PB-29 (PWA) is postponed until after SX3**; it is named as a dependency where this spec touches the phone
(1, 12).

#### 14.1.1 Owner addendum 04.12 (later the same day; overrides the list above where it differs)

- **A1. Three storage modes.** M1 Local only: the Mac is the source of truth as today (local graph, nothing new on the
  server; lead transcript view and project team search do not include this data, and the app says so). M2 Server only:
  decisions 1 to 19, nothing kept on the Mac beyond the temporary call folder and unconfirmed recordings. M3 Server as the
  source of truth plus a full local copy in a normal visible folder that other apps (for example Claude Cowork skills)
  can read; the copy is read-only for other apps, any local change is overwritten from the server, edits happen only
  through Pacenote. (1A.1, 1A.4)
- **A2. Mode choice** per project, with an account default and a one-click "same mode for all my projects". (1A.2, 8.0)
- **A3. Organizations can forbid M1** for their projects. (1A.2)
- **A4. Switching between modes** is described, including what happens to the data from M1 to M2 or M3 and back.
  (1A.3)
- **A5. Sync exclusions.** Inside a synced project the person can exclude folders and file patterns; sensible defaults
  (log folders and `*.log`, large archives, files above a size limit, as parameters) editable per project; excluded files
  are never uploaded, never searched on the server and never seen by the team. (1A.5)
- **A6. Pacenote never deletes or moves files in the person's own project folder that Pacenote did not create**, in any
  mode; in M2 "nothing on the Mac" applies to Pacenote's own data (calls, transcripts, sheets, briefs, notes, graph).
  (2.3 `origin`, 4.6, 8.2, 8.3)
- **A7. Exclusion UI and texts EN/UK.** (1A.6)

#### 14.1.2 Owner decisions 09.12 (answers to the open questions of 14.2)

Bohdan answered the eleven open questions of 14.2 on 09.12. Where the text above still says "open question N", read the
answer N below; the sections named are where it applies. Ten answers follow the recommendation; answer 7 does not.

1. **Readable index: yes.** The server reads the full-text index (words and positions); display text and the graph stay
   encrypted. (3.3)
2. **Reach of decision 10 and the lead's search.** (a) yes: colleagues in a project can reach the transcripts, notes and
   project files of non-private calls (not briefs, sheets, the `.work` archive, researched pages, register files,
   recordings); (b) yes: a lead searches transcripts within `share_transcripts`; (c) yes: the author sees "used in a
   colleague's preparation" (`prep` views); (d) **no**: the Verbatim block does not go into the Postgres sheet copy that
   leads see. (2.1, 3.2, 5.4)
3. **Organization policy `project_member_search`: yes**, default on for org projects; an organization can switch the
   project-member search off. (3.2, 5.4, section 10)
4. **Retention of migrated recordings: yes**, the 90 days start at the migration date. (6 item 7, 4.5, 9.4)
5. **Graph backfill: yes**, automatic in the background for calls of the last 90 days under the person's cost ceiling;
   older calls on request, with the estimated cost shown first. (5.5)
6. **Local delete waits for the backup copy too: yes.** A local original is removed only after its checksum is
   confirmed **and** `backup_verified_at` is set (at most one night). (8.3)
7. **No DPA or pilot agreement now.** The recommendation (sign a short DPA or pilot agreement before the pilot's real calls
   are uploaded) is **declined**: the pilot is not blocked by a document. Consequence: the sales pilot's calls go to the
   server without a written agreement, on the owner's own decision and responsibility. Decision 13 is unchanged: a DPA and
   lawyer review still come before the first paying team. (8.1, section 10)
8. **Today's summary sync in M1 stays as it is: yes.** D30 summary sync (per project, off by default, "Don't sync this
   call") is kept unchanged in M1, so a lead still sees summaries of a rep in M1; the M1 notes say transcripts and
   recordings are not shared. (1A.1, section 10, 12)
9. **M3 copy in an org project: (a)**, only the person's own material. (1A.4)
10. **First-start preselection: M3 for existing users, M2 for new accounts.** Nothing moves until the person confirms.
    (8.0, 1A.2)
11. **Mode of an org project: (a)**, each member chooses the mode for their own material; the organization can forbid M1.
    (1A.2)

### 14.2 Open questions for Bohdan (closed 09.12)

**Closed.** Every question below was answered on 09.12; the answers are in 14.1.2. The questions are kept as asked, for
the record.

Only points the decisions above do not settle. Each has a recommendation.

1. **Readable index (3.3).** Full-text search needs the server to read lexemes (words and positions, not sentences) of
   every call; display text of the graph stays encrypted. Accept? Recommendation: yes; it follows from decisions 10 and 19,
   and the operator is the only reader.
2. **Exact reach of decision 10 and the lead's search.** (a) "Material" of other members = transcripts, notes and project
   files of non-private calls (not briefs, sheets, the `.work` archive, researched pages, register files, recordings);
   (b) may a lead search transcripts within `share_transcripts` too; (c) the owner sees "used in a colleague's
   preparation" (`prep` views); (d) does the Postgres sheet copy that leads see include the Verbatim block (2.1; now it
   does not). Recommendation: yes to (a), (b), (c); no to (d).
3. **Colleagues' text reaches the preparing person's AI account** (3.2). Should an organization be able to switch the
   project-member search off? Recommendation: yes, an organization policy `project_member_search`, default on for org
   projects, so decision 10 holds by default and an organization can opt out.
4. **Retention clock for migrated recordings** (6, item 7). Recommendation: start it at the migration date, so old
   recordings are not deleted the moment they are uploaded; the notice and Export apply.
5. **Backfill extraction of old calls** (5.5). Recommendation: automatic in the background for the last 90 days under the
   person's cost ceiling, older calls on request, with the estimated cost shown first.
6. **Should a local delete also wait for the backup copy** (`backup_verified_at`, at most one night; 8.3)? Decision 1
   names only the checksum. Recommendation: yes, it costs at most a night and covers a bucket loss in that window.
7. **Is the sales pilot team a paying team?** Decision 13 requires the DPA before the first paying team. If the pilot is
   unpaid it could use the switch release first. Recommendation: still sign a short DPA or pilot agreement before their
   real calls are uploaded; it is client data of a real company.
8. **Today's summary sync in M1** (D30: per project, off by default, "Don't sync this call"; summaries, decisions,
   tasks and the sheet copy to the server). "M1 as today" keeps it; "nothing new on the server" does not forbid it.
   Recommendation: keep it unchanged in M1, so a lead still sees summaries of a rep who chose M1, and the M1 notes say
   that transcripts and recordings are not shared.
9. **What the M3 copy holds in an org project** (1A.4). Option (a): only the person's own material (the design here);
   (b): also colleagues' shared project files and non-private transcripts the person may open. Recommendation: (a);
   (b) would put colleagues' text into a folder every app on the Mac can read, beyond what decision 10 allows, and they
   would not know.
10. **Which mode the first-start screen preselects for existing users** (8.0). Nothing moves until the person confirms,
    so this is only the suggested answer. Options: M1 (nothing changes), M2 (decisions 1 to 19), M3 (server plus the
    folder they know). Recommendation: M3 for existing users (closest to today: the project folder and the paths other
    apps read stay, and the server becomes the source), M2 as the default for new accounts (1A.2).
11. **Whose choice is the mode of an org project** (1A.2). Option (a): each member for their own material (the reading
    here); (b): one mode for the whole project, set by the project owner or the organization admin. Recommendation: (a),
    with the organization's power to forbid M1 as the team-level control; (b) would let one person move a colleague's
    calls to or off the server.
