# Regression inventory (PB-203)

Every bug fixed in Pacenote 0.20.0 to 0.31.1 and the Unreleased section (releases dated 2026-11-17 to 2026-12-09, plus fix commits in git since 2026-09-01), with what catches it today or why nothing can. Built 2026-12-09 for the 0.32.0 release (S1 Q3). The gate rule is in [README.md](README.md); the manual first-run checklist is [smoke-first-run.md](smoke-first-run.md).

## How to read it

- **ID**: the PB number of the CHANGELOG entry; without one, `<version>-L<CHANGELOG line>` (a line of CHANGELOG.md at commit 2ce43cb0) or the short commit hash for fixes found only in git. A suffix a, b, c is a separate bug in one entry.
- **Verdict**: `guarded` (a test that fails on the old code exists; named in the Guard column, file and check), `not testable: <reason>`, `follow-up` (testable, too big for one round; the test needed is named).
- `guarded` means a reader opened the test and judged that it covers the bug; a script then checked that every `file::name` in the Guard column exists (the file is there and the name occurs in it). `guarded (partly)` means the Guard cell itself says a part of the bug is not covered or was not opened. Nobody ran these existing tests for this document (the Swift CoreChecks need the Mac); the only tests run here are the three new Python files (below).

## Summary

| | Count |
|---|---|
| CHANGELOG entries in range (all kinds) | 241 |
| Bug rows below | 112 |
| guarded | 74 |
| guarded (partly) | 8 |
| not testable | 22 |
| follow-up | 8 |

## Coverage and limits (read this)

- Sources: CHANGELOG.md lines 6-2446 (Unreleased down to 0.20.0, plus the 0.21.0 and 0.20.0 entries "shipped in 0.22.0") and `git log --since=2026-09-01 --grep=fix -i` (492 commits). The Notion backlog was not read in this step: bugs that only live there are not listed.
- Four readers went through the CHANGELOG slices and picked the bug entries, so the list is a judgement, not a regex hit; a feature entry that also fixed a bug got a row for the bug part. An automatic check afterwards listed the entries with no row; that list, judged by title, is at the end ("Read, judged not a bug"). Titles were judged, not every body: a bug hidden inside a feature entry can be missing (follow-up F0).
- Git-only fixes: a fifth reader looked at 128 of the 492 fix commits (those whose PB number is not in the CHANGELOG range) and opened few tests, so the Git-only rows have lower confidence and more `follow-up` verdicts. About 364 fix commits were not looked at one by one: most are review rounds of a PB that has a CHANGELOG row. Follow-up F0 below.
- Entries of 0.19.2 and older are out of the version range of this task (0.20.0 to 0.31.1) and are not in this document.

## CHANGELOG lines 6-478 (Unreleased, 0.31.x, 0.30.x, 0.29.0)

| ID | Version | Symptom | Cause | Guard now | Verdict |
|---|---|---|---|---|---|
| PB-200 | Unreleased | On a Mac older than the build Mac the app failed at launch and Get ready said "The audio helper is blocked by macOS". | swiftc builds had no -target, so each binary needed the build Mac's macOS. | tools/tests/test_swiftc_target_pb200.py::test_every_swiftc_names_a_target (also test_targets_are_the_supported_minimum, test_bundle_checks_minos_before_signing; static script checks, the real minos is only seen by running the build) | guarded |
| PB-194a | 0.31.1 | In the tips window, End call and the other confirm-strip buttons did nothing on the first press (only a second press ended the call). | The strip posted the message name "ask", the same name as the typed question, and the Swift switch ran the first duplicate case. | app/Sources/CoreChecks/TipsActionNameChecks.swift::tipsActionNamesPB194 (no duplicate case label in handleAction, strip posts "ask-answer") | guarded |
| PB-194b | 0.31.1 | The tips window forgot its settings (speakers panel, hints, deck options) every call and its usage events never reached the usage log. | tips.js posted "pref" and "usage" messages that handleAction had no case for, so they fell into the default branch. | app/Sources/CoreChecks/TipsActionNameChecks.swift::tipsActionNamesPB194 (every post() name of tips.js needs a case, "pref" and "usage" reach the handler) | guarded |
| PB-190 | 0.31.1 | A call started blind when only the tips engine modules (jsonschema) were missing, with no notice, and a speech model folder without weights counted as present. | The preflight had no tips-only state and the model check looked at the folder, not the weights. | app/Sources/CoreChecks/main.swift::hotfixF2F6 (PB-190 checks: tips alone gives transcriptOnly("tips_missing"), weightless folder is missing) and tools/tests/test_call_preflight_pb190.py::test_probe_fails_without_jsonschema | guarded |
| PB-6a | 0.31.0 | "Delete from server..." on a call that was syncing at that moment quietly did nothing, and for another account or an unnameable org it could act on the wrong space. | The server step had no busy result, no signed-in-account check and no org-id validation. | app/Sources/CoreChecks/CallDeleteServerPlaceChecks.swift::callDeleteServerPlacePB6 (busy sends nothing, otherAccount sends nothing, badOrg never deletes in the personal space) | guarded |
| PB-6b | 0.31.0 | After the toast's Undo deleted the HubSpot tasks added after a call, the call's HubSpot sync log did not say they were undone (they stayed listed as made by the call). | Undo removed the tasks in HubSpot but did not mark their sync log lines undone. | app/Sources/CoreChecks/CRMTaskFlowChecks.swift::crmTaskFlowChecks (PB-6 T8: a task the toast's Undo deleted is no longer listed, a queued Undo takes its task off later) | guarded |
| PB-196 | 0.31.0 | The app crashed when a project was removed in Settings > Projects after its folder had been deleted in Finder. | Project sections looked the project up by a stale index after removal, and the remove dialog assumed the folder exists. | app/Sources/CoreChecks/ProjectRemoveChecks.swift::projectRemoveMissingFolderPB196 (lookup by slug returns nil after removal, no trap, no write to the neighbour) | guarded |
| PB-197 | 0.31.0 | A past scheduled call without a recording waited on Home forever. | No rule dropped an unrecorded past call after its end. | app/Sources/CoreChecks/UpNextWindowChecks.swift::upNextWindowPB163 (PB-197 place(): gone after the 2 h grace window, recording stays in Recent calls) | guarded |
| PB-187 | 0.31.0 | A finished install started installing again after a restart when the work folder was chosen after the install. | The move to the new app folder was skipped when the work folder had no Tools folder yet, and parts left in the old folder were not moved. | tools/tests/test_setup_check_pb187.py::test_finished_install_checks_ok_after_relaunch (and app/Sources/CoreChecks/SetupRelaunchChecks.swift::setupRelaunchPB187 for the stranded-parts move) | guarded |
| PB-195 | 0.31.0 | Search calls found nothing from a call filed in a project folder, returned an empty card in a workspace and missed summary-only words. | The search read only transcript lines of one live/ folder, an old index filled every result slot, workspaces skipped their projects, and a finished call did not queue a reindex. | spikes/m0/tests/test_memory_scope_pb195.py::test_folder_scope_finds_a_word_that_only_the_summary_has (plus test_workspace_scope_finds_the_call_of_a_project_inside_it, test_an_index_older_than_the_call_does_not_hide_the_new_call, test_the_index_keeps_room_for_word_matches) and app/Sources/CoreChecks/IndexLocationChecks.swift::indexWatchPB195 | guarded |
| PB-183 | 0.30.0 | The upcoming-call page froze the app until Force Quit when a project had 230+ open commitments. | The list was sorted on every redraw with new date parsers inside each comparison. | app/Sources/CoreChecks/CommitmentSortPerfChecks.swift::commitmentSortPB183 (order equals the old sort, 1000 items sort within a ms budget, dates parse the same on eight threads) and commitmentSortGuardPB183 | guarded |
| PB-174a | 0.29.0 | A second Prepare of an unchanged call ran the AI again (78 s, paid) for one calendar event with nothing changed. | Every Prepare rebuilt the sheet; there was no comparison with the last build's input. | spikes/m0/tests/test_prep_reuse_pb174.py::test_two_requests_for_one_unchanged_event_build_once (and test_two_app_prepares_in_separate_processes_with_auto_picked_sources_build_once) | guarded |
| PB-174b | 0.29.0 | The second Prepare of one event turned a sales intro into a repeat call (the call's own sheet counted as an earlier call of the series). | SheetRunner's earlier-sheets filter did not exclude the call's own `.sheet.json`. | none (test_prep_reuse_pb174.py only checks the engine-side reuse, not this filter, which sits inline in app/Sources/LiveTips/SheetRunner.swift) | follow-up: move the earlier-sheet name filter (`name != own && name.contains("-<slug>.sheet")`) into LiveTipsCore as a pure function and add a CoreCheck that the own sheet is excluded |
| PB-174c | 0.29.0 | A question asked in the first seconds of a call got no tip, the first card came for the next question. | The two project searches ran one after the other (up to 35 s) and a line read more than 20 s after its speech started no automatic tip. | spikes/m0/tests/test_first_tip_pb174.py::test_first_question_gets_its_card_while_the_context_is_built (and test_bench_main_mode_reproduces_the_dropped_first_question) | guarded |
| PB-175 | 0.29.0 | A call from an event with no guests, or guests matching no HubSpot contact, logged nothing and said nothing. | The call log had no "no target" state or picker; with no contact it silently skipped. | app/Sources/CoreChecks/CRMPickerChecks.swift::crmPicker (no-guests and no-match reasons, unknown event is not "no guests", the call goes to the picked record only) | guarded |
| PB-173 | 0.29.0 | Transcribe a recording turned a Ukrainian recording into an English transcript when the interface was English. | The Language chips defaulted to the interface language and Whisper was told to use only that. | app/Sources/CoreChecks/TranscribeLanguagesChecks.swift::transcribeLanguagesPB173 (defaults come from Settings call languages, uk+en when unset, remembered per target) | guarded |
| PB-172 | 0.29.0 | After a recorder died during the speech model load, End call did nothing, the notes ran on an empty call and Home still showed a running call after relaunch. | A recorder that dies in the load never writes "stopped", so the status stayed loading_model. | app/Sources/CoreChecks/DeadCallChecks.swift::deadCallPB172 (isDead, closeIfDead, stopOrphan, no notes for 0 lines) | guarded |
| PB-126 | 0.29.0 | Settings > AI > After the call showed a Claude model picker that changed nothing (notes had run on Sonnet since PB-127). | The picker was bound to a stored model that no request used. | tools/tests/test_after_call_default_pb126.py::test_no_settings_view_shows_the_after_call_model_picker (and test_callnotes_is_not_wired_to_the_stored_after_call_model) | guarded |
| PB-169 | 0.29.0 | A colleague's question on a Ukrainian call with Ukrainian tips could come back as an English ANSWER card. | The answer requests did not name the tips language for every field, so an English source led the model to English. | spikes/m0/tests/test_answer_card_language_pb169.py::test_question_any_tip_on_a_ukrainian_call_is_ukrainian_whole (also test_every_request_names_the_tips_language_for_every_field) | guarded |
| PB-106 | 0.29.0 | On an English call with tips in Ukrainian, phrases for the client came in Ukrainian, and "Nothing found" was replaced by a quote of the question. | The tip prompt never named the phrase language, and the Help now and project-search paths asked for the tips language. | spikes/m0/tests/test_say_lang_pb106.py::test_replay_2411_shows_no_phrase_to_the_client_in_ukrainian (also test_search_with_nothing_found_says_so_in_the_tips_language) | guarded |
| PB-154 | 0.29.0 | Platform > Apps from the console tab failed quietly ("The console did not open", or the click did nothing). | The cancelled redirect to sign-in surfaced as a WebKit "Frame load interrupted" error and Platform was gated on cached staff data. | app/Sources/CoreChecks/main.swift::consolePlatformApps154 and ::consolePlatformAppsFlow154 (own cancel is not a failure, no cached-staff gate, /login?next=/platform/apps opens Apps after Google) | guarded |
| 0.29.0-L458 | 0.29.0 | Update notes were empty in the update window; every appcast since 0.16.0 had an empty description. | The CHANGELOG header pattern matched across lines, so the section found was always empty. | tools/tests/test_make_appcast.py::test_the_section_of_the_version_only | guarded |
| PB-24a | 0.29.0 | Text inside a preparation source (file, web page, transcript, notes) could close its own fence or start a fake source, so it could inject instructions into the model prompt (SEC-01). | Sources were put in the prompt without a closing-proof fence, and invitation fields and titles could span lines. | spikes/m0/tests/test_sec01_injection_pb24.py::test_fence_cannot_be_closed_or_forged_from_inside (also test_a_forged_marker_with_any_space_is_broken_up) and app/Sources/CoreChecks/main.swift::prepSecuritySEC01 | guarded |
| PB-24b | 0.29.0 | A release could ship with automatic updates silently off when the Sparkle public key was missing (SEC-02). | bundle.sh did not check PACENOTE_SPARKLE_PUBLIC_KEY before compiling. | tools/tests/test_sparkle_key_pb24.py::test_no_public_key_stops_the_build (also test_malformed_key_stops_the_build_even_with_off) | guarded |

## CHANGELOG lines 479-1100 (0.28.2, 0.28.1, first part of 0.28.0)

| ID | Version | Symptom | Cause | Guard now | Verdict |
|---|---|---|---|---|---|
| PB-165 | 0.28.2 | After the app folder moved, `logs/evidence.log` filled with "nice: ...: No such file or directory" because project memory started a missing Python on every trigger. | The engine path was not checked or repaired from the app folder before each run, and a failed start was retried at once. | app/Sources/CoreChecks/EvidenceEngineChecks.swift::evidenceEnginePB165 (resolves moved folder, reports missing Python, backoff 2/5/15/30/60 min) | guarded |
| PB-166 | 0.28.2 | Indexing ran the built-in model at 184% CPU for 2.5 hours, load average 35, and the app froze before a meeting. | The embedding server and index passes ran at full speed with no priority, batch pause or load yield. | spikes/m0/tests/test_gentle_pb166.py::test_lt_index_small_batches_with_a_pause, test_pacer_stops_under_load, test_priority_background_band_and_io_throttle (real CPU and stall budgets are not tested) | guarded |
| PB-168 | 0.28.2 | Google Drive kept uploading 26-51 MB `.livetips-index/` folders the user never made. | The project search index was written inside each project folder. | spikes/m0/tests/test_index_location_pb168.py::test_update_writes_nothing_into_the_project_folder | guarded |
| PB-163 | 0.28.2 | A call that was never started stayed on top as "Up next - Now" all day and hid the real next call. | No end time ended the Up next window for a never-started call. | app/Sources/CoreChecks/UpNextWindowChecks.swift::upNextWindowPB163 (isMissed at calendar end, 1 h fallback) | guarded |
| PB-164a | 0.28.2 | Home, menu bar, call pages, Get ready, tips and Transcribe windows froze for seconds while a cloud folder synced. | Files on cloud folders were read and written on the main thread. | app/Sources/CoreChecks/MainThreadCallGraph.swift::mainThreadCallGraphPB164 and MainThreadFileIOChecks.swift::mainThreadFileIOPB164 (static call-graph guard plus cache checks) | guarded |
| PB-164b | 0.28.2 | Turning Private or Don't sync on during a server send was undone when the send ended. | The end of a sync wrote back a whole old copy of the sync state over the new choice. | app/Sources/CoreChecks/MainThreadFileIOChecks.swift::mainThreadFileIOPB164 (section "PB-164 r3": old whole-copy write loses Private, new commit keeps it) | guarded |
| PB-164c | 0.28.2 | Save as Markdown in the Transcribe window failed silently. | The export write ignored its error and showed nothing. | app/Sources/CoreChecks/MainThreadCallGraph.swift::mainThreadCallGraphFixturesPB164 ("r7: a failed export returns its reason") | guarded |
| PB-164d | 0.28.2 | Renaming a call while its recording uploaded to Drive lost the upload's Drive link, so the next upload could resend the recording. | The rename saved an old snapshot of `<stem>.recording.json` over the upload's stamp. | app/Sources/CoreChecks/RecordingMetaLockChecks.swift::recordingMetaLockPB164 ("r8: the rename keeps the upload's Drive stamp") | guarded |
| PB-139 | 0.28.1 | The off-by-default "moved on" rule hid a late tip when the talk stayed on the same subject in other words. | The rule compared words only, so "Let us talk about money" after a pricing tip looked like a new topic. | spikes/m0/tests/test_moved_on_meaning_pb139.py::test_same_subject_in_other_words_is_kept_and_was_dropped_before | guarded |
| PB-153 | 0.28.1 | The agreement card appeared from misread words ("ask Mike if the budget is approved", "середовищі", "четвертого", "by 3 decisions"). | The live check guessed kind, condition and date from the sentence text instead of fields recorded by the call notes. | spikes/m0/tests/test_agreement_fields_pb153.py::test_golden_pb149_review_cases_give_no_card (and test_old_record_with_an_if_in_its_text_gives_no_card) | guarded |
| PB-155 | 0.28.1 | An own build (other bundle id) shared the `LiveTips` settings folder, and the engine read project memory from the app root instead of Application Support. | `AppPaths.support` ignored the bundle id and `LT_SUPPORT_DIR` was not passed to the engine. | app/Sources/CoreChecks/SupportFolderChecks.swift::supportFolderPB155 (folder name rule; the engine env passing is not covered) | guarded (partly) |
| PB-156 | 0.28.1 | After an update the app kept running the engine of an older Pacenote.app copy: project memory stayed "Not indexed yet" and new engine features did not run. | Saved settings pointed at an engine or Python inside another app copy and nothing replaced it at launch. | app/Sources/CoreChecks/main.swift (inline block "pb156 r1..r6": engine inside another app copy moves to the running app's, dev checkout stays) | guarded |
| 0.28.0-L664 | 0.28.0 | Settings > AI > Project memory was hidden while project memory was off, so it could be turned on only by editing `config.json`. | The section was shown only when the evidence_store flag was already on. | none | not testable: SwiftUI Settings visibility, no pure-logic seam found |
| PB-107 | 0.28.0 | On a client call the ready phrases named hours and dates the brief said not to name, promised a date for a silent vendor, and said "we are patching it now" about a fix the brief gave as done. | Tips and answers were not checked against the brief's "do not say" and "do not promise" items. | spikes/m0/tests/test_brief_guard_pb107.py::test_a_sentence_that_breaks_a_rule_is_cut_and_the_rest_stays (also test_done_is_never_phrased_as_in_progress, test_no_date_promise_for_what_waits_on_others) | guarded |
| PB-138 | 0.28.0 | The web test for the unacknowledged Tips in pick failed once in a merge gate. | The test looked at a fixed 4.5 s, a 0.4 s margin over the page's 4.1 s timer, which a busy machine eats. | none (the fix is the test itself) | not testable: flaky timing in a web test, no product behavior to pin |
| PB-135 | 0.28.0 | After moving from Solo to a team, Settings > Account > Plan listed both Solo and Team and looked like two paid plans. | Plan list showed every organization's plan instead of the one new calls go to. | app/Sources/CoreChecks/main.swift (block "PB-135: after Solo -> Team Settings lists one current plan", uses `currentPlanOrg`) | guarded |
| PB-105 | 0.28.0 | When the other side kept asking about one subject, a card with the same answer came every 10 to 30 seconds (64 tips on one call), and contradicting cards both stayed. | No per-topic repeat limit and no contradiction check between recent cards. | spikes/m0/tests/test_topic_gate_pb105.py::test_question_to_anyone_repeat_is_held_within_the_window (also test_a_new_question_on_the_topic_passes_and_the_cap_holds, test_a_yes_then_a_no_to_one_question_reworded_is_still_held) | guarded |
| PB-137a | 0.28.0 | The floating call strip (pause, mic, Record, stop, Tips) could not be dragged anywhere. | The strip had no drag handle and its content could not start a window drag. | none | not testable: needs a real Mac window and mouse events (the `--shots` pass/fail run on a Mac) |
| PB-137b | 0.28.0 | A floating strip left partly off an unplugged display was pulled onto the first display in the list, not the one it covered most. | The reposition rule picked the first screen instead of the one with most overlap. | app/Sources/CoreChecks/main.swift (block "PB-137", checks "pb137: a strip partly off every display goes whole onto the one it mostly covers", "unplugged display") | guarded |
| PB-43 | 0.28.0 | Two engine tests failed on a busy Mac (a loaded machine aged the replayed lines past the freshness limit). | The tests replayed the demo call at 40 times wall time instead of on a call clock they move. | none (the fix is the test: it now runs on a test-driven clock; a new test checks a slow machine gives the same tips) | not testable: flaky test fix, the fix is the test itself |

## CHANGELOG lines 1101-1753 (rest of 0.28.0)

| ID | Version | Symptom | Cause | Guard now | Verdict |
|---|---|---|---|---|---|
| PB-116 | 0.28.0 | A Word company overview kept in Drive came back almost empty (only a name) in the sheet sources. | A Docs-style link to an uploaded .docx was refused by the Docs API, and the Word reader skipped text in content controls. | spikes/m0/tests/test_drive_files_pb116.py::test_docx_behind_a_docs_link_is_read_in_full, ::test_docx_reader_reads_content_controls | guarded |
| PB-99 | 0.28.0 | Start call froze the window for seconds, so people clicked again and started twice. | Pre-call checks ran on the main thread and a pending click was not guarded. | app/Sources/CoreChecks/main.swift::responsivenessPB99 (second click starts nothing, sources use launchAsync not launch) | guarded |
| PB-134 | 0.28.0 | Save and Cancel on a scheduled call's Setup tab looked dead, the page stayed open. | The page path was not changed after Save or Cancel. | app/Sources/CoreChecks/SetupPageExitChecks.swift::setupPageExitPB134 | guarded |
| PB-132 | 0.28.0 | A key with no money left passed the key check and the notes failed after the call. | Credit or quota errors were treated as passing errors, not their own state. | spikes/m0/tests/test_no_credit_pb132.py::test_openai_no_credit_was_a_passing_error_before_pb132 (and test_no_credit_during_a_job_switches_like_a_rejected_key) | guarded |
| PB-97 | 0.28.0 | A key the provider rejected (401 or 403) stayed in every AI picker and jobs could still be put on it. | The rejection was not recorded as a state (`rejected`) that pickers and routing read. | spikes/m0/tests/test_key_rejected_pb97.py::test_real_run_401_marks_the_key_and_switches, ::test_real_run_403_marks_the_gemini_key_and_switches | guarded |
| PB-98 | 0.28.0 | A revoked Claude or ChatGPT session still showed as signed in, and Check read only the local sign-in file. | Account state came from the local file alone and ignored the last refused real request. | app/Sources/CoreChecks/AccountAuthChecks.swift::accountAuthPB98 (revoked session shows Signed out) | guarded |
| PB-72 | 0.28.0 | A call whose lines were tagged with the wrong language still got notes in the wrong language. | Output language was guessed from line language tags, not from measured seconds of speech. | spikes/m0/tests/test_call_language_pb72.py::test_end_of_call_save_writes_seconds_and_the_dominant_language_both_readers_use | guarded |
| PB-63 | 0.28.0 | After a Notion error plus a failed save, Regenerate wrote the section a second time beside the old blocks. | Blocks left on the page after a failed record and failed rollback were taken for the PM's own text. | spikes/m0/tests/test_pb63_rollback_record.py::test_a_failed_record_and_a_failed_rollback_in_one_run_leave_no_duplicate | guarded |
| PB-111 | 0.28.0 | A call set to General sales was prepared with BANT while live tips and the summary used General sales. | Each stage had its own default and fallback, so the method was not one value for the call. | spikes/m0/tests/test_sales_method_pb111.py::test_one_default_in_both_rules_files_and_the_app, ::test_a_sheet_without_a_call_method_takes_the_one_default, ::test_the_chosen_method_reaches_sheet_live_and_summary_unchanged | guarded |
| PB-11 | 0.28.0 | The Console tab hint and the guide said the browser asks for Google only, and that Platform never opens in the app. | Stale wording after server 0.16.0 added password sign-in and 0.19.0 added Platform in the Console tab. | none | not testable: wording in a UI hint and a guide section, no logic |
| PB-89 | 0.28.0 | Analytics `call_started.has_brief` was always false, so analytics said nothing about preparations. | The app read a `brief` field that no call request ever had. | spikes/m0/tests/test_brief_signal_pb89.py::test_app_sends_the_signal (source-text check, fails if `request["brief"]` is back), ::test_catalog_has_the_brief_signal | guarded |
| PB-64 | 0.28.0 | A call started during Regenerate left its Notion write or follow-up AI command running, and a waiting Notion write could start after the call began. | Call start ended only the notes step, not the whole Regenerate and its child AI command. | app/Sources/CoreChecks/main.swift (block "PB-64", RegenerateRequests/RegenerateGate), spikes/m0/tests/test_regenerate_pgroup.py::test_own_group_when_the_app_asks | guarded |
| PB-96 | 0.28.0 | After signing in again Get ready still blocked the build with "Claude account is out right now", and a launch moved jobs away from the account and back. | A signed-out mark had no way to end by itself, and an unchecked account was treated as not connected at launch. | app/Sources/CoreChecks/main.swift::pb96SignInAgain | guarded |
| PB-73 | 0.28.0 | With several clients in one project, tasks from the after-call notes carried no client and joined or showed under the other client's calls and Tracker. | Notes action items were registered without the client of the call's Meeting Sheet scope, and the Tracker matched by series or text only. | spikes/m0/tests/test_client_scope_notes_pb73.py::test_notes_take_the_client_of_the_call_sheet, ::test_same_task_of_two_clients_stays_in_each_own_tracker | guarded |
| PB-70 | 0.28.0 | In a project with several clients the preparation and live search mixed in another client's files, calls, Tracker items and decisions. | No client scope was decided or applied to the sources. | spikes/m0/tests/test_client_scope_pb70.py::test_tracker_leaves_out_the_other_clients_items_and_keeps_project_wide_ones, ::test_live_search_leaves_out_the_other_clients_files_and_register_items | guarded |
| PB-51 | 0.28.0 | The same task named on a later call became a duplicate item, item 13 of two clients could merge, and "we will try" counted as agreed. | Register had no stable identity (page, reference, client scope) and no tentative-wording rule. | spikes/m0/tests/test_identity_pb51.py::test_item_13_of_acme_and_of_globex_stay_two_items, ::test_we_will_try_stays_a_proposal | guarded |
| PB-30 | 0.28.0 | With Ukrainian plus English, the other side's English came out translated to Ukrainian, mixed, or in Icelandic or Russian, and Whisper stop-phrases appeared on silence. | Per-line language choice used the first listed language, and stop-phrases were not dropped on near-silence. | spikes/m0/tests/test_call_language_pb30.py::test_english_stays_english_once_english_is_the_main_language, ::test_clear_other_language_is_written_as_spoken, ::test_stop_phrase_on_near_silence_is_dropped_but_not_in_a_normal_voice | guarded |

## CHANGELOG lines 1754-2446 (0.27.x to 0.20.0)

| ID | Version | Symptom | Cause | Guard now | Verdict |
|---|---|---|---|---|---|
| 0.27.2-L1756 | 0.27.2 | After End call only the status word changed and the button looked unchanged, so it seemed nothing happened. | The window had no "ending" state between End call and the recorder stopping. | app/WebTests/feed.test.js::"0.27.2: the call is ending from End call until the recorder stops" (state only; the spinner and disabled button are not covered) | guarded (partly) |
| 0.27.2-L1759 | 0.27.2 | In the side panel the close cross sat on the Speakers bar chevron, so opening the speakers was hard to hit. | The Speakers bar did not keep its corner free for the close button. | none | not testable: visual layout in the tips window |
| 0.27.1-L1767 | 0.27.1 | The HubSpot key list showed ten scopes and never the Leads scopes, so a key made from it failed on Leads. | The required-scope list and the Test probe ignored the Leads scopes even with Leads on. | app/Sources/CoreChecks/main.swift::crmSync (checks "0.27.1: required scopes, Leads only when on" and "0.27.1: the Leads probe runs only with Leads on") | guarded |
| PB-32 | 0.27.0 | Call notes, Summary, Recap and the Notion page of a Ukrainian call tagged mostly `en` came out in English, and Notion knew only English and Ukrainian. | The notes language was the majority of transcript line tags (and the interface language as fallback), not one resolved call language. | spikes/m0/tests/test_call_language.py::test_regression_wrong_tags_with_a_dominant_field and spikes/m0/tests/test_callnotes_lang.py::test_regression_dominant_field_beats_wrongly_tagged_lines, ::test_interface_language_is_not_read | guarded |
| 0.26.4-L1969 | 0.26.4 | A new organization project did not include its creator, so every call of it failed to sync with "Pacenote server 422: invalid fields: org_project_id". | orgProjectBody sent only the ticked members and the creator could not tick themselves; the server takes the project link only from a member. | app/Sources/CoreChecks/main.swift::projectsWizard0170 (check "wiz: creator alone"; the 422 wording is in orgsB6b "0.26.4: 422 not on org project") | guarded |
| 0.26.3-L1981 | 0.26.3 | Since 0.26.0 the Transcript, On me and Brief panel stayed empty, their buttons did nothing and the question field at the bottom was gone. | The new inline questions took over the question field element by mistake. | app/WebTests/tips-window.test.js::"wide window: the question form at the bottom is intact", "wide window: the side panel has tabs, content and a Close button" | guarded |
| 0.26.3-L1989 | 0.26.3 | The built-in bge-m3 engine stayed up for good and one left by an old run held two cores and about 1.3 GB for days. | The embed server had no idle exit and no wake-on-demand from the core. | spikes/m0/tests/test_embed_server.py::test_watch_idle_stops_the_server, ::test_activity_expires_only_with_a_limit; spikes/m0/tests/test_embed_wake_0263.py::test_refused_builtin_request_wakes_and_retries | guarded |
| 0.26.3-L1994 | 0.26.3 | After a failed first setup, meeting notes, the Meeting Sheet and Notion failed with "No module named 'anthropic'" while Settings said Installed. | The config kept an older Python without the AI packages. | app/Sources/CoreChecks/main.swift::engineHealsAPythonWithoutModules (checks h1 to h5) | guarded |
| 0.26.3-L2001 | 0.26.3 | Picking the work folder during first setup split the install between two folders and the moved Python environment pointed at the old one. | The app folder move ran in the middle of the install and the engine paths were not rebased. | app/Sources/CoreChecks/main.swift::engineFollowsAMovedAppFolder (checks m1 to m4, rebasing only; the "move waits for the install" ordering is not covered) | guarded (partly) |
| 0.26.3-L2007 | 0.26.3 | Pressing End call again while "End the call?" was open reopened the question and the call kept recording. | The second press re-asked instead of confirming. | none | not testable: inline-question UI state in the Swift app (no pure-logic seam found in CoreChecks) |
| 0.26.0-L2069a | 0.26.0 | The tips window header stopped at the side panel and cut off buttons in a narrow window. | The header did not span the whole window or wrap. | none | not testable: visual layout |
| 0.26.0-L2069b | 0.26.0 | "Who said this?" on a line of an unknown voice offered no names. | The name suggestions (voice matches, invitees, project people, earlier voices) were not wired for unknown voices. | none | not testable: tips window UI flow (not checked here for a pure-logic seam) |
| 0.26.0-L2102 | 0.26.0 | Expand and Call ended opened the full tips window on another monitor than the card. | The saved window place was reused even when it was on another screen. | app/Sources/CoreChecks/main.swift::expandedWindow026 (checks "b26: saved on another display: the size stays, the place moves", "b26: never larger than the visible frame") | guarded |
| 0.26.0-L2107 | 0.26.0 | On a call waiting for Start, while the speech model loaded the card showed a red Recording with a running timer, and a Start pressed then was lost. | The recorder did not know the standby state before the model loaded and cleared the Start. | spikes/m0/tests/test_standby_cold_start_0260.py::test_start_pressed_before_the_recorder_is_kept, ::test_standby_begin_clears_a_stale_start, ::test_main_order_begin_before_model_and_status_has_standby (the Ready wording on the card is not covered) | guarded (partly) |
| 0.25.0-L2139a | 0.25.0 | The compact card did not show a risk or "Decided earlier", and its tips froze while End call asked. | The card filter dropped those kinds and the ticker ran only in the default run loop mode. | app/WebTests/feed.test.js::"0.25: a quiet risk and a decision conflict reach the card, a quiet Done? does not" (filter only; the run-loop part is not covered) | guarded (partly) |
| 0.25.0-L2139b | 0.25.0 | A Transcript call sent the Sales mode that its form hides. | The Meeting Sheet used salesEnabled instead of salesActive. | none | not testable: reads a model property in the app target (SheetDraft), not in LiveTipsCore |
| 0.25.0-L2139c | 0.25.0 | The upcoming call status said "Not ready" in the ready colour; a readiness check whose block was not in the sheet showed as passed. | The page tag ignored the sheet badge, and the view ignored the `skipped` flag the engine already writes. | none | not testable: SwiftUI view mapping |
| 0.25.0-L2139d | 0.25.0 | A name at the end of "Participants: ..." kept the full stop ("Emily Lee."). | The trailing full stop was treated as part of the last name. | none (fix site not located; the fix commit 307b4a94 lists it) | follow-up: locate the Participants line parser and add a pure test for "Emily Lee." vs "Emily M." |
| 0.25.0-L2139e | 0.25.0 | Statistics in Ukrainian broke its title and period buttons in a narrow window and used a decimal point. | Fixed layout thresholds and number format in StatsScreen. | none | not testable: visual layout |
| 0.25.0-L2139f | 0.25.0 | "Start without prep: ..." had a space before the colon. | An HStack gap before the tail text. | none | not testable: visual |
| 0.25.0-L2270 | 0.25.0 | A Tracker task whose call transcript was gone showed a run-together key, and without Notion the Decisions and Risks tabs offered New decision / New risk; dates read wrongly. | Tracker view used the raw key and did not gate on Notion. | none | not testable: SwiftUI Tracker view (fix commit 8d1ddffd) |
| 0.24.1-L2276 | 0.24.1 | A Mac with Python 3.15 from python.org could not install the tips engine at all. | Setup used whatever Python was on the Mac instead of its own pinned Python. | app/Sources/CoreChecks/main.swift::hotfixF1 (reads Resources/setup.sh: "f1: Python is pinned and checked", "f1: system Python only 3.10 to 3.14"; string checks, not a run of setup) | guarded |
| 0.24.1-L2289 | 0.24.1 | An onboarding left unfinished (for example after a restart for a permission) did not come back at the same step. | The onboarding was shown only once and the step was not saved. | app/Sources/CoreChecks/main.swift::hotfixF2F6 (checks "f2: ..." on OnboardingResume.shouldShow and .step) | guarded |
| 0.24.1-L2291 | 0.24.1 | With a Claude API key and no Claude Code, the preparation and Meeting Sheet failed with "Claude Code is not installed" and the working key was marked as out. | Missing Claude Code was treated as an API outage and the API route did not run the prep itself. | spikes/m0/tests/test_hotfix_0241.py::test_missing_claude_code_is_not_an_api_outage, ::test_sheet_on_the_api_key_without_claude_code | guarded |
| 0.24.1-L2297 | 0.24.1 | A call could start without speech recognition, the Whisper model or the tips engine and then record nothing. | No readiness gate before start. | app/Sources/CoreChecks/main.swift::hotfixF2F6 (CallReadiness.check, BaseFiles.missing, NothingRecorded.reason); "End call while the model loads stops at once" is not covered | guarded (partly) |
| 0.24.1-L2311 | 0.24.1 | The meaning search model said "Ollama is not running" when it was not installed or still starting. | The error text was the Ollama one for the built-in engine. | none | not testable: UI message text (i18n string) |
| 0.24.1-L2318 | 0.24.1 | Speaker identification would not install for new users (checksum mismatch). | Upstream re-uploaded the speaker model without part of its metadata. | tools/tests/test_regress_setup_voices_source.py (2 tests, added in PB-203; reads setup.sh, no real download) | guarded (static) |
| 0.24.1-L2323 | 0.24.1 | With only a Claude API key connected, preparation and notes stayed on the unconnected Claude account, so Settings > AI showed the wrong AI. | Job routes defaulted to code/api/code and ignored what was connected. | app/Sources/CoreChecks/main.swift::aiDefaultsF3 (checks "f3: only the API key does every job" and the rest) | guarded |
| 0.24.0-L2332 | 0.24.0 | A new release took up to 12 hours to show, and Install and restart needed two clicks because the first only started an invisible download. | Update check interval and the two-step Sparkle flow. | none | not testable: Sparkle and real update feed |

## Git history only: fix commits since 2026-09-01 whose PB or subject is not in the CHANGELOG range

| ID | Version | Symptom | Cause | Guard now | Verdict |
|---|---|---|---|---|---|
| PB-177 | git | Telemetry event call_ended reported a different number of asks than call_quality for the same call | call_ended counted asks from the tips window, call_quality from the tips file; fixed by one source, CallAsks.count in Core (3b56dba9, 6c6313ab) | spikes/m0/tests/test_call_ended_asks_pb177.py::test_quality_asks_counts_what_call_ended_counts (Python side, shared fixture) plus CoreChecks CallUsageChecks.swift callAsksPB177 (Swift side not opened beyond the commit stat) | guarded (partly) |
| PB-58a | git | HubSpot: Undo or a queued Call write could act on a different portal than the one the data was checked against | Portal was not re-checked inside the call's queue turn, before Undo, and before keeping a returned Call id (b8073b8d, 8f8a184f, 10810dd7, bc0c2b15, 7006d990) | app/Sources/CoreChecks/main.swift mocked-transport checks added in these commits (8f8a184f and b8073b8d add CoreChecks; not each opened) | follow-up: open each CoreChecks block and confirm it fails on the old code |
| PB-58b | git | HubSpot: a recorded call could carry a CRM link from a wrong preparation (title match, nearby meeting, auto-picked prep) | Link was carried by title or nearby calendar occurrence instead of a verified identity (1e5579c6, c59504e6, 6e064bf7, 5794cc18, 3496e263, 49672a59) | CoreChecks main.swift additions in these commits, not opened | follow-up: confirm the checks fail on old code |
| PB-58c | git | HubSpot sync log: an unreadable log file was overwritten by the new lines, losing history | Append and Undo replaced a log that could not be decoded (482f3e2d) | app/Sources/CoreChecks/main.swift ("fix round 9" log file block; opened diff, it asserts append and Undo report not saved and keep the file) | guarded |
| PB-58d | git | HubSpot: a note written before a relinked Call lost its sync-log line | Apply logged only fully successful runs (482f3e2d) | app/Sources/CoreChecks/main.swift::"apply: a note written before a relinked Call keeps its log line" | guarded |
| PB-58e | git | CoreChecks could crash randomly on the Auto and Apply overlap test | The fake HubSpot transport was not lock-protected, so concurrent calls raced (d6d32f5f) | none (it is the test harness itself) | not testable: test-tooling race, only seen as flaky runs |
| PB-58f | git | HubSpot: a duplicate Call could be created when search lagged, and Call writes of one call overlapped | No per-call serialization and no re-search of an ambiguous create (dcae7697, b8073b8d, 64a1c907) | CoreChecks main.swift additions in these commits, not opened | follow-up: confirm checks and list which one covers the lag case |
| PB-59a | git | HubSpot: Undo with the key now opening another portal archived or restored records in the wrong portal | Undo did not check the portal first (4f0637c2) | app/Sources/CoreChecks/main.swift::"people: Undo with the key on another portal sends no archive, restore or deal update" (opened, asserts zero mutations) | guarded |
| PB-59b | git | HubSpot review: another portal received the invitee email in the people lookup and kept record ids | Lookup ran before the portal check (861f0a9d) | CoreChecks main.swift "portal-check-only regression" added in the commit, not opened | follow-up: open and confirm |
| PB-59c | git | HubSpot people: associations were not resent on every run, mixed calls attached only one company, Lead Auto created contacts, lookup errors were hidden | Association logic in CRMPeople.swift was one-shot and swallowed errors (90fb4b6c, 28139e20) | CoreChecks main.swift (+60 lines in the commit), not opened | follow-up: confirm each of the four behaviors has a check |
| PB-60 | git | Deal suggestion toggles could crash or misbehave after a fast deal pick emptied the list | Missing guard on an empty list in CRMDealsFlow.swift (c4c9abfe) | none | not testable: SwiftUI flow in the app target, not in CoreChecks |
| H4-deals-a | git | HubSpot deal stage was suggested from a doubtful or alternative report ("whether they sent", "or maybe just") | The stage matcher in CRMDeals.swift took any clause with the milestone word (7823b501) | app/Sources/CoreChecks/CRMDealsChecks.swift::"deals: no stage from ..." (opened, 7 doubt phrases EN and UK) | guarded |
| H4-deals-b | git | HubSpot deal stage suggested for "contract template" or "pricing sheet for the contract" | Stage was taken from any noun, not the main object of the completed action (a0347178, 5a67d76f, be54c856) | app/Sources/CoreChecks/CRMDealsChecks.swift (extended in these commits; not each opened) | guarded (partly) |
| PB-37 | git | Quick-to-build site research could fetch private or intranet addresses; removing a site did not cancel its crawl | build.py fetched pages and robots with a plain HTTP call instead of the crawler's public-address connection (61f79e0e) | spikes/m0/tests/test_hardening_0100.py::test_pb37_quick_build_fetch_refuses_private_addresses (opened, fails if a private address is contacted) | guarded |
| PB-37b | git | A scratch file (pb37_full.tmp) was committed and a repo test was red | Fix round left a temp file in the tree (b49005b9) | repo scratch-file test (named in the commit, not opened) | not testable: repo hygiene, covered by the existing scratch-file test |
| aca0aa29 | git | A 1361-line scratch copy recorder/bin/lt_old was committed by mistake | Round 4 committed a scratch copy (aca0aa29) | none | not testable: repo hygiene |
| 08b72dcf | git | The .scratch/ spec drafts (12 files) were tracked in git | .scratch/ was not in .gitignore (08b72dcf) | none | not testable: repo hygiene |
| b51ed0c6 | git | Call lists page could crash when the call page meeting dict had no decisions or actions | call_lists.py indexed the dict instead of using get (b51ed0c6) | tools/tests/test_regress_call_lists_missing_keys.py (3 tests, added in PB-203) | guarded |
| 79fa05eb | git | Follow-up drafts were written in the wrong language and an existing draft could be overwritten | call_language sidecar did not track an intentional client-language follow-up; stale detection ignored it (79fa05eb) | spikes/m0/tests/test_call_language.py::test_intentional_client_followup_is_fresh_until_replaced (opened, added in the fix commit) | guarded |
| dc52c15b | git | A recording of a single window had no call sound | CallRecorder.swift audio capture path for a one-window recording (dc52c15b) | none | not testable: needs real ScreenCaptureKit audio on a Mac |
| 94d86dff | git | live-tips 1.6.3: transcript quality problems, mute not honored, mic source | Several recorder fixes in one commit (older release, 0.x line) | none opened | follow-up: split by bug if still relevant |
| 196a6fac | git | Live transcriber output contained echoed prompts, noise phrases and a wrong language tag | Missing filters in the live transcriber (196a6fac) | tools/tests/test_regress_transcriber_noise.py (11 tests, added in PB-203) | guarded |

## Tests added by PB-203 and the proof that each fails on the old code

Run in this step on Windows (native Python 3 with pytest) with `python qa/prove_old_code.py <test> <fix commit> <changed path>`. The script builds a scratch tree with the file as it was in `<fix commit>^`, runs the test against it through `PN_REGRESS_ROOT`, then runs it on the current tree. The two tests that still pass on the old code are the controls ("a real sentence is kept").

| Bug | Test file | On the old code | On the current code |
|---|---|---|---|
| b51ed0c6 call lists crash on a meeting dict without decisions or actions | tools/tests/test_regress_call_lists_missing_keys.py | 3 failed | 3 passed |
| 196a6fac prompt echo, noise phrases and wrong language tag in the live transcript | tools/tests/test_regress_transcriber_noise.py | 9 failed, 2 passed (controls) | 11 passed |
| 0.24.1 speaker model install from Pacenote's own copy first (checksum mismatch of the upstream upload) | tools/tests/test_regress_setup_voices_source.py | 2 failed | 2 passed |

Not written in this round: a Swift file `RegressionChecks.swift`. Every Swift candidate found needs the logic moved from the app target into LiveTipsCore first (PB-174b and 0.25.0-L2139d in the follow-ups), which is a code change and not a regression test, and a Swift old-code proof needs a Mac build per hunk. Swift: not verified (no Swift change was made).

## Follow-ups (testable, not done in this round)

| # | Bug | Test needed |
|---|---|---|
| F2 | PB-174b | move the earlier-sheet name filter (`name != own && name.contains("-<slug>.sheet")`) into LiveTipsCore as a pure function and add a CoreCheck that the own sheet is excluded |
| F3 | 0.25.0-L2139d | locate the Participants line parser and add a pure test for "Emily Lee." vs "Emily M." |
| F4 | PB-58a | open each CoreChecks block and confirm it fails on the old code |
| F5 | PB-58b | confirm the checks fail on old code |
| F6 | PB-58f | confirm checks and list which one covers the lag case |
| F7 | PB-59b | open and confirm |
| F8 | PB-59c | confirm each of the four behaviors has a check |
| F9 | 94d86dff | split by bug if still relevant |

Standing follow-ups:

- **F0**: review the 364 git fix commits not looked at one by one and add the missing rows.
- Where a row says "weak (source-text check)", the guard reads the Swift source as text. It fails if the line is removed, but not if its behavior breaks. Replace with a behavior check when the code is next touched.

## Reference: not testable here and why

Rows marked `not testable` fall into four groups: visual layout and SwiftUI views (needs the harness `--shots` pass on a Mac: the gate's appshots step), behavior of macOS or ScreenCaptureKit or Sparkle (needs a real Mac and a real update feed), repo hygiene and flaky-test fixes (the fix is the test or the ignore file), and wording. For the first two the release check is the manual list in [smoke-first-run.md](smoke-first-run.md).

## Read, judged not a bug

CHANGELOG entries in range that no row above covers, with their title (features, improvements, theme and layout work, docs, tooling). Added from an automatic check; each was judged by its title and first lines. If one of them hides a bug, give it a row.

- 0.30.2-L70: Volya: one shadow under buttons, no ring around them.
- 0.30.1-L78: The side tabs scroll sideways (PB-185).
- 0.30.1-L81: Questions: its own field and numbered chips (PB-185).
- 0.30.1-L84: Volya: buttons, fields and chips outside Home are rounded (PB-184).
- 0.30.0-L91: Questions tab: a question you type gets a thread of its own (PB-179).
- 0.30.0-L95: A quick answer first, then the checked one (PB-179).
- 0.30.0-L98: Answers with sources you can open (PB-179).
- 0.30.0-L101: Follow-ups in a thread (PB-179).
- 0.30.0-L103: Questions search the whole project, with the AI you chose for preparation (PB-179).
- 0.30.0-L108: The questions you asked during the call are in its notes (PB-179).
- 0.30.0-L115: Ask about Pacenote in Settings > Help and About (PB-178).
- 0.30.0-L122: For developers: judge calibration (PB-95, CQ6).
- 0.30.0-L141: Volya: button shadows hug the button (PB-180).
- 0.29.0-L196: The lead's view of call analysis in the guide and the privacy policy (PB-15).
- 0.29.0-L206: Settings > Team for call analysis (PB-15).
- 0.29.0-L215: Average score by person in the Team overview (PB-15).
- 0.29.0-L223: Call analysis in the Team tab: the call rows and the colleague's call page (PB-15).
- 0.29.0-L232: The Analysis tab says who else sees it, and the evidence notice (PB-15).
- 0.29.0-L243: Call analysis uses your organization's standard, also offline (PB-15).
- 0.29.0-L253: The Sales scorecard sends no quotes (PB-15).
- 0.29.0-L258: HELP NOW gives you something to say at once (PB-176).
- 0.29.0-L343: Call analysis on the call page (PB-15).
- 0.29.0-L351: Analyse a call again, switch between runs, delete an analysis (PB-15).
- 0.29.0-L361: Call analysis in the guide, the principle amended, What's new (PB-15).
- 0.29.0-L371: A fixed demo state for the native screenshots (PB-2, release tooling).
- 0.29.0-L399: Build variants from one code base (PB-23).
- 0.29.0-L408: Tip rating reasons in one click (PB-124).
- 0.29.0-L412: Start a call from another app with one link (PB-161).
- 0.29.0-L419: Project memory: free by default, AI only when needed, one simple line in Settings (PB-158).
- 0.29.0-L441: The Transcript button sits right next to the microphone (PB-125):
- 0.28.2-L517: Project memory cost benchmark (PB-157).
- 0.28.2-L529: Notion: the local copy of Notion is built into Pacenote (PB-167).
- 0.28.0-L668: A quiet card when the other side contradicts an earlier agreement (PB-149).
- 0.28.0-L695: Continue an ended call with live tips (PB-130).
- 0.28.0-L716: The standard build opens in Broadsheet (PB-152).
- 0.28.0-L722: Calls package 0.2.0: calendar, brief freshness, call end and sync, AI routes (PB-145 stage 2).
- 0.28.0-L733: Project memory in call preparation: an optional rerank, off by default (PB-150).
- 0.28.0-L742: Calls package, first slice: one call per meeting also across apps (PB-145 stage 1).
- 0.28.0-L753: Project memory after the call: what changed, and a repeated task updates the old one (GraphRAG G5, PB-55).
- 0.28.0-L778: HELP NOW answers from your answer cards at once (PB-119).
- 0.28.0-L812: Project memory in call preparation: a fact goes with its removed source (GraphRAG G3 S5, PB-53).
- 0.28.0-L821: The themes have one source in git and ship as a versioned Swift package (PB-144).
- 0.28.0-L890: Project memory in call preparation: better picks for the related evidence (GraphRAG G3 S2B, PB-53).
- 0.28.0-L901: Volya layouts for group 1: Home, the menu bar and the screens opened from Home (PB-77, step 4 of 4).
- 0.28.0-L910: Volya layout on the Home window (PB-77, group 1 of the app screens, step 4 of 4 started).
- 0.28.0-L916: Sales: reminders about open criteria during the call, not only near the end (PB-114).
- 0.28.0-L924: A card stays while it is being read (PB-120).
- 0.28.0-L929: Tip frequency in Settings (PB-121).
- 0.28.0-L980: Project memory during the call: HELP NOW and typed questions (GraphRAG G4, PB-54).
- 0.28.0-L994: Project memory in call preparation, step 3: measuring it on your own calls (GraphRAG G3 S4, PB-53).
- 0.28.0-L1003: Project memory in call preparation, step 2: you see and choose the related evidence (GraphRAG G3 S3, PB-53).
- 0.28.0-L1018: Project memory in call preparation, step 1: related evidence in the Meeting Sheet build (GraphRAG G3 S1, PB-53
- 0.28.0-L1041: Volya components in the code, no screen changes yet (PB-75, step 2 of 4).
- 0.28.0-L1052: Company playbook: HELP NOW and tips answer from your company's own knowledge (PB-118, app side of PB-133).
- 0.28.0-L1078: Prompts in Settings: read every prompt and add your own instructions (PB-8).
- 0.28.0-L1092: Volya in the tips window, the compact card, after the call and the floating strip (PB-76, step 3 of 4).
- 0.28.0-L1104: Volya, a new style in Settings > General > Appearance (PB-74, step 1 of 4).
- 0.28.0-L1115: Notion and HubSpot problems show on Home, staff see the Platform health on the Console tab (PB-13, app side).
- 0.28.0-L1166: Sales preparation follows the method and says what is missing (PB-112).
- 0.28.0-L1177: Sales calls scored by their method, plan vs fact (PB-113).
- 0.28.0-L1188: Invitation link opens the app, the app part of service emails (PB-14).
- 0.28.0-L1200: Pacenote's own Python and its packages update themselves after an app update (PB-131).
- 0.28.0-L1215: A link to a call page (PB-117).
- 0.28.0-L1222: Two-factor sign-in, the app part (PB-12).
- 0.28.0-L1262: Tip quality is scored on a few prepared calls, on your own AI (PB-92, CQ3).
- 0.28.0-L1297: Meeting Sheet: delete a fact, an agenda point or a question (PB-100).
- 0.28.0-L1312: Meeting Sheet: your own custom blocks (PB-101).
- 0.28.0-L1325: Series: pick earlier calls into a series (PB-109).
- 0.28.0-L1336: Notion after a call: the call's own notes, no AI request (PB-127).
- 0.28.0-L1368: Password flows described step by step (PB-110).
- 0.28.0-L1396: Meeting Sheet: a Verbatim block for text that must stay word for word (PB-102).
- 0.28.0-L1408: Product analytics: call and tip quality events (CQ4, PB-93).
- 0.28.0-L1444: Team calendar: a team lead sees the team's calls on Home (PB-115, SX1).
- 0.28.0-L1478: A warning when your mic stays muted in Pacenote (PB-104).
- 0.28.0-L1511: Project memory, step 4: topic summaries and questions over all time (GraphRAG G2 S4, PB-87).
- 0.28.0-L1530: Project memory, step 3b: which AI reads the sources and how much it may spend (GraphRAG G2 S3b, PB-103).
- 0.28.0-L1552: Tip quality numbers on every call, on this Mac (PB-91, CQ2).
- 0.28.0-L1566: Project memory in the app, behind the same flag (GraphRAG G2 S5, PB-88).
- 0.28.0-L1591: Project memory, step 3a: how an AI will read the project's sources, tested offline (GraphRAG G2 S3a, PB-86).
- 0.28.0-L1606: Project memory, step 2: a harder benchmark for it (GraphRAG G2 S2, PB-85).
- 0.28.0-L1616: Project memory, step 1: a local evidence store behind a flag (GraphRAG G2 S1, PB-84).
- 0.28.0-L1667: Team/quality: a call context benchmark for GraphRAG (G0).
- 0.28.0-L1672: Team/quality: two engine tests no longer fail on a busy Mac (PB-43).
- 0.28.0-L1678: Research this website (2026-11-22, G6):
- 0.28.0-L1707: Quick prep takes a link (2026-11-22, FB7):
- 0.27.2-L1761: Why a call did not stop by itself, in app.log (2026-11-23):
- 0.27.1-L1772: Site: Report a problem (2026-11-23).
- 0.27.0-L1777: Gemini now requires an API key.
- 0.27.0-L1782: Cancel setup and model downloads.
- 0.27.0-L1787: A Transcript button and the call language in the tips window strip (2026-11-22, PB-49, PB-33):
- 0.27.0-L1842: The call is logged in HubSpot (H2).
- 0.27.0-L1864: Contacts, companies and leads of the call in HubSpot (H3).
- 0.27.0-L1882: HubSpot deals (H4).
- 0.27.0-L1905: HubSpot tasks in Tracker and On you (PB-17).
- 0.27.0-L1925: Meetings and follow-up emails on the HubSpot timeline (H5).
- 0.27.0-L1944: HubSpot sync settings and a sync log per call (H6).
- 0.26.4-L1975: Privacy, terms and the guide follow the required account (2026-11-20, B13):
- 0.26.3-L1985: The side panel opens and closes as you expect (2026-11-20):
- 0.26.2-L2012: Model lists come from the provider (2026-11-20):
- 0.26.2-L2018: A folder for every call (2026-11-19):
- 0.26.2-L2023: Calls made before move on their own (2026-11-19):
- 0.26.2-L2027: Reassign, the skill and the tools follow (2026-11-19):
- 0.26.2-L2030: Fix the speakers after the call (2026-11-20):
- 0.26.2-L2036: The voice is remembered too (2026-11-20):
- 0.26.2-L2040: Rewrite notes (2026-11-20):
- 0.26.1-L2050: What happened, at the top of the Summary (2026-11-19):
- 0.26.1-L2055: What was discussed is easier to read (2026-11-19):
- 0.26.0-L2060: Meeting Sheet: blocks explained (2026-11-19):
- 0.26.0-L2065: Settings > Integrations in a clearer order (2026-11-19):
- 0.26.0-L2077: No pop-up alerts: notices inside Pacenote (2026-11-19):
- 0.26.0-L2088: Too short for Notion (2026-11-19):
- 0.26.0-L2092: Questions where you clicked (2026-11-19):
- 0.26.0-L2111: End call in Ready (2026-11-19):
- 0.26.0-L2114: A local copy of Notion without an external dashboard (title paraphrased) (2026-11-19, INT S3):
- 0.26.0-L2119: The Notion token is checked before a tool (2026-11-19, INT S3):
- 0.26.0-L2122: Connect your tools (2026-11-19, INT S3):
- 0.26.0-L2124: Docs (2026-11-19, INT S3):
- 0.26.0-L2127: Connect with Notion (2026-11-19, INT S2):
- 0.25.0-L2148: Expert steps 1 to 3 in the look of the boards (2026-11-19, R3c-2):
- 0.25.0-L2159: Expert steps 4 and 5 in the look of the boards (2026-11-19, R3c):
- 0.25.0-L2170: Start a call and Quick prep in the look of the boards (2026-11-19, R3b):
- 0.25.0-L2183: A compact tip card under the camera (2026-11-19, theme pass, stage 4):
- 0.25.0-L2192: Live tips read as key, detail and source (2026-11-19, theme pass, stage 3):
- 0.25.0-L2201: Who decided, next to each decision; Get ready and the call page redrawn (2026-11-19, theme pass, stage 2):
- 0.25.0-L2210: Roadbook and Broadsheet redrawn, Home acts on the brief (2026-11-19, theme pass, stage 1):
- 0.25.0-L2223: Settings: what is needed on top, the rest under Advanced (2026-11-18, layouts R5):
- 0.25.0-L2235: Call pages laid out like the boards (2026-11-18, layouts R2):
- 0.25.0-L2248: Upcoming call Setup, tasks and risks finished (2026-11-18, layouts R2):
- 0.25.0-L2254: Tracker, Past calls and Series laid out like the boards (2026-11-18, layouts R4):
- 0.25.0-L2262: Statistics laid out like its board (2026-11-18, layouts R4):
- 0.25.0-L2285: Accounts install their own program when you connect them (2026-11-18):
- 0.25.0-L2294: What matters on this call, in the Meeting Sheet too (2026-11-18):
- 0.25.0-L2303: Logs a support look can read (2026-11-18):
- 0.25.0-L2313: A known voice of a participant is named right away (2026-11-18):
- 0.24.0-L2338: Home laid out like the boards (2026-11-18, layouts R1):
- 0.23.0-L2351: pacenote.bodco.pm in the same style (2026-11-18, site, redesign block 8c):
- 0.23.0-L2357: Plans on the Pricing page and a Download page (2026-11-18, site):
- 0.23.0-L2365: A new version says so (2026-11-18):
- 0.23.0-L2371: Three looks: Classic, Roadbook and Broadsheet (2026-11-18, redesign):
- 0.23.0-L2386: The mark and motion (2026-11-18, redesign):
- 0.23.0-L2390: The tips window header shows the state in its style (2026-11-18, redesign block 3):
- 0.22.0-L2399: Sign in to start (2026-11-18):
- 0.22.0-L2403: Email and password next to Google (2026-11-18, B13):
- 0.22.0-L2408: One account for Google and the password (2026-11-18):
- 0.22.0-L2410: Sign-in methods in Settings > Account (2026-11-18):
- 0.21.0-L2415: More sales methods (2026-11-17):
- 0.21.0-L2420: The deal beyond qualification (2026-11-17):
- 0.21.0-L2425: Battlecards and price limits in answer cards (2026-11-17):
- 0.21.0-L2427: Meeting Sheet for sales (2026-11-17):
- 0.21.0-L2430: A speech for your deck (2026-11-17):
- 0.20.0-L2437: Team tab for team leads and C-level (2026-11-17, server 0.12.0):
- 0.20.0-L2443: Who viewed my calls (2026-11-17, server 0.12.0):
- 0.20.0-L2444: Series key (2026-11-17):
