"""PB-438 (part 2): a move to the server registers the project's calls that have no server row first.

Found live by QA on 27.12: with Sync to Pacenote server off (the default) the project's calls had no row on the server,
the move never sent them (the launch sweep takes 30 days), so every call file stayed `call_not_synced` and the move
stopped "incomplete" at once, also after Continue. Here the call sync of the core (Windows) registers them, in order and
whatever their age, before the files go; a call kept here (Don't sync) is never sent and is named; a call that cannot be
registered is named with its reason and Continue tries only it again.

Two fakes: the call routes of the server (`CallServer`, PUT /v1/calls/{client id} makes the row in the objects fake)
and the objects server of int-F (`strict_calls`: a call kind needs the server id of its call). Synthetic data only, the
names Mike and Emily."""
import json
import time
from pathlib import Path

import test_sx3_int_f as F
from livetips_m0 import call_sync as CS
from livetips_m0.sx3 import move_calls as MC

API = "https://api.pacenote.test"
USER = "a" * 32
PERSONAL = "11111111-1111-1111-1111-111111111111"
SESSION = {"refresh_token": "pnr_0", "email": "mike@example.com", "user_id": USER, "device_id": "b" * 32}
OLD = "live/2026-08-03-orbit-kickoff/2026-08-03-0930-orbit-kickoff.app.md"          # older than the 30-day sweep
KEPT = "live/2026-11-10-orbit-private/2026-11-10-1100-orbit-private.app.md"         # Don't sync this call
KEPT_SYNC = "live/2026-11-10-orbit-private/.work/2026-11-10-1100-orbit-private.app.sync.json"
KEPT_NOTES = "live/2026-11-10-orbit-private/2026-11-10-1100-orbit-private.app.notes.md"
KEPT_WORK = "live/2026-11-10-orbit-private/.work/2026-11-10-1100-orbit-private.app.tips.jsonl"


class CallServer:
    """The server's call routes. A new call row is made in `objects` (the objects fake), so the migration's uploads can
    name it; `refuse` holds stems whose call row the server refuses (422); `offline` drops every request."""

    def __init__(self, objects, pid):
        self.objects, self.pid = objects, pid
        self.requests, self.rows = [], {}
        self.refuse, self.offline, self.n = set(), False, 0

    def __call__(self, method, url, body, headers):
        if self.offline:
            raise CS.Offline("offline")
        path = url[len(API):]
        self.requests.append((method, path))
        if path == "/v1/auth/refresh":
            self.n += 1
            acc = "pna_x{}.sig".format(self.n)
            return 200, json.dumps({"access_token": acc, "refresh_token": "pnr_{}".format(self.n),
                                    "access_expires_in": 900}).encode(), {}
        if path == "/v1/me":
            return 200, json.dumps({"user": {"id": USER, "email": "mike@example.com", "name": "Mike"},
                                    "organizations": [{"id": PERSONAL, "kind": "personal", "name": "Mike"}],
                                    "default_org_id": PERSONAL}).encode(), {}
        if method == "POST" and path == "/v1/projects":
            return 201, json.dumps({"id": self.pid}).encode(), {}
        if method == "PUT" and path.count("/") == 3:                    # the call row
            client = path.rsplit("/", 1)[-1]
            if any(s in client for s in self.refuse):
                return 422, b'{"title":"refused"}', {}
            if client not in self.rows:
                self.rows[client] = self.objects.add_call(self.pid)
            return 200, json.dumps({"id": self.rows[client], "version": "v1"}).encode(), {}
        if method == "PUT":
            rows = json.loads(body.decode()) if body else []
            items = [{"id": r["id"], "rev": 1} for r in rows] if isinstance(rows, list) else []
            return 200, json.dumps({"count": len(items), "items": items}).encode(), {}
        return 404, b"", {}

    def call_puts(self):
        return [p.rsplit("/", 1)[-1] for m, p in self.requests if m == "PUT" and p.count("/") == 3]


def _project(tmp_path, **extra):
    root = tmp_path / "Orbit"
    F._m1_project(root)                                                 # the int-F call, no sync record (Sync off)
    F._write(root, OLD, b"[00:00:01] Mike (en): kickoff\n")
    F._write(root, OLD[:-3] + ".notes.md", b"# Kickoff\n- Emily owns the plan\n")
    F._write(root, KEPT, b"[00:00:01] Emily (en): a private call\n")
    F._write(root, KEPT_NOTES, b"# Private\n")
    F._write(root, KEPT_WORK, b"{}\n")
    F._write(root, KEPT_SYNC, json.dumps({"schema": 1, "skip": True}).encode())
    p = dict({"name": "Orbit", "slug": "orbit", "root": str(root), "serverSync": False}, **extra)
    return root, p


def _setup(tmp_path, **extra):
    objects, s = F._session(tmp_path)
    root, p = _project(tmp_path, **extra)
    calls = CallServer(objects, F.PID)
    api = CS.Api(API, dict(SESSION), calls, "test", time.time())
    return objects, s, root, p, calls, api


def _cw(reg):
    return [{k: w[k] for k in ("call", "why")} for w in reg["waiting"]]


def _snapshot(root: Path):
    return {str(f.relative_to(root)): f.read_bytes() for f in sorted(root.rglob("*")) if f.is_file()
            and not f.name.endswith(".sync.json")}


def test_the_move_registers_every_call_of_the_project_in_order_then_every_file_goes(tmp_path):
    objects, s, root, p, calls, api = _setup(tmp_path)
    before = _snapshot(root)
    seen = []
    reg = MC.register_project(api, tmp_path / "data", p, emit=seen.append)
    assert reg["registered"] == 2 and _cw(reg) == [] and reg["stopped"] is None, reg
    assert reg["kept"] == ["2026-11-10-orbit-private"]                  # Don't sync: never sent, named
    puts = calls.call_puts()
    assert len(puts) == 2 and "2026-08-03-0930" in puts[0] and F.STEM in puts[1]   # oldest first, any age
    assert not any("orbit-private" in c for c in puts)
    assert seen[0] == {"event": "register_progress", "done": 0, "total": 2}
    assert seen[-1] == {"event": "register_progress", "done": 2, "total": 2}
    m = s.project(F.PID, root).migration()
    r = m.run()
    assert r.status == "done", (r.status, r.reason, r.pending, r.call_not_synced)
    rep = m.report(r)
    assert rep["kept_calls"] == ["2026-11-10-orbit-private"]
    sent = {o["rel_path"] for o in objects.objects.values()}
    assert F.TRANSCRIPT in sent and OLD in sent
    assert not any("orbit-private" in (rel or "") for rel in sent)      # nothing of the kept call, not even its .work
    assert _snapshot(root) == before                                    # no file of the person changed or removed
    man = json.loads((tmp_path / "support" / "sx3" / F.PID / "migration.json").read_text())
    assert not any("orbit-private" in k for k in man["entries"])        # never pending, never confirmed


def test_a_refused_call_waits_named_and_continue_sends_only_that_call(tmp_path):
    objects, s, root, p, calls, api = _setup(tmp_path)
    calls.refuse.add("2026-08-03-0930")
    reg = MC.register_project(api, tmp_path / "data", p)
    assert reg["registered"] == 1 and reg["stopped"] is None            # the next call went on
    assert _cw(reg) == [{"call": "2026-08-03-orbit-kickoff", "why": "refused"}]
    m = s.project(F.PID, root).migration()
    r = m.run()
    assert r.status == "incomplete" and m.report(r)["reason"] == "calls_not_synced"
    assert m.report(r)["calls"] == ["2026-08-03-orbit-kickoff"]          # the window names the call that waits
    calls.refuse.clear()
    calls.requests.clear()
    reg = MC.register_project(api, tmp_path / "data", p)                 # Continue
    assert reg["registered"] == 1 and _cw(reg) == []
    assert len(calls.call_puts()) == 1 and "2026-08-03-0930" in calls.call_puts()[0]   # only the one that waited
    assert m.run().status == "done"


def test_offline_stops_the_pass_and_names_every_call_that_waits(tmp_path):
    objects, s, root, p, calls, api = _setup(tmp_path)
    calls.offline = True
    reg = MC.register_project(api, tmp_path / "data", p)
    assert reg["registered"] == 0 and reg["stopped"] == "offline"
    assert [w["call"] for w in _cw(reg)] == ["2026-08-03-orbit-kickoff", "2026-12-17-weekly-sync"]
    assert {w["why"] for w in _cw(reg)} == {"offline"}


def test_a_live_call_ends_the_pass_and_nothing_is_sent_twice(tmp_path):
    objects, s, root, p, calls, api = _setup(tmp_path)
    state = {"n": 0}

    def conditions():
        state["n"] += 1
        return {"call": state["n"] > 1, "on_battery": False}              # windows_conditions' shape: a call starts
                                                                         # after the first call went

    reg = MC.register_project(api, tmp_path / "data", p, conditions=conditions)
    assert reg["registered"] == 1 and reg["stopped"] == "call"
    assert _cw(reg) == [{"call": "2026-12-17-weekly-sync", "why": "call"}]
    first = calls.call_puts()
    reg = MC.register_project(api, tmp_path / "data", p)                 # after the call
    assert reg["registered"] == 1
    puts = calls.call_puts()
    assert len(puts) == 2 and len(set(puts)) == 2 and puts[0] == first[0]   # each call row once


def test_the_start_step_sends_no_call_while_this_pc_records_one(tmp_path, monkeypatch):
    """Review r1: the step reads this PC through `windows_conditions` (key `call`); during a call nothing is sent, also
    not the transcript being recorded, and the window names each call that waits with `call`."""
    from livetips_m0 import sx3_drive as D
    root, p = _project(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    asked = []
    monkeypatch.setattr(D, "context", lambda api, d, slug, register=True: (p, {}, "", "proj-1"))
    monkeypatch.setattr(D, "drive", lambda *a, **k: [{"state": "incomplete", "reason": "calls_not_synced"}])
    monkeypatch.setattr(CS, "sync_call", lambda t, *a, **k: asked.append(t) or {"outcome": "done"})
    monkeypatch.setattr(D, "_call_running", lambda d: True)                 # the recorder records a call now
    out = D.step(None, {"op": "start", "slug": "orbit", "args": {"to": "server_copy"}}, API, data,
                 conditions=D.windows_conditions(data))
    assert asked == [] and not out["ok"]
    assert out["calls_left"] == [{"call": Path(OLD).name, "why": "call"}, {"call": F.APPSTEM + ".md", "why": "call"}]


def test_a_call_removed_from_the_list_is_kept_here_named_and_the_move_ends_done(tmp_path):
    """Review r1: one rule on both platforms: a hidden call (Remove from this list) with no server row is never sent;
    the migration counts its files as kept here and names it, so the move is not stuck on it."""
    objects, s, root, p, calls, api = _setup(tmp_path)
    old = root / OLD
    for sup in (tmp_path / "data", tmp_path / "support"):                   # the shell's data folder is the worker's
        F._write(sup, "state/hidden-calls.json", json.dumps({"calls": [{"file": str(old)}]}).encode())
    before = _snapshot(root)
    reg = MC.register_project(api, tmp_path / "data", p)
    assert reg["registered"] == 1 and _cw(reg) == []
    assert reg["kept"] == ["2026-08-03-orbit-kickoff", "2026-11-10-orbit-private"]
    assert not any("2026-08-03-0930" in c for c in calls.call_puts())
    m = s.project(F.PID, root).migration()
    r = m.run()
    assert r.status == "done", (r.status, r.reason, r.pending, r.call_not_synced)
    assert "2026-08-03-orbit-kickoff" in m.report(r)["kept_calls"]
    sent = {o["rel_path"] for o in objects.objects.values()}
    assert not any("orbit-kickoff" in (rel or "") for rel in sent) and F.TRANSCRIPT in sent
    assert _snapshot(root) == before


def test_a_call_of_another_account_waits_named_and_the_next_call_still_goes(tmp_path):
    root, p = _project(tmp_path)
    asked = []

    def one(t):
        asked.append(t.name)
        return {"outcome": "other_account"} if "orbit-kickoff" in t.name else {"outcome": "done"}
    reg = MC.register(MC.project_calls(root), one)
    assert _cw(reg) == [{"call": "2026-08-03-orbit-kickoff", "why": "other_account"},
                        {"call": "2026-12-17-weekly-sync", "why": "not_registered"}]   # the fake makes no record
    assert len(asked) == 2 and reg["stopped"] is None


def test_a_lost_record_after_the_answer_lands_on_the_same_row(tmp_path):
    """A quit between the server's answer and the record: the client call id is the same, so the row is the same."""
    objects, s, root, p, calls, api = _setup(tmp_path)
    MC.register_project(api, tmp_path / "data", p)
    rows = dict(calls.rows)
    for t in MC.project_calls(root):
        MC.state_path(t).unlink(missing_ok=True) if "orbit-private" not in str(t) else None
    MC.register_project(api, tmp_path / "data", p)
    assert calls.rows == rows and len(objects.call_rows) == 2


def test_an_unreadable_sync_record_is_never_sent_and_the_move_never_ends_done(tmp_path):
    objects, s, root, p, calls, api = _setup(tmp_path)
    F._write(root, F.SYNC, b"{not json")
    reg = MC.register_project(api, tmp_path / "data", p)
    assert {"call": "2026-12-17-weekly-sync", "why": "state_unreadable"} in _cw(reg)
    assert not any(F.STEM in c for c in calls.call_puts())
    m = s.project(F.PID, root).migration()
    r = m.run()
    assert r.status == "incomplete" and "2026-12-17-weekly-sync" in m.report(r)["calls"]
    assert (root / F.SYNC).read_bytes() == b"{not json"                  # never written over


def test_the_usual_sync_still_needs_the_switch_and_the_sample_never_goes(tmp_path):
    objects, s, root, p, calls, api = _setup(tmp_path)
    t = root / F.TRANSCRIPT
    r = CS.sync_call(str(t), p, None, "", data=tmp_path / "data", api=api)
    assert r["outcome"] == "not_syncing" and calls.requests == []       # Sync off and no move: nothing
    sample = dict(p, sample=True, **CS.SAMPLE)
    r = CS.sync_call(str(t), sample, None, "", data=tmp_path / "data", api=api, register=True)
    assert r["outcome"] == "not_syncing" and calls.requests == []
    assert p["serverSync"] is False                                     # the switch is never changed by the move


def test_project_calls_takes_this_project_only_oldest_first(tmp_path):
    root, _ = _project(tmp_path)
    other = tmp_path / "Other"
    F._write(other, "live/2026-01-01-x/2026-01-01-0900-x.app.md", b"x\n")
    F._write(root, "live/renamed-folder/2026-02-01-0900-y.app.md", b"y\n")   # not a call folder of the layout
    F._write(root, "live/2026-12-17-weekly-sync/prep-2026-12-17-1354-weekly-sync.sheet.md", b"p\n")
    names = [t.name for t in MC.project_calls(root)]
    assert names == ["2026-08-03-0930-orbit-kickoff.app.md", "2026-11-10-1100-orbit-private.app.md",
                     F.APPSTEM + ".md"]


def _many_calls(root, n):
    for i in range(n):
        d = "2026-09-%02d" % (1 + i % 28)
        slug = "call-%d" % i
        stem = "%s-%04d-%s" % (d, 1000 + i, slug)
        folder = "live/%s-%s/" % (d, slug)
        F._write(root, folder + stem + ".app.md", b"[00:00:01] Mike (en): hi\n")
        F._write(root, folder + stem + ".app.notes.md", b"# Notes\n")
        F._write(root, folder + ".work/" + stem + ".app.tips.jsonl", b"{}\n")


def test_one_scan_reads_the_project_calls_once_whatever_the_number_of_files(tmp_path, monkeypatch):
    """Review r3 blocker 2: the kept-here check walked the whole live/ folder again for every file of the inventory
    (quadratic: 80 s per scan for 300 calls). One scan lists the project's calls once; the next scan lists them again,
    so a record changed during a pause is seen."""
    objects, s, root, p, calls, api = _setup(tmp_path)
    _many_calls(root, 40)
    walks = []
    real = MC.project_calls
    monkeypatch.setattr(MC, "project_calls", lambda r: walks.append(1) or real(r))
    m = s.project(F.PID, root).migration()
    m._scan()
    assert len(walks) == 1, len(walks)
    assert m.kept_calls() == ["2026-11-10-orbit-private"]
    F._write(root, "live/2026-09-01-call-0/.work/2026-09-01-1000-call-0.app.sync.json",
             json.dumps({"schema": 1, "skip": True}).encode())                 # Don't sync, set during a pause
    m._scan()
    assert len(walks) == 2, len(walks)
    assert m.kept_calls() == ["2026-09-01-call-0", "2026-11-10-orbit-private"]


def test_the_kept_here_verdict_is_the_same_with_one_listing_per_scan(tmp_path):
    """The index gives the same answers as the per-file rule: a kept call folder, a sent one, a hidden one with no row,
    a broken record (fail closed: listed), and a file outside a call folder."""
    root, p = _project(tmp_path)
    old = root / OLD
    broken = "live/2026-10-01-broken/2026-10-01-0900-broken.app.md"
    F._write(root, broken, b"x\n")
    F._write(root, "live/2026-10-01-broken/.work/2026-10-01-0900-broken.app.sync.json", b"{nope")
    k = MC.KeptHere(root, hidden=lambda t: t == old)
    assert k(KEPT) and k(KEPT_NOTES) and k(KEPT_WORK)
    assert k(OLD) and k(OLD[:-3] + ".notes.md")                             # hidden, no row: kept here
    assert not k(F.TRANSCRIPT)
    assert not k(broken)                                                    # unreadable record: stays pending
    assert not k("notes/plan.md")
    for rel in (KEPT, KEPT_WORK, OLD, F.TRANSCRIPT, broken, "notes/plan.md"):
        assert k(rel) == MC.kept_here(root, rel, hidden=lambda t: t == old), rel
