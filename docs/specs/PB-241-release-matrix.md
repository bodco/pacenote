# PB-241: SX3 switch release test matrix and gate (app part)

Spec: `research/pacenote-server-sot-spec-2026-11-25.md` section 8.5 (and 8.1, 2.4, 4.6, 1A.3 to 1A.5, 5.6) and
`docs/specs/PB-26-phase0-backups.md` section 10. Task: Notion PB-241 (SX3 R1). The server half of the matrix is the
PB-241-SRV pipeline in the server repo.

One row per item of 8.5. Every row names the test that proves it (`path::name`), where it runs and its status. All tests
use synthetic data and never a real call. The default run uses fake servers: in process, or the contract fake served over
loopback HTTP (test only). Only the staging variants (`--staging`) reach a real server, the staging one.

## How to run

```
python tools/sx3_release_matrix.py              # every app row, then sx3.missing(); exit 0 only when all is green
python tools/sx3_release_matrix.py --staging    # also the staging variants
python tools/sx3_release_matrix.py --list       # rows and tests, nothing is run
python tools/sx3_release_matrix.py --markdown   # the table below (a test keeps this document equal to it)
```

- The tool runs all app tests in one pytest process (cwd `spikes/m0`). The engine imports `fcntl`, so on Windows run it in
  WSL (`wsltest.py` of the team tooling), like the engine tests.
- A test that is missing, fails or is skipped makes its row MISSING or FAIL and the exit code 1.
- `sx3.missing()` is the server's release check (server-T1). The tool calls it with `import pacenote_server.sx3`, or from
  `$PN_SERVER_SRC` (the `src` folder of a checkout of the server branch that holds it). When it cannot be called, or it
  lists a module, the matrix is not green.
- `--staging` also runs the staging variants in `spikes/m0/tests/test_sx3_staging_pb241.py` (`test_staging_*`): the real
  `SX3Api` over `UrllibTransport` and the real `Transfer`, against the server at an address, with faults injected on the
  client side (a lost request or answer at every step, one damaged storage PUT, an old recording, an over-quota account).
  It reads `PN_STAGING_URL` (address), `PN_STAGING_TOKEN` (credential), `PN_STAGING_PROJECT_ID` (a project of that
  account) and, for M12 only, `PN_STAGING_QUOTA_TOKEN` (an account over its quota) from the environment only. Values are
  never printed or stored; messages name the variables. A variant whose variables are absent is MISSING and is not started.
- The same variant bodies run on every default run against the contract fake served over real HTTP on loopback
  (`test_loopback_*`), so they are proved without staging. They have not been run against a real staging server yet.

## The matrix

| Row | Spec | Item of 8.5 | Kind | Test that proves it (path::name) | Where it runs | Status |
|---|---|---|---|---|---|---|
| M01 | 2.4, 8.5 | Archive and suffix tests | app | `spikes/m0/tests/test_sx3_archive.py::test_acceptance_unpacked_plaintext_has_no_vectors_and_is_byte_identical_twice`<br>`spikes/m0/tests/test_sx3_archive.py::test_pinned_bytes_are_the_same_on_every_machine`<br>`spikes/m0/tests/test_sx3_classify.py::test_every_sidecar_suffix_the_code_writes_has_a_class`<br>`spikes/m0/tests/test_sx3_classify.py::test_a_new_sidecar_suffix_without_a_class_fails` | local only | covered |
| M02 | 8.2, 8.3, 8.5 | Kill at every step of the upload, then resume | app | `spikes/m0/tests/test_sx3_migrate.py::test_kill_at_every_step_then_resume_completes`<br>`spikes/m0/tests/test_sx3_multipart_pb235.py::test_kill_at_every_step_then_resume_completes_with_an_identical_object`<br>`spikes/m0/tests/test_sx3_multipart_pb235.py::test_a_kill_in_every_run_still_converges`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_every_staging_variant_passes_over_real_http`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_single_put_kill_after_the_confirm_answer_still_converges` | fake server; staging | RED: product gap (single-PUT resume) Staging: `test_staging_m02_kill_at_every_request_then_resume` |
| M03 | 3.1, 8.3, 8.5 | Injected checksum mismatch | app | `spikes/m0/tests/test_sx3_localdelete.py::test_an_injected_checksum_mismatch_blocks_in_both_forms`<br>`spikes/m0/tests/test_sx3_transfer_pb235.py::test_confirm_mismatch_keeps_pending_then_retries_as_a_new_revision`<br>`spikes/m0/tests/test_sx3_transfer_pb235.py::test_third_mismatch_flags_the_file_keeps_it_and_tells_the_host`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_every_staging_variant_passes_over_real_http`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_the_mismatch_variant_really_reached_the_server_as_a_mismatch` | fake server; staging | covered Staging: `test_staging_m03_injected_checksum_mismatch` |
| M04 | 4.2, 8.3, 8.5 | The wipe never touches a pending file | app | `spikes/m0/tests/test_sx3_workspace.py::test_no_operation_sequence_removes_a_pending_file`<br>`spikes/m0/tests/test_sx3_workspace.py::test_app_start_wipe_keeps_files_of_needed_calls_and_pending`<br>`spikes/m0/tests/test_sx3_workspace.py::test_wipe_call_needs_every_file_confirmed` | local only | covered |
| M05 | 6 item 7, 8.5 | A migrated recording older than the retention | app | `spikes/m0/tests/test_sx3_release_matrix_pb241.py::test_a_migrated_recording_older_than_the_retention_is_sent_like_any_other`<br>`spikes/m0/tests/test_sx3_release_matrix_pb241.py::test_the_init_request_of_an_old_recording_carries_no_date`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_every_staging_variant_passes_over_real_http` | fake server; staging | new in PB-241 Server half: The retention clock of a migrated recording starts at the migration date (`retention_started_at`) and the 14-day notice follows: PB-241-SRV. Staging: `test_staging_m05_old_recording_is_sent_like_any_other` |
| M06 | 4.6, 8.3, 8.5 | A cloud-synced folder is never deleted from | app | `spikes/m0/tests/test_sx3_localdelete.py::test_a_file_in_a_cloud_synced_folder_is_never_deleted`<br>`spikes/m0/tests/test_sx3_localdelete.py::test_a_synced_or_unreadable_cloud_check_deletes_nothing`<br>`spikes/m0/tests/test_sx3_localdelete.py::test_a_project_folder_reached_through_a_link_into_a_cloud_folder_is_synced`<br>`spikes/m0/tests/test_sx3_switch.py::test_m3_to_m2_never_removes_in_a_cloud_synced_folder_but_still_flips`<br>`spikes/m0/tests/test_sx3_switch.py::test_m3_to_m2_unknown_cloud_answer_counts_as_synced` | fake server | covered; staging open Staging: no staging variant: sx3/localdelete.py with sx3/migrate.py, and sx3/switch.py takes the Migration `uploader` port and the Switcher `server` port (faked in tests/test_sx3_migrate.py FakeServer, tests/test_sx3_switch.py Store), and the engine has no adapter from that port to SX3Api (only sx3/export.py builds a Transfer), so staging would test host wiring that is not in this repo yet; the upload and download requests behind it are proved on staging by M02 and M03 |
| M07 | 2.3, 8.5 | Origin classifier on a fixture folder (own files stay on the Mac) | app | `spikes/m0/tests/test_sx3_classify.py::test_origin_fixture_known_layout_is_pacenote_everything_else_is_own`<br>`spikes/m0/tests/test_sx3_classify.py::test_a_file_the_person_put_into_live_sources_is_own`<br>`spikes/m0/tests/test_sx3_classify.py::test_files_of_the_person_in_the_three_pacenote_folders_are_own`<br>`spikes/m0/tests/test_sx3_localdelete.py::test_an_own_file_is_never_deleted_wherever_it_sits` | local only | covered |
| M08 | 1A.3, 8.5 | Own files byte-identical after each of the six switches | app | `spikes/m0/tests/test_sx3_switch.py::test_own_files_are_byte_identical_across_all_six_switches`<br>`spikes/m0/tests/test_sx3_switch.py::test_a_local_speakers_file_with_its_vectors_is_never_overwritten_by_any_switch` | fake server | covered; staging open Staging: no staging variant: sx3/switch.py (Switcher) takes a `server` port and download and unpack callables (faked in tests/test_sx3_switch.py Store), and the engine has no adapter from that port to SX3Api (only sx3/export.py builds a Transfer), so staging would test host wiring that is not in this repo yet; the upload and download requests behind it are proved on staging by M02 and M03 |
| M09 | 1A.4, 8.5 | M3 copy file changed, deleted, renamed by another process | app | `spikes/m0/tests/test_sx3_mirror.py::test_row_edited_copy_file_is_restored_and_the_edit_saved_aside`<br>`spikes/m0/tests/test_sx3_mirror.py::test_deleted_file_is_restored_read_only`<br>`spikes/m0/tests/test_sx3_mirror.py::test_renamed_file_comes_back_and_the_renamed_one_stays_as_own`<br>`spikes/m0/tests/test_sx3_mirror.py::test_kill_at_every_step_loses_no_edit_and_a_rerun_finishes` | fake server | covered; staging open Staging: no staging variant: sx3/mirror.py (Mirror) takes a `server` port (faked in tests/test_sx3_mirror.py Store), and the engine has no adapter from that port to SX3Api (only sx3/export.py builds a Transfer), so staging would test host wiring that is not in this repo yet; the upload and download requests behind it are proved on staging by M02 and M03 |
| M10 | 1A.5, 8.5 | Default and custom exclusion never reach the bucket, the index or a search | app | `spikes/m0/tests/test_sx3_release_matrix_pb241.py::test_the_default_and_a_custom_exclusion_never_reach_the_bucket`<br>`spikes/m0/tests/test_sx3_release_matrix_pb241.py::test_without_the_custom_pattern_the_same_file_does_go`<br>`spikes/m0/tests/test_sx3_release_matrix_pb241.py::test_an_exclusion_added_after_the_first_run_keeps_a_new_file_off_the_second`<br>`spikes/m0/tests/test_sx3_release_matrix_pb241.py::test_the_evidence_ingest_walk_lists_no_file_the_exclusions_hide`<br>`spikes/m0/tests/test_sx3_inventory.py::test_dry_run_counts_and_sizes_per_rule`<br>`spikes/m0/tests/test_sx3_exclusions.py::test_defaults_are_ordinary_editable_patterns` | fake server | RED: product gap (local index) Server half: The full-text index is built from verified objects, so an excluded path is absent from index and search when it is absent from the bucket: PB-241-SRV. |
| M11 | 1A.3, 8.5 | Every switch killed at every step (back to M1, M3 to M1, M2 to M3, M3 to M2) | app | `spikes/m0/tests/test_sx3_switch.py::test_kill_at_every_step_of_the_way_back_to_m1`<br>`spikes/m0/tests/test_sx3_switch.py::test_kill_at_every_step_of_m3_to_m1`<br>`spikes/m0/tests/test_sx3_switch.py::test_kill_at_every_step_of_m2_to_m3`<br>`spikes/m0/tests/test_sx3_switch.py::test_kill_at_every_step_of_m3_to_m2` | fake server | covered; staging open Staging: no staging variant: sx3/switch.py (Switcher) takes a `server` port and download and unpack callables (faked in tests/test_sx3_switch.py Store), and the engine has no adapter from that port to SX3Api (only sx3/export.py builds a Transfer), so staging would test host wiring that is not in this repo yet; the upload and download requests behind it are proved on staging by M02 and M03 |
| M12 | 4.3, 8.5 | Quota block | app | `spikes/m0/tests/test_sx3_transfer_pb235.py::test_quota_402_keeps_the_file_pending`<br>`spikes/m0/tests/test_sx3_multipart_pb235.py::test_quota_at_init_leaves_no_journal`<br>`spikes/m0/tests/test_sx3_migrate.py::test_an_account_wide_refusal_stops_the_run`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_every_staging_variant_passes_over_real_http`<br>`spikes/m0/tests/test_sx3_staging_pb241.py::test_loopback_the_quota_variant_fails_on_an_account_with_room` | fake server; staging | covered Server half: The 402 answer and the quota counters of the server: PB-241-SRV. Staging: `test_staging_m12_quota_block_keeps_the_file_pending` (also needs PN_STAGING_QUOTA_TOKEN) |
| M13 | 8.1, 8.5 | Restore drill (Postgres and a sample of objects, checksums compared) | server | PB-241-SRV pipeline | PB-241-SRV | server |
| M14 | 5.6, 8.5 | G0 variants (sqlite, server, slice, retrieval on one gold hash) | app | `spikes/m0/tests/test_g0_sx3_pb232.py::test_no_column_regresses_against_sqlite`<br>`spikes/m0/tests/test_g0_sx3_pb232.py::test_the_four_variants_share_one_gold_hash`<br>`spikes/m0/tests/test_g0_sx3_pb232.py::test_every_team_row_passes_on_server_slice_and_retrieval`<br>`spikes/m0/tests/test_g0_sx3_pb232.py::test_a_fake_server_is_never_release_ready` | fake server | covered; staging open Staging: no staging variant: graph-T11b, the G0 staging-only checks are not built (spikes/m0/bench/g0/g0_sx3.py, `release_ready` stays false on the fake) |
| M15 | 8.5 | Owner: PB-26 section 10 checklist signed off on production | owner | none (owner step) | owner | owner |
| M16 | 8.5 | Owner: dry run on a copy of the owner's folders (only with the owner's OK) | owner | none (owner step) | owner | owner |
| M17 | 8.5 | Owner: the owner's own first run is the release | owner | none (owner step) | owner | owner |
| F1 | PB-122-int-E | F1 PB-279: end-to-end, the worker runs M1, M2, M3, M1 and a per-call upload | followup | none yet (the follow-up registers it) | fake server | open: blocks the release |
| F2 | PB-122-int-M | F2 PB-280: end-to-end, prep in M2 and M3 downloads what the call needs | followup | none yet (the follow-up registers it) | fake server | open: blocks the release |
| F3 | PB-122-contract | F3 PB-281: end-to-end, every server route is out of PROVISIONAL and answers as the contract says | followup | none yet (the follow-up registers it) | server; staging | open: blocks the release |
| F4 | PB-122-int-S | F4 PB-282: end-to-end, choosing a mode on the real screens moves the project | followup | none yet (the follow-up registers it) | CoreChecks; GUI steps 1-7 | open: blocks the release |
| F5 | PB-122-graph | F5 PB-283: end-to-end, the graph is uploaded and the counts match | followup | none yet (the follow-up registers it) | fake server | open: blocks the release |

Row kinds: `app` is run by the tool; `server` is proved by PB-241-SRV and only listed here; `owner` is an owner step, listed
and never automated; `followup` is an end-to-end row of one Notion follow-up (below). Server and owner rows are not counted
as green by the tool.

## Follow-up rows F1 to F5 (PB-284)

The switch release ships only when the follow-ups of SX3 are done, so each has one end-to-end row. A follow-up row has no
test when it is added: it is `OPEN`. The follow-up registers its one end-to-end test in the same change that closes it
(`ROWS` in the tool, then this table); from then on the row is `PASS` only while that test passes, `FAIL` while it fails,
and `OPEN` again if the test goes missing. Any `OPEN` or `FAIL` row makes the exit code 1, so the switch release is blocked
while any of F1 to F5 is open, whatever the other rows say. Nobody marks a row by hand, and no row passes on its own.

| Row | Notion | Follow-up | What its end-to-end proof has to show | Where it is proved |
|---|---|---|---|---|
| F1 | PB-279 | The worker that connects the sx3 modules to the app | a full M1, M2, M3, M1 run and a per-call upload through the real worker against the fake server | pytest (`test_sx3_worker_int.py`, `test_sx3_host_int.py` are the candidates) |
| F2 | PB-280 | Retrieve and prep download in M2 and M3 | a preparation downloads what the call needs and clears it after | CoreChecks `IntM` plus a pytest on the download |
| F3 | PB-281 | Server routes out of PROVISIONAL | every SX3 route answers as the contract says on the server | server repo release check and `--staging` |
| F4 | PB-282 | Real screens for choosing and switching a mode | choosing a mode on the real screens moves the project, GUI steps 1-7 | CoreChecks `IntS` and the GUI test |
| F5 | PB-283 | Graph upload | the graph is uploaded and the graph counts match | pytest on the graph upload |

`features.sx3` is on by default from PB-285 (only an explicit `false` in the config turns it off; nothing in the app
writes it, and the Prod line has no separate default) and the CHANGELOG, README and user docs no longer call the modes "coming".
The staging proof of the server routes and the GUI steps stay open owner rows.

## Owner rows

- **M15 PB-26 section 10 on production.** The owner ticks the checklist of `docs/specs/PB-26-phase0-backups.md` section 10:
  dumps reach the second location with a fresh `offsite-ok`; tamper drill; second age recipient; two sealed offline copies
  of `PN_MASTER_KEY` and both identities with one read back; bucket copy `pn-prod-backup` with `backup_verified_at`; monthly
  restore test passed twice in a row (once with a real recording, once with the key from an offline copy); rebuild drill
  within the RTO; every alert fired once on purpose; no dump older than 30 days; PRIVACY text says backups are kept up to
  30 days. The builder does not tick it.
- **M16 Dry run on a copy of the owner's folders.** Only with the owner's OK, on a copy, with the inventory dry run
  (`livetips_m0.sx3.inventory.dry_run`, spec 8.2 step 1): counts and sizes, excluded files per rule, the files M2 would
  remove, cloud-synced folders left alone. Nothing is uploaded.
- **M17 First run.** The owner's own first run is the release. It is not rehearsed on real data by the team.

## What this matrix does not prove

- **Staging.** M02, M03, M05 and M12 have staging variants (their tests go through `SX3Api`). M01, M04, M07 and M10 are
  local only on the app side (M10: the exclusion is applied before the uploader is called, so no request carries an
  excluded file). M06, M08, M09 and M11 stay open under `--staging` with a concrete reason: `localdelete.py`, `switch.py`
  and `mirror.py` take an uploader or `server` port (faked in their tests), and the engine has no adapter from that port to
  `SX3Api` (only `sx3/export.py` builds a `Transfer`), so a staging run would test host wiring that is not in this repo;
  the upload and download requests behind them are the ones M02 and M03 prove on staging. For G0 (row M14) the missing
  piece is graph-T11b. The server proof on staging buckets is PB-241-SRV.
- **M02 is RED on purpose: a product gap, reported and not fixed here.** A single-PUT upload keeps no journal
  (`spikes/m0/livetips_m0/sx3/transfer.py:330-353`; only multipart writes one, `transfer.py:341-346`) and stores the object
  id only after a 202 confirm (`transfer.py:492-494`). When the process is killed after the server confirmed (200) but
  before the answer arrived, the manifest holds nothing to resume from (`check_verification` answers `nothing_awaited`,
  `transfer.py:535-537`), the next upload mints a new object id, `init` answers 409 `replaces_stale` (`transfer.py:338`),
  no caller in `livetips_m0` resolves that reason, and the file stays pending without converging by itself. Nothing is lost (the
  file stays on the Mac and pending), but spec 8.3 asks the resume to complete. The strict xfail
  `test_loopback_single_put_kill_after_the_confirm_answer_still_converges` shows it; the multipart path converges. The
  staging variant of M02 will fail the same way if staging answers small files with a single PUT.
- **M05 and M10 server halves.** The retention clock of a migrated recording and the index and search side of an exclusion
  are server behavior (PB-241-SRV). The app tests prove the client side only: the init request of an old recording is the
  same as for any other and carries no date (the key set is pinned); an excluded file is never offered to the uploader.
- **M10 is RED on purpose: a product gap, reported and not fixed here.** Spec 1A.5 says an excluded file is never indexed and
  never in retrieval or preparation. The evidence ingest walk (`spikes/m0/livetips_m0/evidence/ingest.py:259`, which calls
  `sheet/sources.py:895 folder_files`) takes no exclusion list and applies none, so a file under a person's own exclusion
  (and `logs/*.md`, a default one) is ingested into the local evidence index and can be used in retrieval and preparation
  on the Mac. It does not reach the server through the graph upload: `evidence/upload.py:266-269` sends no source that has
  no server object (it goes to `unmapped`), and an excluded file never gets one. The fix of the walk is a separate task
  under this feature. The test `test_the_evidence_ingest_walk_lists_no_file_the_exclusions_hide` is a
  strict xfail: the suite stays green, the matrix shows the row as FAIL (a skipped test is never a pass), and the marker must
  be removed when the walk takes the exclusions.
- **M05 wire check.** The pinned key set of the init request (`transfer.py:330`) is the proof that no date is sent. A new
  key must be added on purpose, together with that test and the server's retention rule.
