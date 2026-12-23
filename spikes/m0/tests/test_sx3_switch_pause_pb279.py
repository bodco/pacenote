"""PB-279: a switch between storage modes waits during a call, on battery under 20% and on a metered network.
It waits between objects (before a download, before a local removal), never inside one, and goes on after the pause.
Switcher level (the `before_object` gate) and worker level (op `switch`: the same events as op `start`). Synthetic data."""
import threading
from types import SimpleNamespace

import pytest

from livetips_m0.sx3 import migrate as M
from livetips_m0.sx3 import switch as S
from livetips_m0.sx3 import worker as W
from test_sx3_pause_pb279 import Rig, rig  # noqa: F401  (the fixture)
from test_sx3_switch import m3_world, own_intact, pacenote_expected, switcher, world


class Stop(Exception):                                   # like the worker's _Stopping: an Exception, not a BaseException
    pass


class Gate:
    """A pause that starts before object number `after` + 1: `look` sees the state while it holds, then it lifts."""

    def __init__(self, after, look, raise_on_wait=None):
        self.n, self.after, self.look, self.waits, self.raise_on_wait = 0, after, look, [], raise_on_wait

    def __call__(self):
        self.n += 1
        if self.n != self.after + 1:
            return False
        self.waits.append(self.look())
        if self.raise_on_wait:
            raise self.raise_on_wait
        return True


def _snap(w):
    return dict(downloads=len(w.store.downloads), calls=list(w.host.calls), deleted=list(w.store.deleted),
                present=sum(1 for rel in pacenote_expected(w) if (w.root / rel).exists()))


def test_m2_to_m3_starts_no_download_while_paused(tmp_path):
    w = world(tmp_path)
    sw = switcher(w)
    sw.before_object = g = Gate(1, lambda: _snap(w))
    r = sw.to_copy()
    assert len(g.waits) == 1 and g.waits[0]["downloads"] == 1          # one object fetched, none started in the pause
    assert g.waits[0]["calls"] == []                                   # no flip while paused
    assert r.status == "done" and w.host.calls == ["M3"] and len(w.store.downloads) > 1


@pytest.mark.parametrize("make", [world, m3_world])
def test_to_m1_starts_no_download_and_no_server_delete_while_paused(tmp_path, make):
    w = make(tmp_path)
    base = list(w.host.calls)                                          # m3_world has flipped to M3 already
    sw = switcher(w)
    sw.before_object = g = Gate(1, lambda: _snap(w))
    r = sw.to_local()
    assert len(g.waits) == 1 and g.waits[0]["calls"] == base and g.waits[0]["deleted"] == []
    assert len(w.store.downloads) > g.waits[0]["downloads"]            # the rest came after the pause
    assert r.status == "done" and w.host.mode == "M1" and w.store.deleted
    own_intact(w)


def test_m3_to_m2_removes_no_new_file_while_paused(tmp_path):
    w = m3_world(tmp_path)
    base = list(w.host.calls)
    sw = switcher(w)
    sw.before_object = g = Gate(1, lambda: _snap(w))
    r = sw.to_server()
    total = len(pacenote_expected(w))
    assert len(g.waits) == 1 and g.waits[0]["present"] == total - 1     # one removed before the pause, none during it
    assert g.waits[0]["calls"] == base and g.waits[0]["deleted"] == []
    assert r.status == "done" and w.host.mode == "M2" and w.store.deleted == []
    own_intact(w)


def test_m3_to_m2_trusts_no_old_server_fact_after_a_pause(tmp_path):
    w = m3_world(tmp_path)

    def server_drops_confirmation():                                    # while the pause lasts the server loses it
        for o in w.store.objs.values():
            o["confirmed"] = False
        return _snap(w)
    sw = switcher(w)
    sw.before_object = g = Gate(1, server_drops_confirmation)
    r = sw.to_server()
    expected = pacenote_expected(w)
    assert len(g.waits) == 1
    assert r.status == "blocked" and w.host.mode == "M3"               # not flipped, nothing more removed
    assert sum(1 for rel in expected if (w.root / rel).exists()) == len(expected) - 1
    assert w.store.deleted == []
    own_intact(w)


@pytest.mark.parametrize("make", [world, m3_world])
def test_a_stop_while_paused_leaves_the_switch_resumable(tmp_path, make):
    w = make(tmp_path)
    to_m3 = make is world
    sw = switcher(w)
    sw.before_object = g = Gate(1, lambda: _snap(w), raise_on_wait=Stop("stop"))
    with pytest.raises(Stop):
        sw.to_copy() if to_m3 else sw.to_server()
    assert len(g.waits) == 1
    assert w.store.deleted == [] and (w.host.calls == [] if to_m3 else w.host.mode == "M3")
    again = switcher(w)                                                 # a fresh run finishes it, as after a kill
    r = again.to_copy() if to_m3 else again.to_server()
    assert r.status == "done" and w.host.mode == ("M3" if to_m3 else "M2")
    own_intact(w)


def test_the_host_hands_the_gate_to_the_switcher(tmp_path):
    from livetips_m0.sx3 import host as H
    ph = H.ProjectHost.__new__(H.ProjectHost)
    root = tmp_path / "project"
    root.mkdir()
    ph.project_id, ph.base = "p1", tmp_path / "base"
    ph._need_root = lambda: root
    ph.manifest = lambda name: M.MigrationManifest(tmp_path / "state" / name, project_root=root)
    for n in ("hmac_file", "set_mode", "status", "inventory", "is_cloud_synced", "voice_store_has", "unpack",
              "pending_here", "restore_graph"):
        setattr(ph, n, None)
    gate = lambda: False  # noqa: E731
    assert ph.switcher("M2", before_object=gate).before_object is gate
    assert ph.switcher("M2").before_object is None


# ---------------------------------------------------------------- the worker

def _switch_rig(monkeypatch, steps):
    """A worker whose op `switch` runs a fake Switcher that calls its gate `steps` times."""
    ran = []

    class FakeSw:
        before_object = None

        def _sw(self):
            return {}

        def to_copy(self):
            for _ in range(steps):
                ran.append(self.before_object() if self.before_object else None)
            return SimpleNamespace(status="done", reason=None, blockers=[], written=[], removed=[], expired=[],
                                   conflicts=[], failed=[], kept={}, aside={}, deleted_on_server=[])
    fake = FakeSw()

    def switcher_of(frm, on_download=None, before_object=None):
        fake.before_object = before_object
        return fake
    ph = SimpleNamespace(project_id="p1", switcher=switcher_of)
    plan = SimpleNamespace(count=2, size=2, blockers=[])
    monkeypatch.setattr(W.Worker, "_switch_plan", lambda self, op: (ph, fake, S.M2, S.M3, plan))
    monkeypatch.setattr(W.Worker, "_plan_id", staticmethod(lambda p: "x"))
    return ran


def _states(rig):
    return [(e["state"], e.get("reason")) for e in rig.events("state")]


def _op():
    return {"op": "switch", "id": "s1", "project": "p1", "from": "m2", "to": "m3", "plan_id": "x"}


@pytest.mark.parametrize("why", ["call", "battery", "metered"])
def test_the_worker_pauses_a_switch_with_the_reason_and_goes_on_after_resume(rig, monkeypatch, why):
    ran = _switch_rig(monkeypatch, 2)
    rig.w._control({"op": "pause", "reason": why})
    t = threading.Timer(0.3, lambda: rig.w._control({"op": "resume"}))
    t.start()
    rig.w.run_op(_op())
    t.join()
    assert ran == [True, False]                                          # waited once, then nothing paused
    assert _states(rig) == [("running", None), ("paused", why), ("running", None), ("done", None)]
    assert rig.events("error") == []


def test_the_worker_gate_does_not_wait_when_nothing_pauses(rig, monkeypatch):
    ran = _switch_rig(monkeypatch, 3)
    rig.w.run_op(_op())
    assert ran == [False, False, False]
    assert _states(rig) == [("running", None), ("done", None)]


def test_a_stop_while_a_switch_waits_ends_it_without_an_answer(rig, monkeypatch):
    _switch_rig(monkeypatch, 2)
    rig.w._control({"op": "pause", "reason": "call"})
    t = threading.Timer(0.3, lambda: rig.w._control({"op": "stop"}))
    t.start()
    rig.w.run_op(_op())
    t.join()
    st = _states(rig)
    assert ("paused", "call") in st and not any(s[0] in ("done", "failed") for s in st)
