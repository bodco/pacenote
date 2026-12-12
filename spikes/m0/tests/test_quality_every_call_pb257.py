"""PB-257: on the owner's Mac every call over 5 minutes gets the judge. A day or week cap queues it for the night
(01:00 to 06:00 local) instead of skipping it, a night run holds no cap slot and has its own cost cap and log, and a
rehearsal never takes a slot. After the call a tip counts as used when the PM said something close to it within 60 s
(bge-m3 similarity, rules/quality.yaml > local.said). A weekly summary per call type goes next to the cap slots.
All fixtures are synthetic (Mike and Emily)."""
import datetime as dt
import json

import pytest

from livetips_m0 import call_layout
from livetips_m0 import quality as q
from livetips_m0 import quality_judge as qj
from livetips_m0 import quality_weekly as qw
from livetips_m0.providers import FakeProvider
from livetips_m0.transcript import load_call

TZ = dt.timezone(dt.timedelta(hours=2))
DAY = dt.datetime(2026, 12, 8, 15, 0, tzinfo=TZ)            # a working afternoon
NIGHT = dt.datetime(2026, 12, 9, 2, 0, tzinfo=TZ)           # inside 01:00 to 06:00
MORNING = dt.datetime(2026, 12, 9, 8, 0, tzinfo=TZ)         # after the night window
GOOD = {"useful": 4, "timely": True, "correct": "yes", "concrete": True, "redundant": False, "reason_code": "good",
        "reason": "Gave the date before Emily asked."}


def _answer(model, user):
    if "HINTS SHOWN AT" in user:
        return json.dumps({"missed": []})
    return json.dumps(GOOD)


def _call(d, stem, n_lines=120, n_tips=6):
    d.mkdir(parents=True, exist_ok=True)
    md = d / (stem + ".md")
    rows = ["# Live transcript: weekly", ""]
    for i in range(n_lines):
        rows.append("[10:{:02d}:{:02d}] {} (en): line {}".format(i * 6 // 60, i * 6 % 60, "Me" if i % 2 else "Mike", i))
    md.write_text("\n".join(rows) + "\n", encoding="utf-8")
    recs = []
    for i in range(n_tips):
        t = "10:{:02d}:30".format(i)
        recs.append({"engine": "app", "kind": "tip", "uid": "t{}".format(i), "src": t, "at": t, "gist": "g{}".format(i),
                     "phrase": "p"})
    call_layout.sidecar_mk(d / stem, ".tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs),
                                                              encoding="utf-8")
    return md


def _a(md, state, *extra, minutes="42", brief="chosen", ctype="general", ended=None):
    argv = ["--md", str(md), "--minutes", minutes, "--brief", brief, "--type", ctype, "--state-dir", str(state),
            "--route", "api"] + (["--ended", ended] if ended else []) + list(extra)
    captured = {}
    orig = qj.run

    def fake(a, provider, rules=None, now=None, restore=True):
        captured["a"] = a
        return {"state": "x"}
    qj.run = fake
    try:
        qj.main(argv, provider=object())
    finally:
        qj.run = orig
    return captured["a"]


def _q(md):
    return json.loads(call_layout.sidecar(md.parent / md.name[:-3], ".quality.json").read_text(encoding="utf-8"))


def _slots(state):
    p = state / "quality-slots.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


@pytest.fixture(autouse=True)
def _no_route_env(monkeypatch):
    for k in ("LT_AI_ROUTE", "LT_AI_STATE"):
        monkeypatch.delenv(k, raising=False)


# --- criterion 1: every owner call --------------------------------------------------------------------------------------

def test_rehearsal_takes_no_cap_slot_so_the_real_call_is_judged(tmp_path):
    """The 08.12 case: a rehearsal started as type auto arrives as `general`. It must not be judged nor hold the day's
    slot, so the real call after it is judged the same day."""
    reh = _call(tmp_path / "r", "2026-12-08-1700-rehearsal-acme-pricing-call.app")
    real = _call(tmp_path / "c", "2026-12-08-1930-acme-pricing-call.app")
    j = qj.run(_a(reh, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    assert j["why"] == "call_type" and j["state"] == "not_eligible"
    assert _slots(tmp_path) == []
    j2 = qj.run(_a(real, tmp_path, "--owner"), FakeProvider(_answer), now=DAY + dt.timedelta(hours=2))
    assert j2["state"] == "done" and j2["why"] == "judged"


def test_a_call_about_a_rehearsal_is_not_a_rehearsal(tmp_path):
    md = _call(tmp_path, "2026-12-08-1000-plan-the-release-rehearsal-review.app")
    assert qj.is_rehearsal(md) is False
    assert qj.is_rehearsal(tmp_path / "2026-12-08-rehearse-acme" / ".work" / "x.quality.json") is True


def test_owner_call_of_six_minutes_without_a_brief_is_judged(tmp_path):
    md = _call(tmp_path, "2026-12-08-1000-standup.app")
    j = qj.run(_a(md, tmp_path, "--owner", minutes="6", brief="none"), FakeProvider(_answer), now=DAY)
    assert j["state"] == "done"
    # without --owner the default rules still apply (other users pay on their own route)
    md2 = _call(tmp_path / "u", "2026-12-08-1100-standup.app")
    assert qj.run(_a(md2, tmp_path / "u", minutes="6", brief="none"), FakeProvider(_answer), now=DAY)["why"] == "short"


def test_owner_short_call_with_about_fifty_lines_is_judged(tmp_path):
    """Review r1: a 5 to 6 minute call has about 55 to 65 lines; the owner's min_lines lets it through."""
    md = _call(tmp_path, "2026-12-08-1000-standup.app", n_lines=50)
    assert qj.run(_a(md, tmp_path, "--owner", minutes="6"), FakeProvider(_answer), now=DAY)["state"] == "done"
    md2 = _call(tmp_path / "f", "2026-12-08-1100-standup.app", n_lines=30)
    assert qj.run(_a(md2, tmp_path / "f", "--owner", minutes="6"), FakeProvider(_answer), now=DAY)["why"] == "few_lines"


def test_owner_call_under_five_minutes_and_empty_calls_are_still_skipped(tmp_path):
    md = _call(tmp_path, "2026-12-08-1000-standup.app")
    assert qj.run(_a(md, tmp_path, "--owner", minutes="4"), FakeProvider(_answer), now=DAY)["why"] == "short"
    md2 = _call(tmp_path / "f", "2026-12-08-1100-standup.app", n_tips=1)
    assert qj.run(_a(md2, tmp_path / "f", "--owner"), FakeProvider(_answer), now=DAY)["why"] == "few_tips"


def test_capped_owner_call_is_queued_for_the_night_and_judged_there_without_a_slot(tmp_path):
    first = _call(tmp_path / "a", "2026-12-08-1000-weekly.app")
    second = _call(tmp_path / "b", "2026-12-08-1400-review.app")
    assert qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)["state"] == "done"
    prov = FakeProvider(_answer)
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), prov, now=DAY)
    assert j["state"] == "queued" and j["why"] == "day_cap" and j["queued_for"] == "night" and prov.calls == []
    assert [r["stem"] for r in _slots(tmp_path)] == ["2026-12-08-1000-weekly.app"]   # the queue holds no slot
    # in the morning before the night it stays queued and nothing is sent
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), prov, now=DAY + dt.timedelta(hours=3))
    assert j["state"] == "queued" and prov.calls == []
    # at night: judged, still no slot, the cost logged in the night log
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), prov, now=NIGHT)
    assert j["state"] == "done" and j["why"] == "judged" and j["night"] == "2026-12-09" and prov.calls
    assert [r["stem"] for r in _slots(tmp_path)] == ["2026-12-08-1000-weekly.app"]
    log = [json.loads(x) for x in (tmp_path / "quality-night.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(log) == 1 and log[0]["night"] == "2026-12-09" and log[0]["state"] == "done" and "usd" in log[0]
    assert log[0]["cap_usd"] == qj.load_rules()["owner"]["night"]["per_night_usd"]


def test_night_queue_survives_more_than_24_hours(tmp_path):
    first = _call(tmp_path / "a", "2026-12-08-1000-weekly.app")
    second = _call(tmp_path / "b", "2026-12-08-1400-review.app")
    qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=DAY)
    later = NIGHT + dt.timedelta(days=1)                     # the Mac slept through the first night
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=later)
    assert j["state"] == "done"


def test_night_call_past_its_expiry_closes_at_any_hour(tmp_path):
    """A Mac that slept through every night: the call still gets a final state (CQ4 sends it once)."""
    live = tmp_path / "live"
    first = _call(live / "2026-12-08-weekly", "2026-12-08-1000-weekly.app")
    second = _call(live / "2026-12-08-review", "2026-12-08-1400-review.app")
    qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=DAY)
    q = call_layout.sidecar(second.parent / second.name[:-3], ".quality.json")
    d = json.loads(q.read_text(encoding="utf-8"))
    d["call"] = {"ended": DAY.isoformat()}
    q.write_text(json.dumps(d), encoding="utf-8")
    late = DAY + dt.timedelta(hours=80)                     # 23:00, outside the window
    assert [r["md"] for r in qj.leftovers([live], tmp_path, now=late)] == [str(second)]
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=late)
    assert j["state"] == "not_eligible" and j["why"] == "expired"


def test_night_run_keeps_the_call_type_and_tips_file_of_the_call(tmp_path):
    first = _call(tmp_path / "a", "2026-12-08-1000-weekly.app")
    second = _call(tmp_path / "b", "2026-12-08-1400-hiring.app")
    qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    qj.run(_a(second, tmp_path, "--owner", "--call-type", "interview", "--role", "Data engineer", ended=DAY.isoformat()),
           FakeProvider(_answer), now=DAY)
    systems = []

    class Spy(FakeProvider):
        def complete(self, **kw):
            systems.append(kw["system"][0]["text"])
            return super().complete(**kw)
    # the night pass knows only minutes, type and brief (a leftovers row)
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), Spy(_answer), now=NIGHT)
    assert j["state"] == "done"
    assert "Data engineer" in systems[0]


def test_a_call_waiting_for_the_night_is_not_requeued_by_the_app(tmp_path):
    first = _call(tmp_path / "a", "2026-12-08-1000-weekly.app")
    second = _call(tmp_path / "b", "2026-12-08-1400-review.app")
    qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=DAY)
    argv = ["--md", str(second), "--minutes", "42", "--brief", "chosen", "--state-dir", str(tmp_path), "--route", "api",
            "--owner"]
    assert qj.main(argv, provider=FakeProvider(_answer)) == 0         # the real clock is outside or inside: never 75
    assert qj.REQUEUE_EXIT != 0


def test_night_cost_cap_leaves_the_call_queued(tmp_path):
    first = _call(tmp_path / "a", "2026-12-08-1000-weekly.app")
    second = _call(tmp_path / "b", "2026-12-08-1400-review.app")
    qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=DAY)
    cap = qj.load_rules()["owner"]["night"]["per_night_usd"]
    (tmp_path / "quality-night.jsonl").write_text(json.dumps({"night": "2026-12-09", "stem": "x", "usd": cap}) + "\n",
                                                  encoding="utf-8")
    prov = FakeProvider(_answer)
    j = qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), prov, now=NIGHT)
    assert j["state"] == "queued" and prov.calls == []


def test_leftovers_return_night_calls_only_in_the_night_window(tmp_path):
    live = tmp_path / "live"
    first = _call(live / "2026-12-08-weekly", "2026-12-08-1000-weekly.app")
    second = _call(live / "2026-12-08-review", "2026-12-08-1400-review.app")
    qj.run(_a(first, tmp_path, "--owner"), FakeProvider(_answer), now=DAY)
    qj.run(_a(second, tmp_path, "--owner", ended=DAY.isoformat()), FakeProvider(_answer), now=DAY)
    assert _q(second)["judge"]["queued_for"] == "night"
    assert qj.leftovers([live], tmp_path, now=MORNING) == []
    rows = qj.leftovers([live], tmp_path, now=NIGHT)
    assert [r["md"] for r in rows] == [str(second)]


# --- criterion 2: a tip counts as used when the PM said it --------------------------------------------------------------

def _said_call(tmp_path):
    md = tmp_path / "2026-12-08-1000-weekly.app.md"
    md.write_text("\n".join([
        "# Live transcript: weekly", "",
        "[10:00:00] Mike (en): When can we see the invoice?",
        "[10:00:20] Me (en): We will send the invoice by Friday, Mike.",
        "[10:01:00] Mike (en): And the security review?",
        "[10:03:00] Me (en): Emily owns the security review.",          # 110 s after the second tip: too late
    ]) + "\n", encoding="utf-8")
    recs = [{"engine": "app", "kind": "tip", "uid": "t1", "src": "10:00:00", "at": "10:00:05",
             "gist": "Invoice by Friday", "phrase": "We will send the invoice by Friday"},
            {"engine": "app", "kind": "tip", "uid": "t2", "src": "10:01:00", "at": "10:01:10",
             "gist": "Emily owns security", "phrase": "Emily owns the security review"}]
    (tmp_path / "2026-12-08-1000-weekly.app.tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs),
                                                                     encoding="utf-8")
    return md, recs


def _embed_words(texts):
    """A stand-in for bge-m3: a bag of words vector, so equal sentences are close and others are not."""
    vocab = sorted({w for t in texts for w in t.lower().replace(",", "").replace(".", "").split()})
    return [[t.lower().replace(",", "").replace(".", "").split().count(w) for w in vocab] for t in texts]


def test_tip_said_by_the_pm_within_60_seconds_counts_as_used(tmp_path):
    md, recs = _said_call(tmp_path)
    cfg = q.load_rules()["said"]
    r = q.said(recs, load_call(md, "Me"), _embed_words, cfg)
    assert r == {"said": 1, "said_status": "ok", "said_keys": [["tip", "10:00:05"]]}
    loc = q.compute(md, embed=_embed_words)["local"]
    assert loc["said"] == 1 and loc["said_status"] == "ok" and loc["used_any"] == 1 and loc["tip_cards"] == 2
    assert loc["used"] == 0                                  # the PM's own ratings stay their own number


def _rate(tmp_path, *values):
    (tmp_path / "2026-12-08-1000-weekly.app.inbox.jsonl").write_text(
        "".join(json.dumps({"t": "10:02:00", "kind": "setting", "key": "tip_feedback", "value": v}) + "\n"
                for v in values), encoding="utf-8")


def test_a_tip_rated_used_and_said_counts_once(tmp_path):
    md, _ = _said_call(tmp_path)
    _rate(tmp_path, "used||10:00:05|Invoice by Friday")        # the window's key: card is empty for the engine's tips
    loc = q.compute(md, embed=_embed_words)["local"]
    assert loc["used"] == 1 and loc["said"] == 1 and loc["used_any"] == 1


def test_a_rating_on_a_card_that_is_not_a_tip_card_does_not_count(tmp_path):
    md, recs = _said_call(tmp_path)
    recs.append({"engine": "app", "kind": "answer", "uid": "a1", "q": "typed", "at": "10:02:30", "gist": "Answer"})
    (tmp_path / "2026-12-08-1000-weekly.app.tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs),
                                                                     encoding="utf-8")
    _rate(tmp_path, "used||10:02:30|Answer", "used|risk|10:02:40|Risk")
    loc = q.compute(md, embed=_embed_words)["local"]
    assert loc["used"] == 2 and loc["tip_cards"] == 2 and loc["used_any"] == 1      # only the said tip
    assert loc["used_any"] <= loc["tip_cards"]


def test_a_streamed_tip_rated_on_its_gist_and_said_counts_once(tmp_path):
    md, recs = _said_call(tmp_path)
    recs.insert(0, {"engine": "app", "kind": "tip", "uid": "t1", "partial": True, "t": "10:00:03", "at": "10:00:03",
                    "src": "10:00:00", "gist": "Invoice by Friday"})
    (tmp_path / "2026-12-08-1000-weekly.app.tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs),
                                                                     encoding="utf-8")
    _rate(tmp_path, "used||10:00:03|Invoice by Friday")        # rated while the gist was on screen
    loc = q.compute(md, embed=_embed_words)["local"]
    assert loc["said"] == 1 and loc["used_any"] == 1


def test_the_last_rating_of_a_streamed_tip_wins(tmp_path):
    md, recs = _said_call(tmp_path)
    recs.insert(0, {"engine": "app", "kind": "tip", "uid": "t1", "partial": True, "t": "10:00:03", "at": "10:00:03",
                    "src": "10:00:00", "gist": "Invoice by Friday"})
    (tmp_path / "2026-12-08-1000-weekly.app.tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs),
                                                                     encoding="utf-8")
    _rate(tmp_path, "used||10:00:03|Invoice by Friday", "not_useful||10:00:05|Invoice by Friday")
    assert q.compute(md)["local"]["used_any"] == 0                  # taken back on the full tip, no said check


def test_used_any_never_passes_tip_cards(tmp_path):          # so the weekly used_share stays at most 100%
    md, _ = _said_call(tmp_path)
    _rate(tmp_path, "used||10:00:05|Invoice by Friday", "used||10:01:10|Emily owns security", "used|risk|10:02:40|R")
    loc = q.compute(md, embed=_embed_words)["local"]
    assert loc["used_any"] == 2 and loc["used_any"] <= loc["tip_cards"]


def test_said_threshold_and_window_come_from_rules():
    cfg = q.load_rules()["said"]
    assert cfg["window_s"] == 60 and 0 < cfg["min_similarity"] < 1


def test_embedding_server_down_is_not_a_zero(tmp_path):
    md, recs = _said_call(tmp_path)
    loc = q.compute(md, embed=lambda texts: None)["local"]
    assert loc["said"] is None and loc["said_status"] == "unavailable"
    assert q.compute(md)["local"]["said_status"] == "not_checked"     # pure by default: no server is asked


def test_said_flag_asks_the_local_server_and_writes_the_result(tmp_path, monkeypatch, capsys):
    md, _ = _said_call(tmp_path)
    asked = []
    monkeypatch.setattr(q, "loopback_embed", lambda cfg: asked.append(cfg["port"]) or _embed_words)
    assert q.main(["--md", str(md), "--write", "--said"]) == 0
    loc = json.loads(capsys.readouterr().out)["local"]
    assert asked == [11435] and loc["said"] == 1 and loc["used_any"] == 1
    assert q.main(["--md", str(md)]) == 0 and len(asked) == 1           # without the flag: offline (PB-91)


# --- criterion 3: the weekly line ---------------------------------------------------------------------------------------

def _quality(d, stem, ctype, judge=None, local=None):
    w = d / ".work"
    w.mkdir(parents=True, exist_ok=True)
    body = {"format_version": 1, "call": {"type": ctype, "minutes": 30},
            "local": local or {"tip_cards": 10, "topics": 8, "repeats": 2, "used_any": 1, "said_status": "ok"}}
    if judge:
        body["judge"] = judge
    (w / (stem + ".quality.json")).write_text(json.dumps(body), encoding="utf-8")
    (w / ("._" + stem + ".quality.json")).write_bytes(b"\x00\x05")          # a macOS resource fork copy


def test_weekly_summary_by_call_type(tmp_path):
    live = tmp_path / "live"
    j = {"state": "done", "rubric": "v2", "tips_judged": 4, "summary": {"useful_avg": 3.0}}
    _quality(live / "2026-12-07-weekly", "2026-12-07-1000-weekly.app", "general", j)
    _quality(live / "2026-12-08-review", "2026-12-08-1000-review.app", "general",
             dict(j, tips_judged=2, summary={"useful_avg": 1.5}))
    _quality(live / "2026-12-08-rehearsal-acme", "2026-12-08-1725-rehearsal-acme.app", "general")
    _quality(live / "2026-11-20-old", "2026-11-20-1000-old.app", "general", j)          # older than 7 days
    _quality(live / "2026-12-10-later", "2026-12-10-1000-later.app", "general", j)      # after the week's end
    out = qw.weekly([live], tmp_path, now=MORNING)
    g = out["by_type"]["general"]
    assert g["calls"] == 2 and g["judged"] == 2 and g["useful_avg"] == 2.5        # weighted by judged tips: 15 / 6
    assert g["repeat_share"] == 0.2 and g["used_share"] == 0.1
    assert out["by_type"]["rehearsal"]["calls"] == 1
    assert out["line"].startswith("Week to 2026-12-09: general 2 calls, useful 2.5 (2 judged), repeats 20%, used 10% (2 checked)")
    assert chr(0x2014) not in out["line"]
    saved = json.loads((tmp_path / "quality-weekly.json").read_text(encoding="utf-8"))
    assert saved["line"] == out["line"]


def test_weekly_never_mixes_rubric_versions(tmp_path):
    live = tmp_path / "live"
    _quality(live / "2026-12-08-a", "2026-12-08-1000-a.app", "general",
             {"state": "done", "rubric": "v1", "tips_judged": 4, "summary": {"useful_avg": 5.0}})
    g = qw.weekly([live], tmp_path, now=MORNING)["by_type"]["general"]
    assert g["judged"] == 0 and g["useful_avg"] is None
