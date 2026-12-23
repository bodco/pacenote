"""The shell's request to a core step (win/app/src-tauri/src/server.rs `request`): the page's fields at the top level,
`op`, and the saved session under `session` (a dict, the page's own `session` is dropped). QA of 7736983c: m2_calls,
remote_open and storage_prefs read their fields from `args`, so on Windows every slug, id and project was empty
("unknown_project", "bad_id"), and the name of the open copy collided with the account's session. Each module is driven
here with exactly that shape."""
import json

import test_m2_calls_g8 as MT
import test_workspace_m2_g8 as T
from livetips_m0 import m2_calls as M
from livetips_m0 import remote_open as RO
from livetips_m0 import server_step as SS
from livetips_m0 import storage_prefs as SP

ACCOUNT = {"email": "mike@example.invalid", "device_id": "d", "access": "shell"}


def shell(op, **fields):
    """server.rs request(): the fields, the op, the saved session last."""
    r = {k: v for k, v in fields.items() if k != "session"}
    r["op"] = op
    r["session"] = ACCOUNT
    return r


def test_the_fields_are_read_flat_or_from_args():
    assert SS.fields({"op": "x", "slug": "orbit", "session": ACCOUNT}) == {"op": "x", "slug": "orbit", "session": ACCOUNT}
    assert SS.fields({"op": "x", "args": {"slug": "orbit"}}) == {"slug": "orbit"}
    assert SS.page_of({"page": "own", "session": ACCOUNT}) == "own"
    assert SS.page_of({"session": ACCOUNT}) == ""                    # the account's session is never a page's name
    assert SS.page_of({"session": "s-1"}) == "s-1"                    # the older nested shape


def test_m2_calls_rebuild_and_open_in_the_shells_shape(gone):
    data, fake, md = gone
    call = MT.removed(data)[md.name]["call"]
    (data / "state" / "m2-calls.json").unlink()
    r = M.step(MT.Api(fake), shell("rebuild", slug="orbit"), "https://api", data=data)
    assert r["ok"] and r["added"] == 1 and MT.removed(data)[md.name]["call"] == call
    r = M.step(MT.Api(fake), shell("open", slug="orbit", id=md.name, page="own"), "https://api", data=data,
               fetch=MT.fetch_of(fake))
    assert r["ok"] and not r["down"]
    assert any(str(e.get("call") or "").startswith("open/own/") for k, e in T.entries(data).items() if k.startswith(".open/"))


def test_remote_open_in_the_shells_shape(gone):
    data, fake, md = gone
    call = MT.removed(data)[md.name]["call"]
    r = RO.step(MT.Api(fake), shell("list", project=T.PID, call=call), "https://api", data=data)
    assert r["ok"] and any(f["name"] == md.name for f in r["files"])
    ids = [f["id"] for f in r["files"] if f["name"] == md.name]
    r = RO.step(MT.Api(fake), shell("open", project=T.PID, call=call, ids=ids, page="s-1"), "https://api", data=data,
                fetch=MT.fetch_of(fake))
    assert r["ok"] and r["files"]
    assert any(str(e.get("call") or "").startswith("open/s-1/") for k, e in T.entries(data).items() if k.startswith(".open/"))
    assert RO.step(None, shell("close", page="s-1"), "https://api", data=data)["ok"]


def test_storage_prefs_in_the_shells_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(SP, "me_of", lambda api: None)
    monkeypatch.setattr(SP, "choose_default", lambda api, d, m: {"dirty": False})
    r = SP.step(None, shell("set_default", mode="server_copy"), data=tmp_path)
    assert r["ok"] and r["default"] == "server_copy"
    assert SP.step(None, shell("set_default", mode="server"), data=tmp_path) == {"ok": False, "error": "bad_mode"}


from test_m2_calls_g8 import gone  # noqa: E402,F401  the fixture
