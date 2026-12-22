"""The recording's copy in Google Drive for the Windows client (parity A21), with Drive faked: the folder store and its
states, the names, the transcript file, a resumable upload that loses a piece, a moved folder, a gone folder and the
second consent's scopes."""
import json
from datetime import datetime, timezone
from pathlib import Path

from livetips_m0 import gcal as G
from livetips_m0 import gdrive as D
from livetips_m0 import recording


def call(tmp_path, seconds=12.0, size=D.CHUNK + 1000, title="Weekly sync", project="acme"):
    live = tmp_path / "proj" / "live" / "2026-12-18-weekly"
    live.mkdir(parents=True)
    md = live / "x.md"
    md.write_text("# Live transcript: Weekly sync\n- Start: 2026-12-18T10:00:00\n\n"
                  "[10:00:05] Mike (en): Hi all (2.1s)\n[10:00:09] Them [S2] (en): Hello Mike\n", encoding="utf-8")
    vid = recording.folder(str(md))
    vid.mkdir(parents=True)
    f = vid / "x.recording.mp4"
    f.write_bytes(b"v" * size)
    recording.add_part(str(md), str(f), "video", seconds, started="2026-12-18T10:00:00Z", title=title, project=project)
    return md


class FakeDrive:
    """Just enough of Drive v3: folders by name, the resumable session (drops the first piece once), multipart."""

    def __init__(self, drop_first=True, gone=(), moved=None):
        self.files, self.n, self.drop, self.gone, self.moved = {}, 0, drop_first, set(gone), moved or {}
        self.log, self.got = [], {}

    def new_id(self):
        self.n += 1
        return f"id{self.n}"

    def __call__(self, method, url, headers, body):
        self.log.append((method, url.split("?")[0]))
        assert headers.get("Authorization") == "Bearer at"
        if url.startswith(D.API + "?") and method == "GET":
            q = url.split("q=", 1)[1]
            from urllib.parse import unquote_plus
            q = unquote_plus(q.split("&")[0])
            name = q.split("name = '", 1)[1].split("'", 1)[0]
            hit = [i for i, f in self.files.items() if f["name"] == name and f.get("folder") and i not in self.gone]
            return 200, {}, json.dumps({"files": [{"id": i} for i in hit]}).encode()
        if url.startswith(D.API + "?") and method == "POST":
            o = json.loads(body)
            i = self.new_id()
            self.files[i] = {"name": o["name"], "folder": True, "parents": o.get("parents", [])}
            return 200, {}, json.dumps({"id": i}).encode()
        if url.startswith(D.API + "/") and method == "GET":
            i = url[len(D.API) + 1:].split("?")[0]
            if i in self.gone or i not in self.files:
                return 404, {}, b'{"error": {"message": "File not found"}}'
            f = self.files[i]
            return 200, {}, json.dumps({"id": i, "name": f["name"], "driveId": self.moved.get(i, "")}).encode()
        if url.startswith(D.UPLOAD + "?uploadType=resumable"):
            o = json.loads(body)
            self.got["meta"] = o
            self.got["total"] = int(headers["X-Upload-Content-Length"])
            self.got["data"] = b""
            return 200, {"location": "https://upload.example/session1"}, b""
        if url == "https://upload.example/session1":
            rng = headers["Content-Range"]
            if rng.startswith("bytes */"):
                kept = len(self.got["data"])
                return 308, ({"range": f"bytes=0-{kept - 1}"} if kept else {}), b""
            start = int(rng.split(" ")[1].split("-")[0])
            if self.drop and start > 0:
                self.drop = False
                return 503, {}, b""
            assert start == len(self.got["data"])
            self.got["data"] += body
            if len(self.got["data"]) < self.got["total"]:
                return 308, {"range": f"bytes=0-{len(self.got['data']) - 1}"}, b""
            i = self.new_id()
            self.files[i] = {"name": self.got["meta"]["name"], "parents": self.got["meta"]["parents"]}
            return 200, {}, json.dumps({"id": i, "webViewLink": f"https://drive.google.com/file/d/{i}/view"}).encode()
        if url.startswith(D.UPLOAD + "?uploadType=multipart") or url.startswith(D.UPLOAD + "/"):
            fid = None if url.startswith(D.UPLOAD + "?") else url[len(D.UPLOAD) + 1:].split("?")[0]
            text = body.decode()
            meta = json.loads(text.split("\r\n\r\n", 1)[1].split("\r\n--", 1)[0])
            if fid is None:
                if any(p in self.gone for p in meta.get("parents", [])):
                    return 404, {}, b"{}"
                fid = self.new_id()
                self.files[fid] = {"name": meta["name"], "parents": meta.get("parents", [])}
            self.files[fid]["text"] = text.split("charset=UTF-8\r\n\r\n")[2].rsplit("\r\n--", 1)[0]
            self.files[fid]["name"] = meta["name"]
            return 200, {}, json.dumps({"id": fid, "webViewLink": f"https://drive.google.com/file/d/{fid}/view"}).encode()
        raise AssertionError(f"unexpected {method} {url}")


def tok_post(url, form):
    assert form["grant_type"] == "refresh_token"
    return {"access_token": "at"}


ACC = [{"email": "Mike@Example.com", "refresh_token": "rt", "scopes": [D.DRIVE_FILE]}]
CLIENT = {"client_id": "cid", "client_secret": "cs"}


def test_extra_scope_groups_and_second_consent():
    url = G.auth_url("cid", "http://127.0.0.1:5", "st", "ch", "mike@example.com", ["drive"])
    assert "drive.file" in url and "include_granted_scopes=true" in url
    base = G.auth_url("cid", "http://127.0.0.1:5", "st", "ch")
    assert "drive" not in base and "include_granted_scopes=false" in base
    assert G.scopes_for(["links", "bogus"])[-1].endswith("presentations.readonly")
    assert D.pick_account({}, [{"email": "a@x.com", "refresh_token": "r", "scopes": []}]) is None
    two = [{"email": "a@x.com", "refresh_token": "r", "scopes": [D.DRIVE_FILE]},
           {"email": "b@x.com", "refresh_token": "r", "scopes": [D.DRIVE_FILE]}]
    assert D.pick_account({"driveAccount": "B@x.com"}, two)["email"] == "b@x.com"
    assert D.pick_account({"driveAccount": "c@x.com"}, two)["email"] == "a@x.com"


def test_states_names_and_transcript_text():
    assert D.folder_state(200, {"trashed": True}) == "unavailable"
    assert D.folder_state(200, {"capabilities": {"canAddChildren": False}}) == "unavailable"
    assert D.folder_state(200, {}) == "ok"
    assert D.folder_state(404, {}) == "unavailable"
    assert D.folder_state(403, {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}) == "retry"
    assert D.folder_state(403, {"error": {"errors": [{"reason": "insufficientFilePermissions"}]}}) == "unavailable"
    for s in (0, 401, 429, 500):
        assert D.folder_state(s, {}) == "retry"
    assert D.confirmed("bytes=0-8388607") == 8388608 and D.confirmed(None) is None
    assert D.query_name("Mike's") == "Mike\\'s"
    p1 = {"file": "x.recording.mp4", "kind": "video", "started": "2026-12-18T10:00:00Z"}
    p2 = {"file": "x.recording-2.mp4", "kind": "audio", "started": "2026-12-18T10:30:00Z", "callPart": 2}
    n1 = D.part_name("A/B", p1, [p1, p2])
    assert n1.endswith(" A-B.mp4") and n1[:4] == "2026"
    assert D.part_name("A", p2, [p1, p2]).endswith("A (part 2).m4a")
    assert D.part_name("", p1, [p1]) == "x.recording.mp4"
    assert D.lines("[10:00:05] Mike (en): Hi (2.1s)\n[10:00:09] Them [S2] (en): Yo\nheader") == [
        ("10:00:05", "Mike", "Hi"), ("10:00:09", "Them 2", "Yo")]
    t = D.render("Sync", datetime(2026, 12, 18, 10, 0), 30, "acme", ["Mike"], "")
    assert "_No speech was transcribed._" in t and "- Duration: 30 min" in t and "this PC" in t
    assert D.fnv("a") == "af63dc4c8601ec8c"      # FNV-1a 64 of "a", as DriveTranscript.hash
    assert chr(0x2014) not in t


def test_upload_resumes_a_dropped_piece_and_stamps_the_part(tmp_path):
    md = call(tmp_path)
    data = tmp_path / "data"
    recording.save(data, {"transcriptDrive": "with_recording"})
    fake, said, slept = FakeDrive(), [], []
    r = D.upload(data, md, CLIENT, ACC, http=fake, sleep=slept.append, say=said.append, post=tok_post)
    assert r["ok"] and r["link"].startswith("https://drive.google.com/file/d/")
    assert fake.got["data"] == b"v" * (D.CHUNK + 1000)       # every byte once, in order, after the dropped piece
    assert slept == [2.0]
    assert any("progress" in o for o in said)
    assert not any("rt" in json.dumps(o) or "at" == o.get("token") for o in said)
    m = recording.load_meta(str(md))
    p = m["parts"][0]
    assert p["driveID"] and p["driveAccount"] == "mike@example.com" and p["driveKind"] == "my_drive"
    assert p["driveFolderID"] and p["driveError"] == ""
    assert fake.files[p["driveFolderID"]]["name"] == "acme"
    store = D.load_store(data)
    root = store["accounts"]["mike@example.com"]["root"]
    assert root["name"] == "Pacenote" and store["accounts"]["mike@example.com"]["projects"]["acme"]["id"] == p["driveFolderID"]
    # the transcript went to the same folder, with the speaker names and no timing
    dm = D.load_drive_meta(md)
    assert dm["fileID"] and r["transcript_link"] == dm["link"]
    text = fake.files[dm["fileID"]]["text"]
    assert "**10:00:05 Mike:** Hi all" in text and "Them 2" in text and "(2.1s)" not in text
    # a second run sends nothing new: the part has its copy and the transcript did not change
    before = len(fake.log)
    r2 = D.upload(data, md, CLIENT, ACC, http=fake, sleep=slept.append, post=tok_post)
    assert r2["ok"] and r2["link"] == r["link"]
    assert not any(u.startswith(D.UPLOAD) for _, u in fake.log[before:])
    assert D.view(md)["pending"] == 0 and D.view(md)["transcript_link"]


def test_a_moved_root_is_kept_and_a_gone_folder_stops_then_is_made_anew(tmp_path):
    md = call(tmp_path, size=1000)
    data = tmp_path / "data"
    fake = FakeDrive(drop_first=False)
    assert D.upload(data, md, CLIENT, ACC, http=fake, sleep=lambda s: None, post=tok_post)["ok"]
    store = D.load_store(data)
    root = store["accounts"]["mike@example.com"]["root"]["id"]
    proj = store["accounts"]["mike@example.com"]["projects"]["acme"]["id"]
    # the PM moved the root to a shared drive: the id stays, the shared drive is read back
    md2 = call(tmp_path / "b", size=1000, project="beta")
    fake.moved[root] = "shared1"
    assert D.upload(data, md2, CLIENT, ACC, http=fake, sleep=lambda s: None, post=tok_post)["ok"]
    assert D.load_store(data)["accounts"]["mike@example.com"]["root"] == {"id": root, "name": "Pacenote", "driveId": "shared1"}
    # the project folder is deleted in Drive: the next upload stops and says so, nothing is made by itself
    md3 = call(tmp_path / "c", size=1000)
    fake.gone.add(proj)
    r = D.upload(data, md3, CLIENT, ACC, http=fake, sleep=lambda s: None, post=tok_post)
    assert r == {"ok": False, "error": D.FOLDER_GONE, "account": "mike@example.com"}
    assert D.view(md3)["folder_gone"]
    # Create a new folder forgets only the gone one and uploads into a new "acme"
    r = D.recreate(data, md3, CLIENT, ACC, http=fake, sleep=lambda s: None, post=tok_post)
    assert r["ok"]
    s = D.load_store(data)["accounts"]["mike@example.com"]
    assert s["root"]["id"] == root and s["projects"]["acme"]["id"] != proj
    assert not D.view(md3)["folder_gone"]


def test_offline_keeps_ids_and_no_account_says_so(tmp_path):
    md = call(tmp_path, size=1000)
    data = tmp_path / "data"
    D.save_store(data, {"schema": 1, "accounts": {"mike@example.com": {"root": {"id": "r1", "name": "Pacenote", "driveId": ""},
                                                                      "projects": {"acme": {"id": "p1", "name": "acme", "driveId": ""}}}}})

    def offline(method, url, headers, body):
        return 0, {}, b""
    r = D.upload(data, md, CLIENT, ACC, http=offline, sleep=lambda s: None, post=tok_post)
    assert r["error"] == "offline"
    assert D.load_store(data)["accounts"]["mike@example.com"]["projects"]["acme"]["id"] == "p1"
    assert recording.load_meta(str(md))["parts"][0]["driveError"] == ""
    assert D.upload(data, md, CLIENT, [], http=offline, post=tok_post) == {"ok": False, "error": "no_account"}

    def expired(url, form):
        raise G.GoogleError(400, "invalid_grant")
    r = D.upload(data, md, CLIENT, ACC, http=offline, post=expired)
    assert r["error"] == "reconnect"
    # the Mac's store file reads back as it is
    raw = json.loads((data / D.STORE_FILE).read_text("utf-8"))
    assert raw["accounts"]["mike@example.com"]["root"]["id"] == "r1"
