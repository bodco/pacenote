"""G8 steps under the Windows shell's single session owner (session.rs, shell_access): the shell keeps stdin open for
its access answers, so these modules read only their request line, and they ask the shell for the token instead of
refreshing it themselves."""
import io
import json

import pytest

from livetips_m0 import call_sync, m2_calls, remote_open, shell_access, storage_prefs

S = {"email": "mike@example.com", "user_id": "u-1", "device_id": "d-1", "access": "shell"}


class OpenPipe:
    """The shell's stdin as session.rs leaves it: lines arrive, the end never comes while the step runs."""

    def __init__(self, *lines):
        self.lines = [json.dumps(x) + "\n" for x in lines]

    def readline(self):
        return self.lines.pop(0) if self.lines else ""

    def read(self, *a):
        raise AssertionError("read to the end: this step would wait for the shell forever")


@pytest.fixture
def shell(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr("sys.__stdout__", out)

    def start(module, req, *answers):
        monkeypatch.setattr("sys.stdin", OpenPipe(req, *answers))
        printed = io.StringIO()
        monkeypatch.setattr("sys.stdout", printed)
        assert module.main(["--api", "https://example.com"]) == 0
        return json.loads(printed.getvalue().splitlines()[-1]), [json.loads(x) for x in out.getvalue().splitlines()]
    yield start
    shell_access._source = shell_access._token = None


def no_refresh(*a, **k):
    raise AssertionError("a G8 step refreshed the Pacenote session itself")


@pytest.mark.parametrize("module, op", [(m2_calls, "rebuild"), (remote_open, "list"), (storage_prefs, "status")])
def test_a_g8_step_reads_its_line_and_takes_the_token_from_the_shell(shell, monkeypatch, module, op):
    monkeypatch.setattr(call_sync.Api, "raw", no_refresh)
    monkeypatch.setattr(module, "step", lambda api, r, *rest: {"ok": True, "token": api.token()})
    out, asked = shell(module, {"op": op, "session": S}, {"access_token": "A1", "for": 800})
    assert out == {"ok": True, "token": "A1"}
    assert asked == [{"need": "access", "stale": False}]


@pytest.mark.parametrize("module", [m2_calls, remote_open, storage_prefs])
def test_a_g8_step_signed_out_by_the_shell_says_so(shell, monkeypatch, module):
    monkeypatch.setattr(call_sync.Api, "raw", no_refresh)
    monkeypatch.setattr(module, "step", lambda api, r, *rest: {"ok": True, "token": api.token()})
    op = {m2_calls: "rebuild", remote_open: "list", storage_prefs: "status"}[module]
    out, _ = shell(module, {"op": op, "session": S}, {"signed_in": False})
    assert out["ok"] is False and out["signed_in"] is False
