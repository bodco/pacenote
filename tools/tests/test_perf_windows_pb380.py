"""PB-380 (parity H14b): the Windows shell writes logs/perf.jsonl in the Mac's line shape, the hardware line reaches
versions.txt, and tools that read the Mac's logs keep working on the Windows ones."""
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
PERF_RS = (ROOT / "win/app/src-tauri/src/perf.rs").read_text(encoding="utf-8")
PERF_SWIFT = (ROOT / "app/Sources/LiveTipsCore/PerfSampler.swift").read_text(encoding="utf-8")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# The Mac's second wave (PerfReading, after PB-380): top-level keys Windows does not write yet (parity H14b, limit 6).
MAC_SECOND_WAVE = {"phase", "sys_cpu_pct", "other_cpu_pct", "gpu_pct"}


def test_the_windows_line_has_the_macs_top_level_keys():
    body = PERF_SWIFT.split("public func line() -> String {", 1)[1].split("var rs:", 1)[0]
    mac = set(re.findall(r'"(\w+)":', body)) | set(re.findall(r'o\["(\w+)"\]\s*=', body)) | {"roles"}
    win = set(re.findall(r'o\.insert\("(\w+)"', PERF_RS))
    win -= {"n", "cpu_pct", "mem_mb"}
    assert MAC_SECOND_WAVE <= mac, (MAC_SECOND_WAVE - mac)
    assert mac - MAC_SECOND_WAVE == win, ((mac - MAC_SECOND_WAVE) ^ win)


def test_the_per_role_keys_and_role_names_are_the_macs():
    for k in ("n", "cpu_pct", "mem_mb"):
        assert f'"{k}"' in PERF_SWIFT and f'o.insert("{k}"' in PERF_RS
    swift = re.search(r"static let names = \[(.*?)\]", PERF_SWIFT, re.S).group(1)
    rust = re.search(r"ROLE_NAMES: \[&str; \d+\] = \[(.*?)\]", PERF_RS, re.S).group(1)
    assert re.findall(r'"(\w+)"', swift) == re.findall(r'"(\w+)"', rust)


def test_the_rotation_is_one_megabyte_three_copies_and_the_macs_is_wider():
    # the Mac's log also runs outside a call since its second wave, so it keeps more: 2 MB and 5 copies
    assert "maxBytes: Int64 = 2_000_000" in PERF_SWIFT and "keep = 5" in PERF_SWIFT
    assert "MAX_BYTES: u64 = 1_000_000" in PERF_RS and "KEEP: usize = 3" in PERF_RS
    assert 'fileName = "perf.jsonl"' in PERF_SWIFT and 'FILE_NAME: &str = "perf.jsonl"' in PERF_RS


def test_the_hardware_line_lands_in_versions_txt_on_its_own_row():
    sys.path.insert(0, str(ROOT / "spikes" / "m0"))
    try:
        diagnostics = _load("diagnostics_pb380", ROOT / "spikes/m0/livetips_m0/diagnostics.py")
    finally:
        sys.path.pop(0)
    hw = "hardware: model=LENOVO 21HD chip=Intel(R) Core(TM) i7-1370P memory=32 GB cores=20 low_power_mode=off"
    head = diagnostics.header({"app_version": "0.2.0", "line": "prod\n" + hw})
    rows = head.split("\n")
    assert rows[0].startswith("=== diagnostics") and rows[0].endswith("line=prod")
    assert rows[1] == hw


def test_the_stall_report_ignores_the_call_cpu_line():
    sr = _load("stall_report_pb380", ROOT / "tools/stall_report.py")
    line = "2026-12-24 10:00:00 +0200 call: cpu time 100 s over 100 s, 100% of a core on average (app 20 s, recorder 60 s, tips engine 10 s, other 10 s), power ac"
    assert not sr.LINE.match(line) and not sr.BEAT.match(line) and not sr.SWITCH.match(line)


def test_no_em_dash_in_the_new_files():
    dash = chr(0x2014)
    assert dash not in PERF_RS
    assert dash not in Path(__file__).read_text(encoding="utf-8")
