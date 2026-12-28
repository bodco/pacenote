"""G8 and A20a on Windows: a colleague's call opened from the Pacenote server (the Mac's RemoteOpen.swift rules)."""
import json
from pathlib import Path

from livetips_m0 import call_sync as CS
from livetips_m0 import remote_open as RO

P, C = "proj-1", "call-7"


class Api:
    """GET /v1/objects answers by cursor; `down` raises Offline, an int answers that status."""

    def __init__(self, pages=None, status=200, down=False):
        self.pages, self.status, self.down, self.paths = pages or {}, status, down, []

    def call(self, method, path, body=None, headers=None):
        self.paths.append((method, path))
        if self.down:
            raise CS.Offline("no network")
        if self.status != 200:
            return self.status, b'{"error":"nope"}'
        cur = path.split("cursor=")[1] if "cursor=" in path else ""
        return 200, json.dumps(self.pages.get(cur, {"items": []})).encode()

    def token(self):
        return "t"


def obj(i, kind, rel, call=C, current=True):
    return {"object_id": f"obj-{i}", "kind": kind, "rel_path": rel, "call_id": call, "current": current}


def items():
    return {"": {"items": [obj(1, "transcript_md", "live/2026-12-04-1000-weekly.app.md"), obj(2, "recording", "video/2026-12-04-1000-weekly.recording.m4a"),
                           obj(3, "notes", "live/old.md", current=False), {"object_id": "../x", "kind": "x"}], "next_cursor": "c2"},
            "c2": {"items": [obj(4, "notes", "live/2026-12-04-1000-weekly.app.md"), obj(5, "notes", "x.md", call="other-call")]}}


def fetch_ok(log):
    def f(want, st):
        log.append([w["id"] for w in want])
        for w in want:
            (Path(st) / w["file"]).write_bytes(b"bytes of " + w["id"].encode())
        return [{"id": w["id"], "ok": True, "reason": None} for w in want]
    return f


def test_the_list_is_metadata_with_safe_names_and_pages():
    api = Api(items())
    r = RO.step(api, {"op": "list", "args": {"project": P, "call": C}}, "https://api")
    assert r["ok"] and not r["down"]
    assert [(f["id"], f["rel"], f["media"]) for f in r["files"]] == [
        ("obj-1", ".open/call-7/2026-12-04-1000-weekly.app.md", False),
        ("obj-2", ".open/call-7/2026-12-04-1000-weekly.recording.m4a", True),
        ("obj-4", ".open/call-7/2-2026-12-04-1000-weekly.app.md", False)]      # a twin name gets its own path
    assert all(m == "GET" and p.startswith("/v1/objects?project_id=proj-1&call_id=call-7&current_only=true") for m, p in api.paths)
    assert len(api.paths) == 2
    assert RO.list_path("p/../x", C) is None and RO.list_path(P, "") is None
    assert RO.picks([obj(9, "x", ".hidden")], C)[0]["rel"] == ".open/call-7/x-obj-9"


def test_open_moves_the_file_in_as_downloaded_and_close_wipes_it(tmp_path):
    log = []
    r = RO.step(Api(items()), {"op": "open", "args": {"session": "s-1", "project": P, "call": C, "ids": ["obj-2"]}}, "https://api",
                data=tmp_path, fetch=fetch_ok(log))
    assert r["ok"] and log == [["obj-2"]]
    f = Path(r["files"]["obj-2"])
    assert f.read_bytes() == b"bytes of obj-2" and f.parent == tmp_path / "workspace" / ".open" / C
    man = json.loads((tmp_path / "workspace" / "manifest.json").read_text(encoding="utf-8"))
    e = man["entries"][".open/call-7/2026-12-04-1000-weekly.recording.m4a"]
    assert e["state"] == "downloaded" and e["call"] == "open/s-1/.open/call-7/2026-12-04-1000-weekly.recording.m4a"
    assert not (tmp_path / "workspace-open" / "s-1").exists()               # the staging folder is gone
    assert RO.step(None, {"op": "close", "args": {"session": "s-1"}}, "https://api", data=tmp_path)["ok"]
    assert not f.exists()


def test_a_server_down_or_no_network_opens_nothing_and_leaves_nothing(tmp_path):
    for api in (Api(status=503), Api(down=True)):
        r = RO.step(api, {"op": "open", "args": {"session": "s-1", "project": P, "call": C, "ids": ["obj-2"]}}, "https://api",
                    data=tmp_path, fetch=fetch_ok([]))
        assert r == {"ok": True, "down": True, "files": {}, "failed": {}}
    assert RO.step(Api(down=True), {"op": "list", "args": {"project": P, "call": C}}, "https://api")["down"] is True

    def cut(want, st):                                          # the download stops half way: the server went away
        (Path(st) / want[0]["file"]).write_bytes(b"half")
        return [{"id": want[0]["id"], "ok": False, "reason": "offline"}]
    r = RO.step(Api(items()), {"op": "open", "args": {"session": "s-2", "project": P, "call": C, "ids": ["obj-1"]}}, "https://api",
                data=tmp_path, fetch=cut)
    assert r["down"] and not list((tmp_path / "workspace-open").glob("*")) and not (tmp_path / "workspace" / ".open").exists()


def test_a_refused_list_or_download_says_why_and_keeps_nothing(tmp_path):
    r = RO.step(Api(status=403), {"op": "open", "args": {"session": "s-1", "project": P, "call": C, "ids": ["obj-2"]}}, "https://api",
                data=tmp_path, fetch=fetch_ok([]))
    assert r == {"ok": False, "error": "http_403", "code": 403}

    def forbidden(want, st):
        return [{"id": w["id"], "ok": False, "reason": "forbidden"} for w in want]
    r = RO.step(Api(items()), {"op": "open", "args": {"session": "s-1", "project": P, "call": C, "ids": ["obj-2"]}}, "https://api",
                data=tmp_path, fetch=forbidden)
    assert r["ok"] is False and r["error"] == "forbidden" and not (tmp_path / "workspace" / ".open").exists()


def test_a_crash_with_a_page_open_leaves_nothing_after_sweep_and_other_sessions_go_at_the_next_open(tmp_path):
    for s in ("s-1", "s-2"):
        RO.step(Api(items()), {"op": "open", "args": {"session": s, "project": P, "call": C, "ids": ["obj-1"] if s == "s-1" else ["obj-2"]}},
                "https://api", data=tmp_path, fetch=fetch_ok([]))
    ws = tmp_path / "workspace" / ".open" / C
    assert [p.name for p in ws.iterdir()] == ["2026-12-04-1000-weekly.recording.m4a"]   # s-1's file went when s-2 opened
    (tmp_path / "workspace-open" / "s-9").mkdir(parents=True)                           # a download killed by a quit
    assert RO.step(None, {"op": "sweep", "args": {}}, "https://api", data=tmp_path)["ok"]
    assert not (ws.exists() and list(ws.iterdir())) and not (tmp_path / "workspace-open" / "s-9").exists()


def test_a_file_changed_while_open_stays(tmp_path):
    r = RO.step(Api(items()), {"op": "open", "args": {"session": "s-1", "project": P, "call": C, "ids": ["obj-1"]}}, "https://api",
                data=tmp_path, fetch=fetch_ok([]))
    f = Path(r["files"]["obj-1"])
    f.write_bytes(b"my own notes on it, longer than before")
    RO.step(None, {"op": "close", "args": {"session": "s-1"}}, "https://api", data=tmp_path)
    assert f.exists()


def test_bad_ids_are_refused_before_anything_runs(tmp_path):
    assert RO.step(Api(items()), {"op": "open", "args": {"session": "../s", "project": P, "call": C, "ids": []}}, "https://api",
                   data=tmp_path, fetch=fetch_ok([]))["error"] == "bad_id"
    assert RO.step(None, {"op": "close", "args": {"session": ""}}, "https://api", data=tmp_path)["error"] == "bad_session"
