"""W15 (parity C13): the Mac's call analysis job in the core (one run, the runs file, the monthly cap, the window)."""
import datetime as dt
import json

from livetips_m0 import call_analysis_run as J

KEYS = ["goal", "agenda", "everyone_heard", "decisions", "tasks", "open_questions", "recap"]


def transcript(tmp_path, n=24):
    folder = tmp_path / "live" / "2026-12-20-weekly-sync"
    folder.mkdir(parents=True)
    md = folder / "2026-12-20-1000-weekly-sync.app.md"
    rows = ["# Live transcript: Weekly sync", ""]
    for i in range(n):
        t = "10:%02d:%02d" % (i // 2, (i % 2) * 30)
        rows.append("[%s] Я (en): Our goal today is to agree the release plan, point %d." % (t, i) if i % 2 == 0
                    else "[%s] Співрозмовник (en): Mike will send the plan on Friday, point %d." % (t, i))
    md.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")
    return md


def answer(quote="Our goal today is to agree the release plan", t_level=2):
    return json.dumps({"criteria": [{"criterion": "goal", "level": t_level, "explanation": "The goal was said first.",
                                     "evidence": [{"quote": quote, "t": "10:00:00"}], "better": ""},
                                    {"criterion": "tasks", "level": 0, "explanation": "No owner.", "evidence": [], "better": "Who sends it?"}],
                       "summary": "A short sync.", "went_well": ["goal"], "next_time": ["tasks"]})


def test_a_run_is_stored_in_front_with_the_personal_preset(tmp_path):
    md = transcript(tmp_path)
    asked = []

    def ask(system, user):
        asked.append(user)
        return {"ok": True, "text": answer(), "model": "claude-sonnet-5-5", "route": "api", "usd": 0.03}

    now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
    v = J.run(md, state=tmp_path / "state", ask=ask, now=now, route="api")
    assert v["ok"] and v["code"] == "ok" and len(asked) == 1 and "Standard: Regular" in asked[0]
    r = v["runs"][0]
    assert r["preset"] == "regular" and not r["for_me_only"] and r["went_well"] == ["Clear goal at the start"] and r["summary"] == "A short sync."
    assert [c["criterion"] for c in r["criteria"]] == KEYS and r["criteria"][0]["level"] == 2
    stored = json.loads(J.runs_path(md).read_text(encoding="utf-8"))
    assert stored["version"] == 1 and stored["runs"][0]["preset_source"] == "personal"
    assert json.loads((tmp_path / "state" / "call-analysis-spend.json").read_text())["usd"] == 0.03
    first = J.preset_of(J.presets(), "project")["criteria"][0]["key"]
    other = json.dumps({"criteria": [{"criterion": first, "level": 0, "explanation": "Not yet.", "evidence": [], "better": ""}],
                        "summary": "", "went_well": [], "next_time": []})
    v = J.run(md, preset="project", state=tmp_path / "state", ask=lambda s, u: {"ok": True, "text": other, "route": "api"}, now=now, route="api")
    assert [x["preset"] for x in v["runs"]] == ["project", "regular"] and v["runs"][0]["for_me_only"], "another preset is For me only"


def test_no_request_for_a_short_call_or_over_the_cap_and_one_retry(tmp_path):
    never = lambda s, u: (_ for _ in ()).throw(AssertionError("asked"))  # noqa: E731
    assert J.run(transcript(tmp_path, n=6), ask=never)["code"] == "too_short"
    md = transcript(tmp_path / "b")
    st = tmp_path / "state"
    st.mkdir()
    (st / "call-analysis-spend.json").write_text(json.dumps({"month": "2026-12", "usd": 2.0}), encoding="utf-8")
    now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
    assert J.run(md, state=st, ask=never, now=now, route="api")["code"] == "month_cap"
    texts = iter(["not json", answer()])
    v = J.run(md, state=st, ask=lambda s, u: {"ok": True, "text": next(texts), "route": "code"}, now=now, route="code")
    assert v["code"] == "ok", "Claude Code has no spend, and a malformed answer is asked again once"
    bad = iter(["no", "still no"])
    assert J.run(md, ask=lambda s, u: {"ok": True, "text": next(bad), "route": "code"}, route="code")["code"] == "invalid_answer"
    assert J.run(md, ask=lambda s, u: {"ok": False, "error": "401 invalid x-api-key"}, route="code")["code"] == "key_rejected"
    # C13: Sales takes its method's criteria now; without them it makes no request (test_call_analysis_team_win)
    assert J.run(md, preset="sales", ask=never, method_key="general", method=[{"key": "", "name": ""}])["code"] == "no_method_criteria"


def test_the_runs_file_keeps_five_and_an_unreadable_one_is_never_replaced(tmp_path):
    md = transcript(tmp_path)
    for i in range(7):
        J.run(md, ask=lambda s, u: {"ok": True, "text": answer(), "route": "code"}, route="code")
    assert len(json.loads(J.runs_path(md).read_text(encoding="utf-8"))["runs"]) == 5
    J.runs_path(md).write_text('{"version": 2, "runs": []}', encoding="utf-8")
    assert J.run(md, ask=lambda s, u: {"ok": True, "text": answer(), "route": "code"}, route="code")["code"] == "unreadable"
    assert J.view(md)["unreadable"] and J.runs_path(md).read_text(encoding="utf-8") == '{"version": 2, "runs": []}'


def test_a_long_call_is_cut_to_the_cap_by_the_window():
    lines = [{"t": "10:%02d:%02d" % (i // 60, i % 60), "text": "word " * 20, "me": i % 2 == 0, "lang": "en"} for i in range(400)]
    w = J.window(lines, max_chars=4000)
    assert 0 < len(w) < 400 and w[0] is lines[0] and w[-1] is lines[-1]
    assert sum(len("[{}] {}: {}".format(x["t"], "Me" if x["me"] else "Them", x["text"])) + 1 for x in w) <= 4000
    assert J.window(lines[:5]) == lines[:5]


def test_the_command_line_gives_the_view_with_the_outcome(tmp_path, capsys):
    md = transcript(tmp_path, n=6)
    assert J.main(["run", "--md", str(md)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["code"] == "too_short" and out["runs"] == [] and out["default"] == "regular"
    assert J.main(["view", "--md", str(md)]) == 0
    assert {p["key"] for p in json.loads(capsys.readouterr().out)["presets"]} >= {"regular", "sales", "project"}
