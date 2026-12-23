"""W15 (parity A17, PB-173): transcribe a recording on Windows (transcribe_file.py)."""
import datetime as dt
import json
import sys
import wave

import pytest

from livetips_m0 import transcribe_file as tf


def test_the_languages_never_come_from_the_window_and_fall_back_to_uk_and_en():
    assert tf.parse_langs("uk+en, EN de xx") == ["uk", "en", "de"]
    assert tf.default_langs("", None) == ["uk", "en"]
    assert tf.default_langs("en", None) == ["en"]
    assert tf.default_langs("en", ["pl"]) == ["pl"], "the remembered languages win"
    assert len(tf.parse_langs("uk+en+de+fr+es+it")) == 5
    assert tf.parse_langs("en-US+yue+haw+is") == ["en", "yue", "haw", "is"], "the whole Whisper list, three-letter codes too"


def test_the_transcript_lands_in_a_call_folder_with_a_free_name(tmp_path):
    when = dt.datetime(2026, 12, 20, 14, 5)
    md = tf.target(tmp_path, "Interview with Emily", when)
    assert md.parent.parent == tmp_path / "live" and md.name == "2026-12-20-1405-interview-with-emily.md"
    md.write_text("x", encoding="utf-8")
    assert tf.target(tmp_path, "Interview with Emily", when).name == "2026-12-20-1405-interview-with-emily-2.md"


FAKE_RECORDER = r'''
import json, sys
a = sys.argv
out = a[a.index("--out") + 1]
assert "--from-file" in a and a[a.index("--langs") + 1] == "en"
print(json.dumps({"stage": "transcribe", "done_s": 1.0, "total_s": 2.0, "line": {"t": "00:00:01", "text": "Hi Mike"}}), flush=True)
print("a log line", flush=True)
open(out, "w", encoding="utf-8").write("# Live transcript: Demo\n")
print(json.dumps({"stage": "done", "lines": 1}), flush=True)
'''


def _wav(p, seconds=1.0, rate=8000):
    import numpy as np
    t = np.arange(int(seconds * rate)) / rate
    pcm = (np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2")
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(pcm, 2).tobytes())


def test_a_file_is_decoded_to_16k_mono_and_the_recorder_writes_the_call(tmp_path, capsys):
    pytest.importorskip("av")
    src = tmp_path / "in" / "demo call.wav"
    src.parent.mkdir()
    _wav(src)
    rec = tmp_path / "data" / "src" / "transcriber.py"
    rec.parent.mkdir(parents=True)
    rec.write_text(FAKE_RECORDER, encoding="utf-8")
    work = tmp_path / "work"
    rc = tf.main(["run", "--input", str(src), "--project-dir", str(tmp_path / "proj"), "--recorder", str(rec),
                  "--work", str(work), "--langs", "en", "--title", "Demo"])
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert rc == 0, lines
    assert lines[1]["total_s"] == 1.0, "the length of the sound"
    assert lines[2]["line"]["text"] == "Hi Mike"
    done = lines[-1]
    assert done["stage"] == "done" and done["md"].endswith("-demo.md") and done["langs"] == ["en"]
    assert not any(work.iterdir()), "the WAV is removed"
    assert src.exists()


def test_a_file_that_is_not_sound_says_so(tmp_path, capsys):
    pytest.importorskip("av")
    src = tmp_path / "notes.mp3"
    src.write_bytes(b"not audio at all")
    rc = tf.main(["run", "--input", str(src), "--project-dir", str(tmp_path), "--recorder", sys.executable, "--work", str(tmp_path / "w")])
    out = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert rc == 1 and out["stage"] == "error" and out["error"].startswith("The file could not be read")
    assert tf.main(["run", "--input", str(tmp_path / "x.txt"), "--project-dir", str(tmp_path), "--recorder", "r", "--work", str(tmp_path)]) == 1
