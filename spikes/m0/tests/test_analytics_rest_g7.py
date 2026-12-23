"""Parity G7, the rest: tip_shown from the Windows tips window (AnalyticsTracker.tipLine), the local usage log of
schema 1 (UsageLog) and the weekly schema 1 batch (TelemetrySender.tick, Telemetry.batch and .due). Never the words
of a card. Example people: Mike and Emily.
"""
import json
import time
from pathlib import Path

import pytest

from livetips_m0 import analytics as an
from livetips_m0 import app_settings

REPO = Path(__file__).resolve().parents[3]
RULES = REPO / "rules"
NOW = 1797854400.0          # 2026-12-21T12:00:00Z
DAY = 86400


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setenv("LT_SUPPORT_DIR", str(d))
    monkeypatch.setattr(an, "RULES", RULES)
    monkeypatch.setattr(app_settings, "SCHEMA_PATH", RULES / "settings.schema.json")
    an._CAT.update(path=None, cat=None)
    an._USAGE.update(path=None, events=None)
    return d


def queued(d):
    an.seal(d, an.header_of(d, app_version="0.25.0", ui_lang="en", line="prod", now=NOW), NOW + 1)
    return [e for b in an.batches(d) for e in an.read_batch(b)[1]["events"]]


def usage_lines(d):
    return [json.loads(l) for f in sorted((d / "usage").glob("*.jsonl")) for l in f.read_text(encoding="utf-8").splitlines()]


def test_tip_shown_once_per_card_never_its_text(data, tmp_path):
    an.consent(data, True, {}, None, {}, NOW)
    tips = tmp_path / "call.tips.jsonl"
    lines = [{"kind": "tip", "uid": "t1", "gist": "Ask Mike what Friday depends on"},
             {"kind": "tip", "uid": "t1", "gist": "Ask Mike what Friday depends on"},   # the same card again
             {"kind": "risk", "uid": "r1", "partial": True},                           # still being written
             {"kind": "answer", "uid": "sos1"},                                        # HELP NOW: no tip_shown
             {"kind": "notice", "uid": "n1"}]
    tips.write_text("\n".join(json.dumps(l) for l in lines) + "\n", encoding="utf-8", newline="")
    assert an.tips_shown(data, tips, now=NOW)["new"] == 1
    # the window gets more lines: only the new card counts
    with open(tips, "a", encoding="utf-8", newline="") as f:
        f.write(json.dumps({"kind": "risk", "uid": "r1", "gist": "Emily may leave"}) + "\n")
    assert an.tips_shown(data, tips, now=NOW + 5)["new"] == 1
    assert an.tips_shown(data, tips, now=NOW + 9)["new"] == 0
    shown = [e for e in queued(data) if e["e"] == "tip_shown"]
    assert [e["p"]["kind"] for e in shown] == ["tip", "risk"]
    assert all(set(e["p"]) == {"kind", "provider"} for e in shown)
    assert "Mike" not in json.dumps(shown) and "Emily" not in json.dumps(shown)
    # the local log of schema 1 keeps its own parameters only
    assert [(l["e"], l["p"]) for l in usage_lines(data)] == [("tip_shown", {"kind": "tip"}), ("tip_shown", {"kind": "risk"})]


def test_the_usage_log_follows_the_usage_log_setting(data):
    (data / "settings.json").write_text(json.dumps({"usageLog": False}), encoding="utf-8")
    an.track(data, "search_calls", {}, now=NOW)
    assert not (data / "usage").exists() or usage_lines(data) == []
    (data / "settings.json").write_text(json.dumps({"usageLog": True}), encoding="utf-8")
    an.track(data, "search_calls", {}, now=NOW)
    an.track(data, "screen_view", {}, scr="home", now=NOW)        # v2 only: not in the schema 1 list
    assert [l["e"] for l in usage_lines(data)] == ["search_calls"]
    assert an.usage_line("tip_shown", {"kind": "x" * 81}, NOW) is None
    assert an.usage_line("tip_shown", {"text": "Emily said"}, NOW) is None


def test_week_due_as_the_mac(data):
    s = {"since": "2026-12-01", "sent_until": "", "sent_at": ""}
    assert an.week_due(s, NOW) == ("2026-12-01", an.local_day(NOW - DAY))
    s = {"since": "2026-12-01", "sent_until": "2026-12-13", "sent_at": an.iso(NOW - 3 * DAY)}
    assert an.week_due(s, NOW) is None                                      # sent 3 days ago
    s["sent_at"] = an.iso(NOW - 8 * DAY)
    assert an.week_due(s, NOW) == ("2026-12-14", an.local_day(NOW - DAY))
    assert an.week_due({"since": "", "sent_until": "", "sent_at": ""}, NOW) is None


def test_weekly_batch_goes_to_the_server_then_waits_a_week(data):
    an.consent(data, True, {}, None, {}, NOW - 10 * DAY)
    an.track(data, "search_calls", {}, now=NOW - 5 * DAY)
    an.track(data, "rec_saved", {"kind": "audio", "minutes": 12}, now=NOW - 4 * DAY)
    an.track(data, "search_calls", {}, now=NOW)                             # today: not a complete day
    sent = []

    def post(url, body):
        sent.append((url, json.loads(body)))
        return 202
    out = an.weekly(data, "https://api.example.com", "0.25.0", "en", now=NOW, post=post)
    assert out["sent"] and out["to"] == "server" and out["lines"] == 2
    url, b = sent[0]
    assert url == "https://api.example.com/v1/telemetry/batch"
    assert b["schema"] == 1 and b["install"] and b["app_version"] == "0.25.0" and set(b["routes"]) == {"prep", "tips", "after"}
    assert [(e["e"], e["p"]) for e in b["events"]] == [("search_calls", {}), ("rec_saved", {"kind": "audio", "minutes": 12})]
    assert all(len(e["d"]) == 10 and "t" not in e for e in b["events"])
    assert an.weekly(data, "https://api.example.com", "0.25.0", now=NOW + DAY, post=post)["why"] == "not_due"
    assert usage_lines(data)[-1]["e"] == "telemetry_sent" and usage_lines(data)[-1]["p"] == {"lines": 2, "to": "server"}


def test_weekly_falls_back_to_the_worker_only_when_the_server_is_down(data):
    an.consent(data, True, {}, None, {}, NOW - 10 * DAY)
    calls = []

    def post(answers):
        def f(url, body):
            calls.append(url)
            return answers[len(calls) - 1]
        return f
    out = an.weekly(data, "https://api.example.com", "0.25.0", worker="https://w.example.com/v1/batch", now=NOW, post=post([429]))
    assert out["why"] == "later" and calls == ["https://api.example.com/v1/telemetry/batch"]
    calls.clear()
    out = an.weekly(data, "https://api.example.com", "0.25.0", worker="https://w.example.com/v1/batch", now=NOW, post=post([503, 200]))
    assert out["to"] == "worker" and calls[1] == "https://w.example.com/v1/batch"
    # off: nothing goes
    an.consent(data, False, {}, None, {}, NOW)
    assert an.weekly(data, "https://api.example.com", "0.25.0", now=NOW + 9 * DAY, post=post([202]))["why"] == "off"


def test_show_what_is_sent_has_the_weekly_count(data):
    an.consent(data, True, {}, None, {}, NOW - 10 * DAY)
    an.track(data, "search_calls", {}, now=NOW - 2 * DAY)
    an.preview(data, an.header_of(data, app_version="0.25.0", ui_lang="en", line="prod", now=NOW), NOW)
    o = json.loads((data / "usage" / "next-batch.json").read_text(encoding="utf-8"))
    assert o["weekly_counts"]["schema"] == 1 and [e["e"] for e in o["weekly_counts"]["events"]] == ["search_calls"]
