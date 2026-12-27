"""PB-434: the echo filter dropped a real reply. On speakers the mic hears the other side again, and the Writer drops a
mic line that looks like a system line within echo_window. A reply that repeats much of the question ("Yes. I will send
the security questionnaire answers and the SOC 2 report by Friday." after "Can you send the report and our security
questionnaire answers together?", likeness 0.605 with the limit 0.6) was dropped too, without a log line.

The rule now: an echo loses or garbles words, it does not add them. A mic line with several words the other side did
not say is kept, on both paths (a mic line after the system line, and a held mic line a later system line matches).
A real echo with recognition mistakes, cut at the start or the end, or split over two lines is still removed, and every
removal writes one log line with the time, the likeness and the word counts, never the text."""
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"

EN_Q = "Can you send the report and our security questionnaire answers together?"
EN_A = "Yes. I will send the security questionnaire answers and the SOC 2 report by Friday."
UK_Q = "Чи можете ви надіслати звіт і відповіді на анкету безпеки разом?"
UK_A = "Так. Я надішлю відповіді на анкету безпеки і звіт SOC 2 до пʼятниці."


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb434", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb434"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def logs(T, monkeypatch):
    out = []
    monkeypatch.setattr(T, "log", lambda msg: out.append(msg) if "echo" in msg else None)   # the echo lines only
    return out


def _writer(T, tmp_path):
    cfg = dict(T.DEFAULTS, mic_hold=3600)                      # a held mic line waits until close()
    path = tmp_path / "call.md"
    return T.Writer(path, cfg, "", them_speech=lambda: T.now()), path


def _rows(path):
    return [r for r in path.read_text("utf-8").splitlines() if r.startswith("[")]


def _mic_rows(T, path):
    return [r for r in _rows(path) if f" {T.DEFAULTS['me_label']} (" in r]


def _run(T, tmp_path, them, me, mic_first=False):
    """them, me: lists of (offset s, text). mic_first: every mic line is added before the system lines (held path)."""
    w, path = _writer(T, tmp_path)
    base = T.now() - 300
    t_lines = [T.Line("them", base + dt, "en", text) for dt, text in them]
    m_lines = [T.Line("me", base + dt, "en", text) for dt, text in me]
    for ln in (m_lines + t_lines if mic_first else t_lines + m_lines):
        w.add(ln)
    w.close("")
    return path


@pytest.mark.parametrize("q,a", [(EN_Q, EN_A), (UK_Q, UK_A)], ids=["en", "uk"])
@pytest.mark.parametrize("mic_first", [False, True], ids=["mic-after", "mic-held"])
def test_a_reply_that_repeats_much_of_the_question_is_kept(T, tmp_path, logs, q, a, mic_first):
    path = _run(T, tmp_path, [(0.0, q)], [(3.5, a)], mic_first)          # 3.5 s later, inside echo_window
    mic = _mic_rows(T, path)
    assert len(mic) == 1 and mic[0].endswith(a), _rows(path)
    assert not logs


@pytest.mark.parametrize("mic_first", [False, True], ids=["mic-after", "mic-held"])
def test_a_reply_with_the_question_inside_it_is_kept(T, tmp_path, logs, mic_first):
    """The old rule dropped any mic line that contained the whole system line."""
    path = _run(T, tmp_path, [(0.0, "send the report")], [(2.0, "Sure, I will send the report by Friday")], mic_first)
    assert len(_mic_rows(T, path)) == 1


@pytest.mark.parametrize("mic_first", [False, True], ids=["mic-after", "mic-held"])
def test_a_short_reply_with_two_new_words_is_kept(T, tmp_path, logs, mic_first):
    """Uncertain is kept: a double line is better than a lost promise."""
    path = _run(T, tmp_path, [(0.0, "Can you send the report by Friday?")], [(2.0, "Yes I can send the report by Friday")],
                mic_first)
    assert len(_mic_rows(T, path)) == 1


EN_LONG = "We can ship the release on Monday and send the contract to Emily"
UK_LONG = "Ми можемо випустити реліз у понеділок і надіслати договір Емілі"
ECHOES = {
    "en-mistakes": ([(0.0, EN_LONG)], [(0.8, "we can ship that release on monday and sent the contract to emily")]),
    "uk-mistakes": ([(0.0, UK_LONG)], [(0.8, "ми можемо випустити реліз в понеділок і надіслали договір емілі")]),
    "en-cut-start": ([(0.0, EN_LONG)], [(0.8, "release on Monday and send the contract to Emily")]),
    "en-cut-end": ([(0.0, EN_LONG)], [(0.8, "We can ship the release on Monday and")]),
    "uk-cut-start": ([(0.0, UK_LONG)], [(0.8, "реліз у понеділок і надіслати договір Емілі")]),
    "en-split-mic": ([(0.0, EN_LONG)], [(0.5, "We can ship the release on Monday"), (2.5, "and send the contract to Emily")]),
    "en-split-system": ([(0.0, "We can ship the release on Monday"), (2.0, "and send the contract to Emily")],
                        [(0.6, "we can ship the release on monday and send the contract to emily")]),
    "uk-split-system": ([(0.0, "Ми можемо випустити реліз у понеділок"), (2.0, "і надіслати договір Емілі")],
                        [(0.6, "ми можемо випустити реліз у понеділок і надіслати договір емілі")]),
}


@pytest.mark.parametrize("case", sorted(ECHOES))
@pytest.mark.parametrize("mic_first", [False, True], ids=["mic-after", "mic-held"])
def test_a_real_echo_is_still_removed_with_one_log_line_each(T, tmp_path, logs, case, mic_first):
    them, me = ECHOES[case]
    path = _run(T, tmp_path, them, me, mic_first)
    assert not _mic_rows(T, path), _rows(path)
    assert len(_rows(path)) == len(them)
    assert len(logs) == len(me), logs
    words = {w for _, text in them + me for w in T.norm(text).split() if len(w) > 2}
    for msg in logs:
        assert msg.startswith("echo: dropped a mic line at ") and "likeness " in msg and "words: mic " in msg, msg
        assert not words & set(T.norm(msg).split()), msg            # no word of the call in the log


def test_a_line_outside_the_window_is_never_an_echo(T, tmp_path, logs):
    path = _run(T, tmp_path, [(0.0, EN_LONG)], [(T.DEFAULTS["echo_window"] + 1.0, EN_LONG)])
    assert len(_mic_rows(T, path)) == 1 and not logs
