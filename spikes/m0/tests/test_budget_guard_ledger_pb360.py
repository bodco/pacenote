"""PB-360: the tips engine's counter never replaces a file that is not a counter (the usage ledger)."""
import json
import time

from livetips_m0.cost import BudgetGuard

USAGE = [json.dumps({"ts": 1, "job": "tips", "model": "claude-haiku-5-5", "usd": 0.01, "who": "Mike"}),
         json.dumps({"ts": 2, "job": "prep", "model": "claude-haiku-5-5", "usd": 0.02, "who": "Emily"})]


def _month():
    return time.strftime("%Y-%m")


def test_usage_lines_survive_a_charge_with_the_ledger_path(tmp_path):
    # the old Windows shell config: budget.ledger was the usage ledger itself
    p = tmp_path / "spend-ledger.jsonl"
    text = "\n".join(USAGE) + "\n"
    p.write_text(text, encoding="utf-8")
    g = BudgetGuard(str(p), 2.0, 5.0, 100.0)
    g.add(0.5)
    assert p.read_text(encoding="utf-8") == text
    assert not list(tmp_path.glob("*.tmp"))
    assert g.month_spent() == 0.5          # kept in memory
    g.add(0.25)
    assert g.month_spent() == 0.75 and g.call_spent == 0.75
    assert g.state() == "ok"


def test_the_hard_limit_still_works_while_the_file_is_unreadable(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    p.write_text("\n".join(USAGE) + "\n", encoding="utf-8")
    g = BudgetGuard(str(p), 50.0, 50.0, 1.0)
    g.add(1.5)
    assert g.state() == "hard"


def test_a_single_usage_row_and_garbage_are_not_counters(tmp_path):
    for body in (USAGE[0], "not json", "[1, 2]", '{"2026-12": "x"}'):
        p = tmp_path / "x.json"
        p.write_text(body, encoding="utf-8")
        BudgetGuard(str(p), 2.0, 5.0, 100.0).add(1.0)
        assert p.read_text(encoding="utf-8") == body


def test_the_counter_file_works_as_before(tmp_path):
    p = tmp_path / "state" / "spend.json"
    g = BudgetGuard(str(p), 2.0, 5.0, 100.0)
    g.add(1.0)
    g.add(0.5)
    assert json.loads(p.read_text(encoding="utf-8")) == {_month(): 1.5}
    assert BudgetGuard(str(p), 2.0, 5.0, 100.0).month_spent() == 1.5
    p.write_text("", encoding="utf-8")      # an empty file is a fresh counter
    BudgetGuard(str(p), 2.0, 5.0, 100.0).add(0.1)
    assert json.loads(p.read_text(encoding="utf-8")) == {_month(): 0.1}


def test_add_never_raises_into_a_tip(tmp_path):
    p = tmp_path / "dir"
    p.mkdir()                               # the ledger path is a folder: reading and writing fail
    g = BudgetGuard(str(p), 2.0, 5.0, 100.0)
    g.add(0.3)
    assert g.call_spent == 0.3


def test_the_shell_config_keeps_the_ledger_and_counts_in_spend_json(tmp_path):
    # the Windows shell's budget.ledger is state/spend.json; the usage ledger lies next to it
    led = tmp_path / "spend-ledger.jsonl"
    text = "\n".join(USAGE) + "\n"
    led.write_text(text, encoding="utf-8")
    g = BudgetGuard(str(tmp_path / "spend.json"), 2.0, 5.0, 100.0)
    g.add(0.4)
    assert led.read_bytes() == text.encode("utf-8")
    assert json.loads((tmp_path / "spend.json").read_text(encoding="utf-8")) == {_month(): 0.4}
