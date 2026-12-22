"""PB-316 (6): the repeat counter over a synthetic tips log (names are made up: Mike, Emily)."""
import json
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "tips_repeat_count.py"
sys.path.insert(0, str(TOOL.parent))

import tips_repeat_count as T  # noqa: E402


def tip(uid, at, gist, topic):
    return {"schema_version": 1, "engine": "app", "kind": "tip", "level": "orange", "uid": uid, "t": at, "at": at,
            "gist": gist, "topic": topic}


LOG = [
    tip("a", "10:00:00", "Mike asks: when does the Boxwell export ship to the warehouse team?", "Boxwell export"),
    tip("b", "10:01:00", "Emily asks: how many reviewers sign the budget estimate?", "budget reviewers"),
    # the same point again, in the same words: a repeat of "a"
    tip("c", "10:02:00", "Mike asks: when does the Boxwell export ship to the warehouse team now?", "Boxwell export"),
    # a card that a later one replaced: the engine writes the retract, then the new card
    tip("d", "10:03:00", "Emily asks: which region gets the pilot rollout first?", "pilot rollout"),
    {"schema_version": 1, "engine": "app", "kind": "retract", "uid": "d", "replaced_by": "e"},
    tip("e", "10:03:20", "Emily asks: which region gets the pilot rollout first, and when?", "pilot rollout"),
    # a distinct answer far later: not a repeat
    tip("f", "10:20:00", "Mike asks: who signs the security questionnaire for Boxwell?", "security questionnaire"),
]


def test_the_log_counts_one_repeat_and_folds_the_replaced_card():
    r = T.count(LOG, keep=["10:00:00", "10:20:00", "10:03:00"])
    assert r["cards"] == 5                       # a, b, c, e, f: d was retracted, e took its place
    assert r["repeats"] == 1 and r["repeat_pairs"][0][1] == "10:00:00"
    assert r["retracted"] == 1 and r["replaced"] == 1
    assert r["keep_lost"] == []                  # the replaced card is updated by "e", not lost


def test_a_uid_written_again_after_its_retract_is_shown_again():
    rows = [tip("a", "10:00:00", "Mike asks: when does the Boxwell export ship?", "export"),
            {"kind": "retract", "uid": "a"}, tip("a", "10:05:00", "Mike asks: when does the Boxwell export ship?", "export")]
    assert T.count(rows)["cards"] == 1


def test_a_distinct_answer_is_never_counted_as_a_repeat():
    r = T.count([r for r in LOG if r.get("uid") in ("a", "b", "f")])
    assert r["repeats"] == 0 and r["cards"] == 3


def test_the_script_prints_numbers_only_and_the_target(tmp_path):
    log = tmp_path / "demo-call.app.tips.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in LOG) + "\nnot json\n", encoding="utf-8")
    out = subprocess.run([sys.executable, str(TOOL), str(log), "--target", "10"], capture_output=True, text=True, check=True).stdout
    assert "cards 5" in out and "repeats 1" in out and "TOTAL:" in out and "over target" in out   # 1 of 5 = 22 per 110
    assert "Boxwell" not in out and "Mike" not in out
    js = json.loads(subprocess.run([sys.executable, str(TOOL), str(log), "--json"], capture_output=True, text=True, check=True).stdout)
    assert js["total"]["repeats"] == 1 and js["total"]["within_target"] is False
    # the keep file of tip_replay is keyed by the call stem "demo-call.app"
    keep = tmp_path / "keep.json"
    keep.write_text(json.dumps({"demo-call.app": ["10:00:00", "10:03:00", "10:20:00"]}), encoding="utf-8")
    js = json.loads(subprocess.run([sys.executable, str(TOOL), str(log), "--keep", str(keep), "--json"],
                                   capture_output=True, text=True, check=True).stdout)
    assert js["logs"][0]["keep"] == 3 and js["total"]["keep_lost"] == 0
    other = tmp_path / "keep2.json"
    other.write_text(json.dumps({"someone-else": ["10:00:00"]}), encoding="utf-8")
    bad = subprocess.run([sys.executable, str(TOOL), str(log), "--keep", str(other)], capture_output=True, text=True, check=True)
    assert "warning: --keep has no entry" in bad.stderr
