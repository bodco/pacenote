"""QA live (0.36.1, 24.12): the echo filter dropped a real promise. "Yes. I will send the security questionnaire answers
and the SOC 2 report by Friday" was 0.605 like the client's question before it (characters, threshold 0.6), so the
transcript and the notes had no yes and no Friday, and nothing in the log said so.

A mic line is echo only when it brings almost nothing new: nearly all its words were said by the other side at about the
same moment. In doubt it stays. The cases are constructed (fixtures/echo_cases.json), in English and Ukrainian."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "recorder" / "src"))
CASES = json.loads((Path(__file__).parent / "fixtures" / "echo_cases.json").read_text(encoding="utf-8"))["cases"]
T0 = 1_800_000_000.0
RATE = 2.6                                                             # words a second


@pytest.fixture(scope="module")
def T():
    import transcriber
    return transcriber


def _line(T, ch, start, text, timed=True, seq=0):
    """A line as the recorder makes it: the segment has 0.3 s before the speech and 0.7 s of silence after it."""
    end = start + max(0.35, len(text.split()) / RATE)
    kw = {}
    if timed and "end" in T.Line.__dataclass_fields__:
        kw["end"] = end
    return T.Line(ch, T0 + start - 0.3, "en", text, seq=seq, **{k: T0 + v for k, v in kw.items()})


def lines_of(T, c, timed=True):
    them, at = [], 0.0
    for x in c["them"]:
        them.append(_line(T, "them", at, x, timed))
        at += len(x.split()) / RATE + 0.8
    start = c.get("at", 0.15 if c["kind"] == "echo" else at - 0.8 + 0.4)
    return them, _line(T, "me", start, c["me"], timed)


def kept(T, tmp_path, c, path, timed=True, shift=0.0):
    """Is the mic line in the transcript? path "add": the other side's lines were written first; "held": the mic line
    waits and they come later."""
    md = tmp_path / f"{c['id']}-{path}.md"
    them, me = lines_of(T, c, timed)
    me.t += shift                                                      # the two sound sources have their own clocks
    if shift:
        me.end += shift
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=3600), "", them_speech=lambda: T.now() + 10 ** 9)
    for ln in ([*them, me] if path == "add" else [me, *them]):
        w.add(ln)
    w.close("")
    return f"{T.DEFAULTS['me_label']} (en): {c['me']}" in md.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("c", [c for c in CASES if c["kind"] == "reply"], ids=lambda c: c["id"])
def test_a_real_reply_stays(T, tmp_path, c, path):
    assert kept(T, tmp_path, c, path)


@pytest.mark.parametrize("path", ["add", "held"])
@pytest.mark.parametrize("c", [c for c in CASES if c["kind"] == "echo" and not c.get("doubled")], ids=lambda c: c["id"])
def test_an_echo_goes(T, tmp_path, c, path):
    assert not kept(T, tmp_path, c, path)


def _drop(T, tmp_path, me, them, cfg=None):
    w = T.Writer(tmp_path / "x.md", dict(T.DEFAULTS, mic_hold=3600, **(cfg or {})), "", them_speech=lambda: None)
    w.add(_line(T, "them", 0.0, them))
    w.add(_line(T, "me", 0.15, me))
    w.close("")
    return (tmp_path / "x.md").read_text(encoding="utf-8")


def test_every_drop_is_counted_with_its_reason_and_score_and_never_its_words(T, tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(T, "log", lines.append)
    T.reset_stop_counts()
    _drop(T, tmp_path, "The invoice covers the Boston office.", "The invoice covers the Boston office.")
    _drop(T, tmp_path, "The invoice covers the Boston office today.", "The invoice covers the Boston office.")   # kept
    assert T.ECHO_DROPPED == {"same": 1}
    got = [x for x in lines if x.startswith("echo:")]
    assert got == ["echo: mic line dropped (same, 1.00 of its words said by the other side), 1 in this call"]
    assert T.echo_summary() == "echo: mic lines dropped in this call: 1 (same 1)"
    assert not any("invoice" in x.lower() or "boston" in x.lower() for x in lines)
    T.reset_stop_counts()                                              # the counts are per call
    assert T.ECHO_DROPPED == {} and T.echo_summary() == "echo: mic lines dropped in this call: 0"


def test_the_tail_a_quit_left_uses_the_same_rule(T):
    """The finisher builds its settings from DEFAULTS and the saved keys: a spool of an older version still carries the
    old echo_similarity, which nothing reads any more."""
    assert {"echo_window", "echo_new_words", "echo_lag", "pre_roll", "end_silence"} <= set(T.TAIL_CFG_KEYS)
    assert "echo_similarity" not in T.DEFAULTS and "echo_similarity" not in T.TAIL_CFG_KEYS


@pytest.mark.parametrize("shift", [-0.5, 0.5])
@pytest.mark.parametrize("c", [c for c in CASES if c["kind"] == "reply"], ids=lambda c: c["id"])
def test_a_clock_half_a_second_off_loses_no_reply(T, tmp_path, c, shift):
    """The microphone and the call are timed by their own sample counts, which can differ (gap_resync). A reply that
    seems to start while the other side still speaks stays; the price is an echo that stays too."""
    assert kept(T, tmp_path, c, "add", shift=shift)


def _measured(T):
    return T._echo_ratio.cache_info().misses


def _forget(T):
    for f in (T._echo_ratio, T._echo_same, T._echo_glued):
        f.cache_clear()


def _words(n, seed):
    import random
    r = random.Random(seed)
    return ["".join(r.choice("abcdefghijklmnoprstuvw") for _ in range(r.randint(2, 10))) for _ in range(n)]


def test_the_check_measures_few_word_pairs_and_each_only_once(T):
    """It runs under the Writer's lock, again for a held line when the other side's next line comes. Comparing two words
    letter by letter is the slow step, so it is counted here (seconds depend on the PC): 76b4f4fa measured up to three
    times for every pair of words said near each other, thousands for a long line."""
    them, t = [], 0.0
    for k in range(4):                                                 # the longest: merged chunks of 75 words
        them.append(T.Line("them", T0 + t, "en", " ".join(_words(75, k)), end=T0 + t + 28.0))
        t += 28.5
    mine = T.Line("me", T0 + 0.1, "en", " ".join(_words(75, 99)), end=T0 + 28.1)
    _forget(T)
    assert T.echo_check(mine, them, T.DEFAULTS)[0] is False
    assert _measured(T) <= 60                                          # other words: it ends after a few of them
    echo = T.Line("me", T0 + 0.1, "en", them[0].text, end=T0 + 28.1)
    _forget(T)
    assert T.echo_check(echo, them, T.DEFAULTS)[:2] == (True, "same")
    first = _measured(T)
    assert first <= 250
    assert T.echo_check(echo, them, T.DEFAULTS)[0] and _measured(T) == first     # a held line again: nothing new


def test_a_held_line_is_checked_again_only_for_a_line_near_it(T, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(T, "echo_check", lambda me, near, cfg: seen.append(me.text) or (False, "", 0.0))
    w = T.Writer(tmp_path / "c.md", dict(T.DEFAULTS, mic_hold=3600), "", them_speech=lambda: T.now() + 10 ** 9)
    w.add(_line(T, "me", 0.0, "The first held line"))
    w.add(_line(T, "me", 20.0, "The second held line"))
    w.add(_line(T, "them", 0.1, "Something said at the start"))
    w.add(_line(T, "them", 20.1, "Something said much later"))
    assert seen == ["The first held line", "The second held line"]


def counts(T, tmp_path, timed=True, shift=0.0):
    out = {}
    for c in CASES:
        for path in ("add", "held"):
            k = kept(T, tmp_path, c, path, timed, shift)
            bad = (c["kind"] == "reply" and not k) or (c["kind"] == "echo" and k)
            n, b = out.get((c["lang"], c["kind"], path), (0, []))
            out[(c["lang"], c["kind"], path)] = (n + 1, b + ([c["id"]] if bad else []))
    return out


if __name__ == "__main__":                                              # the measured table: python tests/test_echo_...
    import tempfile
    import transcriber as _T
    for name, timed, shift in (("timed", True, 0.0), ("no end time", False, 0.0), ("clock +0.5", True, 0.5),
                               ("clock -0.5", True, -0.5), ("clock +1.2", True, 1.2), ("clock -1.2", True, -1.2)):
        for k, (n, bad) in sorted(counts(_T, Path(tempfile.mkdtemp()), timed, shift).items()):
            print(name, *k, f"{len(bad)}/{n}", "wrong:", " ".join(bad))
