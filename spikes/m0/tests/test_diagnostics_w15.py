"""W15 (parity F10, H11): the system check, Copy diagnostics and the support bundle in the core (diagnostics.py)."""
import json
import os
import zipfile
from pathlib import Path

from livetips_m0 import diagnostics as d

# built from parts so the repo scanners never see a key-shaped literal
PREFIX = "sk-" + "ant-" + "api03-"
FAKE_KEY = PREFIX + "A1b2C3d4E5f6G7h8I9j0" * 3
CUT = PREFIX + "A1\u2026"


def test_redact_hides_home_and_keys_like_logfile_swift():
    home = r"C:\Users\Mike"
    s = d.redact(rf"open C:\Users\Mike\Documents\Pacenote\a.md key={FAKE_KEY} ntn_abcd" + "x" * 20, home)
    assert "Mike" not in s and r"~\Documents" in s
    assert FAKE_KEY not in s and CUT in s
    assert "ntn_abcd\u2026" in s
    assert d.redact('{"refresh_token": "abcdef1234567890"}', home) == '{"refresh_token": "abcdef\u2026"}'
    assert d.redact("Authorization: Bearer abcdefghijklmnop", home) == "Authorization: Bearer abcdef\u2026"


def test_check_names_a_missing_helper_and_no_ai(tmp_path):
    rows = {r["id"]: r for r in d.check(tmp_path, {"key": False, "claude_code": False})}
    assert rows["audio_helper"]["state"] == "fail" and rows["audio_helper"]["detail"].startswith("missing")
    assert rows["ai"] == {"id": "ai", "state": "warn", "detail": "none", "fix": "settings"}
    assert rows["recorder"]["state"] == "fail"
    rows = {r["id"]: r for r in d.check(tmp_path, {"key": True})}
    assert rows["ai"]["state"] == "ok" and "fix" not in rows["ai"]


def test_a_helper_that_hangs_counts_as_failed(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / ("audiocap.exe" if os.name == "nt" else "audiocap")).write_text("x")

    def hang(*a, **k):
        raise d.subprocess.TimeoutExpired(cmd="audiocap", timeout=6)
    monkeypatch.setattr(d.subprocess, "run", hang)
    assert d.helper_probe(tmp_path)["state"] == "hung"
    rows = {r["id"]: r for r in d.check(tmp_path, {})}
    assert rows["audio_helper"]["state"] == "fail"


def test_the_text_has_the_header_rows_and_redacted_log_tails(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "window.log").write_text(f"10:00:00 tips engine started key {FAKE_KEY}\n", encoding="utf-8")
    t = d.text(tmp_path, {"app_version": "0.2.0", "line": "dev"})
    assert t.startswith("=== diagnostics | ") and "Pacenote 0.2.0" in t and "line=dev" in t
    assert "  audio_helper: fail" in t and "--- logs/window.log" in t and "last call: none" in t
    assert FAKE_KEY not in t


def test_the_bundle_has_only_redacted_text_files(tmp_path):
    root = tmp_path / "data"
    (root / "logs").mkdir(parents=True)
    (root / "state").mkdir()
    (root / "logs" / "recorder.log").write_text(f"key {FAKE_KEY}\n", encoding="utf-8")
    (root / "logs" / "recorder.log.1").write_text("old\n", encoding="utf-8")
    (root / "state" / "status.json").write_text(json.dumps({"state": "stopped", "lines": 4, "errors": 0, "echo_dropped": {"same": 3, "part": 1}}), encoding="utf-8")
    (root / "state" / "blob.bin").write_bytes(b"\x00\x01")
    (root / "models").mkdir()
    (root / "models" / "w.bin").write_bytes(b"\x00")
    z = d.bundle(root, tmp_path / "out", {"app_version": "0.2.0"})
    assert z.name.startswith("Pacenote-diagnostics-") and z.suffix == ".zip"
    with zipfile.ZipFile(z) as zf:
        names = sorted(n.split("/", 1)[1] for n in zf.namelist())
        assert names == ["logs/recorder.log", "logs/recorder.log.1", "state/status.json", "versions.txt"]
        body = zf.read([n for n in zf.namelist() if n.endswith("recorder.log")][0]).decode()
        assert FAKE_KEY not in body and CUT in body
        assert "last call: state=stopped lines=4 errors=0 echo_dropped=part:1,same:3" in zf.read([n for n in zf.namelist() if n.endswith("versions.txt")][0]).decode()


def test_pb455_the_rotated_performance_log_is_in_the_bundle_like_a_rotated_log(tmp_path):
    """H14b: perf.jsonl rotates to perf.jsonl.1 to .3 (perf.rs); a rotated copy is text, not skipped by its suffix."""
    root = tmp_path / "data"
    (root / "logs").mkdir(parents=True)
    (root / "logs" / "perf.jsonl").write_text('{"phase":"call"}\n', encoding="utf-8")
    (root / "logs" / "perf.jsonl.1").write_text('{"phase":"call","old":1}\n', encoding="utf-8")
    (root / "logs" / "perf.jsonl.3").write_text('{"phase":"idle"}\n', encoding="utf-8")
    (root / "logs" / "perf.bak").write_text("not text\n", encoding="utf-8")
    z = d.bundle(root, tmp_path / "out", {"app_version": "0.2.0"})
    with zipfile.ZipFile(z) as zf:
        names = sorted(n.split("/", 1)[1] for n in zf.namelist())
    assert names == ["logs/perf.jsonl", "logs/perf.jsonl.1", "logs/perf.jsonl.3", "versions.txt"]


def test_the_one_shot_answers_json(tmp_path):
    import subprocess
    import sys
    m0 = Path(__file__).resolve().parents[1]
    p = subprocess.run([sys.executable, "-m", "livetips_m0.diagnostics", "check", "--root", str(tmp_path)], input="{}",
                       cwd=m0, capture_output=True, text=True)
    out = json.loads(p.stdout)
    assert out["ok"] is True and any(r["id"] == "disk" for r in out["rows"])
    p = subprocess.run([sys.executable, "-m", "livetips_m0.diagnostics", "bundle", "--root", str(tmp_path)], input="{}",
                       cwd=m0, capture_output=True, text=True)
    assert json.loads(p.stdout)["ok"] is False


def test_the_mic_op_answers_the_privacy_state_alone(monkeypatch, capsys, tmp_path):
    """H6 (PB-207): the first run reads the microphone's state every few seconds without the whole check."""
    monkeypatch.setattr(d, "mic_privacy", lambda: "denied")
    monkeypatch.setattr(d, "check", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no full check")))
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(""))
    assert d.main(["mic", "--root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "mic": "denied"}
