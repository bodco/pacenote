"""G8: "only on the server" (M2) stays hidden on Windows until it passed live. A project cannot move to it, neither from
the window nor through the core, while a project another computer already put there stays server-only and loses
nothing (its calls record in the workspace and upload, as tests/test_workspace_m2_g8.py checks in full)."""
import pytest

import test_workspace_m2_g8 as T
from livetips_m0 import storage_prefs as SP
from livetips_m0 import sx3_drive as D
from livetips_m0 import workspace_m2 as W


def test_this_pc_offers_no_move_to_the_server_alone():
    assert "server" not in SP.OFFERED and SP.suggested("newAccount") == "server_copy"


@pytest.mark.parametrize("op", ["plan", "start", "switch"])
def test_the_core_refuses_a_move_to_the_server_alone(tmp_path, op, monkeypatch):
    def no_server(*a, **k):
        raise AssertionError("asked the server")
    monkeypatch.setattr(D, "context", no_server)
    out = D.step(None, {"op": op, "slug": "orbit", "args": {"to": "server"}}, "https://api.invalid", tmp_path)
    assert out == {"ok": False, "error": "m2_later"}


def test_the_default_for_new_projects_cannot_be_the_server_alone(tmp_path):
    out = SP.step(None, {"op": "set_default", "args": {"mode": "server"}}, data=tmp_path)
    assert out.get("ok") is False


def test_a_project_already_on_the_server_alone_stays_so_and_loses_nothing(tmp_path, monkeypatch):
    D_, data, md, key, seen = T._drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    assert W.handle(data, {"op": "place", "slug": "orbit"})["dir"]  # its calls still record in the workspace
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert out["mode"] == "server" and seen["ops"][0]["op"] == "upload_pending"
    assert out["workspace"]["wiped"] == [T.MD]                       # only after every file was confirmed and read back
