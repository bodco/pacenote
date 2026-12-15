"""PB-122 graph-T12b (SX3 5.6): the emitters send `storage_mode` on call_quality and tip_scored. An M1 call carries
`local`. The Python side (quality.py) records the mode in the quality file's `call` section when the call ends; the
Swift side (CallQualityEvents, checked by CoreChecks storageModePB122) reads it, with `local` for a file from before the
field. store, source_mix and retrieval counts have no producer in the app yet (M2 and M3 are later tasks), so nothing
is emitted for them here."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CAT = yaml.safe_load((ROOT / "rules" / "analytics.yaml").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT / "spikes" / "m0"))
from livetips_m0 import quality  # noqa: E402


def _run(tmp_path, *extra, write=True):
    md = tmp_path / "2026-12-10-call.app.md"
    md.write_text("# call\n", encoding="utf-8")
    args = ["--md", str(md), "--minutes", "30", "--type", "sales", "--brief", "chosen", *extra]
    if write:
        args.append("--write")
    assert quality.main(args) == 0
    return json.loads((tmp_path / "2026-12-10-call.app.quality.json").read_text(encoding="utf-8"))


def test_catalog_lists_storage_mode_on_both_events_with_a_closed_enum():
    assert CAT["enums"]["storage_mode"] == ["local", "server", "server_copy"]
    for ev in ("call_quality", "tip_scored"):
        assert CAT["events"][ev]["storage_mode"] == "storage_mode", ev
    assert tuple(CAT["enums"]["storage_mode"]) == quality.STORAGE_MODES


def test_an_m1_call_records_local(tmp_path):
    assert _run(tmp_path)["call"]["storage_mode"] == "local"


def test_the_mode_can_be_handed_over_at_the_end_of_the_call(tmp_path):
    assert _run(tmp_path, "--storage-mode", "server")["call"]["storage_mode"] == "server"


def test_a_rerun_keeps_the_mode_the_call_ended_with(tmp_path):
    _run(tmp_path, "--storage-mode", "server_copy")
    assert _run(tmp_path)["call"]["storage_mode"] == "server_copy"


def test_an_unknown_mode_is_refused_not_relabelled(tmp_path):
    with pytest.raises(SystemExit):
        _run(tmp_path, "--storage-mode", "cloud")


def test_a_stored_unknown_mode_falls_back_to_local_only_in_the_file(tmp_path):
    target = tmp_path / "2026-12-10-call.app.quality.json"
    target.write_text(json.dumps({"call": {"storage_mode": "cloud"}}), encoding="utf-8")
    assert _run(tmp_path)["call"]["storage_mode"] == "local"


def test_swift_emitter_sends_it_on_both_events_and_the_engine_passes_it():
    core = (ROOT / "app" / "Sources" / "LiveTipsCore" / "CallQualityEvents.swift").read_text(encoding="utf-8")
    assert core.count('p["storage_mode"] = m') == 2
    assert 'storageMode(call["storage_mode"])' in core
    checks = (ROOT / "app" / "Sources" / "CoreChecks" / "CallUsageChecks.swift").read_text(encoding="utf-8")
    assert re.search(r"^\s+storageModePB122\(\)", checks, re.M)
