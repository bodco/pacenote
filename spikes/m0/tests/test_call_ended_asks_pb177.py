"""PB-177: call_ended.asks (app: CallAsks.count over the tips file at the end of the call) and call_quality.asks
(quality.asks over report.jl of the same file) are one count. CoreChecks callAsksPB177 reads the same fixture and
expects the same number in the call_ended payload; this pins the Python side so the two cannot drift apart."""
import json
from pathlib import Path

from livetips_m0 import quality
from livetips_m0.report import jl

FIX = Path(__file__).parent / "fixtures" / "call_asks_pb177.json"


def test_quality_asks_counts_what_call_ended_counts(tmp_path):
    fx = json.loads(FIX.read_text("utf-8"))
    tips = tmp_path / "2026-12-04-1539-weekly-sync.app.tips.jsonl"
    tips.write_text("\n".join(fx["lines"]), encoding="utf-8")       # no newline after the half-written last line
    assert quality.asks(jl(tips))["asks"] == fx["asks"] == 3
