"""PB-265: after `done:` the recorder crashed on exit with libc++abi 'mutex lock failed: Invalid argument'. sys.exit()
runs the interpreter shutdown and the C++ static destructors of sherpa-onnx, onnxruntime and mlx while daemon threads
(speaker embeddings, the semantic index, the embed client) may still be inside that native code. The recorder now
flushes its own output, waits for its non-daemon threads and leaves with os._exit, so no static destructor runs.

The native libraries are not here, so a fake stands in: an atexit handler is the static destructor (it runs only on a
normal interpreter exit, never after os._exit) and a daemon thread keeps working in "native" code."""
import importlib.util
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

SRC = Path(__file__).absolute().parents[3] / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb265", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb265"] = mod
    spec.loader.exec_module(mod)
    return mod


CHILD = r"""
import atexit, sys, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import transcriber as T
marker = Path(sys.argv[2])
T.STATE = Path(sys.argv[3])          # an empty state dir: --finish-tails has nothing to do and returns 0
T.CONTROL = Path(sys.argv[3])
T.LOGS = Path(sys.argv[3]) / "logs"
def native_static_destructor():      # stand-in for the C++ static destructors of sherpa-onnx, onnxruntime, mlx
    marker.write_text("static destructor ran", encoding="utf-8")
atexit.register(native_static_destructor)
def native_worker():                 # a daemon thread still inside native code when the call ends
    while True:
        time.sleep(0.01)
threading.Thread(target=native_worker, daemon=True).start()
sys.stdout.write("last line before exit\n")   # not flushed yet: a pipe is block buffered
sys.argv = ["transcriber.py", "--finish-tails", "--fake-whisper"]
T.cli()
marker.write_text("cli returned", encoding="utf-8")
"""


def test_exit_skips_native_static_destructors_and_keeps_output(tmp_path):
    marker = tmp_path / "marker.txt"
    state = tmp_path / "state"
    state.mkdir()
    p = subprocess.run([sys.executable, "-c", CHILD, str(SRC.parent), str(marker), str(state)],
                       capture_output=True, text=True, timeout=120, encoding="utf-8")
    assert p.returncode == 0, p.stderr[-2000:]
    assert "last line before exit" in p.stdout          # stdout was flushed before os._exit
    assert not marker.exists(), marker.read_text(encoding="utf-8")   # no static destructor, cli never returned


def test_exit_order_flushes_everything_before_exit(T, monkeypatch):
    calls = []

    class Stream:
        def __init__(self, name):
            self.name = name

        def flush(self):
            calls.append(f"flush {self.name}")

    class Handler(logging.Handler):
        def emit(self, record):
            pass

        def flush(self):
            calls.append("flush logging")

    h = Handler()
    logging.getLogger("pb265").addHandler(h)
    done = threading.Event()

    def tail():                                   # a non-daemon thread with work left (the translate drain, say)
        time.sleep(0.2)
        calls.append("thread done")
        done.set()

    threading.Thread(target=tail).start()
    monkeypatch.setattr(T.sys, "stdout", Stream("stdout"))
    monkeypatch.setattr(T.sys, "stderr", Stream("stderr"))

    def fake_exit(code):
        calls.append(f"_exit {code}")
        raise SystemExit(code)

    try:
        with pytest.raises(SystemExit):
            T.exit_process(None, _exit=fake_exit)
    finally:
        logging.getLogger("pb265").removeHandler(h)
    assert done.is_set()
    assert calls[-1] == "_exit 0"                         # None (a plain return) is RC 0
    assert calls.index("thread done") < calls.index("flush logging") < calls.index("flush stdout")
    assert calls.index("flush stdout") < calls.index("_exit 0") and "flush stderr" in calls


@pytest.mark.parametrize("rc,code", [(0, 0), (1, 1), (3, 3), (True, 1), ("refused", 1)])
def test_exit_code_is_kept(T, rc, code):
    got = []
    T.exit_process(rc, _exit=got.append)
    assert got == [code]


def test_main_block_leaves_through_exit_process():
    src = SRC.read_text(encoding="utf-8")
    tail = src[src.rindex('if __name__ == "__main__":'):]
    assert "cli()" in tail and "sys.exit(main())" not in tail
    assert src.count("_exit=os._exit") == 1 and src.count("os._exit(") == 0   # only exit_process leaves that way
