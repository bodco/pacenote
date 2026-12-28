"""PB-367: projects kept only on the server (M2) left things behind.

1. A waiting call that was deleted, or moved to another project, kept its pending entries in the workspace manifest for
   good: they held back the switch to M1 (`pending_here`) and a file of it left on the disk could still go up.
2. An edit to a call opened from the server (a restored copy, RemoteOpen) never went up: the call's sync record is inside
   the call's archive, so the edited transcript waited as `call_not_synced` for ever. It now goes as the object's new
   revision, with the call id the server keeps for it.
3. The call's files were wiped as soon as they were confirmed, while the quality run (it starts in the background after
   the call and reads the transcript) had not written `<stem>.quality.json` yet. A recorded call is now wiped only once
   its quality file is confirmed too, and that file goes last. Round 2: the judge writes the quality file again after
   the call (queued, then its result), so the confirmed copy must also be unchanged and final (`quality_final`); after
   `QUALITY_WAIT` a call whose judge never finished, or whose quality file was never written, is let go.

Synthetic data only: the names Mike and Emily, no real address, key or token. Nothing here removes a file the test did
not make in its own temporary folder."""
import json
import shutil
import time
import uuid

from test_sx3_int_f import (FOLDER, NOTES, PID, REC_META, RECORDING, STEM, TRANSCRIPT, _inits, _m2_call, _session,
                            _write, register)
from livetips_m0.sx3 import host as H
from livetips_m0.sx3 import workspace as W
from livetips_m0.sx3.workspace import Workspace

QUALITY = FOLDER + "/.work/" + STEM + ".app.quality.json"
HOLD = FOLDER + "/" + STEM + ".app.notes-owed"


def _rig(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    return fake, s, Workspace(wsroot), wsroot, wsroot / "orbit"


def _remove_call(wsdir):
    """What the app's delete does to the call's files (it moves them to the Trash): the test's own copies go."""
    shutil.rmtree(wsdir / FOLDER)
    for rel in (RECORDING, REC_META):
        (wsdir / rel).unlink()


# ---------------------------------------------------------------- 1. a deleted or moved waiting call


def test_quality_rel_names_only_a_recorded_calls_transcript():
    assert W.quality_rel("orbit/" + TRANSCRIPT) == "orbit/" + QUALITY
    assert W.quality_rel("orbit/live/" + STEM + ".md") == "orbit/live/" + STEM + ".quality.json"
    # the names the Swift CoreChecks (IntC, NotesOwed) give the quality file of their calls
    assert W.quality_rel("orbit/live/2026-12-16-a/a.app.md") == "orbit/live/2026-12-16-a/.work/a.app.quality.json"
    assert W.quality_rel("orbit/live/2026-12-20-sync/sync.app.md") == "orbit/live/2026-12-20-sync/.work/sync.app.quality.json"
    for key in ("open/s1/orbit/" + TRANSCRIPT, ".open/c1/notes.md", "c1", None, "orbit/" + NOTES + "/x", "orbit/a.md",
                "/orbit/" + TRANSCRIPT, "orbit/live/../a.md"):
        assert W.quality_rel(key) is None, key


def test_a_deleted_waiting_call_leaves_no_entries_and_nothing_goes_up(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _m2_call(wsdir)                                                    # no sync record yet: the call waits
    _write(wsdir, NOTES, b"# Weekly sync\n- Emily sends the plan\n")
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    ws.mark_pending("orbit/" + HOLD, call=key)                         # PB-377: its notes were owed
    assert s.project(PID).upload_pending(wsdir)["files"] > 0
    n = len(_inits(fake))
    _remove_call(wsdir)
    r = s.project(PID).upload_pending(wsdir)
    assert ws.entries() == {}, ws.entries()                            # nothing of the call is left in the manifest
    assert r["files"] == 0 and r["waiting"] == 0 and r["not_synced"] == 0, r
    assert len(_inits(fake)) == n                                      # and nothing of it was sent
    p = s.project(PID)
    p.workspace = wsdir
    assert p.pending_here() == []                                      # the switch to M1 is not held back by it


def test_the_apps_refresh_forgets_a_deleted_call(tmp_path):
    """The app's refresh before every pass (WorkspaceService `refresh` calls `clear_stale_holds`) drops it as well, so
    no upload pass for the project is needed."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _m2_call(wsdir)
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    ws.mark_pending("orbit/Budget/plan.csv")                           # not a call: registered, its bytes not written yet
    _remove_call(wsdir)
    ws.clear_stale_holds()
    assert list(ws.entries()) == ["orbit/Budget/plan.csv"]            # only the call's entries went


def test_a_call_moved_to_another_project_leaves_no_entries_and_its_files_stay_where_they_went(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _m2_call(wsdir)
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    other = wsroot / "atlas"
    (other / "live").mkdir(parents=True)
    shutil.move(str(wsdir / FOLDER), str(other / FOLDER))
    (other / "video").mkdir()
    for rel in (RECORDING, REC_META):
        shutil.move(str(wsdir / rel), str(other / rel))
    s.project(PID).upload_pending(wsdir)
    assert not [k for k in ws.entries() if k.startswith("orbit/")]
    assert (other / TRANSCRIPT).is_file() and (other / RECORDING).is_file()
    assert _inits(fake) == []


def test_a_call_with_a_file_still_on_the_disk_keeps_every_entry_and_what_is_left_is_not_sent(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    cid = fake.add_call(PID)
    _m2_call(wsdir, cid)
    _write(wsdir, NOTES, b"# Notes\n")
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    (wsdir / TRANSCRIPT).unlink()                                      # the transcript went, the notes did not
    r = s.project(PID).upload_pending(wsdir)
    assert "orbit/" + NOTES in ws.entries() and (wsdir / NOTES).is_file()   # never dropped while its file is there
    assert W.held_reason(ws.entries()["orbit/" + NOTES]) == "missing"
    assert _inits(fake) == [] and r["waiting"] == 0, r                 # what is left of a gone call is not sent
    assert ws.clear_stale_holds() == []                                # the app's refresh does not let it wait again
    assert not W.is_waiting(ws.entries()["orbit/" + NOTES])
    r = s.project(PID).upload_pending(wsdir)
    assert _inits(fake) == [] and r["waiting"] == 0 and (wsdir / NOTES).is_file(), r


def test_a_call_that_is_there_is_never_forgotten(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _m2_call(wsdir)
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    ws.mark_pending("orbit/" + HOLD, call=key)                         # a pending entry with no bytes: the call is there
    before = set(ws.entries())
    assert ws.forget_gone_calls() == [] and set(ws.entries()) == before


BSTEM = "2026-12-17-1530-weekly-sync"                                 # a second call of the same series folder
B_TRANSCRIPT = FOLDER + "/" + BSTEM + ".app.md"
B_NOTES = FOLDER + "/" + BSTEM + ".app.notes.md"
B_SYNC = FOLDER + "/.work/" + BSTEM + ".app.sync.json"
B_QUALITY = FOLDER + "/.work/" + BSTEM + ".app.quality.json"


def _two_calls(fake, ws, wsdir, register_b=True, under_a=None):
    """Call A waits (no sync record), call B of the same folder is synced; B's quality file (or `under_a`) was
    registered under A's key (the app registers the whole call folder under the call it knows first)."""
    under_a = under_a or B_QUALITY
    key_a, key_b = "orbit/" + TRANSCRIPT, "orbit/" + B_TRANSCRIPT
    _m2_call(wsdir)
    register(ws, wsdir.parent, wsdir / TRANSCRIPT, key_a)
    _write(wsdir, B_TRANSCRIPT, b"[00:00:01] Emily (en): second call\n")
    _write(wsdir, B_NOTES, b"# Notes\n- Mike sends the plan\n")
    _write(wsdir, B_SYNC, json.dumps({"schema": 1, "callID": fake.add_call(PID), "clientCallID": "mac-" + BSTEM}).encode())
    if register_b:
        for rel in (B_TRANSCRIPT, B_NOTES, B_SYNC, B_QUALITY):
            if rel != under_a:
                ws.mark_pending("orbit/" + rel, call=key_b)
    _write(wsdir, B_QUALITY, b'{"local": {}, "judge": {"state": "done"}}')
    ws.mark_pending("orbit/" + under_a, call=key_a)
    return key_a, key_b


def _remove_own_files(wsdir, stem):
    """What the app's delete or move takes: only the files named for the call (CallReassign.belongs)."""
    for p in list((wsdir / FOLDER).rglob("*")) + list((wsdir / "video").glob("*")):
        if p.is_file() and p.name.startswith(stem + "."):
            p.unlink()


def test_a_deleted_call_never_holds_a_file_of_another_call_registered_under_its_key(tmp_path):
    """Review round 1: the gone or left-behind decision is made per file by the call's name, not by the key it is
    registered under. B's quality file under A's key goes to B: it is sent, confirmed and wiped with B; A leaves nothing."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key_a, key_b = _two_calls(fake, ws, wsdir)
    _remove_own_files(wsdir, STEM)                                     # call A is deleted
    r = s.project(PID).upload_pending(wsdir)
    assert not [k for k, e in ws.entries().items() if e.get("call") == key_a], ws.entries()
    assert r["wiped_calls"] == 1 and ws.entries() == {}, (r, ws.entries())   # B went up whole, its quality file too
    assert not (wsdir / B_QUALITY).exists() and not (wsdir / TRANSCRIPT).exists()
    p = s.project(PID)
    p.workspace = wsdir
    assert p.pending_here() == []


def test_a_raw_file_of_another_call_under_a_deleted_calls_key_goes_with_its_own_call(tmp_path):
    """The reviewer's repro: B's notes (a file sent by itself, not in an archive) under A's key."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _two_calls(fake, ws, wsdir, under_a=B_NOTES)
    _remove_own_files(wsdir, STEM)
    r = s.project(PID).upload_pending(wsdir)
    assert r["wiped_calls"] == 1 and ws.entries() == {}, (r, ws.entries())
    notes = [o for o in fake.objects.values() if o.get("rel_path") == B_NOTES]
    assert len(notes) == 1 and notes[0]["state"] == "confirmed", notes


def test_a_server_copy_under_an_upcoming_calls_key_keeps_its_call(tmp_path):
    """Prepared material is downloaded under the upcoming call's key (no transcript yet); a file of it named for an
    earlier call of the series is never given away."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    upcoming = "orbit/" + B_TRANSCRIPT
    assert ws.add_downloaded("orbit/" + NOTES, b"# Notes of the last call\n", "h", "obj-1", call=upcoming)
    ws.clear_stale_holds()
    s.project(PID).upload_pending(wsdir)
    assert ws.entries()["orbit/" + NOTES]["call"] == upcoming and (wsdir / NOTES).is_file()


def test_a_file_of_an_unregistered_call_under_a_deleted_calls_key_is_sent_by_itself(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _two_calls(fake, ws, wsdir, register_b=False)
    _remove_own_files(wsdir, STEM)
    r = s.project(PID).upload_pending(wsdir)
    e = ws.entries()
    assert list(e) == ["orbit/" + B_QUALITY], e                        # A left nothing
    assert e["orbit/" + B_QUALITY]["call"] is None and e["orbit/" + B_QUALITY]["state"] == "confirmed", (r, e)
    assert (wsdir / B_QUALITY).is_file()                               # no call to wipe it with: it stays


def test_the_apps_refresh_gives_the_file_to_its_own_call(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key_a, key_b = _two_calls(fake, ws, wsdir)
    _remove_own_files(wsdir, STEM)
    ws.clear_stale_holds()
    e = ws.entries()
    assert e["orbit/" + B_QUALITY]["call"] == key_b and not [k for k, v in e.items() if v.get("call") == key_a], e
    assert W.foreign_key("orbit/" + NOTES, key_a) is None              # A's own file stays A's
    assert W.foreign_key("orbit/" + FOLDER + "/readme.txt", key_a) is None   # a name of no call stays with A
    assert W.call_key("orbit/" + FOLDER + "/" + STEM + ".app.named.md") == STEM


# ---------------------------------------------------------------- 2. an edit to a call opened from the server


def test_an_edit_to_a_call_opened_from_the_server_goes_up_as_its_new_revision(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    cid = fake.add_call(PID)
    oid = str(uuid.uuid4())
    body = b"[00:00:01] Mike (en): hello\n"
    fake.seed_confirmed(oid, b"sealed", bytes(32), PID, kind="transcript_app", rel_path=TRANSCRIPT, call_id=cid)
    rel = "orbit/" + TRANSCRIPT
    session_key = "open/s1/" + rel                                     # RemoteOpen: one key per opened file
    assert ws.add_downloaded(rel, body, "h-server", oid, call=session_key)
    _write(wsdir, TRANSCRIPT, body + b"[00:00:09] Emily (en): one more line\n")   # the person edits it
    assert ws.wipe_call(session_key)["reclaimed"] == [rel]             # the page closes: the edit is kept, pending
    r = s.project(PID).upload_pending(wsdir)
    assert r["confirmed"] == 1 and r["not_synced"] == 0 and r["files"] == 0, r["items"]
    new =[o for o in fake.objects.values() if o["state"] == "confirmed" and o["object_id"] != oid]
    assert len(new) == 1 and new[0]["replaces"] == oid and new[0]["call_id"] == cid, new
    assert fake.current[(PID, cid, "transcript_app", TRANSCRIPT)] == new[0]["object_id"]
    assert rel not in ws.entries()                                     # confirmed, then wiped with its page's key


def test_an_edit_whose_object_names_no_call_stays_and_is_shown_as_not_synced(tmp_path):
    """The server cannot name the call (no answer, no call id): the edit is never dropped, it stays on this Mac and the
    person sees it among the files not synced (the banner says the files stay on this Mac)."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    rel = "orbit/" + TRANSCRIPT
    assert ws.add_downloaded(rel, b"x\n", "h", str(uuid.uuid4()), call="open/s1/" + rel)   # not on the server
    _write(wsdir, TRANSCRIPT, b"x\n[00:00:02] Mike (en): edited\n")
    ws.wipe_call("open/s1/" + rel)
    r = s.project(PID).upload_pending(wsdir)
    assert r["not_synced"] == 1 and ws.entries()[rel]["state"] == "pending", r
    assert (wsdir / TRANSCRIPT).is_file() and _inits(fake) == []


# ---------------------------------------------------------------- 3. the quality file first


FINAL = json.dumps({"local": {"tips": 3}, "judge": {"state": "done"}}).encode()   # the judge is done with the call
QUEUED = json.dumps({"local": {"tips": 3}, "judge": {"state": "queued"}}).encode()


LINES = b"[00:00:01] Mike (en): hello\n[00:00:04] Emily (en): hi\n"      # a call that was talked: its quality run is due
NO_LINES = b"# Weekly sync\n\nnothing was recorded\n"                      # PB-455: a call with no transcript line


def _confirmed_call(ws, wsdir, key, rels, quality=FINAL, transcript=LINES):
    for rel in rels:
        body = quality if rel == QUALITY else transcript if rel == TRANSCRIPT else ("bytes of " + rel.rsplit("/", 1)[-1] + "\n").encode()
        _write(wsdir, rel, body)
        ws.mark_pending("orbit/" + rel, call=key)
        ws.write_bytes("orbit/" + rel, (wsdir / rel).read_bytes())
        h = ws.entries()["orbit/" + rel]["hmac_plain"]
        assert ws.confirm("orbit/" + rel, h, "obj-" + str(abs(hash(rel)) % 10 ** 8))


def test_a_confirmed_call_is_not_wiped_before_its_quality_file_is_confirmed(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES])
    rep = ws.wipe_call(key)
    assert rep["wiped"] == [] and rep["blocked"] == ["orbit/" + QUALITY], rep
    assert ws.wipe_app_start()["wiped"] == []
    assert (wsdir / TRANSCRIPT).is_file() and (wsdir / NOTES).is_file()
    ws.mark_pending("orbit/" + QUALITY, call=key)                      # written, not confirmed yet
    _write(wsdir, QUALITY, FINAL)
    assert ws.wipe_call(key)["wiped"] == [] and (wsdir / TRANSCRIPT).is_file()
    _confirmed_call(ws, wsdir, key, [QUALITY])
    rep = ws.wipe_call(key)
    assert sorted(rep["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, NOTES, QUALITY)) and ws.entries() == {}
    assert rep["wiped"][-1] == "orbit/" + QUALITY                      # the quality file goes last


def test_pb455_a_call_with_no_transcript_lines_is_let_go_when_every_file_is_confirmed(tmp_path):
    """Review of the merge 28.12: a server-only call with no transcript line gets no quality file (the after-call code
    skips the quality run, PB-172), so its confirmed copy stayed on this PC for QUALITY_WAIT (4 days) and `held_calls`
    did not count it. No quality run is due: it goes at once, at the call's end and at the app start."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES], transcript=NO_LINES)
    rep = ws.wipe_call(key)
    assert sorted(rep["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, NOTES)) and ws.entries() == {}, rep
    assert not (wsdir / TRANSCRIPT).exists()
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES], transcript=NO_LINES)
    assert sorted(ws.wipe_app_start()["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, NOTES))


def test_pb455_a_call_with_lines_still_waits_for_its_quality_file_and_nothing_pending_is_let_go(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES])                # lines: the quality run is due
    rep = ws.wipe_call(key)
    assert rep["wiped"] == [] and rep["blocked"] == ["orbit/" + QUALITY], rep
    # no lines, but the call's quality file is there and pending: it still holds (a file on disk is never skipped)
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT], transcript=NO_LINES)
    ws.mark_pending("orbit/" + QUALITY, call=key)
    _write(wsdir, QUALITY, FINAL)
    assert ws.wipe_call(key)["wiped"] == [] and (wsdir / TRANSCRIPT).is_file()


def test_the_app_start_wipe_keeps_the_quality_file_while_a_file_of_its_call_stays(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES, QUALITY])
    _write(wsdir, NOTES, b"# Notes, changed by another app\n")         # changed behind the manifest: it stays, pending
    rep = ws.wipe_app_start()
    assert rep["reclaimed"] == ["orbit/" + NOTES] and "orbit/" + QUALITY in rep["blocked"], rep
    assert (wsdir / QUALITY).is_file() and ws.entries()["orbit/" + QUALITY]["state"] == "confirmed"


def test_server_copies_are_not_held_by_the_quality_rule(tmp_path):
    """Prepared material and a restored call are only server copies: they never wait for a quality file."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT                                        # the upcoming call's key
    assert ws.add_downloaded("orbit/" + FOLDER + "/brief.md", b"# Brief\n", "h", "obj-1", call=key, now=1.0)
    assert ws.wipe_app_start()["wiped"] == ["orbit/" + FOLDER + "/brief.md"]
    rel = "orbit/" + NOTES
    assert ws.add_downloaded(rel, b"# Notes\n", "h", "obj-2", call="open/s1/" + rel)
    _write(wsdir, NOTES, b"# Notes, edited\n")
    ws.mark_pending(rel, call=key)                                     # the app's register takes the edit for the call
    ws.write_bytes(rel, (wsdir / NOTES).read_bytes())
    assert ws.confirm(rel, ws.entries()[rel]["hmac_plain"], "obj-3")
    assert ws.wipe_call(key)["wiped"] == [rel]


def test_one_m2_call_with_its_quality_file_is_wiped_after_one_pass(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    cid = fake.add_call(PID)
    _m2_call(wsdir, cid)
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["files"] == 0 and r["wiped_calls"] == 0 and (wsdir / TRANSCRIPT).is_file(), r   # no quality file yet
    _write(wsdir, QUALITY, FINAL)                                      # the quality run and the judge wrote it
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["wiped_calls"] == 1 and ws.entries() == {} and not (wsdir / TRANSCRIPT).exists(), r


# ---------------------------------------------------------------- 3b. round 2: the judge writes the quality file again


def test_the_final_rule_is_the_judges_and_the_analytics_rule():
    from livetips_m0 import analytics, quality_judge
    assert tuple(W.JUDGE_FINAL) == tuple(quality_judge.FINAL_STATES)
    for q in ({}, {"local": {}}, {"judge": {"state": "queued"}}, {"judge": {"state": "running"}},
              {"judge": {"state": "done"}}, {"judge": {"state": "expired"}}, {"judge": {"state": "not_eligible"}},
              {"eligibility": {"eligible": False}}, {"eligibility": {"eligible": True}},
              {"eligibility": {"eligible": "false"}}, {"judge": {}, "eligibility": {"eligible": False}},
              {"judge": {"state": "queued"}, "eligibility": {"eligible": False}}):
        assert W.quality_final(q) == analytics.is_final(q), q
    assert not W.quality_final(None) and not W.quality_final([1])


def test_a_quality_file_the_judge_writes_after_its_confirm_keeps_the_call(tmp_path):
    """The failing case of round 1: the quality file was confirmed while the judge had only queued the call, and the
    call was wiped; the judge's result then had no transcript to read and its file no copy on the server."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES, QUALITY], quality=QUEUED)
    rep = ws.wipe_call(key)
    assert rep["wiped"] == [] and rep["blocked"] == ["orbit/" + QUALITY], rep
    assert ws.wipe_app_start()["wiped"] == [] and (wsdir / TRANSCRIPT).is_file()
    _write(wsdir, QUALITY, FINAL + b"\n")                              # the judge's result, after the confirm
    rep = ws.wipe_call(key)
    assert rep["wiped"] == [] and rep["reclaimed"] == ["orbit/" + QUALITY], rep
    assert ws.entries()["orbit/" + QUALITY]["state"] == "pending" and (wsdir / TRANSCRIPT).is_file()
    assert ws.wipe_app_start()["wiped"] == [] and (wsdir / NOTES).is_file()
    ws.write_bytes("orbit/" + QUALITY, (wsdir / QUALITY).read_bytes())
    assert ws.confirm("orbit/" + QUALITY, ws.entries()["orbit/" + QUALITY]["hmac_plain"], "obj-q2")
    rep = ws.wipe_call(key)
    assert sorted(rep["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, NOTES, QUALITY)) and ws.entries() == {}
    assert rep["wiped"][-1] == "orbit/" + QUALITY


def test_the_app_start_wipe_keeps_a_call_whose_quality_file_was_written_again(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES, QUALITY])      # final, confirmed
    _write(wsdir, QUALITY, FINAL + b"\n\n")                            # written again after the confirm
    rep = ws.wipe_app_start()
    assert rep["wiped"] == [] and "orbit/" + QUALITY in rep["reclaimed"], rep
    assert (wsdir / TRANSCRIPT).is_file() and (wsdir / NOTES).is_file()
    assert ws.entries()["orbit/" + QUALITY]["state"] == "pending"


def test_a_call_that_is_not_eligible_goes_at_once(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, QUALITY],
                    quality=json.dumps({"eligibility": {"eligible": False, "why": "short"}}).encode())
    assert sorted(ws.wipe_call(key)["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, QUALITY))


def test_after_the_wait_a_call_whose_judge_never_finished_or_never_wrote_is_let_go(tmp_path):
    late = time.time() + W.QUALITY_WAIT + 60
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, QUALITY], quality=QUEUED)
    assert ws.wipe_call(key, now=time.time() + W.QUALITY_WAIT - 60)["wiped"] == []
    assert sorted(ws.wipe_call(key, now=late)["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, QUALITY))
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT, NOTES])               # the quality run never wrote its file
    assert ws.wipe_app_start()["wiped"] == []
    assert sorted(ws.wipe_app_start(now=late)["wiped"]) == sorted("orbit/" + r for r in (TRANSCRIPT, NOTES))


def test_after_the_wait_a_pending_or_rewritten_quality_file_still_holds(tmp_path):
    late = time.time() + W.QUALITY_WAIT + 60
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _confirmed_call(ws, wsdir, key, [TRANSCRIPT])
    ws.mark_pending("orbit/" + QUALITY, call=key)
    _write(wsdir, QUALITY, FINAL)                                      # written, not confirmed
    assert ws.wipe_call(key, now=late)["wiped"] == [] and ws.wipe_app_start(now=late)["wiped"] == []
    assert ws.wipe_expired(now=late + 30 * 86400)["wiped"] == [] and (wsdir / TRANSCRIPT).is_file()
    ws.write_bytes("orbit/" + QUALITY, QUEUED)
    assert ws.confirm("orbit/" + QUALITY, ws.entries()["orbit/" + QUALITY]["hmac_plain"], "obj-q")
    _write(wsdir, QUALITY, FINAL)                                      # the judge wrote again: its bytes go up first
    assert ws.wipe_call(key, now=late)["wiped"] == [] and ws.wipe_app_start(now=late)["wiped"] == []
    assert (wsdir / TRANSCRIPT).is_file() and ws.entries()["orbit/" + QUALITY]["state"] == "pending"


def test_one_m2_call_waits_for_the_judge_through_the_upload_pass(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    cid = fake.add_call(PID)
    _m2_call(wsdir, cid)
    _write(wsdir, QUALITY, QUEUED)                                     # the quality run wrote it, the judge queued it
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["wiped_calls"] == 0 and (wsdir / TRANSCRIPT).is_file(), r
    assert ws.entries()["orbit/" + QUALITY]["state"] == "confirmed"
    _write(wsdir, QUALITY, FINAL)                                      # the judge's result
    assert ws.wipe_call(key)["reclaimed"] == ["orbit/" + QUALITY]      # the app's wipe of its confirmed calls
    r = s.project(PID).upload_pending(wsdir)
    assert r["wiped_calls"] == 1 and not (wsdir / TRANSCRIPT).exists(), r
