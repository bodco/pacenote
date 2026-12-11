"""PB-122 engine-T6: multipart resumable upload, with the kill-at-every-step harness of the row.

The kill is simulated in-process: a `BaseException` is raised at one numbered step (before or after every request
and around every journal write), so `finally` blocks still run, unlike a real kill. The gap is covered by the leftover
file tests below (a stale cipher temp file and a half-written journal temp file are left behind on purpose).
"""
import base64
import io
import uuid

import pytest

from fake_objects_server import API, STORAGE, TOKEN, FakeObjectsServer
from test_sx3_transfer_pb235 import DEDUP, PROJECT, MemoryManifest
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import crypto
from livetips_m0.sx3 import parts as P
from livetips_m0.sx3 import transfer as T

DATA = b"Mike asked Emily to send the plan before Friday. " * 12      # 600 bytes
PART = 300                       # not a multiple of the sealed chunk size (64 + 16 bytes), on purpose
KEY = "notes.md"


class Kill(BaseException):
    """Stands in for a process kill; not an Exception, so no `except Exception` of the code under test eats it."""


class Switch:
    def __init__(self):
        self.points = 0
        self.at = None           # kill when the counter reaches this number

    def point(self):
        self.points += 1
        if self.at == self.points:
            raise Kill("point {}".format(self.points))


class KillingTransport(A.Transport):
    def __init__(self, inner, switch):
        self.inner, self.switch = inner, switch

    def request(self, method, url, headers=None, body=None, sink=None, timeout=60.0):
        self.switch.point()                          # the request never leaves
        resp = self.inner.request(method, url, headers, body, sink, timeout)
        self.switch.point()                          # the server did it, the answer is lost
        return resp


class KillingJournal(P.Journal):
    def __init__(self, directory, switch):
        super().__init__(directory)
        self.switch = switch

    def _write(self, key, data):
        self.switch.point()
        super()._write(key, data)
        self.switch.point()


class Rig:
    def __init__(self, tmp_path, part_size=PART, data=DATA, server_cls=FakeObjectsServer):
        self.server = server_cls()
        self.server.multipart = True
        self.server.part_size = part_size
        self.switch = Switch()
        self.api = A.SX3Api(API, KillingTransport(self.server, self.switch), lambda: TOKEN, user_agent="Pacenote/9.9.9")
        self.manifest = MemoryManifest()
        self.events, self.sleeps = [], []
        self.root = tmp_path / "workspace"
        self.root.mkdir(parents=True)
        self.host_tmp = tmp_path / "host_tmp"
        self.host_tmp.mkdir()
        self.src = self.root / KEY
        self.src.write_bytes(data)
        self.keys, self.prefixes, self.ids = [], [], []

    def transfer(self):
        """A brand-new Transfer and journal object, as after a restart: only the directories, the server and the
        manifest are shared with earlier runs."""
        return T.Transfer(self.api, self.manifest, emit=self.events.append, sleep=self.sleeps.append,
                          retry=T.RetryPolicy(attempts=3, base_delay=1.0, max_delay=4.0, poll_attempts=3,
                                              poll_delay=0.5),
                          tmp_dir=self.host_tmp, journal=KillingJournal(self.host_tmp, self.switch),
                          mint_id=self._mint_id)

    def _mint_id(self):
        u = uuid.UUID(int=0xA000 + len(self.ids) + 1)
        self.ids.append(str(u))
        return u

    def spec(self, **kw):
        return T.UploadSpec(manifest_key=KEY, source=self.src, project_id=PROJECT, kind="notes", rel_path=KEY,
                            dedup_key=DEDUP, chunk_log2=6, **kw)

    def journal(self):
        return P.Journal(self.host_tmp).load(KEY)

    def leftovers(self):
        return sorted(p.name for p in self.host_tmp.iterdir())


@pytest.fixture(autouse=True)
def numbered_keys(monkeypatch):
    """crypto.new_object_key / new_nonce_prefix give key number 1, 2, 3 ... (all bytes equal), process-wide."""
    count = {"n": 0}

    def key():
        count["n"] += 1
        return bytes([count["n"]]) * crypto.KEY_LEN

    def prefix():
        return bytes([count["n"]]) * crypto.NONCE_PREFIX_LEN
    monkeypatch.setattr(crypto, "new_object_key", key)
    monkeypatch.setattr(crypto, "new_nonce_prefix", prefix)
    return count


def reference_object(rig, oid, data=DATA):
    """The bytes an uninterrupted upload of this object would produce: sealed again with its own key and id."""
    key = base64.b64decode(rig.server.objects[oid]["object_key"])
    out = io.BytesIO()
    crypto.seal_stream(io.BytesIO(data), out, key, uuid.UUID(oid).bytes, bytes([key[0]]) * crypto.NONCE_PREFIX_LEN, 6,
                       DEDUP)
    return out.getvalue(), key


def assert_complete_and_identical(rig, data=DATA):
    confirmed = [o for o in rig.server.objects.values() if o["state"] == "confirmed"]
    assert len(confirmed) == 1
    oid = confirmed[0]["object_id"]
    expected, key = reference_object(rig, oid, data)
    assert rig.server.bucket[oid] == expected                       # an identical object
    plain = b"".join(crypto.open_stream(io.BytesIO(rig.server.bucket[oid]), key, uuid.UUID(oid).bytes))
    assert plain == data
    e = rig.manifest.get(KEY)
    assert e["state"] == "confirmed" and e["object_id"] == oid and e["confirm_failures"] == 0
    assert rig.server.incomplete_confirms == 0                      # never a half object at confirm
    assert not any(n.endswith(".sx3j") for n in rig.leftovers())    # the journal is gone once confirmed
    return oid


# ---------------------------------------------------------------- failing first: the kill harness of the row

def _uninterrupted_points(tmp_path):
    rig = Rig(tmp_path / "ref")
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed", out
    return rig.switch.points


def _check_after_kill(rig, journaled):
    """Invariants that hold at every kill point."""
    e = rig.manifest.get(KEY) or {}
    assert e.get("state") != "confirmed"                            # a killed run never left a confirmed entry
    assert rig.server.incomplete_confirms == 0
    assert len(rig.server.part_puts) == len(set(rig.server.part_puts)), "a part the bucket has was sent again"
    j = rig.journal()
    if j is not None:
        journaled.add(j.object_id)


def test_kill_at_every_step_then_resume_completes_with_an_identical_object(tmp_path, numbered_keys):
    total = _uninterrupted_points(tmp_path)
    assert total > 20
    for k in range(1, total + 1):
        numbered_keys["n"] = 0
        rig = Rig(tmp_path / "k{}".format(k))
        rig.switch.at = k
        journaled = set()
        with pytest.raises(Kill):
            rig.transfer().upload(rig.spec())
        _check_after_kill(rig, journaled)
        rig.switch.at = None
        out = rig.transfer().upload(rig.spec())
        assert out.state == "confirmed", (k, out)
        oid = assert_complete_and_identical(rig)
        assert not journaled or journaled == {oid}, "the resume must reuse the journaled object ({})".format(k)
        assert len(rig.server.part_puts) == len(set(rig.server.part_puts)) == 3     # each part sent once


def test_a_kill_in_every_run_still_converges(tmp_path, numbered_keys):
    """Run r is killed at its own r-th step; the next run resumes from whatever the last one left."""
    rig = Rig(tmp_path)
    journaled = set()
    for at in range(1, 200):
        rig.switch.points = 0
        rig.switch.at = at
        try:
            out = rig.transfer().upload(rig.spec())
        except Kill:
            _check_after_kill(rig, journaled)
            continue
        assert out.state == "confirmed", out
        break
    else:
        pytest.fail("never finished")
    oid = assert_complete_and_identical(rig)
    assert not journaled or journaled == {oid}


# ---------------------------------------------------------------- the rules of the upload

def test_part_size_comes_from_the_server_and_every_part_is_a_plain_byte_range(tmp_path):
    for size in (97, 300, 599, 600, 4096):
        rig = Rig(tmp_path / str(size), part_size=size)
        out = rig.transfer().upload(rig.spec())
        assert out.state == "confirmed", (size, out)
        oid = out.object_id
        held = rig.server.parts[oid]
        assert b"".join(held[n] for n in sorted(held)) == rig.server.bucket[oid]
        assert all(len(held[n]) == size for n in sorted(held)[:-1])


def test_the_bucket_is_the_truth_a_lost_part_and_a_short_part_are_sent_again(tmp_path):
    rig = Rig(tmp_path)
    tr = rig.transfer()
    inner = rig.api._transport                                  # a network that goes down at the confirm

    class Down(A.Transport):
        def request(self, method, url, *a, **kw):
            if url.endswith("/confirm"):
                raise A.NetworkError("down")
            return inner.request(method, url, *a, **kw)
    rig.api._transport = Down()
    out = tr.upload(rig.spec())
    assert (out.state, out.reason) == ("pending", "offline")
    oid = out.object_id
    assert sorted(rig.server.parts[oid]) == [1, 2, 3] and rig.journal() is not None
    del rig.server.parts[oid][2]                               # the bucket lost one part
    rig.server.parts[oid][3] = b"x"                            # and holds a part of the wrong size
    rig.api._transport = inner
    before = len(rig.server.part_puts)
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed" and out.object_id == oid
    assert sorted(n for _o, n in rig.server.part_puts[before:]) == [2, 3]       # only those two, part 1 stayed
    assert_complete_and_identical(rig)


def test_confirm_is_never_called_while_a_part_is_missing(tmp_path):
    class Lying(FakeObjectsServer):
        """The storage answers 200 for part 2 and keeps nothing."""
        def _bucket(self, method, parts, headers, body, sink):
            if method == "PUT" and "part=2&" in parts.query:
                self.calls.append((method, "bucket", False, False))
                return A.Response(200, {}, b"")
            return super()._bucket(method, parts, headers, body, sink)
    rig = Rig(tmp_path, server_cls=Lying)
    out = rig.transfer().upload(rig.spec())
    assert (out.state, out.reason) == ("pending", "parts_incomplete")
    assert rig.server.confirm_calls == [] and rig.server.incomplete_confirms == 0
    assert rig.manifest.get(KEY)["state"] == "pending" and rig.src.exists()
    assert rig.journal() is not None                           # the next run may try again


def test_a_changed_source_abandons_the_journal_and_starts_a_new_revision_without_a_failure(tmp_path):
    rig = Rig(tmp_path)
    rig.switch.at = 12                                          # somewhere among the parts
    with pytest.raises(Kill):
        rig.transfer().upload(rig.spec())
    old = rig.journal()
    assert old is not None
    rig.switch.at = None
    new_data = DATA.replace(b"Friday", b"Monday")
    rig.src.write_bytes(new_data)
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed" and out.object_id != old.object_id
    e = rig.manifest.get(KEY)
    assert e["confirm_failures"] == 0 and not e.get("flagged")
    oid = assert_complete_and_identical(rig, new_data)
    assert oid == out.object_id


def test_an_unreadable_journal_counts_as_none_and_leftovers_do_no_harm(tmp_path):
    rig = Rig(tmp_path)
    j = P.Journal(rig.host_tmp)
    j.path_of(KEY).write_text('{"v":1,"object_id":"', encoding="utf-8")          # a torn write
    (rig.host_tmp / "up-deadbeef.sx3tmp").write_bytes(b"stale cipher of a killed run")
    j.path_of(KEY).with_suffix(".sx3j.tmp").write_bytes(b"half a journal")
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed"
    assert_complete_and_identical(rig)


@pytest.mark.parametrize("bad", [b"", b"[]", b'{"v":2}', b'{"v":1,"object_id":"x"}'])
def test_journal_rejects_anything_that_is_not_a_complete_entry(tmp_path, bad):
    j = P.Journal(tmp_path)
    j.path_of("k").write_bytes(bad)
    assert j.load("k") is None


def test_journal_round_trip_keeps_the_key_out_of_its_repr(tmp_path):
    entry = P.JournalEntry(str(uuid.UUID(int=1)), b"\x05" * 32, b"\x06" * 4, 6, 800, "a" * 64, "b" * 64, 1, 300, [2, 1])
    j = P.Journal(tmp_path)
    j.save("k", entry)
    back = j.load("k")
    assert back.object_key == entry.object_key and back.parts_done == [1, 2]
    assert "05" not in repr(back) and base64.b64encode(b"\x05" * 32).decode() not in repr(back)
    j.drop("k")
    assert j.load("k") is None and not list(tmp_path.iterdir())


def test_410_upload_expired_on_the_parts_route_restarts_without_counting_a_failure(tmp_path):
    rig = Rig(tmp_path)
    rig.server.expire_session_on_parts = 1
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed"
    assert len(rig.server.objects) == 2                         # the dead session and the new revision
    assert rig.manifest.get(KEY)["confirm_failures"] == 0
    assert_complete_and_identical(rig)


def test_an_expired_part_url_is_signed_again_once(tmp_path):
    rig = Rig(tmp_path)
    rig.server.expire_presign_once = 1
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed"
    signs = [c for c in rig.server.calls if c[0] == "POST" and c[1].endswith("/parts")]
    assert len(signs) == 2
    assert_complete_and_identical(rig)


def test_storage_5xx_on_a_part_is_retried(tmp_path):
    rig = Rig(tmp_path)
    rig.server.bucket_5xx = 2
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed" and rig.sleeps


def test_a_mismatch_at_confirm_drops_the_journal_and_the_retry_is_a_new_revision(tmp_path):
    rig = Rig(tmp_path)
    rig.server.corrupt_puts = 1                                 # one part is damaged in the bucket
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed"
    assert len(rig.server.objects) == 2
    assert rig.manifest.get(KEY)["confirm_failures"] == 0       # reset by the confirmed revision
    assert any(h[1].get("confirm_failures") == 1 for h in rig.manifest.history)
    assert_complete_and_identical(rig)


def test_offline_in_the_middle_keeps_the_journal_and_the_next_run_finishes(tmp_path):
    rig = Rig(tmp_path)
    inner = rig.api._transport

    class Cut(A.Transport):
        n = 0

        def request(self, method, url, *a, **kw):
            if url.startswith(STORAGE) and method == "PUT":
                Cut.n += 1
                if Cut.n >= 2:
                    raise A.NetworkError("down")
            return inner.request(method, url, *a, **kw)
    rig.api._transport = Cut()
    out = rig.transfer().upload(rig.spec())
    assert (out.state, out.reason) == ("pending", "offline")
    j = rig.journal()
    assert j is not None and j.parts_done == [1]
    rig.api._transport = inner
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed" and out.object_id == j.object_id
    assert len(rig.server.part_puts) == 3


def test_more_than_a_hundred_parts_are_signed_in_batches(tmp_path):
    data = b"Emily and Mike met on Tuesday.\n" * 220
    rig = Rig(tmp_path, part_size=64, data=data)
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed"
    assert len(rig.server.part_puts) > 100
    signs = [c for c in rig.server.calls if c[0] == "POST" and c[1].endswith("/parts")]
    assert len(signs) == 2
    assert_complete_and_identical(rig, data)


def test_quota_at_init_leaves_no_journal(tmp_path):
    rig = Rig(tmp_path)
    rig.server.quota_blocked = True
    out = rig.transfer().upload(rig.spec())
    assert (out.state, out.reason) == ("pending", "quota") and rig.journal() is None
    assert not rig.server.part_puts


@pytest.mark.parametrize("answer", [{"part_size": 0}, {"part_size": "x"}, {"part_count": 99}])
def test_a_bad_init_answer_is_not_believed(answer):
    with pytest.raises(A.ServerError):
        P.check_geometry(600, answer.get("part_size", 300), answer.get("part_count"))


def test_nothing_secret_in_outcomes_events_or_the_log_of_the_multipart_path(tmp_path):
    rig = Rig(tmp_path)
    rig.switch.at = 14
    with pytest.raises(Kill):
        rig.transfer().upload(rig.spec())
    j = rig.journal()
    rig.switch.at = None
    out = rig.transfer().upload(rig.spec())
    key_b64 = base64.b64encode(j.object_key).decode()
    text = " ".join(repr(x) + str(x) for x in (out, rig.events, rig.manifest.history, rig.manifest.entries))
    assert key_b64 not in text and TOKEN not in text and "sig=" not in text and "object_key" not in text


# ---------------------------------------------------------------- resume after a 202, and the journal's directory

class _Slow(FakeObjectsServer):
    """The background read-back does not finish while it is polled; `hold = False` lets the real route answer."""
    hold = True

    def _get(self, oid):
        return self._state(oid, 200) if self.hold else super()._get(oid)


class _KillOnPoll(A.Transport):
    """Kills the process at the first `GET /v1/objects/{id}` (the poll after a 202)."""

    def __init__(self, inner):
        self.inner, self.armed = inner, True

    def request(self, method, url, *a, **kw):
        if self.armed and method == "GET" and url.endswith(tuple("0123456789abcdef")) and "/parts" not in url:
            raise Kill("poll")
        return self.inner.request(method, url, *a, **kw)


def _killed_during_the_poll(tmp_path):
    rig = Rig(tmp_path, server_cls=_Slow)
    rig.server.async_confirm = 1
    inner = rig.api._transport
    rig.api._transport = _KillOnPoll(inner)
    with pytest.raises(Kill):
        rig.transfer().upload(rig.spec())
    rig.api._transport = inner
    assert rig.journal() is not None and rig.manifest.get(KEY)["awaiting_object_id"] == rig.journal().object_id
    return rig


def test_resume_of_an_upload_the_server_is_still_reading_back_waits_and_does_not_confirm_twice(tmp_path):
    rig = _killed_during_the_poll(tmp_path)
    puts, confirms = len(rig.server.part_puts), len(rig.server.confirm_calls)
    out = rig.transfer().upload(rig.spec())
    assert (out.state, out.reason) == ("pending", "verification_pending")
    assert len(rig.server.part_puts) == puts and len(rig.server.confirm_calls) == confirms == 1
    rig.server.hold = False
    rig.manifest.update(KEY, awaiting_object_id=out.object_id)
    done = rig.transfer().check_verification(KEY)
    assert done.state == "confirmed" and len(rig.server.confirm_calls) == 1


def test_resume_of_a_read_back_that_finished_confirms_without_sending_anything(tmp_path):
    rig = _killed_during_the_poll(tmp_path)
    rig.server.hold = False
    puts = len(rig.server.part_puts)
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed" and len(rig.server.part_puts) == puts and len(rig.server.confirm_calls) == 1
    assert_complete_and_identical(rig)


def test_a_failure_the_manifest_already_counted_is_not_counted_again_on_resume(tmp_path):
    rig = _killed_during_the_poll(tmp_path)
    old = rig.journal().object_id
    o = rig.server.objects[old]
    o["state"], o["confirm_failures"] = "uploading", 1             # the read-back found a different hash
    rig.server.hold = False
    first = rig.transfer().check_verification(KEY)                  # counts it, once
    assert (first.reason, rig.manifest.get(KEY)["confirm_failures"]) == ("checksum_mismatch", 1)
    out = rig.transfer().upload(rig.spec())                         # the journal is still there
    assert out.state == "confirmed" and out.object_id != old
    assert [h[1]["confirm_failures"] for h in rig.manifest.history if "confirm_failures" in h[1]
            and h[1]["confirm_failures"] > 0] == [1]
    assert rig.manifest.get(KEY).get("flagged") in (None, False)


def test_a_failure_the_manifest_has_not_counted_is_counted_once_on_resume(tmp_path):
    rig = _killed_during_the_poll(tmp_path)
    o = rig.server.objects[rig.journal().object_id]
    o["state"], o["confirm_failures"] = "uploading", 1
    rig.server.hold = False
    rig.manifest.update(KEY, awaiting_object_id=None)
    out = rig.transfer().upload(rig.spec())
    assert out.state == "confirmed" and any(h[1].get("confirm_failures") == 1 for h in rig.manifest.history)


def test_a_journal_directory_that_is_not_the_tmp_dir_still_works_for_a_single_put(tmp_path):
    rig = Rig(tmp_path)
    rig.server.multipart = False
    tr = T.Transfer(rig.api, rig.manifest, sleep=rig.sleeps.append, tmp_dir=rig.host_tmp,
                    journal=P.Journal(tmp_path / "not" / "created" / "yet"))
    assert tr.upload(rig.spec()).state == "confirmed"


class _BrokenNoteJournal(P.Journal):
    """The first save works; every later write (the per-part progress hints) fails like a full disk."""

    def __init__(self, directory):
        super().__init__(directory)
        self.writes = 0

    def _write(self, key, data):
        self.writes += 1
        if self.writes > 1:
            raise OSError(28, "No space left on device")
        super()._write(key, data)


def test_a_progress_hint_that_cannot_be_written_does_not_fail_the_upload(tmp_path):
    rig = Rig(tmp_path)
    journal = _BrokenNoteJournal(rig.host_tmp)
    tr = T.Transfer(rig.api, rig.manifest, sleep=rig.sleeps.append, tmp_dir=rig.host_tmp, journal=journal)
    out = tr.upload(rig.spec())
    assert out.state == "confirmed" and journal.writes > 1          # the hints were tried and failed
    assert_complete_and_identical(rig)


class _UnwritableJournal(P.Journal):
    def _write(self, key, data):
        raise OSError(13, "Permission denied")


def test_a_journal_that_cannot_be_saved_stops_before_any_part_leaves(tmp_path):
    rig = Rig(tmp_path)
    tr = T.Transfer(rig.api, rig.manifest, sleep=rig.sleeps.append, tmp_dir=rig.host_tmp,
                    journal=_UnwritableJournal(rig.host_tmp))
    out = tr.upload(rig.spec())
    assert (out.state, out.reason) == ("pending", "journal_unwritable")
    assert not any(o["state"] == "confirmed" for o in rig.server.objects.values())
    assert rig.server.part_puts == []                               # no part was sent
