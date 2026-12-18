"""W15: the tips window's learning and register actions in the core (window_actions.py), the lines Prompter.swift and
EditLog.swift write on the Mac."""
import json
import subprocess
import sys
from pathlib import Path

from livetips_m0 import window_actions as wa

M0 = Path(__file__).resolve().parents[1]


def _call(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    live = tmp_path / "proj" / "live" / "2026-12-18-standup"
    (live / ".work").mkdir(parents=True)
    md = live / "2026-12-18-0900-standup.app.md"
    md.write_text("# Standup\n", encoding="utf-8")
    inbox = tmp_path / "inbox.jsonl"
    return wa.Call({"file": str(md), "inbox": str(inbox), "title": "PM Stand-Up", "project": "proj", "call_type": "internal"},
                   {"app_version": "0.1.0"}), md, inbox


def lines(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


def test_the_rating_value_is_the_macs_and_a_bad_rating_writes_nothing(tmp_path, monkeypatch):
    # the cases of the shell's old rating() (slice 1, B12), now answered by the core
    call, md, inbox = _call(tmp_path, monkeypatch)
    wa.handle({"action": "rate", "key": "t:12", "verdict": "not_useful", "reasons": ["late", "boring", "too_long"], "comment": " a|b "}, call)
    wa.handle({"action": "rate", "key": "k", "verdict": "partly", "comment": "x" * 400}, call)
    wa.handle({"action": "rate", "key": "t:1", "verdict": "great"}, call)
    wa.handle({"action": "rate", "key": "", "verdict": "used"}, call)
    wa.handle({"action": "said", "id": 4, "key": "t:4"}, call)
    assert [l["value"] for l in lines(inbox)] == ["not_useful|t:12|r=late,too_long|c=a/b", "partly|k|c=" + "x" * 300, "used|t:4"]


def test_a_rating_is_tip_feedback_for_the_engine_and_a_record_for_learning(tmp_path, monkeypatch):
    call, md, inbox = _call(tmp_path, monkeypatch)
    wa.handle({"action": "rate", "verdict": "not_useful", "key": "k1", "reasons": ["late", "bogus"],
               "comment": "too | slow", "say": "Ask Mike about the date", "kind": "tip"}, call)
    s = lines(inbox)[0]
    assert s["kind"] == "setting" and s["key"] == "tip_feedback"
    assert s["value"] == "not_useful|k1|r=late|c=too / slow"
    rec = lines(tmp_path / "support" / "edits.jsonl")[0]
    assert rec["kind"] == "tip_rating" and rec["v"] == 2 and rec["series"] == "pmstandup"
    assert rec["surface"] == "live" and rec["reasons"] == ["late"] and rec["meeting_type"] == "internal"
    assert rec["before"] == {"text": "Ask Mike about the date"} and rec["file"] == md.name[:-3]
    assert rec["app_version"] == "0.1.0"


def test_a_bad_rating_writes_nothing(tmp_path, monkeypatch):
    call, _, inbox = _call(tmp_path, monkeypatch)
    assert wa.handle({"action": "rate", "verdict": "great", "key": "k"}, call) == []
    assert not inbox.exists()


def test_said_and_onme_and_agenda_lines(tmp_path, monkeypatch):
    call, md, inbox = _call(tmp_path, monkeypatch)
    wa.handle({"action": "said", "key": "k2"}, call)
    wa.handle({"action": "onme-toggle", "id": "m:1", "text": "Send the deck", "done": True}, call)
    wa.handle({"action": "onme-fix", "id": "m:1", "text": "Send the deck", "newText": ""}, call)
    wa.handle({"action": "agenda", "id": "a1", "title": "Budget", "state": "done"}, call)
    keys = [(l["key"], l["value"]) for l in lines(inbox)]
    assert ("tip_feedback", "used|k2") in keys
    assert ("onme_state", "Send the deck|done") in keys
    assert ("onme_fix", "Send the deck|") in keys
    assert ("agenda_state", "a1|done") in keys
    assert any(k == "card_edit" and v.startswith("onme_remove onme ") for k, v in keys)
    edits = lines(md.parent / ".work" / (md.name[:-3] + ".edits.jsonl"))
    assert [e["action"] for e in edits] == ["onme_done", "onme_remove", "agenda"]
    kinds = [r["kind"] for r in lines(tmp_path / "support" / "edits.jsonl")]
    assert kinds == ["card_onme_done", "card_onme_remove", "card_agenda"]


def test_a_card_edit_changes_the_prepared_card(tmp_path, monkeypatch):
    call, md, _ = _call(tmp_path, monkeypatch)
    cards = md.parent / ".work" / (md.name[:-3] + ".cards.json")
    cards.write_text(json.dumps([{"id": "c1", "gist": "old", "phrase": "x"}, {"id": "c2", "gist": "keep"}]), encoding="utf-8")
    wa.handle({"action": "edit", "id": "c1", "card": "c1", "kind": "card", "after": {"gist": "new", "phrase": "Say it"}}, call)
    assert json.loads(cards.read_text(encoding="utf-8"))[0] == {"id": "c1", "gist": "new", "phrase": "Say it"}
    wa.handle({"action": "edit", "id": "c2", "card": "c2", "kind": "card"} | {"action": "edit"}, call)
    c = dict(action="remove", card="c2", kind="card", key="c2")
    call.cardedit(c)
    assert [x["id"] for x in json.loads(cards.read_text(encoding="utf-8"))] == ["c1"]


def test_hide_and_pin_keep_hashed_ids_only(tmp_path, monkeypatch):
    call, md, _ = _call(tmp_path, monkeypatch)
    wa.handle({"action": "pin", "id": "tip text id", "pinned": False}, call)
    wa.handle({"action": "hide", "id": "tip text id"}, call)
    rows = lines(md.parent / ".work" / (md.name[:-3] + ".actions.jsonl"))
    assert rows[0]["action"] == "pin" and rows[0]["on"] is False
    assert rows[0]["id"] == rows[1]["id"] == wa.stored_id("tip text id")
    assert rows[0]["id"].startswith("h:") and len(rows[0]["id"]) == 18 and "tip" not in json.dumps(rows)


def test_mark_done_closes_the_register_item(tmp_path, monkeypatch):
    call, md, inbox = _call(tmp_path, monkeypatch)
    wa.handle({"action": "commitment-done", "id": "c-abc"}, call)
    reg = wa.commitments.read_events(wa.call_layout.live_folder(md))
    assert reg[-1]["op"] == "done" and reg[-1]["id"] == "c-abc" and reg[-1]["source"] == "detected"
    assert lines(inbox)[-1]["value"] == "c-abc"
    assert wa.handle({"action": "commitment-done", "id": "x"}, call) == ["register:done", "setting:commitment_closed"]


def test_speaker_names_and_context_correction(tmp_path, monkeypatch):
    call, _, inbox = _call(tmp_path, monkeypatch)
    wa.handle({"action": "name-speaker", "speakerId": "S2", "name": "Emily", "side": "them"}, call)
    wa.handle({"action": "name-speaker", "speakerId": "../x", "name": "Mike"}, call)
    wa.handle({"action": "menu", "item": "clear-speakers"}, call)
    wa.handle({"action": "correct-context", "text": "It is a sales call, not a review"}, call)
    got = lines(inbox)
    assert [(l.get("key"), l.get("value")) for l in got[:3]] == [("speaker_name", "S2|Emily"), ("speaker_side", "S2|them"),
                                                                  ("speakers_clear", True)]
    assert got[3]["kind"] == "context_correction" and got[3]["text"].startswith("It is a sales call")
    assert got[4]["kind"] == "context_restore_agenda"


def test_the_one_shot_answers_json(tmp_path, monkeypatch):
    call, md, inbox = _call(tmp_path, monkeypatch)
    req = {"msg": {"action": "said", "key": "k"}, "call": {"file": str(md), "inbox": str(inbox), "title": "T"}}
    import os
    env = dict(os.environ, LT_SUPPORT_DIR=str(tmp_path / "support"))
    p = subprocess.run([sys.executable, "-m", "livetips_m0.window_actions"], input=json.dumps(req), cwd=M0,
                       capture_output=True, text=True, env=env)
    assert json.loads(p.stdout) == {"ok": True, "did": ["setting:tip_feedback"]}
    p = subprocess.run([sys.executable, "-m", "livetips_m0.window_actions"], input=json.dumps({"msg": {"action": "said"}}),
                       cwd=M0, capture_output=True, text=True, env=env)
    assert json.loads(p.stdout)["ok"] is False


def test_series_key_and_surface_match_edit_log_swift():
    assert wa.series_key("PM Stand-Up!") == "pmstandup"
    assert wa.series_key("Щотижневий звіт") == "щотижневийзвіт"
    assert wa.surface("card_edit") == "live" and wa.surface("followup_edit") == "after" and wa.surface("x") == "other"
