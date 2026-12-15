"""PB-241 (SX3 release matrix, spec 8.5): the staging variants of the rows whose requests go through `SX3Api`.

Every variant is the real client (`SX3Api` over `UrllibTransport`, the real `Transfer`) against a server at an address.
Faults are injected on the client side, since a real server has no fault knobs:
- M02: the request or its answer is lost at every step (a kill), then a fresh `Transfer` resumes.
- M03: one storage PUT is damaged on the way, so the server's own checksum answers the mismatch.
- M05: an old recording is uploaded; its init request carries no date.
- M12: an account that is over its quota (a separate staging token) gets a 402 and the file stays pending.

Two ways to run each variant:
- `test_staging_*`: against staging. Skipped unless PN_STAGING_URL, PN_STAGING_TOKEN and PN_STAGING_PROJECT_ID are set
  (and PN_STAGING_QUOTA_TOKEN for M12). Values come from the environment only and are never printed: the config has
  a blind repr and no value appears in an assert expression or a test id.
- `test_loopback_*`: the same bodies against the contract fake served over real HTTP on loopback, so the variants are
  proved to work without staging. The loopback server is test-only.

Synthetic data only: random bytes and the names Mike and Emily. Each run uses a fresh path, so runs never collide.
"""
import http.server
import io
import json
import os
import socket
import threading
import time
import uuid
from datetime import datetime, timezone

import pytest

from fake_objects_server import API, STORAGE, TOKEN, FakeObjectsServer
from test_sx3_multipart_pb235 import Kill, KillingJournal, KillingTransport, Switch
from test_sx3_release_matrix_pb241 import INIT_KEYS
from test_sx3_transfer_pb235 import DEDUP, PROJECT, MemoryManifest
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import transfer as T

ENV_URL, ENV_TOKEN, ENV_PROJECT, ENV_QUOTA_TOKEN = (
    "PN_STAGING_URL", "PN_STAGING_TOKEN", "PN_STAGING_PROJECT_ID", "PN_STAGING_QUOTA_TOKEN")
QUOTA_TOKEN = "TEST-ONLY-quota-token"           # loopback only: the fake answers 402 to this token


class Cfg:
    """Where the variant runs. Never shows its values (repr, str, pytest output)."""

    def __init__(self, url, token, project_id, quota_token=None, insecure_storage=False):
        self._url, self._token, self.project_id = url, token, project_id
        self._quota_token, self._insecure = quota_token, insecure_storage

    def __repr__(self):
        return "Cfg(<hidden>)"

    __str__ = __repr__

    def has_quota_account(self):
        return bool(self._quota_token)

    def api(self, transport=None, quota=False):
        tok = self._quota_token if quota else self._token
        return A.SX3Api(self._url, transport or A.UrllibTransport(), lambda: tok, user_agent="Pacenote/PB-241",
                        allow_insecure_storage=self._insecure)


def _retry():
    return T.RetryPolicy(attempts=3, base_delay=1.0, max_delay=4.0, poll_attempts=30, poll_delay=2.0)


def _data():
    return b"Mike asked Emily for the plan. " + os.urandom(600)


def _rel():
    return "pb241-staging/{}/notes.md".format(uuid.uuid4().hex)


def _spec(cfg, src, rel, kind="notes"):
    return T.UploadSpec(manifest_key=rel, source=src, project_id=cfg.project_id, kind=kind, rel_path=rel,
                        dedup_key=DEDUP, chunk_log2=6)


def _source(tmp_path, name, data):
    d = tmp_path / "workspace"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_bytes(data)
    return p


def _downloaded(cfg, tmp_path, oid, rel):
    """The plaintext the server gives back for `oid`, through the real download path."""
    root = tmp_path / "back"
    root.mkdir(parents=True, exist_ok=True)
    tr = T.Transfer(cfg.api(), MemoryManifest(), retry=_retry())
    out = tr.download(oid, root, rel, dedup_key=DEDUP)
    assert out.state == "downloaded", out.reason
    return out.path.read_bytes()


# ---------------------------------------------------------------- the variant bodies

def m02_kill_at_every_request_then_resume(cfg, tmp_path):
    """M02 (8.2, 8.3): a kill before every request and after every answer, then a resume that confirms."""
    data = _data()
    ref_switch = Switch()
    src = _source(tmp_path / "ref", "notes.md", data)
    rel = _rel()
    ref = T.Transfer(cfg.api(KillingTransport(A.UrllibTransport(), ref_switch)), MemoryManifest(), retry=_retry(),
                     tmp_dir=src.parent / "tmp", journal=KillingJournal(_mk(src.parent / "tmp"), ref_switch))
    assert ref.upload(_spec(cfg, src, rel)).state == "confirmed"
    total = ref_switch.points
    assert total >= 6                                   # init, PUT, confirm: before and after each at least
    for k in range(1, total + 1):
        base = tmp_path / "k{}".format(k)
        src = _source(base, "notes.md", data)
        rel = _rel()
        sw = Switch()
        sw.at = k
        man = MemoryManifest()
        tmp = _mk(base / "tmp")

        def transfer():
            return T.Transfer(cfg.api(KillingTransport(A.UrllibTransport(), sw)), man, retry=_retry(), tmp_dir=tmp,
                              journal=KillingJournal(tmp, sw))
        with pytest.raises(Kill):
            transfer().upload(_spec(cfg, src, rel))
        assert (man.get(rel) or {}).get("state") != "confirmed", k
        sw.at = None
        out = transfer().upload(_spec(cfg, src, rel))   # a new Transfer, as after a restart
        assert out.state == "confirmed", (k, out.reason)
        assert cfg.api().get_object(out.object_id).get("state") == "confirmed", k
        assert _downloaded(cfg, base, out.object_id, "notes.md") == data, k
        assert src.read_bytes() == data


def _mk(path):
    path.mkdir(parents=True, exist_ok=True)
    return path


class CorruptOnePut(A.Transport):
    """Flips one byte of the first storage PUT (a request without the session header): the server's checksum of the
    bytes it really holds then differs from what confirm claims."""

    def __init__(self, inner):
        self.inner, self.left = inner, 1

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        headers = dict(headers or {})
        if self.left and method == "PUT" and not any(k.lower() == "authorization" for k in headers):
            self.left -= 1
            data = body if isinstance(body, (bytes, bytearray)) else body.read()
            body = bytes(data[:-1]) + bytes([data[-1] ^ 1])
        return self.inner.request(method, url, headers, body, sink, timeout)


def m03_injected_checksum_mismatch(cfg, tmp_path):
    """M03 (3.1, 8.3): the server refuses the damaged object, the file stays pending, the retry is a new revision."""
    data = _data()
    src = _source(tmp_path, "notes.md", data)
    rel = _rel()
    man = MemoryManifest()
    tr = T.Transfer(cfg.api(CorruptOnePut(A.UrllibTransport())), man, retry=_retry(), tmp_dir=_mk(tmp_path / "tmp"))
    out = tr.upload(_spec(cfg, src, rel))
    assert out.state == "confirmed" and out.attempts == 2, (out.state, out.reason, out.attempts)
    fields = [f for _, f in man.history]
    first_fail = next(i for i, f in enumerate(fields) if f.get("confirm_failures") == 1)
    assert all(f.get("state") != "confirmed" for f in fields[:first_fail + 1])   # pending until the good revision
    assert src.read_bytes() == data                                              # the local file is kept
    assert _downloaded(cfg, tmp_path, out.object_id, "notes.md") == data


class RecordInit(A.Transport):
    def __init__(self, inner):
        self.inner, self.inits = inner, []

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        if method == "POST" and url.endswith("/v1/objects/init") and isinstance(body, (bytes, bytearray)):
            self.inits.append(json.loads(body.decode("utf-8")))
        return self.inner.request(method, url, headers, body, sink, timeout)


def m05_old_recording_is_sent_like_any_other(cfg, tmp_path):
    """M05 (spec 6 item 7): the client sends no date; if the server shows a retention start, it is the upload day."""
    data = _data()
    src = _source(tmp_path, "2026-05-01-0900-weekly-sync.recording.mp4", data)
    old = time.time() - 200 * 86400
    os.utime(src, (old, old))
    rec = RecordInit(A.UrllibTransport())
    tr = T.Transfer(cfg.api(rec), MemoryManifest(), retry=_retry(), tmp_dir=_mk(tmp_path / "tmp"))
    out = tr.upload(_spec(cfg, src, _rel().replace("notes.md", src.name), kind="recording"))
    assert out.state == "confirmed", out.reason
    assert rec.inits and all(set(r) <= INIT_KEYS for r in rec.inits), [sorted(set(r) - INIT_KEYS) for r in rec.inits]
    assert rec.inits[0]["kind"] == "recording"
    meta = cfg.api().get_object(out.object_id)
    started = meta.get("retention_started_at")
    if started:                                         # the server half is PB-241-SRV; check it when it is shown
        at = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        assert abs((datetime.now(timezone.utc) - at).total_seconds()) < 2 * 86400
    assert src.stat().st_mtime < time.time() - 150 * 86400


def m12_quota_block_keeps_the_file_pending(cfg, tmp_path):
    """M12 (4.3): an account over its quota gets a 402 at init; the file stays pending and on disk."""
    data = _data()
    src = _source(tmp_path, "notes.md", data)
    rel = _rel()
    man, events, sleeps = MemoryManifest(), [], []
    tr = T.Transfer(cfg.api(quota=True), man, retry=_retry(), emit=events.append, sleep=sleeps.append,
                    tmp_dir=_mk(tmp_path / "tmp"))
    out = tr.upload(_spec(cfg, src, rel))
    assert (out.state, out.reason) == ("pending", "quota")
    assert isinstance(out.problem, A.QuotaExceeded)
    assert man.get(rel)["state"] == "pending" and src.read_bytes() == data and sleeps == []
    assert [e["reason"] for e in events if e["event"] == "sx3.upload.pending"] == ["quota"]


VARIANTS = {"m02": m02_kill_at_every_request_then_resume, "m03": m03_injected_checksum_mismatch,
            "m05": m05_old_recording_is_sent_like_any_other, "m12": m12_quota_block_keeps_the_file_pending}


# ---------------------------------------------------------------- staging (environment only)

@pytest.fixture
def staging():
    absent = [n for n in (ENV_URL, ENV_TOKEN, ENV_PROJECT) if not os.environ.get(n)]
    if absent:
        pytest.skip("staging environment not set: " + ", ".join(absent))
    return Cfg(os.environ[ENV_URL], os.environ[ENV_TOKEN], os.environ[ENV_PROJECT],
               quota_token=os.environ.get(ENV_QUOTA_TOKEN) or None)


def test_staging_m02_kill_at_every_request_then_resume(staging, tmp_path):
    m02_kill_at_every_request_then_resume(staging, tmp_path)


def test_staging_m03_injected_checksum_mismatch(staging, tmp_path):
    m03_injected_checksum_mismatch(staging, tmp_path)


def test_staging_m05_old_recording_is_sent_like_any_other(staging, tmp_path):
    m05_old_recording_is_sent_like_any_other(staging, tmp_path)


def test_staging_m12_quota_block_keeps_the_file_pending(staging, tmp_path):
    if not staging.has_quota_account():
        pytest.skip("staging environment not set: " + ENV_QUOTA_TOKEN)
    m12_quota_block_keeps_the_file_pending(staging, tmp_path)


# ---------------------------------------------------------------- loopback: the contract fake over real HTTP

class _Shim(http.server.BaseHTTPRequestHandler):
    fake = None
    base = ""

    def log_message(self, *a):
        pass

    def _serve(self):
        headers = {k: v for k, v in self.headers.items()}
        n = int(headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None
        if self.path.startswith("/o/"):
            url = STORAGE + self.path[len("/o/"):]
        else:
            url = API + self.path
        quota = headers.get("Authorization") == "Bearer " + QUOTA_TOKEN
        if quota:
            headers["Authorization"] = "Bearer " + TOKEN
            self.fake.quota_blocked = True
        sink = io.BytesIO()
        try:
            resp = self.fake.request(self.command, url, headers, body, sink)
        finally:
            self.fake.quota_blocked = False
        data = (resp.body or sink.getvalue()).replace(STORAGE.encode(), (self.base + "/o/").encode())
        self.send_response(resp.status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_PUT = do_POST = _serve


@pytest.fixture
def loopback():
    host = socket.inet_ntoa(b"\x7f\x00\x00\x01")                   # loopback, test only
    handler = type("Shim", (_Shim,), {"fake": FakeObjectsServer()})
    srv = http.server.ThreadingHTTPServer((host, 0), handler)
    handler.base = "http://{}:{}".format(host, srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield Cfg(handler.base, TOKEN, PROJECT, quota_token=QUOTA_TOKEN, insecure_storage=True), handler.fake
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_loopback_every_staging_variant_passes_over_real_http(name, loopback, tmp_path):
    cfg, fake = loopback
    if name == "m02":                       # the resumable upload of 8.2 (multipart), like the fake-server rows of M02
        fake.multipart, fake.part_size = True, 300
    VARIANTS[name](cfg, tmp_path)
    assert fake.calls                                             # the requests really went over the socket


@pytest.mark.xfail(strict=True, reason="PB-241 product gap: a single-PUT upload keeps no journal "
                   "(spikes/m0/livetips_m0/sx3/transfer.py:330-353) and stores the object id only after a 202 confirm "
                   "(transfer.py:492-494), so when a 200 confirm answer is lost the manifest holds nothing to resume "
                   "from (check_verification answers nothing_awaited, transfer.py:535-537); the next upload mints a new "
                   "id and init answers 409 replaces_stale, which no caller in livetips_m0 resolves. The file stays "
                   "pending and never converges by itself. Remove this marker when the resume handles it.")
def test_loopback_single_put_kill_after_the_confirm_answer_still_converges(loopback, tmp_path):
    cfg, fake = loopback
    assert fake.multipart is False
    m02_kill_at_every_request_then_resume(cfg, tmp_path)


def test_loopback_the_mismatch_variant_really_reached_the_server_as_a_mismatch(loopback, tmp_path):
    """The proof M03 is about the damaged PUT: the server itself counted one checksum mismatch."""
    cfg, fake = loopback
    m03_injected_checksum_mismatch(cfg, tmp_path)
    assert sorted(fake.path_failures.values()) == [1]
    assert sum(1 for o in fake.objects.values() if o["state"] == "confirmed") == 1


def test_loopback_the_quota_variant_fails_on_an_account_with_room(loopback, tmp_path):
    """The proof M12 tests the quota answer, not something that is always pending."""
    cfg, _ = loopback
    open_account = Cfg(cfg._url, TOKEN, PROJECT, quota_token=TOKEN, insecure_storage=True)
    with pytest.raises(AssertionError):
        m12_quota_block_keeps_the_file_pending(open_account, tmp_path)


def test_the_staging_config_never_shows_its_values():
    c = Cfg("https://staging-host.example.test", "tok-never-print", PROJECT, quota_token="q-never-print")
    text = repr(c) + str(c) + repr(c.api()) + repr([c])
    assert "staging-host" not in text and "never-print" not in text
