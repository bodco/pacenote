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
