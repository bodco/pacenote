"""W13: a refresh whose clean-up dropped a conflict partner kept conflict_with pointing at it, and the schema then
rejected the whole build ("the built sheet is invalid: ... conflict_with: unknown fact")."""
from livetips_m0.sheet import build as B
from livetips_m0.sheet import schema as S


def _blocks():
    return [
        {"id": "b1", "type": "overview", "title": "Overview", "visible": True, "order": 0, "facts": [
            {"id": "f1", "text": "Release in May", "status": "conflict", "origin": "model", "source_ids": [],
             "conflict_with": ["f-gone"]},
            {"id": "f2", "text": "Pilot on June 15", "status": "conflict", "origin": "model", "source_ids": [],
             "conflict_with": ["f-gone", "f3"]},
        ]},
        {"id": "b2", "type": "history", "title": "History", "visible": True, "order": 1, "facts": [
            {"id": "f3", "text": "Pilot in July", "status": "conflict", "origin": "model", "source_ids": [],
             "conflict_with": ["f2"]},
        ]},
    ]


def test_a_partner_that_is_gone_is_dropped_and_a_lone_conflict_is_checked():
    bl = _blocks()
    assert B.drop_dangling_links(bl) == 2
    f1, f2 = bl[0]["facts"]
    assert "conflict_with" not in f1 and f1["status"] == "needs_check"
    assert f2["conflict_with"] == ["f3"] and f2["status"] == "conflict"
    assert bl[1]["facts"][0]["conflict_with"] == ["f2"]


def test_the_schema_accepts_the_links_once_they_are_cleaned():
    bad = [e for e in S.validate({"blocks": _blocks()}) if "conflict_with" in e and "unknown fact" in e]
    assert bad, "the case this guards: the schema names the missing partner"
    bl = _blocks()
    B.drop_dangling_links(bl)
    assert not [e for e in S.validate({"blocks": bl}) if "conflict_with" in e]


def test_the_build_cleans_the_links_before_it_validates():
    import inspect
    body = inspect.getsource(B)
    assert body.index("drop_dangling_links(sheet[\"blocks\"])") < body.index("errs = S.validate(sheet, P.method_names(rules))")
