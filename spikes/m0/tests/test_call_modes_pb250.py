"""PB-250 (owner 15.12): call modes by call type. Client call and rehearsal: full; client stand-up, internal daily and
PM stand-up: listener; 1:1: quiet. Synthetic lines only (Mike, Emily, invented products)."""
import json
import time

from livetips_m0 import call_layout, call_mode, live, tip_replay
from livetips_m0.providers import FakeProvider

from test_engine import CFG, FIX, _feed, _out


def _tip_responder(model, user):
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "orange", "trigger": "add_fact", "topic": "release", "reason": "fact"})
    return json.dumps({"gist": "🎯 Ledgerly export ships on Friday", "level": "orange", "phrase": "It ships on Friday.",
                       "topic": "ledgerly export"})


def _engine(tmp_path, **extra):
    from livetips_m0.replay import build_engine
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")), name_aliases=["Mike"],
               hedge={"enabled": False}, **extra)
    clock = {"t": 36000.0}
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: clock["t"], FakeProvider(_tip_responder, 0.0, 0.0))
    return eng, clock


def _held(tmp_path):
    p = tmp_path / "o" / "demo-call.app.held.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


NOT_ASKED = "[10:00:00] Other [S1] (en): The Bluebird release moved to Friday because QA found two bugs in the export."
ASKED = "[10:03:00] Other [S1] (en): Mike, what is the status of the Ledgerly export?"


def _cards(tips):
    return [t for t in tips if t.get("kind") in ("tip", "answer", "risk", "fact", "card", "question") and not t.get("partial")]


# fix round 2 (review B1): the recorder's own cards reach the tips file without the engine; the replay counts them as
# the window does (feed.js recorderHeld)
def test_recorder_cards_follow_the_mode_as_in_the_window():
    rec = {"kind": "card", "card": "pricing", "level": "orange", "src": "10:00:30", "gist": "Ask about pricing"}
    sos = dict(rec, card="sos-1", level="red", gist="🆘 Pricing", sos=True)
    handoff = dict(rec, card="handoff-3", level="red", gist="🎤 Your turn: slide 3")
    engine_card = dict(rec, card="brief-goal-1", engine="app")
    asked = [call_mode._hms("10:00:00")]
    assert call_mode.shows("full", rec, []) is None
    assert call_mode.shows("quiet", rec, asked) == "mode_quiet"
    assert call_mode.shows("listener", rec, asked) == "mode_listener_recorder"   # the window never knows the ask moments
    for m in ("quiet", "listener"):
        assert call_mode.shows(m, sos, []) is None                                # HELP NOW the PM asked for
    assert call_mode.shows("listener", handoff, []) is None                       # the PM's turn
    assert call_mode.shows("quiet", handoff, []) == "mode_quiet"
    assert call_mode.shows("listener", engine_card, asked) is None                # the engine's card: its own check
    # the replay's window numbers skip what the window never draws (a 📌 fact row of the recorder has no q)
    assert not tip_replay.window_draws({"kind": "fact", "gist": "📌 x"})
    assert tip_replay.window_draws({"kind": "fact", "q": "When?", "gist": "x"}) and tip_replay.window_draws(rec)
    assert not tip_replay.window_draws({"kind": "question", "gist": "❓ x"})


# criterion 1: the type from the calendar, the series' pick wins
def test_call_type_from_the_calendar():
    inf = call_mode.infer
    assert inf("Bluebird weekly stand-up", "client")[0] == "client_standup"
    assert inf("Team daily", "team")[0] == "internal_daily"
    assert inf("PM stand-up", "team")[0] == "pm_standup"
    assert inf("Mike / Emily 1:1", "team")[0] == "one_on_one"
    assert inf("Catch-up", "team", ["Emily"])[0] == ""                     # never by the people count (series people)
    assert inf("Ledgerly roadmap review", "client")[0] == "client_call"
    assert inf("Pitch rehearsal", "auto")[0] == "rehearsal"
    assert inf("Sprint planning", "team", ["Mike", "Emily"])[0] == ""        # no listed type: full, as before
    assert call_mode.resolve("", {"title": "Team daily", "audience": "team"}) == ("internal_daily", "listener", "calendar")
    assert call_mode.resolve("one_on_one", {"title": "Team daily"}) == ("one_on_one", "quiet", "series")
    assert call_mode.resolve("nonsense", {"title": "Sprint planning"}) == ("", "full", "default")
    assert {call_mode.MODE_OF[k] for k in ("client_call", "rehearsal")} == {"full"}
    assert {call_mode.MODE_OF[k] for k in ("client_standup", "internal_daily", "pm_standup")} == {"listener"}
    assert call_mode.MODE_OF["one_on_one"] == "quiet"


# criteria 2-4: what each mode shows
def test_what_each_mode_shows():
    tip = {"kind": "tip", "uid": "a1", "src": "10:00:30", "gist": "🎯 x"}
    risk = {"kind": "risk", "src": "10:00:30", "gist": "Risk: x"}
    question = {"kind": "question", "src": "10:00:30", "gist": "❓ x"}
    help_now = {"kind": "tip", "gist": "🆘 x"}
    typed = {"kind": "answer", "q": "When?", "gist": "x"}
    heard = {"kind": "answer", "trigger": "heard", "uid": "h1", "src": "10:00:30", "gist": "x"}
    keep = [{"kind": "speech", "gist": "x"}, {"kind": "agenda", "items": []}, help_now, typed, {"kind": "retract", "uid": "a1"}]
    for row in keep + [tip, risk, question, heard]:
        assert call_mode.shows("full", row, []) is None
    for row in keep:
        assert call_mode.shows("quiet", row, []) is None and call_mode.shows("listener", row, []) is None
    for row in (tip, risk, question, heard, {"kind": "fact", "gist": "x"}):
        assert call_mode.shows("quiet", row, [36030]) == "mode_quiet"
    asked = [call_mode._hms("10:00:00")]
    assert call_mode.shows("listener", tip, asked) is None                  # 30 s after the PM was asked
    assert call_mode.shows("listener", tip, []) == "mode_listener_not_asked"
    assert call_mode.shows("listener", dict(tip, src="10:02:00"), asked) == "mode_listener_not_asked"
    assert call_mode.shows("listener", risk, asked) == "mode_listener_risk"
    assert call_mode.shows("listener", question, asked) == "mode_listener_question"


def test_full_mode_is_unchanged(tmp_path):
    eng, clock = _engine(tmp_path)
    assert eng.tips_mode == "full" and eng.out_tips.gate is not None
    _feed(eng, clock, NOT_ASKED, 1, 36000)
    _feed(eng, clock, ASKED, 2, 36180)
    tips, _ = _out(tmp_path)
    # the card on a line nobody addressed to the PM is shown, as before (listener holds it)
    assert [t["src"] for t in _cards(tips) if t.get("kind") == "tip"][:1] == ["10:00:00"]
    assert not [t for t in tips if t.get("kind") == "call_mode"]                # no call type given: nothing new
    assert _held(tmp_path) == []


def test_listener_tips_only_when_the_pm_is_asked(tmp_path):
    eng, clock = _engine(tmp_path, call_kind="internal_daily", turn_tips=False)    # the app's default
    assert (eng.call_kind, eng.tips_mode) == ("internal_daily", "listener")
    _feed(eng, clock, NOT_ASKED, 1, 36000)
    eng._risk_cards({"risks": [{"what": "The Bluebird release may slip past the Friday deadline", "who": "Emily", "t": "10:00:05"}]})
    _feed(eng, clock, ASKED, 2, 36180)
    tips, timing = _out(tmp_path)
    cards = _cards(tips)
    assert len(cards) == 1 and cards[0]["src"] == "10:03:00"
    assert not [t for t in tips if t.get("kind") == "risk"]
    assert [t for t in tips if t.get("kind") == "call_mode"][0]["tips_mode"] == "listener"
    assert "mode_listener_not_asked" in {s.get("outcome") for s in timing}


def test_quiet_keeps_speech_and_help_now_and_hides_live_tips(tmp_path):
    eng, clock = _engine(tmp_path, call_kind="one_on_one")
    assert eng.tips_mode == "quiet"
    _feed(eng, clock, ASKED, 1, 36180)
    eng.out_tips.write({"kind": "speech", "gist": "🟢 Your speech", "items": ["Hello"]})
    eng.out_tips.write({"kind": "tip", "gist": "🆘 HELP NOW answer", "level": "red"})          # the PM asked: shown
    eng.out_tips.write({"kind": "risk", "gist": "Risk: the release may slip", "src": "10:03:00"})
    tips, _ = _out(tmp_path)
    kinds = [t.get("kind") for t in tips if t.get("kind") != "call_mode"]
    assert kinds == ["speech", "tip"] and tips[-1]["gist"].startswith("🆘")
    assert [h["held"] for h in _held(tmp_path)] == ["mode_quiet"]          # kept for the notes, off the window


def test_quiet_and_listener_answer_the_pms_typed_question_and_help_now(tmp_path):
    for i, kind in enumerate(("one_on_one", "internal_daily")):
        eng, clock = _engine(tmp_path / str(i), call_kind=kind, deep_lookup=False)
        clock["t"] = 36300
        eng.on_request("ask", "When does the Ledgerly export ship?")
        eng.on_request("sos")
        end = time.monotonic() + 5
        while time.monotonic() < end and any(not f.done() for f in eng.futures):
            time.sleep(0.01)
        p = tmp_path / str(i) / "o" / "demo-call.app.tips.jsonl"
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        shown = [r for r in rows if r.get("kind") in ("tip", "answer") and not r.get("partial")]
        assert len(shown) >= 2, kind                                        # the typed answer and HELP NOW
        assert not any("_pm_ask" in r for r in rows)                        # the mark never reaches the file


def test_window_change_and_reset(tmp_path):
    eng, clock = _engine(tmp_path, call_kind="auto", title="Team daily")
    eng.prompt.meta.update(title="Team daily", audience="team")
    eng.set_call_kind("auto")
    assert eng.tips_mode == "listener" and eng.mode_source == "calendar"
    live.handle_setting(eng, "call_kind", "client_call")
    assert (eng.call_kind, eng.tips_mode, eng.mode_source) == ("client_call", "full", "series")
    live.handle_setting(eng, "call_kind", "auto")                      # the reset button
    assert (eng.call_kind, eng.tips_mode, eng.mode_source) == ("internal_daily", "listener", "calendar")
    rows = [t for t in _out(tmp_path)[0] if t.get("kind") == "call_mode"]
    assert [r["tips_mode"] for r in rows][-2:] == ["full", "listener"]


def test_restart_keeps_the_window_pick(tmp_path):
    from livetips_m0.replay import seed_call_mode
    eng, clock = _engine(tmp_path, call_kind="internal_daily")
    eng.set_call_kind("client_call")
    eng2, _ = _engine(tmp_path, call_kind="internal_daily")                # the engine restarts on the same call
    assert (eng2.call_kind, eng2.tips_mode) == ("client_call", "full")
    seed_call_mode(eng2)
    assert eng2.tips_mode == "full"


# criterion 5: the replay of a stand-up (synthetic here; the owner's calls go through the same tool)
STANDUP = """# Live transcript: Team daily

- Start: 2026-12-01 10:00:00
- Channels: Me = microphone, Other side = system audio

[10:00:00] Other side [S1] (en): Yesterday I finished the Ledgerly price sync.
[10:01:00] Other side [S2] (en): The Bluebird release is blocked by the sandbox access.
[10:02:00] Other side [S1] (en): Today I start the export screen.
[10:03:00] Other side [S2] (en): Mike, what is the status of the Quokka contract?
[10:04:00] Other side [S3] (en): Emily will review the Bluebird tests.
[10:05:00] Other side [S3] (en): Do we need a new estimate for the export?
"""


def test_replay_of_a_standup_in_listener_mode(tmp_path):
    md = tmp_path / "2026-12-01-1000-team-daily.app.md"
    md.write_text(STANDUP, encoding="utf-8")
    topics = ["Ledgerly price sync", "Bluebird sandbox access", "export screen plan", "Quokka contract status",
              "Bluebird test review", "export estimate", "standup pace", "Ledgerly sync owner"]
    srcs = ["10:00:00", "10:01:00", "10:02:00", "10:03:00", "10:04:00", "10:05:00", "10:05:00", "10:00:00"]
    rows = [{"kind": "tip", "uid": "a%d" % i, "src": s, "at": s[:6] + "20", "t": s[:6] + "20", "trigger": "add_fact",
             "level": "orange", "topic": tp, "gist": "🟠 Card about " + tp}
            for i, (tp, s) in enumerate(zip(topics, srcs))]
    rows.append({"kind": "risk", "level": "info", "src": "10:01:00", "at": "10:01:30", "t": "10:01:30",
                 "gist": "Risk: the Bluebird release is blocked by sandbox access"})
    rows.append({"kind": "question", "src": "10:05:00", "at": "10:05:01", "t": "10:05:01", "gist": "❓ estimate for the export?"})
    call_layout.sidecar_of(md, ".tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    full = tip_replay.one_call(md, ["10:03:20"], ["Mike"])
    r = tip_replay.one_call(md, ["10:03:20"], ["Mike"], mode="listener")
    assert r["before"]["cards"] == full["before"]["cards"]
    assert r["after"]["cards"] <= 0.3 * full["after"]["cards"]             # at least 70% fewer than full mode
    assert r["keep_lost"] == {}                                             # the card for the PM's turn stays
    assert r["dropped"].get("mode_listener_not_asked", 0) >= 5
    assert "Quokka" not in json.dumps(r)                                    # numbers only


def test_engine_cost_quiet_sends_no_tip_request(tmp_path):
    eng, clock = _engine(tmp_path, call_kind="one_on_one")
    before = len(eng.out_llm.path.read_text().splitlines()) if eng.out_llm.path.exists() else 0
    _feed(eng, clock, ASKED, 1, 36180)
    time.sleep(0.05)
    after = len(eng.out_llm.path.read_text().splitlines()) if eng.out_llm.path.exists() else 0
    assert after == before


def test_the_held_tips_file_has_a_sidecar_class():
    from livetips_m0.sx3.classify import sidecar_class
    assert sidecar_class(".app.held.jsonl") == "upload"        # tip rows with a reason, no voice data
