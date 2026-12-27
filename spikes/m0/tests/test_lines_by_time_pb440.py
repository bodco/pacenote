"""PB-440: the saved transcript goes by time. A mic line waits up to mic_hold for a possible echo while a line of the
call side is written at once, so the client's quick answer landed above the owner's question. Writer.close puts the
rows this writer appended in time order; rows never cross a marker (pause, mute, call started, call continued), and a
row already written never moves while the call runs (readers follow the file by offset)."""
import datetime as dt
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "recorder" / "src"))

Q = "Can we start the pilot on Monday?"
A = "Yes, that works for us."


@pytest.fixture(scope="module")
def T():
    import transcriber
    return transcriber


def _writer(T, md, header="# Live transcript: test\n\n"):
    # the real hold: DEFAULTS (mic_hold 3 s) and a call side that spoke just now
    return T.Writer(md, dict(T.DEFAULTS), header, them_speech=lambda: T.now() + 10 ** 9)   # any line time is held


def _rows(text):
    return [ln for ln in text.split("\n") if ln.startswith("[")]


def _me(T, t, text):
    return T.Line("me", t, "en", text, end=t + 2.0)


def _them(T, t, text, sid=None):
    return T.Line("them", t, "en", text, sid=sid, end=t + 1.5)


def _at(h, m, s):
    return dt.datetime(2026, 12, 27, h, m, s).timestamp()


def test_a_quick_answer_goes_below_the_question(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(14, 39, 41)
    w.add(_me(T, t0, Q))                 # held: the call side spoke within mic_hold_window
    w.add(_them(T, t0 + 2.5, A))         # written at once
    assert _rows(md.read_text(encoding="utf-8"))[0].endswith(A)   # live: the row already written stays where it is
    w.close("\n--- end of recording 14:40:00 ---\n")
    rows = _rows(md.read_text(encoding="utf-8"))
    assert [r.split(": ", 1)[1] for r in rows] == [Q, A]
    assert rows[0].startswith("[14:39:41]") and rows[1].startswith("[14:39:43]")


def test_nothing_is_lost_or_doubled_and_the_length_stays(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(10, 0, 0)
    for i in range(6):
        w.add(_me(T, t0 + 10 * i, f"Mike says point {i}."))
        w.add(_them(T, t0 + 10 * i + 3, f"Emily answers point {i}."))
    w._release(force=True)               # everything written, nothing sorted yet
    before = md.read_text(encoding="utf-8")
    w.close("")
    after = md.read_text(encoding="utf-8")
    assert Counter(before.split("\n")) == Counter(after.split("\n"))
    assert len(before) == len(after)
    rows = _rows(after)
    assert rows == sorted(rows)
    assert after.startswith("# Live transcript: test\n\n")


def test_rows_never_cross_a_marker_and_standby_lines_stay_below_call_started(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    w.marker("paused")                   # the marker's own time is now: nothing before it moves below or above it
    w.marker("call started")
    t0 = _at(9, 0, 0)                    # lines heard in standby: older than the marker, transcribed after it
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 2.5, A))
    w.marker("microphone muted")
    w.add(_me(T, t0 + 30, "Mike will send the plan."))
    w.add(_them(T, t0 + 31, "Emily will review it."))
    w.close("")
    lines = [ln for ln in md.read_text(encoding="utf-8").split("\n") if ln]
    kinds = ["m" if ln.startswith("---") else "r" for ln in lines[1:]]
    assert kinds == ["m", "m", "r", "r", "m", "r", "r"]
    assert "paused" in lines[1] and "call started" in lines[2] and "muted" in lines[5]
    assert lines[3].endswith(Q) and lines[4].endswith(A)
    assert lines[6].endswith("Mike will send the plan.") and lines[7].endswith("Emily will review it.")


def test_a_continued_call_keeps_part_one_and_sorts_part_two(T, tmp_path):
    md = tmp_path / "c.md"
    part1 = ("# Live transcript: test\n\n"
             "[11:00:05] Them (en): Emily, part one, second.\n"
             "[11:00:01] Me (en): Mike, part one, first.\n"
             "\n--- call continued 11:30:00 ---\n")
    md.write_text(part1, encoding="utf-8", newline="")
    w = _writer(T, md, header="")       # PB-130: a continued part writes no header
    t0 = _at(11, 30, 10)
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 2.5, A))
    w.close("\n--- end of recording 11:31:00 ---\n")
    text = md.read_text(encoding="utf-8")
    assert text.startswith(part1)        # rows of an earlier part are never moved
    rows = _rows(text)
    assert len(rows) == 4 and rows[2].endswith(Q) and rows[3].endswith(A)


def test_a_tail_finished_later_by_a_second_writer(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(12, 0, 0)
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 2.5, A))
    w.close("")                          # PB-262: the tail did not finish, no footer
    first = md.read_text(encoding="utf-8")
    w2 = _writer(T, md, header="")       # finish_tails opens it again
    w2.add(_me(T, t0 + 20, "Mike, tail first."))
    w2.add(_them(T, t0 + 22, "Emily, tail second."))
    w2.close("\n--- end of recording 12:01:00 ---\n")
    text = md.read_text(encoding="utf-8")
    assert text.startswith(first)
    rows = _rows(text)
    assert [r.split(": ", 1)[1] for r in rows] == [Q, A, "Mike, tail first.", "Emily, tail second."]
    assert text.count("end of recording") == 1


def test_a_late_translation_of_a_row_that_moves(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(15, 0, 0)
    q = _me(T, t0, Q)
    a = T.Line("them", t0 + 2.5, "en", "Так, нам підходить.", translated_from="uk", end=t0 + 4)
    w.add(q)
    w.add(a)
    assert w.replace(a, A, lang="en")    # written: the row changes in close only
    w.close("")
    rows = _rows(md.read_text(encoding="utf-8"))
    assert len(rows) == 2 and rows[0].endswith(Q) and rows[1].endswith(A)
    assert "Так" not in md.read_text(encoding="utf-8")


def test_named_md_gets_the_order_and_the_speaker_names(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(16, 0, 0)
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 2.5, A, sid="S1"))
    w.close("")
    named = T.apply_speaker_names(md.read_text(encoding="utf-8"), T.DEFAULTS["them_label"],
                                  lambda t, sid: "Emily" if sid == "S1" else None)
    rows = _rows(named)
    assert rows[0].endswith(Q) and rows[1] == f"[16:00:02] Emily (en): {A}"


def test_a_call_over_midnight_keeps_the_next_day_below(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(23, 59, 58)
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 3, A))           # 00:00:01 of the next day
    w.close("")
    rows = _rows(md.read_text(encoding="utf-8"))
    assert rows[0].startswith("[23:59:58]") and rows[0].endswith(Q)
    assert rows[1].startswith("[00:00:01]") and rows[1].endswith(A)


def test_a_failed_replace_keeps_the_rows_as_written(T, tmp_path, monkeypatch):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(13, 0, 0)
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 2.5, A))
    w._release(force=True)
    before = md.read_text(encoding="utf-8")

    def refuse(a, b):
        raise PermissionError("held open")
    monkeypatch.setattr(T.os, "replace", refuse)
    w.close("\n--- end of recording 13:01:00 ---\n")
    assert md.read_text(encoding="utf-8") == before + "\n--- end of recording 13:01:00 ---\n"
    assert not list(tmp_path.glob("*.tmp"))


def test_a_file_already_in_order_is_not_rewritten(T, tmp_path, monkeypatch):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(8, 0, 0)
    w.add(_them(T, t0, A))
    w.add(_them(T, t0 + 5, "Emily again."))
    calls = []
    real = T.os.replace
    monkeypatch.setattr(T.os, "replace", lambda a, b: (calls.append(a), real(a, b)))
    w.close("")
    assert calls == []
