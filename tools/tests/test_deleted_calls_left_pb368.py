"""PB-368: tools/deleted_calls_left.py is a read-only report. New tool, so there is no old behavior to fail on; the
tests pin what proves a deletion, what stays "not sure", GET only, and that no name or path reaches the output."""
import importlib.util
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SRC_PATH = Path(__file__).resolve().parents[1] / "deleted_calls_left.py"
spec = importlib.util.spec_from_file_location("deleted_calls_left", SRC_PATH)
dcl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dcl)
SRC = SRC_PATH.read_text(encoding="utf-8")

ORG = "99999999-9999-9999-9999-999999999999"
PROJ = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
C_GONE = "11111111-1111-1111-1111-111111111111"      # 410
C_TOMB = "22222222-2222-2222-2222-222222222222"      # tombstone in sync, 404
C_LIVE = "33333333-3333-3333-3333-333333333333"      # 200
C_404 = "44444444-4444-4444-4444-444444444444"       # 404 and no tombstone: not sure
C_503 = "55555555-5555-5555-5555-555555555555"       # server error: not sure
C_CONFLICT = "66666666-6666-6666-6666-666666666666"  # tombstone but 200: live
SLUG = "mike-emily-sync"
WRITE_METHODS = ("PO" + "ST", "PU" + "T", "PAT" + "CH", "DELE" + "TE")


def obj(n, call, rel, size=100, state="confirmed", owner="u1"):
    return {"object_id": "0b%06d-0000-4000-8000-000000000000" % n, "project_id": PROJ, "call_id": call, "kind": "notes",
            "rel_path": rel, "bytes": size, "state": state, "current": True, "owner_id": owner}


F1 = "live/2026-12-01-mike-sync/"
S1 = "2026-12-01-1000-mike-sync"
OBJECTS = [
    obj(1, C_GONE, F1 + S1 + ".notes.md", 100),
    obj(2, C_GONE, F1 + S1 + ".notes.md", 50),                               # a second revision of one file
    obj(3, C_GONE, F1 + ".work/" + S1 + ".sync.json", 10),
    obj(4, C_GONE, F1 + S1 + ".old.md", 999, state="deleted"),               # not counted
    obj(12, None, F1 + S1 + ".brief.md", 3),                                 # no id of its own, same call: left over
    obj(14, None, F1 + "2026-12-01-1500-mike-sync.brief.md", 4),             # same folder, another call: not sure
    obj(15, None, "live/2026-11-20-0900-emily-flat.brief.md", 6),            # an old flat file, no id: not sure
    obj(16, None, F1 + S1 + ".brief.md", 11, owner="u2"),                    # another owner, same key: not sure
    obj(5, C_TOMB, "live/2026-12-02-emily-call/2026-12-02-1000-emily-call.notes.md", 7),
    obj(6, C_LIVE, "live/2026-12-03-live/2026-12-03-1000-live.notes.md", 1000),
    obj(7, C_404, "live/2026-12-04-x/2026-12-04-1000-x.notes.md", 20),
    obj(8, C_503, "live/2026-12-05-y/2026-12-05-1000-y.notes.md", 30),
    obj(9, C_CONFLICT, "live/2026-12-06-z/2026-12-06-1000-z.notes.md", 40),
    obj(10, None, "live/2026-12-07-nocall/2026-12-07-1000-nocall.notes.md", 5),   # a folder with no call id at all
    obj(11, "not-a-uuid", "live/2026-12-07-bad/2026-12-07-1000-bad.notes.md", 5),
    obj(13, None, "docs/readme.md", 9),                                      # a project file, not a call file
]


class FakeServer:
    def __init__(self, objects=None, fail_objects_page=None, sync_ok=True):
        self.objects = OBJECTS if objects is None else objects
        self.calls = []                      # (method, path) of every request that reached the "network"
        self.fail_objects_page = fail_objects_page
        self.sync_ok = sync_ok

    def __call__(self, url, headers):
        u = url.split("//", 1)[1].split("/", 1)[1]
        path, _, query = u.partition("?")
        path = "/" + path
        self.calls.append(("GET", path))
        q = dict(x.split("=", 1) for x in query.split("&") if "=" in x)
        if path == "/v1/me":
            return 200, json.dumps({"user": {"id": "u1", "email": "mike@example.com"},
                                    "organizations": [{"id": ORG, "kind": "team", "name": "Emily Co"},
                                                      {"id": "p", "kind": "personal"}]}).encode()
        if path == "/v1/projects":
            if q.get("org_id") == ORG:
                return 200, b"[]"
            return 200, json.dumps([{"id": PROJ, "name": "Mike and Emily", "local_slug": SLUG}]).encode()
        if path == "/v1/sync":
            if not self.sync_ok:
                return 500, b""
            if not q.get("since"):
                return 200, json.dumps({"changed": [], "deleted": [C_TOMB], "cursor": "k1", "more": True}).encode()
            return 200, json.dumps({"changed": [], "deleted": [C_CONFLICT], "cursor": "k2", "more": False}).encode()
        if path == "/v1/objects":
            page = int(q.get("cursor") or 0)
            if self.fail_objects_page is not None and page == self.fail_objects_page:
                return 503, b""
            rows = self.objects[page * 4:(page + 1) * 4]
            nxt = str(page + 1) if (page + 1) * 4 < len(self.objects) else None
            return 200, json.dumps({"items": rows, "next_cursor": nxt}).encode()
        m = re.fullmatch(r"/v1/calls/([^/]+)", path)
        if m:
            return {C_GONE: (410, b""), C_TOMB: (404, b""), C_LIVE: (200, b"{}"), C_404: (404, b""),
                    C_503: (503, b""), C_CONFLICT: (200, b"{}")}.get(m.group(1), (404, b""))
        return 404, b""


def client(fake):
    return dcl.ReadOnlyClient("https://server.example.invalid", "tok-SECRET", fake)


def test_left_over_not_sure_and_live_are_told_apart():
    rep = dcl.build_report(client(FakeServer()), {})
    (p,) = rep["projects"]
    left, unsure = p["left"], p["not_sure"]
    # the brief with no id of its own is in the folder of the deleted call: left over too (4 files, 5 revisions)
    assert (left["calls"], left["files"], left["revisions"], left["bytes"]) == (2, 4, 5, 170)
    assert sorted(left["ids"]) == ["11111111", "22222222"]
    # 404 and 503 are unproved; a folder with a null or a malformed call id is never "left over"
    assert (unsure["calls"], unsure["files"], unsure["revisions"], unsure["bytes"]) == (7, 7, 7, 81)
    assert unsure["no_call_id_calls"] == 5 and unsure["no_answer_calls"] == 1     # 503 is "run again", not "no proof"
    assert p["not_call_files"] == {"files": 1, "revisions": 1, "bytes": 9}
    assert p["live_calls"] == 2                         # 200 wins over a tombstone


def test_without_a_readable_sync_only_410_proves_a_deletion():
    rep = dcl.build_report(client(FakeServer(sync_ok=False)), {})
    assert rep["projects"][0]["left"]["calls"] == 1
    assert rep["projects"][0]["not_sure"]["calls"] == 8


def test_every_request_is_a_get_and_the_transport_refuses_the_rest():
    fake = FakeServer()
    dcl.build_report(client(fake), {})
    assert fake.calls and {m for m, _ in fake.calls} == {"GET"}
    c = client(fake)
    before = len(fake.calls)
    for method in WRITE_METHODS + ("HEAD", "get"):
        with pytest.raises(ValueError):
            c._request(method, "/v1/me")
    assert len(fake.calls) == before


def test_the_source_has_no_write_method_and_no_engine_import():
    for word in WRITE_METHODS:
        assert not re.search(r"""["']%s["']""" % word, SRC)
    assert "livetips_m0" not in SRC and "call_sync" not in SRC
    assert "data=None" in SRC and chr(0x2014) not in SRC
    assert "--delete" not in SRC and "--remove" not in SRC


def test_a_failed_page_is_not_read_never_a_partial_count():
    rep = dcl.build_report(client(FakeServer(fail_objects_page=1)), {})
    assert rep["projects"] == [{"id": "aaaaaaaa", "not_read": True}]
    assert "not read" in dcl.render(rep)


def test_came_back_checks_local_files_and_says_unknown_without_a_folder(tmp_path):
    f = tmp_path / "live" / "2026-12-01-mike-sync"
    f.mkdir(parents=True)
    (f / (S1 + ".notes.md")).write_text("x", encoding="utf-8")
    rep = dcl.build_report(client(FakeServer()), {SLUG: str(tmp_path)})
    left = rep["projects"][0]["left"]
    assert left["local_checked"] and left["back_files"] == 1 and left["back_unknown"] == 0
    rep2 = dcl.build_report(client(FakeServer()), {})
    assert rep2["projects"][0]["left"]["local_checked"] is False
    assert "unknown" in dcl.render(rep2)
    assert rep["local_unmatched"] == 0 and dcl.build_report(client(FakeServer()), {"nope": "x"})["local_unmatched"] == 1
    assert dcl.came_back(str(tmp_path), "../outside.md") is None and dcl.came_back(str(tmp_path), "/abs.md") is None


def test_output_has_counts_and_short_ids_only(tmp_path, capsys):
    (tmp_path / "live").mkdir()
    rc = dcl.main(["--server", "https://server.example.invalid", "--local", SLUG + "=" + str(tmp_path)],
                  http=FakeServer(), environ={"PACENOTE_ACCESS_TOKEN": "tok-SECRET"})
    cap = capsys.readouterr()
    text = cap.out + cap.err
    assert rc == 0 and "left over: 2 calls, 4 files, 5 revisions, 170 bytes" in text
    for secret in ("Mike", "Emily", "mike", "emily", SLUG, "notes", ".md", "live/", str(tmp_path), "tok-SECRET",
                   "example", PROJ, C_GONE, "server.example"):
        assert secret not in text


def test_token_and_server_are_checked_before_any_request():
    fake = FakeServer()
    assert dcl.main(["--server", "https://s.example.invalid"], http=fake, environ={}) == 2
    assert dcl.main(["--server", "http://plain.example.invalid"], http=fake, environ={"PACENOTE_ACCESS_TOKEN": "t"}) == 2
    assert fake.calls == []


def test_401_says_sign_in_again(capsys):
    rc = dcl.main(["--server", "https://s.example.invalid"], http=lambda u, h: (401, b""),
                  environ={"PACENOTE_ACCESS_TOKEN": "t"})
    assert rc == 3 and "Sign in again" in capsys.readouterr().err


def _serve(mode):
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _note(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else b""
            seen.append((self.command, self.path, body))
            self.send_response(405)
            self.end_headers()

        def do_GET(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append(("GET", self.path, self.rfile.read(n) if n else b""))
            if mode == "redirect" and self.path.startswith("/v1/me"):
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            if self.path.startswith("/v1/me"):
                data = {"user": {"id": "u1", "email": "mike@example.com"}, "organizations": []}
            else:
                data = []
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    for m in WRITE_METHODS + ("HEAD",):
        setattr(H, "do_" + m, H._note)
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


@pytest.mark.parametrize("mode", ["plain", "redirect"])
def test_the_real_transport_sends_only_get_without_a_body_and_follows_no_redirect(mode, capsys):
    srv, seen = _serve(mode)
    try:
        rc = dcl.main(["--server", "http://127.0.0.1:%d" % srv.server_address[1]],
                      environ={"PACENOTE_ACCESS_TOKEN": "tok-SECRET"})
    finally:
        srv.shutdown()
        srv.server_close()
    assert seen and {m for m, _, _ in seen} == {"GET"} and all(b == b"" for _, _, b in seen)
    if mode == "redirect":
        assert rc == 4 and not any(p.startswith("/elsewhere") for _, p, _ in seen)
    else:
        assert rc == 0
    assert "tok-SECRET" not in capsys.readouterr().out
