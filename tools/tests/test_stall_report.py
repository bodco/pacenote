import importlib.util
from datetime import datetime
from pathlib import Path

spec = importlib.util.spec_from_file_location("stall_report", Path(__file__).resolve().parents[1] / "stall_report.py")
stall_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stall_report)

LOG = """2026-12-01 10:00:01 +0200 stall: main thread busy 812 ms (screen home)
2026-12-01 10:00:20 +0200 stall: main thread busy 5400 ms (screen transcribe)
2026-12-01 10:00:30 +0200 call started from menu bar
2026-12-01 10:30:00 +0200 stall: main thread busy 300 ms (screen home)
""".splitlines()


def test_summary_per_screen_and_total():
    s = stall_report.summary(stall_report.parse(LOG))
    assert s["home"] == {"stalls": 2, "over_250ms": 2, "over_5s": 0, "max_ms": 812, "sum_ms": 1112}
    assert s["transcribe"]["over_5s"] == 1
    assert s["total"]["stalls"] == 3 and s["total"]["max_ms"] == 5400


def test_window_filters_by_time():
    rows = stall_report.parse(LOG, since=datetime(2026, 12, 1, 10, 0), until=datetime(2026, 12, 1, 10, 10))
    assert [r[1] for r in rows] == [812, 5400]


SWITCH_LOG = ["2026-12-01 11:00:%02d +0200 call page: switch %d ms" % (i, 40 + i) for i in range(20)]


def test_switches_pass_with_20_under_200ms(tmp_path, capsys):
    p = tmp_path / "app.log"
    p.write_text("\n".join(LOG + SWITCH_LOG), encoding="utf-8")
    assert stall_report.switches(SWITCH_LOG) == [40 + i for i in range(20)]
    assert stall_report.main([str(p), "--switches", "--since", "2026-12-01 11:00", "--until", "2026-12-01 11:01"]) == 0
    assert "20 (need 20)" in capsys.readouterr().out


def test_switches_fail_when_one_is_slow_or_too_few():
    assert stall_report.switch_verdict([50] * 19 + [200]) == (False, [200])
    assert stall_report.switch_verdict([50] * 19)[0] is False


def beat_log(start_min=0, minutes=11, screen="home", skip=()):
    return ["2026-12-01 12:%02d:05 +0200 watch: alive, longest wait 30 ms (screen %s)" % (m, screen)
            for m in range(start_min, start_min + minutes) if m not in skip]


def rest(p, since="2026-12-01 12:00", until="2026-12-01 12:10", screen="home"):
    return stall_report.main([str(p), "--rest", "--screen", screen, "--since", since, "--until", until])


def test_rest_passes_only_with_heartbeats_across_10_minutes(tmp_path, capsys):
    p = tmp_path / "app.log"
    p.write_text("\n".join(beat_log()), encoding="utf-8")
    assert rest(p) == 0
    assert "PASS" in capsys.readouterr().out


def test_rest_fails_on_a_stall(tmp_path):
    p = tmp_path / "app.log"
    p.write_text("\n".join(beat_log() + ["2026-12-01 12:04:00 +0200 stall: main thread busy 300 ms (screen home)"]),
                 encoding="utf-8")
    assert rest(p) == 1


def test_rest_is_no_data_without_evidence(tmp_path, capsys):
    """Review round 10, finding 5: an empty log or a one minute window never passes."""
    empty = tmp_path / "empty.log"
    empty.write_text("", encoding="utf-8")
    assert rest(empty) == 1
    assert "NO DATA" in capsys.readouterr().out
    assert stall_report.main(["/dev/null", "--rest", "--screen", "home", "--since", "2026-12-01 12:00",
                              "--until", "2026-12-01 12:10"]) == 1
    p = tmp_path / "app.log"
    p.write_text("\n".join(beat_log()), encoding="utf-8")
    assert rest(p, until="2026-12-01 12:01") == 1                  # shorter than 10 minutes
    assert rest(p, screen="transcribe") == 1                        # heartbeats on another screen
    gap = tmp_path / "gap.log"
    gap.write_text("\n".join(beat_log(skip=(4, 5, 6))), encoding="utf-8")
    assert rest(gap) == 1                                           # the app was gone for minutes
    assert stall_report.main([str(p), "--rest", "--since", "2026-12-01 12:00", "--until", "2026-12-01 12:10"]) == 2
    assert stall_report.main([str(p), "--rest", "--screen", "home"]) == 2


ACTION_LOG = """2026-12-14 14:18:01 +0200 stall: main thread busy 612 ms (screen settings, last action update.live_check 598 ms)
2026-12-14 14:18:04 +0200 stall: main thread busy 450 ms (screen settings, last action update.live_check 430 ms)
2026-12-14 14:18:09 +0200 stall: main thread busy 300 ms (screen menu_bar_panel, last action menu_bar.fill_panel 280 ms)
2026-12-14 14:18:20 +0200 stall: main thread busy 900 ms (screen tips_window, last action action.show_tips 2 s ago)
2026-12-14 14:18:30 +0200 stall: main thread busy 700 ms (screen home)
""".splitlines()


def test_pb264_line_with_last_action_keeps_the_screen_clean():
    """PB-264 acceptance 3: the watch line adds the last action; the screen column stays the screen name."""
    rows = stall_report.parse(ACTION_LOG)
    assert [r[2] for r in rows] == ["settings", "settings", "menu_bar_panel", "tips_window", "home"]
    assert [r[1] for r in rows] == [612, 450, 300, 900, 700]


def test_pb264_culprits_name_the_action_per_screen():
    c = stall_report.culprits(ACTION_LOG)
    assert c[("settings", "update.live_check")] == {"stalls": 2, "max_ms": 612}
    assert c[("menu_bar_panel", "menu_bar.fill_panel")]["stalls"] == 1
    assert c[("tips_window", "action.show_tips")]["max_ms"] == 900
    assert c[("home", "?")]["stalls"] == 1       # an older build names no action


def test_pb264_table_lists_culprits(tmp_path, capsys):
    p = tmp_path / "app.log"
    p.write_text("\n".join(ACTION_LOG), encoding="utf-8")
    assert stall_report.main([str(p)]) == 0
    out = capsys.readouterr().out
    assert "update.live_check" in out and "last action" in out


def test_main_prints_table(tmp_path, capsys):
    p = tmp_path / "app.log"
    p.write_text("\n".join(LOG), encoding="utf-8")
    assert stall_report.main([str(p)]) == 0
    out = capsys.readouterr().out
    assert "home" in out and "total" in out


# PB-470: the stalls grouped by screen, hour, last action, closeness to sleep and wake, and in or outside a call.
# Synthetic lines only (no owner log, no call text).
GROUP_LOG = """2026-12-29 01:10:46 +0200 stall: main thread busy 13718 ms (screen none, last action tick.index 9717 ms)
2026-12-29 01:11:10 +0200 stall: main thread stalled for 30 s, top frames: libicucore.A.dylib`uregex_open+324 < LiveTips`x+8
2026-12-29 01:11:12 +0200 stall: main thread busy 31000 ms (screen none, last action tick.home_upnext 30000 ms)
2026-12-29 01:11:13 +0200 stall: main thread busy 1183 ms (screen none, last action menu_bar.refresh 2 s ago)
2026-12-29 09:56:05 +0200 call: start (ready=true)
2026-12-29 10:00:00 +0200 stall: main thread busy 1300 ms (screen tips_window, last action tick.index 1200 ms, main cpu 1250 ms)
2026-12-29 10:33:37 +0200 call: ended, 364 lines, 715 ms after End call
2026-12-29 17:53:31 +0200 stall: main thread busy 1281 ms (screen tips_window, main cpu 20 ms)
2026-12-29 18:00:00 +0200 stall: main thread busy 400 ms (screen home)
2026-12-29 18:00:05 +0200 watch: a wait of 41000 ms crossed sleep (40 s asleep), not a stall
""".splitlines()

PMSET = """2026-12-29 17:48:57 +0200 Sleep               \tEntering Sleep state due to 'Maintenance Sleep':TCPKeepAlive=ac
2026-12-29 17:48:58 +0200 Wake Requests       \t[process=mDNSResponder request=Maintenance deltaSecs=7198 wakeA
2026-12-29 17:53:31 +0200 DarkWake            \tDarkWake from Deep Idle [CDN] : due to smc.sysState.Wake(0x7007
2026-12-29 17:53:31 +0200 WakeDetails         \tDriverReason:smc.sysState.Wake(0x70070000) - DriverDetails:
2026-12-29 17:53:35 +0200 Wake                \tDarkWake to FullWake from Deep Idle [CDNVA] : due to Notificati
""".splitlines()


def test_pb470_power_events_take_the_exact_column():
    ev = stall_report.power_events(PMSET)
    assert [k for _, k in ev] == ["sleep", "dark_wake", "wake"]          # "Wake Requests" and "WakeDetails" are no wake


def test_pb470_closeness_uses_the_stall_interval():
    ev = stall_report.power_events(PMSET)
    at = datetime(2026, 12, 29, 17, 53, 31)
    assert stall_report.closeness(at, 1281, ev) == "dark_wake"
    assert stall_report.closeness(datetime(2026, 12, 29, 17, 49, 30), 100, ev) == "sleep"
    assert stall_report.closeness(datetime(2026, 12, 29, 12, 0, 0), 5000, ev) == "awake"
    # a 20 minute stall that ends far from the Sleep but began before it still counts
    assert stall_report.closeness(datetime(2026, 12, 29, 18, 3, 0), 1200000, ev) == "sleep"


def test_pb470_groups_by_screen_hour_action_power_and_call():
    g = stall_report.groups(GROUP_LOG, PMSET, min_ms=1000)
    assert g["screen"]["none"]["stalls"] == 3 and g["screen"]["tips_window"]["stalls"] == 2
    assert "home" not in g["screen"]                                       # under --min-ms
    assert g["hour"]["01"]["stalls"] == 3 and g["hour"]["01"]["max_ms"] == 31000
    assert g["action"]["tick.index"]["stalls"] == 2
    assert g["action"]["menu_bar.refresh (after)"]["stalls"] == 1         # "2 s ago": work after the action, not in it
    assert g["action"]["?"]["stalls"] == 1
    assert g["power"]["dark_wake"]["stalls"] == 1 and g["power"]["awake"]["stalls"] == 4
    assert g["call"]["in_call"]["stalls"] == 1 and g["call"]["outside"]["stalls"] == 4
    assert g["cpu"]["busy"]["stalls"] == 1 and g["cpu"]["waiting"]["stalls"] == 1 and g["cpu"]["?"]["stalls"] == 3


def test_pb470_stack_belongs_to_the_stall_that_contains_it():
    owners = stall_report.stack_owners(GROUP_LOG)
    assert len(owners) == 1
    stall, frame = owners[0]
    assert stall[1] == 31000 and stall[3] == "tick.home_upnext" and frame == "libicucore.A.dylib`uregex_open+324"


def test_pb470_main_cpu_suffix_keeps_screen_and_action():
    rows = stall_report.parse(GROUP_LOG)
    assert ("tips_window" in [r[2] for r in rows]) and all("cpu" not in r[2] for r in rows)
    c = stall_report.culprits(GROUP_LOG)
    assert c[("tips_window", "tick.index")]["stalls"] == 1 and c[("tips_window", "?")]["stalls"] == 1
    # the Windows shell's line (win/app/src-tauri/src/stall.rs) and an action with a comma still parse
    win = ["2026-12-14 14:18:01 +0200 stall: main thread busy 612 ms (screen settings, last action pn_calls_list 598 ms)",
           "2026-12-14 14:18:02 +0200 stall: main thread busy 700 ms (screen home, last action a,b 5 ms, main cpu 600 ms)"]
    s = stall_report.stalls(win)
    assert [(x["action"], x["cpu_ms"]) for x in s] == [("pn_calls_list", None), ("a,b", 600)]


def test_pb470_groups_table_and_sleep_skips(tmp_path, capsys):
    log, pm = tmp_path / "app.log", tmp_path / "pmset.log"
    log.write_text("\n".join(GROUP_LOG), encoding="utf-8")
    pm.write_text("\n".join(PMSET), encoding="utf-8")
    assert stall_report.main([str(log), "--groups", "--pmset", str(pm)]) == 0
    out = capsys.readouterr().out
    for word in ("by screen", "by hour", "by last action", "by sleep and wake", "by call", "by main cpu", "dark_wake",
                 "uregex_open", "waits that crossed sleep: 1"):
        assert word in out, word


# PB-472: a wait of 1 s or longer writes the main thread's stack at once (MainStack.waitLine), with the main thread's
# state, the watch's own lateness, the page-ins and the load, so a report tells a wait of the app's own (a lock, a read,
# a child process) from a Mac that did not run it, and names the place. Synthetic lines only.
PS = "LiveTips`$s8LiveTips17ComponentRefresherC12processLinesSaySSGvg"
WAIT_LOG = [
    "2026-12-31 15:33:40 +0200 stall: main thread waiting 1003 ms (state waiting, watch late 4 ms, pageins 0, load 3.1 of 10),"
    " top frames: libsystem_kernel.dylib`read+8 < Foundation`-[NSConcreteFileHandle readDataToEndOfFile]+60 < " + PS + "+640"
    " < -[NSApplication run]+12",
    "2026-12-31 15:33:41 +0200 stall: main thread busy 1853 ms (screen none, last action tick.components 1800 ms, main cpu 1 ms)",
    "2026-12-31 16:34:40 +0200 stall: main thread waiting 1010 ms (state waiting, watch late 2 ms, pageins 0, load 2.0 of 10),"
    " top frames: libsystem_kernel.dylib`read+8 < Foundation`-[NSConcreteFileHandle readDataToEndOfFile]+64 < " + PS + "+652",
    "2026-12-31 16:34:41 +0200 watch: alive, longest wait 30 ms (screen none)",
    "2026-12-31 16:34:42 +0200 stall: main thread busy 2050 ms (screen none, last action tick.components 2000 ms, main cpu 7 ms)",
    "2026-12-31 19:45:31 +0200 stall: main thread waiting 1001 ms (state running, watch late 900 ms, pageins 812, load 14.2 of 10),"
    " top frames: libswiftCore.dylib`swift_retain+4 < LiveTips`$s8LiveTips7MenuBarC7refreshyyF+120",
    "2026-12-31 19:45:38 +0200 stall: main thread busy 8099 ms (screen none, last action tick.index 2001 ms, main cpu 122 ms)",
    "2026-12-31 19:46:00 +0200 stall: main thread busy 1500 ms (screen none, last action tick.menu_bar 1 s ago, main cpu 0 ms)",
    "2026-12-31 20:00:00 +0200 stall: main thread waiting 1002 ms (state waiting, watch late 0 ms, pageins 0, load 1.0 of 10),"
    " top frames: libsystem_kernel.dylib`mach_msg2_trap+8",
    "2026-12-31 20:00:40 +0200 watch: a wait of 41000 ms crossed sleep (40 s asleep), not a stall",
]


def test_pb472_wait_stack_line_is_parsed_and_no_stall():
    w = stall_report.wait_stacks(WAIT_LOG)
    assert len(w) == 4
    first = w[0]
    assert first["ms"] == 1003 and first["state"] == "waiting" and first["late_ms"] == 4 and first["pageins"] == 0
    assert first["load"] == "3.1 of 10"
    # frames split on " < " only: an Objective-C symbol keeps its space
    assert first["frames"][1] == "Foundation`-[NSConcreteFileHandle readDataToEndOfFile]+60"
    assert first["frames"][-1] == "-[NSApplication run]+12"
    # the new line is neither a stall nor a 30 s stack (no double count)
    assert len(stall_report.stalls(WAIT_LOG)) == 4 and stall_report.stack_owners(WAIT_LOG) == []


def test_pb472_frame_key_is_the_leaf_and_the_first_app_frame_without_offsets():
    w = stall_report.wait_stacks(WAIT_LOG)
    assert stall_report.frame_key(w[0]["frames"]) == "libsystem_kernel.dylib`read < " + PS
    assert stall_report.frame_key(w[0]["frames"]) == stall_report.frame_key(w[1]["frames"])     # other offsets, same place
    assert stall_report.frame_key(w[3]["frames"]) == "libsystem_kernel.dylib`mach_msg2_trap"    # no app frame
    assert stall_report.frame_key([]) == "none readable"
    # a release build may name its own frames only by the nearest exported symbol: there the offset is the place
    # (atos with that build names it), so it stays, and two places stay apart
    a = ["libsystem_kernel.dylib`read+8", "LiveTips`_mh_execute_header+81234", "LiveTips`_mh_execute_header+90000"]
    b = ["libsystem_kernel.dylib`read+12", "LiveTips`_mh_execute_header+55555"]
    assert stall_report.frame_key(a) == "libsystem_kernel.dylib`read < LiveTips`_mh_execute_header+81234"
    assert stall_report.frame_key(a) != stall_report.frame_key(b)


def test_pb472_stack_belongs_to_the_next_stall_and_an_orphan_to_none():
    w = stall_report.wait_stacks(WAIT_LOG)
    assert [x["stall"]["ms"] if x["stall"] else None for x in w] == [1853, 2050, 8099, None]   # the last crossed sleep
    assert w[2]["stall"]["action"] == "tick.index"


def test_pb472_groups_by_top_frames_and_state_and_counts_stalls_without_a_stack(tmp_path, capsys):
    g = stall_report.wait_groups(WAIT_LOG)
    key = "libsystem_kernel.dylib`read < " + PS
    assert g["frames"][key]["stalls"] == 2 and g["frames"][key]["max_ms"] == 2050
    assert g["state"]["waiting"]["stalls"] == 2 and g["state"]["running"]["stalls"] == 1
    assert "libsystem_kernel.dylib`mach_msg2_trap" not in g["frames"]       # an orphan is no stall
    log = tmp_path / "app.log"
    log.write_text("\n".join(WAIT_LOG), encoding="utf-8")
    assert stall_report.main([str(log), "--groups"]) == 0
    out = capsys.readouterr().out
    for word in ("by top frames (stacks of waits of 1 s or longer)", key, "by main thread state", "watch late 900 ms",
                 "stalls of 1000 ms or longer without a stack: 1 of 4", "stacks with no stall (crossed sleep or cut off): 1"):
        assert word in out, word
