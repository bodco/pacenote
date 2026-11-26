"""PB-91 (CQ2 of docs/specs/PB-90-cq1-call-quality.md): after every call quality.json holds lag, repeats, adoption and
asks numbers computed from the call's own files, with no model and no network, fast enough not to hold up the notes,
and the same numbers again on a saved call."""
import json
import socket
import time
from pathlib import Path

import pytest

from livetips_m0 import quality
from livetips_m0.call_layout import sidecar_of

FIX = Path(__file__).parent / "fixtures" / "quality_pb91.json"


def _jsonl(path: Path, rows) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def make_call(root: Path, fx: dict = None) -> Path:
    """The fixture call in the app's layout: live/<date>-<slug>/<stem>.md, its service files in .work/."""
    fx = fx or json.loads(FIX.read_text(encoding="utf-8"))
    d = root / "live" / fx["folder"]
    (d / ".work").mkdir(parents=True)
    md = d / (fx["stem"] + ".md")
    md.write_text("\n".join(fx["transcript"]) + "\n", encoding="utf-8")
    for part in ("tips", "inbox", "actions"):
        _jsonl(sidecar_of(md, "." + part + ".jsonl"), fx[part])
    return md


@pytest.fixture
def call(tmp_path):
    return make_call(tmp_path)


def test_fixture_call_numbers(call):
    r = quality.compute(call)
    loc = r["local"]
    # shown once per uid, partial and notice lines not, a retracted card still counted (as call_ended.tips)
    assert loc["tips_shown"] == 8 and loc["by_kind"] == {"agenda": 1, "answer": 2, "speech": 1, "tip": 4}
    assert loc["retracted"] == 1
    # lag counts to the first time the card was on screen (review round 7): t2's gist at 10:01:20 (20 s, its full tip
    # at 30 s), t3's gist at 10:04:25 (25 s, its full tip 630 s later). All cards: 0 (speech: its own time), 20
    # (answer to a typed question), 5, 20, 8, 2, 25 (t4 has no trigger line); p50 8, p90 22; late (above 20 s): 1
    assert (loc["lag_n"], loc["lag_p50_s"], loc["lag_p90_s"], loc["late"]) == (7, 8, 22, 1)
    # the engine's own tips only (no speech, agenda, typed-question answer or HELP NOW answer): 5, 20, 8, 25;
    # p50 14, p90 24
    assert (loc["tip_lag_n"], loc["tip_lag_p50_s"], loc["tip_lag_p90_s"], loc["tip_late"]) == (4, 14, 24, 1)
    # repeats over those tips: "release date plan" and "pilot users count" come back to an earlier topic; the answer
    # to the typed question on "pilot users" is not a repeat (the PM asked for it)
    assert (loc["topics"], loc["repeats"], loc["repeats_per_topic"], loc["max_per_topic"]) == (3, 2, 0.67, 2)
    # adoption: the last rating per card wins (a cross then a check is used); a pin taken back does not count;
    # typed is only the PM's question (call_ended.asks): not the app's "refresh context", Shorter, "off topic" or an
    # empty find (review round 6)
    assert {k: loc[k] for k in ("rated", "used", "partly", "not_useful", "pinned", "hidden", "typed", "help_now",
                                "shorter")} == \
        {"rated": 3, "used": 2, "partly": 1, "not_useful": 0, "pinned": 1, "hidden": 1, "typed": 1, "help_now": 1,
         "shorter": 1}
    # asks: 2 distinct questions (whitespace and case do not split one), the muted one is not open (PB-104)
    assert (loc["asks"], loc["asks_open"], loc["asks_muted"]) == (2, 1, 1)
    assert r["call"] == {"lines": 10, "other_lines": 6, "muted_s": 90, "span_min": 12}


def test_cli_writes_quality_json_and_keeps_other_sections(call):
    q = sidecar_of(call, ".quality.json")
    assert q.parent.name == ".work" and q.name == "2026-11-25-1000-weekly-sync.app.quality.json"
    judge = {"state": "done", "tips_judged": 4}
    q.write_text(json.dumps({"judge": judge, "local": {"old": True}}), encoding="utf-8")
    assert quality.main(["--md", str(call), "--write", "--minutes", "11", "--type", "general", "--brief", "chosen",
                         "--sheet", "quick", "--app-version", "0.28.0"]) == 0
    d = json.loads(q.read_text(encoding="utf-8"))
    assert d["judge"] == judge                                      # CQ3's section stays
    assert "old" not in d["local"] and d["local"]["tips_shown"] == 8  # CQ2 owns local: replaced, not merged
    assert d["format_version"] == 1 and d["rules_version"] and d["app_version"] == "0.28.0"
    assert {k: d["call"][k] for k in ("minutes", "type", "brief", "sheet", "muted_s")} == \
        {"minutes": 11, "type": "general", "brief": "chosen", "sheet": "quick", "muted_s": 90}
    assert "span_min" not in d["call"] and d["call"]["ended"].endswith("Z")
    assert sorted(p.name for p in q.parent.iterdir() if p.name.startswith(".quality-")) == []   # no temp file left


def test_saved_call_gives_the_same_file_again(call, capsys):
    """Reproducible: a second run on the same saved call writes the same bytes (the 'before' numbers stay comparable)."""
    q = sidecar_of(call, ".quality.json")
    quality.main(["--md", str(call), "--write"])
    first = q.read_bytes()
    quality.main(["--md", str(call), "--write"])
    assert q.read_bytes() == first
    printed = [json.loads(ln) for ln in capsys.readouterr().out.splitlines()]
    assert printed[0]["path"] == str(q) and "path" not in json.loads(first)


def test_rerun_on_a_saved_call_keeps_the_app_facts(call):
    """The docs' rerun (`--md <call> --write`, no flags) keeps what the app passed at the call's end."""
    q = sidecar_of(call, ".quality.json")
    quality.main(["--md", str(call), "--write", "--minutes", "11", "--type", "sales", "--brief", "auto", "--sheet", "expert"])
    quality.main(["--md", str(call), "--write"])
    d = json.loads(q.read_text(encoding="utf-8"))["call"]
    assert {k: d[k] for k in ("minutes", "type", "brief", "sheet")} == \
        {"minutes": 11, "type": "sales", "brief": "auto", "sheet": "expert"}
    quality.main(["--md", str(call), "--write", "--brief", "late"])         # a flag given still wins
    assert json.loads(q.read_text(encoding="utf-8"))["call"]["brief"] == "late"


def test_works_offline(call, monkeypatch):
    def no_net(*a, **k):
        raise AssertionError("PB-91: the local metrics must not open a connection")
    monkeypatch.setattr(socket, "socket", no_net)
    monkeypatch.setattr(socket, "create_connection", no_net)
    assert quality.main(["--md", str(call), "--write"]) == 0


def test_a_call_without_tips_or_inbox(tmp_path):
    """No tips engine (a project without AI) or nothing typed: zeros, no lag, still a file."""
    fx = json.loads(FIX.read_text(encoding="utf-8"))
    fx["tips"], fx["inbox"], fx["actions"] = [], [], []
    md = make_call(tmp_path, fx)
    sidecar_of(md, ".tips.jsonl").unlink()
    loc = quality.compute(md)["local"]
    assert loc["tips_shown"] == 0 and loc["lag_p50_s"] is None and loc["lag_p90_s"] is None and loc["late"] == 0
    assert loc["repeats"] == 0 and loc["repeats_per_topic"] == 0.0 and loc["asks"] == 0 and loc["rated"] == 0


def test_lag_over_midnight_cap_and_unknown():
    assert quality._lag("23:59:50", "00:00:05", 600) == 15
    assert quality._lag("10:00:00", "10:30:00", 600) == 600
    assert quality._lag("10:00:10", "10:00:00", 600) is None          # shown before its line: not a lag
    assert quality._lag(None, "10:00:00", 600) is None and quality._lag("x", "10:00:00", 600) is None


def test_open_mute_span_ends_at_the_last_line(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("[10:00:00] Me (en): hi\n--- microphone muted 10:01:00 ---\n[10:03:00] Other (en): still there?\n"
                  "--- мікрофон вимкнено до кінця дзвінка 10:04:00 ---\n", encoding="utf-8")
    assert quality.call_numbers(md, "Me")["muted_s"] == 180       # closed by the end-of-call marker
    md.write_text("[10:00:00] Me (en): hi\n--- microphone muted 10:01:00 ---\n[10:03:00] Other (en): still there?\n",
                  encoding="utf-8")
    assert quality.call_numbers(md, "Me")["muted_s"] == 120       # still open: ends at the last line


def test_mute_span_edges(tmp_path):
    md = tmp_path / "a.md"
    # a mute marker after the last line (still open): 0, not almost a day (review round 2)
    md.write_text("[10:00:00] Me (en): hi\n[10:03:00] Other (en): still there?\n--- microphone muted 10:05:00 ---\n",
                  encoding="utf-8")
    assert quality.call_numbers(md, "Me")["muted_s"] == 0
    # a closed span over midnight
    md.write_text("[23:58:00] Me (en): hi\n--- microphone muted 23:59:00 ---\n[00:00:30] Other (en): there?\n"
                  "--- microphone on 00:01:00 ---\n", encoding="utf-8")
    assert quality.call_numbers(md, "Me")["muted_s"] == 120
    # an open span over midnight ends at the last line in file order, not the largest time
    md.write_text("[23:58:00] Me (en): hi\n--- microphone muted 23:59:00 ---\n[23:59:30] Other (en): there?\n"
                  "[00:01:00] Other (en): hello?\n", encoding="utf-8")
    assert quality.call_numbers(md, "Me")["muted_s"] == 120
    md.write_text("[23:59:00] Me (en): hi\n[00:00:30] Other (en): there?\n--- microphone muted 00:01:00 ---\n"
                  "[00:03:00] Other (en): hello?\n", encoding="utf-8")
    assert quality.call_numbers(md, "Me")["muted_s"] == 120         # a span that starts after midnight


def test_typed_matches_what_the_engine_takes_as_a_question():
    """One rule for the inbox lines (review round 6): request_kind says typed or shorter exactly when the engine's
    live.handle_request sends the line on as an ask or a find, and sos exactly when it is HELP NOW."""
    from test_live_inbox import FakeEngine
    from livetips_m0.live import handle_inbox
    lines = ["sos", " SOS ", "refresh context", "Refresh Context", "off topic", "Off Topic", "find: pilot start",
             "find:  ", "", "   ", "shorter: one sentence I can say now, same facts: 40 users",
             "When is the release?", "what about refresh context later", "sos please"]
    for text in lines:
        eng = FakeEngine()
        handle_inbox(eng, json.dumps({"text": text}))
        engine_kind = eng.calls[0][0] if eng.calls else ""
        mine = quality.request_kind(text)
        assert (mine in ("typed", "shorter")) == (engine_kind in ("ask", "find")), (text, mine, eng.calls)
        assert (mine == "sos") == (engine_kind == "sos"), (text, mine, eng.calls)
        assert (mine == "refresh") == (engine_kind == "reload"), (text, mine, eng.calls)
    # the window's Shorter writes exactly this prefix (Prompter.swift, action "shorter")
    swift = (Path(__file__).resolve().parents[3] / "app" / "Sources" / "LiveTips" / "Prompter.swift").read_text("utf-8")
    assert '"' + quality.SHORTER + ' ' in swift


def test_help_now_answer_is_not_an_engine_tip(tmp_path):
    """HELP NOW's answer (engine.request_item: kind tip, level red, no uid) has the button press as its trigger, so it
    stays out of tip_lag_* and repeats (review round 6); every engine tip from a line carries a uid."""
    fx = json.loads(FIX.read_text(encoding="utf-8"))
    fx["tips"] = [t for t in fx["tips"] if not quality.is_help_now(t)]
    base = quality.compute(make_call(tmp_path / "a", fx))["local"]
    sos = {"schema_version": 1, "engine": "app", "t": "10:08:00", "src": "10:07:00", "at": "10:08:00", "kind": "tip",
           "level": "red", "gist": "🆘 Name the owner", "topic": "security review"}
    fx["tips"] = fx["tips"] + [sos, dict(sos, at="10:08:30")]
    loc = quality.compute(make_call(tmp_path / "b", fx))["local"]
    keys = ("tip_lag_n", "tip_lag_p50_s", "tip_late", "topics", "repeats")
    assert {k: loc[k] for k in keys} == {k: base[k] for k in keys}
    from livetips_m0.engine import request_item
    assert quality.is_help_now(request_item({"gist": "x"}, "sos", "", "10:00:00", 600.0))   # the engine's own row
    assert not quality.is_help_now(request_item({"gist": "x"}, "ask", "q", "10:00:00", 600.0))
    # a tip the skill writes may have no uid: still a tip from a line, in tip_lag (a saved skill call keeps its numbers)
    fx["tips"] = fx["tips"] + [dict(sos, engine="skill", gist="Name the owner", topic="budget owner")]
    skill = quality.compute(make_call(tmp_path / "c", fx))["local"]
    assert skill["tip_lag_n"] == base["tip_lag_n"] + 1 and skill["topics"] == base["topics"] + 1


def test_typed_counts_only_the_pms_questions(call):
    """Review round 6: the fixture inbox has one typed question, HELP NOW, a Shorter press, the app's "refresh
    context", the old "off topic" and an empty find; typed is 1 (call_ended.asks), Shorter is counted apart."""
    fx = json.loads(FIX.read_text(encoding="utf-8"))
    loc = quality.adoption(fx["inbox"], [])
    assert (loc["typed"], loc["shorter"], loc["help_now"]) == (1, 1, 1)


def test_span_over_midnight(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("[23:50:00] Me (en): hi\n[23:59:30] Other (en): there?\n[00:05:00] Other (en): bye\n",
                  encoding="utf-8")
    assert quality.call_numbers(md, "Me")["span_min"] == 15       # not almost a day (review round 6)


def test_fact_cards_count_in_tip_lag(tmp_path):
    """Fact cards have no uid and no catalog kind: not in tips_shown (as call_ended.tips), but in tip_lag_* (as
    livetips_m0.report latency), once per row even when the same row is read twice."""
    fx = json.loads(FIX.read_text(encoding="utf-8"))
    base = quality.compute(make_call(tmp_path / "a", fx))["local"]
    fact = {"kind": "fact", "level": "orange", "gist": "Limit", "src": "10:05:00", "at": "10:05:40"}
    fx["tips"] = fx["tips"] + [fact, dict(fact), {"kind": "fact", "gist": "no trigger", "at": "10:06:00"}]
    loc = quality.compute(make_call(tmp_path / "b", fx))["local"]
    assert loc["tips_shown"] == base["tips_shown"] and loc["lag_n"] == base["lag_n"]
    assert loc["tip_lag_n"] == base["tip_lag_n"] + 1 and loc["tip_late"] == base["tip_late"] + 1


def _tips_call(tmp_path: Path, rows) -> dict:
    fx = json.loads(FIX.read_text(encoding="utf-8"))
    fx["tips"], fx["inbox"], fx["actions"] = rows, [], []
    return quality.compute(make_call(tmp_path, fx))["local"]


LAGS = ("tips_shown", "lag_n", "lag_p50_s", "late", "tip_lag_n", "tip_lag_p50_s", "tip_late", "retracted")


def test_lag_counts_to_the_streamed_gist(tmp_path):
    """Review round 7: the engine streams the gist first (engine._show_early, a partial row with the uid), the window
    shows it at once and keeps that time when the full tip replaces it (feed.js put). The PM saw t1 at 6 s, not at
    25 s: not late. A gist the engine took back with no full tip (t2) is not a shown card, as call_ended.tips."""
    t1 ={"engine": "app", "uid": "t1", "src": "10:00:00", "kind": "tip", "level": "orange", "gist": "Price 40"}
    loc = _tips_call(tmp_path / "a", [
        dict(t1, partial=True, t="10:00:06", at="10:00:06"),
        dict(t1, t="10:00:25", at="10:00:25", topic="price"),
        {"engine": "app", "uid": "t2", "partial": True, "src": "10:00:30", "t": "10:00:35", "at": "10:00:35",
         "kind": "tip", "level": "orange", "gist": "Shown then dropped"},
        {"engine": "app", "kind": "retract", "uid": "t2"}])
    assert {k: loc[k] for k in LAGS} == {"tips_shown": 1, "lag_n": 1, "lag_p50_s": 6, "late": 0, "tip_lag_n": 1,
                                         "tip_lag_p50_s": 6, "tip_late": 0, "retracted": 0}
    # the first row in file order, not the smallest time: a gist at 23:59:58 and its full tip after midnight
    night = dict(t1, src="23:59:50")
    loc = _tips_call(tmp_path / "b", [dict(night, partial=True, at="23:59:58"), dict(night, at="00:00:30")])
    assert (loc["lag_p50_s"], loc["tip_lag_p50_s"], loc["late"]) == (8, 8, 0)
    # a gist row with `t` only (as the window reads it: at or t) still gives the shown time
    loc = _tips_call(tmp_path / "c", [dict(t1, partial=True, t="10:00:04"), dict(t1, at="10:00:40")])
    assert loc["tip_lag_p50_s"] == 4
    # a first time before the trigger line gives no lag: the full tip's own time, the card stays counted
    loc = _tips_call(tmp_path / "d", [dict(t1, partial=True, at="09:59:00"), dict(t1, at="10:00:12")])
    assert (loc["lag_n"], loc["lag_p50_s"]) == (1, 12)


def test_wrap_up_is_not_an_engine_tip(tmp_path):
    """Review round 7: the wrap-up (engine._run_wrap: kind tip, red, uid wrap<src>, from the
    timer or a typed "how do we wrap up") is a shown card but not a tip the engine offered from a line: out of
    tip_lag_* and repeats, like the other non-tip cards."""
    tip = {"engine": "app", "uid": "t1", "src": "10:00:00", "at": "10:00:05", "kind": "tip", "level": "orange",
           "gist": "Give the release date", "topic": "release date"}
    wrap = {"engine": "app", "uid": "wrap101000", "src": "10:10:00", "at": "10:10:40", "kind": "tip", "level": "red",
            "trigger": "timer_checkpoint", "gist": "Wrap up: confirm the release date", "topic": "release date"}
    loc = _tips_call(tmp_path, [tip, wrap])
    assert (loc["tips_shown"], loc["lag_n"], loc["late"]) == (2, 2, 1)
    assert (loc["tip_lag_n"], loc["tip_late"], loc["topics"], loc["repeats"]) == (1, 0, 1, 0)
    # an ordinary tip with the timer_checkpoint trigger (rules/triggers.yaml) stays an engine tip
    pacing = dict(tip, uid="h12-345678", trigger="timer_checkpoint", gist="Ten minutes left", topic="time left")
    loc = _tips_call(tmp_path / "b", [tip, wrap, pacing])
    assert (loc["tip_lag_n"], loc["topics"]) == (2, 2)


def test_thresholds_come_from_rules(tmp_path, call):
    rules = quality.load_rules()
    assert (rules["lag_cap_s"], rules["late_lag_s"], rules["topic_sim"]) == (600, 20, 0.5)
    assert "tip" in rules["shown_kinds"] and not ({"retract", "notice", "context_reset"} & rules["shown_kinds"])
    stricter = dict(rules, late_lag_s=5, lag_cap_s=60, topic_sim=0.9)
    loc = quality.compute(call, rules=stricter)["local"]
    # tips: 5, 20, 8, 25; late above 5 s: 3; p90 k=2.7: 20 + 5 * 0.7 = 23.5, 24
    assert loc["tip_late"] == 3 and loc["tip_lag_p90_s"] == 24 and loc["repeats"] == 0
    capped = quality.compute(call, rules=dict(rules, lag_cap_s=10))["local"]
    assert capped["tip_lag_p90_s"] == 10 and capped["tip_late"] == 0
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "VERSION").write_text("0.0.1\n", encoding="utf-8")
    no_catalog = quality.load_rules(bare)                  # no analytics.yaml: the built-in list, never zero tips
    assert no_catalog["shown_kinds"] == rules["shown_kinds"] and no_catalog["late_lag_s"] == 20
    from livetips_m0.situation import jaccard          # the engine's topic sameness, word for word
    for a, b in (("release date plan", "Release date"), ("Дата релізу", "дата релізу і план"), ("", "x"), ("a b", "c d")):
        assert quality._jac(quality._words(a), quality._words(b)) == jaccard(a, b)


def test_no_measurable_delay_on_a_long_call(tmp_path):
    """A 3-hour call with 2,000 lines, 400 cards and 200 situation rows takes well under a second (the notes do not
    wait for it anyway: the app starts it in the background after the tips engine ends)."""
    fx = json.loads(FIX.read_text(encoding="utf-8"))
    fx["transcript"] = ["[{:02d}:{:02d}:{:02d}] {} (en): line {}".format(10 + i * 5 // 3600, i * 5 // 60 % 60, i * 5 % 60,
                                                                          "Me" if i % 3 == 0 else "Other [S1]", i)
                        for i in range(2000)]
    fx["tips"] = [{"uid": "u%d" % i, "kind": "tip", "src": "10:00:00", "at": "10:00:%02d" % (i % 60),
                   "gist": "gist %d" % i, "topic": "topic %d words %d" % (i % 40, i % 7)} for i in range(400)]
    fx["tips"] += [{"kind": "situation", "asks": [{"what": "question %d" % j, "type": "question"} for j in range(i % 8)]}
                   for i in range(200)]
    md = make_call(tmp_path, fx)
    t0 = time.perf_counter()
    loc = quality.compute(md)["local"]
    assert time.perf_counter() - t0 < 1.0
    assert loc["tips_shown"] == 400 and loc["topics"] + loc["repeats"] == 400


def test_no_long_dash():
    for f in (Path(quality.__file__), Path(__file__), FIX):
        assert chr(0x2014) not in f.read_text(encoding="utf-8"), f.name
