"""PB-284 (SX3 F6): the release matrix has an end-to-end row per follow-up F1 to F5 and blocks while any is open."""
import io
import re

import sx3_release_matrix as R

FOLLOWUPS = {"F1": "PB-279", "F2": "PB-280", "F3": "PB-281", "F4": "PB-282", "F5": "PB-283"}


def green(ids):
    return {i: "passed" for i in ids}


def run(argv=(), runner=green, missing=lambda: (True, [], "")):
    buf = io.StringIO()
    rc = R.main(list(argv), runner=runner, missing_fn=missing, out=buf)
    return rc, buf.getvalue()


def test_every_followup_has_an_end_to_end_row():
    rows = {r.id: r for r in R.ROWS if r.kind == R.FOLLOWUP}
    assert set(rows) == set(FOLLOWUPS)
    for rid, pb in FOLLOWUPS.items():
        assert pb in rows[rid].item and len(rows[rid].tests) <= 1, rid
        assert "end-to-end" in rows[rid].item.lower()


def test_an_open_followup_blocks_the_switch_release_even_when_all_else_is_green():
    rc, out = run()
    open_ids = [rid for rid in FOLLOWUPS if re.search(r"(?m)^%s\s+OPEN" % rid, out)]
    failed_ids = [rid for rid in FOLLOWUPS if re.search(r"(?m)^%s\s+FAIL" % rid, out)]
    if open_ids or failed_ids:                      # the rule: the release is blocked while any follow-up is not proved
        assert rc == 1 and "NOT GREEN" in out
    else:
        assert rc == 0 and "RESULT: GREEN" in out


def test_a_row_without_a_registered_test_is_open_not_green():
    row = R.Row("F8", "x", "F8 PB-998: end-to-end", R.FOLLOWUP, (), "fake server", "open")
    got = R.run_rows([row], runner=green)["F8"]
    assert got["status"] == "OPEN" and "no test registered" in got["detail"]


def test_followup_rows_pass_only_when_their_test_exists_and_passes(tmp_path):
    f = tmp_path / "t.py"
    f.write_text("def test_e2e():\n    pass\n")
    row = R.Row("F9", "x", "F9 PB-999: end-to-end", R.FOLLOWUP, ("t.py::test_e2e",), "fake server", "open")
    assert R.run_rows([row], runner=green, root=tmp_path)["F9"]["status"] == "PASS"
    failed = R.run_rows([row], runner=lambda ids: dict.fromkeys(ids, "failed"), root=tmp_path)
    assert failed["F9"]["status"] == "FAIL"
    assert R.run_rows([row], runner=lambda ids: {}, root=tmp_path / "none")["F9"]["status"] == "OPEN"


def test_green_again_only_when_every_followup_row_passes():
    res = {r.id: {"status": "PASS", "detail": ""} for r in R.ROWS if r.kind in (R.APP, R.FOLLOWUP)}
    assert R.verdict(res, True, []) == 0
    res["F3"] = {"status": "OPEN", "detail": ""}
    assert R.verdict(res, True, []) == 1
