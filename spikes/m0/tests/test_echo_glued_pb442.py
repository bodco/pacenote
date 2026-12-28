"""PB-442: the microphone hears the other side again (no echo cancelling) and the owner answers less than 0.7 s after
that echo ends, so one mic segment holds both: "Our budget for the pilot is $12,000. Okay, great." The line is not
wholly an echo, so it stayed whole and the client's sentence was written under the owner's name, at the time the client
started. Now a beginning that is the other side's whole sentences said at the same moment is cut off and the line keeps
the owner's own words, at the time they were said. In doubt the line stays whole (PB-434).

The calls are constructed (fixtures/echo_glued_cases.json), in English and Ukrainian; the other cases are in
test_echo_keeps_replies.py and test_echo_reply_pb434.py and stay as they are."""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "recorder" / "src"))
CALLS = json.loads((Path(__file__).parent / "fixtures" / "echo_glued_cases.json").read_text(encoding="utf-8"))["calls"]
T0 = 1_800_000_000.0
RATE = 2.6              # words a second
PRE = 0.3               # a segment starts this long before its speech (pre_roll)
LATE = 0.06             # the echo is heard this much later than the other side's voice
PAUSE = 0.4             # between the end of the echo and the owner's reply: under end_silence, one mic segment


@pytest.fixture(scope="module")
def T():
    import transcriber
    return transcriber


def _secs(text):
    return len(text.split()) / RATE


def _writer(T, md, **cfg):
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=3600, **cfg), "", them_speech=lambda: T.now() + 10 ** 9)
    rows = []
    w.on_row = rows.append
    return w, rows


def _call(T, lang, heard):
    """[(them line, mic line, the reply's own start)]: each mic line is the echo of the other side's line, as `heard`,
    glued to the owner's reply."""
    c = CALLS[lang]
    out, at, seq = [], 0.0, 0
    for them, echo, reply in zip(c["them"], c[heard], c["me"]):
        d = _secs(them)
        reply_at = at + d + LATE + PAUSE
        a = T.Line("them", T0 + at - PRE, lang, them, sid="S2", seq=seq + 1, end=T0 + at + d)
        b = T.Line("me", T0 + at + LATE - PRE, lang, f"{echo} {reply}", seq=seq + 2, end=T0 + reply_at + _secs(reply))
        out.append((a, b, T0 + reply_at))
        at, seq = reply_at + _secs(reply) + 1.0, seq + 2
    return out


def _run(T, tmp_path, pairs, path):
    md = tmp_path / f"{path}.md"
    w, rows = _writer(T, md)
    for a, b, _ in pairs:
        for ln in ([a, b] if path == "add" else [b, a]):
            w.add(ln)
    w.close("")
    return md.read_text(encoding="utf-8"), rows


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("heard", ["clean", "misheard"], ids=["echo-0.25", "echo-0.04"])
@pytest.mark.parametrize("lang", ["en", "uk"])
def test_a_call_with_glued_echoes_keeps_only_the_owners_words(T, tmp_path, lang, heard, path):
    """The card's call: 8 client lines, 8 replies, each mic segment starts with the echo of the client's line."""
    pairs = _call(T, lang, "them" if heard == "clean" else "misheard")
    text, rows = _run(T, tmp_path, pairs, path)
    me = [r.text for r in rows if r.channel == "me"]
    assert me == CALLS[lang]["me"], text
    assert [r.text for r in rows if r.channel == "them"] == CALLS[lang]["them"]
    for (a, b, reply_at), r in zip(pairs, [r for r in rows if r.channel == "me"]):
        assert a.end <= r.t + PRE and abs(r.t - (reply_at - PRE)) <= 0.5      # the time the reply was said
        assert f"{T.hhmmss(r.t)}] {T.DEFAULTS['me_label']} ({lang}): {r.text}" in text
    assert [r.t for r in rows] == sorted(r.t for r in rows)               # PB-440: rows by time, each below its question


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang, them, own", [
    ("en", "Start on Monday?", "That works for us."), ("en", "Can we start Monday?", "Sounds good to me."),
    ("uk", "Почати у понеділок?", "Для нас це нормально."), ("uk", "Можемо почати в понеділок?", "Мені це підходить."),
])
def test_an_echo_of_a_line_of_3_or_4_words_is_still_cut(T, tmp_path, lang, them, own, path):
    """The shortest echo that is cut: heard from the moment they started, the reply 0.4 s after the echo ends."""
    d = _secs(them)
    a = T.Line("them", T0 - PRE, lang, them, end=T0 + d)
    reply_at = d + LATE + PAUSE
    b = T.Line("me", T0 + LATE - PRE, lang, f"{them} {own}", end=T0 + reply_at + _secs(own))
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b] if path == "add" else [b, a]):
        w.add(ln)
    w.close("")
    assert [r.text for r in rows if r.channel == "me"] == [own]


@pytest.mark.parametrize("heard", ["them", "misheard"])
@pytest.mark.parametrize("lang", ["en", "uk"])
def test_every_cut_beginning_alone_is_an_echo_by_the_pb434_rule(T, lang, heard):
    """What is cut off, as a line of its own with the time it was heard, is dropped by echo_check (PB-434) too."""
    for a, b, _ in _call(T, lang, heard):
        cut = T.echo_cut(b, [a], dict(T.DEFAULTS))
        assert cut is not None
        head = b.text[:len(b.text) - len(cut[0])].strip()
        echo, why, _ = T.echo_check(T.Line("me", b.t, lang, head, end=a.end + LATE), [a], dict(T.DEFAULTS))
        assert echo and why != "part", (head, why)


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang", ["en", "uk"])
def test_an_echo_of_two_lines_glued_before_the_reply(T, tmp_path, lang, path):
    c = CALLS[lang]
    first, second, reply = c["them"][0], c["them"][1], c["me"][0]
    b_at = _secs(first) + 0.5
    a = T.Line("them", T0 - PRE, lang, first, end=T0 + _secs(first))
    b = T.Line("them", T0 + b_at - PRE, lang, second, end=T0 + b_at + _secs(second))
    reply_at = b_at + _secs(second) + LATE + PAUSE
    m = T.Line("me", T0 + LATE - PRE, lang, f"{first} {second} {reply}", end=T0 + reply_at + _secs(reply))
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b, m] if path == "add" else [m, a, b]):
        w.add(ln)
    w.close("")
    assert [(r.channel, r.text) for r in rows] == [("them", first), ("them", second), ("me", reply)]


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang, own", [("en", "Got it."), ("en", "Sounds good."), ("en", "I see, thanks."), ("en", "So do we."),
                                       ("uk", "Зрозумів."), ("uk", "Та й ми."), ("uk", "Ну от, ок.")])
@pytest.mark.parametrize("glue", ["own", "to-b", "to-a"])
@pytest.mark.parametrize("gap", [0.35, 0.1])
def test_an_own_phrase_between_two_echoes_is_never_cut(T, tmp_path, lang, own, path, gap, glue):
    """Echo A, the owner's short phrase in the pause, echo B, the reply: the phrase is the owner's own words and must stay
    (round 2: the beginning was checked only as a whole, so a few short own words inside it passed as mishearings)."""
    c = CALLS[lang]
    first, second, reply = c["them"][0], c["them"][1], c["me"][0]
    b_at = _secs(first) + gap + _secs(own) + gap
    a = T.Line("them", T0 - PRE, lang, first, end=T0 + _secs(first))
    b = T.Line("them", T0 + b_at - PRE, lang, second, end=T0 + b_at + _secs(second))
    reply_at = b_at + _secs(second) + LATE + PAUSE
    joined = {"own": f"{first} {own} {second} {reply}",
              "to-b": f"{first} {own[:-1]}, {second[0].lower()}{second[1:]} {reply}",     # one sentence with echo B
              "to-a": f"{first[:-1]} {own[0].lower()}{own[1:]} {second} {reply}"}[glue]   # one sentence with echo A
    m = T.Line("me", T0 + LATE - PRE, lang, joined, end=T0 + reply_at + _secs(reply))
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b, m] if path == "add" else [m, a, b]):
        w.add(ln)
    w.close("")
    me = [r.text for r in rows if r.channel == "me"]
    words, got = [w for w, _ in T.echo_words(own)], [w for w, _ in T.echo_words(me[0])] if me else []
    assert len(me) == 1 and me[0].endswith(reply), me
    assert any(got[i:i + len(words)] == words for i in range(len(got))), me        # the own words stay, maybe whole line


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang", ["en", "uk"])
def test_an_own_repeat_of_their_last_words_between_two_echoes_stays(T, tmp_path, lang, path):
    """"Echo A. For the pilot. Echo B. Reply": a part of A said again in the pause is the owner's, so it stays."""
    c = CALLS[lang]
    first, second, reply = c["them"][0], c["them"][1], c["me"][0]
    own = {"en": "For the pilot.", "uk": "На пілот."}[lang]
    b_at = _secs(first) + 0.35 + _secs(own) + 0.35
    a = T.Line("them", T0 - PRE, lang, first, end=T0 + _secs(first))
    b = T.Line("them", T0 + b_at - PRE, lang, second, end=T0 + b_at + _secs(second))
    reply_at = b_at + _secs(second) + LATE + PAUSE
    m = T.Line("me", T0 + LATE - PRE, lang, f"{first} {own} {second} {reply}", end=T0 + reply_at + _secs(reply))
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b, m] if path == "add" else [m, a, b]):
        w.add(ln)
    w.close("")
    me = [r.text for r in rows if r.channel == "me"]
    assert len(me) == 1 and me[0].startswith(own) and me[0].endswith(reply), me


@pytest.mark.parametrize("shift", [-0.5, 0.0, 0.5])
@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang, them, me", [
    ("en", "Can we start the pilot on Monday?", "Start the pilot on Monday. Yes, that works for us."),
    ("en", "Our budget for the pilot is $12,000.", "Our budget for the pilot is $12,000. Is that right?"),
    ("uk", "Ми можемо почати пілот у понеділок?", "Почати пілот у понеділок. Так, нам підходить."),
], ids=["en-repeat", "en-check", "uk-repeat"])
def test_a_reply_that_begins_with_their_words_stays_whole(T, tmp_path, lang, them, me, path, shift):
    """Said after the other side ended (0.4 s later), not over it: the owner's own words, all of them."""
    a = T.Line("them", T0 - PRE, lang, them, end=T0 + _secs(them))
    start = _secs(them) + 0.4 + shift
    b = T.Line("me", T0 + start - PRE, lang, me, end=T0 + start + _secs(me))
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b] if path == "add" else [b, a]):
        w.add(ln)
    w.close("")
    assert [r.text for r in rows if r.channel == "me"] == [me]


@pytest.mark.parametrize("rate", [2.6, 3.5])
@pytest.mark.parametrize("shift", [-0.3, -0.15, 0.0, 0.4])
@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang, them, me", [
    ("en", "Monday?", "Monday. Sounds good to me."),
    ("en", "On Monday?", "On Monday. That works for us."),
    ("en", "Start on Monday?", "Start on Monday. That works for us."),
    ("uk", "Понеділок?", "Понеділок. Мені це підходить."),
    ("uk", "У понеділок?", "У понеділок. Для нас це нормально."),
    ("uk", "Почати у понеділок?", "Почати у понеділок. Для нас це нормально."),
], ids=["en-1", "en-2", "en-3", "uk-1", "uk-2", "uk-3"])
def test_a_reply_that_repeats_a_short_line_as_it_ends_stays_whole(T, tmp_path, lang, them, me, path, shift, rate):
    """A short line of 1 to 3 words, the owner starts up to 0.3 s before it ends (people talk over a turn, and the two
    clocks may differ): the repeat may be the owner's own words, so in doubt the line stays whole (PB-434)."""
    d = len(them.split()) / rate
    a = T.Line("them", T0 - PRE, lang, them, end=T0 + d)
    b = T.Line("me", T0 + d + shift - PRE, lang, me, end=T0 + d + shift + len(me.split()) / rate)
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b] if path == "add" else [b, a]):
        w.add(ln)
    w.close("")
    assert [r.text for r in rows if r.channel == "me"] == [me]


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("lang, own", [("en", "Got it. Thanks a lot."), ("en", "So do we. It is fine."),
                                       ("uk", "Ок, є. Дякую вам."), ("uk", "Та й ми. Все гаразд.")])
def test_a_short_first_sentence_of_the_reply_is_never_cut_with_the_echo(T, tmp_path, lang, own, path):
    """Short words are not checked one by one (an echo may lose a few): the cut must still end where they ended."""
    (a, b, reply_at), = _call(T, lang, "them")[:1]
    b.text, b.end = f"{a.text} {own}", reply_at + _secs(own)
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b] if path == "add" else [b, a]):
        w.add(ln)
    w.close("")
    assert [r.text for r in rows if r.channel == "me"] == [own]


@pytest.mark.parametrize("path", ["add", "held"])
def test_a_line_that_is_wholly_an_echo_is_still_dropped(T, tmp_path, path):
    first, second = CALLS["en"]["them"][:2]
    b_at = _secs(first) + 0.5
    a = T.Line("them", T0 - PRE, "en", first, end=T0 + _secs(first))
    b = T.Line("them", T0 + b_at - PRE, "en", second, end=T0 + b_at + _secs(second))
    m = T.Line("me", T0 + LATE - PRE, "en", f"{first} {second}", end=T0 + b_at + _secs(second) + LATE)
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    for ln in ([a, b, m] if path == "add" else [m, a, b]):
        w.add(ln)
    w.close("")
    assert [r.channel for r in rows] == ["them", "them"]


CASES = json.loads((Path(__file__).parent / "fixtures" / "echo_cases.json").read_text(encoding="utf-8"))["cases"]
OWN = {"en": "Okay, great.", "uk": "Добре, чудово."}


def _case(T, c, me):
    """The lines of an echo_cases.json case as test_echo_keeps_replies.py builds them, with the mic line's text `me`."""
    them, at = [], 0.0
    for x in c["them"]:
        them.append(T.Line("them", T0 + at - PRE, c["lang"], x, end=T0 + at + max(0.35, _secs(x))))
        at += _secs(x) + 0.8
    start = c.get("at", 0.15 if c["kind"] == "echo" else at - 0.8 + 0.4)
    return them, T.Line("me", T0 + start - PRE, c["lang"], me, end=T0 + start + max(0.35, _secs(me)))


def _mine(T, tmp_path, them, me, path):
    md = tmp_path / f"{path}.md"
    w, rows = _writer(T, md)
    for ln in ([*them, me] if path == "add" else [me, *them]):
        w.add(ln)
    w.close("")
    return [r.text for r in rows if r.channel == "me"]


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("c", [c for c in CASES if c["kind"] == "reply"], ids=lambda c: c["id"])
def test_every_reply_of_the_case_set_with_more_own_words_stays_whole(T, tmp_path, c, path):
    me = f"{c['me'].rstrip('.')}. {OWN[c['lang']]}"
    assert _mine(T, tmp_path, *_case(T, c, me), path) == [me]


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("c", [c for c in CASES if c["kind"] == "echo" and not c.get("doubled")
                               and c["me"].rstrip()[-1:] in ".?!"], ids=lambda c: c["id"])
def test_every_echo_of_the_case_set_glued_to_own_words_loses_only_the_echo(T, tmp_path, c, path):
    them, me = _case(T, c, c["me"])
    me.text, me.end = f"{c['me']} {OWN[c['lang']]}", me.end + PAUSE + _secs(OWN[c["lang"]])
    assert _mine(T, tmp_path, them, me, path) in ([OWN[c["lang"]]], [me.text])     # cut, or in doubt whole


def test_without_end_times_the_line_stays_whole(T, tmp_path):
    """Nothing tells when the words were said: in doubt the line stays."""
    them, reply = CALLS["en"]["them"][0], CALLS["en"]["me"][0]
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    w.add(T.Line("them", T0, "en", them))
    w.add(T.Line("me", T0 + 0.06, "en", f"{them} {reply}"))
    w.close("")
    assert [r.text for r in rows if r.channel == "me"] == [f"{them} {reply}"]


def test_a_row_already_written_never_changes(T, tmp_path):
    """The mic line went out before the other side's line came: rows are only appended, it stays as written."""
    (a, b, _), = _call(T, "en", "them")[:1]
    md = tmp_path / "c.md"
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=0), "", them_speech=lambda: None)
    w.add(b)
    w.add(a)
    w.close("")
    assert f"{T.DEFAULTS['me_label']} (en): {b.text}" in md.read_text(encoding="utf-8")


@pytest.mark.parametrize("lang", ["en", "uk"])
@pytest.mark.parametrize("written", [False, True], ids=["held", "written"])
def test_a_late_translation_does_not_bring_the_echo_back(T, tmp_path, lang, written):
    """The translation job carries the text as decoded, echo and all; it must not put the client's sentence back."""
    (a, b, _), = _call(T, lang, "them")[:1]
    full = b.text
    md = tmp_path / "c.md"
    w, rows = _writer(T, md)
    w.add(b)
    w.add(a)
    if written:
        w._release(force=True)
        assert [r.channel for r in rows] == ["them", "me"]
    told = []
    w.replace(b, full.replace(".", "!"), told.append)
    w.close("")
    text = md.read_text(encoding="utf-8")
    me = [ln for ln in text.splitlines() if f"{T.DEFAULTS['me_label']} ({lang}):" in ln]
    assert len(me) == 1 and a.text.rstrip(".") not in me[0], text
    assert CALLS[lang]["me"][0].rstrip(".") in me[0], text
    assert not told                                        # live readers are not told to show the echo again


def _live(T, tmp_path):
    """PB-440: the tips engine follows the file by offset. The timing record keeps the segment's own start (the
    recorder writes it from the segment), the row and its row event carry the cut line's time and text."""
    import threading
    from livetips_m0.live import LiveRun

    class Eng:
        def __init__(self):
            self.lock, self.history = threading.Lock(), []

        def on_line(self, ln):
            with self.lock:
                self.history.append(ln)

    md, tm = tmp_path / "c.md", tmp_path / "c.md.timing.jsonl"
    tm.write_text("", encoding="utf-8")
    eng = Eng()
    run = LiveRun({"me_label": T.DEFAULTS["me_label"]}, eng, md, from_start=True)
    w = T.Writer(md, dict(T.DEFAULTS), "# Live transcript: test\n\n", them_speech=lambda: T.now() + 10 ** 9)

    def rec(**kw):
        with tm.open("a", encoding="utf-8") as f:
            f.write(json.dumps(kw) + "\n")
    w.on_row = lambda ln: rec(event="row", seq=ln.seq, t=T.hhmmss(ln.t), ch=ln.channel, text=ln.text)
    pairs = _call(T, "en", "them")[:2]
    for a, b, _ in pairs:
        for ln in (a, b):
            t_seg = ln.t
            w.add(ln)
            rec(t=T.hhmmss(t_seg), ch=ln.channel, seg_end="10:00:02.000", written="10:00:03.000", seq=ln.seq)
            run.step()
    w.close("\n--- end of recording ---\n")
    run.step()
    time.sleep(1.1)              # no timing record has the cut line's time: the engine takes it after its 1 s wait
    for _ in range(3):
        run.step()
    return [h.text for h in eng.history]


def test_the_live_engine_gets_each_cut_line_once_after_its_question(T, tmp_path):
    got, c = _live(T, tmp_path), CALLS["en"]
    assert sorted(got) == sorted(c["them"][:2] + c["me"][:2]), got
    assert got.index(c["me"][0]) > got.index(c["them"][0]) and got.index(c["me"][1]) > got.index(c["them"][1])


@pytest.mark.xfail(strict=True, reason="follow-up: the timing record of a cut line keeps the segment's start, so the "
                                       "live engine takes the cut line after its 1 s wait, after a later line")
def test_the_live_engine_gets_the_cut_lines_in_time_order(T, tmp_path):
    c = CALLS["en"]
    assert _live(T, tmp_path) == [c["them"][0], c["me"][0], c["them"][1], c["me"][1]]


def test_the_named_transcript_keeps_the_cut_line(T, tmp_path):
    """named.md names the other side's tagged rows; the owner's cut row is left as it is."""
    pairs = _call(T, "en", "them")
    text, rows = _run(T, tmp_path, pairs, "add")
    named = T.apply_speaker_names(text, T.DEFAULTS["them_label"], lambda t, sid: "Emily" if sid == "S2" else None)
    for ln, r in zip([x for x in named.splitlines() if x.strip()], rows):
        who = "Emily" if r.channel == "them" else T.DEFAULTS["me_label"]
        assert ln == f"[{T.hhmmss(r.t)}] {who} (en): {r.text}"


def test_a_cut_is_logged_with_counts_and_never_its_words(T, tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(T, "log", lines.append)
    T.reset_stop_counts()
    _run(T, tmp_path, _call(T, "en", "them"), "add")
    got = [x for x in lines if x.startswith("echo:")]
    assert len(got) == 8 and all(x.startswith("echo: mic line cut (") for x in got), got
    assert got[0] == "echo: mic line cut (same, its first 7 of 9 words were an echo)"
    words = {w.strip(".,?$").lower() for x in CALLS["en"]["them"] + CALLS["en"]["me"] for w in x.split() if len(w) > 3}
    assert not words & {w.strip(".,()").lower() for x in got for w in x.split()}
    assert T.ECHO_DROPPED == {}                            # nothing was dropped: the echo counts stay as they were
    T.reset_stop_counts()
