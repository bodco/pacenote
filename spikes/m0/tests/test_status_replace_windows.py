"""Windows: the recorder's status.json is replaced while other processes read it (the shell, the QA harness
win/qa/live-call, an antivirus scan). os.replace fails with PermissionError while a reader has the file open without
delete sharing; found by the emulated live call on 18.12, where it ended the recorder mid-call. write_json_atomic
waits the reader out instead of crashing."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import transcriber as T  # noqa: E402


def test_a_busy_target_is_retried_not_fatal(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    real = T.os.replace
    calls = []

    def busy_twice(src, dst):
        calls.append(dst)
        if len(calls) <= 2:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)

    monkeypatch.setattr(T.os, "replace", busy_twice)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    T.write_json_atomic(path, {"state": "recording", "lines": 3})
    assert len(calls) == 3
    assert json.loads(path.read_text(encoding="utf-8"))["lines"] == 3
    assert not list(tmp_path.glob("*.tmp"))


def test_a_target_that_stays_busy_still_raises(tmp_path, monkeypatch):
    def always_busy(src, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(T.os, "replace", always_busy)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        T.write_json_atomic(tmp_path / "status.json", {"state": "recording"})


@pytest.mark.skipif(sys.platform != "win32", reason="the sharing rule is Windows'")
def test_a_real_reader_holding_the_file_on_windows(tmp_path):
    path = tmp_path / "status.json"
    T.write_json_atomic(path, {"n": 0})
    opened = threading.Event()

    def reader():
        with open(path, "rb"):     # Python opens without FILE_SHARE_DELETE: a replace fails while this is open
            opened.set()
            time.sleep(0.3)

    th = threading.Thread(target=reader)
    th.start()
    opened.wait(2)
    T.write_json_atomic(path, {"n": 1})
    th.join()
    assert json.loads(path.read_text(encoding="utf-8"))["n"] == 1
