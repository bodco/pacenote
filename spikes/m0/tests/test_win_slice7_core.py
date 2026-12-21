"""W14 (slice 7, Windows): the deck reader, the recording logic and the answer cards re-homed in the core from the
Mac app (Deck.swift, Presentation.swift, RecordingCore.swift, CallConsent.swift, AnswerCardsCore.swift). Each test
mirrors a case of CoreChecks, so both platforms read the same files the same way."""
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from livetips_m0 import answer_cards, deck, recording


# ---------- deck ----------

def make_pptx(p: Path, slides, order=None, hidden=(), notes=None):
    """A minimal .pptx: slideN.xml files, presentation.xml with the show order, optional notes pages."""
    order = order or list(range(1, len(slides) + 1))
    with zipfile.ZipFile(p, "w") as z:
        rels = "".join(f'<Relationship Id="rId{i}" Type="x/slide" Target="slides/slide{i}.xml"/>' for i in range(1, len(slides) + 1))
        z.writestr("ppt/_rels/presentation.xml.rels", f"<Relationships>{rels}</Relationships>")
        ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{i}"/>' for i in order)
        z.writestr("ppt/presentation.xml", f"<p:presentation><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>")
        for i, paras in enumerate(slides, 1):
            body = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paras)
            show = ' show="0"' if i in hidden else ""
            z.writestr(f"ppt/slides/slide{i}.xml", f'<p:sld xmlns:p="p"{show}><p:cSld>{body}</p:cSld></p:sld>')
            if notes and i in notes:
                z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels",
                           f'<Relationships><Relationship Id="r1" Type="http://x/notesSlide" Target="../notesSlides/notesSlide{i}.xml"/></Relationships>')
                z.writestr(f"ppt/notesSlides/notesSlide{i}.xml",
                           '<p:notes><p:sp><p:nvSpPr><p:ph type="sldImg"/></p:nvSpPr></p:sp>'
                           f'<p:sp><p:nvSpPr><p:ph type="body"/></p:nvSpPr><a:p><a:t>{notes[i]}</a:t></a:p></p:sp></p:notes>')


def test_pptx_in_show_order_without_hidden_slides_and_with_notes(tmp_path):
    f = tmp_path / "talk.pptx"
    make_pptx(f, [["Intro", "Hello"], ["Plan", "Step one", "Step two"], ["Hidden"], ["Q&amp;A &#8211; end"]],
              order=[2, 1, 3, 4], hidden={3}, notes={2: "Say the dates"})
    info = deck.read(str(f), str(tmp_path / "decks"))
    titles = [s["title"] for s in info["slides"]]
    assert titles == ["Plan", "Intro", "Q&A \u2013 end"]
    assert info["slides"][0]["text"] == "Step one\nStep two"
    assert info["slides"][0]["notes"] == "Say the dates"
    assert info["slides"][2]["src"] == 4                  # PowerPoint counts the hidden slide during the show
    assert "src" not in info["slides"][0]
    assert info["id"] and Path(info["dir"]).name == info["id"]   # the shell names the deck by this id
    assert info["format"] == "PowerPoint"
    assert (Path(info["dir"]) / "deck.json").exists()


def test_slide_files_fall_back_to_file_numbers():
    files = ["ppt/slides/slide10.xml", "ppt/slides/slide2.xml", "ppt/slides/slide1.xml", "ppt/slides/_rels/slide1.xml.rels"]
    assert deck.slide_files(files, "", "") == ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml", "ppt/slides/slide10.xml"]


@pytest.mark.parametrize("text,expect", [
    ("# Talk\n## One\nA\n## Two\nB\n### sub\nC", [("One", "A"), ("Two", "B\nsub\nC")]),       # one heading level only
    ("Slide 1: Start\nhello\n## inside\nSlide 2: End\nbye", [("Start", "hello\ninside"), ("End", "bye")]),
    ("First\ntext\n\nSecond\nmore", [("First", "text"), ("Second", "more")]),                  # blank lines
    ("A\n---\nB\nb2", [("A", ""), ("B", "b2")]),
])
def test_text_outline_cuts_like_the_mac(text, expect):
    assert deck.outline_blocks(text) == expect


def test_mac_only_formats_say_so(tmp_path):
    with pytest.raises(deck.DeckError) as e:
        deck.read(str(tmp_path / "a.key"), str(tmp_path))
    assert e.value.code == "format"


@pytest.mark.parametrize("line,expect", [
    ("slides 5-9 Mike", ([5, 6, 7, 8, 9], "Mike")),
    ("1, 14 all", ([1, 14], "all")),
    ("10-13 me", ([10, 11, 12, 13], "me")),
    ("2\u20133 усі", ([2, 3], "all")),
    ("3 emily", ([3], "Emily Stone")),
    ("nothing", None),
    ("99 me", None),
])
def test_owner_lines(line, expect):
    assert deck.parse_owners(line, ["Emily Stone", "Mike"], 14) == expect


def test_plain_talk_even_budgets_and_owners(tmp_path):
    stem = tmp_path / "live" / "2026-12-18-1000-demo.app"
    stem.parent.mkdir(parents=True)
    info = {"file": "C:/decks/Q4 review.pptx", "slides": [{"n": 1, "title": "A", "text": "l1\nl2\nl3\nl4"}, {"n": 2, "title": "B", "text": ""}]}
    r = deck.write_talk(info, str(stem), 10, {2: "Mike"}, qa_min=5, speakers=["Mike"])
    d = json.loads(Path(r["slides_json"]).read_text(encoding="utf-8"))
    assert d["title"] == "Q4 review" and d["talk_min"] == 10 and d["qa_min"] == 5
    assert [s["sec"] for s in d["slides"]] == [300, 300]
    assert len(d["slides"][0]["body"]) == 3 and d["slides"][0]["who"] == "me"
    assert d["slides"][1]["who"] == "other" and d["slides"][1]["speaker"] == "Mike"
    assert Path(str(stem) + ".deck.json").exists()
    assert deck.plain_talk({"slides": [{"n": n, "title": "x"} for n in range(1, 60)]}, 5)["slides"][0]["sec"] == 30


def test_a_prepared_talk_becomes_the_calls_own(tmp_path):
    base = tmp_path / "decks" / "abc" / "talk"
    base.parent.mkdir(parents=True)
    deck.write_talk({"slides": [{"n": 1, "title": "A", "text": ""}]}, str(base), 5)
    call = tmp_path / "live" / "2026-12-18-1000-demo" / "2026-12-18-1000-demo.app.md"
    call.parent.mkdir(parents=True)
    r = deck.adopt(str(base), str(call))
    assert r["ok"] and set(r["files"]) == {".slides.json", ".deck.json"}
    got = Path(r["files"][".slides.json"])
    assert got.exists() and json.loads(got.read_text(encoding="utf-8"))["slides"][0]["title"] == "A"
    assert not deck.adopt(str(tmp_path / "none"), str(call))["ok"]


def test_the_recorder_reads_the_plain_talk(tmp_path):
    """The slides.json the deck writes is what the recorder's presentation tracker parses (parse_slides)."""
    import importlib.util, sys
    repo = Path(__file__).absolute().parents[3]
    spec = importlib.util.spec_from_file_location("lt_transcriber_w14", repo / "recorder" / "src" / "transcriber.py")
    T = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_w14"] = T
    spec.loader.exec_module(T)
    talk = deck.plain_talk({"slides": [{"n": 1, "title": "Intro", "text": "hi"}, {"n": 2, "title": "End", "text": ""}]}, 4, {2: "all"})
    sl = T.parse_slides(talk)
    assert len(sl) == 2


# ---------- recording ----------

def test_settings_fall_back_one_by_one(tmp_path):
    s = recording.normalize({"kind": "audio", "codec": "av1", "quality": "sharp", "auto": "yes", "mic": False})
    assert s["kind"] == "audio" and s["codec"] == "hevc" and s["quality"] == "sharp" and s["auto"] is False and s["mic"] is False
    assert recording.default_for_call(s) == "off"
    saved = recording.save(tmp_path, {"auto": True, "kind": "video"})
    assert recording.default_for_call(saved) == "video"
    assert recording.load(tmp_path)["auto"] is True


def test_presets_and_sizes():
    light = recording.preset("light")
    assert (light["maxWidth"], light["fps"]) == (1280, 10)
    assert recording.preset("nope")["id"] == "standard"
    assert recording.output_size(2560, 1440, 1280) == (1280, 720)
    assert recording.output_size(1279, 721, 1920) == (1278, 720)       # even numbers
    assert recording.mb_per_hour(light, "h264") == recording.mb(600 + recording.AUDIO_KBPS)


def test_files_parts_and_meta(tmp_path):
    t = tmp_path / "Demo" / "live" / "2026-12-18-1000-sync" / "2026-12-18-1000-sync.app.md"
    t.parent.mkdir(parents=True)
    t.write_text("x", encoding="utf-8")
    assert recording.stem(str(t)) == "2026-12-18-1000-sync"
    first = recording.part_path(str(t), 1, False)
    assert first == tmp_path / "Demo" / "video" / "2026-12-18-1000-sync.recording.mp4"
    assert recording.part_path(str(t), 2, True).name == "2026-12-18-1000-sync.recording-2.m4a"
    assert recording.next_part(str(t)) == 1
    first.parent.mkdir(parents=True)
    first.write_bytes(b"0" * 1000)
    assert recording.next_part(str(t)) == 2                        # a file without meta keeps its number
    d = recording.add_part(str(t), str(first), "video", 61.234, "window:Zoom - Meeting", title="Sync")
    assert d["parts"][0]["bytes"] == 1000 and d["parts"][0]["seconds"] == 61.23 and d["title"] == "Sync"
    # the recorder's language fields stay (call_layout.save_spoken writes into the same file)
    from livetips_m0 import call_layout
    call_layout.save_spoken(str(t), {"en": 30.0}, "en")
    v = recording.parts_view(str(t))
    assert v["parts"][0]["exists"] and v["seconds"] == 61.2
    meta = json.loads(recording.meta_path(str(t)).read_text(encoding="utf-8"))
    assert meta["dominant_language"] == "en" and len(meta["parts"]) == 1


def test_plan_follows_settings(tmp_path):
    t = tmp_path / "P" / "live" / "x.app.md"
    t.parent.mkdir(parents=True)
    recording.save(tmp_path, {"quality": "standard", "codec": "h264", "mic": False})
    p = recording.plan(tmp_path, str(t), "video")
    assert p["file"].endswith("x.recording.mp4") and not p["needs_pick"]
    a = p["args"]
    assert a[a.index("--fps") + 1] == "12" and a[a.index("--kbps") + 1] == "1200" and a[a.index("--mic") + 1] == "off"
    assert a[a.index("--source") + 1] == "display:"
    s = recording.plan(tmp_path, str(t), "audio")
    assert s["file"].endswith(".m4a") and "--source" not in s["args"]
    recording.save(tmp_path, {"source": "window"})
    assert recording.plan(tmp_path, str(t), "video")["needs_pick"]
    assert not recording.plan(tmp_path, str(t), "video", source="window:1234")["needs_pick"]


def test_call_window_ranking():
    ws = [{"exe": "C:\\x\\Zoom.exe", "title": "Zoom Workplace", "width": 900, "height": 600},
          {"exe": "chrome.exe", "title": "Weekly sync - Google Meet - Google Chrome", "width": 1600, "height": 900},
          {"exe": "Zoom.exe", "title": "Zoom Meeting", "width": 1200, "height": 800},
          {"exe": "slack.exe", "title": "general", "width": 1000, "height": 800},
          {"exe": "ms-teams.exe", "title": "Chat", "width": 100, "height": 100}]
    assert recording.window_score(ws[0]) == 4 and recording.window_score(ws[3]) == 0 and recording.window_score(ws[4]) == 0
    assert recording.best_window(ws)["title"] == "Zoom Meeting"
    assert recording.window_score({"exe": "msedge.exe", "title": "Meeting notes", "width": 800, "height": 600}) == 0  # "meeting" is not "meet"
    assert recording.best_window([]) is None
    assert recording.window_label({"app": "Zoom", "title": "Zoom Meeting"}) == "Zoom - Zoom Meeting"


def test_consent_lines(tmp_path):
    tips = tmp_path / "x.app.tips.jsonl"
    tips.write_text('{"kind": "tip"}\n', encoding="utf-8")
    t0 = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert recording.record_consent(str(tips), "none", at=t0)
    assert not recording.record_consent(str(tips), "unknown")
    assert recording.record_consent(str(tips), "said", recorded=True, at=datetime(2026, 12, 18, 10, 1, tzinfo=timezone.utc))
    ev = recording.consent_events(tips.read_text(encoding="utf-8"))
    assert [e["mode"] for e in ev] == ["none", "said"] and ev[1]["recorded"] is True and "text" not in ev[1]
    st = recording.consent_state(ev)
    assert st["mode"] == "said" and st["at"] == "2026-12-18T10:01:00Z"
    assert recording.consent_state([])["mode"] == "unknown"
    s = recording.normalize({})
    assert "records" in recording.consent_text(s, "en", True) and "записує" in recording.consent_text(s, "uk", True)


# ---------- answer cards ----------

DOC = """# Answer cards
Short answers for Acme calls.

## How much does it cost?
From 4000 a month.
Tags: price, budget
Use when: they ask about money
Type: price
Limit: 3500

## Versus Rival
We ship faster.
Tags: competitor
We win: support
They win: price
"""


def test_cards_round_trip_keeps_the_preamble(tmp_path):
    pre, cards = answer_cards.parse(DOC)
    assert pre == "# Answer cards\nShort answers for Acme calls."
    assert [c["kind"] for c in cards] == ["price", "competitor"]
    assert cards[0]["limit"] == "3500" and cards[1]["weWin"] == "support"
    text = answer_cards.render(pre, cards)
    assert answer_cards.parse(text) == (pre, cards)
    # the engine's reader sees the same cards
    from livetips_m0 import sales
    eng = sales.parse_cards(text)
    assert eng[0]["limit"] == "3500" and eng[1]["we_win"] == "support"


def test_cards_markdown_has_no_long_dash_and_add_creates_the_file(tmp_path):
    c = answer_cards.blank("Timeline \u2014 when")
    c["answer"] = "Six weeks \u2014 usually"
    md = answer_cards.markdown(c)
    assert "\u2014" not in md
    assert answer_cards.main(["add", "--root", str(tmp_path), "--card", json.dumps(c)]) == 0
    pre, cards = answer_cards.read(str(tmp_path))
    assert pre == "# Answer cards" and cards[0]["title"] == "Timeline - when"


def test_sales_fix_cycles_and_scores(tmp_path):
    md = tmp_path / "live" / "x.app.md"
    md.parent.mkdir(parents=True)
    p = answer_cards.sales_path(str(md))
    p.write_text(json.dumps({"method": "general", "plan": ["pain", "value"], "next_step": {},
                             "criteria": [{"criterion": "pain", "state": "unknown"}, {"criterion": "value", "state": "partial"}],
                             "scorecard": {"known": 0, "total": 2}}), encoding="utf-8")
    d = answer_cards.sales_fix(str(md), "value")
    assert d["criteria"][1]["state"] == "known" and d["scorecard"]["known"] == 1
    assert d["method_score"]["plan"]["points"] == 2
    d = answer_cards.sales_fix(str(md), "value")
    assert d["criteria"][1]["state"] == "unknown"


# ---------- talk and rehearsal ----------

from livetips_m0 import talk


def _talk(tmp_path):
    base = tmp_path / "talks" / "q4-review"
    base.parent.mkdir(parents=True)
    talk.path(str(base)).write_text(json.dumps({"title": "Q4", "talk_min": 10, "slides": [
        {"n": 1, "title": "Intro", "who": "me", "sec": 60, "body": [{"k": "p", "t": "We start. Then we plan. Then we go"}, {"k": "h", "t": "hint"}]},
        {"n": 2, "title": "Numbers", "who": "other", "speaker": "Mike", "sec": 120, "body": []},
        {"n": 3, "title": "Ask", "who": "shared", "sec": 30, "body": ["Questions?"],
         "qa": [{"q": "What does it cost?", "a": "Old", "keywords": ["cost"]}]},
    ]}), encoding="utf-8")
    return str(base)


def test_talk_view_and_edit_keep_other_lines(tmp_path):
    base = _talk(tmp_path)
    s = talk.show(base, str(tmp_path))
    assert [v["mine"] for v in s["slides"]] == [True, False, True] and s["mine_sec"] == 90
    assert s["slides"][0]["say"] == "We start. Then we plan. Then we go" and s["slides"][0]["other"] == [{"k": "h", "t": "hint"}]
    v = talk.edit(base, 1, {"say": "One line\n\nTwo", "sec": 5, "qa": [{"q": "When is the launch date?", "a": "May"}]})
    assert v["edited"] and v["sec"] == 10 and v["say"] == "One line\nTwo"
    raw = talk.load(base)["slides"][0]
    assert raw["body"][-1] == {"k": "h", "t": "hint"} and raw["qa"][0]["keywords"] == ["when", "launch", "date"]
    with pytest.raises(ValueError):
        talk.edit(base, 9, {})


def test_rehearsal_steps_result_and_apply(tmp_path):
    base = _talk(tmp_path)
    st = talk.steps(base)
    assert [s["n"] for s in st] == [1, 3]                         # a colleague's slide is skipped
    assert talk.entry(str(tmp_path), base) == {"last": None, "before_update": False, "minutes": 5}
    scored = [{"q": "What does it cost?", "score": 2, "better": "From 4000 a month.", "slide": 3},
              {"q": "Who decides?", "score": 5, "better": "x", "slide": 1}]
    r = talk.result(str(tmp_path), base, {1: 150, 3: 30}, scored, "Clear start")
    assert r["score"] == 3.5 and r["over"] == [1] and r["over_by"] == "1:30"
    assert r["proposal"]["say"] == {"1": "We start."} and r["proposal"]["qa"] == {"3": [{"q": "What does it cost?", "a": "From 4000 a month."}]}
    assert talk.entry(str(tmp_path), base)["last"]["score"] == 3.5
    out = talk.apply(base, r["proposal"])
    assert out["changed"] == [1, 3]
    sl = talk.load(base)["slides"]
    assert sl[0]["body"][0]["t"] == "We start." and sl[2]["qa"][0]["a"] == "From 4000 a month." and sl[2]["edited"]


def test_talk_helpers():
    assert talk.short_list([3, 6, 7, 8, 1]) == "1, 3, 6-8"
    assert talk.short_list([4, 5]) == "4, 5"
    assert talk.clock(3725) == "1:02:05" and talk.clock(65) == "1:05"
    assert talk.average([{"score": 4}, {"score": 3}, {"score": 0}]) == 3.5
