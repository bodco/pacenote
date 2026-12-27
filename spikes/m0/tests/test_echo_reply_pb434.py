"""PB-434: the three pairs of the live QA of 27.12 (0.36.2) are in the echo case set and stay on both paths (a mic line
after the other side's line, and a held mic line). The rule itself is echo_check (test_echo_keeps_replies.py); here
only the card's pairs and the one log line per removal, with no word of the call in it."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "recorder" / "src"))
CASES = {c["id"]: c for c in json.loads((Path(__file__).parent / "fixtures" / "echo_cases.json")
                                        .read_text(encoding="utf-8"))["cases"]}
QA = {
    "en-q01": ("Will you confirm the pilot start on Monday?", "I will confirm the pilot start on Tuesday."),
    "en-q02": ("Is Friday okay for the demo?", "Yes, Friday is okay for the demo, at three."),
    "uk-q01": ("Ви зможете надіслати звіт і відповіді на анкету безпеки до пʼятниці?",
               "Так, я зможу надіслати звіт і відповіді на анкету безпеки в середу."),
}


@pytest.fixture(scope="module")
def T():
    import transcriber
    return transcriber


def _run(T, tmp_path, them, me, held, at=None):
    """The mic line starts at the case's "at" (seconds after the other side's start, inside the old 4 s window, so it
    may overlap their speech), or 0.4 s after their end."""
    t0 = 1_800_000_000.0
    timed = "end" in T.Line.__dataclass_fields__                       # the old Line has no end: the test still runs there
    a_end = t0 + len(them.split()) / 2.6
    a = T.Line("them", t0, "en", them, **({"end": a_end} if timed else {}))
    start = t0 + at if at is not None else a_end + 0.4
    b = T.Line("me", start, "en", me, **({"end": start + len(me.split()) / 2.6} if timed else {}))
    md = tmp_path / "c.md"
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=3600), "", them_speech=lambda: T.now() + 10 ** 9)
    for ln in ([b, a] if held else [a, b]):
        w.add(ln)
    w.close("")
    return md.read_text(encoding="utf-8")


@pytest.mark.parametrize("held", [False, True], ids=["add", "held"])
@pytest.mark.parametrize("cid", sorted(QA))
def test_the_qa_pairs_are_cases_and_stay(T, tmp_path, cid, held):
    them, me = QA[cid]
    c = CASES[cid]
    assert c["kind"] == "reply" and c.get("qa") and c["them"] == [them] and c["me"] == me
    assert f"{T.DEFAULTS['me_label']} (en): {me}" in _run(T, tmp_path, them, me, held, c.get("at"))


@pytest.mark.parametrize("held", [False, True], ids=["add", "held"])
def test_one_log_line_per_removal_without_words(T, tmp_path, monkeypatch, held):
    lines = []
    monkeypatch.setattr(T, "log", lines.append)
    T.reset_stop_counts()
    text = "We can ship the release on Monday and send the contract to Emily."
    t0 = 1_800_000_000.0
    md = tmp_path / "e.md"
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=3600), "", them_speech=lambda: T.now() + 10 ** 9)
    a = T.Line("them", t0, "en", text, end=t0 + 5.0)
    b = T.Line("me", t0 + 0.15, "en", text, end=t0 + 5.15)
    for ln in ([b, a] if held else [a, b]):
        w.add(ln)
    w.close("")
    got = [x for x in lines if x.startswith("echo:")]
    assert len(got) == 1 and got[0].startswith("echo: mic line dropped (")
    words = {x.strip(".,").lower() for x in text.split() if len(x) > 3}
    assert not words & {x.strip(".,()").lower() for x in got[0].split()}
    T.reset_stop_counts()
