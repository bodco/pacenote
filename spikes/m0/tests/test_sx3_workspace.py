"""PB-122 engine-T7 (SX3 spec 4, 4.2): the workspace manifest. A `pending` file is the only copy of the person's data:
no wipe sequence may remove it, and a crash while the manifest is written must leave a readable manifest."""
import json
import os
import random
import threading

import pytest

from livetips_m0.sx3 import workspace as WS

DAY = 86400.0
T0 = 1_700_000_000.0


def mk(tmp_path, **kw):
    return WS.Workspace(tmp_path / "ws", **kw)


def put(ws, rel, data=b"x", *, state="downloaded", call="c1", now=T0):
    """Register and write a file the way the callers do: pending is marked before the bytes land."""
    if state == "pending":
        ws.mark_pending(rel, call=call, now=now)
        ws.write_bytes(rel, data)
        return
    ws.add_downloaded(rel, data, hmac_plain="h-" + rel, object_id="o-" + rel, call=call, now=now)


# ---- basics -----------------------------------------------------------------------------------------------------

def test_states_and_confirm_flow(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/live/a/notes.md", b"n", state="downloaded")
    put(ws, "p1/live/a/call.wav", b"audio", state="pending")
    m = ws.entries()
    assert m["p1/live/a/notes.md"]["state"] == "downloaded"
    assert m["p1/live/a/call.wav"]["state"] == "pending"
    h = ws.entries()["p1/live/a/call.wav"]["hmac_plain"]
    assert ws.confirm("p1/live/a/call.wav", hmac_plain=h, object_id="obj-7") is True
    e = ws.entries()["p1/live/a/call.wav"]
    assert e["state"] == "confirmed" and e["object_id"] == "obj-7"


def test_edit_of_a_downloaded_file_makes_it_pending(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/brief.md", b"v1")
    ws.mark_pending("p1/brief.md")
    ws.write_bytes("p1/brief.md", b"v2")
    assert ws.entries()["p1/brief.md"]["state"] == "pending"
    assert ws.wipe_app_start(now=T0 + 99 * DAY, needed_calls=set())["wiped"] == []
    assert (ws.root / "p1/brief.md").read_bytes() == b"v2"


def test_download_never_overwrites_a_pending_file(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/sheet.md", b"mine", state="pending")
    assert ws.add_downloaded("p1/sheet.md", b"server", hmac_plain="h", object_id="o") is False
    assert (ws.root / "p1/sheet.md").read_bytes() == b"mine"
    assert ws.entries()["p1/sheet.md"]["state"] == "pending"


def test_confirm_with_another_hmac_keeps_it_pending(tmp_path):
    """A file edited while the upload ran: the server confirmed the old bytes, the new ones are not safe yet."""
    ws = mk(tmp_path)
    put(ws, "p1/brief.md", b"v1", state="pending")
    old = ws.entries()["p1/brief.md"]["hmac_plain"]
    ws.write_bytes("p1/brief.md", b"v2")                       # edited during the upload
    assert ws.confirm("p1/brief.md", hmac_plain=old, object_id="o") is False
    assert ws.entries()["p1/brief.md"]["state"] == "pending"


def test_a_file_changed_behind_the_manifest_is_not_wiped(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/notes.md", b"server copy")
    (ws.root / "p1/notes.md").write_bytes(b"edited by a tool that did not tell the manifest")
    rep = ws.wipe_app_start(now=T0, needed_calls=set())
    assert rep["wiped"] == []
    assert (ws.root / "p1/notes.md").exists()
    assert ws.entries()["p1/notes.md"]["state"] == "pending"


def test_unknown_files_are_never_wiped(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/a.md")
    stray = ws.root / "p1/recording-in-progress.wav"
    stray.write_bytes(b"not registered yet")
    ws.wipe_app_start(now=T0 + 99 * DAY, needed_calls=set())
    assert stray.read_bytes() == b"not registered yet"


# ---- wipe rules -------------------------------------------------------------------------------------------------

def test_wipe_call_needs_every_file_confirmed(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/live/a/notes.md", call="c1")
    put(ws, "p1/live/a/call.wav", b"audio", state="pending", call="c1")
    rep = ws.wipe_call("c1")
    assert rep["wiped"] == [] and rep["blocked"] == ["p1/live/a/call.wav"]
    assert (ws.root / "p1/live/a/notes.md").exists()           # nothing of the call goes while one file is pending
    h = ws.entries()["p1/live/a/call.wav"]["hmac_plain"]
    ws.confirm("p1/live/a/call.wav", hmac_plain=h, object_id="o")
    rep = ws.wipe_call("c1")
    assert sorted(rep["wiped"]) == ["p1/live/a/call.wav", "p1/live/a/notes.md"]
    assert not (ws.root / "p1/live/a/notes.md").exists()
    assert ws.entries() == {}


def test_wipe_call_leaves_other_calls(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/a.md", call="c1")
    put(ws, "p1/b.md", call="c2")
    ws.wipe_call("c1")
    assert (ws.root / "p1/b.md").exists() and not (ws.root / "p1/a.md").exists()


def test_expired_after_max_days_and_never_pending(tmp_path):
    ws = mk(tmp_path, workspace_max_days=7)
    put(ws, "p1/old.md", call="c1", now=T0)
    put(ws, "p1/new.md", call="c2", now=T0 + 6 * DAY)
    put(ws, "p1/edit.md", b"e", state="pending", call="c1", now=T0)
    rep = ws.wipe_expired(now=T0 + 8 * DAY)
    assert rep["wiped"] == ["p1/old.md"]
    assert (ws.root / "p1/new.md").exists() and (ws.root / "p1/edit.md").exists()


def test_not_yet_expired_is_kept(tmp_path):
    ws = mk(tmp_path, workspace_max_days=7)
    put(ws, "p1/a.md", now=T0)
    assert ws.wipe_expired(now=T0 + 7 * DAY)["wiped"] == []


def test_app_start_wipe_keeps_files_of_needed_calls_and_pending(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/upcoming.md", call="soon")
    put(ws, "p1/stale.md", call="gone")
    put(ws, "p1/mine.md", b"m", state="pending", call="gone")
    rep = ws.wipe_app_start(now=T0, needed_calls={"soon"})
    assert rep["wiped"] == ["p1/stale.md"]
    assert (ws.root / "p1/upcoming.md").exists() and (ws.root / "p1/mine.md").exists()


def test_app_start_reports_a_pending_file_that_vanished(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/mine.md", b"m", state="pending")
    os.unlink(ws.root / "p1/mine.md")
    rep = ws.wipe_app_start(now=T0, needed_calls=set())
    assert rep["missing_pending"] == ["p1/mine.md"]
    assert ws.entries()["p1/mine.md"]["state"] == "pending"    # the record stays: the person is told


def test_failed_unlink_keeps_the_entry(tmp_path, monkeypatch):
    ws = mk(tmp_path)
    put(ws, "p1/a.md")
    real = os.unlink

    def boom(p, *a, **k):
        raise PermissionError("in use")
    monkeypatch.setattr(WS.os, "unlink", boom)
    rep = ws.wipe_app_start(now=T0, needed_calls=set())
    monkeypatch.setattr(WS.os, "unlink", real)
    assert rep["wiped"] == [] and rep["failed"] == ["p1/a.md"]
    assert "p1/a.md" in ws.entries() and (ws.root / "p1/a.md").exists()


def test_download_over_a_file_edited_behind_the_manifest_is_refused(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/notes.md", b"server v1")
    (ws.root / "p1/notes.md").write_bytes(b"an edit nobody registered")
    assert ws.add_downloaded("p1/notes.md", b"server v2", hmac_plain="h2", object_id="o2") is False
    assert (ws.root / "p1/notes.md").read_bytes() == b"an edit nobody registered"
    assert ws.entries()["p1/notes.md"]["state"] == "pending"


def test_real_call_paths_and_a_pending_folder_survive(tmp_path):
    ws = mk(tmp_path)
    rel = "proj-7/live/2026-12-11-Sync with Mike Inc. Зустріч/notes.md"
    ws.mark_pending(rel, call="c1")
    ws.write_bytes(rel, b"mine")
    put(ws, "proj-7/live/2026-12-11-Sync with Mike Inc. Зустріч/old.md", call="c1")
    ws.wipe_app_start(now=T0, needed_calls=set())
    assert (ws.root / rel).read_bytes() == b"mine"


def test_same_size_edit_behind_the_manifest_is_not_confirmed(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/brief.md", b"v1", state="pending")
    old = ws.entries()["p1/brief.md"]["hmac_plain"]
    f = ws.root / "p1/brief.md"
    f.write_bytes(b"v2")                                         # same length, nobody told the manifest
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert ws.confirm("p1/brief.md", hmac_plain=old, object_id="o") is False
    assert ws.entries()["p1/brief.md"]["state"] == "pending"


def test_crash_after_the_download_bytes_never_leaves_an_untracked_file(tmp_path, monkeypatch):
    ws = mk(tmp_path)
    real = WS._atomic_write
    calls = {"n": 0}

    def flaky(path, data, *a):
        if path.name == "a.md":
            real(path, data, *a)
            raise OSError("died right after the bytes")
        return real(path, data, *a)
    monkeypatch.setattr(WS, "_atomic_write", flaky)
    with pytest.raises(OSError):
        ws.add_downloaded("p1/a.md", b"srv", hmac_plain="h", object_id="o")
    monkeypatch.undo()
    assert ws.entries()["p1/a.md"]["state"] == "downloaded"      # tracked, so the app-start wipe clears it
    assert ws.wipe_app_start(now=T0, needed_calls=set())["wiped"] == ["p1/a.md"]
    assert ws.add_downloaded("p1/a.md", b"srv", hmac_plain="h", object_id="o") is True


def test_a_new_download_restarts_the_expiry_window(tmp_path):
    ws = mk(tmp_path, workspace_max_days=7)
    put(ws, "p1/a.md", now=T0)
    put(ws, "p1/a.md", now=T0 + 9 * DAY)                         # fetched again for a new preparation
    assert ws.wipe_expired(now=T0 + 10 * DAY)["wiped"] == []


@pytest.mark.parametrize("bad", ["/etc/x", "../x", "p1/../../x", "", "C:/x", "p1\\..\\x", "p1/a.md:s", ".sx3-tmp/x",
                                 ".sx3-tmp./x", ".SX3-TMP /x"])
def test_paths_outside_the_root_are_refused(tmp_path, bad):
    ws = mk(tmp_path)
    with pytest.raises(ValueError):
        ws.mark_pending(bad)
    with pytest.raises(ValueError):
        ws.add_downloaded(bad, b"x", hmac_plain="h", object_id="o")


def test_case_twin_of_a_pending_file_is_not_wiped(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/notes.md", b"copy")
    put(ws, "p1/Notes.md", b"mine", state="pending")
    rep = ws.wipe_app_start(now=T0, needed_calls=set())
    assert "p1/notes.md" not in rep["wiped"]
    assert ws.add_downloaded("p1/NOTES.md", b"srv", hmac_plain="h", object_id="o") is False


def _leftover_files(ws):
    """Every file under the root that is neither the manifest, its lock nor a tracked entry."""
    ents = {k.casefold() for k in ws.entries()}                 # a case-insensitive disk reports its own case
    out = []
    for p in ws.root.rglob("*"):
        if p.is_file() or p.is_symlink():
            rel = p.relative_to(ws.root).as_posix()
            if rel not in (WS.MANIFEST_NAME, WS.LOCK_NAME) and rel.casefold() not in ents:
                out.append(rel)
    return sorted(out)


def _hard_kill_data_replace(monkeypatch):
    """Simulate a kill between writing a data temp file and moving it in: the move fails and the in-process cleanup
    never runs (os.unlink does nothing), so the temp file stays wherever the code put it."""
    real_replace = os.replace

    def die(a, b, *r, **k):
        if os.path.basename(str(b)) != WS.MANIFEST_NAME:
            raise OSError("killed")
        return real_replace(a, b, *r, **k)
    monkeypatch.setattr(WS.os, "replace", die)
    monkeypatch.setattr(WS.os, "unlink", lambda *a, **k: None)


@pytest.mark.parametrize("how", ["download", "write_bytes"])
def test_hard_kill_mid_write_leaves_no_fragment_after_app_start(tmp_path, monkeypatch, how):
    """Spec 4.2 item 5: a crash leaves at most the last session's workspace, wiped at the next start."""
    ws = mk(tmp_path)
    if how == "write_bytes":
        ws.mark_pending("p1/live/2026-12-11-Sync with Emily/notes.md", call="c1")
    _hard_kill_data_replace(monkeypatch)
    with pytest.raises(OSError):
        if how == "download":
            ws.add_downloaded("p1/live/2026-12-11-Sync with Emily/notes.md", b"server copy", hmac_plain="h",
                              object_id="o", call="c1")
        else:
            ws.write_bytes("p1/live/2026-12-11-Sync with Emily/notes.md", b"my edit")
    monkeypatch.undo()
    ws.wipe_app_start(now=T0, needed_calls=set())
    assert _leftover_files(ws) == []
    if how == "download":
        assert not (ws.root / "p1").exists()                     # the call name is not left visible either


def test_temp_files_do_not_carry_the_file_name(tmp_path, monkeypatch):
    ws = mk(tmp_path)
    _hard_kill_data_replace(monkeypatch)
    with pytest.raises(OSError):
        ws.add_downloaded("p1/Sync with Mike.md", b"x", hmac_plain="h", object_id="o")
    monkeypatch.undo()
    names = [p.name for p in ws.root.rglob("*") if p.is_file()]
    assert not any("Sync with Mike" in n for n in names if n != "Sync with Mike.md")


def test_the_reserved_temp_folder_is_not_a_workspace_path(tmp_path):
    ws = mk(tmp_path)
    for rel in (WS.TMP_DIR + "/x.md", WS.TMP_DIR.upper() + "/x.md"):
        with pytest.raises(ValueError):
            ws.mark_pending(rel)


def test_temp_cleanup_never_removes_a_tracked_file_reached_through_an_alias(tmp_path):
    """A folder in the workspace that is a link to the reserved temp folder: the pending bytes land inside it, and the
    app-start cleanup must still keep them."""
    ws = mk(tmp_path)
    (ws.root / WS.TMP_DIR).mkdir(parents=True)
    try:
        os.symlink(ws.root / WS.TMP_DIR, ws.root / "p1", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not permitted here")
    put(ws, "p1/mine.md", b"mine", state="pending")
    ws.wipe_app_start(now=T0, needed_calls=set())
    assert (ws.root / "p1/mine.md").read_bytes() == b"mine"


def test_app_start_temp_cleanup_keeps_a_pending_file_with_a_temp_like_name(tmp_path):
    ws = mk(tmp_path)
    rel = "p1/a.md.tmp-1-ab12cd34"
    put(ws, rel, b"mine", state="pending")
    put(ws, "p1/a.md")
    ws.wipe_app_start(now=T0, needed_calls=set())
    assert (ws.root / rel).read_bytes() == b"mine"


def test_download_never_replaces_an_untracked_file(tmp_path):
    ws = mk(tmp_path)
    f = ws.root / "p1/recording.wav"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"not registered yet")
    assert ws.add_downloaded("p1/recording.wav", b"srv", hmac_plain="h", object_id="o") is False
    assert f.read_bytes() == b"not registered yet"
    assert ws.entries() == {}


def test_stamp_records_the_size_the_hash_was_taken_for(tmp_path):
    """A recording that grew after its hash was computed must not be confirmed with the old hash."""
    ws = mk(tmp_path)
    rel = "p1/live/a/call.wav"
    ws.mark_pending(rel, call="c1")
    f = ws.root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"audio-part-1")
    hashed_size = f.stat().st_size
    with open(f, "ab") as fh:
        fh.write(b"-and-a-tail")                                  # written after the hash, before stamp
    ws.stamp(rel, "h1", size=hashed_size)
    assert ws.confirm(rel, hmac_plain="h1", object_id="o") is False
    assert ws.entries()[rel]["state"] == "pending"


def test_wipe_call_wipes_nothing_when_one_file_was_changed_behind_the_manifest(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/live/a/a.md", b"a", call="c1")
    put(ws, "p1/live/a/b.md", b"b", call="c1")
    (ws.root / "p1/live/a/b.md").write_bytes(b"edited without telling the manifest")
    rep = ws.wipe_call("c1")
    assert rep["wiped"] == [] and rep["reclaimed"] == ["p1/live/a/b.md"]
    assert (ws.root / "p1/live/a/a.md").exists()
    assert ws.entries()["p1/live/a/b.md"]["state"] == "pending"


# ---- the manifest on disk ---------------------------------------------------------------------------------------

def test_manifest_has_a_version_and_survives_reopen(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/a.md")
    raw = json.loads((ws.root / "manifest.json").read_text(encoding="utf-8"))
    assert raw["version"] == WS.MANIFEST_VERSION
    assert mk(tmp_path).entries()["p1/a.md"]["state"] == "downloaded"


def test_crash_before_replace_leaves_the_old_manifest(tmp_path, monkeypatch):
    ws = mk(tmp_path)
    put(ws, "p1/a.md", b"a", state="pending")
    before = ws.entries()

    def crash(*a, **k):
        raise OSError("power cut")
    monkeypatch.setattr(WS.os, "replace", crash)
    with pytest.raises(OSError):
        ws.mark_pending("p1/b.md")
    monkeypatch.undo()
    assert mk(tmp_path).entries() == before
    ws.mark_pending("p1/b.md")                                  # and the next write works, stale temp files or not
    assert "p1/b.md" in mk(tmp_path).entries()


def test_truncated_temp_file_is_ignored_and_cleaned(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/a.md", b"a", state="pending")
    (ws.root / "manifest.json.tmp-123-abc").write_text('{"version": 1, "entr', encoding="utf-8")
    assert mk(tmp_path).entries()["p1/a.md"]["state"] == "pending"
    ws.mark_pending("p1/c.md")
    assert not list(ws.root.glob("manifest.json.tmp-*"))


def test_unreadable_manifest_wipes_nothing_and_is_not_reset(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/a.md", b"a", state="pending")
    put(ws, "p1/b.md")
    mpath = ws.root / "manifest.json"
    mpath.write_text("{broken", encoding="utf-8")
    ws2 = mk(tmp_path)
    with pytest.raises(WS.ManifestError):
        ws2.entries()
    with pytest.raises(WS.ManifestError):
        ws2.wipe_app_start(now=T0 + 99 * DAY, needed_calls=set())
    assert (ws.root / "p1/a.md").exists() and (ws.root / "p1/b.md").exists()
    assert mpath.read_text(encoding="utf-8") == "{broken"      # kept for a person or a repair step


def test_unknown_state_is_never_wiped(tmp_path):
    ws = mk(tmp_path)
    put(ws, "p1/a.md")
    p = ws.root / "manifest.json"
    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["entries"]["p1/a.md"]["state"] = "something-from-a-newer-app"
    p.write_text(json.dumps(raw), encoding="utf-8")
    assert ws.wipe_app_start(now=T0 + 99 * DAY, needed_calls=set())["wiped"] == []
    assert (ws.root / "p1/a.md").exists()


def test_two_threads_do_not_lose_updates(tmp_path):
    ws = mk(tmp_path)
    errs = []

    def work(n):
        try:
            w = mk(tmp_path)
            for i in range(15):
                w.mark_pending("p/t{}-{}.md".format(n, i))
        except Exception as e:                                  # pragma: no cover
            errs.append(e)
    ts = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == [] and len(ws.entries()) == 60


# ---- the property: no sequence of operations removes a pending file --------------------------------------------

@pytest.mark.parametrize("seed", range(40))
def test_no_operation_sequence_removes_a_pending_file(tmp_path, seed, monkeypatch):
    rnd = random.Random(seed)
    ws = mk(tmp_path, workspace_max_days=7)
    names = ["p1/live/a/n{}.md".format(i) for i in range(5)] + ["p2/x{}.bin".format(i) for i in range(3)]
    names += ["p1/Live/A/N0.md"]                                # a case twin of the first name
    names += ["p1/live/a/n0.md.tmp-1-ab12cd34"]                 # a pending file whose name looks like a temp file
    calls = ["c1", "c2", "c3"]
    model = {}                                                  # rel -> bytes of every file that must exist (pending)
    clock = T0
    real_replace = os.replace
    real_unlink = os.unlink
    crash_next = {"on": False}
    kill = {"on": False}

    def maybe_crash(a, b, *r, **k):
        if kill["on"] and os.path.basename(str(b)) != WS.MANIFEST_NAME:
            raise OSError("killed")
        if crash_next["on"]:
            crash_next["on"] = False
            raise OSError("injected crash")
        return real_replace(a, b, *r, **k)

    def maybe_unlink(p, *a, **k):
        if kill["on"]:
            return None                                         # a killed process cleans nothing up
        return real_unlink(p, *a, **k)
    monkeypatch.setattr(WS.os, "replace", maybe_crash)
    monkeypatch.setattr(WS.os, "unlink", maybe_unlink)

    def setm(rel, data):
        model[rel] = data
        for k in [k for k in model if k.casefold() == rel.casefold() and k != rel]:
            model[k] = (ws.root / k).read_bytes()               # a case-insensitive disk: the twin is the same file

    def drop(rel):
        for k in [k for k in model if k.casefold() == rel.casefold()]:
            model.pop(k)

    def check():
        m = mk(tmp_path).entries()                               # the manifest is always readable
        for rel, data in model.items():
            assert (ws.root / rel).read_bytes() == data, (seed, rel)
            assert m[rel]["state"] == "pending", (seed, rel)
        junk = [p for p in ws.root.glob("manifest.json.tmp-*")]
        assert len(junk) <= 1

    for step in range(60):
        op = rnd.choice(["pending", "pending", "download", "edit", "confirm", "confirm_wrong", "wipe_call",
                         "wipe_exp", "wipe_start", "jump", "crash", "stray_tmp", "kill_write"])
        rel = rnd.choice(names)
        call = rnd.choice(calls)
        try:
            if op == "pending":
                data = bytes([rnd.randrange(256)]) * rnd.randrange(1, 9)
                ws.mark_pending(rel, call=call, now=clock)
                crash_next["on"] = rnd.random() < 0.1
                ws.write_bytes(rel, data)
                setm(rel, data)
            elif op == "download":
                if ws.add_downloaded(rel, b"srv", hmac_plain="h", object_id="o", call=call, now=clock):
                    drop(rel)
            elif op == "edit":
                ws.mark_pending(rel, call=call, now=clock)
                data = b"edit-%d" % step
                ws.write_bytes(rel, data)
                setm(rel, data)
            elif op == "confirm":
                e = ws.entries().get(rel)
                if e and ws.confirm(rel, hmac_plain=e["hmac_plain"], object_id="o"):
                    drop(rel)
            elif op == "confirm_wrong":
                ws.confirm(rel, hmac_plain="not-the-hash", object_id="o")
            elif op == "wipe_call":
                ws.wipe_call(call)
            elif op == "wipe_exp":
                ws.wipe_expired(now=clock)
            elif op == "wipe_start":
                ws.wipe_app_start(now=clock, needed_calls=set(rnd.sample(calls, rnd.randrange(0, 3))))
                assert _leftover_files(ws) == [], seed             # no fragment of a killed write survives a start
            elif op == "kill_write":
                crash_next["on"] = False                        # one fault at a time: the kill hits the data move
                kill["on"] = True
                try:
                    if rnd.random() < 0.5:
                        ws.add_downloaded(rel, b"srv", hmac_plain="h", object_id="o", call=call, now=clock)
                    else:
                        ws.mark_pending(rel, call=call, now=clock)
                        ws.write_bytes(rel, b"killed")
                finally:
                    kill["on"] = False
            elif op == "jump":
                clock += rnd.choice([1, DAY, 8 * DAY, 400 * DAY])
            elif op == "crash":
                crash_next["on"] = True
            elif op == "stray_tmp":
                (ws.root / "manifest.json.tmp-9-zz").write_text('{"ver', encoding="utf-8")
        except OSError:
            crash_next["on"] = False                            # a crash loses at most the update it interrupted
        check()
