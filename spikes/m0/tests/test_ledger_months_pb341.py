"""PB-341: the spend ledger rotates by month and every reader sums the current file (from the last offset) plus the
archives, by the `at` month of each line."""
import json
import threading
import time

import pytest

from livetips_m0 import cost
from livetips_m0.ask_spend import SpendBook
from livetips_m0.cost import ProviderCaps, month_sums, rotate_ledger

THIS = time.strftime("%Y-%m")
LAST = cost.shift_month(THIS, -1)


def line(month, route="api", usd=1.0, job="live", day="10", **extra):
    o = {"at": month + "-" + day + "T10:00:00+0200", "job": job, "route": route, "model": "m", "usd": usd}
    o.update(extra)
    return json.dumps(o) + "\n"


def names(d):
    return sorted(p.name for p in d.iterdir() if p.name.startswith("spend-ledger"))


def all_lines(d):
    n = 0
    for p in d.iterdir():
        if p.name.startswith("spend-ledger"):
            n += sum(1 for x in p.read_bytes().split(b"\n") if x.strip())
    return n


def test_month_total_counts_lines_of_the_month_that_sit_in_an_archive(tmp_path):
    # the legacy single file was renamed whole: it holds older months and some of this month
    (tmp_path / ("spend-ledger-%s.jsonl" % THIS)).write_text(
        line("2001-01", usd=50.0) + line(THIS, usd=1.0) + line(THIS, route="openai", usd=0.25), encoding="utf-8")
    (tmp_path / "spend-ledger.jsonl").write_text(line(THIS, usd=0.5) + line(THIS, route="gemini", usd=0.1), encoding="utf-8")
    spent = ProviderCaps({"claude": 1, "openai": 1, "gemini": 1}, tmp_path / "spend-ledger.jsonl").month_spent()
    assert spent == pytest.approx({"claude": 1.5, "openai": 0.25, "gemini": 0.1})


def test_spend_book_and_judge_and_ai_setup_follow_the_archives(tmp_path):
    from livetips_m0 import ai_setup, quality_judge
    (tmp_path / ("spend-ledger-%s.jsonl" % THIS)).write_text(
        line(THIS, usd=2.0, job="ask", token="t1") + line(THIS, usd=0.3, job="judge"), encoding="utf-8")
    (tmp_path / "spend-ledger.jsonl").write_text(line(THIS, usd=0.5, job="ask", token="t1"), encoding="utf-8")
    book = SpendBook(str(tmp_path), {"claude": 10.0}, "t1", 5.0)
    f = book.figures("api")
    assert f["cap"]["spent_usd"] == pytest.approx(2.8) and f["app_ceiling"]["spent_usd"] == pytest.approx(2.5)
    assert quality_judge.month_judge_usd(tmp_path / "spend-ledger.jsonl", THIS) == pytest.approx(0.3)
    (tmp_path / "state").mkdir()
    for p in list(tmp_path.glob("spend-ledger*")):
        p.rename(tmp_path / "state" / p.name)
    assert ai_setup.month_spend(tmp_path)["claude"] == pytest.approx(2.8)


def test_only_new_bytes_are_read_and_a_half_line_waits(tmp_path, monkeypatch):
    p = tmp_path / "spend-ledger.jsonl"
    p.write_text(line(THIS) * 3, encoding="utf-8")
    seen = []
    real = cost._scan
    monkeypatch.setattr(cost, "_scan", lambda lines, acc: (seen.append(len(lines)), real(lines, acc))[1])
    assert month_sums(p)[("api", "live", None)] == 3.0
    assert seen == [3]
    assert month_sums(p)[("api", "live", None)] == 3.0 and seen == [3]          # nothing new: nothing read
    full = line(THIS)
    with open(p, "ab") as f:
        f.write(full[:20].encode())                                              # half a line
    assert month_sums(p)[("api", "live", None)] == 3.0 and seen == [3]
    with open(p, "ab") as f:
        f.write(full[20:].encode() + line(THIS).encode())
    assert month_sums(p)[("api", "live", None)] == 5.0 and seen == [3, 2]       # only the two new lines
    p.write_text(line(THIS, usd=7.0), encoding="utf-8")                          # a shorter file: a full pass
    assert month_sums(p)[("api", "live", None)] == 7.0


def test_50000_lines_equal_a_full_parse_and_the_next_call_reads_little(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    rows = [line(THIS if i % 5 else LAST, route=("api", "openai", "gemini", "code")[i % 4], usd=round(0.0001 * (i % 97), 6),
                 job=("live", "prep", "ask")[i % 3], token="t%d" % (i % 3)) for i in range(50000)]
    p.write_text("".join(rows), encoding="utf-8")
    want = {}
    for r in rows:
        o = json.loads(r)
        pr = cost.ROUTE_PROVIDER.get(o["route"])
        if pr and o["at"][:7] == THIS:
            want[pr] = want.get(pr, 0.0) + o["usd"]
    got = ProviderCaps({"claude": 1}, p).month_spent()
    assert got == pytest.approx(want, rel=1e-9)
    with open(p, "a", encoding="utf-8") as f:
        f.write(line(THIS, usd=1.0))
    assert ProviderCaps({"claude": 1}, p).month_spent()["claude"] == pytest.approx(want["claude"] + 1.0)


def test_rotation_names_the_archive_after_the_newest_line_and_loses_nothing(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    p.write_text(line("2001-01") + line(LAST, usd=3.0), encoding="utf-8")
    assert month_sums(p) == {}                                                   # nothing of this month yet
    assert names(tmp_path) == ["spend-ledger-%s.jsonl" % LAST]                   # the current file is gone
    assert all_lines(tmp_path) == 2
    p.write_text(line(THIS, usd=1.0), encoding="utf-8")                          # the next writer starts a new file
    assert month_sums(p)[("api", "live", None)] == 1.0 and len(names(tmp_path)) == 2


def test_rotation_never_overwrites_an_archive(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    taken = tmp_path / ("spend-ledger-%s.jsonl" % LAST)
    taken.write_text(line(LAST, usd=9.0), encoding="utf-8")
    p.write_text(line(LAST, usd=3.0), encoding="utf-8")
    assert rotate_ledger(p, THIS) is True
    assert taken.read_text(encoding="utf-8") == line(LAST, usd=9.0)
    assert (tmp_path / ("spend-ledger-%s-2.jsonl" % LAST)).read_text(encoding="utf-8") == line(LAST, usd=3.0)
    assert rotate_ledger(p, THIS) is True                                        # nothing to rotate any more
    p.write_text(line(THIS), encoding="utf-8")
    assert rotate_ledger(p, THIS) is True and p.exists()                         # the current month stays


def test_a_line_appended_during_the_rotation_is_never_lost(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    p.write_text(line(LAST) * 200, encoding="utf-8")
    stop, wrote = threading.Event(), []

    def writer():
        i = 0
        while not stop.is_set():
            with open(p, "a", encoding="utf-8") as f:       # the way the engine writes: open, one line, close
                f.write(line(THIS, usd=0.01, job="w%d" % i))
            wrote.append(i)
            i += 1
    t = threading.Thread(target=writer)
    t.start()
    time.sleep(0.05)
    assert wrote                                             # this month's lines are already the newest ones
    assert rotate_ledger(p, cost.shift_month(THIS, 1)) is True      # so rotate as at the next month: a real rename
    time.sleep(0.05)
    stop.set()
    t.join()
    assert "spend-ledger-%s.jsonl" % THIS in names(tmp_path)
    assert all_lines(tmp_path) == 200 + len(wrote)
    got = month_sums(p)
    assert sum(v for (_r, job, _t), v in got.items() if job and job.startswith("w")) == pytest.approx(0.01 * len(wrote))


def test_a_line_through_an_old_handle_lands_in_the_archive_and_still_counts(tmp_path):
    p = tmp_path / "spend-ledger.jsonl"
    p.write_text(line(LAST), encoding="utf-8")
    with open(p, "a", encoding="utf-8") as old:             # opened before the rename
        if cost.os.name == "nt":
            pytest.skip("Windows refuses the rename of a file that is open: the next check tries again")
        assert rotate_ledger(p, THIS) is True
        old.write(line(THIS, usd=4.0))
    assert not p.exists() and month_sums(p)[("api", "live", None)] == 4.0


def test_call_model_calls_reads_last_months_archive(tmp_path):
    from livetips_m0.routing import call_model_calls
    (tmp_path / ("spend-ledger-%s.jsonl" % LAST)).write_text(line(LAST, job="after_notes", call="c1"), encoding="utf-8")
    (tmp_path / "spend-ledger.jsonl").write_text(line(THIS, job="after_notion", call="c1") + line(THIS, call="c2"), encoding="utf-8")
    assert call_model_calls(str(tmp_path / "ai-routes.json"), "c1") == {"calls": 2, "by_stage": {"after_notes": 1, "after_notion": 1}}
