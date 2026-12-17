"""PB-95 (CQ6): judge calibration. The golden set (G0 team labels and the owner's labels), the agreement report per judge
model and rubric version, correction offsets only from enough owner scores, and the recalibration rule (the rubric
fingerprint). FakeProvider answers here are test data, never calibration numbers."""
import copy
import json

import pytest

from livetips_m0 import judge_calibration as jc
from livetips_m0 import quality_judge as qj
from livetips_m0.providers import FakeProvider
from livetips_m0.transcript import hms_to_s

RULES = jc.load_rules()


def _ans(useful, timely=True):
    return json.dumps({"useful": useful, "timely": timely, "correct": "unknown", "concrete": True, "redundant": False,
                       "reason_code": "good" if useful >= 4 else "generic", "reason": "test"})


# --- golden set: G0 -----------------------------------------------------------------------------------------------------

def test_g0_golden_set_is_valid_and_spreads_the_scale():
    items = jc.g0_items()
    assert len(items) == 17
    assert len({i["id"] for i in items}) == len(items)
    assert {i["label"]["useful"] for i in items} == {1, 2, 3, 4, 5}
    assert {i["label"]["timely"] for i in items} == {True, False}
    for i in items:
        assert i["source"] == "g0" and i["labeller"] == "team"          # never presented as owner labels
        assert i["kind"] in RULES["judge"]["judged_kinds"]
        assert i["label"]["reason"] in RULES["rubric"]["reasons"]
        assert (i["label"]["useful"] >= 4) == (i["label"]["reason"] == "good")
        assert hms_to_s(i["src"]) <= hms_to_s(i["at"])


def test_g0_hints_sit_on_their_call_and_the_window_shows_the_trigger():
    for i in jc.g0_items():
        lines = jc.load_call(jc.Path(i["md"]), i["me_label"])
        assert any(l.speaker == "me" for l in lines)                     # the PM (David) is recognised
        u = qj.tip_user(lines, {"src_s": hms_to_s(i["src"]), "at_s": hms_to_s(i["at"]), "gist": i["gist"],
                                "phrase": i["phrase"], "items": []})
        assert "<-- trigger line" in u, i["id"]


# --- golden set: the owner's labels -------------------------------------------------------------------------------------

def _owner_call(tmp_path):
    md = tmp_path / "2026-11-26-1000-weekly.app.md"
    md.write_text("# Live transcript\n\n[10:00:00] Mike (en): When is go-live?\n[10:00:20] Me (en): December 8.\n",
                  encoding="utf-8")
    tips = [{"kind": "answer", "uid": "a1", "src": "10:00:00", "at": "10:00:05", "gist": "Go-live is December 8."},
            {"kind": "tip", "uid": "a2", "src": "10:00:00", "at": "10:00:30", "gist": "Ask about the budget."},
            {"kind": "agenda", "uid": "a3", "src": "10:00:00", "at": "10:00:01", "gist": "Agenda: status, budget."},
            {"kind": "tip", "uid": "a4", "src": "10:00:00", "at": "10:00:02", "gist": "Retracted tip."},
            {"kind": "retract", "uid": "a4"}]
    (tmp_path / "2026-11-26-1000-weekly.app.tips.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tips), encoding="utf-8")
    return md


def test_owner_ratings_and_manual_labels_join_the_golden_set(tmp_path):
    md = _owner_call(tmp_path)
    stem = str(md)[:-3]
    edits = tmp_path / "edits.jsonl"
    rows = [{"kind": "tip_rating", "file": stem, "verdict": "partly", "key": "c1|10:00:05|Go-live is December 8."},
            {"kind": "tip_rating", "file": stem, "verdict": "used", "key": "c1|10:00:05|Go-live is December 8."},
            {"kind": "tip_rating", "file": stem, "verdict": "not_useful", "reasons": ["late"],
             "key": "c2|10:00:30|Ask about the budget."},
            {"kind": "tip_rating", "file": stem, "verdict": "used", "key": "c3|10:00:40|A tip that is not in the file"},
            {"kind": "tip_rating", "file": stem, "verdict": "used", "key": "c4|10:00:01|Agenda: status, budget."},
            {"kind": "tip_rating", "file": stem, "verdict": "not_useful", "key": "c5|10:00:02|Retracted tip."},
            {"kind": "brief_edit", "file": stem}]
    edits.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    labels = tmp_path / "labels.jsonl"
    labels.write_text(json.dumps({"md": str(md), "uid": "a1", "useful": 5, "timely": True}) + "\n" +
                      json.dumps({"md": str(tmp_path / "gone.md"), "uid": "x", "useful": 2}) + "\n", encoding="utf-8")
    items, missing = jc.owner_items(edits, labels)
    assert missing == 4              # the unknown tip, the agenda card, the retracted tip, the unknown call
    assert len(items) == 2
    by = {i["id"].split(":")[-1]: i for i in items}
    assert by["a1"]["label"] == {"rated": "used", "useful": 5, "timely": True}   # the last rating wins
    assert by["a2"]["label"] == {"rated": "not_useful", "timely": False}         # late reason: not timely
    assert all(i["source"] == "owner" and i["labeller"] == "owner" for i in items)


def test_no_owner_labels_gives_an_empty_owner_set(tmp_path):
    assert jc.owner_items(tmp_path / "none.jsonl", None) == ([], 0)


# --- agreement per judge model and rubric version ------------------------------------------------------------------------

def test_run_uses_the_product_judge_prompt_and_parser():
    items = jc.g0_items()[:3]
    fp = FakeProvider(lambda m, u: _ans(5))
    res = jc.run(items, fp, "claude-haiku-5-5", RULES)
    assert len(fp.calls) == 3 and all(c["model"] == "claude-haiku-5-5" for c in fp.calls)
    assert all("TRANSCRIPT (trigger line marked" in c["user"] for c in fp.calls)   # quality_judge.tip_user
    assert res["meta"]["rubric"] == RULES["rubric"]["version"]
    assert res["meta"]["fingerprint"] == jc.rubric_fingerprint(RULES)
    assert all(r["useful"] == 5 for r in res["results"])


def test_agreement_exact_within_one_band_timely_and_errors():
    items = [{"id": str(k), "source": "g0", "label": {"useful": h, "timely": t, "rated": jc.band(h)}}
             for k, (h, t) in enumerate([(5, True), (3, False), (1, True), (2, True)])]
    results = [{"id": "0", "useful": 5, "timely": True}, {"id": "1", "useful": 4, "timely": True},
               {"id": "2", "useful": 3, "timely": True}, {"id": "3", "error": "unparsable"}]
    s = jc.agreement(items, results)
    assert (s["scored"], s["errors"], s["n_useful"]) == (3, 1, 3)
    assert s["exact_pct"] == 33.3 and s["within1_pct"] == 66.7
    assert s["band_pct"] == 33.3 and s["timely_pct"] == 66.7
    assert s["bias"] == 1.0


def test_report_per_model_and_rubric_marks_stale_and_not_run():
    items = jc.g0_items()
    good = jc.run(items, FakeProvider(lambda m, u: _ans(4)), "claude-sonnet-5-5", RULES)
    old = copy.deepcopy(good)
    old["meta"].update(model="gpt-6.1-sol", rubric="v1", fingerprint="0000000000000000")
    rep = jc.report(items, [good, old], RULES)
    assert [r["model"] for r in rep["runs"]] == ["claude-sonnet-5-5", "gpt-6.1-sol"]
    assert [r["stale"] for r in rep["runs"]] == [False, True]
    assert rep["runs"][0]["sources"]["g0"]["n_useful"] == 17
    md = jc.markdown(rep, RULES["calibration"]["models"])
    assert "| claude-haiku-5-5 | all | not run |" in md and "| codex/default | all | not run |" in md
    assert "gpt-6.1-sol (stale)" in md and "team labels: no factor" in md
    real = copy.deepcopy(good)
    real["meta"].update(model="gpt-6.1-sol-2026-10", requested_model="gpt-6.1-sol")
    md = jc.markdown(jc.report(items, [real], RULES), RULES["calibration"]["models"])
    assert "gpt-6.1-sol | all | not run" not in md                     # counted under the id it was asked with


# --- correction factors -----------------------------------------------------------------------------------------------

def test_correction_only_from_enough_owner_scores():
    n = RULES["calibration"]["min_owner_scores"]
    assert jc.correction({"n_useful": n - 1, "bias": 0.8}, n)["offset"] is None
    c = jc.correction({"n_useful": n, "bias": 0.8}, n)
    assert c["offset"] == -0.8 and "-0.80" in c["note"]
    items = jc.g0_items()
    rep = jc.report(items, [jc.run(items, FakeProvider(lambda m, u: _ans(5)), "m", RULES)], RULES)
    assert rep["runs"][0]["correction"]["offset"] is None                # team labels never make a factor


# --- the owner's binary labels (synthetic) -----------------------------------------------------------------------------

def _binary_set():
    labels = {"by": "owner", "labels": [
        {"n": 1, "owner": "+", "late": False, "comment": ""}, {"n": 2, "owner": "+", "late": False, "comment": ""},
        {"n": 3, "owner": "+", "late": True, "comment": ""}, {"n": 4, "owner": "-", "late": False, "comment": ""},
        {"n": 5, "owner": "-", "late": False, "comment": ""}, {"n": 6, "owner": "+", "late": False, "comment": ""},
        {"n": 7, "owner": "?", "late": False, "comment": ""}, {"n": 9, "owner": "+", "late": False, "comment": ""}]}
    key = [{"n": 1, "day": "2026-01-05", "judge": 5, "timely": True}, {"n": 2, "day": "2026-01-05", "judge": 2, "timely": False},
           {"n": 3, "day": "2026-01-06", "judge": 4, "timely": False}, {"n": 4, "day": "2026-01-06", "judge": 1, "timely": True},
           {"n": 5, "day": "2026-01-06", "judge": 4, "timely": True}, {"n": 6, "day": "2026-01-07", "judge": None, "timely": None},
           {"n": 7, "day": "2026-01-07", "judge": 3, "timely": True}, {"n": 8, "day": "2026-01-07", "judge": 3, "timely": True}]
    return labels, key


def test_useful_threshold_is_the_bottom_of_the_used_band():
    assert jc.useful_threshold(RULES) == min(RULES["calibration"]["bands"]["used"]) == 4


def test_binary_loader_joins_by_n_and_counts_what_it_skips():
    labels, key = _binary_set()
    rows, skipped = jc.binary_items(labels, key)
    assert [r["n"] for r in rows] == [1, 2, 3, 4, 5, 6]
    assert skipped == {"bad_mark": 1, "no_key": 1, "no_label": 1, "excluded": 0}   # n7 mark, n9 key, n8 label
    assert rows[5]["judge"] is None and rows[2]["late"] is True
    rows, skipped = jc.binary_items(labels, key, exclude={2})
    assert 2 not in [r["n"] for r in rows] and skipped["excluded"] == 1


def test_binary_agreement_with_plus_minus_and_late():
    rows, _ = jc.binary_items(*_binary_set())
    s = jc.binary_agreement(rows, 4)
    assert (s["labels"], s["judged"], s["unjudged"]) == (6, 5, 1)
    assert (s["n_plus"], s["n_minus"], s["n_late"]) == (3, 2, 1)
    assert s["plus_useful_pct"] == 66.7 and s["plus_partly_pct"] == 66.7     # n1 (5) and n3 (4) of 3
    assert s["plus_dist"] == {1: 0, 2: 1, 3: 0, 4: 1, 5: 1} and s["plus_mean"] == 3.67
    assert s["minus_low_pct"] == 50.0                                         # n4 (1) yes, n5 (4) no
    assert s["timely_pct"] == 80.0 and s["n_timely"] == 5                     # n2 judge late, owner in place
    assert s["late_caught_pct"] == 100.0
    assert s["limits"] == []


def test_an_all_plus_set_says_what_it_cannot_measure():
    rows = [{"n": k, "day": "d", "kind": "tip", "owner": "+", "late": False, "judge": j, "judge_timely": t}
            for k, (j, t) in enumerate([(2, True), (4, False), (1, True)])]
    s = jc.binary_agreement(rows, 4)
    assert s["minus_low_pct"] is None and s["late_caught_pct"] is None
    assert any("'-'" in x for x in s["limits"]) and any("'late'" in x for x in s["limits"])
    assert s["plus_useful_pct"] == 33.3 and s["timely_pct"] == 66.7
    md = jc.binary_markdown(jc.binary_report(rows, 4))
    assert "| all | 3 | 3 | 0 | 0 | 33.3% (n=3) |" in md and "n/a (n=0)" in md and "Limit: no owner '-'" in md


def test_binary_labels_never_make_a_correction():
    rows, _ = jc.binary_items(*_binary_set())
    s = jc.binary_agreement(rows, 4)
    assert "n_useful" not in s and "bias" not in s                            # nothing correction() could read


def test_cli_binary(tmp_path, capsys):
    labels, key = _binary_set()
    lp, kp = tmp_path / "labels.json", tmp_path / "key.json"
    lp.write_text(json.dumps(labels), encoding="utf-8")
    kp.write_text(json.dumps(key), encoding="utf-8")
    assert jc.main(["binary", "--labels", str(lp), "--key", str(kp), "--exclude", "5"]) == 0
    out = capsys.readouterr().out
    assert "| 2026-01-05 | 2 | 2 | 0 | 0 | 50.0% (n=2) |" in out and "1 excluded" in out


def test_bands_match_rules():
    b = RULES["calibration"]["bands"]
    for verdict, scores in b.items():
        assert all(jc.band(s) == verdict for s in scores)
    assert sorted(s for v in b.values() for s in v) == [1, 2, 3, 4, 5]


# --- the recalibration rule ---------------------------------------------------------------------------------------------

def test_current_rubric_fingerprint_is_recorded_for_its_version():
    """Fails when the rubric changed without a version bump and a new row in calibration.fingerprints."""
    assert jc.check(RULES) is None, jc.check(RULES)


@pytest.mark.parametrize("change", ["prompt", "rubric", "window", "window_code"])
def test_a_rubric_change_needs_a_new_version(monkeypatch, change):
    r = copy.deepcopy(RULES)
    if change == "prompt":
        monkeypatch.setattr(jc, "SYSTEM_V2", jc.SYSTEM_V2 + "\nBe strict.")
    elif change == "rubric":
        r["rubric"]["reasons"] = r["rubric"]["reasons"] + ["vague"]
    elif change == "window":
        r["judge"]["window_before_s"] = 120
    else:                                              # judge.window cuts the transcript with its own numbers
        def window(lines, src_s, shown_s):
            return ""
        monkeypatch.setattr(jc._judge, "window", window)
    msg = jc.check(r)
    assert msg and "bump rubric.version" in msg
    r["rubric"]["version"] = "v3"
    r["calibration"]["fingerprints"]["v3"] = jc.rubric_fingerprint(r)
    assert jc.check(r) is None


def test_version_bump_alone_with_the_old_fingerprint_is_refused():
    r = copy.deepcopy(RULES)
    r["rubric"]["version"] = "v3"
    assert "another rubric version" in jc.check(r)


def test_cli_run_pins_one_route(tmp_path, monkeypatch):
    out = tmp_path / "golden.jsonl"
    jc.main(["golden", "--out", str(out)])
    seen = {}

    def fake_from_env(job=None, timeout=120.0, background=False):
        seen.update({k: jc.os.environ.get(k) for k in ("LT_AI_AUTO", "LT_LOCAL_FALLBACK", "LT_AI_CHAIN")}, job=job)
        return FakeProvider(lambda m, u: _ans(4))
    monkeypatch.delenv("LT_AI_ROUTE", raising=False)
    assert jc.main(["run", "--golden", str(out), "--model", "m", "--out", str(tmp_path / "r.json")]) == 2   # no route
    monkeypatch.setenv("LT_AI_ROUTE", "local")
    assert jc.main(["run", "--golden", str(out), "--model", "m", "--out", str(tmp_path / "r.json")]) == 2
    monkeypatch.setenv("LT_AI_ROUTE", "api")
    monkeypatch.setenv("LT_AI_AUTO", "1")
    monkeypatch.setenv("LT_AI_CHAIN", "api,openai,local")
    monkeypatch.setenv("LT_LOCAL_FALLBACK", "1")
    monkeypatch.setenv("LT_GEMINI_FALLBACK", "1")
    monkeypatch.setattr("livetips_m0.routing.provider_from_env", fake_from_env)
    assert jc.main(["run", "--golden", str(out), "--source", "g0", "--model", "m", "--out", str(tmp_path / "r.json")]) == 0
    assert seen == {"LT_AI_AUTO": "0", "LT_LOCAL_FALLBACK": "0", "LT_AI_CHAIN": "api", "job": "after"}
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["meta"]["route"] == "api"


def test_an_answer_from_another_route_is_an_error_row():
    class Switched(FakeProvider):
        def complete(self, **kw):
            c = super().complete(**kw)
            c.route = "openai"
            return c
    res = jc.run(jc.g0_items()[:2], Switched(lambda m, u: _ans(5)), "claude-sonnet-5-5", RULES, route="api")
    assert [r.get("error") for r in res["results"]] == ["route_mismatch", "route_mismatch"]


def test_cli_golden_and_report(tmp_path, capsys):
    out = tmp_path / "golden.jsonl"
    assert jc.main(["golden", "--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["by_source"] == {"g0": 17, "owner": 0}
    rp = tmp_path / "run.json"
    assert jc.main(["run", "--golden", str(out), "--model", "fake-judge", "--out", str(rp)],
                   provider=FakeProvider(lambda m, u: _ans(3, False))) == 0
    capsys.readouterr()
    assert jc.main(["report", "--golden", str(out), "--runs", str(rp)]) == 0
    assert "| fake-judge | g0 | 17 (0 errors) |" in capsys.readouterr().out
    assert jc.main(["check"]) == 0
