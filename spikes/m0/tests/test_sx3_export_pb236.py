"""PB-122 engine-T12: Export, a zip in the folder layout built from the server (spec 4.5).

Failing-first tests of the row: `test_zip_contents_equal_the_fixture_layout` and
`test_an_expired_recording_is_listed_as_missing_not_silently_absent`.

The fake server of engine-T5 has no `GET /v1/objects`; `ListingServer` below adds it from the contract (section 5,
`ObjectList`) in this file only. Objects are really uploaded through `Transfer`, so the bytes on the fake are sealed.
"""
import json
import urllib.parse
import uuid
import zipfile

import pytest

from fake_objects_server import API, TOKEN, FakeObjectsServer, _problem
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import export as E
from livetips_m0.sx3 import transfer as T

PROJECT = str(uuid.UUID(int=0x1111))
OTHER_PROJECT = str(uuid.UUID(int=0x2222))
CALL = str(uuid.UUID(int=0xCA11))
ME = str(uuid.UUID(int=0xA1))
COLLEAGUE = str(uuid.UUID(int=0xB2))
DEDUP = b"\x07" * 32
FOLDER = "Project Alpha"


def body(text):
    return ("Mike and Emily: " + text + "\n").encode("utf-8") * 3


# the fixture layout: zip entry -> (kind, plaintext). Paths are inside the project folder (spec 2.3).
LAYOUT = {
    "live/2026-12-01-kickoff/transcript.md": ("transcript", body("transcript of the kickoff")),
    "live/2026-12-01-kickoff/notes.md": ("notes", body("notes of the kickoff")),
    "live/2026-12-01-kickoff/.work/archive.tar": ("work_archive", body("work archive")),
    "video/2026-12-01-kickoff.mp4": ("recording", body("recording bytes")),
    "live/commitments.jsonl": ("register", body("register line")),
    "docs/spec.txt": ("project_file", body("a file of the person")),
}


class ListingServer(FakeObjectsServer):
    """The fake of engine-T5 plus `GET /v1/objects` (contract: project_id, current_only, cursor, limit)."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.list_calls = []
        self.owners = {}             # object_id -> owner_id
        self.expires = {}            # object_id -> expires_at
        self.forbidden = set()       # object ids whose download answers 403
        self.fixed_cursor = None     # a broken server that always answers this next_cursor
        self.throttle = 0            # the next N downloads answer 429 with retry_after_s 7
        self.list_throttle = 0       # the next N list calls answer 429 with retry_after_s 3
        self.overrides = {}          # object_id -> fields the list answers instead (a hostile or buggy server)
        self.extra_rows = []         # raw rows added to the first list page

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        parts = urllib.parse.urlsplit(url)
        if method == "GET" and parts.path == "/v1/objects" and url.startswith(API):
            return self._list(parts, {k.lower(): v for k, v in (headers or {}).items()})
        return super().request(method, url, headers, body, sink, timeout)

    def _list(self, parts, headers):
        if self.network_errors:
            self.network_errors -= 1
            raise A.NetworkError("ConnectionResetError")
        if headers.get("authorization") != "Bearer " + TOKEN:
            return _problem(401, "forbidden", "no_session")
        if self.min_version_block:
            return _problem(426, "upgrade", "client_too_old", "Update Pacenote", min_version=self.min_version_block)
        if self.list_throttle:
            self.list_throttle -= 1
            return _problem(429, "retry_later", "rate_limited", retry_after_s=3)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
        self.list_calls.append(q)
        assert q.get("current_only") == "true" and "project_id" in q
        rows = [o for o in self.objects.values() if o["project_id"] == q["project_id"]]
        rows.sort(key=lambda o: o["object_id"])
        start, limit = int(q.get("cursor") or 0), int(q.get("limit") or 200)
        page = rows[start:start + limit]
        items = [dict(self._meta(o), **self.overrides.get(o["object_id"], {})) for o in page]
        if start == 0:
            items += self.extra_rows
        nxt = str(start + limit) if start + limit < len(rows) else None
        if self.fixed_cursor:
            nxt = self.fixed_cursor
        return A.Response(200, {}, json.dumps({"items": items, "next_cursor": nxt}).encode())

    def _meta(self, o):
        oid = o["object_id"]
        return {"object_id": oid, "rev": o["rev"], "state": o["state"], "project_id": o["project_id"],
                "call_id": o.get("call_id"), "owner_id": self.owners.get(oid, ME), "kind": o["kind"],
                "rel_path": o.get("rel_path"), "bytes": o["bytes"], "current": True,
                "expires_at": self.expires.get(oid), "verified_at": o["verified_at"], "backup_verified_at": None,
                "local_delete_ok": False}

    def _download(self, oid, p):
        if oid in self.forbidden:
            return _problem(403, "forbidden", "forbidden")
        if self.throttle:
            self.throttle -= 1
            return _problem(429, "retry_later", "rate_limited", retry_after_s=7)
        return super()._download(oid, p)


class Rig:
    def __init__(self, tmp_path):
        self.server = ListingServer()
        self.api = A.SX3Api(API, self.server, lambda: TOKEN, user_agent="Pacenote/9.9.9")
        self.root = tmp_path / "src"
        self.root.mkdir()
        self.out = tmp_path / "out"
        self.out.mkdir()
        self.zip = self.out / "pacenote-export.zip"
        self.ids = {}                # zip-relative path -> object id
        self.sleeps = []

    def upload(self, rel_path, kind, data, *, project=PROJECT, call_id=None, owner=None, name=None):
        src = self.root / (name or uuid.uuid4().hex)
        src.write_bytes(data)
        manifest = _Manifest()
        tr = T.Transfer(self.api, manifest, sleep=self.sleeps.append)
        out = tr.upload(T.UploadSpec(manifest_key=src.name, source=src, project_id=project, kind=kind,
                                     rel_path=rel_path, call_id=call_id, dedup_key=DEDUP, chunk_log2=6))
        assert out.state == "confirmed", out
        if owner:
            self.server.owners[out.object_id] = owner
        self.ids[rel_path or out.object_id] = out.object_id
        return out.object_id

    def seed_layout(self):
        for rel, (kind, data) in LAYOUT.items():
            self.upload(rel, kind, data, call_id=CALL if rel.startswith("live/2026") or rel.startswith("video") else None)

    def run(self, **kw):
        kw.setdefault("owner_id", ME)
        kw.setdefault("retry", T.RetryPolicy(attempts=2, base_delay=0.0, max_delay=0.0))
        kw.setdefault("sleep", self.sleeps.append)
        return E.export_zip(self.api, [E.ExportProject(PROJECT, FOLDER)], self.zip, **kw)

    def entries(self):
        with zipfile.ZipFile(self.zip) as zf:
            return {i.filename: zf.read(i) for i in zf.infolist()}


class _Manifest:
    def __init__(self):
        self.e = {}

    def get(self, key):
        return self.e.get(key)

    def update(self, key, **fields):
        self.e.setdefault(key, {}).update(fields)


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# ---------------------------------------------------------------- failing-first tests of the row

def test_zip_contents_equal_the_fixture_layout(rig):
    rig.seed_layout()
    res = rig.run()
    assert res.state == "complete" and res.missing == [] and res.path == rig.zip
    expected = {"{}/{}".format(FOLDER, rel): data for rel, (_k, data) in LAYOUT.items()}
    assert rig.entries() == expected                       # same names, same bytes, no extra file
    assert sorted(res.written) == sorted(expected)


def test_an_expired_recording_is_listed_as_missing_not_silently_absent(rig):
    rig.seed_layout()
    rec = rig.ids["video/2026-12-01-kickoff.mp4"]
    rig.server.gone_downloads[rec] = "expired"
    rig.server.expires[rec] = "2026-12-01T00:00:00Z"
    res = rig.run()
    name = FOLDER + "/video/2026-12-01-kickoff.mp4"
    assert res.state == "incomplete"
    assert [(m.name, m.reason, m.object_id, m.kind) for m in res.missing] == [(name, "expired", rec, "recording")]
    entries = rig.entries()
    assert name not in entries
    report = entries[E.REPORT_NAME].decode("utf-8")
    assert "expired" in report and name in report and rec in report
    others = {k: v for k, v in entries.items() if k != E.REPORT_NAME}
    assert sorted(others) == sorted("{}/{}".format(FOLDER, r) for r in LAYOUT if not r.startswith("video"))


# ---------------------------------------------------------------- the rest of the rules

def test_pages_are_followed_to_the_end(rig):
    rig.seed_layout()
    res = rig.run(page_limit=2)
    assert res.state == "complete" and len(res.written) == len(LAYOUT)
    assert len(rig.server.list_calls) == 3                 # 6 items, 2 per page, the last page has no cursor


def test_a_repeated_cursor_fails_and_writes_no_zip(rig):
    rig.seed_layout()
    rig.server.fixed_cursor = "0"
    res = rig.run(page_limit=2)
    assert (res.state, res.reason) == ("failed", "bad_page")
    assert list(rig.out.iterdir()) == []


@pytest.mark.parametrize("how, reason", [("forbidden", "forbidden"), ("deleted", "deleted"), ("not_ready", "not_ready")])
def test_a_failure_that_is_not_expiry_is_listed_as_missing_too(rig, how, reason):
    rig.seed_layout()
    oid = rig.ids["docs/spec.txt"]
    if how == "forbidden":
        rig.server.forbidden.add(oid)
    else:
        rig.server.objects[oid]["state"] = "deleted" if how == "deleted" else "pending_verification"
    res = rig.run()
    assert res.state == "incomplete"
    assert [(m.reason, m.object_id) for m in res.missing] == [(reason, oid)]
    assert FOLDER + "/docs/spec.txt" not in rig.entries()
    assert len(res.written) == len(LAYOUT) - 1


def test_a_damaged_object_is_missing_and_the_rest_is_exported(rig):
    rig.seed_layout()
    oid = rig.ids["live/commitments.jsonl"]
    data = bytearray(rig.server.bucket[oid])
    data[-1] ^= 1
    rig.server.bucket[oid] = bytes(data)
    res = rig.run()
    assert res.state == "incomplete" and [m.reason for m in res.missing] == ["cannot_open"]
    assert len(res.written) == len(LAYOUT) - 1


@pytest.mark.parametrize("knob, reason", [("network", "offline"), ("old", "upgrade_required")])
def test_a_session_problem_stops_the_export_with_no_zip(rig, knob, reason):
    rig.seed_layout()
    if knob == "network":
        rig.server.network_errors = 50
    else:
        rig.server.min_version_block = "9.9.9"
    res = rig.run()
    assert (res.state, res.reason) == ("failed", reason)
    assert list(rig.out.iterdir()) == []


def test_a_session_problem_in_the_middle_leaves_no_zip_and_no_plaintext(rig, tmp_path):
    rig.seed_layout()
    real = rig.server.request
    seen = {"n": 0}

    def flaky(method, url, *a, **kw):
        if method == "POST" and url.endswith("/download"):
            seen["n"] += 1
            if seen["n"] in (3, 4):                 # both tries of the third object
                raise A.NetworkError("ConnectionResetError")
        return real(method, url, *a, **kw)

    rig.server.request = flaky
    res = rig.run()
    assert (res.state, res.reason) == ("failed", "offline")
    assert list(rig.out.iterdir()) == []


def test_only_the_persons_objects_go_in_a_colleagues_never_do(rig):
    rig.seed_layout()
    rig.upload("docs/colleague.txt", "project_file", body("not mine"), owner=COLLEAGUE)
    res = rig.run()
    assert res.state == "complete" and FOLDER + "/docs/colleague.txt" not in rig.entries()
    assert len(res.written) == len(LAYOUT) and res.missing == []


def test_an_owner_is_required_and_an_unknown_owner_is_missing_not_exported(rig):
    rig.seed_layout()
    with pytest.raises(TypeError):
        E.export_zip(rig.api, [E.ExportProject(PROJECT, FOLDER)], rig.zip)
    assert E.export_zip(rig.api, [E.ExportProject(PROJECT, FOLDER)], rig.zip, owner_id="").reason == "owner_required"
    oid = rig.ids["docs/spec.txt"]
    rig.server.owners[oid] = None                           # the list does not say whose it is
    res = rig.run()
    assert res.state == "incomplete" and [(m.reason, m.object_id) for m in res.missing] == [("owner_unknown", oid)]
    assert FOLDER + "/docs/spec.txt" not in rig.entries()


def test_server_index_text_is_not_exported(rig):
    rig.seed_layout()
    rig.upload("live/2026-12-01-kickoff/transcript.txt", "text_extract", body("index text"))
    res = rig.run()
    assert res.state == "complete" and len(res.written) == len(LAYOUT) and res.missing == []


def test_a_throttle_is_waited_out_once_then_the_export_goes_on(rig):
    rig.seed_layout()
    before = len(rig.sleeps)
    rig.server.throttle = 1
    res = rig.run()
    assert res.state == "complete" and len(res.written) == len(LAYOUT)
    assert rig.sleeps[before:] == [7.0]                     # the server's retry_after_s, through the injected sleep


def test_a_throttle_that_stays_stops_the_export_with_no_zip(rig):
    rig.seed_layout()
    rig.server.throttle = 99
    res = rig.run()
    assert (res.state, res.reason) == ("failed", "rate_limited")
    assert list(rig.out.iterdir()) == []


def test_a_destination_that_cannot_be_written_is_a_failed_result_not_an_exception(rig, tmp_path):
    rig.seed_layout()
    blocker = tmp_path / "a-file"
    blocker.write_bytes(b"x")
    res = E.export_zip(rig.api, [E.ExportProject(PROJECT, FOLDER)], blocker / "export.zip", owner_id=ME,
                       sleep=rig.sleeps.append)
    assert (res.state, res.reason) == ("failed", "cannot_write")


def test_an_object_without_a_path_is_kept_under_unplaced(rig):
    oid = rig.upload(None, "transcript", body("no path"), call_id=CALL)
    res = rig.run()
    name = "{}/{}/{}/transcript-{}".format(FOLDER, E.UNPLACED, CALL, oid[:8])
    assert res.state == "complete" and res.unplaced == [name]
    assert rig.entries() == {name: body("no path")}


@pytest.mark.parametrize("bad", ["../escape.txt", "/etc/passwd", "C:/Windows/x.txt", "a/../../b.txt"])
def test_an_unsafe_server_path_never_leaves_the_folder(rig, bad):
    oid = rig.upload(bad, "project_file", body("x"))
    res = rig.run()
    names = list(rig.entries())
    assert res.state == "complete" and len(names) == 1 and res.unplaced == names
    assert names[0].startswith("{}/{}/".format(FOLDER, E.UNPLACED)) and ".." not in names[0].split("/")
    assert oid[:8] in names[0]


HOSTILE = ["../../../x", "a/../../../b", "..", "/abs", "a\\..\\b", "C:\\x", "x\ny", "k\t-", 5, ["a"]]


def _clean(name):
    parts = name.split("/")
    return (name.startswith("{}/{}/".format(FOLDER, E.UNPLACED)) and ".." not in parts and "\\" not in name
            and ":" not in name and not any(ord(c) < 32 or c in "{}" for c in name))


@pytest.mark.parametrize("field", ["call_id", "kind"])
@pytest.mark.parametrize("value", HOSTILE + ["urn:uuid:" + CALL, "{" + CALL + "}"])
def test_a_server_call_id_or_kind_never_leaves_the_unplaced_folder(rig, field, value):
    oid = rig.upload(None, "transcript", body("no path"), call_id=CALL)
    rig.server.overrides[oid] = {field: value}
    res = rig.run()
    names = list(rig.entries())
    assert res.state == "complete" and names == res.unplaced and len(names) == 1, (names, res)
    assert _clean(names[0]), names[0]
    assert rig.entries()[names[0]] == body("no path")
    if field == "call_id" and isinstance(value, str) and CALL in value:   # another spelling of a valid uuid
        assert names[0].split("/")[2] == CALL


@pytest.mark.parametrize("value", HOSTILE[:4] + ["../../.."])
def test_a_bad_object_id_is_a_bad_item_with_a_clean_name(rig, value):
    rig.upload("docs/a.txt", "project_file", body("a"))
    rig.server.extra_rows = [{"object_id": value, "kind": "notes", "owner_id": ME, "state": "confirmed",
                              "rel_path": None, "call_id": None}]
    res = rig.run()
    assert res.state == "incomplete" and [m.reason for m in res.missing] == ["bad_item"]
    assert _clean(res.missing[0].name), res.missing[0].name


@pytest.mark.parametrize("value", [{"a": 1}, ["x"]])
def test_an_unhashable_object_id_is_a_bad_item_not_an_exception(rig, value):
    rig.upload("docs/a.txt", "project_file", body("a"))
    rig.server.extra_rows = [{"object_id": value, "kind": "notes", "owner_id": ME, "state": "confirmed"}]
    res = rig.run()
    assert res.state == "incomplete" and [m.reason for m in res.missing] == ["bad_item"]


def test_a_cursor_that_is_not_text_fails_and_writes_no_zip(rig):
    rig.seed_layout()
    rig.server.fixed_cursor = ["x"]
    res = rig.run()
    assert (res.state, res.reason) == ("failed", "bad_page")
    assert list(rig.out.iterdir()) == []


def test_the_missing_list_has_one_line_per_item_whatever_the_server_sent(rig):
    oid = rig.upload("docs/spec.txt", "project_file", body("x"))
    rig.server.forbidden.add(oid)
    rig.server.overrides[oid] = {"rel_path": "docs/a\tb forged\tline.txt", "kind": "notes\nforged",
                                 "expires_at": "2026\x85forged\tline x"}
    res = rig.run()
    assert res.state == "incomplete" and len(res.missing) == 1
    report = rig.entries()[E.REPORT_NAME].decode("utf-8")
    lines = report.splitlines()
    assert len(lines) == 2 and lines[1].count("\t") == 4, report
    assert _clean(res.missing[0].name)                      # a control character in a path sends it to _unplaced


def test_a_project_folder_named_like_the_report_does_not_collide_with_it(rig):
    rig.upload("missing.txt", "project_file", body("mine"))
    gone = rig.upload("docs/b.txt", "project_file", body("b"))
    rig.server.forbidden.add(gone)
    res = E.export_zip(rig.api, [E.ExportProject(PROJECT, E.REPORT_NAME.split("/")[0])], rig.zip, owner_id=ME,
                       sleep=rig.sleeps.append)
    with zipfile.ZipFile(rig.zip) as zf:
        names = [i.filename for i in zf.infolist()]
    assert res.state == "incomplete" and len(names) == len(set(names)) == 2
    assert rig.entries()[E.REPORT_NAME].startswith(b"These items")


def test_a_throttle_on_the_list_is_waited_out_once(rig):
    rig.seed_layout()
    before = len(rig.sleeps)
    rig.server.list_throttle = 1
    res = rig.run()
    assert res.state == "complete" and len(res.written) == len(LAYOUT)
    assert rig.sleeps[before:] == [3.0]
    rig.zip.unlink()
    rig.server.list_throttle = 2                            # a second throttle in a row stops it
    again = rig.run()
    assert (again.state, again.reason) == ("failed", "rate_limited") and not rig.zip.exists()


def test_two_names_that_differ_only_in_case_do_not_overwrite_each_other(rig):
    rig.upload("docs/Notes.md", "notes", body("first"))
    rig.upload("docs/notes.md", "notes", body("second"))
    res = rig.run()
    entries = rig.entries()
    assert res.state == "complete" and len(entries) == 2 and len(res.renamed) == 1
    assert sorted(entries.values()) == sorted([body("first"), body("second")])


def test_two_projects_get_their_own_folders_and_an_empty_one_makes_no_zip(rig):
    rig.upload("a.txt", "project_file", body("one"))
    rig.upload("a.txt", "project_file", body("two"), project=OTHER_PROJECT)
    res = E.export_zip(rig.api, [E.ExportProject(PROJECT, "One"), E.ExportProject(OTHER_PROJECT, "Two")], rig.zip,
                       owner_id=ME, sleep=rig.sleeps.append)
    assert res.state == "complete" and sorted(rig.entries()) == ["One/a.txt", "Two/a.txt"]
    rig.zip.unlink()
    same = E.export_zip(rig.api, [E.ExportProject(PROJECT, "One"), E.ExportProject(OTHER_PROJECT, "one")], rig.zip,
                        owner_id=ME, sleep=rig.sleeps.append)       # one folder name twice: kept apart
    assert same.state == "complete" and sorted(rig.entries()) == ["One/a.txt", "one (2)/a.txt"]
    rig.zip.unlink()
    empty = E.export_zip(rig.api, [E.ExportProject(str(uuid.UUID(int=0x3333)), "None")], rig.zip, owner_id=ME)
    assert (empty.state, empty.path) == ("empty", None) and not rig.zip.exists()


def test_an_existing_destination_is_never_replaced(rig):
    rig.seed_layout()
    rig.zip.write_bytes(b"keep me")
    res = rig.run()
    assert (res.state, res.reason) == ("failed", "destination_exists") and rig.zip.read_bytes() == b"keep me"


def test_only_the_zip_is_left_and_plaintext_never_stays_on_disk(rig):
    rig.seed_layout()
    rig.run()
    assert [p.name for p in rig.out.iterdir()] == [rig.zip.name]


def test_the_same_objects_give_the_same_zip(rig):
    rig.seed_layout()
    rig.run()
    first = rig.zip.read_bytes()
    rig.zip.unlink()
    rig.run()
    assert rig.zip.read_bytes() == first


def test_the_result_carries_no_token_key_or_url(rig):
    rig.seed_layout()
    rig.server.gone_downloads[rig.ids["docs/spec.txt"]] = "expired"
    res = rig.run()
    text = repr(res) + str(res)
    assert TOKEN not in text and "object_key" not in text and "sig=" not in text and "https://" not in text
