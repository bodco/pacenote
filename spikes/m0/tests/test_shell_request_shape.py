"""The shell's requests to the core, as the shell really builds them: `tests/fixtures/shell_requests.json` is written and
compared by the Rust test `server::tests::shell_requests_match_the_cores_fixture`, so the two sides cannot drift apart.
QA of 7736983c: m2_calls, remote_open and storage_prefs read their fields from `args` while server.rs `request` sends
them flat (next to `op` and the account's `session`), so on Windows every slug, id and project was empty, and the name
of an open copy, sent as `session`, was replaced by the account's session. Every module the shell reaches is checked."""
import importlib
import inspect
import json
from pathlib import Path

import pytest

import test_m2_calls_g8 as MT
import test_workspace_m2_g8 as T
from livetips_m0 import m2_calls as M
from livetips_m0 import remote_open as RO
from livetips_m0 import server_step as SS
from livetips_m0 import storage_prefs as SP

SHAPES = json.loads((Path(__file__).parent / "fixtures" / "shell_requests.json").read_text(encoding="utf-8"))
EXAMPLE = SHAPES["server"]["example"]
ACCOUNT = EXAMPLE["session"]


def shell(op, **fields):
    """server.rs request(): the page's fields flat, `op` and the account's session put over any of the page's."""
    shape = {k: v for k, v in fields.items() if k not in ("session", "op")}
    shape.update(op=op, session=EXAMPLE["session"])
    return shape


def test_the_fixture_is_the_shells_flat_shape():
    assert EXAMPLE["op"] == "open" and isinstance(EXAMPLE["session"], dict) and "args" not in EXAMPLE
    assert EXAMPLE["page"] == "own" and EXAMPLE["slug"] == "orbit"
    assert shell("open", **{"slug": "orbit", "id": EXAMPLE["id"], "page": "own", "session": "x"}) == EXAMPLE


@pytest.mark.parametrize("module", sorted(SHAPES["server"]["modules"]))
def test_every_module_over_the_shell_reads_its_fields_flat(module):
    """No module reached through server.rs reads `args` by itself (server_step.fields reads both shapes), and none takes
    a page's value from `session` or `op`, which the shell replaces."""
    src = inspect.getsource(importlib.import_module(module))
    assert 'req.get("args")' not in src and "req['args']" not in src and 'req["args"]' not in src, module
    for bad in ('a.get("session") or', 'str(a.get("session")', 'a["session"]'):
        assert bad not in src, (module, bad)


def test_the_other_channels_keep_their_own_shapes():
    sx3 = SHAPES["sx3"]                                  # sx3.rs: nested `args`, the account and the key apart
    assert sx3["op"] == "after_call" and sx3["slug"] == "orbit" and sx3["dedup_key"] == "KEY"
    assert sx3["args"] == {"workspace": "C:/w"} and sx3["session"] == ACCOUNT
    src = inspect.getsource(importlib.import_module("livetips_m0.sx3_drive"))
    assert 'req.get("args")' in src and 'req.get("slug")' in src and 'req.get("dedup_key")' in src
    sync = SHAPES["sync"]                                # sync.rs: the account and the flags only
    assert sync["session"] == ACCOUNT and sync["sx3"] is True
    acc = SHAPES["account"]                              # account.rs: the page's fields flat, its session dropped
    assert acc["op"] == "rights" and acc["session"] == ACCOUNT and acc["device_name"] == "PC-1"
    assert SHAPES["analytics"] == {"session": ACCOUNT}   # analytics.rs flush_request
    pull = SHAPES["pull"]                                # pull.rs: flat, the account and the phone pull's flags
    assert pull["session"] == ACCOUNT and pull["lang"] == "en" and pull["sx3"] is True and pull["sweep"] is True
    assert isinstance(pull["in_work"], list)
    # each reader takes these fields flat, where the shell puts them (notion.rs adds `record` and `manual` the same way)
    readers = {"livetips_m0.call_sync": ['req.get("session")', 'req.get("project")'],
               "livetips_m0.pn_account": ['req.get("device_name")'],
               "livetips_m0.notion_link": ['req.get("session")', 'req.get("record")', 'req.get("manual")'],
               "livetips_m0.analytics": ['req.get("session")'],
               "livetips_m0.call_pull": ['req.get("session")', 'req.get("lang")', 'req.get("in_work")', 'req.get("sx3")', 'req.get("sweep")']}
    for module, reads in readers.items():
        src = inspect.getsource(importlib.import_module(module))
        assert all(r in src for r in reads) and 'req.get("args")' not in src, module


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
