"""PB-254: tools/replay_speakers.py replays the speaker tracker on a call's voice prints (synthetic here, Mike and
Emily): two live speakers of one saved person come out as one named speaker, and no call text is printed."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def vec(*pairs):
    v = np.zeros(16)
    for i, w in pairs:
        v[i] = w
    return [round(float(x), 4) for x in v / np.linalg.norm(v)]


def test_two_live_speakers_of_one_person_replay_as_one(tmp_path):
    lib = tmp_path / "voices.json"
    lib.write_text(json.dumps({"people": {"Mike T.": {"embeddings": [vec((0, 1))] * 3, "side": "client", "where": ["all"]},
                                          "Emily R.": {"embeddings": [vec((1, 1))] * 3, "side": "team", "where": ["all"]}}}))
    a, b = vec((0, 1), (3, 0.735), (4, 0.51)), vec((0, 1), (3, -0.735), (4, 0.51))
    lines = {f"10:00:{10 * i + 1:02d}": {"sid": "S1" if i % 2 == 0 else "S2", "emb": e, "dur": 5.0, "member": True}
             for i, e in enumerate([a, b, a, b])}
    # what this call taught the library is taken out before the replay (a print that is not in the library is a no-op)
    voices = tmp_path / "call.voices.json"
    voices.write_text(json.dumps({"version": 1, "lines": lines, "lib_added": {"Emily R.": [vec((1, 0.9), (5, 0.1))]}}))
    speakers = tmp_path / "call.speakers.json"
    speakers.write_text(json.dumps({"clusters": {"S1": {"name": "Mike T."}, "S2": {"name": None}}}))
    before = lib.read_text()
    r = subprocess.run([sys.executable, str(ROOT / "tools/replay_speakers.py"), "--voices", str(voices),
                        "--library", str(lib), "--speakers", str(speakers), "--participants", "Emily K.,Mike T.,Emily R.",
                        "--aliases", "Emily K."], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["speakers"] == 1 and out["names"] == ["Mike T."]
    assert out["live_to_replay"] == {"Mike T.": {"Mike T.": 2}, "Speaker 2": {"Mike T.": 2}}
    assert lib.read_text() == before                      # the library is never written


def test_the_replay_sees_the_voices_saved_for_the_calls_project(tmp_path):
    # Mike is saved for one project only; the call's voices record says it was that project's call. The live
    # recorder opens the library with that project, so the replay must too, or it names nobody (r2 review tail).
    lib = tmp_path / "voices.json"
    lib.write_text(json.dumps({"people": {"Mike T.": {"embeddings": [vec((0, 1))] * 3, "side": "client",
                                                      "where": ["project:acme"]}}}))
    lines = {f"10:00:{10 * i + 1:02d}": {"sid": "S1", "emb": vec((0, 1), (3, 0.1)), "dur": 5.0, "member": True}
             for i in range(4)}
    voices = tmp_path / "call.voices.json"
    voices.write_text(json.dumps({"version": 1, "lines": lines, "project": "acme", "workspace": ""}))
    args = [sys.executable, str(ROOT / "tools/replay_speakers.py"), "--voices", str(voices), "--library", str(lib),
            "--participants", "Mike T.,Emily R.", "--team", "Emily R."]
    r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["names"] == ["Mike T."] and out["project"] == "acme"
    # --project overrides the record: on another project's call Mike's voice is not offered
    r = subprocess.run(args + ["--project", "other"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["names"] != ["Mike T."]
    # a voice saved for a workspace is seen on a call of that workspace
    lib.write_text(json.dumps({"people": {"Mike T.": {"embeddings": [vec((0, 1))] * 3, "side": "client",
                                                      "where": ["workspace:w1"]}}}))
    voices.write_text(json.dumps({"version": 1, "lines": lines, "project": "", "workspace": "w1"}))
    r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["names"] == ["Mike T."]
