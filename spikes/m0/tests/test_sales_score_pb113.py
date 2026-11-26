"""PB-113 (SX6, rules/sales.yaml > after_call > method_score): the call scored by its method, plan vs fact, the next
step with a date and owner, the deal risks and the next-call list. The shared table Fixtures/sales_score_cases.json
is also run by CoreChecks (salesScorePB113) on LiveTipsCore/SalesScore.swift."""
import json

from conftest import FIX
from livetips_m0.rules import Rules
from livetips_m0.sales import SalesTracker, deal_risks, method_score, next_call, plan_from_sheet, short_quote

CASES = json.loads((FIX / "sales_score_cases.json").read_text(encoding="utf-8"))["cases"]


def tracker(method="bant", lang="en"):
    return SalesTracker(Rules().sales, method, lang, [], 1800)


def sheet(levels, visible=True, method="bant"):
    facts = [{"id": "f" + k, "status": "not_found" if lv == "not_found" else "found",
              "value": {"key": k, "level": "unknown" if lv == "not_found" else lv}} for k, lv in levels.items()]
    block = {"type": "qualification", "visible": visible, "facts": facts}
    if method:
        block["method"] = method
    return {"schema": "pacenote.sheet/1", "blocks": [block]}


def test_the_shared_table_scores_like_the_app():
    assert len(CASES) >= 5
    for c in CASES:
        sc, e = method_score(c["input"]), c["expect"]
        p = sc["plan"]
        assert [r["score"] for r in sc["criteria"]] == e["scores"], c["name"]
        assert sc["criteria"][0]["quote"] == e["quote0"], c["name"]
        assert (p["has"], p["planned"], p["points"], p["covered"], p["partly"], p["bonus"], p["share"]) == \
            (e["has_plan"], e["planned"], e["points"], e["covered"], e["partly"], e["bonus"], e["share"]), c["name"]
        assert sc["next_step"] == e["next_step"], c["name"]
        assert [r["kind"] for r in deal_risks(c["input"])] == e["risks"], c["name"]


def test_quote_is_at_most_20_words():
    q = " ".join("w%d" % i for i in range(30))
    assert len(short_quote(q).split()) == 20 and short_quote(q).endswith("...")
    assert short_quote("  Mike   will decide ") == "Mike will decide" and short_quote(None) == ""


def test_the_plan_is_what_the_prep_did_not_know_yet():
    keys = ["budget", "authority", "need", "timeline"]
    assert plan_from_sheet(sheet({"budget": "green", "authority": "not_found", "need": "yellow", "timeline": "red"}), keys) == \
        ["authority", "need", "timeline"]
    assert plan_from_sheet(sheet({"budget": "green"}), keys) == ["authority", "need", "timeline"], "a criterion the sheet lacks is open"
    assert plan_from_sheet(sheet({"budget": "green"}, visible=False), keys) is None, "a hidden block plans nothing"
    assert plan_from_sheet(None, keys) is None and plan_from_sheet({"blocks": []}, keys) is None
    assert plan_from_sheet(sheet({"metrics": "green", "champion": "unknown"}), keys) is None, \
        "a prep for another method (no criterion of this one) plans nothing, not everything"


def test_a_prep_for_another_method_plans_nothing_even_when_the_methods_share_criteria():
    # bant and gpctba share budget, authority and timeline: the block's own method decides, not its keys
    bant = {"budget": "green", "authority": "unknown", "need": "red", "timeline": "yellow"}
    t = tracker("gpctba")
    assert {"budget", "authority", "timeline"} <= set(t.deal), "the overlap this test is about"
    t.set_plan(sheet(bant, method="bant"))
    assert t.plan is None, "a BANT prep on a GPCTBA call gives no plan"
    t = tracker("bant")
    t.set_plan(sheet(bant, method="bant"))
    assert t.plan == ["authority", "need", "timeline"], "the same method still plans"
    # a block without a method was built with the default one (general), as the sheet and the call page read it
    t = tracker("bant")
    t.set_plan(sheet(bant, method=None))
    assert t.plan is None, "a block without a method is a general prep, not a BANT one"
    t = tracker("general")
    t.set_plan(sheet({"pain": "green"}, method=None))
    assert t.plan == [k for k in t.deal if k != "pain"], "a block without a method plans a general call"


def test_the_tracker_keeps_the_plan_from_the_start_and_skip_is_na():
    t = tracker()
    t.set_plan(sheet({"budget": "green", "authority": "unknown", "need": "unknown", "timeline": "green"}))
    t.set_plan(sheet({"budget": "unknown"}))          # taken once
    assert t.plan == ["authority", "need"]
    t.update({"deal": [{"criterion": "authority", "state": "known", "what": "CFO signs", "quote": "the CFO signs", "t": "00:12:00"}],
              "next_step": {"what": "Demo", "due": "2026-12-03", "owner": "David"}})
    t.fix("need", "skip")
    t.update({"deal": [{"criterion": "need", "state": "partial"}]})      # the PM's skip stays
    d = t.summary()
    assert d["plan"] == ["authority", "need"] and d["asks"]["budget"] == "Is there a budget for this already?"
    ms = d["method_score"]
    assert ms["plan"]["planned"] == 1 and ms["plan"]["share"] == 1.0 and ms["next_step"] == "set"
    assert [r["score"] for r in ms["criteria"]] == [0, 2, None, 0]
    assert [r["kind"] for r in d["risks"]] == [] and [n["kind"] for n in d["next_call"]] == []
    t.fix("need", "unskip")
    assert t.summary()["method_score"]["plan"]["share"] == 0.5


def test_next_call_lists_open_planned_criteria_with_their_question_and_the_next_step():
    t = tracker()
    t.update({"objections": [{"what": "Too expensive"}]})
    d = t.summary()                       # no plan: every open criterion
    n = d["next_call"]
    assert [x["kind"] for x in n] == ["criterion"] * 4 + ["next_step"], "at most 5, the next step kept"
    assert n[0] == {"kind": "criterion", "key": "budget", "what": "Is there a budget for this already?"}
    d["plan"] = ["need"]
    assert [x["key"] or x["kind"] for x in next_call(d)] == ["need", "objection", "next_step"]
    d["objections"] = [{"what": "o%d" % i} for i in range(9)]
    assert len(next_call(d)) == 5 and next_call(d)[-1]["kind"] == "next_step", "the next step is never cut off"


def test_notion_sales_section_has_the_score_plan_next_step_risks_and_next_call(tmp_path):
    from livetips_m0.wrapup_notion import TXT, sales_lines
    md = tmp_path / "2026-11-26-1000-orbit.app.md"
    t = tracker()
    t.set_plan(sheet({"budget": "unknown", "authority": "unknown", "need": "unknown", "timeline": "green"}))
    t.update({"deal": [{"criterion": "budget", "state": "known", "what": "40k", "quote": "we have 40k", "t": "00:04:12"},
                       {"criterion": "authority", "state": "partial"}]})
    t.fix("timeline", "skip")
    t.write(tmp_path / "2026-11-26-1000-orbit.app.sales.json")
    en = sales_lines(md, TXT["en"])
    assert en[0] == "Score by BANT"
    assert "budget: 2/2 known · 40k · “we have 40k” (00:04:12)" in en and "timeline: N/A (skipped)" in en
    assert "Plan vs fact: 50% (planned 3: covered 1, partly 1; outside the plan 0)" in en
    assert "No next step" in en and "Risk: no next step with a date" in en and "Risk: not known who decides" in en
    assert "For the next call: Who else will be part of this decision?" in en
    assert "For the next call: Agree on a next step with a date and an owner" in en
    uk = sales_lines(md, TXT["uk"])
    assert uk[0] == "Оцінка за методом BANT" and "Немає наступного кроку" in uk


def test_an_older_file_keeps_its_lines(tmp_path):
    from livetips_m0.wrapup_notion import TXT, sales_lines
    md = tmp_path / "call.md"
    (tmp_path / "call.sales.json").write_text(json.dumps({
        "criteria": [{"criterion": "budget", "state": "known", "what": "40k approved"}],
        "next_step": {"what": "Demo", "due": "2026-11-05"}}), encoding="utf-8")
    assert sales_lines(md, TXT["en"]) == ["budget: known · 40k approved", "Next step: Demo (2026-11-05)"]


def test_sales_off_writes_no_score(tmp_path):
    """Sales off: the engine has no tracker, so no <stem>.sales.json and no score (nothing changes for the call)."""
    from livetips_m0.engine import Engine
    e = Engine.__new__(Engine)
    e._setup_sales({"sales": {"enabled": False, "method": "bant"}}, Rules())
    assert e.sales is None
