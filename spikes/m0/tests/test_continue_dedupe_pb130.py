"""PB-130 (Continue call): at the second end the whole call's decisions, risks and tasks are added once; a part 1 item that
part 2 words a little differently is not added again (Notion decisions and risks by a similar match, the register by
its same-slot rule)."""
import json
import types

from livetips_m0 import commitments as reg
from livetips_m0 import decision_notion as D
from livetips_m0 import notion_links as NL
from livetips_m0 import risk_notion as R


def _call(tmp_path):
    md = tmp_path / "2026-11-26-1430-weekly-sync-with-northwind.app.md"
    md.write_text("# Live transcript: Weekly sync with Northwind\n- Start: 2026-11-26 14:30:00\n\n", encoding="utf-8")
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
    r = D.write_one(a, "db", {}, {}, "Ryan Hayes will own the pricing page update", False, similar=True)
    assert r["existing"] and r["id"] == "p1" and not made
    assert NL.get(str(md), "decisions", "Ryan Hayes will own the pricing page update")["id"] == "p1"    # alias key
    r = D.write_one(a, "db", {}, {}, "Ship the Northwind beta on Friday", False, similar=True)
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
    assert R.write_one(a, "db", {}, {}, "The Northwind budget might slip to next quarter", similar=True)["existing"]
    assert not made
    assert not R.write_one(a, "db", {}, {}, "Security review is not booked", similar=True).get("existing")
    assert len(made) == 1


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
