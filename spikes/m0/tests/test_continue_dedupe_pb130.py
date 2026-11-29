"""PB-130 (Continue call): at the second end the whole call's decisions, risks and tasks are added once; a part 1 item that
part 2 words a little differently is not added again (Notion decisions and risks by a similar match, the register by
its same-slot rule)."""
import json
import types

from livetips_m0 import commitments as reg
from livetips_m0 import decision_notion as D
from livetips_m0 import notion_links as NL
from livetips_m0 import risk_notion as R


def _call(tmp_path, continued=True):
    md = tmp_path / "2026-11-26-1430-weekly-sync-with-northwind.app.md"
    md.write_text("# Live transcript: Weekly sync with Northwind\n- Start: 2026-11-26 14:30:00\n\n"
                  + ("--- call continued 15:10:00 ---\n" if continued else ""), encoding="utf-8")
    return md


def _fake_notion(monkeypatch, mod):
    made = []

    def notion(method, path, body=None):
        if method == "POST" and path == "/pages":
            made.append(body)
            return {"id": "new%d" % len(made), "url": "https://notion.so/new%d" % len(made)}
        return {}
    monkeypatch.setattr(mod, "notion", notion)
    return made


def _args(md):
    return types.SimpleNamespace(call_file=str(md), date="2026-11-26", source="", stated_by="", call="Weekly sync with Northwind",
                                 project_name="Northwind", workspace_value="")


def test_decisions_similar_are_not_added_again(tmp_path, monkeypatch):
    """T17 (AC11)."""
    md = _call(tmp_path)
    NL.put(str(md), "decisions", "Ryan Hayes owns the pricing page update", "p1", "https://notion.so/p1")
    made = _fake_notion(monkeypatch, D)
    monkeypatch.setattr(D, "decision_props", lambda *a, **k: {})
    monkeypatch.setattr(D, "notes_details", lambda *a, **k: {})
    a = _args(md)
    before = NL.continued_keys(str(md), "decisions")
    r = D.write_one(a, "db", {}, {}, "Ryan Hayes will own the pricing page update", False, similar=before)
    assert r["existing"] and r["id"] == "p1" and not made
    assert NL.get(str(md), "decisions", "Ryan Hayes will own the pricing page update")["id"] == "p1"    # alias key
    r = D.write_one(a, "db", {}, {}, "Ship the Northwind beta on Friday", False, similar=before)
    assert not r.get("existing") and len(made) == 1
    # a click on one decision keeps the exact rule
    r = D.write_one(a, "db", {}, {}, "Ryan Hayes is the owner of the pricing page update now", False)
    assert not r.get("existing") and len(made) == 2


def test_risks_similar_are_not_added_again(tmp_path, monkeypatch):
    """T18 (AC11): the same for a risk."""
    md = _call(tmp_path)
    NL.put(str(md), "risks", "Northwind budget may slip to next quarter", "r1")
    made = _fake_notion(monkeypatch, R)
    monkeypatch.setattr(R, "risk_props", lambda *a, **k: {})
    a = _args(md)
    before = NL.continued_keys(str(md), "risks")
    assert R.write_one(a, "db", {}, {}, "The Northwind budget might slip to next quarter", similar=before)["existing"]
    assert not made
    assert not R.write_one(a, "db", {}, {}, "Security review is not booked", similar=before).get("existing")
    assert len(made) == 1


SIMILAR_PAIRS = [("Use Stripe for EU payments", "Use Stripe for US payments"),
                 ("Emily Carter owns the Q1 budget review", "Emily Carter owns the Q2 budget review"),
                 ("Budget may slip for the Northwind rollout", "Timeline may slip for the Northwind rollout")]


def _run_from_call(monkeypatch, md, texts):
    """The real --from-call runs of decision_notion and risk_notion over `texts` (the call's list); the pages made."""
    made = _fake_notion(monkeypatch, D)
    monkeypatch.setattr(R, "notion", D.notion)
    for mod, name in ((D, "decision_props"), (D, "notes_details"), (R, "risk_props")):
        monkeypatch.setattr(mod, name, lambda *a, **k: {})
    monkeypatch.setattr(D, "decision_schema", lambda db: {})
    monkeypatch.setattr(R, "risk_schema", lambda db: {})
    monkeypatch.setattr(D, "call_decisions", lambda md: [{"text": t, "by": ""} for t in texts])
    monkeypatch.setattr(R, "call_risks", lambda md: list(texts))
    base = ["--db", "db", "--call-file", str(md), "--from-call", "--call", "Weekly sync with Northwind"]
    assert D.run(D.parse_args(base))["ok"]
    assert R.main(base) == 0
    return made


def test_normal_call_keeps_two_similar_but_different_items(tmp_path, monkeypatch, capsys):
    """AC15 (review B1): a call with no resume marker keeps the exact rule, so two different decisions or risks that
    share most words get a page each."""
    md = _call(tmp_path, continued=False)
    texts = [t for pair in SIMILAR_PAIRS for t in pair]
    for x, y in SIMILAR_PAIRS:
        assert reg.similar(NL.norm(x), NL.norm(y), NL.SIMILAR_SHARE)        # the pairs do match by words
    made = _run_from_call(monkeypatch, md, texts)
    assert len(made) == 2 * len(texts)                                       # every decision and every risk


def test_continued_call_from_call_keeps_new_similar_items_apart(tmp_path, monkeypatch, capsys):
    """Review B1: the second end's run of a continued call: a reworded part 1 item is not added again, two new part 2
    items that look alike both are."""
    md = _call(tmp_path)
    NL.put(str(md), "decisions", "Use Stripe for EU payments", "p1")
    NL.put(str(md), "risks", "Use Stripe for EU payments", "r1")
    made = _run_from_call(monkeypatch, md, ["We use Stripe for EU payments", "Emily Carter owns the Q1 budget review",
                                            "Emily Carter owns the Q2 budget review"])
    assert len(made) == 4


def test_continued_call_matches_only_items_recorded_before_this_run(tmp_path, monkeypatch):
    """Review B1: in the second end's run two new similar items of part 2 both get a page; a reworded part 1 one does not."""
    md = _call(tmp_path)
    NL.put(str(md), "decisions", "Use Stripe for EU payments", "p1")
    made = _fake_notion(monkeypatch, D)
    monkeypatch.setattr(D, "decision_props", lambda *a, **k: {})
    monkeypatch.setattr(D, "notes_details", lambda *a, **k: {})
    a = _args(md)
    before = NL.continued_keys(str(md), "decisions")
    assert before == {NL.norm("Use Stripe for EU payments")}
    assert D.write_one(a, "db", {}, {}, "We use Stripe for EU payments", False, similar=before)["existing"]
    for t in ("Emily Carter owns the Q1 budget review", "Emily Carter owns the Q2 budget review"):
        assert not D.write_one(a, "db", {}, {}, t, False, similar=before).get("existing"), t
    assert len(made) == 2


def test_one_part1_item_is_taken_once(tmp_path, monkeypatch, capsys):
    """Review r2 blocker: the second end lists the whole call, so a part 1 decision comes again next to a new part 2 one
    that shares most of its words. The exact text takes the part 1 page first; the new item gets its own page (before,
    it matched the part 1 key too and was never added). The same for risks, and for two new similar items in a row."""
    md = _call(tmp_path)
    NL.put(str(md), "decisions", "Use Stripe for EU payments", "p1")
    NL.put(str(md), "risks", "Use Stripe for EU payments", "r1")
    made = _run_from_call(monkeypatch, md, ["Use Stripe for US payments", "Use Stripe for EU payments"])
    assert len(made) == 2                                    # one new decision and one new risk
    assert NL.get(str(md), "decisions", "Use Stripe for US payments")["id"] != "p1"
    assert NL.get(str(md), "risks", "Use Stripe for US payments")["id"] != "r1"


def test_a_reworded_part1_item_is_taken_by_one_item_only(tmp_path, monkeypatch):
    """Two reworded texts of this run both look like one part 1 item: the first takes it, the second is a new page; an
    alias key of the same page leaves the pool with it."""
    md = _call(tmp_path)
    NL.put(str(md), "decisions", "Use Stripe for EU payments", "p1")
    NL.put(str(md), "decisions", "We use Stripe for EU payments", "p1")     # alias of an earlier continued run
    made = _fake_notion(monkeypatch, D)
    monkeypatch.setattr(D, "decision_props", lambda *a, **k: {})
    monkeypatch.setattr(D, "notes_details", lambda *a, **k: {})
    a = _args(md)
    texts = ["So we use Stripe for EU payments", "Use Stripe for the US payments"]
    pool = NL.continued_pool(str(md), "decisions", texts)
    assert pool == {NL.norm("Use Stripe for EU payments"), NL.norm("We use Stripe for EU payments")}
    assert D.write_one(a, "db", {}, {}, texts[0], False, similar=pool)["id"] == "p1"
    assert pool == set()
    assert not D.write_one(a, "db", {}, {}, texts[1], False, similar=pool).get("existing") and len(made) == 1


NOTES = """# Call notes: weekly

## Meeting notes
### TL;DR
We agreed.
### Action items
- [14:31:00] **Emily Carter**: send the updated pricing deck to Northwind (due: Thursday)
"""


def test_register_keeps_one_item_for_a_reworded_part1_task(tmp_path):
    """T18 (AC11): part 1 item of Emily Carter, then part 2 record_call and the notes rewrite with similar texts: one item."""
    call = str(tmp_path / "live" / "2026-11-26-1430-weekly-sync-with-northwind.app.md")
    reg.record_call(tmp_path, call=call, project="northwind", title="Weekly sync with Northwind", actions=[],
                    theirs=[{"who": "Emily Carter", "what": "send the pricing deck to Northwind", "due": ""}], people={})
    reg.record_call(tmp_path, call=call, project="northwind", title="Weekly sync with Northwind", actions=[],
                    theirs=[{"who": "Emily Carter", "what": "send the updated pricing deck to Northwind", "due": ""}], people={})
    reg.record_notes(tmp_path, call=call, notes=NOTES, aliases=["Mike"], people={})
    items = [i for i in reg.load(tmp_path) if i["owner"] == "Emily Carter"]
    assert len(items) == 1, json.dumps(items)
