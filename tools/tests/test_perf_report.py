import importlib.util
import json
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("perf_report", Path(__file__).resolve().parents[1] / "perf_report.py")
perf_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(perf_report)


def line(phase, app, recorder=None, other=200.0, gpu=40, thermal="nominal", main=None, at="2026-12-24T10:00:00Z"):
    roles = {"app": {"n": 1, "cpu_pct": app, "mem_mb": 300, "disk_mb": 0.5, "wakeups_s": 10, "mw": 100}}
    if main is not None:
        roles["app"]["main_cpu_pct"] = main
    if recorder is not None:
        roles["recorder"] = {"n": 1, "cpu_pct": recorder, "mem_mb": 2400, "disk_mb": 1.0, "wakeups_s": 5, "mw": 900}
    return json.dumps({"at": at, "phase": phase, "cores": 10, "power": "battery", "thermal": thermal, "mem_pressure": "normal",
                       "swap_used_mb": 120, "load1": 3.2, "sys_cpu_pct": other + app + (recorder or 0), "other_cpu_pct": other,
                       "gpu_pct": gpu, "roles": roles, "sampler_ms": 3})


PERF = "\n".join([
    line("idle", 40.0, other=50.0),
    json.dumps({"at": "2026-12-24T10:00:00Z", "event": "call_start", "features": {"type": "sales", "recording": True}}),
    line("call", 10.0, 100.0, main=8.0),
    line("call", 30.0, 140.0, thermal="serious", gpu=80, main=25.0),
    line("call", 20.0, 120.0, main=12.0),
    line("after_call", 60.0, other=20.0),
    line("idle", 2.0, other=10.0),
])
CALLS = json.dumps({"at": "2026-12-24T10:30:00Z", "minutes": 30.0, "samples": 360, "pacenote_cpu_avg": 140.0, "pacenote_cpu_max": 170.0,
                    "other_cpu_avg": 200.0, "other_cpu_max": 400.0, "gpu_avg": 53, "gpu_max": 80, "main_cpu_avg": 15.0, "main_cpu_max": 25.0,
                    "thermal_worst": "serious", "mem_pressure_worst": "normal", "asr_rtf": 0.41,
                    "roles": {"recorder": {"cpu_avg": 120.0}, "app": {"cpu_avg": 20.0}}})
RECORDER = """2026-12-24 10:01:00 +0200 perf 1m: decode 12.5 s, decodes 9, retries temperature 1 language 2 script 0, language detector 3 (0.6 s), phrases 9 mean 5.1 s, model duty 22%
2026-12-24 10:02:00 +0200 perf 1m: decode 30.0 s, decodes 11, retries temperature 0 language 0 script 1, language detector 2 (0.4 s), phrases 11 mean 6.3 s, model duty 51%
"""
APP = """2026-12-24 10:05:00 +0200 stall: main thread busy 412 ms (screen call, last action tick.calendar 398 ms)
2026-12-24 10:06:00 +0200 stall: main thread busy 300 ms (screen home)
2026-12-24 10:07:00 +0200 stall: main thread stalled for 30 s, top frames: LiveTips`a+4 < libsystem`b+8
2026-12-24 10:30:00 +0200 call: energy 450 mW average (app, recorder, tips engine), power battery
"""
VERSIONS = "Pacenote 0.36.2 (5040)\nhardware: model=Mac14,2 chip=Apple M2 memory=8 GB cores=8 (4 performance, 4 efficiency) low_power_mode=off\n"


def make(folder):
    (folder / "logs").mkdir(parents=True)
    (folder / "versions.txt").write_text(VERSIONS, encoding="utf-8", newline="")
    (folder / "logs" / "perf.jsonl").write_text(PERF + "\n", encoding="utf-8", newline="")
    (folder / "logs" / "perf-calls.jsonl").write_text(CALLS + "\n", encoding="utf-8", newline="")
    (folder / "logs" / "recorder.log").write_text(RECORDER, encoding="utf-8", newline="")
    (folder / "logs" / "app.log").write_text(APP, encoding="utf-8", newline="")
    (folder / "logs" / "secret.log").write_text("never read", encoding="utf-8", newline="")


def test_calls_are_split_by_their_start_line_and_phase():
    rows = perf_report.json_lines([PERF])
    calls, after, idle = perf_report.split_calls(rows)
    assert len(calls) == 1 and len(calls[0]["rows"]) == 3 and calls[0]["features"] == {"type": "sales", "recording": True}
    assert len(after) == 1 and len(idle) == 2


def test_lines_of_an_older_build_without_a_phase_are_a_call():
    old = [{"at": "x", "roles": {"app": {"cpu_pct": 5.0, "mem_mb": 1}}}] * 2
    calls, after, idle = perf_report.split_calls(old)
    assert len(calls) == 1 and len(calls[0]["rows"]) == 2 and not after and not idle


def test_an_older_export_is_split_into_calls_where_the_lines_pause():
    def row(at):
        return {"at": at, "roles": {"app": {"cpu_pct": 5.0, "mem_mb": 1}}}
    old = [row("2026-12-20T10:00:00Z"), row("2026-12-20T10:00:05Z"), row("2026-12-20T10:00:10Z"),
           row("2026-12-20T14:30:00Z"), row("2026-12-20T14:30:05Z")]
    calls, _, _ = perf_report.split_calls(old)
    assert [len(c["rows"]) for c in calls] == [3, 2]


def test_a_cancelled_call_is_no_call():
    def row(at, phase):
        return {"at": at, "phase": phase, "roles": {"app": {"cpu_pct": 5.0, "mem_mb": 1}}}
    rows = [{"at": "2026-12-25T10:00:00Z", "event": "call_start", "features": {"resumed": True}},
            row("2026-12-25T10:00:05Z", "call"), {"at": "2026-12-25T10:00:07Z", "event": "call_cancel"},
            row("2026-12-25T10:01:07Z", "idle"),
            {"at": "2026-12-25T11:00:00Z", "event": "call_start", "features": {"type": "general"}},
            row("2026-12-25T11:00:05Z", "call")]
    calls, after, idle = perf_report.split_calls(rows)
    assert len(calls) == 1 and calls[0]["features"] == {"type": "general"} and len(idle) == 1 and not after


def test_role_average_counts_a_missing_role_as_zero():
    rows = perf_report.json_lines([line("call", 10.0, 100.0), line("call", 30.0)])
    s = perf_report.role_stats(rows)
    assert s["recorder"]["avg"] == 50.0 and s["recorder"]["max"] == 100.0 and s["recorder"]["share"] == 0.5
    assert s["app"]["avg"] == 20.0 and s["app"]["mem_max"] == 300


def test_machine_stats_take_the_worst_state():
    calls, _, _ = perf_report.split_calls(perf_report.json_lines([PERF]))
    m = perf_report.machine_stats(calls[0]["rows"])
    assert m["thermal"] == "serious" and m["pressure"] == "normal" and max(m["gpu"]) == 80 and m["battery"] == 1.0
    assert m["pacenote"] == [110.0, 170.0, 140.0] and m["main"] == [8.0, 25.0, 12.0]


def test_recorder_and_app_logs():
    r = perf_report.recorder_stats([RECORDER])
    assert r["minutes"] == 2 and r["duty_max"] == 51 and r["retries_temperature"] == 1 and r["retries_language"] == 2 and r["detector"] == 5
    assert perf_report.recorder_stats(["nothing here"]) is None
    na = perf_report.recorder_stats([RECORDER.replace("temperature 1", "temperature n/a").replace("temperature 0", "temperature n/a")])
    assert na["retries_temperature"] is None
    a = perf_report.app_stats([APP])
    assert a["stalls"] == [412, 300] and a["actions"] == {"tick.calendar": 412} and a["energy"] == [450]
    assert a["frames"] == [["LiveTips`a+4", "libsystem`b+8"]]


def test_report_from_a_folder_and_from_a_zip(tmp_path):
    folder = tmp_path / "Pacenote-diagnostics-2026-12-24-1030"
    make(folder)
    text = perf_report.report(perf_report.read_export(folder))
    for want in ["hardware: model=Mac14,2", "| recorder | 120.0 |", "type=sales", "Worst thermal state serious", "2 minutes measured",
                 "2 stalls over 250 ms", "last action tick.calendar", "Long run, top frames: LiveTips`a+4", "140.0 / 170.0", "recorder 120.0",
                 "2 lines, 1 of them busy minutes"]:
        assert want in text, want
    assert "never read" not in text
    z = tmp_path / "export.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for f in folder.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(tmp_path).as_posix())
    assert perf_report.report(perf_report.read_export(z)) == text


def test_rotated_copies_are_read_oldest_first(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "perf.jsonl.1").write_text(json.dumps({"event": "call_start", "features": {}}) + "\n" + line("call", 1.0) + "\n", encoding="utf-8", newline="")
    (tmp_path / "logs" / "perf.jsonl").write_text(line("call", 3.0) + "\n", encoding="utf-8", newline="")
    calls, _, _ = perf_report.split_calls(perf_report.json_lines(perf_report.read_export(tmp_path)["perf"]))
    assert len(calls) == 1 and [r["roles"]["app"]["cpu_pct"] for r in calls[0]["rows"]] == [1.0, 3.0]


def test_an_empty_export_still_gives_a_report(tmp_path):
    text = perf_report.report(perf_report.read_export(tmp_path))
    assert "not in this export" in text and "No call totals" in text and "No perf 1m lines." in text


def test_main_writes_the_report_with_lf(tmp_path):
    folder = tmp_path / "e"
    make(folder)
    out = tmp_path / "r.md"
    assert perf_report.main([str(folder), "--out", str(out)]) == 0
    assert b"\r" not in out.read_bytes() and out.read_text(encoding="utf-8").startswith("# Pacenote performance report")
