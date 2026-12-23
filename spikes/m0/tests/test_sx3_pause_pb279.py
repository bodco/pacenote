"""PB-279: the per-call upload (op upload_pending) waits during a call, on battery under 20% and on a metered network.
Host level (conditions callable) and worker level (the pause and resume control ops). Synthetic data only."""
import base64
import io
import json
import uuid

import pytest

from fake_objects_server import TOKEN, FakeHTTP, FakeObjectsServer
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import host as H
from livetips_m0.sx3.transfer import RetryPolicy
from livetips_m0.sx3.worker import Worker
from livetips_m0.sx3.workspace import Workspace

PID = str(uuid.UUID(int=0x1111))
KEY = bytes(range(32))
KEY_B64 = base64.b64encode(KEY).decode()
CALL = "live/2026-11-05-weekly-sync"
STEM = "2026-11-05-1430-weekly-sync"


def _session(tmp_path, fake):
    api = A.SX3Api(fake.api, fake, lambda: TOKEN)
    return H.Session(api, KEY, tmp_path / "support", retry=RetryPolicy(attempts=1, base_delay=0, poll_attempts=2,
                                                                       poll_delay=0), sleep=lambda s: None)


def _call(tmp_path, fake):
    wsroot = tmp_path / "support" / "workspace"
    ws = Workspace(wsroot)
    cid = fake.add_call(PID)
    files = {CALL + "/" + STEM + ".md": b"[00:00:01] Mike (en): hi\n",
             CALL + "/" + STEM + ".notes.md": b"# Notes\n",
             CALL + "/.work/" + STEM + ".sync.json": json.dumps({"callID": cid}).encode(),
             CALL + "/.work/" + STEM + ".tips.jsonl": b"{}\n"}
    for rel, data in files.items():
        ws.mark_pending("orbit/" + rel, call=STEM)
        ws.write_bytes("orbit/" + rel, data)
    return ws, wsroot / "orbit"


def _confirmed(fake):
    return [o for o in fake.objects.values() if o["state"] == "confirmed"]


def test_a_pause_that_starts_mid_pass_starts_no_new_file_and_the_next_pass_sends_the_rest(tmp_path):
    fake = FakeObjectsServer(strict_calls=True)
    s = _session(tmp_path, fake)
    ws, wsdir = _call(tmp_path, fake)
    seen = []

    def conditions():                                          # free for the first file, then a call starts
        seen.append(1)
        return {} if len(seen) == 1 else {"call_active": True}

    r = s.project(PID).upload_pending(wsdir, conditions=conditions)
    assert r["paused"] == "call" and r["stopped"] is None      # an answer, not an error
    assert r["confirmed"] == 1 and r["files"] == 3             # what was confirmed stays; the rest stays pending
    assert len(_confirmed(fake)) == 1 and len(fake.objects) == 1
    assert len(ws.entries()) == 4                              # nothing wiped
    assert (wsdir / CALL / (STEM + ".notes.md")).exists()
    r2 = s.project(PID).upload_pending(wsdir)                  # the pause is over
    assert r2["stopped"] is None and not r2.get("paused") and r2["files"] == 0 and r2["confirmed"] == 3
    assert ws.entries() == {}
    assert sorted(o["kind"] for o in _confirmed(fake)) == ["notes", "transcript", "work_archive"]
    assert len(fake.objects) == 3                              # one object per file


def test_a_pause_before_the_call_archive_starts_no_archive_and_the_next_pass_sends_it(tmp_path):
    fake = FakeObjectsServer(strict_calls=True)
    s = _session(tmp_path, fake)
    ws, wsdir = _call(tmp_path, fake)
    seen = []

    def conditions():                                          # free for both raw files, then the battery drops
        seen.append(1)
        return {} if len(seen) <= 2 else {"on_battery": True, "battery_percent": 10}

    r = s.project(PID).upload_pending(wsdir, conditions=conditions)
    assert r["paused"] == "battery" and r["confirmed"] == 2 and r["stopped"] is None
    assert sorted(o["kind"] for o in fake.objects.values()) == ["notes", "transcript"]       # no work_archive started
    assert len(ws.entries()) == 4 and r["files"] == 2
    r2 = s.project(PID).upload_pending(wsdir)
    assert r2["files"] == 0 and r2["confirmed"] == 2 and ws.entries() == {} and len(fake.objects) == 3


def test_a_unit_that_cleared_meanwhile_does_not_go_on_after_a_pause(tmp_path):
    fake = FakeObjectsServer(strict_calls=True)
    s = _session(tmp_path, fake)
    ws, wsdir = _call(tmp_path, fake)
    seen = []

    def conditions():                                          # two raw files, then one check pauses and the next clears
        seen.append(1)
        return {"call_active": True} if len(seen) == 3 else {}

    r = s.project(PID).upload_pending(wsdir, conditions=conditions)
    assert r["paused"] == "call" and len(fake.objects) == 2


@pytest.mark.parametrize("cond,why", [({"call_active": True}, "call"),
                                      ({"on_battery": True, "battery_percent": 19}, "battery"),
                                      ({"metered": True}, "metered")])
def test_a_pause_from_the_start_uploads_nothing(tmp_path, cond, why):
    fake = FakeObjectsServer(strict_calls=True)
    s = _session(tmp_path, fake)
    ws, wsdir = _call(tmp_path, fake)
    r = s.project(PID).upload_pending(wsdir, conditions=lambda: cond)
    assert r["paused"] == why and r["confirmed"] == 0 and r["files"] == 4 and r["oldest"]
    assert fake.objects == {} and len(ws.entries()) == 4


@pytest.mark.parametrize("cond", [{"on_battery": True, "battery_percent": 20}, {"on_battery": True},
                                  {"on_battery": False, "battery_percent": 3}, {}])
def test_twenty_percent_an_unknown_level_and_power_run(tmp_path, cond):
    fake = FakeObjectsServer(strict_calls=True)
    s = _session(tmp_path, fake)
    ws, wsdir = _call(tmp_path, fake)
    r = s.project(PID).upload_pending(wsdir, conditions=lambda: cond)
    assert not r.get("paused") and r["confirmed"] == 4 and ws.entries() == {}


# ---------------------------------------------------------------- the worker

class Rig:
    def __init__(self, tmp_path):
        self.http = FakeHTTP(FakeObjectsServer(strict_calls=True))
        self.fake = self.http.fake
        self.out = io.StringIO()
        self.support = tmp_path / "support"
        self.support.mkdir(exist_ok=True)
        self.w = Worker(io.StringIO(), self.out, str(self.support))
        assert self.w.hello({"op": "hello", "v": 1, "api": self.http.base, "token": TOKEN, "dedup_key": KEY_B64,
                             "retry": {"attempts": 1, "base_delay": 0, "poll_attempts": 2, "poll_delay": 0}})
        self.n = 0

    def events(self, name=None):
        evs = [json.loads(x) for x in self.out.getvalue().splitlines() if x.strip()]
        return [e for e in evs if name is None or e["event"] == name]

    def upload(self, wsdir):
        self.n += 1
        self.w.run_op({"op": "upload_pending", "id": "u{}".format(self.n), "project": PID, "workspace": str(wsdir)})


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.http.close()


@pytest.mark.parametrize("why", ["call", "battery", "metered"])
def test_the_worker_answers_pending_with_the_reason_and_resumes(tmp_path, rig, why):
    ws, wsdir = _call(tmp_path, rig.fake)
    rig.w._control({"op": "pause", "reason": why})
    rig.upload(wsdir)
    pend = rig.events("pending")[-1]
    assert pend["paused"] == why and pend["confirmed"] == 0 and pend["files"] == 4
    assert rig.events("error") == [] and rig.fake.objects == {}
    rig.w._control({"op": "resume"})
    rig.upload(wsdir)
    pend = rig.events("pending")[-1]
    assert not pend.get("paused") and pend["confirmed"] == 4 and pend["files"] == 0 and ws.entries() == {}


def test_files_confirmed_in_a_paused_pass_still_get_their_graph_in_the_next_pass(tmp_path, rig, monkeypatch):
    ws, wsdir = _call(tmp_path, rig.fake)
    answers = iter([dict(files=3, calls=1, confirmed=1, oldest=None, paused="call"),
                    dict(files=0, calls=0, confirmed=0, oldest=None, stopped=None)])
    monkeypatch.setattr(H.ProjectHost, "upload_pending", lambda self, w: next(answers))
    graphed = []
    monkeypatch.setattr(rig.w, "_graph_after", lambda op, ph: graphed.append(op["id"]))
    rig.upload(wsdir)
    assert graphed == []                                       # nothing uploads during the pause
    rig.upload(wsdir)
    assert graphed == ["u2"]                                   # the owed graph follows once the pause is over


def test_a_stop_during_a_pass_still_ends_it(tmp_path, rig):
    ws, wsdir = _call(tmp_path, rig.fake)
    rig.w._stopping.set()
    rig.upload(wsdir)
    assert rig.events("pending") == [] and rig.events("error") == []     # no normal answer, nothing started
    assert rig.fake.objects == {} and len(ws.entries()) == 4
