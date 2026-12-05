"""PB-177: call_ended.asks (app, CallAsks in CallQualityEvents.swift) and call_quality.asks (quality.asks) are one
count. The app side is pinned by CoreChecks callAsksPB177 on the same rows; this pins the Python side so the two
definitions cannot drift apart."""
import json

from livetips_m0 import quality

ROW1 = {"kind": "situation", "asks": [{"what": "Confirm the release date", "type": "question"},
                                      {"what": "Share  the agenda", "type": "request"},
                                      {"what": "Your update", "type": "update"}]}
ROW2 = {"kind": "situation", "asks": [{"what": "confirm the release   date", "type": "question", "unheard": True},
                                      {"what": "Who signs?", "type": "question"}]}
CARD = {"kind": "tip", "uid": "t1", "asks": [{"what": "x"}]}


def test_quality_asks_counts_what_call_ended_counts():
    recs = [json.loads(json.dumps(r)) for r in (ROW1, ROW2, ROW1, CARD)]
    assert quality.asks(recs)["asks"] == 3
