"""PB-399: My focus said "Not found" for fields the same sheet has answers to (Budget, Decision maker, Next step were in
the qualification or the action items). The build now fills a focus field from another block's live fact with the same
meaning, with that fact's source; a field nobody answers stays one "not found" fact. Fixtures are invented (Orbit,
Mike Carter, Emily Parker)."""
import json
from pathlib import Path

from livetips_m0.sheet import build as B
from livetips_m0.sheet import schema as S

FOCUS = ["Budget", "Decision maker", "Next step", "Red flags"]


def quiet(**kw):
    pass


def _f(fid, label, text, status="found", sid="s-meeting", **kw):
    f = {"id": fid, "label": label, "text": text, "source_ids": [sid] if sid else [], "locator": {}, "checked_at": "t",
         "status": status, "origin": "model"}
    f.update(kw)
    return f


def _blocks():
    return [
        {"id": "b-my_focus", "type": "my_focus", "title": "My focus", "visible": True, "order": 1, "facts": [
            _f("f-focus-1", "Budget", "Not found", "not_found", None),
            _f("f-focus-2", "Decision maker", "Not found", "not_found", None),
            _f("f-focus-3", "Next step", "Not found", "not_found", None),
            _f("f-focus-4", "Red flags", "Not found", "not_found", None)]},
        {"id": "b-qualification", "type": "qualification", "title": "Qualification", "visible": True, "order": 2, "facts": [
            _f("f-q-1", "Budget", "50k approved for this year", sid="s2", value={"key": "budget", "level": "green"}),
            _f("f-q-2", "Authority", "Emily decides with the CEO", sid="s3", value={"key": "authority", "level": "green"}),
            _f("f-q-3", "Timeline", "Before Q2", value={"key": "timeline", "level": "yellow"})]},
        {"id": "b-action_items", "type": "action_items", "title": "Action items", "visible": True, "order": 3, "facts": [
            _f("f-a-1", "Next step", "Mike sends the pilot plan on Friday", sid="s4")]},
    ]


def test_a_focus_field_takes_the_answer_another_block_holds_with_its_source():
    blocks = _blocks()
    from livetips_m0.sheet import focus as FO
    n = FO.fill(blocks, FOCUS, "t2")
    foc = {f["label"]: f for f in blocks[0]["facts"]}
    assert n == 3
    assert foc["Budget"]["text"] == "50k approved for this year" and foc["Budget"]["status"] == "found"
    assert foc["Budget"]["source_ids"] == ["s2"]
    assert foc["Decision maker"]["text"] == "Emily decides with the CEO" and foc["Decision maker"]["source_ids"] == ["s3"]
    assert foc["Next step"]["text"] == "Mike sends the pilot plan on Friday" and foc["Next step"]["source_ids"] == ["s4"]
    assert foc["Budget"]["id"] == "f-focus-1"                  # the field keeps its place and its id
    assert foc["Red flags"]["status"] == "not_found"           # really nobody knows: stays as it was
    assert len(blocks[0]["facts"]) == 4
    assert [f["id"] for f in blocks[1]["facts"]] == ["f-q-1", "f-q-2", "f-q-3"]      # the source block is untouched
    assert FO.fill(blocks, FOCUS, "t3") == 0                   # nothing more to do the second time


def test_a_field_the_model_left_out_is_added_and_an_answer_the_model_gave_is_kept():
    from livetips_m0.sheet import focus as FO
    blocks = _blocks()
    blocks[0]["facts"] = [_f("f-focus-1", "budget", "Budget is 40k per the CEO", sid="s5")]   # the model's own answer
    FO.fill(blocks, FOCUS, "t")
    by = {f["label"].lower(): f for f in blocks[0]["facts"]}
    assert by["budget"]["text"] == "Budget is 40k per the CEO"
    assert by["decision maker"]["text"] == "Emily decides with the CEO" and by["next step"]["status"] == "found"
    assert len({f["id"] for f in blocks[0]["facts"]}) == len(blocks[0]["facts"])


def test_only_a_live_fact_answers_a_field():
    from livetips_m0.sheet import focus as FO
    blocks = _blocks()
    q = blocks[1]["facts"]
    q[0]["status"] = "not_found"
    q[0]["text"] = "Not found"
    q[1]["superseded_by"] = "f-q-9"
    FO.fill(blocks, FOCUS, "t")
    foc = {f["label"]: f for f in blocks[0]["facts"]}
    assert foc["Budget"]["status"] == "not_found" and foc["Decision maker"]["status"] == "not_found"
    assert foc["Next step"]["status"] == "found"


def test_the_build_fills_my_focus_from_the_qualification(tmp_path):
    root = tmp_path / "Orbit"
    (root / "live").mkdir(parents=True)
    req = {"preset": "blank", "route": "fake", "language": "en", "auto_sources": False,
           "blocks": ["header", "my_focus", "qualification", "action_items"], "focus": FOCUS,
           "meeting": {"title": "Orbit demo", "start": "2026-11-26T10:00:00+02:00"},
           "participants": {"ours": [{"name": "Mike Carter"}], "theirs": [{"name": "Emily Parker", "company": "Orbit"}]},
           "project": {"slug": "orbit", "root": str(root)}, "today": "2026-11-25", "sources": [],
           "base": str(root / "live" / "prep-2026-11-26-1000-orbit-demo")}
    answer = {"goal": "Agree the pilot", "blocks": {
        "my_focus": [{"label": f, "text": "Not found", "status": "not_found"} for f in FOCUS],
        "qualification": [
            {"label": "Budget", "text": "50k approved for this year", "source_ids": ["s-meeting"], "value": {"key": "budget", "level": "green"}},
            {"label": "Authority", "text": "Emily decides with the CEO", "source_ids": ["s-meeting"], "value": {"key": "authority", "level": "green"}}],
        "action_items": [{"label": "Next step", "text": "Mike sends the pilot plan on Friday", "source_ids": ["s-meeting"]}]}}
    res = B.build(req, emit=quiet, responder=lambda s, u: json.dumps(answer))
    assert res.get("done"), res
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    assert S.validate(sheet) == []
    foc = {f["label"]: f for f in next(b for b in sheet["blocks"] if b["type"] == "my_focus")["facts"]}
    assert foc["Budget"]["text"] == "50k approved for this year" and foc["Budget"]["status"] == "found"
    assert foc["Decision maker"]["text"] == "Emily decides with the CEO" and foc["Decision maker"]["source_ids"] == ["s-meeting"]
    assert foc["Next step"]["status"] == "found"
    assert not any(f["status"] == "found" for f in [foc.get("Red flags", {"status": "not_found"})])
