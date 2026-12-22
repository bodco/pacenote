"""W15 (parity C5): the follow-up learns on Windows as on the Mac (rules/learning.yaml): the PM's recurring
corrections go into a new draft, an instruction and the hand edits are logged to edits.jsonl."""
import json

from livetips_m0 import followup, followup_learn


def call(d, name, title="Weekly sync with Mike"):
    md = d / (name + ".md")
    md.write_text("# Live transcript: {}\n- Start: 2026-12-21 10:00\n\n[10:01:00] Mike (en): Send the plan.\n".format(title),
                  encoding="utf-8")
    return md


def js(d, name, subject, body):
    p = d / name
    p.write_text(json.dumps({"subject": subject, "body": body}), encoding="utf-8")
    return p


def records(d):
    p = d / "support" / "edits.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_hand_edits_are_the_lines_removed_and_added():
    assert followup_learn.hand_edits({"subject": "Plan", "body": "Hi Mike,\nPricing is attached.\nThanks"},
                                     {"subject": "Plan", "body": "Hi Mike,\nThanks"}) == (["Pricing is attached."], [])
    assert followup_learn.hand_edits({"subject": "A", "body": "b"}, {"subject": "A", "body": "b"}) == ([], [])


def test_an_instruction_on_two_calls_becomes_a_lesson_of_the_next_draft(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    prompts = []

    def fake_ask(system, user, model, max_tokens, provider):
        prompts.append(system)
        return {"subject": "Plan", "body": "Draft"}, None

    monkeypatch.setattr(followup, "ask_json", fake_ask)
    cur = js(tmp_path, "draft.json", "Plan", "Draft")
    for n in ("a", "b"):
        assert followup.main(["--md", str(call(tmp_path, n)), "--learn", "--draft", str(cur),
                              "--instruction", "drop the pricing line"]) == 0
    assert [r["kind"] for r in records(tmp_path)] == ["followup_instruction"] * 2
    assert records(tmp_path)[0]["title"] == "Weekly sync with Mike" and records(tmp_path)[0]["text"] == "drop the pricing line"
    assert followup.main(["--md", str(call(tmp_path, "c")), "--learn"]) == 0
    assert "drop the pricing line" in prompts[-1] and "Recurring corrections" in prompts[-1]
    outs = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert outs[-1]["lessons"] == 1 and outs[0]["lessons"] == 0


def test_without_learn_nothing_is_logged_and_no_lesson_is_read(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    prompts = []
    monkeypatch.setattr(followup, "ask_json", lambda s, *a: (prompts.append(s), ({"body": "Draft"}, None))[1])
    cur = js(tmp_path, "draft.json", "Plan", "Draft")
    for n in ("a", "b"):
        assert followup.main(["--md", str(call(tmp_path, n)), "--draft", str(cur), "--instruction", "shorter please"]) == 0
    assert records(tmp_path) == []
    assert followup.main(["--md", str(call(tmp_path, "c"))]) == 0
    assert "Recurring corrections" not in prompts[-1]
    assert "lessons" not in json.loads(capsys.readouterr().out.splitlines()[-1])


def test_edits_only_logs_the_hand_edits_and_asks_no_ai(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    monkeypatch.setattr(followup, "ask_json", lambda *a: (_ for _ in ()).throw(AssertionError("no AI")))
    md = call(tmp_path, "a")
    written = js(tmp_path, "w.json", "Plan", "Hi Mike,\nPricing is attached.\nThanks")
    now = js(tmp_path, "n.json", "Plan", "Hi Mike,\nThanks, Emily")
    assert followup.main(["--md", str(md), "--learn", "--edits-only", "--written", str(written), "--draft", str(now)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "logged": True}
    r = records(tmp_path)[0]
    assert r["kind"] == "followup_edit" and r["removed"] == ["Pricing is attached.", "Thanks"] and r["added"] == ["Thanks, Emily"]
    assert followup.main(["--md", str(md), "--learn", "--edits-only", "--written", str(now), "--draft", str(now)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "logged": False}
    assert len(records(tmp_path)) == 1
