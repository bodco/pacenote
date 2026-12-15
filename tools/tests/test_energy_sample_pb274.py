"""PB-274 (acceptance 5): tools/energy_sample.py averages top's POWER and %CPU per process group, skipping top's first
sample (it has nothing to compare with and shows 0)."""
import importlib.util
from pathlib import Path

SRC = Path(__file__).absolute().parents[1] / "energy_sample.py"
spec = importlib.util.spec_from_file_location("energy_sample_pb274", SRC)
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

TOP = """Processes: 612 total
Load Avg: 1.2
PID    POWER %CPU
101    0.0   0.0
202    0.0   0.0
Processes: 612 total
PID    POWER %CPU
101    2.0   1.5
202    10.0  40.0
203    4.0   8.0
999    50.0  90.0
Processes: 612 total
PID    POWER %CPU
101    4.0   2.5
202    12.0  44.0
"""


def test_averages_per_group_without_the_first_sample():
    r = E.parse_top(TOP, {"app": {101}, "recorder": {202, 203}})
    assert r["samples"] == 2
    assert r["app"] == {"power_avg": 3.0, "cpu_avg": 2.0}
    assert r["recorder"] == {"power_avg": 13.0, "cpu_avg": 46.0}      # (10+4 + 12) / 2, (40+8 + 44) / 2


def test_no_samples_gives_zero():
    r = E.parse_top("PID POWER %CPU\n101 0.0 0.0\n", {"app": {101}})
    assert r["samples"] == 0 and r["app"] == {"power_avg": 0.0, "cpu_avg": 0.0}
