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


def test_rest_fails_on_a_stall_and_needs_a_window(tmp_path):
    p = tmp_path / "app.log"
    p.write_text("\n".join(LOG), encoding="utf-8")
    assert stall_report.main([str(p), "--rest", "--since", "2026-12-01 10:00", "--until", "2026-12-01 10:10"]) == 1
    assert stall_report.main([str(p), "--rest", "--since", "2026-12-01 10:01", "--until", "2026-12-01 10:10"]) == 0
    assert stall_report.main([str(p), "--rest"]) == 2


def test_main_prints_table(tmp_path, capsys):
    p = tmp_path / "app.log"
    p.write_text("\n".join(LOG), encoding="utf-8")
    assert stall_report.main([str(p)]) == 0
    out = capsys.readouterr().out
    assert "home" in out and "total" in out
