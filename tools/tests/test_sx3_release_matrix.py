"""PB-241: the SX3 release matrix tool (tools/sx3_release_matrix.py) and its doc (docs/specs/PB-241-release-matrix.md).

The tool is tested with a stub runner and a stub for `sx3.missing()`: this file never starts the engine suite.
"""
import io
import json
import re
import sys
from pathlib import Path

import pytest

import sx3_release_matrix as R

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "specs" / "PB-241-release-matrix.md"
SPEC = ROOT / "research" / "pacenote-server-sot-spec-2026-11-25.md"
APP_ROWS = [r for r in R.ROWS if r.kind == R.APP]
ALL_TESTS = sorted({tid for r in APP_ROWS for tid in r.tests})


def green(ids):
    return {i: "passed" for i in ids}


def run(argv=(), runner=green, missing=lambda: (True, [], "")):
    buf = io.StringIO()
    rc = R.main(list(argv), runner=runner, missing_fn=missing, out=buf)
    return rc, buf.getvalue()


# ---------------------------------------------------------------------------------------------- the table is real

def test_every_listed_test_exists():
    assert R.missing_tests() == {}


def test_a_row_ids_are_unique_and_every_app_row_has_tests():
    ids = [r.id for r in R.ROWS]
    assert len(ids) == len(set(ids))
    for r in APP_ROWS:
        assert r.tests, r.id
        assert len(set(r.tests)) == len(r.tests), r.id


def test_every_item_of_spec_8_5_has_a_row():
    spec = SPEC.read_text(encoding="utf-8")
    start = spec.index("### 8.5 Testing during development")
    end = spec.index("## 9. Cost")
    text = re.sub(r"\s+", " ", spec[start:end].replace("`", "")).lower()
    ids = {r.id for r in R.ROWS}
    for phrase, rows in R.ITEMS_8_5:
        assert rows and set(rows) <= ids, phrase
        if "PB-26" not in phrase:
            assert phrase.lower() in text, phrase                 # the phrase is the spec's own wording
    assert len(R.ITEMS_8_5) >= 17


def test_the_owner_steps_are_rows_and_are_never_run():
    owner = [r for r in R.ROWS if r.kind == R.OWNER]
    text = " ".join(r.item.lower() for r in owner)
    assert "pb-26 section 10" in text and "dry run" in text and "first run" in text
    seen = []
    res = R.run_rows(R.ROWS, runner=lambda ids: seen.extend(ids) or green(ids))
    assert all(res[r.id]["status"] == "OWNER" for r in owner)
    assert not any(tid for r in owner for tid in r.tests) and set(seen) == set(ALL_TESTS)


def test_server_rows_point_at_the_srv_pipeline():
    for r in R.ROWS:
        if r.kind == R.SERVER:
            assert r.where == "PB-241-SRV" and not r.tests
    assert any(r.id == "M13" and r.kind == R.SERVER for r in R.ROWS)              # the restore drill


# ------------------------------------------------------------------------------------------------ exit code

def test_all_green_exits_zero(monkeypatch):
    monkeypatch.setattr(R, "ROWS", tuple(r for r in R.ROWS if r.kind != R.FOLLOWUP))   # F1 to F5: test_sx3_followup_rows.py
    rc, out = run()
    assert rc == 0 and "RESULT: GREEN" in out and "sx3.missing(): empty" in out
    for r in R.ROWS:
        assert r.id in out


def test_a_failing_test_exits_non_zero_and_names_it():
    victim = ALL_TESTS[3]
    rc, out = run(runner=lambda ids: {i: ("failed" if i == victim else "passed") for i in ids})
    assert rc == 1 and "FAIL" in out and victim.split("::")[-1] in out


def test_a_skipped_or_not_run_test_is_not_a_pass():
    victim = ALL_TESTS[0]
    for outcome in ("skipped", None):
        def runner(ids, o=outcome):
            got = green(ids)
            if o is None:
                got.pop(victim)
            else:
                got[victim] = o
            return got
        rc, out = run(runner=runner)
        assert rc == 1, outcome


def test_a_runner_that_returns_nothing_fails_every_app_row():
    rc, out = run(runner=lambda ids: {})
    assert rc == 1 and out.count(" FAIL ") == len(APP_ROWS)


def test_a_row_whose_test_is_gone_is_missing_and_not_run(tmp_path):
    (tmp_path / "spikes" / "m0" / "tests").mkdir(parents=True)
    f = tmp_path / "spikes" / "m0" / "tests" / "test_x.py"
    f.write_text("def test_there():\n    pass\n\nclass TestK:\n    def test_method(self):\n        pass\n")
    rows = (R.Row("X1", "8.5", "present", R.APP, ("spikes/m0/tests/test_x.py::test_there",
                                                  "spikes/m0/tests/test_x.py::test_method"), "fake server", "covered"),
            R.Row("X2", "8.5", "gone", R.APP, ("spikes/m0/tests/test_x.py::test_gone",), "fake server", "covered"),
            R.Row("X3", "8.5", "no file", R.APP, ("spikes/m0/tests/nope.py::test_a",), "fake server", "covered"),
            R.Row("X4", "8.5", "no test at all", R.APP, (), "fake server", "covered"))
    assert set(R.missing_tests(rows, tmp_path)) == {"X2", "X3", "X4"}
    ran = []
    res = R.run_rows(rows, runner=lambda ids: ran.extend(ids) or green(ids), root=tmp_path)
    assert res["X1"]["status"] == "PASS"
    assert [res[k]["status"] for k in ("X2", "X3", "X4")] == ["MISSING"] * 3
    assert sorted(ran) == ["spikes/m0/tests/test_x.py::test_method", "spikes/m0/tests/test_x.py::test_there"]


# ------------------------------------------------------------------------------------------- sx3.missing()

def test_a_non_empty_sx3_missing_fails():
    rc, out = run(missing=lambda: (True, ["objectstore", "clientguard"], ""))
    assert rc == 1 and "not empty: objectstore, clientguard" in out


def test_an_unreachable_sx3_missing_fails_and_is_not_read_as_empty():
    rc, out = run(missing=lambda: (False, [], "sx3.missing() could not be called: No module named pacenote_server"))
    assert rc == 1 and "sx3.missing(): FAIL" in out and "empty" not in out.split("sx3.missing()")[1]


def test_sx3_missing_is_called_from_a_server_checkout(tmp_path):
    src = tmp_path / "src" / "pacenote_server"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("")
    (src / "sx3.py").write_text("def missing():\n    return ['clientguard']\n")
    ok, lst, note = R.sx3_missing({R.SERVER_SRC_ENV: str(tmp_path / "src")})
    assert (ok, lst) == (True, ["clientguard"]), note
    (src / "sx3.py").write_text("def missing():\n    return []\n")
    assert R.sx3_missing({R.SERVER_SRC_ENV: str(tmp_path / "src")}) == (True, [], "")


def test_sx3_missing_that_cannot_be_imported_or_returns_junk_is_not_callable(tmp_path):
    ok, lst, note = R.sx3_missing({R.SERVER_SRC_ENV: str(tmp_path / "nowhere")})
    assert ok is False and lst == [] and "could not be called" in note
    src = tmp_path / "src" / "pacenote_server"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("")
    (src / "sx3.py").write_text("def missing():\n    return 'nothing'\n")
    ok, lst, note = R.sx3_missing({R.SERVER_SRC_ENV: str(tmp_path / "src")})
    assert ok is False                                         # a string is not a list of modules


# ------------------------------------------------------------------------------------------------- staging

ENV = {"PN_STAGING_URL": "https://staging.example.test", "PN_STAGING_TOKEN": "tok-secret-value",
       "PN_STAGING_PROJECT_ID": "proj-staging-synthetic", "PN_STAGING_QUOTA_TOKEN": "q-secret-value"}
VARIANT_ROWS = {"M02", "M03", "M05", "M12"}            # the rows whose requests go through SX3Api
LOCAL_ROWS = {"M01", "M04", "M07", "M10"}              # the app half sends no request
OPEN_ROWS = {"M06", "M08", "M09", "M11", "M14"}        # no variant, with the concrete reason


def test_the_rows_whose_tests_use_sx3api_have_staging_variants_that_exist():
    rows = {r.id: r for r in APP_ROWS}
    assert {i for i, r in rows.items() if r.staging_tests} == VARIANT_ROWS
    for i in VARIANT_ROWS:
        assert all("test_sx3_staging_pb241.py::test_staging_" in t for t in rows[i].staging_tests), i
        # the same body is also proved on every default run, over loopback HTTP
        assert any("test_sx3_staging_pb241.py::test_loopback_" in t for t in rows[i].tests), i
    assert R.missing_tests() == {}                              # staging tests are checked for existence too


def test_the_default_run_never_starts_a_staging_variant():
    seen = []
    R.run_rows(R.ROWS, runner=lambda ids: seen.extend(ids) or green(ids))
    assert seen and not any("::test_staging_" in i for i in seen)


def test_staging_without_its_environment_fails_by_variable_name_only():
    ran = []
    res = R.staging_results(R.ROWS, {}, runner=lambda ids: ran.extend(ids) or green(ids))
    assert ran == []                                            # nothing is started that could only skip
    for i in VARIANT_ROWS:
        assert res[i]["status"] == "MISSING" and all(n in res[i]["detail"] for n in R.STAGING_ENV), i
    env = {k: v for k, v in ENV.items() if k != R.QUOTA_ENV}
    res = R.staging_results(R.ROWS, env, runner=green)
    assert res["M12"]["status"] == "MISSING" and R.QUOTA_ENV in res["M12"]["detail"]
    assert res["M02"]["status"] == "PASS"


def test_every_app_row_has_a_staging_state_and_every_open_row_a_concrete_reason():
    ran = []
    res = R.staging_results(R.ROWS, ENV, runner=lambda ids: ran.extend(ids) or green(ids))
    assert set(res) == {r.id for r in APP_ROWS}                 # no app row is left out of the staging run
    assert {i for i, x in res.items() if x["status"] == "PASS"} == VARIANT_ROWS
    assert {i for i, x in res.items() if x["status"] == "LOCAL"} == LOCAL_ROWS
    assert {i for i, x in res.items() if x["status"] == "MISSING"} == OPEN_ROWS
    assert sorted(ran) == sorted(t for r in APP_ROWS for t in r.staging_tests)
    assert "graph-T11b" in res["M14"]["detail"]
    for i in OPEN_ROWS - {"M14"}:
        assert "no adapter from that port to SX3Api" in res[i]["detail"] and "tests/test_sx3_" in res[i]["detail"], i
    for r in APP_ROWS:
        assert r.staging_tests or r.staging_note, r.id
    # green on every other count, an open staging row still keeps the run red
    assert R.verdict({r.id: {"status": "PASS", "detail": ""} for r in R.ROWS}, True, [], res) == 1
    ok = {i: x for i, x in res.items() if i not in OPEN_ROWS}
    assert R.verdict({r.id: {"status": "PASS", "detail": ""} for r in R.ROWS}, True, [], ok) == 0


def test_a_skipped_or_failed_staging_variant_is_not_a_pass():
    victim = next(t for r in APP_ROWS if r.id == "M03" for t in r.staging_tests)
    for outcome in ("skipped", "failed", None):
        def runner(ids, o=outcome):
            got = green(ids)
            if o is None:
                got.pop(victim)
            else:
                got[victim] = o
            return got
        res = R.staging_results(R.ROWS, ENV, runner=runner)
        assert res["M03"]["status"] == "FAIL" and res["M02"]["status"] == "PASS", outcome


def test_the_old_no_staging_transport_claim_is_gone():
    text = Path(R.__file__).read_text(encoding="utf-8") + DOC.read_text(encoding="utf-8")
    assert "no staging transport" not in text and "UrllibTransport" in text


def test_staging_flag_runs_the_variants_and_stays_red_while_a_row_is_open(monkeypatch):
    monkeypatch.setattr(R, "ROWS", tuple(r for r in R.ROWS if r.kind != R.FOLLOWUP))   # F1 to F5: test_sx3_followup_rows.py
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    asked = []
    rc, out = run(["--staging"], runner=lambda ids: asked.extend(ids) or green(ids))
    assert rc == 1 and "STAGING-MISS" in out and "STAGING-PASS" in out
    assert any("::test_staging_m02_" in i for i in asked)
    rc2, out2 = run([])
    assert rc2 == 0 and "STAGING" not in out2                  # without the flag nothing about staging is asked


def test_no_address_or_credential_value_is_ever_printed(monkeypatch):
    url, tok = "https://staging-host.example.test/v1", "tok-9f8e7d6c5b4a-never-print"
    monkeypatch.setenv("PN_STAGING_URL", url)
    monkeypatch.setenv("PN_STAGING_TOKEN", tok)
    monkeypatch.setenv("PN_STAGING_PROJECT_ID", "proj-never-print")
    monkeypatch.setenv("PN_STAGING_QUOTA_TOKEN", "quota-never-print")
    for argv in (["--staging"], [], ["--list"], ["--markdown"]):
        _, out = run(argv)
        assert url not in out and tok not in out and "staging-host" not in out and "never-print" not in out
    rc, out = run(["--staging"], missing=lambda: (False, [], "sx3.missing() could not be called (ImportError)"))
    assert tok not in out


def test_a_foreign_error_message_of_sx3_missing_is_not_echoed(tmp_path):
    src = tmp_path / "src" / "pacenote_server"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("")
    (src / "sx3.py").write_text("def missing():\n    raise RuntimeError('db password hunter2-secret at /srv/x')\n")
    ok, lst, note = R.sx3_missing({R.SERVER_SRC_ENV: str(tmp_path / "src")})
    assert ok is False and "RuntimeError" in note
    assert "hunter2" not in note and "/srv/x" not in note


def test_the_table_shows_the_server_half_of_a_row():
    rc, out = run()
    for rid in ("M05", "M10", "M12"):
        assert "+SERVER" in out
    assert "PB-241-SRV" in out


# ------------------------------------------------------------------------------------------- the doc and cli

def test_the_doc_carries_the_tools_table_verbatim():
    assert DOC.is_file()
    text = DOC.read_text(encoding="utf-8")
    assert R.markdown() in text
    for r in R.ROWS:
        for tid in r.tests:
            assert tid in text


def test_the_doc_has_no_em_dash_and_no_secret_value():
    text = DOC.read_text(encoding="utf-8") + Path(R.__file__).read_text(encoding="utf-8")
    assert chr(0x2014) not in text
    assert not re.search(r"(?i)(token|secret|password)\s*[:=]\s*\S{12,}", text)


def test_list_and_markdown_do_not_run_anything():
    def boom(ids):
        raise AssertionError("must not run")
    rc, out = run(["--list"], runner=boom)
    assert rc == 0 and "M05" in out
    rc, out = run(["--markdown"], runner=boom)
    assert rc == 0 and out.strip() == R.markdown()


def test_the_junit_reader_maps_outcomes(tmp_path):
    eng = tmp_path / "spikes" / "m0"
    (eng / "tests").mkdir(parents=True)
    (eng / "tests" / "test_a.py").write_text("")
    xml = ('<testsuites><testsuite>'
           '<testcase classname="tests.test_a" name="test_ok"/>'
           '<testcase classname="tests.test_a" name="test_bad"><failure message="x"/></testcase>'
           '<testcase classname="tests.test_a" name="test_skip"><skipped/></testcase>'
           '<testcase classname="tests.test_a.TestK" name="test_m[1]"/>'
           '<testcase classname="tests.test_a.TestK" name="test_m[2]"><error/></testcase>'
           '</testsuite></testsuites>')

    class P:
        returncode = 0

    def fake_run(cmd, **kw):
        arg = next(a for a in cmd if a.startswith("--junitxml="))
        Path(arg.split("=", 1)[1]).write_text(xml)
        return P()
    import subprocess
    real = subprocess.run
    subprocess.run = fake_run
    try:
        got = R.pytest_runner(["spikes/m0/tests/test_a.py::test_ok"], engine=eng, root=tmp_path)
    finally:
        subprocess.run = real
    p = "spikes/m0/tests/test_a.py::"
    assert got == {p + "test_ok": "passed", p + "test_bad": "failed", p + "test_skip": "skipped", p + "test_m": "failed"}
