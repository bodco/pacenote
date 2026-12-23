"""G8 (M2 on Windows): a confirmed file is removed only when its bytes still hash to what the server confirmed, at
the moment of removal. Size and modified time alone can miss an edit (same size, mtime put back); with `verify` the
file is hashed again and an edit makes it pending, so it is uploaded again and never lost."""
import hashlib
import os

from livetips_m0.sx3 import workspace as WS

T0 = 1_700_000_000.0
AT = "2026-12-23T10:00:00Z"


def same(path, e):
    with open(path, "rb") as f:
        return "local-sha256:" + hashlib.sha256(f.read()).hexdigest() == e.get("hmac_plain")


def confirmed(ws, rel, data, call="p1/live/a/call.md"):
    ws.mark_pending(rel, call=call, now=T0)
    ws.write_bytes(rel, data)
    assert ws.confirm(rel, ws.entries()[rel]["hmac_plain"], "o-" + rel, verified_at=AT)


def edit_keeping_stat(ws, rel, data):
    p = ws.root / rel
    st = os.stat(p)
    p.write_bytes(data)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert os.stat(p).st_size == st.st_size and os.stat(p).st_mtime_ns == st.st_mtime_ns


def test_wipe_call_hashes_again_and_keeps_an_edited_file(tmp_path):
    ws = WS.Workspace(tmp_path / "ws", verify=same)
    confirmed(ws, "p1/live/a/call.md", b"hello")
    confirmed(ws, "p1/live/a/call.notes.md", b"notes")
    edit_keeping_stat(ws, "p1/live/a/call.notes.md", b"NOTES")
    r = ws.wipe_call("p1/live/a/call.md")
    assert r["wiped"] == [] and "p1/live/a/call.notes.md" in r["reclaimed"]
    assert (ws.root / "p1/live/a/call.notes.md").read_bytes() == b"NOTES"
    assert (ws.root / "p1/live/a/call.md").exists()             # the whole call stays while one file waits
    assert ws.entries()["p1/live/a/call.notes.md"]["state"] == "pending"


def test_wipe_call_removes_files_that_still_match(tmp_path):
    ws = WS.Workspace(tmp_path / "ws", verify=same)
    confirmed(ws, "p1/live/a/call.md", b"hello")
    r = ws.wipe_call("p1/live/a/call.md")
    assert r["wiped"] == ["p1/live/a/call.md"] and not (ws.root / "p1/live/a/call.md").exists()


def test_app_start_wipe_hashes_again(tmp_path):
    ws = WS.Workspace(tmp_path / "ws", verify=same)
    confirmed(ws, "p1/live/a/call.md", b"hello")
    edit_keeping_stat(ws, "p1/live/a/call.md", b"HELLO")
    r = ws.wipe_app_start()
    assert r["wiped"] == [] and r["reclaimed"] == ["p1/live/a/call.md"]


def test_a_verify_that_fails_to_read_keeps_the_file(tmp_path):
    def broken(path, e):
        raise OSError("locked")
    ws = WS.Workspace(tmp_path / "ws", verify=broken)
    confirmed(ws, "p1/live/a/call.md", b"hello")
    r = ws.wipe_call("p1/live/a/call.md")
    assert r["wiped"] == [] and (ws.root / "p1/live/a/call.md").exists()


def test_downloaded_copies_are_not_hashed(tmp_path):
    seen = []
    ws = WS.Workspace(tmp_path / "ws", verify=lambda p, e: seen.append(p) or False)
    ws.add_downloaded("p1/brief.md", b"b", hmac_plain="h", object_id="o", call="prep", now=T0)
    assert ws.wipe_call("prep")["wiped"] == ["p1/brief.md"] and seen == []


def test_without_verify_nothing_changes(tmp_path):
    ws = WS.Workspace(tmp_path / "ws")
    confirmed(ws, "p1/live/a/call.md", b"hello")
    assert ws.wipe_call("p1/live/a/call.md")["wiped"] == ["p1/live/a/call.md"]


def test_the_worker_workspace_hashes_with_its_own_key(tmp_path):
    from types import SimpleNamespace
    from livetips_m0.sx3.host import ProjectHost
    root = tmp_path / "support" / "workspace"
    (root / "p1").mkdir(parents=True)
    me = SimpleNamespace(session=SimpleNamespace(workspace_root=root),
                         hmac_file=lambda path: "k:" + hashlib.sha256(open(path, "rb").read()).hexdigest())
    ws, prefix = ProjectHost._workspace(me, root / "p1")
    rel = "p1/live/a/call.md"
    ws.mark_pending(rel, call=rel, now=T0)
    ws.write_bytes(rel, b"hello")
    ws.stamp(rel, me.hmac_file(ws.root / rel))
    assert ws.confirm(rel, me.hmac_file(ws.root / rel), "o1", verified_at=AT)
    edit_keeping_stat(ws, rel, b"HELLO")
    assert ws.wipe_call(rel)["reclaimed"] == [rel] and (ws.root / rel).read_bytes() == b"HELLO"


def test_a_confirmed_file_the_server_has_not_read_back_stays(tmp_path):
    ws = WS.Workspace(tmp_path / "ws", verify=same)
    rel = "p1/live/a/call.md"
    ws.mark_pending(rel, call=rel, now=T0)
    ws.write_bytes(rel, b"hello")
    assert ws.confirm(rel, ws.entries()[rel]["hmac_plain"], "o1")          # no verified_at
    assert ws.wipe_call(rel)["blocked"] == [rel] and (ws.root / rel).exists()
    assert ws.wipe_app_start()["blocked"] == [rel] and (ws.root / rel).exists()
    assert WS.Workspace(tmp_path / "ws").wipe_call(rel)["wiped"] == [rel]   # the Mac bridge, unchanged
