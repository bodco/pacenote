"""PB-112 (SX5): with Sales on, the preparation follows the call's method. Every criterion not known yet gets a
question for the call and a Gaps row (what is known with its source, what is missing, where else to look, the
question); an unknown criterion reads "unknown, ask on the call", never "Not found". Sales off: the sheet is prepared
as before. The app side (the request's sales flag, the status chip) is in CoreChecks salesPrepPB112."""
import copy
import json
from pathlib import Path

from livetips_m0.rules import Rules
from livetips_m0.sheet import build as B
from livetips_m0.sheet import method_gaps as MG
from livetips_m0.sheet import presets as P
from livetips_m0.sheet import readiness as R
from livetips_m0.sheet import schema as S

from test_sheet_pipeline_0100 import ANSWER, _project, _req, quiet

TODAY = "2026-11-26"


def _sheet(method="bant", lang="en", sales=True, preset="sales_intro"):
    rules = P.load_rules()
    s = P.new_sheet(rules, preset, {"start": "2026-11-27T17:00:00+02:00", "title": "Intro"},
                    {"ours": [{"name": "Mike Carter"}], "theirs": [{"name": "Emily Parker"}]}, lang)
    s["sources"] = [{"id": "s1", "n": 1, "type": "file", "path": "/tmp/notes.md", "title": "notes.md", "access": "ok",
                     "used": "full"}]
    qual = _block(s, "qualification")
    if qual is not None:
        qual["method"] = method
    if sales:
        s["sales"] = {"method": method}
    return rules, s


def _block(s, t):
    return next((b for b in s["blocks"] if b["type"] == t), None)


def _ids(s, t):
    return [f["id"] for f in (_block(s, t) or {}).get("facts") or []]


def _fact(fid, key, level, text, status="found", sources=("s1",), **kw):
    f = {"id": fid, "label": key.title(), "text": text, "source_ids": list(sources), "locator": {},
         "checked_at": TODAY, "status": status, "origin": "model", "value": {"key": key, "level": level}}
    f.update(kw)
    return f


# ---- acceptance 1: questions for the call come from the chosen method's criteria

def test_questions_come_from_the_methods_open_criteria():
    rules, s = _sheet("spiced")
    _block(s, "qualification")["facts"] = [_fact("f-q1", "situation", "green", "Three in-house developers")]
    R.apply(s, rules, TODAY)
    crit = [c["key"] for c in rules["sales_methods"]["spiced"]["criteria"]]
    assert _ids(s, "questions") == ["q-method-" + k for k in crit if k != "situation"]
    q = {f["value"]["key"]: f for f in _block(s, "questions")["facts"]}
    assert q["pain"]["text"] == rules["sales_methods"]["spiced"]["criteria"][1]["ask"]["en"][0]
    assert q["pain"]["origin"] == "readiness" and q["pain"]["label"] == "Pain"
    assert S.validate(s, P.method_names(rules)) == []


def test_the_budget_question_of_the_settings_is_not_doubled():
    rules, s = _sheet("bant")
    R.apply(s, rules, TODAY)
    qs = _ids(s, "questions")
    assert "q-readiness-budget" in qs and "q-method-budget" not in qs
    assert {"q-method-authority", "q-method-need", "q-method-timeline"} <= set(qs)


# ---- acceptance 2: a Gaps row per criterion: known with source, missing, where else to look, the question

def test_a_gaps_row_per_open_criterion_in_the_methods_order():
    rules, s = _sheet("bant")
    _block(s, "qualification")["facts"] = [
        _fact("f-q1", "budget", "yellow", "Somewhere around $40k, not approved yet", from_web=True),
        _fact("f-q2", "need", "green", "Manual reports take two days a month"),
        _fact("f-q3", "authority", "unknown", "Not found", status="not_found", sources=())]
    R.apply(s, rules, TODAY)
    rows = _block(s, "gaps")["facts"]
    assert [r["id"] for r in rows] == ["f-gap-crit-budget", "f-gap-crit-authority", "f-gap-crit-timeline"]
    budget, authority, timeline = rows
    assert budget["label"] == "Budget: partly known"
    assert budget["text"].startswith("Known: Somewhere around $40k, not approved yet. Missing: ")
    assert budget["source_ids"] == ["s1"] and budget["about"] == "f-q1"
    assert budget["from_web"] is True                                   # PB-37: copies a researched fact's text
    assert "Where else to look: the CRM (deal and contacts), earlier calls of this client." in budget["text"]
    assert budget["text"].endswith("Ask: Is there a budget for this already?")
    assert authority["label"] == "Authority: unknown, ask on the call"
    assert "Known:" not in authority["text"] and authority["source_ids"] == []
    assert "LinkedIn (by hand)" in authority["text"]
    assert timeline["value"] == {"key": "timeline", "level": "unknown", "look": ["crm", "previous_calls", "site"],
                                 "ask": "When would you like this to be live?"}
    assert "about" not in timeline                                      # no fact at all for the criterion
    assert S.validate(s, P.method_names(rules)) == []


def test_every_criterion_has_a_place_to_look_and_a_question_in_both_languages():
    rules = P.load_rules()
    g = rules["sales_gaps"]
    for w in ("unknown", "partial", "risk", "known", "missing", "look", "ask"):
        assert g["words"][w]["en"] and g["words"][w]["uk"], w
    assert set(g["places"]) == {"crm", "previous_calls", "site", "linkedin"}
    for keys in g["look"].values():
        assert keys and set(keys) <= set(g["places"]), keys
    for m, spec in rules["sales_methods"].items():
        for c in spec["criteria"]:
            for lang in ("en", "uk"):
                r = MG.row(c, "unknown", None, g, lang, TODAY)
                assert r["value"]["look"] and r["value"]["ask"], (m, c["key"], lang)
    text = json.dumps(g, ensure_ascii=False)
    assert chr(0x2014) not in text and chr(0x2013) not in text


# ---- acceptance 3: unknown reads "unknown, ask on the call", never a "Not found" wall

def test_all_unknown_is_a_list_of_questions_not_a_not_found_wall(tmp_path):
    # the pilot case: the sources say nothing about the criteria
    root, a, b = _project(tmp_path)
    ans = copy.deepcopy(ANSWER)
    ans["blocks"]["qualification"] = [
        {"label": k.title(), "text": "Not found", "source_ids": [], "status": "not_found", "value": {"key": k, "level": "unknown"}}
        for k in ("budget", "authority", "need", "timeline")]
    res = B.build(_req(root, a, b, method="bant", sales=True), emit=quiet, responder=lambda s, u: json.dumps(ans))
    assert res.get("done"), res
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    assert S.validate(sheet) == [] and sheet["sales"] == {"method": "bant"}
    gaps = _block(sheet, "gaps")["facts"]
    assert [g["id"] for g in gaps[:4]] == ["f-gap-crit-" + k for k in ("budget", "authority", "need", "timeline")]
    assert all(g["label"].endswith(": unknown, ask on the call") for g in gaps[:4])
    assert not any(g["label"].startswith("Not found: Qualification") for g in gaps)
    assert all(f["value"]["ask"] for f in _block(sheet, "qualification")["facts"])
    md = Path(res["sheet"].replace(".sheet.json", ".sheet.md")).read_text(encoding="utf-8")
    assert "**Budget:** Unknown, ask on the call: Is there a budget for this already?" in md
    assert "**Budget:** Not found" not in md


def test_ukrainian_sheet_gets_ukrainian_rows_and_questions():
    rules, s = _sheet("bant", lang="uk")
    R.apply(s, rules, TODAY)
    row = _block(s, "gaps")["facts"][0]
    assert row["label"] == "Бюджет: невідомо, спитайте на дзвінку"
    assert "Де ще пошукати: CRM (угода і контакти)" in row["text"] and "Спитайте: Чи є вже бюджет на це?" in row["text"]
    assert next(f for f in _block(s, "questions")["facts"] if f["id"] == "q-method-authority")["label"] == "Повноваження"


# ---- the rows follow the criteria: idempotent, known closes, edits and deletes stay, a method change follows

def test_apply_is_idempotent_and_a_known_criterion_closes_its_row_and_question():
    rules, s = _sheet("bant")
    R.apply(s, rules, TODAY)
    once = copy.deepcopy(s)
    R.apply(s, rules, TODAY)
    assert s == once
    _block(s, "qualification")["facts"] = [_fact("f-q1", "timeline", "green", "Live by March")]
    R.apply(s, rules, TODAY)
    assert "f-gap-crit-timeline" not in _ids(s, "gaps") and "q-method-timeline" not in _ids(s, "questions")


def test_edited_and_deleted_ones_are_respected():
    rules, s = _sheet("bant")
    R.apply(s, rules, TODAY)
    q = next(f for f in _block(s, "questions")["facts"] if f["id"] == "q-method-need")
    q["status"], q["text"] = "edited", "What breaks if this waits a quarter?"
    _block(s, "questions")["facts"] = [f for f in _block(s, "questions")["facts"] if f["id"] != "q-method-authority"]
    s["deleted_facts"] = ["q-method-authority"]
    _block(s, "qualification")["facts"] = [_fact("f-q1", "need", "green", "Reports take two days")]
    R.apply(s, rules, TODAY)
    qs = {f["id"]: f for f in _block(s, "questions")["facts"]}
    assert qs["q-method-need"]["text"] == "What breaks if this waits a quarter?"     # the PM's edit stays
    assert "q-method-authority" not in qs                                          # deleted: never back


def test_a_deleted_budget_question_or_gaps_block_is_not_replaced():
    rules, s = _sheet("bant")
    s["deleted_facts"] = ["q-readiness-budget"]          # the settings' budget question, deleted by the PM
    s["blocks"] = [b for b in s["blocks"] if b["type"] != "gaps"]
    R.apply(s, rules, TODAY)
    assert "q-method-budget" not in _ids(s, "questions") and "q-readiness-budget" not in _ids(s, "questions")
    assert "q-method-authority" in _ids(s, "questions")
    assert _block(s, "gaps") is None                     # never put back by itself
    assert S.validate(s, P.method_names(rules)) == []


def test_only_the_not_found_rows_of_qualification_give_way():
    # with Sales on, "Sources disagree" and "Old" rows of Qualification stay; only its "Not found" rows go
    blocks = [{"id": "b-qualification", "type": "qualification", "title": "Qualification"},
              {"id": "b-contact", "type": "contact", "title": "About the contact"}]
    facts = {"qualification": [_fact("f-q1", "budget", "green", "$40k", status="conflict"),
                               _fact("f-q2", "need", "green", "Reports", status="stale"),
                               _fact("f-q3", "authority", "unknown", "Not found", status="not_found", sources=())],
             "contact": [_fact("f-c1", "role", "unknown", "Not found", status="not_found", sources=())]}
    on = [g["label"] for g in B.gap_facts(facts, blocks, TODAY, ("qualification",))]
    assert on == ["Sources disagree: Qualification", "Old: Qualification", "Not found: About the contact"]
    off = [g["label"] for g in B.gap_facts(facts, blocks, TODAY)]
    assert off == ["Sources disagree: Qualification", "Old: Qualification", "Not found: Qualification",
                   "Not found: About the contact"]                                # Sales off: as before


def test_a_method_change_without_a_rebuild_follows():
    rules, s = _sheet("bant")
    R.apply(s, rules, TODAY)
    _block(s, "qualification")["method"] = "spiced"
    R.apply(s, rules, TODAY)
    spiced = [c["key"] for c in rules["sales_methods"]["spiced"]["criteria"]]
    assert [f["value"]["key"] for f in _block(s, "gaps")["facts"]] == spiced
    assert not any(f["id"] in ("q-method-authority", "q-method-timeline") for f in _block(s, "questions")["facts"])


def test_hidden_or_missing_qualification_adds_nothing():
    rules, s = _sheet("bant")
    _block(s, "qualification")["visible"] = False
    R.apply(s, rules, TODAY)
    assert not any(i.startswith(("q-method-", "f-gap-crit-")) for b in s["blocks"] for i in _ids(s, b["type"]))
    rules, s = _sheet("bant", preset="upsell")          # no Qualification block in the preset
    R.apply(s, rules, TODAY)
    assert not any(i.startswith(("q-method-", "f-gap-crit-")) for b in s["blocks"] for i in _ids(s, b["type"]))


# ---- acceptance 4: Sales off, the preparation is unchanged

def test_sales_off_keeps_the_old_preparation(tmp_path):
    root, a, b = _project(tmp_path)
    res = B.build(_req(root, a, b, method="bant"), emit=quiet, responder=lambda s, u: json.dumps(ANSWER))
    assert res.get("done"), res
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    assert "sales" not in sheet and S.validate(sheet) == []
    ids = [f["id"] for bl in sheet["blocks"] for f in bl.get("facts") or []]
    assert not any(i.startswith(("q-method-", "f-gap-crit-")) for i in ids)
    assert not any("ask" in (f.get("value") or {}) for bl in sheet["blocks"] for f in bl.get("facts") or [])
    assert any(g["label"] == "Not found: Qualification" for g in _block(sheet, "gaps")["facts"])     # as before
    assert "q-readiness-budget" in ids


def test_a_refresh_keeps_or_turns_off_sales(tmp_path):
    root, a, b = _project(tmp_path)
    req = _req(root, a, b, method="bant", sales=True)
    assert B.build(req, emit=quiet, responder=lambda s, u: json.dumps(ANSWER)).get("done")
    path = Path(req["base"] + ".sheet.json")
    # a Refresh without the flag (the block menu without a call) keeps Sales on
    assert B.build(_req(root, a, b, method="bant"), refresh=True, emit=quiet, responder=lambda s, u: json.dumps(ANSWER)).get("done")
    again = json.loads(path.read_text(encoding="utf-8"))
    assert again["sales"] == {"method": "bant"} and "f-gap-crit-budget" in _ids(again, "gaps")
    # Sales turned off: the next build takes it all back
    assert B.build(_req(root, a, b, method="bant", sales=False), refresh=True, emit=quiet,
                   responder=lambda s, u: json.dumps(ANSWER)).get("done")
    off = json.loads(path.read_text(encoding="utf-8"))
    ids = [f["id"] for bl in off["blocks"] for f in bl.get("facts") or []]
    assert "sales" not in off and not any(i.startswith(("q-method-", "f-gap-crit-")) for i in ids)
    assert S.validate(off) == []


# ---- review round 1

def test_a_criterion_the_pm_typed_in_is_known_with_their_text():
    # the app's edit keeps value.level "unknown" (no level picker): the row must not say "unknown" and drop the text
    rules, s = _sheet("bant")
    _block(s, "qualification")["facts"] = [
        _fact("f-q1", "budget", "unknown", "$40k approved by the CFO", status="edited", sources=())]
    R.apply(s, rules, TODAY)
    row = next(f for f in _block(s, "gaps")["facts"] if f["id"] == "f-gap-crit-budget")
    assert row["label"] == "Budget: partly known"
    assert row["text"].startswith("Known: $40k approved by the CFO. Missing: ")
    assert "ask" not in _block(s, "qualification")["facts"][0]["value"]


def test_a_red_criterion_is_known_a_risk_not_partly_known():
    rules, s = _sheet("bant")
    _block(s, "qualification")["facts"] = [_fact("f-q1", "budget", "red", "No budget this year")]
    R.apply(s, rules, TODAY)
    row = next(f for f in _block(s, "gaps")["facts"] if f["id"] == "f-gap-crit-budget")
    assert row["label"] == "Budget: known, a risk"
    assert row["text"].startswith("Known: No budget this year. Where else to look: ") and "Missing:" not in row["text"]
    rules, s = _sheet("bant", lang="uk")
    _block(s, "qualification")["facts"] = [_fact("f-q1", "budget", "red", "Цього року бюджету немає")]
    R.apply(s, rules, TODAY)
    assert _block(s, "gaps")["facts"][0]["label"] == "Бюджет: відомо, ризик"


def test_an_approach_method_gets_no_rows_and_keeps_the_not_found_rows(tmp_path):
    # Challenger lists the seller's own moves (judge: seller): nothing to find out about the client before the call
    rules, s = _sheet("challenger")
    R.apply(s, rules, TODAY)
    assert not any(i.startswith(("q-method-", "f-gap-crit-")) for b in s["blocks"] for i in _ids(s, b["type"]))
    root, a, b = _project(tmp_path)
    ans = copy.deepcopy(ANSWER)
    ans["blocks"]["qualification"] = [{"label": "Teach", "text": "Not found", "source_ids": [], "status": "not_found",
                                       "value": {"key": "teach", "level": "unknown"}}]
    res = B.build(_req(root, a, b, method="challenger", sales=True), emit=quiet, responder=lambda s, u: json.dumps(ans))
    assert res.get("done"), res
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    gaps = _block(sheet, "gaps")["facts"]
    assert any(g["label"] == "Not found: Qualification" for g in gaps)           # nothing replaces them: they stay
    assert not any(g["id"].startswith("f-gap-crit-") for g in gaps)


def test_a_hidden_qualification_keeps_its_not_found_rows():
    rules, s = _sheet("bant")
    assert MG.prepares(s, rules)
    _block(s, "qualification")["visible"] = False
    assert not MG.prepares(s, rules)                     # build.py then keeps Qualification's "Not found" rows
    rules, s = _sheet("bant", sales=False)
    assert not MG.prepares(s, rules)


def _client_questions(rules, method, lang="en"):
    qs = ["How long does the rollout usually take to go live?", "Who else should be in the room for this decision?",
          "Is there a budget approved for the pilot?", "What problem does the team want to solve first?",
          "How do you measure the success of the current reporting?", "What happens if nothing changes this year?"]
    for c in rules["sales_methods"][method]["criteria"]:
        qs += list((c.get("ask") or {}).get(lang) or [])          # the worst case: the client asks our own question
    return qs


def test_the_live_brief_does_not_take_a_question_as_answered_with_sales_on(tmp_path):
    from livetips_m0.engine import brief_covers
    from livetips_m0.sheet.derive import render_md
    rules = P.load_rules()
    blocks = _req(tmp_path, "a", "b")["blocks"]
    # with an agenda block the questions are a plain list; without one they are the checklist (the agenda strip reads
    # it, so the method's questions stay there and brief_covers() skips their lines)
    for layout in (blocks, [x for x in blocks if x != "agenda"]):
        for method in ("bant", "spiced", "meddpicc"):
            briefs = {}
            for on in (False, True):
                root, a, b = _project(tmp_path / f"{len(layout)}-{method}-{on}")
                res = B.build(_req(root, a, b, method=method, sales=on, blocks=layout), emit=quiet,
                              responder=lambda s, u: json.dumps(ANSWER))
                assert res.get("done"), res
                sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
                assert ("sales" in sheet) is on
                briefs[on] = render_md(sheet, for_brief=True)
            assert "f-gap-crit-" not in briefs[True] and "ask on the call" not in briefs[True].lower()
            if "agenda" not in layout:
                assert "<!-- agenda:q-method-" in briefs[True]            # still on the strip
            for q in _client_questions(rules, method):
                assert brief_covers(q, briefs[True]) == brief_covers(q, briefs[False]), (layout, method, q)
