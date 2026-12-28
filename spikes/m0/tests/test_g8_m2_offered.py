"""G8: "only on the server" (M2) is offered on Windows as on the Mac (Bohdan, 0.36.1): a new account is suggested it,
the default for new projects can be it, and the core moves a project to it. A project already there stays server-only
and loses nothing (its calls record in the workspace and upload, as tests/test_workspace_m2_g8.py checks in full)."""
import pytest

import test_workspace_m2_g8 as T
from livetips_m0 import storage_prefs as SP
from livetips_m0 import sx3_drive as D
from livetips_m0 import workspace_m2 as W


def test_this_pc_offers_every_mode_as_the_mac_does():
    assert SP.OFFERED == SP.MODES
    assert SP.suggested("newAccount") == "server" and SP.suggested("existing") == "server_copy"   # StorageFirstRun.suggested


@pytest.mark.parametrize("op", ["plan", "start", "switch"])
def test_the_core_takes_a_move_to_the_server_alone_to_the_project(tmp_path, op, monkeypatch):
    asked = []

    def ctx(*a, **k):
        asked.append(op)
        raise D.CS.Offline("no network in this test")
    monkeypatch.setattr(D, "context", ctx)
    try:
        out = D.step(None, {"op": op, "slug": "orbit", "args": {"to": "server"}}, "https://api.invalid", tmp_path)
    except D.CS.Offline:
        out = {}
    assert asked == [op] and out.get("error") != "m2_later"


def test_the_default_for_new_projects_can_be_the_server_alone(tmp_path):
    import test_storage_prefs_win as P
    out = SP.step(P.api(down=True), {"op": "set_default", "args": {"mode": "server"}}, data=tmp_path)
    assert out["ok"] and out["default"] == "server"


def test_a_project_already_on_the_server_alone_stays_so_and_loses_nothing(tmp_path, monkeypatch):
    D_, data, md, key, seen = T._drive_setup(tmp_path, monkeypatch, {"files": 0, "confirmed": 5, "stopped": None})
    assert W.handle(data, {"op": "place", "slug": "orbit"})["dir"]  # its calls still record in the workspace
    out = D.step(None, {"op": "after_call", "slug": "orbit", "dedup_key": key, "args": {}}, "https://api.invalid", data)
    assert out["mode"] == "server" and seen["ops"][0]["op"] == "upload_pending"
    assert out["workspace"]["wiped"] == [T.MD]                       # only after every file was confirmed and read back


# --- the move of a project from this PC to the server alone (M1 > M2) removes nothing on this PC --------------------
# On the Mac, Pacenote's originals leave only through sx3.localdelete (delete_plan / delete_apply, with the person's
# confirmation and a verified backup). Windows never sends those ops, so a move keeps every file; only the calls
# recorded after it leave, from the temporary workspace, after a verified upload (test_workspace_m2_g8, test_g8_tail_hold).

import inspect  # noqa: E402

import test_g8_move_presync as MP  # noqa: E402
from livetips_m0 import call_sync as CS  # noqa: E402
from livetips_m0.sx3 import worker as WK  # noqa: E402


@pytest.mark.parametrize("answer", [[{"state": "done"}], [{"state": "incomplete", "reason": "offline"}],
                                    [{"state": "stopped", "reason": "file_locked"}], [None]])
def test_a_move_to_the_server_alone_asks_only_to_upload_and_every_file_stays(tmp_path, monkeypatch, answer):
    data, root, p = MP.project(tmp_path)
    before = sorted(x.relative_to(root) for x in root.rglob("*") if x.is_file())
    sent = []

    def drive(api, api_url, d, slug, key, ops, *a, **k):
        sent.extend(o["op"] for o in ops)
        return answer                                             # done, offline, a locked file, or a quit (no answer)
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", "proj-1"))
    monkeypatch.setattr(D, "drive", drive)
    monkeypatch.setattr(CS, "sync_call", MP.Syncs())
    D.step(None, {"op": "start", "slug": "orbit", "args": {"to": "server"}}, MP.API, data)
    assert sent == ["start"]
    assert sorted(x.relative_to(root) for x in root.rglob("*") if x.is_file() and x.name != ".sync.json"
                  and not x.name.endswith(".sync.json")) == before


def test_windows_never_asks_the_engine_to_delete_the_originals():
    assert not {"delete_plan", "delete_apply"} & set(D.OPS)
    src = inspect.getsource(D)
    assert '"delete_plan"' not in src and '"delete_apply"' not in src
    start = inspect.getsource(WK.Worker.op_start)
    assert "local_delete" not in start and "unlink" not in start and "rmtree" not in start
