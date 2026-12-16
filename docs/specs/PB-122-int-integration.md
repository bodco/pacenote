# PB-122 (SX3): app integration block (PB-122-int-*)

Owner: tech lead session, 16.12.2026. Base: app main `50d1547c` (0.33.0). Server: Dev `pacenote-volya-api.bodco.pm`
v0.22.0, `sx3_enabled` on, buckets `pacenote-dev-content`, `-media`, `-backup` (nbg1). No server change is planned.

## 0. Why this block exists

On 14.12 every SX3 piece was merged, each proven by its own check. On 16.12 the GUI test
(`qa/sx3-server-source-of-truth-test-1612.md`) stopped at step 2: choosing a mode only wrote
`sx3.projectModeRequests`. The breakdown (`PB-122-sx3-breakdown.md`) had no row that connects the pieces into a user
path (lesson L66). This block is that row. It also covers the Notion follow-ups SX3 F1 (PB-279, worker), F2 (PB-280,
retrieve and prep download) and the app half of F4 (PB-282, real screens). F3 (server routes out of PROVISIONAL),
F5 (graph upload) and F6 (texts) stay separate cards.

Done = GUI test steps 1-7 pass on Pacenote Dev against the Dev server, on the project "SX3 test" only.

## 1. What was found (scouts, file:line on 50d1547c)

- No `spikes/m0/livetips_m0/sx3/worker.py`. `SX3Worker` (`LiveTipsCore/SX3Engine.swift:292`) has no caller outside
  CoreChecks. Every `sx3/*.py` module is a library with injected host ports; nothing implements the ports.
- `ProjectStoragePageView.choose()` (`LiveTips/ProjectStoragePageView.swift:190`) only writes a request.
  `StorageSwitchFlow` (`LiveTipsCore/StorageSwitchFlow.swift`) and `StorageMigrationView` have no live mount.
- `PyTool.project(of:)` (`LiveTips/PyTool.swift:102`) matches `project.root` only, so a call written into the workspace
  (`<support>/workspace/<pid>/live/...`, `WorkspaceService.swift:28-51`) has no project: no "kept on the server" line,
  "Don't sync this call" is offered in M2, the notes run finds no project config.
- Nothing uploads workspace files; `wipe_call` never wipes because nothing confirms. `CallEngine.workspaceWaiting` has
  no reader; the banner rule waits 24 hours (`WorkspaceService.swift:20`).
- `PrepRunner.liveServerPrep()` passes `fetch: nil` (`LiveTips/PrepRunner.swift:315`), so prep in M2/M3 ends in
  `no_download`.
- `M3CopyService` (`LiveTipsCore/M3CopyService.swift`) is never built.
- Server project id: objects need the id from `POST /v1/projects` (`CallSyncService.swift:844-862`, private), while
  `ServerPrep.serverProjectID` (`LiveTipsCore/ServerPrep.swift:39`) uses `orgProjectID`/`evidenceUid`. One resolver.
- Server v0.22.0 serves everything needed: `/v1/objects/init|parts|confirm|download|lookup`, `GET/DELETE
  /v1/objects/{id}`, `GET /v1/objects?project_id=&call_id=&kind=&current_only=&cursor=&limit=`,
  `GET/PUT /v1/projects/{id}/storage`, `PUT /v1/projects/{id}/storage/pending`, `GET/PUT /v1/me/storage`,
  `POST /v1/projects`, `POST /v1/retrieve`. Object state: `state_of` in `objects_api.py:239` (`verified_at`,
  `backup_verified_at`, `local_delete_ok`). `verified_at` is set by the read-back job (every 10 min), `backup_verified_at`
  by the bucket copy job (`bucketcopy.py`). Mode names on the wire are lowercase `m1|m2|m3`.

## 2. Decisions (tech lead)

D1. **One long-running worker** `python -u -m livetips_m0.sx3.worker` per app run, started lazily by a Swift holder
`SX3Service` when the flag is on and the person is signed in. Protocol v1 stays; new ops and events are additive
(section 3). One-shot `python -c` bridges that exist (WorkspaceService, RemoteOpen) stay as they are.

D2. **Host adapters in Python**, new `sx3/host.py`: the ports every module asks for (`server`, `status`, `uploader`,
`inventory`, `build_archives`, `hmac_file`, `unpack`, `is_cloud_synced`, `voice_store_has`, `set_mode`) built over
`SX3Api`. Field mapping from the contract to the engine shapes: `rel_path` -> `rel`, `bytes` -> `size`,
`state == "confirmed"` -> `confirmed`, `expires_at < now` -> `expired`, `owner_id == me` -> `mine`;
`wrapped_key` is synthesized as present when the server answers `confirmed` (the server confirms only with a wrapped key
stored; the contract never returns the key itself); `flagged_at` from `flagged`; `pending_elsewhere()` from
`GET /v1/projects/{id}/storage` `other_mac_pending` (true -> `["another Mac"]`, false -> `[]`); `org_forbids_m1()` from
`allowed_modes` lacking `m1`; `delete(ids)` = `DELETE /v1/objects/{id}` per id, 204 and 410 are success.

D3. **The graph stays on the Mac in every mode until F5 (PB-283).** `graph_counts_match` answers True with the note
`graph_local` and `restore_graph` is a no-op that answers True. Nothing deletes the local evidence store in this block.
F5 replaces both callbacks.

D4. **Mode ownership.** The worker never writes the registry. `set_mode(project, mode)` in the worker does
`PUT /v1/projects/{id}/storage {mode}`, then emits `mode{project, mode}` and blocks until the app answers
`mode_ack{project, mode, ok}` (60 s timeout = False). Swift writes `Project.storageMode` through
`SettingsWindow.model.registry` on the main actor, reads projects.json back, and acks with the value it read. The flow
calls `StorageSwitchFlow.finish(modeNow:)` with that value (the mode is never guessed from the engine status).

D5. **Server project id**: one resolver, `SX3Service.serverProjectID(for: Project) async throws -> String`, which calls
the existing registration (`CallSyncService` POST `/v1/projects`, made internal for this). `ServerPrep.serverProjectID`
stays as the synchronous best guess for the checks and falls back to the resolver's cached id.

D6. **Per-call upload in M2/M3** is the worker op `upload_pending{project, workspace}`: every `pending` entry of the
workspace manifest is stamped (`hmac_plain`), uploaded with `Transfer.upload`, then `Workspace.confirm(rel, hmac,
object_id)` once the server says `confirmed`. A `pending_verification` answer is polled with `check_verification` on the
next pass. After each pass the worker reports `PUT /v1/projects/{id}/storage/pending`. The app calls it after the call is
fully done (summary, sheet, notes, Notion), on app start, every 5 minutes while anything is pending, and when the
network comes back. `wipe_call` runs after a pass that confirmed everything of a call; it refuses partial calls already.

D7. **Banner rule**: the pending banner shows at once when the server is unreachable or anything waits more than 2
minutes after the call ended (not 24 hours). Settings > Storage shows "Waiting for the server: N" always (0 included).

D8. **Prep download** uses the worker op `fetch{items, dest, purpose:"prep", call}`, landing files as `downloaded` with
a fresh `prepared_at` and the upcoming call's key (so `neededCalls` keeps them).

D9. **M3 host**: one `M3CopyService` per M3 project, built by a new `M3Host` at app start (and after a switch), its ports
bound to the worker ops `mirror_check{project}` and `mirror_sweep{project}`.

D10. **Texts**: every new user text is added once, EN and UK, by PB-122-int-P (section 5), so no other pipeline edits
`en.json` or `uk.json`.

## 3. Worker protocol v1 (additive ops for this block)

One JSON object per line. Existing (unchanged): `hello{v,api,token,dedup_key}`, `token{token}`,
`start{project,dry_run}`, `pause{reason}`, `resume`, `stop`; events `ready{v}`, `progress{files_done,files_total,
bytes_done,bytes_total}`, `state{state,reason}`, `need_token`, `needs_fetch{ref}`, `error{code,message}`, `log{message}`.

Every new op carries `id` (a string chosen by the app); every event that answers an op carries the same `id`.
`project` is always the **server project id** (D5); ops that touch the folder also carry `root` (the project folder) and,
where needed, `slug`.

New ops (app -> worker):
| op | fields | what the worker does |
|---|---|---|
| `start` (extended) | `id, project, root, slug, target ("m2"\|"m3"), dry_run, exclusions` | `dry_run: true`: inventory + `dry_run()`, answers `dry_run`. `false`: `Migration.run()`, then `verify()`, `set_mode(target)`, for m3 `Switcher.adopt_copy()`; progress events; ends with `state done` or `failed` |
| `fetched` | `id, ref, path` | `Migration.fetched(ref, path)` (answer to `needs_fetch`) |
| `delete_plan` | `id, project, root` | `LocalDelete.plan()`, answers `delete_plan` |
| `delete_apply` | `id, project, root, plan_id` | `LocalDelete.apply(plan_id)`, answers `deleted` |
| `switch_plan` | `id, project, root, from, to` | `Switcher.plan(to)`, answers `switch_plan` |
| `switch` | `id, project, root, from, to, plan_id` | `to_copy` / `to_server` / `to_local`; progress events; `mode` event before any server delete; ends with `state` |
| `upload_pending` | `id, project, workspace` | D6; answers `pending` |
| `fetch` | `id, project, items:[{object_id, rel}], dest, purpose, call` | `Transfer.download` per item into `dest`, `add_downloaded`; answers `fetched_items` |
| `mirror_check` | `id, project, root` | `Mirror.check()`, answers `mirror` |
| `mirror_sweep` | `id, project, root` | `Mirror.sweep()`, answers `mirror` |
| `mode_ack` | `project, mode, ok` | unblocks `set_mode` (D4) |

New events (worker -> app):
| event | fields |
|---|---|
| `dry_run` | `id, files, bytes, recording_bytes, excluded:[{rule, files, bytes}], remove_files, remove_bytes, synced_folders:[path]` |
| `delete_plan` | `id, plan_id, files, bytes, blockers:[code]` |
| `deleted` | `id, files, bytes` |
| `switch_plan` | `id, plan_id, files, bytes, expired, changed, blockers:[code]` |
| `mode` | `project, mode` (`m1\|m2\|m3`) |
| `pending` | `id, project, files, calls, confirmed, oldest` (ISO or null) |
| `fetched_items` | `id, done:[rel], failed:[{rel, code}]` |
| `mirror` | `id, restored:[rel], overwritten:[{rel, aside}], own_new:[rel], own_removed:[rel]` |

Blocker and refusal codes are the engine's words (`switch.py`, `localdelete.py`, `migrate.py`); Swift maps them through
`StorageSwitchRefusal.engine(_:facts:)`. Unknown codes show `storage.switch.refused`.

State on disk, all under `LT_SUPPORT_DIR/sx3/<project>/`: `migration.json` (MigrationManifest), `parts/` (journal),
`tmp/`, `aside/`, `switch.json` (Switcher state), `mirror.json`; the overwritten folder is
`StorageLocalStores.overwritten(in: support)` (`<support>/sx3/overwritten/<project>/`).

## 4. Pipelines (no two touch the same file)

| key | repo | files it may touch | builds on | proof |
|---|---|---|---|---|
| PB-122-int-P | app | `LiveTipsCore/SX3Engine.swift`, new `LiveTips/SX3Service.swift`, `LiveTips/CallSyncService.swift` (make the registration internal only), `Resources/i18n/en.json`, `uk.json`, `CoreChecks/SX3Checks/T2.swift`, `CoreChecks/SX3Checks/IntP.swift` | this doc | CoreChecks (fake worker), swift |
| PB-122-int-E | app (Python) | new `sx3/host.py`, new `sx3/worker.py`, new `sx3/__main__.py` if needed, `sx3/api.py` (list, delete, project storage, pending, register), `spikes/m0/requirements.txt` (cryptography at runtime), new `tests/test_sx3_worker_int.py`, `tests/test_sx3_host_int.py`, `tests/fake_objects_server.py` (extend) | this doc | pytest: a full M1 -> M2 -> M3 -> M1 run and a per-call upload against the fake server |
| PB-122-int-S | app | `LiveTips/ProjectStoragePageView.swift`, new `LiveTips/StorageSwitchWindow.swift`, `LiveTips/StorageMigrationView.swift`, `LiveTips/StorageFirstRunView.swift`, `CoreChecks/SX3Checks/IntS.swift` | int-P | CoreChecks + appshots of the live window |
| PB-122-int-C | app | `LiveTips/PyTool.swift`, `LiveTips/CallEngine.swift`, `LiveTipsCore/WorkspaceService.swift`, `LiveTips/ServerSyncRow.swift`, `LiveTips/CallPage.swift`, `LiveTips/StorageSettingsPane.swift`, new `LiveTips/SX3PendingBanner.swift` and its one mount line in the Home view file, `CoreChecks/SX3Checks/IntC.swift` | int-P | CoreChecks |
| PB-122-int-M | app | `LiveTips/PrepRunner.swift`, `LiveTipsCore/ServerPrep.swift`, `LiveTipsCore/RemoteOpen.swift`, `LiveTipsCore/M3CopyService.swift`, new `LiveTips/M3Host.swift`, `LiveTips/MenuBar.swift` (one start line), `LiveTips/OwnFilesView.swift`, `CoreChecks/SX3Checks/IntM.swift` | int-P | CoreChecks |

int-P and int-E run in parallel; int-S, int-C, int-M run in parallel after int-P. Each Swift pipeline codes against the
protocol of section 3 and a fake worker; the real worker meets them at the merge. The CoreChecks runner already calls
the stubs `IntP/IntS/IntC/IntM` (tech lead base commit), so nobody edits `SX3Checks.swift`.

Rules for every pipeline: keep every line that existing SX3 checks grep (T2-T16; the scouts list them); no file IO on
the main thread (`MainThreadFileIOChecks`); no secret in arguments, environment or logs; no em dash; texts only through
keys added by int-P (a missing key goes into the pipeline's result as a request, not into the json files);
CHANGELOG is not touched in this block (F6 owns it).

## 5. New text keys (int-P adds them, EN and UK)

`storage.switch.window.title` "Where this project is kept"; `storage.switch.checking` "Checking the project...";
`storage.migrate.done` "Moved. {n} files are on the Pacenote server."; `storage.migrate.failed` "The move stopped:
{reason}. Nothing was removed from this Mac."; `storage.migrate.finishing` "Finishing on the server...";
`storage.toLocal.progress` "Downloaded {done} of {n} files"; `storage.toLocal.verifying` "Checking the downloaded
files..."; `storage.toLocal.deleting` "Removing the copies from the server..."; `storage.toLocal.done` "Back on this Mac.
Every call is in the project folder."; `storage.switch.confirm` "Switch"; `storage.toCopy.progress` "Copied {done} of
{n} files to this Mac"; `storage.pending.now` "Files waiting for the server: {n}"; `storage.pending.zero` "Waiting for
the server: 0"; `storage.delete.offer.title` "Remove Pacenote files from this Mac?"; `workspace.needsServer.offline`
"Preparation needs the Pacenote server, and it cannot be reached. Check the connection and try again.";
`storage.m3.restored.notice` "{file} was changed outside Pacenote. Pacenote restored it from the server and kept your
version for {days} days in Replaced versions."; `storage.overwritten.open` "Show in Finder".
UK texts are written by int-P with the same placeholders.

## 6. After the merge (tech lead)

1. Batch merge (`mergemany.py`, gate NO_VISUAL), integration fixes on one branch.
2. A command-line smoke of the real worker against Dev with the owner's Dev session (token read at run time, never
   printed): M1 -> M2 dry run and real move of a copy of `~/code/Tools/sx3-test`, then M2 -> M3 -> M1.
3. Dev build (bundle `io.github.bodco.pacenote.dev`), `features.sx3` on only for the test, GUI test steps 1-7 on
   "SX3 test" through a Claude session on the Mac. Report in `qa/`.
