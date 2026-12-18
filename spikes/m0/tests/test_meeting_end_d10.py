"""D10 (Windows parity): the meeting-end rule of PB-269 in the core (recorder/src/meeting_end.py), with the Mac's
CoreChecks cases (app/Sources/CoreChecks/MeetingEndChecks.swift) ported one to one, plus the recorder's side: the
holders file the shell writes, the tips page's answer and the status field."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))

import meeting_end as M  # noqa: E402

MEETING = ["Zoom.exe"]


def run(p, start, ticks, holders, silent):
    """`ticks` ticks of 2 s from `start` seconds; holders and silent are asked per tick (seconds since start)."""
    stopped = asked = hid = False
    notes = []
    for i in range(ticks):
        t = start + i * M.STEP
        o = p.tick(holders(t), silent(t), 1_795_000_000 + t)
        notes += o.notes
        hid = hid or o.hide_ask
        if o.action == "stop":
            stopped = True
            break
        if o.action == "ask":
            asked = True
    return stopped, asked, notes, hid


def meeting_then(p):
    run(p, 0, 6, lambda t: MEETING, lambda t: 0)


def test_a_released_but_the_system_plays_never_asks_never_stops():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    stopped, asked, notes, _ = run(p, 12, 400, lambda t: [], lambda t: 0)    # 13 minutes of a loud webinar
    assert not stopped and not asked
    assert notes.count("system_playing") == 1          # the log names the reason once per episode
    assert "released" not in notes
    assert p.waiting_on_system


def test_b_both_quiet_asks_then_stops_after_the_grace():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    stopped, asked, _, _ = run(p, 12, 100, lambda t: [], lambda t: int(t - 12))
    assert stopped and asked
    q = M.MeetingEndPolicy()
    run(q, 0, 6, lambda t: MEETING, lambda t: 100)
    assert not run(q, 12, 3, lambda t: [], lambda t: 100)[0]       # quiet already: not before the delay and grace
    assert run(q, 18, 10, lambda t: [], lambda t: 100)[0]


def test_c_59_seconds_of_quiet_is_not_enough_60_is():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    stopped, asked, _, _ = run(p, 12, 100, lambda t: [], lambda t: 59)
    assert not stopped and not asked
    assert M.system_is_quiet(60) and not M.system_is_quiet(59)
    assert not M.system_is_quiet(None) and not M.system_is_quiet("x") and not M.system_is_quiet(True)


def test_d_unknown_never_stops():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    stopped, asked, _, _ = run(p, 12, 100, lambda t: [], lambda t: None)
    assert not stopped and not asked
    q = M.MeetingEndPolicy()
    meeting_then(q)
    assert not run(q, 12, 100, lambda t: None, lambda t: 500)[0]       # holders unknown


def test_e_sound_back_during_the_ask_hides_it_and_the_clock_starts_over():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    assert not run(p, 12, 1, lambda t: [], lambda t: 100)[1]          # the first quiet tick only starts the clock
    assert run(p, 14, 2, lambda t: [], lambda t: 100)[1]              # 4 s: the ask
    stopped, _, _, hid = run(p, 18, 1, lambda t: [], lambda t: 0)
    assert hid and not stopped
    assert not run(p, 20, 3, lambda t: [], lambda t: 100)[0]


def test_f_no_meeting_app_ever_never_stops():
    p = M.MeetingEndPolicy()
    stopped, asked, _, _ = run(p, 0, 200, lambda t: [], lambda t: 500)
    assert not stopped and not asked


def test_g_after_keep_recording_nothing_more_happens():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    run(p, 12, 4, lambda t: [], lambda t: 100)
    p.done = True
    stopped, asked, _, _ = run(p, 20, 50, lambda t: [], lambda t: 100)
    assert not stopped and not asked


def test_the_ask_counts_down_from_five():
    p = M.MeetingEndPolicy()
    meeting_then(p)
    lefts = []
    for i in range(8):
        o = p.tick([], 100, 1_795_000_000 + 12 + i * M.STEP)
        if o.action == "ask":
            lefts.append(o.left)
        if o.action == "stop":
            break
    assert lefts == [5, 3, 1]


def test_i_system_listeners_are_no_meeting_apps():
    assert M.is_system_listener("/System/Library/PrivateFrameworks/CoreSpeech.framework/corespeechd")
    assert M.is_system_listener("/usr/libexec/replayd")
    assert M.is_system_listener(r"C:\Windows\System32\VoiceAccess.exe")
    assert M.is_system_listener("SpeechRuntime.exe")
    assert not M.is_system_listener("/Applications/zoom.us.app/Contents/MacOS/zoom.us")
    assert not M.is_system_listener("/System/Applications/FaceTime.app/Contents/MacOS/FaceTime")
    assert not M.is_system_listener("Zoom.exe") and not M.is_system_listener("ms-teams.exe")


def test_d9_meeting_apps_by_exe_name_and_browsers_need_a_calendar():
    assert M.meeting_app("Zoom.exe") == "Zoom"
    assert M.meeting_app(r"C:\Users\Mike\AppData\Local\Microsoft\Teams\ms-teams.exe") == "Microsoft Teams"
    assert M.meeting_app("Teams.exe") == "Microsoft Teams"
    assert M.meeting_app("msedge.exe") is None and "msedge.exe" in M.BROWSERS
    assert M.meeting_app("python.exe") is None


# -------- the recorder's side: the holders file, the answer, the status field

def write_holders(state, t, holders):
    (state / "mic-holders.json").write_text(json.dumps({"t": t, "holders": holders}), encoding="utf-8")


def test_h_holders_file_missing_stale_broken_or_null(tmp_path):
    f = tmp_path / "mic-holders.json"
    assert M.read_holders(f, 100) == (False, None)                     # no file: the Mac, or the setting is off
    write_holders(tmp_path, 100, ["Zoom.exe", "VoiceAccess.exe"])
    assert M.read_holders(f, 101) == (True, ["Zoom.exe"])              # Windows' own listener left out
    assert M.read_holders(f, 107) == (True, None)                      # stale: unknown
    write_holders(tmp_path, 100, None)
    assert M.read_holders(f, 100) == (True, None)
    f.write_text("{", encoding="utf-8")
    assert M.read_holders(f, 100) == (True, None)
    write_holders(tmp_path, 100, [])
    assert M.read_holders(f, 100) == (True, [])


def test_the_watch_stays_out_without_a_holders_file(tmp_path):
    logs = []
    w = M.Watch(tmp_path, tmp_path, logs.append)
    for i in range(60):
        assert w.tick(500, float(i * 2), 1000.0 + i * 2) == (None, None)
    assert not w.active and logs == []
    assert "watcher was off" in w.manual_end_note()


def drive(w, state, wall0, ticks, holders, silent):
    res = []
    for i in range(ticks):
        t = wall0 + i * M.STEP
        write_holders(state, t, holders)
        res.append(w.tick(silent, t, t))
    return res


def test_the_watch_asks_through_status_then_stops(tmp_path):
    logs = []
    w = M.Watch(tmp_path, tmp_path, logs.append)
    drive(w, tmp_path, 1000, 6, ["Zoom.exe"], 0)
    res = drive(w, tmp_path, 1012, 10, [], 100)
    asks = [m for a, m in res if m]
    assert asks and asks[0] == {"left": 5}
    assert ("stop", None) in res
    assert any("a meeting holds the microphone (Zoom.exe)" in s for s in logs)
    assert sum("asking, stops in" in s for s in logs) == 1
    assert any(s == "meeting end: stopping the call" for s in logs)


def test_keep_recording_from_the_tips_page(tmp_path):
    logs = []
    w = M.Watch(tmp_path, tmp_path, logs.append)
    drive(w, tmp_path, 1000, 6, ["Zoom.exe"], 0)
    res = drive(w, tmp_path, 1012, 3, [], 100)
    assert res[-1][1] == {"left": 5}
    (tmp_path / "meetend").write_text("keep", encoding="utf-8")
    assert w.tick(100, 1018, 1018) == ("keep", None)
    assert not (tmp_path / "meetend").exists()
    res = drive(w, tmp_path, 1020, 30, [], 100)
    assert all(r == (None, None) for r in res)
    assert "kept recording" in w.manual_end_note()


def test_stop_now_from_the_tips_page(tmp_path):
    w = M.Watch(tmp_path, tmp_path, lambda s: None)
    drive(w, tmp_path, 1000, 6, ["Zoom.exe"], 0)
    (tmp_path / "meetend").write_text("stop\n", encoding="utf-8")
    assert w.tick(100, 1012, 1012) == ("stop", None)


def test_an_answer_left_from_the_last_call_is_cleared(tmp_path):
    (tmp_path / "meetend").write_text("stop", encoding="utf-8")
    w = M.Watch(tmp_path, tmp_path, lambda s: None)
    w.clear()
    assert w.tick(100, 0, 0) == (None, None)


def test_the_recorder_runs_the_watch():
    """The recorder steps the watch in its main loop, puts the ask into status.json and stops with the reason."""
    src = (REPO / "recorder" / "src" / "transcriber.py").read_text(encoding="utf-8")
    assert "import meeting_end as MEND" in src
    assert 'status["meeting_end"]' in src
    assert 'status["end_reason"] = "meeting_end"' in src
