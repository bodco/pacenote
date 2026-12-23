"""PB-122-int-I: fixes from the GUI test of 17.12 on Pacenote Dev 5011, steps 6 and 7 (the engine part).

BUG P: Pacenote's own late writes to `<call>.app.quality.json` and the other service files of a call's `.work/` folder,
made after the copy landed (a judge pass over the calls of the folder), were taken for outside edits in M3: four of them
ended up in the replaced versions at the M2 > M3 switch. They are the app's own bytes now: not restored, nothing saved
aside, no notice. The visible files (transcript, notes, sheet) keep the old rule.
BUG M, N, O and the small ones are Swift (CoreChecks IntI.swift); their engine facts are pinned here: the folder the
app reads for Replaced versions is the engine's, and the engine says nothing of a history file.

Synthetic data only: the names Mike and Emily."""
import json
import os
import re
import stat
from pathlib import Path

from test_sx3_mirror import CALL, NOTES, copy_file, hm, mirror, set_text, world

QUALITY = CALL + "/.work/2026-03-02-1000-kickoff.app.quality.json"
JUDGE = CALL + "/.work/2026-03-02-1000-kickoff.app.judge"
APP = Path(__file__).resolve().parents[3]


def _aside_files(w):
    return [p for p in w.aside.rglob("*") if p.is_file()] if w.aside.exists() else []


def test_a_late_app_write_to_quality_json_is_not_replaced(tmp_path):
    """The failing case on the old code: the file went to the replaced versions and the server's old bytes came back."""
    w = world(tmp_path)
    copy_file(w, QUALITY, b'{"judge": {"state": "queued"}}', member=True)
    assert mirror(w).check().restored == {}
    set_text(w.root / QUALITY, b'{"judge": {"state": "done", "score": 4}}')       # the judge pass writes it late
    res = mirror(w).check()
    assert res.status == "done"
    assert res.restored == {} and res.aside == {} and res.failed == {}
    assert (w.root / QUALITY).read_bytes() == b'{"judge": {"state": "done", "score": 4}}'
    assert _aside_files(w) == [] and w.events.items == []                             # nothing aside, no notice
    assert w.store.downloads == []                                                    # not even a download
    e = w.state.entries()[QUALITY]
    assert e["app_hmac_plain"] == hm(b'{"judge": {"state": "done", "score": 4}}') and e["hmac_plain"] == hm(b'{"judge": {"state": "queued"}}')


def test_the_app_write_is_taken_once_and_a_later_write_again(tmp_path):
    w = world(tmp_path)
    copy_file(w, QUALITY, b"v1", member=True)
    set_text(w.root / QUALITY, b"v2")
    mirror(w).check()
    stamp = w.state.entries()[QUALITY]["app_written_at"]
    w.clock[0] += 60
    res = mirror(w).check()                                     # nothing new: the record is not rewritten
    assert res.restored == {} and w.state.entries()[QUALITY]["app_written_at"] == stamp
    set_text(w.root / QUALITY, b"v3")
    res = mirror(w).check()
    assert res.restored == {} and (w.root / QUALITY).read_bytes() == b"v3" and _aside_files(w) == []
    assert w.state.entries()[QUALITY]["app_hmac_plain"] == hm(b"v3")


def test_every_file_of_the_work_folder_is_the_apps(tmp_path):
    w = world(tmp_path)
    copy_file(w, QUALITY, b"q1", member=True)
    copy_file(w, JUDGE, b"j1", member=True, oid=w.store.add(CALL + "/kickoff.work.zip", b"x", kind="work_archive"))
    set_text(w.root / QUALITY, b"q2")
    set_text(w.root / JUDGE, b"j2")
    res = mirror(w).check()
    assert res.restored == {} and res.aside == {} and _aside_files(w) == []


def test_an_edited_visible_file_is_still_restored_and_saved_aside(tmp_path):
    """The rule for the person's own edits does not change."""
    w = world(tmp_path)
    copy_file(w, NOTES, b"notes by Mike\n")
    copy_file(w, QUALITY, b"q1", member=True)
    set_text(w.root / NOTES, b"notes by Mike, edited by Emily\n")
    set_text(w.root / QUALITY, b"q2")
    res = mirror(w).check()
    assert res.restored == {NOTES: "changed"} and (w.root / NOTES).read_bytes() == b"notes by Mike\n"
    assert len(_aside_files(w)) == 1 and (w.root / QUALITY).read_bytes() == b"q2"


def test_a_deleted_service_file_still_comes_back_from_the_server(tmp_path):
    w = world(tmp_path)
    copy_file(w, QUALITY, b"q1", member=True)
    os.chmod(w.root / QUALITY, stat.S_IREAD | stat.S_IWRITE)    # Windows does not delete a read-only file
    os.unlink(w.root / QUALITY)
    res = mirror(w).check()
    assert res.restored == {QUALITY: "deleted"} and (w.root / QUALITY).read_bytes() == b"q1"


def test_a_file_still_being_written_is_looked_at_again_next_pass(tmp_path):
    w = world(tmp_path)
    copy_file(w, QUALITY, b"q1", member=True)
    set_text(w.root / QUALITY, b"q2 half")
    calls = []
    m = mirror(w)
    orig = m._hash

    def hash_then_write(p):
        h = orig(p)
        if not calls:
            calls.append(1)
            set_text(w.root / QUALITY, b"q2 full and longer")                 # written between the stamp and the end of the pass
        return h

    m._hash = hash_then_write
    m.check()
    assert w.state.entries()[QUALITY].get("app_hmac_plain") is None          # not taken: it changed under the check
    res = mirror(w).check()
    assert res.restored == {} and w.state.entries()[QUALITY]["app_hmac_plain"] == hm(b"q2 full and longer")


def test_the_replaced_versions_folder_is_the_one_the_app_reads():
    """BUG N: the engine keeps replaced versions in <support>/sx3/overwritten/<project>; the app's Settings reads that."""
    host_src = (APP / "spikes/m0/livetips_m0/sx3/host.py").read_text(encoding="utf-8")
    assert re.search(r'session\.support / "sx3" / "overwritten" / self\.project_id', host_src)
    swift = (APP / "app/Sources/LiveTipsCore/StorageSettings.swift").read_text(encoding="utf-8")
    assert 'overwrittenFolder = "sx3/overwritten"' in swift
