"""PB-336: a call analysis says which limit the call missed with the measured value, and by hand only the duration
limit stops a run (the own-lines limit stops the automatic run only; thin_evidence still applies). Own lines are the
microphone label's lines, whatever was done to the speakers afterwards."""
import json

from livetips_m0 import call_analysis_run as J


def shape(tmp_path, lines, seconds, every, me="Me", other="Other [S1]"):
    folder = tmp_path / "live" / "2026-12-22-sync"
    folder.mkdir(parents=True, exist_ok=True)
    md = folder / "2026-12-22-1759-sync.app.md"
    rows = ["# Live transcript: Sync", ""]
    for i in range(lines):
        s = i * seconds // (lines - 1)
        t = "%02d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)
        if i % every == 0:
            rows.append("[%s] %s (en): My line %d about the plan." % (t, me, i))
        else:
            rows.append("[%s] %s (en): Answer %d from the other side." % (t, other, i))
    md.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")
    return md


def answer():
    return json.dumps({"criteria": [{"criterion": "goal", "level": 2, "explanation": "Said first.",
                                     "evidence": [{"quote": "My line 0 about the plan", "t": "00:00:00"}], "better": ""}],
                       "summary": "A sync.", "went_well": ["goal"], "next_time": []})


def test_the_two_shapes_8_7_minutes_with_69_lines_and_6_7_minutes_with_71(tmp_path):
    a = shape(tmp_path / "a", 69, 522, 10)       # 7 own lines
    b = shape(tmp_path / "b", 71, 402, 6)        # 12 own lines
    fa, fb = J.facts(J.parse(a)), J.facts(J.parse(b))
    assert (fa["duration_s"], fa["own_lines"], fa["limits"]["reason"], fa["too_short"]) == (522, 7, "own_lines", False)
    assert fa["limits"]["minutes"] == 8.7 and fa["limits"]["min_own_lines"] == 10 and fa["limits"]["min_minutes"] == 3
    assert (fb["duration_s"], fb["own_lines"], fb["limits"]["reason"]) == (402, 12, None) and fb["limits"]["minutes"] == 6.7
    assert J.view(a)["limits"]["reason"] == "own_lines" and not J.view(a)["too_short"], "the page can offer the click"
    asked = []

    def ask(system, user):
        asked.append(user)
        return {"ok": True, "text": answer(), "model": "m", "route": "code", "usd": 0}

    v = J.run(a, ask=ask, route="code")
    assert v["ok"] and v["code"] == "ok" and len(asked) == 1, "by hand the own-lines limit does not stop it"
    assert v["runs"][0]["state"] != "too_short"
    assert J.run(b, ask=ask, route="code")["code"] == "ok"


def test_the_minutes_are_cut_to_a_tenth_as_the_mac_writes_them(tmp_path):
    """CallAnalysisSection.limitNote: (seconds / 6).rounded(.down) / 10, so 89 s is 1.4 min and never a rounded 1.5."""
    c = shape(tmp_path, 40, 89, 2)
    assert J.facts(J.parse(c))["limits"]["minutes"] == 1.4


def test_by_hand_the_duration_limit_still_stops_and_says_the_measured_values(tmp_path):
    c = shape(tmp_path, 40, 100, 2)              # 100 s: 1.6 minutes as the Mac cuts them (not rounded to 1.7), 20 own lines
    r = J.run(c, ask=lambda s, u: (_ for _ in ()).throw(AssertionError("asked")), route="code")
    assert r["code"] == "too_short" and r["limits"]["reason"] == "duration" and r["limits"]["minutes"] == 1.6


def test_by_hand_a_call_with_few_own_lines_is_scored_by_the_usual_rules_not_too_short(tmp_path):
    a = shape(tmp_path, 69, 522, 10)
    v = J.run(a, ask=lambda s, u: {"ok": True, "text": answer(), "route": "code"}, route="code")
    assert v["ok"] and v["runs"][0]["state"] in ("thin_evidence", "scored"), "thin_evidence still applies, too_short does not"


def test_own_lines_survive_renames_merges_unrecognized_voices_and_the_other_label(tmp_path):
    md = shape(tmp_path, 69, 522, 10, other="Other [S3]")
    assert J.facts(J.parse(md))["own_lines"] == 7
    side = J.call_layout.sidecar_of(str(md), ".speakers.json")
    side.parent.mkdir(parents=True, exist_ok=True)
    side.write_text(json.dumps({"clusters": {"S2": {"name": "Mike"}, "S3": {"name": "Emily"}}, "merged": {"S3": "S2"},
                                "overrides": {}}), encoding="utf-8")
    assert J.facts(J.parse(md))["own_lines"] == 7, "a rename and a merge change no count"
    assert J.facts(J.parse(shape(tmp_path / "u", 69, 522, 10, me="Я")))["own_lines"] == 7
    side.write_text(json.dumps({"overrides": {"00:00:00": "S2", "00:01:16": "S2"}}), encoding="utf-8")
    assert J.facts(J.parse(md))["own_lines"] == 5, "lines moved to another speaker are not the person's"
    side.write_text("not json", encoding="utf-8")
    assert J.facts(J.parse(md))["own_lines"] == 7, "an unreadable speakers file changes nothing"


def test_the_automatic_run_still_stops_on_few_own_lines(tmp_path):
    a = shape(tmp_path, 69, 522, 10)             # 7 own lines: a click runs, the run after the call does not
    r = J.run(a, ask=lambda s, u: (_ for _ in ()).throw(AssertionError("asked")), route="code", trigger="auto")
    assert r["code"] == "too_short" and r["limits"]["reason"] == "own_lines" and not J.runs_path(a).exists()
