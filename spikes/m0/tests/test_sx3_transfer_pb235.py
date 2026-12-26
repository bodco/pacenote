"""PB-122 engine-T5: single-PUT transfer of SX3 objects against a fake server built from the contract.

The first three tests are the failing-first tests of the row: a checksum mismatch keeps the file pending and retries as
a new revision; the third mismatch flags the file, keeps it on disk and tells the host; a 402 keeps it pending.
"""
import base64
import http.server
import json
import os
import socket
import threading
import uuid

import pytest

from conftest import FIX
from fake_objects_server import API, STORAGE, TOKEN, FakeObjectsServer
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import crypto
from livetips_m0.sx3 import transfer as T

PROJECT = str(uuid.UUID(int=0x1111))
DEDUP = b"\x07" * 32
PLAIN = b"Mike and Emily agreed to meet on Tuesday.\n" * 5
VECTORS = json.loads((FIX / "sx3" / "vectors.json").read_text(encoding="ascii"))


class MemoryManifest:
    """A stand-in for the workspace manifest of engine-T7: records every update so a test can see the order."""

    def __init__(self):
        self.entries = {}
        self.history = []

    def get(self, key):
        e = self.entries.get(key)
        return dict(e) if e is not None else None

    def update(self, key, **fields):
        self.entries.setdefault(key, {}).update(fields)
        self.history.append((key, dict(fields)))


class Rig:
    def __init__(self, tmp_path, **server_kw):
        self.server = FakeObjectsServer(**server_kw)
        self.api = A.SX3Api(API, self.server, lambda: TOKEN, user_agent="Pacenote/9.9.9")
        self.manifest = MemoryManifest()
        self.events = []
        self.sleeps = []
        self.root = tmp_path / "workspace"
        self.root.mkdir()
        self.tr = T.Transfer(self.api, self.manifest, emit=self.events.append, sleep=self.sleeps.append,
                             retry=T.RetryPolicy(attempts=3, base_delay=1.0, max_delay=4.0, poll_attempts=3,
                                                 poll_delay=0.5))

    def source(self, name="notes.md", data=PLAIN):
        p = self.root / name
        p.write_bytes(data)
        return p

    def spec(self, source, **kw):
        return T.UploadSpec(manifest_key=source.name, source=source, project_id=PROJECT, kind="notes",
                            rel_path=source.name, dedup_key=DEDUP, chunk_log2=6, **kw)

    def secrets_leaked(self, *things):
        text = " ".join(repr(t) + str(t) for t in things)
        return TOKEN in text or "object_key" in text


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# ---------------------------------------------------------------- failing-first tests of the row

def test_confirm_mismatch_keeps_pending_then_retries_as_a_new_revision(rig):
    src = rig.source()
    rig.server.corrupt_puts = 1                      # the first PUT lands damaged, so confirm answers 409
    out = rig.tr.upload(rig.spec(src))
    assert out.state == "confirmed" and out.attempts == 2
    first, second = list(rig.server.sessions)
    assert first != second and rig.server.objects[first]["state"] != "confirmed"
    assert out.object_id == second and out.rev == 2
    assert rig.server.sessions[second]["object_key"] != rig.server.sessions[first]["object_key"]
    assert rig.server.sessions[second].get("replaces") is None       # the failed id is never a current revision
    assert src.read_bytes() == PLAIN                                  # the local file is kept
    # between the failure and the retry the manifest said pending, with the count already stored
    keys = [f for _, f in rig.manifest.history]
    assert {"confirm_failures": 1} in [{k: v for k, v in f.items() if k == "confirm_failures"} for f in keys]
    idx = next(i for i, f in enumerate(keys) if f.get("confirm_failures") == 1)
    assert all(f.get("state") != "confirmed" for f in keys[:idx + 1])
    assert rig.manifest.get("notes.md")["state"] == "confirmed" and rig.manifest.get("notes.md")["confirm_failures"] == 0


def test_third_mismatch_flags_the_file_keeps_it_and_tells_the_host(rig):
    src = rig.source()
    rig.server.corrupt_puts = 9
    out = rig.tr.upload(rig.spec(src))
    assert (out.state, out.reason, out.attempts) == ("flagged", "flagged", 3)
    entry = rig.manifest.get("notes.md")
    assert entry["state"] == "pending" and entry["flagged"] is True and entry["confirm_failures"] == 3
    assert src.read_bytes() == PLAIN
    assert [e["event"] for e in rig.events if e["event"] == "sx3.upload.flagged"] == ["sx3.upload.flagged"]
    assert len(rig.server.sessions) == 3                              # no fourth try
    n = len(rig.server.calls)
    again = rig.tr.upload(rig.spec(src))                              # a flagged file is never retried by itself
    assert again.state == "flagged" and len(rig.server.calls) == n


def test_failures_survive_a_restart(rig):
    src = rig.source()
    rig.manifest.update("notes.md", state="pending", confirm_failures=2)
    rig.server.corrupt_puts = 1
    out = rig.tr.upload(rig.spec(src))                                # the third mismatch overall, after a restart
    assert out.state == "flagged" and rig.manifest.get("notes.md")["flagged"] is True


def test_quota_402_keeps_the_file_pending(rig):
    src = rig.source()
    rig.server.quota_blocked = True
    out = rig.tr.upload(rig.spec(src))
    assert (out.state, out.reason) == ("pending", "quota")
    assert out.problem.quota == "storage_mb" and out.problem.limit == 500
    assert src.exists() and rig.manifest.get("notes.md")["state"] == "pending"
    assert not any(c[1] == "bucket" for c in rig.server.calls) and rig.sleeps == []
    assert [e["reason"] for e in rig.events if e["event"] == "sx3.upload.pending"] == ["quota"]


# ---------------------------------------------------------------- upload paths

def test_happy_path_object_opens_with_the_minted_key(rig):
    src = rig.source()
    out = rig.tr.upload(rig.spec(src))
    assert out.state == "confirmed" and out.local_delete_ok is False and out.attempts == 1
    sent = rig.server.sessions[out.object_id]
    key = base64.b64decode(sent["object_key"])
    plain = b"".join(crypto.open_stream(__import__("io").BytesIO(rig.server.bucket[out.object_id]), key,
                                        uuid.UUID(out.object_id).bytes))
    assert plain == PLAIN
    assert sent["bytes"] == len(rig.server.bucket[out.object_id]) and sent["chunk_log2"] == 6
    assert sent["hmac_plain"] == crypto.hmac_plain_stream(__import__("io").BytesIO(PLAIN), DEDUP)
    assert sent["origin"] == "pacenote" and "org_id" not in sent and "owner_id" not in sent
    e = rig.manifest.get("notes.md")
    assert (e["state"], e["object_id"], e["rev"], e["hmac_plain"]) == ("confirmed", out.object_id, 1, sent["hmac_plain"])
    assert not list(rig.root.glob("**/*.sx3tmp")) and not (rig.root / ".sx3-tmp").exists()


def test_token_only_goes_to_the_api_never_to_the_presigned_url(rig):
    rig.tr.upload(rig.spec(rig.source()))
    api_calls = [c for c in rig.server.calls if c[1] != "bucket"]
    bucket_calls = [c for c in rig.server.calls if c[1] == "bucket"]
    assert api_calls and all(c[2] and c[3] for c in api_calls)
    assert bucket_calls and not any(c[2] or c[3] for c in bucket_calls)


def test_replaces_is_sent_for_a_changed_file(rig):
    src = rig.source()
    first = rig.tr.upload(rig.spec(src))
    src.write_bytes(PLAIN + b"more\n")
    second = rig.tr.upload(rig.spec(src, replaces=first.object_id))
    assert second.state == "confirmed" and second.rev == 2
    assert rig.server.sessions[second.object_id]["replaces"] == first.object_id


def test_replaces_stale_stays_pending_and_does_not_loop(rig):
    src = rig.source()
    out = rig.tr.upload(rig.spec(src, replaces=str(uuid.uuid4())))
    assert (out.state, out.reason) == ("pending", "replaces_stale") and out.attempts == 1
    assert len(rig.server.sessions) == 0


# ---------------------------------------------------------------- PB-421: a lost answer of a single-PUT upload

class _Killed(BaseException):
    """A process kill: not an Exception, so no `except Exception` of the code under test eats it."""


class LoseAnswer(A.Transport):
    """Hands every request to the fake; after the server answered the first one that `match` names, the run is
    killed, so the answer never reaches the client."""

    def __init__(self, inner, match):
        self.inner, self.match, self.armed = inner, match, True

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        resp = self.inner.request(method, url, headers, body, sink, timeout)
        if self.armed and self.match(method, url):
            self.armed = False
            raise _Killed("answer lost")
        return resp


def _confirm_call(method, url):
    return method == "POST" and url.endswith("/confirm")


def _storage_put(method, url):
    return method == "PUT" and url.startswith(STORAGE)


def _transfer(rig, transport=None):
    api = A.SX3Api(API, transport, lambda: TOKEN, user_agent="Pacenote/9.9.9") if transport else rig.api
    return T.Transfer(api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append,
                      retry=T.RetryPolicy(attempts=3, base_delay=1.0, max_delay=4.0, poll_attempts=3, poll_delay=0.5))


def _killed_upload(rig, src, match):
    with pytest.raises(_Killed):
        _transfer(rig, LoseAnswer(rig.server, match)).upload(rig.spec(src))
    assert rig.manifest.get(src.name)["state"] == "pending"
    (oid,) = list(rig.server.sessions)
    return oid


def _puts(rig):
    return sum(1 for c in rig.server.calls if c[1] == "bucket")


def test_a_lost_200_confirm_answer_resumes_the_object_already_sent(rig):
    src = rig.source()
    oid = _killed_upload(rig, src, _confirm_call)
    assert rig.server.objects[oid]["state"] == "confirmed"           # the server took it, the client never heard
    puts = _puts(rig)
    out = _transfer(rig).upload(rig.spec(src))                        # a new Transfer, as after a restart
    assert (out.state, out.reason, out.object_id) == ("confirmed", None, oid)
    assert list(rig.server.sessions) == [oid]                         # no new revision, so no orphan object
    assert _puts(rig) == puts                                         # nothing was sent again
    e = rig.manifest.get("notes.md")
    assert (e["state"], e["object_id"], e["awaiting_object_id"]) == ("confirmed", oid, None)
    assert src.read_bytes() == PLAIN and not (rig.root / ".sx3-tmp").exists()


def test_a_lost_200_confirm_answer_before_the_read_back_still_confirms(rig):
    rig.server.verify_later = True                                    # confirmed, verified_at not set yet
    src = rig.source()
    oid = _killed_upload(rig, src, _confirm_call)
    out = _transfer(rig).upload(rig.spec(src))
    assert (out.state, out.object_id) == ("confirmed", oid) and list(rig.server.sessions) == [oid]


def test_a_lost_put_answer_sends_the_same_object_again(rig):
    src = rig.source()
    oid = _killed_upload(rig, src, _storage_put)
    held = rig.server.bucket[oid]
    out = _transfer(rig).upload(rig.spec(src))
    assert (out.state, out.object_id) == ("confirmed", oid) and list(rig.server.sessions) == [oid]
    assert rig.server.bucket[oid] == held                             # the same sealed bytes: same key, same nonces
    plain = b"".join(crypto.open_stream(__import__("io").BytesIO(held),
                                        base64.b64decode(rig.server.sessions[oid]["object_key"]),
                                        uuid.UUID(oid).bytes))
    assert plain == PLAIN


def test_a_resume_whose_session_the_server_forgot_starts_a_new_revision(rig):
    src = rig.source()
    oid = _killed_upload(rig, src, _storage_put)
    del rig.server.objects[oid], rig.server.sessions[oid]             # the session expired and was cleaned up
    out = _transfer(rig).upload(rig.spec(src))
    assert out.state == "confirmed" and out.object_id != oid and not (rig.root / ".sx3-tmp").exists()


def test_a_changed_source_after_a_lost_answer_is_a_new_revision(rig):
    src = rig.source()
    oid = _killed_upload(rig, src, _storage_put)
    src.write_bytes(PLAIN + b"Emily added a line.\n")
    out = _transfer(rig).upload(rig.spec(src))
    assert out.state == "confirmed" and out.object_id != oid and rig.manifest.get("notes.md")["confirm_failures"] == 0


def test_the_single_put_journal_never_reaches_an_event(rig):
    src = rig.source()
    _killed_upload(rig, src, _confirm_call)
    _transfer(rig).upload(rig.spec(src))
    text = repr(rig.events)
    keys = [s["object_key"] for s in rig.server.sessions.values()]
    assert keys and not any(k in text for k in keys) and "sx3j" not in text


def test_426_maps_to_upgrade_required(rig):
    rig.server.min_version_block = "0.30.0"
    out = rig.tr.upload(rig.spec(rig.source()))
    assert (out.state, out.reason) == ("pending", "upgrade_required") and out.problem.min_version == "0.30.0"
    assert out.problem.message == "Update Pacenote" and rig.sleeps == []
    # PB-285: a client below the server min_client_version writes no M2 or M3 data at all
    assert rig.server.objects == {} and rig.server.sessions == {}
    assert rig.server.bucket == {} and rig.server.part_puts == [] and len(rig.server.calls) == 1


def test_503_returns_the_retry_after_and_does_not_sleep(rig):
    rig.server.paused_for = 90
    out = rig.tr.upload(rig.spec(rig.source()))
    assert (out.state, out.reason, out.retry_after_s) == ("pending", "uploads_paused", 90) and rig.sleeps == []


def test_410_on_init_keeps_the_file_pending(rig):
    class Gone(FakeObjectsServer):
        def _init(self, p):
            return A.Response(410, {}, json.dumps({"type": "gone", "code": "object_gone", "message": "m",
                                                   "reason": "deleted"}).encode())
    rig.server = Gone()
    rig.api = A.SX3Api(API, rig.server, lambda: TOKEN)
    rig.tr = T.Transfer(rig.api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append)
    src = rig.source()
    out = rig.tr.upload(rig.spec(src))
    assert (out.state, out.reason) == ("pending", "gone") and out.problem.reason == "deleted" and src.exists()


def test_410_on_confirm_restarts_as_a_new_revision_without_counting_a_failure(rig):
    src = rig.source()
    rig.server.expire_session_on_confirm = 1
    out = rig.tr.upload(rig.spec(src))
    assert out.state == "confirmed" and out.attempts == 2
    assert rig.manifest.get("notes.md")["confirm_failures"] == 0


def test_multipart_answer_is_completed_by_parts_not_left_pending(rig):
    rig.server.multipart = True
    rig.server.part_size = 100
    src = rig.source()
    out = rig.tr.upload(rig.spec(src))
    assert out.state == "confirmed" and rig.server.part_puts and src.exists()


def test_transient_errors_are_retried_with_backoff(rig):
    rig.server.transient_5xx = 2
    out = rig.tr.upload(rig.spec(rig.source()))
    assert out.state == "confirmed" and rig.sleeps == [1.0, 2.0]


def test_a_network_that_stays_down_leaves_the_file_pending(rig):
    rig.server.network_errors = 99
    src = rig.source()
    out = rig.tr.upload(rig.spec(src))
    assert (out.state, out.reason) == ("pending", "offline") and src.exists()
    assert rig.sleeps == [1.0, 2.0] and rig.manifest.get("notes.md")["state"] == "pending"


def test_expired_presigned_url_is_refreshed_through_the_idempotent_init(rig):
    rig.server.expire_presign_once = 1
    out = rig.tr.upload(rig.spec(rig.source()))
    assert out.state == "confirmed" and len(rig.server.sessions) == 1
    assert sum(1 for c in rig.server.calls if c[1] == "/v1/objects/init") == 2


def test_id_taken_is_reminted_once(rig):
    taken = str(uuid.uuid4())
    rig.server.sessions[taken] = {"someone": "else"}
    ids = iter([uuid.UUID(taken), uuid.uuid4()])
    rig.tr = T.Transfer(rig.api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append, mint_id=lambda: next(ids))
    out = rig.tr.upload(rig.spec(rig.source()))
    assert out.state == "confirmed" and out.object_id != taken


def test_202_then_poll_confirms(rig):
    rig.server.async_confirm = 1
    out = rig.tr.upload(rig.spec(rig.source()))
    assert out.state == "confirmed" and rig.manifest.get("notes.md")["state"] == "confirmed"


def test_202_poll_that_reports_a_failed_hash_counts_as_a_mismatch(rig):
    rig.server.async_confirm = 1
    rig.server.corrupt_puts = 1
    out = rig.tr.upload(rig.spec(rig.source()))
    assert out.state == "confirmed" and out.attempts == 2
    assert any(f.get("confirm_failures") == 1 and f.get("state") == "pending" for _, f in rig.manifest.history)


class _Slow(FakeObjectsServer):
    """The background read-back does not finish while it is polled; `hold = False` lets the real route answer."""
    hold = True

    def _get(self, oid):
        if self.hold:
            return self._state(oid, 200)
        return super()._get(oid)


def _stuck_upload(rig):
    """An upload whose confirm answered 202 and whose read-back was still running when the polls ran out."""
    rig.server = _Slow()
    rig.api = A.SX3Api(API, rig.server, lambda: TOKEN)
    rig.tr = T.Transfer(rig.api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append,
                        retry=T.RetryPolicy(poll_attempts=2, poll_delay=0.5))
    rig.server.async_confirm = 1
    out = rig.tr.upload(rig.spec(rig.source()))
    assert (out.state, out.reason) == ("pending", "verification_pending")
    assert rig.manifest.get("notes.md")["awaiting_object_id"] == out.object_id
    rig.server.hold = False
    return out


def test_202_that_never_finishes_stays_pending_and_can_be_checked_later(rig):
    out = _stuck_upload(rig)
    assert [e["reason"] for e in rig.events if e["event"] == "sx3.upload.pending"] == ["verification_pending"]
    rig.server.objects[out.object_id]["state"] = "confirmed"
    rig.server.objects[out.object_id]["verified_at"] = "2026-12-11T21:00:00Z"
    later = rig.tr.check_verification("notes.md")
    assert later.state == "confirmed" and rig.manifest.get("notes.md")["state"] == "confirmed"


def test_check_verification_sees_a_failed_read_back_and_counts_it_once(rig):
    out = _stuck_upload(rig)
    o = rig.server.objects[out.object_id]
    o["state"], o["confirm_failures"] = "uploading", 1             # the read-back found a different hash
    later = rig.tr.check_verification("notes.md")
    assert (later.state, later.reason, later.object_id) == ("pending", "checksum_mismatch", out.object_id)
    e = rig.manifest.get("notes.md")
    assert (e["state"], e["confirm_failures"], e.get("awaiting_object_id"), e.get("flagged")) == ("pending", 1, None, None)
    assert [e["reason"] for e in rig.events if e["event"] == "sx3.upload.pending"][-1] == "checksum_mismatch"
    again = rig.tr.check_verification("notes.md")                   # nothing is counted twice
    assert again.reason == "nothing_awaited" and rig.manifest.get("notes.md")["confirm_failures"] == 1
    assert rig.tr.upload(rig.spec(rig.root / "notes.md")).state == "confirmed"   # the host uploads it again


def test_check_verification_third_failure_flags_the_file(rig):
    out = _stuck_upload(rig)
    rig.manifest.update("notes.md", confirm_failures=2)            # two earlier mismatches on this path
    o = rig.server.objects[out.object_id]
    o["state"], o["confirm_failures"] = "uploading", 1
    later = rig.tr.check_verification("notes.md")
    assert (later.state, later.reason) == ("flagged", "flagged")
    e = rig.manifest.get("notes.md")
    assert (e["state"], e["confirm_failures"], e["flagged"], e.get("awaiting_object_id")) == ("pending", 3, True, None)
    assert [x["event"] for x in rig.events if x["event"] == "sx3.upload.flagged"] == ["sx3.upload.flagged"]
    assert (rig.root / "notes.md").read_bytes() == PLAIN


def test_check_verification_of_a_deleted_object_stops_waiting(rig):
    out = _stuck_upload(rig)
    rig.server.objects[out.object_id]["state"] = "deleted"
    later = rig.tr.check_verification("notes.md")
    assert (later.state, later.reason) == ("pending", "object_deleted")
    e = rig.manifest.get("notes.md")
    assert e.get("awaiting_object_id") is None and int(e.get("confirm_failures") or 0) == 0
    assert rig.tr.check_verification("notes.md").reason == "nothing_awaited"


@pytest.mark.parametrize("status,reason", [(404, "not_found"), (410, "gone")])
def test_check_verification_of_an_object_the_server_no_longer_shows_stops_waiting(rig, status, reason):
    out = _stuck_upload(rig)
    if status == 404:
        del rig.server.objects[out.object_id]
    else:
        rig.server._get = lambda oid: A.Response(410, {}, json.dumps(
            {"type": "gone", "code": "object_gone", "message": "m", "reason": "expired"}).encode())
    later = rig.tr.check_verification("notes.md")
    assert (later.state, later.reason) == ("pending", reason)
    e = rig.manifest.get("notes.md")
    assert e.get("awaiting_object_id") is None and int(e.get("confirm_failures") or 0) == 0


def test_poll_that_answers_410_restarts_as_a_new_revision(rig):
    class GoneOnce(FakeObjectsServer):
        gone = 1

        def _get(self, oid):
            if self.gone:
                self.gone -= 1
                return A.Response(410, {}, json.dumps({"type": "gone", "code": "object_gone", "message": "m",
                                                       "reason": "deleted"}).encode())
            return super()._get(oid)
    rig.server = GoneOnce()
    rig.api = A.SX3Api(API, rig.server, lambda: TOKEN)
    rig.tr = T.Transfer(rig.api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append)
    rig.server.async_confirm = 2
    out = rig.tr.upload(rig.spec(rig.source()))
    assert (out.state, out.attempts) == ("confirmed", 2)
    e = rig.manifest.get("notes.md")
    assert e.get("awaiting_object_id") is None and e["confirm_failures"] == 0


def test_mismatch_found_by_the_poll_clears_the_awaited_id(rig):
    rig.server.async_confirm = 3
    rig.server.corrupt_puts = 3
    out = rig.tr.upload(rig.spec(rig.source()))
    assert (out.state, out.attempts) == ("flagged", 3)
    e = rig.manifest.get("notes.md")
    assert e.get("awaiting_object_id") is None and e["confirm_failures"] == 3
    assert rig.tr.check_verification("notes.md").reason == "nothing_awaited"
    assert rig.manifest.get("notes.md")["confirm_failures"] == 3


def test_missing_source_stays_pending(rig):
    spec = rig.spec(rig.root / "gone.md")
    out = rig.tr.upload(spec)
    assert (out.state, out.reason) == ("pending", "source_missing")
    assert rig.manifest.get("gone.md") is None                      # no pending entry for a file that is not there


def test_storage_5xx_on_the_put_is_retried(rig):
    rig.server.bucket_5xx = 1
    out = rig.tr.upload(rig.spec(rig.source()))
    assert out.state == "confirmed" and rig.sleeps == [1.0]


def test_401_maps_to_unauthorized(rig):
    rig.api = A.SX3Api(API, rig.server, lambda: "TEST-ONLY-stale-token")
    rig.tr = T.Transfer(rig.api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append)
    src = rig.source()
    out = rig.tr.upload(rig.spec(src))
    assert (out.state, out.reason) == ("pending", "unauthorized") and src.exists() and rig.sleeps == []


def test_a_host_tmp_dir_is_never_removed(rig, tmp_path):
    host_tmp = tmp_path / "host-tmp"
    host_tmp.mkdir()
    rig.tr = T.Transfer(rig.api, rig.manifest, emit=rig.events.append, sleep=rig.sleeps.append, tmp_dir=host_tmp)
    assert rig.tr.upload(rig.spec(rig.source())).state == "confirmed"
    assert host_tmp.is_dir() and not list(host_tmp.iterdir())


def test_nothing_secret_in_outcomes_events_or_reprs(rig):
    rig.server.quota_blocked = True
    out = rig.tr.upload(rig.spec(rig.source()))
    assert not rig.secrets_leaked(out, rig.events, rig.api, out.problem)
    rig.server.quota_blocked = False
    ok = rig.tr.upload(rig.spec(rig.source("b.md")))
    key = rig.server.sessions[ok.object_id]["object_key"]
    assert key not in repr(ok) + repr(rig.events) + repr(rig.api) + repr(rig.manifest.history)


# ---------------------------------------------------------------- download

def _seed(rig, v, kind="notes"):
    oid = v["object_id"]
    key = bytes.fromhex(v["key_hex"])
    rig.server.seed_confirmed(oid, bytes.fromhex(v["object_hex"]), key, PROJECT, kind=kind)
    return oid, bytes.fromhex(v["plaintext_hex"]) if "plaintext_hex" in v else None


def test_vector_fields_are_what_the_tests_assume():
    v = VECTORS["vectors"][0]
    assert {"object_id", "key_hex", "object_hex"} <= set(v)


@pytest.mark.parametrize("idx", range(7))
def test_download_decrypts_every_golden_vector_into_the_workspace(rig, idx):
    v = VECTORS["vectors"][idx]
    oid, plain = _seed(rig, v)
    out = rig.tr.download(oid, rig.root, "calls/2026-12-11/notes.md", dedup_key=DEDUP)
    assert out.state == "downloaded", out
    dest = rig.root / "calls" / "2026-12-11" / "notes.md"
    assert dest.read_bytes() == plain_of(v)
    e = rig.manifest.get("calls/2026-12-11/notes.md")
    assert e["state"] == "downloaded" and e["object_id"] == oid and len(e["hmac_plain"]) == 64
    assert [p.name for p in dest.parent.iterdir()] == ["notes.md"]


def plain_of(v):
    for f in ("plaintext_hex",):
        if f in v:
            return bytes.fromhex(v[f])
    if "plaintext_utf8" in v:
        return v["plaintext_utf8"].encode("utf-8")
    if "plaintext" in v:
        return v["plaintext"].encode("utf-8") if isinstance(v["plaintext"], str) else bytes.fromhex(v["plaintext"]["hex"])
    raise AssertionError("unknown plaintext field: " + ", ".join(v))


def _flip(rig, oid, pos):
    b = bytearray(rig.server.bucket[oid]); b[pos] ^= 1; rig.server.bucket[oid] = bytes(b)


def test_download_with_a_damaged_object_writes_nothing(rig):
    v = VECTORS["vectors"][3]
    oid, _ = _seed(rig, v)
    dest = rig.root / "a" / "notes.md"
    dest.parent.mkdir()
    dest.write_bytes(b"OLD")
    good = rig.server.bucket[oid]
    rig.server.bucket[oid] = good[:-1] + bytes([good[-1] ^ 1])
    # the server's own sha256 follows the stored bytes, so only the AEAD tag can catch this one
    out = rig.tr.download(oid, rig.root, "a/notes.md")
    assert (out.state, out.reason) == ("failed", "cannot_open")
    assert dest.read_bytes() == b"OLD" and [p.name for p in dest.parent.iterdir()] == ["notes.md"]


def test_download_cut_at_a_chunk_boundary_is_refused(rig):
    v = next(x for x in VECTORS["vectors"] if x["name"] == "three_chunks_partial")
    oid, _ = _seed(rig, v)
    data = rig.server.bucket[oid]
    stride = (1 << data[6]) + 16
    rig.server.bucket[oid] = data[:28 + stride]
    rig.server.objects[oid]["bytes"] = 28 + stride           # the server describes what it now serves
    out = rig.tr.download(oid, rig.root, "cut.md")
    assert (out.state, out.reason, out.detail) == ("failed", "cannot_open", "auth_failed") and not (rig.root / "cut.md").exists()


def test_download_checks_the_length_against_the_api_value(rig):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    rig.server.objects[oid]["bytes"] += 1                  # the API says one byte more than the bucket serves
    out = rig.tr.download(oid, rig.root, "x.md")
    assert (out.state, out.reason) == ("failed", "length_mismatch") and not (rig.root / "x.md").exists()


def test_download_refuses_to_overwrite_a_pending_file(rig):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    (rig.root / "x.md").write_bytes(b"my only copy")
    rig.manifest.update("x.md", state="pending")
    out = rig.tr.download(oid, rig.root, "x.md")
    assert (out.state, out.reason) == ("failed", "pending_file")
    assert (rig.root / "x.md").read_bytes() == b"my only copy" and not rig.server.calls


@pytest.mark.parametrize("bad", ["../escape.md", "/abs.md", "a/../../escape.md", "C:/win.md", "", "a\\..\\..\\x.md", "."])
def test_download_rejects_a_path_that_escapes_the_workspace(rig, bad):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    out = rig.tr.download(oid, rig.root, bad)
    assert (out.state, out.reason) == ("failed", "bad_path") and not rig.server.calls


def test_download_maps_410_403_404_426(rig):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    rig.server.gone_downloads[oid] = "expired"
    out = rig.tr.download(oid, rig.root, "x.md")
    assert (out.reason, out.problem.reason) == ("gone", "expired")
    assert rig.tr.download(str(uuid.uuid4()), rig.root, "y.md").reason == "not_found"
    rig.server.min_version_block = "0.30.0"
    assert rig.tr.download(oid, rig.root, "z.md").reason == "upgrade_required"


def test_download_retries_transient_errors(rig):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    rig.server.network_errors = 1
    out = rig.tr.download(oid, rig.root, "x.md")
    assert out.state == "downloaded" and rig.sleeps == [1.0]


def test_download_refreshes_an_expired_presigned_url_once(rig):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    rig.server.expire_presign_once = 1
    assert rig.tr.download(oid, rig.root, "x.md").state == "downloaded"


def test_download_never_reports_the_key(rig):
    v = VECTORS["vectors"][1]
    oid, _ = _seed(rig, v)
    out = rig.tr.download(oid, rig.root, "x.md")
    blob = repr(out) + repr(rig.events) + repr(rig.manifest.history)
    assert v["key_hex"] not in blob and base64.b64encode(bytes.fromhex(v["key_hex"])).decode() not in blob


# ---------------------------------------------------------------- api mapping and transport

@pytest.mark.parametrize("status,body,cls", [
    (402, {"type": "quota", "code": "quota_exceeded", "quota": "recording_hours", "limit": 10, "used": 10.5}, A.QuotaExceeded),
    (410, {"type": "gone", "code": "object_gone", "reason": "purged"}, A.ObjectGone),
    (426, {"type": "upgrade", "code": "client_too_old", "min_version": "1.0.0"}, A.UpgradeRequired),
    (503, {"type": "retry_later", "code": "uploads_paused", "retry_after_s": 30}, A.RetryLater),
    (409, {"type": "conflict", "code": "checksum_mismatch", "failures": 3, "flagged": True}, A.Conflict),
    (403, {"type": "plan", "code": "plan_limit"}, A.Forbidden),
    (404, {"type": "not_enabled", "code": "sx3_not_enabled"}, A.NotEnabled),
    (404, {"type": "not_found", "code": "not_found"}, A.NotFound),
    (422, {"type": "invalid", "code": "malformed"}, A.Invalid),
    (401, {"type": "forbidden", "code": "no_session"}, A.Unauthorized),
    (500, {}, A.ServerError),
])
def test_problem_mapping(status, body, cls):
    err = A.problem_from_response(A.Response(status, {}, json.dumps(body).encode()))
    assert type(err) is cls and err.status == status


def test_problem_mapping_survives_a_non_json_body_and_reads_retry_after_header():
    err = A.problem_from_response(A.Response(503, {"retry-after": "12"}, b"<html>"))
    assert isinstance(err, A.RetryLater) and err.retry_after_s == 12
    assert isinstance(A.problem_from_response(A.Response(402, {}, b"")), A.QuotaExceeded)


def test_presigned_url_must_be_https():
    api = A.SX3Api(API, FakeObjectsServer(), lambda: TOKEN)
    with pytest.raises(A.StorageError):
        api.put_bytes({"url": "http://storage.example.invalid/o/x", "method": "PUT"}, __import__("io").BytesIO(b"x"), 1)


class _Handler(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).seen.append((self.path, self.headers.get("Authorization")))
        if self.path == "/redirect":
            self.send_response(302); self.send_header("Location", "/ok"); self.end_headers(); return
        body = json.dumps({"type": "quota", "code": "quota_exceeded"}).encode() if self.path == "/q" else b"hello"
        self.send_response(402 if self.path == "/q" else 200)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_PUT(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).seen.append((self.path, len(data)))
        self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()


def test_urllib_transport_over_loopback_never_follows_a_redirect():
    host = socket.inet_ntoa(b"\x7f\x00\x00\x01")                   # loopback, test only
    srv = http.server.ThreadingHTTPServer((host, 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = "http://{}:{}".format(host, srv.server_address[1])
        t = A.UrllibTransport()
        r = t.request("GET", base + "/redirect", {"Authorization": "Bearer X"})
        assert r.status == 302                                      # surfaced, not followed
        assert [p for p, _ in _Handler.seen] == ["/redirect"]
        import io
        sink = io.BytesIO()
        assert t.request("GET", base + "/ok", {}, None, sink).status == 200 and sink.getvalue() == b"hello"
        r = t.request("GET", base + "/q")
        assert A.problem_from_response(r).__class__ is A.QuotaExceeded
        f = io.BytesIO(b"abcdef")
        assert t.request("PUT", base + "/up", {"Content-Length": "6"}, f).status == 200
        assert ("/up", 6) in _Handler.seen
        api = A.SX3Api(base, t, lambda: TOKEN, allow_insecure_storage=True)
        with pytest.raises(A.QuotaExceeded):
            api._json("GET", "/q")
    finally:
        srv.shutdown(); srv.server_close()
    with pytest.raises(A.NetworkError) as ei:
        A.UrllibTransport().request("GET", "http://{}:9/x?sig=SECRET".format(host), timeout=1)
    assert "SECRET" not in str(ei.value)
