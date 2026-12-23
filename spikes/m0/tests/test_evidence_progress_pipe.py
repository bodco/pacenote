"""PB-350: the evidence progress line survives a closed pipe and the pass goes on."""
import sys

from livetips_m0.evidence import __main__ as M


class Dead:
    def write(self, s):
        raise BrokenPipeError()

    def flush(self):
        raise BrokenPipeError()


def test_progress_survives_a_closed_pipe(monkeypatch):
    old = sys.stdout
    monkeypatch.setattr(M, "_progress_closed", False, raising=False)
    monkeypatch.setattr(sys, "stdout", Dead())
    M._progress(1, 10)                      # must not raise
    M._progress(2, 10)
    assert M._progress_closed is True
    sys.stdout.write("x")                   # stdout was pointed at devnull: harmless
    sys.stdout.close()
    monkeypatch.setattr(sys, "stdout", old)
