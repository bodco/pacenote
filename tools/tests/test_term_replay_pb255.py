"""PB-255 criterion 3: tools/term_replay.py replays a recording twice (without and with the call's terms) and prints
counts per term only, never the transcript text."""
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import term_replay as TR

REPO = Path(__file__).resolve().parents[2]
RECORDER = REPO / "recorder" / "src"
TERMS = [("Moov", ["Move", "Mu"]), ("Plaid", ["plate"]), ("DRB", ["ERD"])]


def write_wav(path: Path) -> Path:
    sr, t = 16000, np.arange(16000) / 16000
    tone = 0.3 * np.sin(2 * np.pi * 220 * t)
    audio = np.concatenate([tone, np.zeros(sr), tone * 0.9, np.zeros(sr)])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((audio * 32767).astype("<i2").tobytes())
    return path


def test_parse_term():
    assert TR.parse_term("Moov=Move, Mu") == ("Moov", ["Move", "Mu"])
    assert TR.parse_term("Plaid") == ("Plaid", [])


def test_count_terms_whole_words_any_case():
    texts = ["we move the Moov app", "moov plate and the plates", "an ERD, not DRB", "Mu"]
    rows = {r["term"]: r for r in TR.count_terms(texts, TERMS)}
    assert rows["Moov"] == {"term": "Moov", "hits": 2, "misses": 2}
    assert rows["Plaid"] == {"term": "Plaid", "hits": 0, "misses": 1}        # "plates" is not "plate"
    assert rows["DRB"] == {"term": "DRB", "hits": 1, "misses": 1}
    assert TR.share(list(rows.values())) == 0.429
    assert TR.share([{"hits": 0, "misses": 0}]) is None


class EnergyVad:
    """The same speech gate on every machine (webrtcvad, where installed, may call a tone silence)."""

    def __init__(self, mode):
        pass

    def is_speech(self, frame):
        return float(np.sqrt(np.mean(frame * frame))) > 0.05


def heard(prompt):
    """A recognizer that gets the terms right only when they are in its prompt."""
    return "Moov and Plaid" if prompt and "Moov" in prompt else "Move and plate"


def stub(T, transcribe=None):
    T.Vad = EnergyVad
    T.FakeWhisper.transcribe = transcribe or (lambda self, a, lang, prompt: (heard(prompt), lang or "en"))
    return T


@pytest.fixture()
def T():
    return stub(TR.load_transcriber(RECORDER))


@pytest.fixture()
def stubbed(monkeypatch):
    real = TR.load_transcriber
    monkeypatch.setattr(TR, "load_transcriber", lambda rec, root=None: stub(real(rec, root)))


def _fromfile():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("lt_fromfile_term_replay_test", RECORDER / "fromfile.py")
    F = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = F
    spec.loader.exec_module(F)
    return F


ARGS = SimpleNamespace(langs="en", model="", fake_whisper=True)


def test_terms_reach_the_prompt_only_in_the_second_run(T, tmp_path):
    wav = write_wav(tmp_path / "rec.wav")
    F = _fromfile()
    without = TR.one_run(T, F, wav, ARGS, [], keep_dictionary=False)
    with_ = TR.one_run(T, F, wav, ARGS, ["Moov", "Plaid"], keep_dictionary=False)
    assert len(without) == 2 and len(with_) == 2
    assert TR.count_terms(without, TERMS)[0] == {"term": "Moov", "hits": 0, "misses": 2}
    assert TR.count_terms(with_, TERMS)[0] == {"term": "Moov", "hits": 2, "misses": 0}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rec.wav"]     # nothing is written next to the recording


def test_dictionary_left_out_unless_kept(T, tmp_path):
    T.DEFAULTS = dict(T.DEFAULTS, dictionary=[{"word": "Moov", "heard": ["Move"]}])
    wav = write_wav(tmp_path / "rec.wav")
    F = _fromfile()
    raw = TR.one_run(T, F, wav, ARGS, [], keep_dictionary=False)
    fixed = TR.one_run(T, F, wav, ARGS, [], keep_dictionary=True)
    assert TR.count_terms(raw, TERMS)[0] == {"term": "Moov", "hits": 0, "misses": 2}
    assert TR.count_terms(fixed, TERMS)[0] == {"term": "Moov", "hits": 2, "misses": 0}


def test_main_prints_counts_only(stubbed, tmp_path, capsys):
    wav = write_wav(tmp_path / "rec.wav")
    rc = TR.main(["--wav", str(wav), "--langs", "en", "--fake-whisper", "--json", "--root", str(tmp_path),
                  "--term", "Moov=Move,Mu", "--term", "Plaid=plate", "--term", "DRB=ERD"])
    out = capsys.readouterr()
    assert rc == 0
    assert "and" not in out.out.replace("\"", " ").split() and "and" not in out.err   # no line text leaks
    res = json.loads(out.out)
    assert res["prompt_terms"] == {"without": 0, "with": 3}
    rows = {k: {r["term"]: r for r in v["rows"]} for k, v in res["runs"].items()}
    assert rows["without"]["Moov"]["hits"] == 0 and rows["without"]["Moov"]["misses"] == 2
    assert rows["with"]["Moov"]["hits"] == 2 and rows["with"]["Plaid"]["hits"] == 2
    assert rows["with"]["DRB"]["hits"] == 0 and rows["with"]["DRB"]["misses"] == 0       # no data, not a miss
    assert res["runs"]["with"]["right"] == 1.0 and res["runs"]["without"]["right"] == 0.0
    assert res["not_tested"] == [] and res["no_data"] == ["DRB"]
    assert res["meets_target"] is None and res["verdict"] == "incomplete"     # DRB never heard: 2 of 3 measured


def test_met_only_when_every_term_is_measured(monkeypatch, tmp_path, capsys):
    real = TR.load_transcriber
    say = lambda self, a, lang, prompt: (("Moov, Plaid, DRB" if prompt and "Moov" in prompt else "Move, plate, ERD"),
                                         lang or "en")
    monkeypatch.setattr(TR, "load_transcriber", lambda rec, root=None: stub(real(rec, root), say))
    wav = write_wav(tmp_path / "rec.wav")
    rc = TR.main(["--wav", str(wav), "--langs", "en", "--fake-whisper", "--root", str(tmp_path),
                  "--term", "Moov=Move,Mu", "--term", "Plaid=plate", "--term", "DRB=ERD"])
    out = capsys.readouterr().out
    assert rc == 0 and "criterion 3 (>= 80% right with the terms): met" in out


def test_a_term_cut_off_the_prompt_is_not_tested(stubbed, tmp_path, capsys):
    wav = write_wav(tmp_path / "rec.wav")
    flat = [x for i in range(30) for x in ("--term", "Vendorname%02d" % i)]
    rc = TR.main(["--wav", str(wav), "--langs", "en", "--fake-whisper", "--json", "--root", str(tmp_path),
                  *flat, "--term", "Moov=Move"])
    res = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert "Moov" in res["not_tested"] and "Vendorname00" not in res["not_tested"]   # Moov did not fit in 220 chars


def call_md(tmp_path):
    md = tmp_path / "Acme" / "live" / "2026-12-08-1000-call.md"
    md.parent.mkdir(parents=True)
    md.write_text("", encoding="utf-8")
    return md


def test_md_without_terms_exits_2(stubbed, tmp_path, capsys):
    wav = write_wav(tmp_path / "rec.wav")
    root = tmp_path / "root"
    root.mkdir()
    rc = TR.main(["--wav", str(wav), "--md", str(call_md(tmp_path)), "--fake-whisper", "--term", "Moov=Move",
                  "--root", str(root)])
    assert rc == 2 and "no terms" in capsys.readouterr().out      # a call without sheet, brief or suggestions


def test_md_takes_the_projects_waiting_suggestions_from_root(stubbed, tmp_path, capsys):
    wav = write_wav(tmp_path / "rec.wav")
    md = call_md(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    (root / "heard-suggestions.json").write_text(json.dumps({
        "schema": "pacenote.heard-suggestions/1", "dismissed": [],
        "suggestions": [{"word": "Moov", "heard": ["Move"], "project": "Acme"}]}), encoding="utf-8")
    rc = TR.main(["--wav", str(wav), "--md", str(md), "--fake-whisper", "--root", str(root),
                  "--term", "Moov=Move", "--term", "Plaid=plate"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "with the call's terms (1 prompt terms)" in out
    assert "not tested (not in the second run's prompt): Plaid" in out    # Plaid is not scored
    assert "criterion 3 (>= 80% right with the terms): incomplete, 1 of 2 terms measured" in out
    assert "Move and" not in out and "Moov and" not in out

