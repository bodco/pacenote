"""PB-440: a quick answer stays below the question in the saved transcript. A mic line waits up to mic_hold for a possible echo while a line of the
call side was written at once, so the client's quick answer landed above the owner's question. Now a call-side line
waits behind an earlier mic line that is still held, so those rows are appended in time order. The file is only ever
appended to (the live engine follows it by offset), rows never cross a marker (pause, mute, call started, call
continued), and a call-side line with no earlier mic line waiting is written at once."""
import datetime as dt
import sys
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


def _texts(md):
    return [r.split(": ", 1)[1] for r in _rows(md.read_text(encoding="utf-8"))]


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
    w.add(_them(T, t0 + 2.5, A))         # waits behind the question
    assert _rows(md.read_text(encoding="utf-8")) == []
    w.close("\n--- end of recording 14:40:00 ---\n")
    rows = _rows(md.read_text(encoding="utf-8"))
    assert [r.split(": ", 1)[1] for r in rows] == [Q, A]
    assert rows[0].startswith("[14:39:41]") and rows[1].startswith("[14:39:43]")


def test_nothing_is_lost_or_doubled(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(10, 0, 0)
    for i in range(6):
        w.add(_me(T, t0 + 10 * i, f"Mike says point {i}."))
        w.add(_them(T, t0 + 10 * i + 3, f"Emily answers point {i}."))
    w.close("")
    after = md.read_text(encoding="utf-8")
    rows = _rows(after)
    assert len(rows) == 12 and len(set(rows)) == 12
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


def test_a_continued_call_keeps_part_one_and_orders_part_two(T, tmp_path):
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
    assert _texts(md) == [Q, A, "Mike, tail first.", "Emily, tail second."]
    assert text.count("end of recording") == 1


def test_a_late_translation_of_a_held_call_side_line(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(15, 0, 0)
    a = T.Line("them", t0 + 2.5, "en", "Так, нам підходить.", translated_from="uk", end=t0 + 4)
    w.add(_me(T, t0, Q))
    w.add(a)
    assert w.replace(a, A, lang="en") == ""   # still held behind the question: it goes out translated
    w.close("")
    assert _texts(md) == [Q, A]
    assert "Так" not in md.read_text(encoding="utf-8")


def test_a_late_translation_of_a_written_row_keeps_the_order(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(15, 5, 0)
    a = T.Line("them", t0 + 2.5, "en", "Так, нам підходить.", translated_from="uk", end=t0 + 4)
    w.add(_me(T, t0, Q))
    w.add(a)
    w._release(force=True)
    assert w.replace(a, A, lang="en")    # written: the row changes in close only
    w.close("")
    assert _texts(md) == [Q, A]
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


def test_the_same_second_goes_by_the_real_time(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(14, 39, 41) + 0.1
    w.add(_me(T, t0, Q))
    w.add(_them(T, t0 + 0.7, A))         # 14:39:41.8, the same second on the row
    w.close("")
    assert _texts(md) == [Q, A]


def test_a_call_side_line_is_not_delayed_when_no_earlier_mic_line_waits(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(8, 0, 0)
    w.add(_them(T, t0, A))
    assert _texts(md) == [A]             # written at once
    w.add(_me(T, t0 + 5, Q))             # held; a call-side line older than it does not wait for it
    w.add(_them(T, t0 + 4, "Emily again."))
    assert _texts(md) == [A, "Emily again."]
    w.close("")
    assert _texts(md) == [A, "Emily again.", Q]


def test_an_echo_still_drops_the_mic_line_and_frees_the_call_side(T, tmp_path):
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(17, 0, 0)
    w.add(_me(T, t0 + 0.3, A))           # the speakers' sound in the mic, held
    w.add(_them(T, t0, A))               # the call side's own line: the mic line is its echo
    w.add(_them(T, t0 + 3, "Emily, next."))
    assert _texts(md) == [A, "Emily, next."]   # written at once, the echo gone
    assert all(r.split("] ", 1)[1].startswith(T.DEFAULTS["them_label"]) for r in _rows(md.read_text(encoding="utf-8")))


def test_tick_alone_releases_the_mic_line_and_the_line_behind_it(T, tmp_path, monkeypatch):
    md = tmp_path / "c.md"
    clock = [_at(10, 0, 3)]
    monkeypatch.setattr(T, "now", lambda: clock[0])
    w = T.Writer(md, dict(T.DEFAULTS), "", them_speech=lambda: clock[0])   # the call side speaks: the mic line holds
    q = _me(T, _at(10, 0, 0), Q)
    q.created = clock[0]
    w.add(q)
    a = _them(T, _at(10, 0, 2), A)
    a.created = clock[0]
    w.add(a)
    w.tick()
    assert _texts(md) == []
    clock[0] = q.created + float(T.DEFAULTS["mic_hold"])
    w.tick()                             # the recorder's 0.5 s loop, no new line needed
    assert _texts(md) == [Q, A]


def test_a_mic_line_that_arrives_after_a_later_call_side_line_is_not_moved(T, tmp_path):
    """Known limit (follow-up): a long owner line transcribed after the client's short reply that started inside it
    is written below that reply. Ordering it would move a row the live engine may have read already."""
    md = tmp_path / "c.md"
    w = _writer(T, md)
    t0 = _at(11, 0, 0)
    w.add(_them(T, t0 + 3, A))           # the client's short line ends first and is written at once
    w.add(T.Line("me", t0, "en", Q, end=t0 + 6))
    w.close("")
    assert _texts(md) == [A, Q]


def test_the_file_is_only_appended_to(T, tmp_path, monkeypatch):
    """The live engine reads the transcript by offset: every state of the file starts with the one before it, and a
    close without a translation never replaces the file (review round 1: a rewrite at close lost the owner's last
    line for the engine)."""
    md = tmp_path / "c.md"
    calls = []
    real = T.os.replace
    monkeypatch.setattr(T.os, "replace", lambda a, b: (calls.append(a), real(a, b)))
    clock = [_at(10, 0, 0)]
    monkeypatch.setattr(T, "now", lambda: clock[0])
    w = T.Writer(md, dict(T.DEFAULTS), "# Live transcript: test\n\n", them_speech=lambda: clock[0])
    states = [md.read_text(encoding="utf-8")]
    t0 = clock[0]
    steps = [("me", 0, Q), ("them", 2.5, A), ("me", 10, "Mike will send the plan tomorrow."),
             ("them", 11, "Emily will review it."), ("them", 14, "Emily, one more thing."), ("me", 20, "Mike, last.")]
    for ch, d, text in steps:
        clock[0] = t0 + d + 2            # the line reaches the writer after it is transcribed
        ln = T.Line(ch, t0 + d, "en", text, end=t0 + d + 1.5)
        ln.created = clock[0]
        w.add(ln)
        clock[0] += 1
        w.tick()
        states.append(md.read_text(encoding="utf-8"))
    w.close("\n--- end of recording 10:01:00 ---\n")
    states.append(md.read_text(encoding="utf-8"))
    assert all(b.startswith(a) for a, b in zip(states, states[1:]))
    assert calls == []
    assert _texts(md) == [x[2] for x in steps]
