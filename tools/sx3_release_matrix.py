#!/usr/bin/env python3
"""PB-241 (SX3 release matrix, spec 8.5): runs every app row of the switch release test matrix and prints a table.

    python tools/sx3_release_matrix.py                # app rows on the in-process fake server
    python tools/sx3_release_matrix.py --staging      # also the staging variants (address and token from the environment)
    python tools/sx3_release_matrix.py --markdown     # the matrix table of docs/specs/PB-241-release-matrix.md
    python tools/sx3_release_matrix.py --list         # the rows and their tests, nothing is run

Exit 0 only when every app row passes (and, with --staging, every staging variant), and the server release check
`sx3.missing()` answers an empty list. A row whose test does not exist, fails or is skipped is MISSING / FAIL, never a pass.
Follow-up rows F1 to F5 (PB-284: the Notion follow-ups PB-279 to PB-283) have no test until the follow-up registers its
end-to-end test in ROWS; while there is none, or it is absent, the row is OPEN, and while it fails the row is FAIL: the
switch release is blocked either way.
Server rows (proved by the PB-241-SRV pipeline) and owner rows (PB-26 section 10 on production, the dry run on a copy
of the owner's folders, the owner's first run) are listed, never run here and never counted as green.

Staging: PN_STAGING_URL (address), PN_STAGING_TOKEN (credential) and PN_STAGING_PROJECT_ID (a project of the staging
account) are read from the environment only, plus PN_STAGING_QUOTA_TOKEN (an account over its quota) for M12; their
values are never printed, logged or put in a result. Only the variable names appear in a message. The staging variants
are `spikes/m0/tests/test_sx3_staging_pb241.py::test_staging_*` (the real `SX3Api` over `UrllibTransport`); the same
bodies run on every default run against the contract fake over loopback HTTP. A row with no staging variant carries the
concrete reason and stays open (MISSING) under --staging, unless its app half is local only.

`sx3.missing()` is the server's release check (breakdown server-T1). The tool finds it by `import pacenote_server.sx3`,
or from `$PN_SERVER_SRC` (the `src` folder of a checkout of the server branch that holds it). When it cannot be called
the matrix FAILS: an unreachable check is not an empty one.

The engine imports fcntl: run this in WSL on Windows (`wsltest.py` of the team tooling), like the engine tests.
Python 3.9 compatible.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "spikes" / "m0"                       # pytest runs here (its conftest and rootdir)
TESTS = "spikes/m0/tests/"

STAGING_ENV = ("PN_STAGING_URL", "PN_STAGING_TOKEN", "PN_STAGING_PROJECT_ID")  # names only, never values
QUOTA_ENV = "PN_STAGING_QUOTA_TOKEN"
SERVER_SRC_ENV = "PN_SERVER_SRC"

APP, SERVER, OWNER, FOLLOWUP = "app", "server", "owner", "followup"
LOCAL = "local"                # the app half of the row sends no request: no staging variant is needed
# Why M06, M08, M09 and M11 have no staging variant: their modules take ports, not SX3Api, and nothing in the engine
# connects the two (only sx3/export.py builds a Transfer). Their requests are the upload and download of M02/M03.
NO_ADAPTER = ("no staging variant: {} takes {} (faked in {}), and the engine has no adapter from that port to SX3Api "
              "(only sx3/export.py builds a Transfer), so staging would test host wiring that is not in this repo yet; "
              "the upload and download requests behind it are proved on staging by M02 and M03")
STAGING_FILE = "test_sx3_staging_pb241.py"
LOOPBACK = "test_loopback_every_staging_variant_passes_over_real_http"


class Row(NamedTuple):
    id: str
    spec: str                      # section of research/pacenote-server-sot-spec-2026-11-25.md
    item: str                      # the item of 8.5, in words
    kind: str                      # app | server | owner | followup
    tests: Tuple[str, ...]         # app rows: path::name relative to the repo root
    where: str                     # fake server | staging | PB-241-SRV | owner
    status: str                    # static note for the doc: covered | new in PB-241 | server | owner | staging open
    staging: Optional[str] = None  # LOCAL, or None: then staging_tests run, or staging_note says why there are none
    server: str = ""               # app rows that also have a server half: what PB-241-SRV proves
    staging_tests: Tuple[str, ...] = ()   # the staging variants (skipped without the environment)
    staging_note: str = ""         # LOCAL rows: why no request is involved; open rows: the concrete reason
    staging_env: Tuple[str, ...] = ()     # names a variant needs beyond STAGING_ENV


def t(file: str, *names: str) -> Tuple[str, ...]:
    return tuple("{}{}::{}".format(TESTS, file, n) for n in names)


ROWS: Tuple[Row, ...] = (
    Row("M01", "2.4, 8.5", "Archive and suffix tests", APP,
        t("test_sx3_archive.py", "test_acceptance_unpacked_plaintext_has_no_vectors_and_is_byte_identical_twice",
          "test_pinned_bytes_are_the_same_on_every_machine")
        + t("test_sx3_classify.py", "test_every_sidecar_suffix_the_code_writes_has_a_class",
            "test_a_new_sidecar_suffix_without_a_class_fails"),
        "local only", "covered", staging=LOCAL, staging_note="archive and suffix checks run on the Mac only"),
    Row("M02", "8.2, 8.3, 8.5", "Kill at every step of the upload, then resume", APP,
        t("test_sx3_migrate.py", "test_kill_at_every_step_then_resume_completes")
        + t("test_sx3_multipart_pb235.py", "test_kill_at_every_step_then_resume_completes_with_an_identical_object",
            "test_a_kill_in_every_run_still_converges")
        + t(STAGING_FILE, LOOPBACK, "test_loopback_single_put_kill_after_the_confirm_answer_still_converges"),
        "fake server; staging", "RED: product gap (single-PUT resume)",
        staging_tests=t(STAGING_FILE, "test_staging_m02_kill_at_every_request_then_resume")),
    Row("M03", "3.1, 8.3, 8.5", "Injected checksum mismatch", APP,
        t("test_sx3_localdelete.py", "test_an_injected_checksum_mismatch_blocks_in_both_forms")
        + t("test_sx3_transfer_pb235.py", "test_confirm_mismatch_keeps_pending_then_retries_as_a_new_revision",
            "test_third_mismatch_flags_the_file_keeps_it_and_tells_the_host")
        + t(STAGING_FILE, LOOPBACK, "test_loopback_the_mismatch_variant_really_reached_the_server_as_a_mismatch"),
        "fake server; staging", "covered",
        staging_tests=t(STAGING_FILE, "test_staging_m03_injected_checksum_mismatch")),
    Row("M04", "4.2, 8.3, 8.5", "The wipe never touches a pending file", APP,
        t("test_sx3_workspace.py", "test_no_operation_sequence_removes_a_pending_file",
          "test_app_start_wipe_keeps_files_of_needed_calls_and_pending", "test_wipe_call_needs_every_file_confirmed"),
        "local only", "covered", staging=LOCAL, staging_note="the wipe reads the local manifest only"),
    Row("M05", "6 item 7, 8.5", "A migrated recording older than the retention", APP,
        t("test_sx3_release_matrix_pb241.py",
          "test_a_migrated_recording_older_than_the_retention_is_sent_like_any_other",
          "test_the_init_request_of_an_old_recording_carries_no_date")
        + t(STAGING_FILE, LOOPBACK),
        "fake server; staging", "new in PB-241",
        staging_tests=t(STAGING_FILE, "test_staging_m05_old_recording_is_sent_like_any_other"),
        server="The retention clock of a migrated recording starts at the migration date (`retention_started_at`) and "
               "the 14-day notice follows: PB-241-SRV."),
    Row("M06", "4.6, 8.3, 8.5", "A cloud-synced folder is never deleted from", APP,
        t("test_sx3_localdelete.py", "test_a_file_in_a_cloud_synced_folder_is_never_deleted",
          "test_a_synced_or_unreadable_cloud_check_deletes_nothing",
          "test_a_project_folder_reached_through_a_link_into_a_cloud_folder_is_synced")
        + t("test_sx3_switch.py", "test_m3_to_m2_never_removes_in_a_cloud_synced_folder_but_still_flips",
            "test_m3_to_m2_unknown_cloud_answer_counts_as_synced"),
        "fake server", "covered; staging open",
        staging_note=NO_ADAPTER.format("sx3/localdelete.py with sx3/migrate.py, and sx3/switch.py",
                                       "the Migration `uploader` port and the Switcher `server` port",
                                       "tests/test_sx3_migrate.py FakeServer, tests/test_sx3_switch.py Store")),
    Row("M07", "2.3, 8.5", "Origin classifier on a fixture folder (own files stay on the Mac)", APP,
        t("test_sx3_classify.py", "test_origin_fixture_known_layout_is_pacenote_everything_else_is_own",
          "test_a_file_the_person_put_into_live_sources_is_own",
          "test_files_of_the_person_in_the_three_pacenote_folders_are_own")
        + t("test_sx3_localdelete.py", "test_an_own_file_is_never_deleted_wherever_it_sits"),
        "local only", "covered", staging=LOCAL, staging_note="the origin classifier reads the folder only"),
    Row("M08", "1A.3, 8.5", "Own files byte-identical after each of the six switches", APP,
        t("test_sx3_switch.py", "test_own_files_are_byte_identical_across_all_six_switches",
          "test_a_local_speakers_file_with_its_vectors_is_never_overwritten_by_any_switch"),
        "fake server", "covered; staging open",
        staging_note=NO_ADAPTER.format("sx3/switch.py (Switcher)", "a `server` port and download and unpack callables",
                                       "tests/test_sx3_switch.py Store")),
    Row("M09", "1A.4, 8.5", "M3 copy file changed, deleted, renamed by another process", APP,
        t("test_sx3_mirror.py", "test_row_edited_copy_file_is_restored_and_the_edit_saved_aside",
          "test_deleted_file_is_restored_read_only", "test_renamed_file_comes_back_and_the_renamed_one_stays_as_own",
          "test_kill_at_every_step_loses_no_edit_and_a_rerun_finishes"),
        "fake server", "covered; staging open",
        staging_note=NO_ADAPTER.format("sx3/mirror.py (Mirror)", "a `server` port", "tests/test_sx3_mirror.py Store")),
    Row("M10", "1A.5, 8.5", "Default and custom exclusion never reach the bucket, the index or a search", APP,
        t("test_sx3_release_matrix_pb241.py", "test_the_default_and_a_custom_exclusion_never_reach_the_bucket",
          "test_without_the_custom_pattern_the_same_file_does_go",
          "test_an_exclusion_added_after_the_first_run_keeps_a_new_file_off_the_second",
          "test_the_evidence_ingest_walk_lists_no_file_the_exclusions_hide")
        + t("test_sx3_inventory.py", "test_dry_run_counts_and_sizes_per_rule")
        + t("test_sx3_exclusions.py", "test_defaults_are_ordinary_editable_patterns"),
        "fake server", "RED: product gap (local index)", staging=LOCAL,
        staging_note="the exclusion is applied on the Mac by inventory.build_inventory before the uploader is called, "
                     "so no request carries an excluded file; index and search on staging are PB-241-SRV",
        server="The full-text index is built from verified objects, so an excluded path is absent from index and "
               "search when it is absent from the bucket: PB-241-SRV."),
    Row("M11", "1A.3, 8.5", "Every switch killed at every step (back to M1, M3 to M1, M2 to M3, M3 to M2)", APP,
        t("test_sx3_switch.py", "test_kill_at_every_step_of_the_way_back_to_m1", "test_kill_at_every_step_of_m3_to_m1",
          "test_kill_at_every_step_of_m2_to_m3", "test_kill_at_every_step_of_m3_to_m2"),
        "fake server", "covered; staging open",
        staging_note=NO_ADAPTER.format("sx3/switch.py (Switcher)", "a `server` port and download and unpack callables",
                                       "tests/test_sx3_switch.py Store")),
    Row("M12", "4.3, 8.5", "Quota block", APP,
        t("test_sx3_transfer_pb235.py", "test_quota_402_keeps_the_file_pending")
        + t("test_sx3_multipart_pb235.py", "test_quota_at_init_leaves_no_journal")
        + t("test_sx3_migrate.py", "test_an_account_wide_refusal_stops_the_run")
        + t(STAGING_FILE, LOOPBACK, "test_loopback_the_quota_variant_fails_on_an_account_with_room"),
        "fake server; staging", "covered",
        staging_tests=t(STAGING_FILE, "test_staging_m12_quota_block_keeps_the_file_pending"), staging_env=(QUOTA_ENV,),
        server="The 402 answer and the quota counters of the server: PB-241-SRV."),
    Row("M13", "8.1, 8.5", "Restore drill (Postgres and a sample of objects, checksums compared)", SERVER, (),
        "PB-241-SRV", "server"),
    Row("M14", "5.6, 8.5", "G0 variants (sqlite, server, slice, retrieval on one gold hash)", APP,
        t("test_g0_sx3_pb232.py", "test_no_column_regresses_against_sqlite", "test_the_four_variants_share_one_gold_hash",
          "test_every_team_row_passes_on_server_slice_and_retrieval", "test_a_fake_server_is_never_release_ready"),
        "fake server", "covered; staging open",
        staging_note="no staging variant: graph-T11b, the G0 staging-only checks are not built "
                     "(spikes/m0/bench/g0/g0_sx3.py, `release_ready` stays false on the fake)"),
    Row("M15", "8.5", "Owner: PB-26 section 10 checklist signed off on production", OWNER, (), "owner", "owner"),
    Row("M16", "8.5", "Owner: dry run on a copy of the owner's folders (only with the owner's OK)", OWNER, (),
        "owner", "owner"),
    Row("M17", "8.5", "Owner: the owner's own first run is the release", OWNER, (), "owner", "owner"),
    # PB-284 (SX3 F6): one end-to-end row per follow-up. A row has no test until its follow-up registers the proof here
    # (in the same change as the follow-up): then it passes only while that test passes. No row passes on its own.
    Row("F1", "PB-122-int-E", "F1 PB-279: end-to-end, the worker runs M1, M2, M3, M1 and a per-call upload", FOLLOWUP,
        (), "fake server", "open: blocks the release"),
    Row("F2", "PB-122-int-M", "F2 PB-280: end-to-end, prep in M2 and M3 downloads what the call needs", FOLLOWUP,
        (), "fake server", "open: blocks the release"),
    Row("F3", "PB-122-contract", "F3 PB-281: end-to-end, every server route is out of PROVISIONAL and answers as the contract says",
        FOLLOWUP, (), "server; staging", "open: blocks the release"),
    Row("F4", "PB-122-int-S", "F4 PB-282: end-to-end, choosing a mode on the real screens moves the project", FOLLOWUP,
        (), "CoreChecks; GUI steps 1-7", "open: blocks the release"),
    Row("F5", "PB-122-graph", "F5 PB-283: end-to-end, the graph is uploaded and the counts match", FOLLOWUP,
        (), "fake server", "open: blocks the release"),
)

# The items of spec 8.5 (plus the acceptance criterion PB-26 section 10), and the rows that carry each.
ITEMS_8_5: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("the archive and suffix tests (2.4)", ("M01",)),
    ("a kill of the app at every step of the upload and resume", ("M02",)),
    ("an injected checksum mismatch", ("M03",)),
    ("a test that the wipe never touches a pending file", ("M04",)),
    ("a migrated recording older than the retention", ("M05",)),
    ("a cloud-synced folder that must not be deleted from", ("M06",)),
    ("the origin classifier on a fixture folder", ("M07",)),
    ("a folder with the person's own files that must be byte-identical after every switch", ("M08",)),
    ("an M3 copy file changed, deleted and renamed by another process", ("M09",)),
    ("the default and a custom exclusion", ("M10",)),
    ("a switch back to M1 killed at every step", ("M11",)),
    ("the quota block", ("M12",)),
    ("the restore drill of 8.1", ("M13",)),
    ("the G0 variants (5.6)", ("M14",)),
    ("a dry run on a copy of the owner's folders only with the owner's OK", ("M16",)),
    ("then the owner's own first run is the release", ("M17",)),
    ("PB-26 section 10 on production (acceptance criterion)", ("M15",)),
)

# ------------------------------------------------------------------------------------------------- finding tests


def _defined_names(path: Path) -> Optional[set]:
    """Every function, async function and method name defined in the file (no import, so nothing runs)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None
    return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def missing_tests(rows: Sequence[Row] = ROWS, root: Path = ROOT) -> Dict[str, List[str]]:
    """row id -> the tests of that row that do not exist (file or function absent). An app row with no test is missing."""
    out: Dict[str, List[str]] = {}
    cache: Dict[str, Optional[set]] = {}
    for r in rows:
        if r.kind != APP:                      # a follow-up row names a test that may not exist yet: it is OPEN, see run_rows
            continue
        gone = [] if r.tests else ["(no test listed)"]
        for tid in r.tests + r.staging_tests:
            path, _, name = tid.partition("::")
            if path not in cache:
                cache[path] = _defined_names(root / path) if (root / path).is_file() else None
            names = cache[path]
            if names is None or name not in names:
                gone.append(tid)
        if gone:
            out[r.id] = gone
    return out


# ------------------------------------------------------------------------------------------------------ running


Runner = Callable[[Sequence[str]], Dict[str, str]]       # test ids -> passed | failed | skipped (absent = not run)


def pytest_runner(ids: Sequence[str], python: str = sys.executable, engine: Path = ENGINE, root: Path = ROOT,
                  timeout: int = 3600) -> Dict[str, str]:
    """One pytest process for all ids (cwd spikes/m0), outcomes from its junit file."""
    rel = [i[len("spikes/m0/"):] if i.startswith("spikes/m0/") else i for i in ids]
    with tempfile.TemporaryDirectory() as td:
        xml = Path(td) / "junit.xml"
        cmd = [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml=" + str(xml)] + rel
        try:
            subprocess.run(cmd, cwd=str(engine), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if not xml.is_file():
            return {}
        try:
            tree = ET.parse(str(xml))
        except ET.ParseError:
            return {}
    got: Dict[str, str] = {}
    for case in tree.iter("testcase"):
        cls = (case.get("classname") or "").replace(".", "/")
        name = (case.get("name") or "").split("[")[0]
        parts = cls.split("/")
        # classname is `tests.test_x` or `tests.test_x.TestClass`: the file is the longest prefix that exists
        file = None
        for n in range(len(parts), 0, -1):
            cand = "/".join(parts[:n]) + ".py"
            if (engine / cand).is_file():
                file = cand
                break
        if file is None:
            continue
        tid = "spikes/m0/{}::{}".format(file, name)
        state = "passed"
        if case.find("failure") is not None or case.find("error") is not None:
            state = "failed"
        elif case.find("skipped") is not None:
            state = "skipped"
        worst = {"passed": 0, "skipped": 1, "failed": 2}
        if tid not in got or worst[state] > worst[got[tid]]:    # a parametrized case that failed once is failed
            got[tid] = state
    return got


def run_rows(rows: Sequence[Row] = ROWS, runner: Optional[Runner] = None, root: Path = ROOT) -> Dict[str, dict]:
    """row id -> {status: PASS | FAIL | MISSING | OPEN | SERVER | OWNER, detail: str}. Server and owner rows are never run."""
    gone = missing_tests(rows, root)
    for r in rows:
        if r.kind == FOLLOWUP:
            absent = [tid for tid in r.tests if tid.split("::")[-1] not in (
                _defined_names(root / tid.partition("::")[0]) or set())] or ([] if r.tests else ["(no test registered yet)"])
            if absent:
                gone[r.id] = absent
    runnable = [tid for r in rows if r.kind in (APP, FOLLOWUP) and r.id not in gone for tid in r.tests]
    outcomes: Dict[str, str] = {}
    if runnable:
        outcomes = (runner or pytest_runner)(sorted(set(runnable)))
    res: Dict[str, dict] = {}
    for r in rows:
        if r.kind == SERVER:
            res[r.id] = {"status": "SERVER", "detail": "proved by PB-241-SRV"}
        elif r.kind == OWNER:
            res[r.id] = {"status": "OWNER", "detail": "owner step, never automated"}
        elif r.id in gone and r.kind == FOLLOWUP:
            res[r.id] = {"status": "OPEN", "detail": "follow-up not done: " + "; ".join(gone[r.id])}
        elif r.id in gone:
            res[r.id] = {"status": "MISSING", "detail": "; ".join(gone[r.id])}
        else:
            bad = [tid for tid in r.tests if outcomes.get(tid) != "passed"]
            if bad:
                why = ["{} ({})".format(tid.split("::")[-1], outcomes.get(tid, "not run")) for tid in bad]
                res[r.id] = {"status": "FAIL", "detail": "; ".join(why)}
            else:
                res[r.id] = {"status": "PASS", "detail": "{} test(s)".format(len(r.tests))}
    return res


# ------------------------------------------------------------------------------------------------- sx3.missing()

_CALL = ("import json, sys\n"
         "if len(sys.argv) > 1 and sys.argv[1]:\n"
         "    sys.path.insert(0, sys.argv[1])\n"
         "from pacenote_server import sx3\n"
         "r = sx3.missing()\n"
         "print(json.dumps(sorted(map(str, r)) if isinstance(r, (list, tuple, set, frozenset)) else None))\n")


def sx3_missing(env: Optional[dict] = None, python: str = sys.executable, timeout: int = 120) -> Tuple[bool, List[str], str]:
    """(callable, modules the server still lacks, note). Not callable is a failure for the matrix, never an empty list."""
    env = os.environ if env is None else env
    src = env.get(SERVER_SRC_ENV, "")
    try:
        p = subprocess.run([python, "-c", _CALL, src], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                           universal_newlines=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, [], "sx3.missing() could not be started ({})".format(type(e).__name__)
    if p.returncode != 0:
        last = (p.stderr.strip().splitlines() or ["no output"])[-1]
        kind = last.split(":", 1)[0].strip()[:60]          # the exception class only: never a foreign message or path
        return False, [], "sx3.missing() could not be called ({})".format(kind)
    try:
        lst = json.loads(p.stdout.strip().splitlines()[-1])
        if not isinstance(lst, list):
            raise ValueError
    except (ValueError, IndexError):
        return False, [], "sx3.missing() answered something that is not a list"
    return True, [str(x) for x in lst], ""


# ------------------------------------------------------------------------------------------------------ staging


def staging_results(rows: Sequence[Row] = ROWS, env: Optional[dict] = None,
                    runner: Optional[Runner] = None) -> Dict[str, dict]:
    """The staging variants of every app row: PASS only when each staging test passed. A local-only row is LOCAL and
    never blocks; a row with no variant is MISSING with its reason. The environment is checked by name only, and a
    variant is not started while a name it needs is absent (it could only skip)."""
    env = os.environ if env is None else env
    out: Dict[str, dict] = {}
    todo: List[Row] = []
    for r in rows:
        if r.kind != APP:
            continue
        absent = [n for n in STAGING_ENV + r.staging_env if not env.get(n)]
        if r.staging == LOCAL:
            out[r.id] = {"status": "LOCAL", "detail": "local only: " + (r.staging_note or "no request involved")}
        elif not r.staging_tests:
            out[r.id] = {"status": "MISSING", "detail": r.staging_note or "no staging variant and no reason given"}
        elif absent:
            out[r.id] = {"status": "MISSING", "detail": "environment not set: " + ", ".join(absent)}
        else:
            todo.append(r)
    if todo:
        got = (runner or pytest_runner)(sorted({tid for r in todo for tid in r.staging_tests}))
        for r in todo:
            bad = [tid for tid in r.staging_tests if got.get(tid) != "passed"]
            if bad:
                why = ["{} ({})".format(tid.split("::")[-1], got.get(tid, "not run")) for tid in bad]
                out[r.id] = {"status": "FAIL", "detail": "; ".join(why)}
            else:
                out[r.id] = {"status": "PASS", "detail": "{} staging test(s)".format(len(r.staging_tests))}
    return out


# ------------------------------------------------------------------------------------------------------- output


def table(rows: Sequence[Row], res: Dict[str, dict], staging: Optional[Dict[str, dict]] = None) -> str:
    lines = ["{:<4} {:<8} {:<7} {:<62} {}".format("ROW", "STATUS", "KIND", "ITEM (spec 8.5)", "DETAIL")]
    for r in rows:
        x = res[r.id]
        lines.append("{:<4} {:<8} {:<7} {:<62} {}".format(r.id, x["status"], r.kind, r.item[:62], x["detail"]))
        if r.server:
            lines.append("{:<4} {:<8} {:<7} {:<62} {}".format("", "+SERVER", "", "", r.server))
        if staging and r.id in staging:
            s = staging[r.id]
            lines.append("{:<4} {:<8} {:<7} {:<62} {}".format("", "STAGING-" + s["status"][:4], "", "", s["detail"]))
    return "\n".join(lines)


def markdown(rows: Sequence[Row] = ROWS) -> str:
    head = ["| Row | Spec | Item of 8.5 | Kind | Test that proves it (path::name) | Where it runs | Status |",
            "|---|---|---|---|---|---|---|"]
    for r in rows:
        tests = "<br>".join("`{}`".format(x) for x in r.tests) if r.tests else (
            "PB-241-SRV pipeline" if r.kind == SERVER else
            "none yet (the follow-up registers it)" if r.kind == FOLLOWUP else "none (owner step)")
        extra = ""
        if r.server:
            extra += " Server half: " + r.server
        if r.staging_tests:
            extra += " Staging: " + ", ".join("`{}`".format(x.split("::")[-1]) for x in r.staging_tests)
            if r.staging_env:
                extra += " (also needs {})".format(", ".join(r.staging_env))
        elif r.staging != LOCAL and r.staging_note:
            extra += " Staging: " + r.staging_note
        head.append("| {} | {} | {} | {} | {} | {} | {}{} |".format(r.id, r.spec, r.item, r.kind, tests, r.where,
                                                                   r.status, extra))
    return "\n".join(head)


def verdict(res: Dict[str, dict], missing_ok: bool, missing_list: Sequence[str],
            staging: Optional[Dict[str, dict]] = None) -> int:
    """0 only when every app row passes, sx3.missing() is callable and empty, and no staging variant is open."""
    if any(x["status"] in ("FAIL", "MISSING", "OPEN") for x in res.values()):
        return 1
    if not missing_ok or list(missing_list):
        return 1
    if staging and any(x["status"] not in ("PASS", "LOCAL") for x in staging.values()):
        return 1
    return 0


def main(argv: Optional[Sequence[str]] = None, runner: Optional[Runner] = None,
         missing_fn: Optional[Callable[[], Tuple[bool, List[str], str]]] = None, out=None) -> int:
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--staging", action="store_true", help="also the staging variants (environment only)")
    ap.add_argument("--markdown", action="store_true", help="print the matrix table of the doc and exit")
    ap.add_argument("--list", action="store_true", help="print the rows and their tests, run nothing")
    a = ap.parse_args(argv)
    if a.markdown:
        print(markdown(), file=out)
        return 0
    if a.list:
        for r in ROWS:
            print("{} [{}] {}".format(r.id, r.kind, r.item), file=out)
            for tid in r.tests:
                print("    " + tid, file=out)
        return 0
    res = run_rows(ROWS, runner)
    stg = staging_results(ROWS, runner=runner) if a.staging else None
    ok, miss, note = (missing_fn or sx3_missing)()
    print(table(ROWS, res, stg), file=out)
    if not ok:
        print("sx3.missing(): FAIL {}".format(note), file=out)
    elif miss:
        print("sx3.missing(): FAIL not empty: {}".format(", ".join(miss)), file=out)
    else:
        print("sx3.missing(): empty", file=out)
    n = {k: sum(1 for x in res.values() if x["status"] == k) for k in ("PASS", "FAIL", "MISSING", "OPEN", "SERVER", "OWNER")}
    print("rows: " + ", ".join("{} {}".format(v, k) for k, v in n.items()), file=out)
    rc = verdict(res, ok, miss, stg)
    print("RESULT: {}".format("GREEN" if rc == 0 else "NOT GREEN (exit 1)"), file=out)
    return rc


if __name__ == "__main__":
    sys.exit(main())
