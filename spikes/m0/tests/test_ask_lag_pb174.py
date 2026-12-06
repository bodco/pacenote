"""PB-174 (lag): an answer to an ask of the call picture starts as soon as the picture's asks are complete in its
stream, not after the whole picture (actions, decisions, the sales blocks stream on for seconds after the asks).
Bench before the fix: python -m livetips_m0.ask_lag_bench (answers to asks p50 15 s, of it 8.4 s the picture's call)."""
import json
import threading
import time

from conftest import FIX
from livetips_m0.latency_audit import asks as ask_stages
from livetips_m0.providers import Completion
from livetips_m0.situation import streamed_head

CFG = {"variant": "test", "models": {"classify": "fake-haiku", "tip": "fake-sonnet"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": ["Alex"], "langs": ["en"], "tips_lang": "en",
       "active_rate_seconds": 45, "periodic_classify_s": 999, "answer_any": False, "turn_tips": False,
       "speech_card": False, "situation": True, "proactive": False, "red_burst_s": 0, "phrase_repeat_min": 1.1,
       "hedge": {"enabled": False}, "lookup_prewarm": False,
       "budget": {"ledger": "", "call_soft_usd": 1, "call_hard_usd": 2, "monthly_hard_usd": 100}}

HEAD = ('{"topic": "log retention policy", "owner": "Emily", "mine": true, "floor": "Emily", '
        '"asks": [{"id": "a1", "t": "10:00:05", "who": "Emily", "what": "ask the client about log retention", '
        '"type": "request"}]')
TAIL = (', "actions": [{"id": "m1", "what": "ask the client about log retention", "due": "Friday", "from": "Emily"}], '
        '"decisions": ["keep logs 90 days"], "speech_done": []}')
TIP = '{"gist": "Retention: ask them on Friday", "level": "red", "topic": "retention", "phrase": "I will ask them on Friday."}'


class SlowTailPicture:
    """The picture streams its head, then holds its tail until the ask's tip was requested (or 3 s): the tip of an
    ask starts while the picture is still streaming only when the engine reads the stream."""
    name = "fake"

    def __init__(self, tails=(TAIL,)):
        self.tails = list(tails)                   # one per picture round, the last one repeats
        self.tip_asked = threading.Event()
        self.tip_during_picture = None
        self.tip_users = []
        self.calls = []

    def describe(self, model):
        return {"route": "fake", "model": model}

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        from livetips_m0.providers import user_text
        user = user_text(user)
        self.calls.append(user)
        c = Completion(model=model, t_start=time.monotonic())
        c.t_first_token = time.monotonic()
        if "PREVIOUS STATE" in user:
            if on_text:
                on_text(HEAD)
            self.tip_during_picture = self.tip_asked.wait(3)
            c.text = HEAD + (self.tails.pop(0) if len(self.tails) > 1 else self.tails[0])
            if on_text:
                on_text(c.text)
        elif "Open request to the PM" in user:
            self.tip_users.append(user)
            c.text = TIP
            if on_text:
                on_text(c.text)                    # the gist row is written before the picture may go on
            self.tip_asked.set()
        else:
            c.text = '{"need_tip": false, "level": "none", "trigger": "none", "topic": "x"}'
        c.t_done = time.monotonic()
        c.input_tokens, c.output_tokens = 100, len(c.text) // 4
        return c


def _settle(eng):
    end = time.monotonic() + 10
    while time.monotonic() < end and any(not f.done() for f in list(eng.futures)):
        time.sleep(0.01)


def _run(tmp_path, prov=None, wrap=None, second=False, **extra):
    from livetips_m0.replay import build_engine
    from livetips_m0.transcript import parse_line
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")), **extra)
    clock = {"t": 36006.0}
    prov = prov or SlowTailPicture()
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: clock["t"], wrap(prov) if wrap else prov)
    eng.on_line(parse_line("[10:00:05] Other (en): Alex will ask the client about log retention.", 1, "Me"))
    _settle(eng)
    if second:                                     # a next round: the picture still lists the same ask
        clock["t"] = 36020.0
        eng.on_line(parse_line("[10:00:18] Other (en): The backup window is on Sunday night.", 2, "Me"))
        _settle(eng)

    def rd(name):
        p = tmp_path / "o" / ("demo-call.app." + name + ".jsonl")
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    return eng, prov, rd("tips"), rd("timing")


def test_the_ask_tip_starts_while_the_picture_still_streams(tmp_path):
    eng, prov, tips, timing = _run(tmp_path)
    assert prov.tip_during_picture is True               # old code: the tip waited for the whole picture (False)
    kinds = [t.get("kind") for t in tips if t.get("kind") in ("tip", "situation")]
    assert kinds.index("tip") < kinds.index("situation")  # the answer is on screen before the picture row
    rows = [r for r in timing if r.get("route") == "situation"]
    assert len(rows) == 1 and rows[0]["outcome"] == "emitted" and rows[0]["sit_early"] is True   # once, not twice
    assert rows[0]["sit_start"] <= rows[0]["sit_asks_at"] <= rows[0]["tip_start"]
    # the tip read the streamed head as its state (the published picture was still empty)
    assert '"topic": "log retention policy"' in prov.tip_users[0] and "ask the client about log retention" in prov.tip_users[0]
    assert eng.situation["actions"][0]["due"] == "Friday"   # the whole picture is applied as before
    assert eng.sit_heads == {}


def test_without_the_stream_the_tip_waits_for_the_whole_picture(tmp_path):
    eng, prov, tips, timing = _run(tmp_path, situation_stream_asks=False)
    assert prov.tip_during_picture is False
    rows = [r for r in timing if r.get("route") == "situation"]
    assert len(rows) == 1 and rows[0]["outcome"] == "emitted" and rows[0]["sit_early"] is False
    kinds = [t.get("kind") for t in tips if t.get("kind") in ("tip", "situation")]
    assert kinds.index("situation") < kinds.index("tip")


def test_through_the_hedged_provider_the_stream_reaches_the_engine(tmp_path):
    from livetips_m0.providers import HedgedProvider
    eng, prov, tips, timing = _run(tmp_path, wrap=lambda p: HedgedProvider(p, {}, default_after=30.0))
    assert prov.tip_during_picture is True
    assert [r["sit_early"] for r in timing if r.get("route") == "situation"] == [True]


def test_a_cut_picture_keeps_its_streamed_ask_once_and_its_head_goes_with_the_next_picture(tmp_path):
    # the stream stops in the tail (output limit, network): the whole picture is dropped as before, the ask's answer
    # that started from the stream stays; the next good picture lists the same ask and does not answer it again
    prov = SlowTailPicture(tails=(', "actions": [{"id": "m1", "what": "ask the cli', TAIL))
    eng, prov, tips, timing = _run(tmp_path, prov=prov, second=True)
    rows = [r for r in timing if r.get("route") == "situation"]
    assert len(rows) == 1 and rows[0]["outcome"] == "emitted" and rows[0]["sit_early"] is True
    assert len([t for t in tips if t.get("kind") == "tip" and not t.get("partial")]) == 1
    assert eng.situation["actions"][0]["due"] == "Friday" and eng.sit_heads == {}
    assert eng._sit_head(eng.history[0]) is None


def test_an_error_in_the_early_asks_never_reaches_the_stream(tmp_path, monkeypatch):
    import livetips_m0.engine as engine_mod

    def boom(buf):
        raise ValueError("bad head")
    monkeypatch.setattr(engine_mod, "streamed_head", boom)
    eng, prov, tips, timing = _run(tmp_path)
    assert any(r.get("outcome") == "early_asks_error" for r in timing)
    rows = [r for r in timing if r.get("route") == "situation"]
    assert len(rows) == 1 and rows[0]["outcome"] == "emitted" and rows[0]["sit_early"] is False   # the whole picture


def test_a_line_before_the_interval_gets_its_picture_when_the_interval_is_over(tmp_path):
    # an ask said 8 s after the last round is not due yet; nobody speaks after it. Before PB-174 its picture (and so
    # its answer) waited for the next line said after the interval; now the engine's tick starts the round at 10 s.
    from livetips_m0.replay import build_engine
    from livetips_m0.transcript import parse_line
    prov = SlowTailPicture()
    prov.tip_asked.set()                           # no holding of the tail here
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    clock = {"t": 36001.0}
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: clock["t"], prov)
    eng.on_line(parse_line("[10:00:00] Other (en): Morning everyone, the agenda is short today.", 1, "Me"))
    _settle(eng)
    rounds = lambda: sum(1 for c in prov.calls if "PREVIOUS STATE" in c)   # noqa: E731
    assert rounds() == 1
    clock["t"] = 36009.0                           # not a strong line: no name, no "you", no question mark
    eng.on_line(parse_line("[10:00:05] Other (en): The client still waits for an answer on log retention.", 2, "Me"))
    _settle(eng)
    assert rounds() == 1 and eng.sit_waiting is not None        # not due yet: 8 s after the last round
    eng.tick()
    _settle(eng)
    assert rounds() == 1                           # still inside the interval: nothing
    clock["t"] = 36011.5
    eng.tick()
    _settle(eng)
    assert rounds() == 2 and eng.sit_waiting is None
    second = [c for c in prov.calls if "PREVIOUS STATE" in c][1]
    assert "an answer on log retention" in second.split("NEW LINES:", 1)[1]      # the waiting line is in this round
    eng.tick()
    _settle(eng)
    assert rounds() == 2                           # one round per waiting line, no extra rounds


def test_streamed_head_waits_for_the_whole_asks_array():
    assert streamed_head('{"topic": "x", "asks": [{"what": "a [b"') is None
    assert streamed_head('{"topic": "x", "owner": "') is None
    assert streamed_head("") is None
    got = streamed_head('```json\n{"topic": "x", "mine": true, "asks": [{"what": "say \\"]\\" now", "t": "1"}], "act')
    assert got == {"topic": "x", "mine": True, "asks": [{"what": 'say "]" now', "t": "1"}]}
    assert streamed_head('{"topic": "x", "asks": []}') == {"topic": "x", "asks": []}
    # keys before the asks that do not parse: the asks alone
    assert streamed_head('{"topic": "x" "owner": 1, "asks": [{"what": "q"}], ') == {"asks": [{"what": "q"}]}


def test_latency_audit_splits_an_ask_into_stages():
    rows = [{"route": "situation", "src": "10:00:05", "written": 36010.0, "sit_start": 36011.0,
             "sit_asks_at": 36013.0, "tip_start": 36013.5, "shown_at": 36015.0, "sit_early": True},
            {"route": "situation", "src": "10:00:20", "written": 36024.0, "sit_start": 36023.98,
             "sit_asks_at": 36030.0, "tip_start": 36030.0, "emit_at": 36032.0},
            {"route": "direct", "src": "10:00:30", "written": 36031.0, "shown_at": 36033.0}]
    st = ask_stages(rows)
    assert st["early"] == 1 and st["line_to_shown"]["n"] == 2
    assert st["speech_and_asr"]["max_s"] == 5.0
    assert st["wait_for_picture"]["n"] == 2 and st["wait_for_picture"]["max_s"] == 1.0   # 20 ms of clock jitter: 0
    assert round(st["picture_to_asks"]["max_s"], 2) == 6.02 and st["tip_to_first_gist"]["max_s"] == 2.0
    assert st["line_to_shown"]["max_s"] == 12.0
