"""PB-122-int-E: the SX3 worker as the app runs it, a subprocess driven over stdin and stdout (protocol v1, section 3 of
docs/specs/PB-122-int-integration.md), against the fake object server behind a loopback socket.

The whole user path of the GUI test, without the GUI: M1 -> M2 move (dry run, real move, local delete after the
backup copy), calls in M2 (per-call upload, offline), M2 -> M3 copy and a restore, M3 -> M1 with the server delete only
after the mode ack, and a kill at the steps that matter, each resumed by sending the same op again.

Synthetic data only. The token and the dedup key are test placeholders and must never appear on stdout or stderr."""
import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

from fake_objects_server import TOKEN, FakeHTTP, FakeObjectsServer
from livetips_m0.sx3 import archive as AR
from livetips_m0.sx3.workspace import Workspace

M0 = Path(__file__).absolute().parents[1]
PID = str(uuid.UUID(int=0x1111))
KEY = bytes(range(32))
KEY_B64 = base64.b64encode(KEY).decode()
CALL = "live/2026-11-05-weekly-sync"
STEM = "2026-11-05-1430-weekly-sync"
SPEAKERS = CALL + "/.work/" + STEM + ".speakers.json"
VOICES = CALL + "/.work/" + STEM + ".voices.json"
TIPS = CALL + "/.work/" + STEM + ".tips.jsonl"
TRANSCRIPT = CALL + "/" + STEM + ".md"
NOTES = CALL + "/" + STEM + ".notes.md"
SYNC = CALL + "/.work/" + STEM + ".sync.json"          # PB-122-int-F: the call sync's record, the call's server id
CALL_ID = str(uuid.UUID(int=0xC411))
RECORDING = "video/" + STEM + ".recording.m4a"
REC_META = "video/" + STEM + ".recording.json"
OWN = {"Budget/plan.csv": b"item,cost\nlaptop,1200\n", "Mike notes.txt": b"Notes by Mike\n",
       CALL + "/emily-agenda.md": b"Emily's agenda, kept in a call folder\n"}
EXCLUDED = {"service/run.log": b"a log file\n", "node_modules/pkg/index.js": b"module\n"}
PACENOTE = {TRANSCRIPT: b"[00:00:01] Mike (en): hello\n[00:00:04] Emily (en): hi\n",
            NOTES: b"# Weekly sync\n- budget agreed\n",
            SPEAKERS: json.dumps({"speakers": {"S1": {"name": "Emily", "vector": [0.25, 0.5]}}}).encode(),
            TIPS: b'{"tip": "ask about the budget"}\n',
            SYNC: json.dumps({"schema": 1, "callID": CALL_ID}).encode(),
            "live/lessons.md": b"# Lessons\n",
            REC_META: json.dumps({"parts": [{"file": STEM + ".recording.m4a"}]}).encode(),
            RECORDING: b"\x00\x01fake audio\x02" * 40}
VOICE = {VOICES: b'{"voices": [[0.1, 0.2, 0.3]]}'}


# ---------------------------------------------------------------- the driver

class Driver:
    """One worker process. Events are collected by a thread; `mode` is acked at once unless `auto_ack` is off, and
    the server's delete list at the moment of every `mode` event is kept (no delete may come before the ack)."""

    def __init__(self, http, support, *, token=TOKEN, auto_ack=True, hello_extra=None):
        env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        env.update(LT_SUPPORT_DIR=str(support), PYTHONPATH=str(M0), PYTHONDONTWRITEBYTECODE="1")
        self.http, self.auto_ack = http, auto_ack
        self.events, self.lines, self.err, self.bad = [], [], [], []
        self.deletes_at_mode = []
        self.cond = threading.Condition()
        self.n = 0
        self.p = subprocess.Popen([sys.executable, "-u", "-m", "livetips_m0.sx3.worker"], cwd=str(M0),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                  text=True, encoding="utf-8", bufsize=1)
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: [self.err.append(x) for x in self.p.stderr], daemon=True).start()
        hello = {"op": "hello", "v": 1, "api": http.base, "token": token, "dedup_key": KEY_B64,
                 "retry": {"attempts": 1, "base_delay": 0, "poll_attempts": 2, "poll_delay": 0},
                 "verify_poll_s": 0.05, "verify_wait_s": 10, "ack_timeout_s": 30, "token_timeout_s": 15,
                 "fetch_wait_s": 10}
        hello.update(hello_extra or {})
        self.send(hello)
        self.wait(lambda e: e["event"] == "ready")

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line)
            try:
                e = json.loads(line)
            except ValueError:
                self.bad.append(line)
                continue
            if e.get("event") == "mode":
                self.deletes_at_mode.append(list(self.http.fake.deletes))
                if self.auto_ack:
                    self.send({"op": "mode_ack", "project": e["project"], "mode": e["mode"], "ok": True})
            with self.cond:
                self.events.append(e)
                self.cond.notify_all()

    def send(self, op):
        self.p.stdin.write(json.dumps(op) + "\n")
        self.p.stdin.flush()

    def op(self, name, **fields):
        self.n += 1
        oid = "{}-{}".format(name, self.n)
        self.send(dict(op=name, id=oid, **fields))
        return oid

    def wait(self, pred, timeout=60):
        end = time.time() + timeout
        i = 0
        with self.cond:
            while True:
                while i < len(self.events):
                    if pred(self.events[i]):
                        return self.events[i]
                    i += 1
                left = end - time.time()
                if left <= 0 or (self.p.poll() is not None and i == len(self.events) and left < timeout - 2):
                    raise AssertionError("no such event; last events: {}; stderr: {}".format(
                        self.events[-8:], self.err[-5:]))
                self.cond.wait(min(left, 0.2))

    def answer(self, oid, event, timeout=60):
        return self.wait(lambda e: e.get("id") == oid and e.get("event") == event, timeout)

    def end(self, oid, timeout=90):
        return self.wait(lambda e: e.get("id") == oid and e.get("event") == "state"
                         and e.get("state") in ("done", "failed"), timeout)

    def kill(self):
        self.p.kill()
        self.p.wait(10)

    def close(self):
        if self.p.poll() is None:
            try:
                self.send({"op": "stop"})
                self.p.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                self.p.wait(20)
            except subprocess.TimeoutExpired:
                self.kill()

    def text(self):
        return "".join(self.lines) + "".join(self.err)


@pytest.fixture
def rig(tmp_path):
    http = FakeHTTP(FakeObjectsServer(strict_calls=True))    # PB-122-int-F: the call rules of server v0.22.0
    http.fake.add_call(PID, CALL_ID)
    drivers = []
    rig = type("Rig", (), {})()
    rig.http, rig.fake = http, http.fake
    rig.support = tmp_path / "support"
    rig.support.mkdir()
    rig.root = tmp_path / "Orbit"

    def start(**kw):
        d = Driver(http, rig.support, **kw)
        drivers.append(d)
        return d
    rig.start = start
    rig.drivers = drivers
    yield rig
    for d in drivers:
        d.close()
    http.close()
    keys = {o.get("object_key") for o in http.fake.objects.values() if o.get("object_key")}
    for d in drivers:
        out = d.text()
        assert not d.bad, "stdout carried a line that is not JSON: {}".format(d.bad[:2])
        assert TOKEN not in out and KEY_B64 not in out and KEY.hex() not in out
        assert not any(k in out for k in keys), "an object key reached the worker's output"
    assert not http.errors, http.errors


def write(root, files):
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def make_project(root):
    write(root, {**OWN, **EXCLUDED, **PACENOTE, **VOICE})


def tree(root):
    out = {}
    for dp, _dirs, files in os.walk(root):
        for f in files:
            p = Path(dp) / f
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def migrate(rig, d, target="m2"):
    oid = d.op("start", project=PID, root=str(rig.root), slug="orbit", target=target, dry_run=False,
               exclusions=["logs/", "log/", ".git/", "node_modules/", "__pycache__/", "*.log", "*.log.*", ".DS_Store"])
    return oid, d.end(oid)


def server_rels(fake, state="confirmed"):
    return sorted(o["rel_path"] for o in fake.objects.values() if o["state"] == state)


# ---------------------------------------------------------------- the user path

def test_full_path_m1_m2_calls_m3_restore_and_back_to_m1(rig, tmp_path):
    make_project(rig.root)
    before = tree(rig.root)
    d = rig.start()

    # step 2: the dry run of M1 -> M2 (real preflight numbers, nothing sent)
    dry = d.answer(d.op("start", project=PID, root=str(rig.root), slug="orbit", target="m2", dry_run=True), "dry_run")
    assert dry["files"] == len(OWN) + len(PACENOTE) and dry["synced_folders"] == []
    assert sorted(x["rule"] for x in dry["excluded"]) == ["*.log", "node_modules/"]
    assert dry["recording_bytes"] == len(PACENOTE[RECORDING]) and dry["remove_files"] == len(PACENOTE)
    assert rig.fake.objects == {}

    # the real move: progress, then the mode handshake, then done
    oid, end = migrate(rig, d)
    assert end["state"] == "done", end
    assert any(e["event"] == "progress" and e.get("id") == oid for e in d.events)
    assert rig.fake.storage_modes[PID]["mode"] == "m2"
    rels = server_rels(rig.fake)
    assert "Budget/plan.csv" in rels and TRANSCRIPT in rels and AR.archive_rel(CALL, STEM) in rels
    assert not any(r.endswith((".log", "index.js", ".voices.json", ".speakers.json", ".tips.jsonl")) for r in rels)
    assert tree(rig.root) == before                          # nothing removed before the person confirms

    # local delete: nothing goes before the backup copy; then exactly the Pacenote files go
    plan = d.answer(d.op("delete_plan", project=PID, root=str(rig.root)), "delete_plan")
    assert plan["plan_id"] and plan["now_files"] == 0 and plan["waiting"] == plan["files"] > 0
    rig.fake.backup_all()
    wrong = d.answer(d.op("delete_apply", project=PID, root=str(rig.root), plan_id="0" * 64), "deleted")
    none = d.answer(d.op("delete_apply", project=PID, root=str(rig.root)), "deleted")
    assert (wrong["status"], wrong["files"], none["status"], none["files"]) == ("plan_changed", 0, "not_confirmed", 0)
    assert tree(rig.root) == before                           # no confirmation, no delete
    for o in rig.fake.objects.values():
        o["backup_verified_at"] = None                        # back to "the backup copy has not run yet"
    res = d.answer(d.op("delete_apply", project=PID, root=str(rig.root), plan_id=plan["plan_id"]), "deleted")
    assert res["files"] == 0 and tree(rig.root) == before
    rig.fake.backup_all()
    res = d.answer(d.op("delete_apply", project=PID, root=str(rig.root), plan_id=plan["plan_id"]), "deleted")
    assert res["files"] > 0 and res["bytes"] > 0
    now = tree(rig.root)
    for rel, data in {**OWN, **EXCLUDED, **VOICE}.items():
        assert now[rel] == data                               # own, excluded and the voice print stay byte for byte
    assert now[SPEAKERS] == PACENOTE[SPEAKERS]                # the voice store is not proven: the vectors stay
    for rel in (TRANSCRIPT, NOTES, TIPS, RECORDING, REC_META, "live/lessons.md"):
        assert rel not in now

    # a call in M2: written into the workspace, uploaded after the call, the call wiped, pending 0 reported
    wsdir = rig.support / "workspace" / "orbit"
    ws = Workspace(wsdir.parent)
    call2 = "live/2026-11-12-weekly-sync"
    stem2 = "2026-11-12-1430-weekly-sync"
    call2_id = rig.fake.add_call(PID)
    for rel, data in {call2 + "/" + stem2 + ".md": b"[00:00:02] Mike (en): second call\n",
                      call2 + "/.work/" + stem2 + ".sync.json": json.dumps({"callID": call2_id}).encode(),
                      call2 + "/.work/" + stem2 + ".tips.jsonl": b"{}\n"}.items():
        ws.mark_pending("orbit/" + rel, call=stem2)
        ws.write_bytes("orbit/" + rel, data)
    rig.http.down = True                                      # offline: everything stays pending, the worker lives
    pend = d.answer(d.op("upload_pending", project=PID, workspace=str(wsdir)), "pending")
    assert pend["files"] == 3 and pend["confirmed"] == 0 and pend["reported"] is False and pend["oldest"]
    assert d.wait(lambda e: e["event"] == "error" and e.get("code") == "offline")
    assert all(e["state"] == "pending" for e in ws.entries().values())
    rig.http.down = False                                     # the network is back: the next pass confirms all
    pend = d.answer(d.op("upload_pending", project=PID, workspace=str(wsdir)), "pending")
    assert pend["files"] == 0 and pend["confirmed"] == 3 and pend["reported"] is True
    assert rig.fake.pending_reports[-1][1]["files"] == 0
    assert ws.entries() == {}                                 # every file of the call confirmed: the call is wiped
    assert call2 + "/" + stem2 + ".md" in server_rels(rig.fake)

    # M2 -> M3: the copy comes down, read-only
    sp = d.answer(d.op("switch_plan", project=PID, root=str(rig.root), **{"from": "m2", "to": "m3"}), "switch_plan")
    assert sp["files"] > 0 and sp["blockers"] == []
    sid = d.op("switch", project=PID, root=str(rig.root), plan_id=sp["plan_id"], **{"from": "m2", "to": "m3"})
    end = d.end(sid)
    assert end["state"] == "done" and end["mode"] == "m3", end
    assert rig.fake.storage_modes[PID]["mode"] == "m3"
    now = tree(rig.root)
    for rel in (TRANSCRIPT, NOTES, TIPS, RECORDING, REC_META, "live/lessons.md"):
        assert now[rel] == PACENOTE[rel]
    assert now[call2 + "/" + stem2 + ".md"] == b"[00:00:02] Mike (en): second call\n"
    assert not os.stat(rig.root / TRANSCRIPT).st_mode & stat.S_IWUSR

    # a copy file changed outside Pacenote: restored from the server, the edit kept aside
    os.chmod(rig.root / NOTES, 0o644)
    (rig.root / NOTES).write_bytes(b"# edited in another app\n")
    write(rig.root, {"Budget/forecast.csv": b"q1,q2\n"})      # a new own file in M3 goes up
    m = d.answer(d.op("mirror_check", project=PID, root=str(rig.root)), "mirror")
    assert m["restored"] == [NOTES] and m["overwritten"][0]["rel"] == NOTES
    assert Path(m["overwritten"][0]["aside"]).read_bytes() == b"# edited in another app\n"
    assert str(rig.support / "sx3" / "overwritten" / PID) in m["overwritten"][0]["aside"]
    assert (rig.root / NOTES).read_bytes() == PACENOTE[NOTES]
    assert "Budget/forecast.csv" in m["own_new"] and "Budget/forecast.csv" in server_rels(rig.fake)
    assert d.wait(lambda e: e["event"] == "restored" and e.get("rel") == NOTES)

    # M3 -> M1: everything back on the Mac, the server delete only after the mode ack
    sp = d.answer(d.op("switch_plan", project=PID, root=str(rig.root), **{"from": "m3", "to": "m1"}), "switch_plan")
    assert sp["blockers"] == [], sp
    d.auto_ack = False
    sid = d.op("switch", project=PID, root=str(rig.root), plan_id=sp["plan_id"], **{"from": "m3", "to": "m1"})
    mode = d.wait(lambda e: e["event"] == "mode" and e["mode"] == "m1")
    time.sleep(0.5)
    assert rig.fake.deletes == []                             # nothing deleted while the app has not acked
    d.send({"op": "mode_ack", "project": PID, "mode": "m1", "ok": True})
    end = d.end(sid)
    assert end["state"] == "done" and end["mode"] == "m1", end
    assert d.deletes_at_mode[-1] == [] and mode
    assert server_rels(rig.fake) == []                        # every object of the person is deleted on the server
    final = tree(rig.root)
    for rel, data in {**OWN, **EXCLUDED, **VOICE, **PACENOTE}.items():
        assert final[rel] == data, rel
    assert final["Budget/forecast.csv"] == b"q1,q2\n"
    assert final[call2 + "/" + stem2 + ".md"] == b"[00:00:02] Mike (en): second call\n"
    assert os.stat(rig.root / TRANSCRIPT).st_mode & stat.S_IWUSR   # the person's files again
    assert (rig.support / "sx3" / PID / "migration.json").exists() is False
    n = len(rig.fake.objects)
    m = d.answer(d.op("mirror_check", project=PID, root=str(rig.root)), "mirror")   # queued after the M1 switch
    assert m["status"] == "refused" and m["own_new"] == [] and len(rig.fake.objects) == n


def test_a_401_asks_for_a_token_and_the_op_runs_again(rig):
    make_project(rig.root)
    d = rig.start(token="TEST-ONLY-expired")
    oid = d.op("start", project=PID, root=str(rig.root), slug="orbit", target="m2", dry_run=False)
    d.wait(lambda e: e["event"] == "need_token")
    d.send({"op": "token", "token": TOKEN})
    end = d.end(oid)
    assert end["state"] == "done", end


def test_sx3_not_enabled_is_an_error_event_and_the_worker_keeps_running(rig):
    make_project(rig.root)
    d = rig.start()
    rig.fake.not_enabled = True
    oid = d.op("start", project=PID, root=str(rig.root), slug="orbit", target="m2", dry_run=False)
    e = d.wait(lambda e: e["event"] == "error" and e.get("id") == oid)
    assert e["code"] == "sx3_not_enabled"
    assert d.end(oid)["reason"] == "sx3_not_enabled"
    rig.fake.not_enabled = False
    dry = d.answer(d.op("start", project=PID, root=str(rig.root), target="m2", dry_run=True), "dry_run")
    assert dry["files"] > 0


def test_unknown_lines_and_ops_never_stop_the_worker(rig):
    make_project(rig.root)
    d = rig.start()
    d.p.stdin.write("not json\n")
    d.p.stdin.flush()
    oid = d.op("no_such_op")
    assert d.wait(lambda e: e["event"] == "error" and e.get("id") == oid)["code"] == "unknown_op"
    assert d.answer(d.op("start", project=PID, root=str(rig.root), dry_run=True), "dry_run")["files"] > 0


# ---------------------------------------------------------------- kills

def _is(method, part):
    return lambda m, p: m == method and part in p


@pytest.mark.parametrize("nth", [1, 3, 6])
def test_kill_during_the_upload_resumes_with_one_object_per_path(rig, nth):
    make_project(rig.root)
    before = tree(rig.root)
    seen = {"n": 0}

    def nth_confirm(m, p):
        if m == "POST" and p.endswith("/confirm"):
            seen["n"] += 1
            return seen["n"] == nth
        return False
    rig.http.hold(nth_confirm)
    d = rig.start()
    d.op("start", project=PID, root=str(rig.root), slug="orbit", target="m2", dry_run=False)
    assert rig.http.reached.wait(60)
    d.kill()
    rig.http.release()                                        # the server takes the confirm the worker never saw
    time.sleep(0.3)
    d2 = rig.start()
    oid, end = migrate(rig, d2)
    assert end["state"] == "done", end
    cur = [o for o in rig.fake.objects.values() if rig.fake.current.get(rig.fake._path_of(o)) == o["object_id"]]
    assert len(cur) == len({o["rel_path"] for o in cur}) and len(cur) == len(server_rels(rig.fake))
    assert tree(rig.root) == before


def test_kill_while_the_mode_waits_for_its_ack_resumes_and_flips(rig):
    make_project(rig.root)
    d = rig.start(auto_ack=False)
    d.op("start", project=PID, root=str(rig.root), slug="orbit", target="m2", dry_run=False)
    d.wait(lambda e: e["event"] == "mode")
    d.kill()                                                  # the app never acked: it still says M1
    d2 = rig.start()
    _oid, end = migrate(rig, d2)
    assert end["state"] == "done"


def test_kill_before_the_m1_ack_deletes_nothing_and_resumes(rig):
    make_project(rig.root)
    d = rig.start()
    _oid, end = migrate(rig, d, target="m3")
    assert end["state"] == "done"
    n_objects = len(server_rels(rig.fake))
    sp = d.answer(d.op("switch_plan", project=PID, root=str(rig.root),
                       **{"from": "m3", "to": "m1"}), "switch_plan")
    d.auto_ack = False
    d.op("switch", project=PID, root=str(rig.root),
         plan_id=sp["plan_id"], **{"from": "m3", "to": "m1"})
    d.wait(lambda e: e["event"] == "mode" and e["mode"] == "m1")
    d.kill()
    assert rig.fake.deletes == [] and len(server_rels(rig.fake)) == n_objects
    d2 = rig.start()                                          # the app still says M3 and sends the switch again
    sid = d2.op("switch", project=PID, root=str(rig.root),
                plan_id=sp["plan_id"], **{"from": "m3", "to": "m1"})
    end = d2.end(sid)
    assert end["state"] == "done", end
    assert d2.deletes_at_mode[-1] == [] and server_rels(rig.fake) == []


def test_kill_after_the_m1_ack_finishes_the_server_delete_on_resume(rig):
    make_project(rig.root)
    before = tree(rig.root)
    d = rig.start()
    _oid, end = migrate(rig, d, target="m3")
    sp = d.answer(d.op("switch_plan", project=PID, root=str(rig.root),
                       **{"from": "m3", "to": "m1"}), "switch_plan")
    rig.http.hold(_is("DELETE", "/v1/objects/"))
    d.op("switch", project=PID, root=str(rig.root),
         plan_id=sp["plan_id"], **{"from": "m3", "to": "m1"})
    assert rig.http.reached.wait(60)
    d.kill()
    rig.http.release()
    time.sleep(0.3)
    d2 = rig.start()                                          # the app acked M1: it sends the switch from m1
    sid = d2.op("switch", project=PID, root=str(rig.root),
                **{"from": "m1", "to": "m1"})
    end = d2.end(sid)
    assert end["state"] == "done", end
    assert server_rels(rig.fake) == []
    after = tree(rig.root)
    assert {r: after[r] for r in before} == before
    twin = CALL + "/.work/" + STEM + ".speakers (from server).json"
    assert set(after) - set(before) == {twin} and b"vector" not in after[twin]   # the archive's copy lands beside it


def test_kill_during_the_m3_copy_download_resumes(rig):
    make_project(rig.root)
    d = rig.start()
    _oid, end = migrate(rig, d)
    rig.fake.backup_all()
    plan = d.answer(d.op("delete_plan", project=PID, root=str(rig.root)), "delete_plan")
    assert d.answer(d.op("delete_apply", project=PID, root=str(rig.root), plan_id=plan["plan_id"]),
                    "deleted")["files"] > 0
    sp = d.answer(d.op("switch_plan", project=PID, root=str(rig.root), **{"from": "m2", "to": "m3"}), "switch_plan")
    seen = {"n": 0}

    def second_download(m, p):
        if m == "POST" and p.endswith("/download"):
            seen["n"] += 1
            return seen["n"] == 2
        return False
    rig.http.hold(second_download)
    d.op("switch", project=PID, root=str(rig.root), plan_id=sp["plan_id"], **{"from": "m2", "to": "m3"})
    assert rig.http.reached.wait(60)
    d.kill()
    rig.http.release()
    assert rig.fake.storage_modes[PID]["mode"] == "m2"        # still M2: the flip is the last step
    d2 = rig.start()
    sid = d2.op("switch", project=PID, root=str(rig.root), plan_id=sp["plan_id"], **{"from": "m2", "to": "m3"})
    end = d2.end(sid)
    assert end["state"] == "done", end
    for rel in (TRANSCRIPT, NOTES, TIPS, RECORDING):
        assert (rig.root / rel).read_bytes() == PACENOTE[rel]


# ---------------------------------------------------------------- the advisor's review: tokens, modes, the workspace

def test_a_token_that_expires_while_the_read_back_runs_is_renewed_and_the_move_flips(rig):
    make_project(rig.root)
    rig.fake.verify_later = True                              # the read-back job runs every 10 minutes
    d = rig.start()
    oid = d.op("start", project=PID, root=str(rig.root), slug="orbit", target="m2", dry_run=False)
    d.wait(lambda e: e.get("id") == oid and e.get("reason") == "finishing")
    rig.fake.token = "TEST-ONLY-rotated"                      # the 15-minute token expired meanwhile
    d.wait(lambda e: e["event"] == "need_token")
    d.send({"op": "token", "token": "TEST-ONLY-rotated"})
    rig.fake.verify_all()
    end = d.end(oid)
    assert end["state"] == "done", end


def test_switch_plan_with_an_expired_token_asks_for_one_instead_of_server_unreadable(rig):
    make_project(rig.root)
    d = rig.start()
    _oid, end = migrate(rig, d)
    rig.fake.token = "TEST-ONLY-rotated"
    oid = d.op("switch_plan", project=PID, root=str(rig.root), **{"from": "m2", "to": "m3"})
    d.wait(lambda e: e["event"] == "need_token")
    d.send({"op": "token", "token": "TEST-ONLY-rotated"})
    sp = d.answer(oid, "switch_plan")
    assert sp["blockers"] == [] and sp["files"] > 0


def test_delete_and_mirror_refuse_while_no_mode_was_acked(rig):
    make_project(rig.root)
    d = rig.start()
    plan = d.answer(d.op("delete_plan", project=PID, root=str(rig.root)), "delete_plan")
    assert plan["blockers"] == ["mode_unknown"] and plan["plan_id"] is None
    m = d.answer(d.op("mirror_check", project=PID, root=str(rig.root)), "mirror")
    assert (m["status"], m["reason"]) == ("refused", "mode_unknown") and rig.fake.objects == {}


def test_kill_at_the_confirm_of_upload_pending_resumes_with_one_object(rig):
    make_project(rig.root)
    d = rig.start()
    _oid, end = migrate(rig, d)
    wsdir = rig.support / "workspace" / "orbit"
    ws = Workspace(wsdir.parent)
    rel = "orbit/live/2026-11-12-weekly-sync/2026-11-12-1430-weekly-sync.md"
    ws.mark_pending(rel, call="2026-11-12-1430-weekly-sync")
    ws.write_bytes(rel, b"[00:00:02] Mike (en): second call\n")
    write(wsdir, {"live/2026-11-12-weekly-sync/.work/2026-11-12-1430-weekly-sync.sync.json":
                  json.dumps({"callID": rig.fake.add_call(PID)}).encode()})   # the call sync's record
    rig.http.hold(lambda m, p: m == "POST" and p.endswith("/confirm"))
    d.op("upload_pending", project=PID, workspace=str(wsdir))
    assert rig.http.reached.wait(60)
    d.kill()
    rig.http.release()
    time.sleep(0.3)
    d2 = rig.start()
    pend = d2.answer(d2.op("upload_pending", project=PID, workspace=str(wsdir)), "pending")
    assert pend["files"] == 0 and pend["confirmed"] == 1
    same = [o for o in rig.fake.objects.values() if o["rel_path"] == rel[len("orbit/"):]]
    assert len(same) == 1 and same[0]["state"] == "confirmed"


def test_a_workspace_outside_the_support_folder_is_refused(rig, tmp_path):
    d = rig.start()
    oid = d.op("upload_pending", project=PID, workspace=str(rig.support / "workspace"))
    assert d.wait(lambda e: e["event"] == "error" and e.get("id") == oid)["code"] == "bad_op"
    oid = d.op("upload_pending", project=PID, workspace=str(tmp_path / "elsewhere" / "orbit"))
    assert d.wait(lambda e: e["event"] == "error" and e.get("id") == oid)["code"] == "bad_op"


# ---------------------------------------------------------------- QA live (0.36.1): there, back, and there again

@pytest.mark.parametrize("target", ["m2", "m3"])
def test_a_project_that_came_back_from_the_server_moves_there_again(rig, target):
    """The way back leaves the server's speakers file beside the original (it lacks the voice vectors). That copy is in no
    archive, so the next move waited for it for ever and ended as `incomplete`."""
    make_project(rig.root)
    d = rig.start()
    _oid, end = migrate(rig, d, target="m3")
    assert end["state"] == "done", end
    sp = d.answer(d.op("switch_plan", project=PID, root=str(rig.root), **{"from": "m3", "to": "m1"}), "switch_plan")
    end = d.end(d.op("switch", project=PID, root=str(rig.root), plan_id=sp["plan_id"], **{"from": "m3", "to": "m1"}))
    assert end["state"] == "done", end
    twin = CALL + "/.work/" + STEM + ".speakers (from server).json"
    kept = tree(rig.root)
    assert twin in kept
    _oid, end = migrate(rig, d, target=target)
    assert end["state"] == "done", end
    assert tree(rig.root) == kept                             # the copy stays on this computer, and so does everything
    assert not any("from server" in r for r in server_rels(rig.fake))
    assert any(r.endswith(".work.zip") for r in server_rels(rig.fake))
