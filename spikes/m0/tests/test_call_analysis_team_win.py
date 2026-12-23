"""Windows parity C13: the run after every call (analysis.auto), the Sales preset, the delete of a call's analysis and
the lead's view (the Mac's CallAnalysisJob, CallAnalysisMeCache, TeamCallAnalysis and TeamAnalysisAverages). Fake
answers only: nothing reaches a server or an AI."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import call_analysis_run as J  # noqa: E402
from livetips_m0 import call_analysis_team as CAT  # noqa: E402
from livetips_m0 import filelock  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402
from livetips_m0 import team_calls as TC  # noqa: E402

NOW = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc)
SESSION = {"refresh_token": "r1", "email": "mike@example.com", "user_id": "u-me"}
NEVER = lambda s, u: (_ for _ in ()).throw(AssertionError("asked"))  # noqa: E731


def transcript(tmp_path, n=24):
    folder = tmp_path / "live" / "2026-12-20-weekly-sync"
    folder.mkdir(parents=True)
    md = folder / "2026-12-20-1000-weekly-sync.app.md"
    rows = ["# Live transcript: Weekly sync", ""]
    for i in range(n):
        t = "10:%02d:%02d" % (i // 2, (i % 2) * 30)
        rows.append("[%s] Я (en): Our goal today is to agree the release plan, point %d." % (t, i) if i % 2 == 0
                    else "[%s] Співрозмовник (en): Emily will send the plan on Friday, point %d." % (t, i))
    md.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")
    return md


def answer(keys):
    return json.dumps({"criteria": [{"criterion": k, "level": 1, "explanation": "Partly.", "evidence": [], "better": "Ask it."} for k in keys],
                       "summary": "A short call.", "went_well": [], "next_time": []})


def regular_keys():
    return [c["key"] for c in J.preset_of(J.presets(), "regular")["criteria"]]


def ok_ask(keys, seen=None):
    def ask(system, user):
        if seen is not None:
            seen.append(user)
        return {"ok": True, "text": answer(keys), "route": "api", "usd": 0.01}
    return ask


# ---------------------------------------------------------------- the run after every call

def test_an_automatic_run_needs_the_switch_and_never_repeats(tmp_path):
    md = transcript(tmp_path)
    assert J.run(md, ask=NEVER, trigger="auto", auto_on=False)["code"] == "auto_off"
    assert not J.runs_path(md).exists()
    v = J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api", trigger="auto", auto_on=True)
    assert v["code"] == "ok" and len(v["runs"]) == 1
    assert J.run(md, ask=NEVER, trigger="auto", auto_on=True)["code"] == "has_run", "a call that has a run is not paid for again"
    v = J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api", trigger="auto", auto_on=True, whole_call=True)
    assert v["code"] == "ok" and len(v["runs"]) == 2, "the whole of a continued call is analyzed again"
    v = J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api")
    assert v["code"] == "ok", "a click always adds a run"


def test_the_switch_default_follows_the_organization():
    personal = {"user": {"id": "u-me"}, "organizations": [{"id": "p", "kind": "personal", "analysis": None}]}
    assert CAT.auto_default(personal) is False and CAT.auto_default(None) is False
    old_server = {"organizations": [{"id": "o", "kind": "team"}]}
    assert CAT.auto_default(old_server) is True, "an organization without the block keeps the member rule"
    plain = {"organizations": [{"id": "o", "kind": "team", "analysis": {"policy": "off", "default_preset": "regular",
                                                                        "team_types": [{"team_type": "regular"}]}}]}
    assert CAT.auto_default(plain) is False, "a default of Regular and teams that follow it set nothing"
    support = {"organizations": [{"id": "o", "kind": "team", "analysis": {"default_preset": "regular", "team_types": [{"team_type": "support"}]}}]}
    assert CAT.auto_default(support) is True
    project = {"organizations": [{"id": "o", "kind": "team", "analysis": {"project_types": [{"project_id": "P1", "team_type": "sales"}]}}]}
    assert CAT.auto_default(project) is True
    assert CAT.auto_on(False, support) is False and CAT.auto_on(True, personal) is True and CAT.auto_on(None, support) is True


def test_the_cache_is_bound_to_the_person_and_trimmed(tmp_path):
    me = {"user": {"id": "U-ME", "email": "mike@example.com", "name": "Mike"}, "default_org_id": "o",
          "organizations": [{"id": "o", "kind": "team", "name": "Northwind", "policy": {"allow_private_calls": True},
                             "analysis": {"policy": "scores", "default_preset": "support"}}]}
    assert CAT.write_cache(tmp_path, me)
    raw = (tmp_path / CAT.CACHE).read_text(encoding="utf-8")
    assert "mike@example.com" not in raw and "Northwind" not in raw and "allow_private_calls" not in raw
    assert CAT.read_cache(tmp_path, "u-me")["organizations"][0]["analysis"]["default_preset"] == "support"
    assert CAT.read_cache(tmp_path, "u-other") is None and CAT.read_cache(tmp_path, "") is None
    assert CAT.write_cache(tmp_path / "x", {"user": {}}) is False, "nothing to bind it to"
    (tmp_path / CAT.CACHE).write_text("{not json", encoding="utf-8")
    assert CAT.read_cache(tmp_path, "u-me") is None


def test_the_auto_op_reads_the_setting_and_the_cache(tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "state").mkdir(parents=True)
    monkeypatch.setenv("LT_SUPPORT_DIR", str(data))
    md = transcript(tmp_path)
    org = {"user": {"id": "u-me"}, "organizations": [{"id": "o", "kind": "team", "analysis": {"default_preset": "support"}}]}
    CAT.write_cache(data / "state", org)
    assert J.auto_on_for(data, "u-other") is False, "another person's cache is never read"
    assert J.auto_on_for(data, "u-me") is True
    (data / "settings.json").write_text(json.dumps({"analysisAuto": False}), encoding="utf-8")
    assert J.auto_on_for(data, "u-me") is False, "the person's own switch wins"
    out = J.auto(md, data, "u-me", ask=NEVER)
    assert out["code"] == "auto_off"


# ---------------------------------------------------------------- the Sales preset

def test_a_sales_run_takes_the_calls_method_and_else_the_default(tmp_path):
    md = transcript(tmp_path)
    p = J.preset_of(J.presets(), "sales")
    assert p and p.get("method_criteria")
    key, crit = J.method_for(md, p, "en")
    assert key == p["method_default"] and crit, "no sales file: the preset's default method"
    (md.parent / ".work").mkdir(exist_ok=True)
    J.call_layout.sidecar_of(str(md), ".sales.json").write_text(json.dumps({"method": "spiced"}), encoding="utf-8")
    key, crit = J.method_for(md, p, "en")
    assert key == "spiced" and [c["key"] for c in crit]
    seen = []
    keys = ["method.spiced." + c["key"] for c in crit] + [c["key"] for c in p["criteria"] if c.get("kind") != "flag"]
    v = J.run(md, preset="sales", ask=ok_ask(keys, seen), now=NOW, route="api")
    assert v["code"] == "ok" and "method.spiced." in seen[0]
    names = [c["name"] for c in v["runs"][0]["criteria"]]
    assert crit[0]["name"] in names, "a method criterion shows by its own name"
    sales = next(x for x in v["presets"] if x["key"] == "sales")
    assert sales["needs_method"] is True


def test_a_sales_run_without_its_methods_makes_no_request(tmp_path, monkeypatch):
    md = transcript(tmp_path)
    monkeypatch.setattr(J, "method_for", lambda md, p, lang: ("general", []))
    assert J.run(md, preset="sales", ask=NEVER, now=NOW, route="api")["code"] == "no_method_criteria"


# ---------------------------------------------------------------- the delete

def test_delete_takes_every_run_and_keeps_the_call(tmp_path):
    md = transcript(tmp_path)
    J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api")
    assert J.runs_path(md).exists()
    v = J.delete(md)
    assert v["ok"] and v["code"] == "deleted" and v["runs"] == [] and not J.runs_path(md).exists() and md.exists()
    assert J.delete(md)["code"] == "deleted", "deleting twice is the same as once"


def test_delete_waits_for_a_running_job_and_a_crashed_one_never_blocks_it(tmp_path):
    md = transcript(tmp_path)
    J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api")
    lk = J.lock_path(md)
    with filelock.locked(lk, timeout=1) as f:
        assert f is not None
        v = J.delete(md)
        assert v["ok"] is False and v["code"] == "running" and J.runs_path(md).exists(), "never under a run"
        assert J.run(md, ask=NEVER, now=NOW, route="api")["code"] == "running", "one run of a call at a time"
    assert lk.exists(), "a crashed run leaves its lock file"
    assert J.delete(md)["code"] == "deleted" and not J.runs_path(md).exists()


def test_a_run_interrupted_while_writing_leaves_the_old_runs(tmp_path, monkeypatch):
    md = transcript(tmp_path)
    J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api")
    before = J.runs_path(md).read_text(encoding="utf-8")

    def crash(*a, **k):
        raise KeyboardInterrupt()
    monkeypatch.setattr(J.os, "replace", crash)
    try:
        J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api")
    except KeyboardInterrupt:
        pass
    assert J.runs_path(md).read_text(encoding="utf-8") == before
    assert not [p for p in J.runs_path(md).parent.iterdir() if p.name.startswith(".analysis-")], "no temp file is left"


def test_the_command_line_deletes(tmp_path, capsys):
    md = transcript(tmp_path)
    J.run(md, ask=ok_ask(regular_keys()), now=NOW, route="api")
    assert J.main(["delete", "--md", str(md)]) == 0
    assert json.loads(capsys.readouterr().out)["code"] == "deleted"


# ---------------------------------------------------------------- the lead's view

FLAGS = ["promise_made"]


def test_the_level_needs_a_lead_and_a_policy():
    org = {"kind": "team", "leads_teams": ["t1"], "analysis": {"policy": "scores"}}
    assert CAT.level(org, True) == "scores" and CAT.level(org, False) is None
    assert CAT.level(dict(org, analysis={"policy": "off"}), True) is None
    assert CAT.level(dict(org, analysis=None), True) is None, "an older server: nothing"
    assert CAT.level(dict(org, analysis={"policy": "evidence"}), True) == "scores", "evidence without a date reads as scores"
    assert CAT.level(dict(org, analysis={"policy": "evidence", "evidence_since": "2026-12-01T00:00:00Z"}), True) == "evidence"


def test_a_row_chip_reads_numbers_only():
    assert CAT.chip({"preset": "support", "state": "scored", "score": 78}, False, "scores", ["support"]) == {"preset": "support", "known": True, "score": 78}
    assert CAT.chip({"preset": "support", "state": "too_short", "score": None}, False, "scores", ["support"])["score"] is None
    assert CAT.chip({"preset": "support", "state": "scored", "score": 78}, True, "scores", ["support"]) is None, "private"
    assert CAT.chip({"preset": "support", "state": "scored", "score": 78}, False, None, ["support"]) is None
    for bad in ({"preset": "support", "state": "scored", "score": 101}, {"preset": "support", "state": "scored", "score": True},
                {"preset": "Bad Key", "state": "scored", "score": 5}, {"preset": "support", "state": "odd"},
                {"preset": "support", "state": "too_short", "score": 4}):
        assert CAT.chip(bad, False, "scores", ["support"]) is None


ANALYSIS = {"preset": "support", "state": "scored", "score": 71, "detail": "evidence", "summary": "never shown",
            "criteria": [{"criterion": "empathy", "level": 1, "code": "", "explanation": "Partly.",
                          "evidence": [{"quote": "I see", "t": "10:01:02"}, {"quote": "Sure", "t": "bad"}, {"quote": "Third", "t": "10:02:00"}],
                          "better": "Say what you heard."},
                         {"criterion": "promise_made", "level": 0, "explanation": "a hard flag"},
                         {"criterion": "empathy", "level": 2}]}


def test_the_colleagues_analysis_shows_text_only_at_evidence():
    s = CAT.shown(ANALYSIS, "scores", False, FLAGS)
    assert s["score"] == 71 and not s["with_evidence"] and [r["criterion"] for r in s["criteria"]] == ["empathy"]
    assert "explanation" not in s["criteria"][0] and "summary" not in s
    e = CAT.shown(ANALYSIS, "evidence", False, FLAGS)
    assert e["with_evidence"] and e["criteria"][0]["evidence"] == [{"quote": "I see", "t": "10:01:02"}, {"quote": "Sure", "t": ""}]
    assert e["criteria"][0]["better"] == "Say what you heard."
    o = CAT.shown(dict(ANALYSIS, detail="scores"), "evidence", False, FLAGS)
    assert o["scores_only"] and not o["with_evidence"]
    assert CAT.shown(ANALYSIS, "evidence", True, FLAGS) is None and CAT.shown(ANALYSIS, None, False, FLAGS) is None


def test_average_score_by_person_has_no_rank():
    o = {"analysis": {"policy": "scores", "people": [
        {"user_id": "u2", "name": "Mike", "presets": [{"preset": "support", "average": 74, "scored_calls": 9, "unscored_calls": 3}]},
        {"user_id": "u1", "name": "Emily", "presets": [{"preset": "sales", "average": None, "scored_calls": 0, "unscored_calls": 2},
                                                        {"preset": "support", "average": 80, "scored_calls": 0, "unscored_calls": 0}]},
        {"user_id": "u3", "name": "", "presets": []},
        {"user_id": "u2", "name": "Mike again"}]}}
    a = CAT.averages(o, "scores", ["regular", "support", "sales"])
    assert [r["name"] for r in a["rows"]] == ["Emily", "Mike", ""], "name order, unnamed last, each person once"
    assert [c["preset"] for c in a["columns"]] == ["support", "sales"], "the rules file's order"
    assert "support" not in a["rows"][0]["cells"], "an average without scored calls does not read"
    assert a["rows"][1]["cells"]["support"] == {"average": 74, "scored": 9, "unscored": 3}
    assert CAT.averages(o, None, []) is None and CAT.averages({"analysis": {"policy": "off", "people": []}}, "scores", []) is None


class Fake:
    def __init__(self, routes, offline=False):
        self.routes, self.seen, self.offline = routes, [], offline

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        self.seen.append((method, path))
        if self.offline:
            raise SS.CS.Offline("no network")
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "a2", "refresh_token": "r2", "expires_in": 900}).encode(), {}
        for pre, (code, o) in self.routes.items():
            if path.startswith(pre):
                return code, json.dumps(o).encode(), {}
        return 404, b"{}", {}


def step(req, routes, offline=False):
    f = Fake(routes, offline)
    return SS.run_step(dict(req, session=SESSION), "https://api.example.test", "test", lambda a, r: TC.step(a, r, NOW), http=f), f


def test_the_analysis_step_reads_once_and_a_miss_is_quiet():
    out, f = step({"op": "analysis", "org": "o", "id": "c1", "level": "evidence", "private": False}, {"/v1/calls/c1/analysis": (200, ANALYSIS)})
    assert out["ok"] and out["analysis"]["with_evidence"] and [p for m, p in f.seen if "analysis" in p] == ["/v1/calls/c1/analysis?org_id=o"]
    assert out["analysis"]["criteria"][0]["name"] == "Empathy and tone", "the rules name it in the interface language"
    reg = J.preset_of(J.presets(), "regular")["criteria"][0]
    out, _ = step({"op": "analysis", "org": "o", "id": "c1", "level": "scores", "lang": "uk"},
                  {"/v1/calls/c1/analysis": (200, {"preset": "regular", "state": "scored", "score": 50, "criteria": [{"criterion": reg["key"], "level": 2}]})})
    assert out["analysis"]["criteria"][0]["name"] == reg["name_uk"]
    out, f = step({"op": "analysis", "org": "o", "id": "c1", "level": "scores", "private": True}, {})
    assert out == {"ok": True, "analysis": None} and not [p for m, p in f.seen if "analysis" in p], "a private call sends nothing"
    for code in (403, 404, 405, 410):
        out, _ = step({"op": "analysis", "org": "o", "id": "c1", "level": "scores"}, {"/v1/calls/c1/analysis": (code, {})})
        assert out["ok"] is True and out["analysis"] is None, code
    out, _ = step({"op": "analysis", "org": "o", "id": "c1", "level": "scores"}, {"/v1/calls/c1/analysis": (500, {"detail": "down"})})
    assert out["ok"] is False and out["code"] == 500, "a refused server call says so"
    out, _ = step({"op": "analysis", "org": "o", "id": "c1", "level": "scores"}, {}, offline=True)
    assert out["ok"] is False and out.get("offline")
    out, _ = step({"op": "analysis", "org": "o", "id": "../x", "level": "scores"}, {})
    assert out["ok"] is False


def test_orgs_rows_and_overview_carry_the_analysis():
    me = {"user": {"id": "u-me"}, "organizations": [
        {"id": "o", "name": "Northwind", "kind": "team", "leads_teams": ["t"], "analysis": {"policy": "scores"}}]}
    out, _ = step({"op": "orgs"}, {"/v1/me": (200, me)})
    assert out["orgs"][0]["analysis_level"] == "scores"
    rows = {"items": [{"id": "c1", "call_analysis": {"preset": "support", "state": "scored", "score": 78}},
                      {"id": "c2", "call_analysis": {"preset": "support", "state": "scored", "score": 900}}]}
    out, _ = step({"op": "calls", "org": "o", "filter": {"period": "days30"}}, {"/v1/calls": (200, rows)})
    assert out["items"][0]["call_analysis"]["score"] == 78 and out["items"][1]["call_analysis"] is None
    ov = {"people": [], "team": {}, "analysis": {"policy": "scores", "people": [
        {"user_id": "u1", "name": "Emily", "presets": [{"preset": "support", "average": 74, "scored_calls": 2, "unscored_calls": 0}]}]}}
    out, _ = step({"op": "overview", "org": "o", "level": "scores", "filter": {"period": "days30"}}, {"/v1/team/overview": (200, ov)})
    assert out["averages"]["rows"][0]["cells"]["support"]["average"] == 74
    out, _ = step({"op": "overview", "org": "o", "filter": {"period": "days30"}}, {"/v1/team/overview": (200, ov)})
    assert out["averages"] is None, "no level from the page: no card"


def test_the_switch_is_a_setting_that_starts_unset(tmp_path):
    from livetips_m0 import app_settings as AS
    p = tmp_path / "settings.json"
    assert AS.load(p)["analysisAuto"] is None, "unset: the organization decides"
    st, rej = AS.set_values({"tipFrequency": "more"}, p)
    assert rej == [] and st["analysisAuto"] is None, "an unset switch is never a refused value"
    st, rej = AS.set_values({"analysisAuto": False}, p)
    assert st["analysisAuto"] is False and rej == []
    st, rej = AS.set_values({"analysisAuto": "yes"}, p)
    assert st["analysisAuto"] is False and rej == ["analysisAuto"]
    assert J.auto_on_for(tmp_path, "") is False
