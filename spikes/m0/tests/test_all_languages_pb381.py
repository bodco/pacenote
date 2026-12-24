"""PB-381 (owner 24.12): every place a content language is chosen offers the whole list, and a brief, a tip and a call
analysis asked in pl or de keep that code through every step. Fixed texts that exist only in en and uk fall back to
English; the content does not. The last tests fail when a content language choice is again a fixed pair."""
import datetime as dt
import inspect
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from livetips_m0 import call_analysis as CA
from livetips_m0 import call_analysis_run as J
from livetips_m0 import call_language, callnotes, live, localprep, memory, rehearse, sales, sheetcall, transcript, translate_text
from livetips_m0.engine import Engine
from livetips_m0.evidence import ingest
from livetips_m0.prompt import TIP_TASK, PromptBuilder
from livetips_m0.providers import FakeProvider
from livetips_m0.rules import Rules
from livetips_m0.sheet import prompt as SP

REPO = Path(__file__).resolve().parents[3]
LANGS = ("pl", "de")


def _swift_list():
    s = (REPO / "app/Sources/LiveTipsCore/CallLanguage.swift").read_text(encoding="utf-8")
    block = s[s.index("public static let all: [(code: String, name: String)] = ["):]
    block = block[:block.index("\n    ]")]
    return dict(re.findall(r'\("([a-z]+)", "([^"]+)"\)', block))


def _ts_list():
    s = (REPO / "win/app/src/calllang.ts").read_text(encoding="utf-8")
    block = s[s.index("export const NAMES"):]
    block = block[:block.index("};")]
    return dict(re.findall(r'(\w+): "([^"]+)"', block.split("=", 1)[1]))


def test_the_core_knows_every_language_of_the_pickers():
    """One list on every platform: the Mac picker (CallLanguage.all), the Windows picker and the core's names."""
    assert _swift_list() == call_language.NAMES == _ts_list()
    assert len(call_language.NAMES) == 100
    assert call_language.language_name("ja") == "Japanese" and call_language.prompt_name("pl") == "Polish (pl)"
    assert call_language.normalize("yue") == "yue" and call_language.normalize("ukr") is None
    assert call_language.normalize("mix") is None


@pytest.mark.parametrize("code", LANGS)
def test_a_tip_keeps_the_language_from_the_switch_to_the_prompt(code):
    """The window's switch (live._tips_lang) takes pl and de, the tip prompt names the language, the engine's own
    model requests are told it, and the helper-text check (it knows only uk and en) skips it instead of changing it."""
    pb = PromptBuilder(Rules(), {"tips_lang": "en", "langs": ["en", code]})
    eng = SimpleNamespace(cfg={"tips_lang": "en"}, prompt=pb, out_tips=SimpleNamespace(write=lambda o: None))
    live.handle_setting(eng, "tips_lang", code)
    assert eng.cfg["tips_lang"] == code and pb.fmt["tips_lang"] == code
    task = TIP_TASK.format(event="x", **pb.fmt)
    assert "Tips language: {}.".format(call_language.prompt_name(code)) in task
    e = SimpleNamespace(cfg={"tips_lang": code}, meta=lambda: {})
    assert Engine._tips_code(e) == code
    assert Engine._tips_name(SimpleNamespace(_tips_code=lambda: code)) == call_language.NAMES[code]
    assert Engine._helper_tips(e) is None                  # no uk/en check on a pl or de card: nothing is dropped


def test_a_tip_prompt_from_the_start_names_the_call_language():
    pb = PromptBuilder(Rules(), {"tips_lang": "de", "langs": ["de"]})
    assert "Tips language: German (de)." in TIP_TASK.format(event="x", **pb.fmt)
    assert PromptBuilder(Rules(), {"tips_lang": "uk", "langs": ["uk"]}).fmt["tips_lang_name"] == "Ukrainian (uk)"


@pytest.mark.parametrize("code", LANGS)
def test_a_brief_keeps_the_language_picked_by_hand(code, tmp_path):
    """The brief language picked by hand (any of the list) wins over the call's first language in the shell's Sheet
    request, and the Sheet's and the local brief's prompts name it."""
    root = tmp_path / "proj"
    root.mkdir()
    out = sheetcall.request({"project": {"root": str(root), "slug": "proj"}, "title": "Weekly sync",
                             "languages": ["en", "uk"], "language": code},
                            now=dt.datetime(2026, 12, 24, 10, 0))
    assert out["language"] == code and out["languages"] == ["en", "uk"]
    name = call_language.NAMES[code]
    assert "Write the fact texts in {}".format(name) in SP.system(out["language"], out["languages"])
    assert localprep.lang_name(code) == name
    nothing = sheetcall.request({"project": {"root": str(root), "slug": "proj"}, "title": "Weekly sync",
                                 "languages": [code, "en"]}, now=dt.datetime(2026, 12, 24, 10, 0))
    assert nothing["language"] == code                     # the default: the call's first language


def _call(tmp_path, code, n=24):
    folder = tmp_path / "live" / "2026-12-20-weekly-sync"
    folder.mkdir(parents=True)
    md = folder / "2026-12-20-1000-weekly-sync.app.md"
    rows = ["# Live transcript: Weekly sync", ""]
    for i in range(n):
        t = "10:%02d:%02d" % (i // 2, (i % 2) * 30)
        rows.append("[%s] Я (%s): Our goal today is to agree the release plan, point %d." % (t, code, i) if i % 2 == 0
                    else "[%s] Співрозмовник (%s): Mike will send the plan on Friday, point %d." % (t, code, i))
    md.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")
    return md


def _answer():
    return json.dumps({"criteria": [{"criterion": "goal", "level": 2, "explanation": "The goal was said first.",
                                     "evidence": [{"quote": "Our goal today is to agree the release plan", "t": "10:00:00"}],
                                     "better": ""}],
                       "summary": "A short sync.", "went_well": ["goal"], "next_time": []})


@pytest.mark.parametrize("code", LANGS)
def test_a_call_analysis_keeps_the_call_language(code, tmp_path):
    """A call spoken in pl or de is analysed in it; criteria names (fixed texts in en and uk) fall back to English."""
    md = _call(tmp_path, code)
    asked = []

    def ask(system, user):
        asked.append(system)
        return {"ok": True, "text": _answer(), "route": "api"}

    J.run(md, state=tmp_path / "state", ask=ask, now=dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc), route="api")
    assert asked and 'in the language with code "{}"'.format(code) in asked[0]


@pytest.mark.parametrize("code", LANGS)
def test_a_call_analysis_follows_the_output_language_picked_for_the_call(code, tmp_path):
    md = _call(tmp_path, "en")
    call_language.write_sidecar(md, output_language=code)
    asked = []
    J.run(md, state=tmp_path / "state", ask=lambda s, u: (asked.append(s), {"ok": True, "text": _answer(), "route": "api"})[1],
          now=dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc), route="api")
    assert asked and 'in the language with code "{}"'.format(code) in asked[0]
    lines = J.parse(md)
    assert J.output_lang(md, J.facts(lines)) == code
    assert 'code "en"' in CA.prompt({"name_en": "x"}, [], lines[:3])["system"]     # the replay's default stays


def test_sales_fixed_texts_of_another_language_fall_back_to_english():
    """Before PB-381 any language but en became Ukrainian."""
    for code in LANGS:
        assert sales.SalesTracker(Rules().sales, "general", lang=code).lang == "en"
    assert sales.SalesTracker(Rules().sales, "general", lang="uk").lang == "uk"


# --- the review of 24.12: the places that still knew two languages ---

def _line(tag, who="Mike"):
    return "[10:00:01] %s (%s): Our export plan is ready." % (who, tag)


@pytest.mark.parametrize("code", ["pl", "yue", "haw"])
def test_a_transcript_line_keeps_its_language_tag(code):
    """Cantonese and Hawaiian have three letters: their lines are lines of the call, tagged with their language."""
    m = transcript.LINE_RE.match(_line(code))
    assert m and m.group(2) == "Mike" and m.group(4) == code
    text = "\n".join([_line(code)] * 3)
    assert call_language.spoken(text).dominant == code and callnotes.call_lang(text) == code
    assert ingest.SPEAKER_RX.match(_line(code))
    header = "- Languages: main = %s\n" % code
    assert call_language.spoken(header).dominant == code and callnotes.call_lang(header) == code


@pytest.mark.parametrize("word", ["you", "all", "ukr", "team"])
def test_a_word_in_brackets_is_not_a_language_tag(word):
    assert transcript.LINE_RE.match(_line(word)) is None
    assert call_language.spoken(_line(word)).dominant is None
    assert callnotes.call_lang(_line(word), "en") == "en"


def _found(model, user):
    return json.dumps({"answer": "Ready.", "quote": "Our export plan is ready", "passage": 0, "found": True})


def test_project_memory_answers_in_the_language_of_the_calls(tmp_path, monkeypatch):
    """auto: the output language of the calls the passages come from (a pick for the call wins); a code is taken as given."""
    live_dir = tmp_path / "live"
    live_dir.mkdir()
    md = live_dir / "2026-12-20-1000-weekly-sync.app.md"
    md.write_text("# Live transcript\n\n" + _line("de") + "\n" + _line("de", "Emily") + "\n", encoding="utf-8")
    asked = []
    real = memory.ask_json
    monkeypatch.setattr(memory, "ask_json", lambda system, *a, **k: (asked.append(system), real(system, *a, **k))[1])
    memory.ask(tmp_path, "export plan ready", None, "fake", provider=FakeProvider(_found))
    memory.ask(tmp_path, "export plan ready", None, "fake", "pl", FakeProvider(_found))
    call_language.write_sidecar(md, output_language="fr")
    memory.ask(tmp_path, "export plan ready", None, "fake", "auto", FakeProvider(_found))
    assert ["German" in asked[0], "Polish" in asked[1], "French" in asked[2]] == [True] * 3
    assert memory.answer_lang([]) == "en"


def test_a_rehearsal_speaks_the_language_of_the_preparation(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(rehearse, "ask_json", lambda system, *a: (asked.append(system), ({}, 0.0))[1])
    base = str(tmp_path / "2026-12-24-1000-demo")
    rehearse.questions(base, "de")
    rehearse.score(base, [{"q": "Q", "a": "A"}], "de")
    assert all("German" in s for s in asked) and len(asked) == 2
    Path(base + ".sheet.json").write_text(json.dumps({"language": "pl"}), encoding="utf-8")
    rehearse.questions(base, "de")
    rehearse.score(base, [{"q": "Q", "a": "A"}])
    assert all("Polish" in s for s in asked[2:]) and len(asked) == 4
    Path(base + ".sheet.json").write_text("[]", encoding="utf-8")
    assert rehearse.lang_name(base, "uk") == "Ukrainian"      # an unreadable sheet: the call's language


def test_a_translated_line_names_any_language():
    assert translate_text.NAMES is call_language.NAMES


# --- the guard: a content language choice is never again a fixed pair of uk and en ---

FIXED_PAIRS = [
    ("app/Sources/LiveTips/CallEngine.swift", '["uk", "en"].contains'),
    ("app/Sources/LiveTips/ProjectWizard.swift", 'Text("Українська").tag("uk")'),
    ("app/Sources/LiveTips/Daybook/DayPrep.swift", "if draft.isMultiLanguage"),
    ("app/Sources/LiveTips/MeetingSheetPrep.swift", "if draft.isMultiLanguage"),
    ("app/Sources/LiveTips/MeetingSheetDraft.swift", "!callLanguages.contains(o) { outputLanguage = nil }"),
    ("app/Resources/tips/tips.js", "c === 'uk' || c === 'en'"),
    ("app/Resources/tips/tips.js", "main === 'uk' || main === 'en'"),
    ("win/app/src-tauri/src/tips.rs", '("uk" | "en")'),
    ("spikes/m0/livetips_m0/engine.py", '"Ukrainian" if'),
    ("spikes/m0/livetips_m0/sales.py", '"en" if lang == "en" else "uk"'),
    ("spikes/m0/livetips_m0/sheet/sameday.py", '"Ukrainian" if'),
    ("spikes/m0/livetips_m0/memory.py", '"Ukrainian" if'),
    ("spikes/m0/livetips_m0/rehearse.py", '"uk": "Ukrainian"'),
    ("spikes/m0/livetips_m0/translate_text.py", '"uk": "Ukrainian"'),
    ("app/Sources/LiveTips/Memory.swift", '"--lang", L10n.lang'),
    ("app/Sources/LiveTips/Rehearsal.swift", '"--lang", L10n.lang'),
    ("app/Sources/LiveTips/ProjectWizard.swift", "language = settings.config.uiLanguage"),
    ("app/Resources/tips/tips.js", "l.langs.length >= 2) {"),
    ("win/app/src-tauri/src/lib.rs", 'if lang == "uk" { "uk" } else { "en" }]).args(&lt)'),
]


@pytest.mark.parametrize("path,pattern", FIXED_PAIRS)
def test_no_content_language_choice_is_a_fixed_pair(path, pattern):
    assert pattern not in (REPO / path).read_text(encoding="utf-8"), "{}: a content language is a fixed pair again".format(path)


def test_the_window_switch_and_the_engine_take_any_code():
    for fn in (live._tips_lang, Engine._tips_code):
        src = inspect.getsource(fn)
        assert '("uk", "en")' not in src and "('uk', 'en')" not in src, fn.__name__


def test_live_translation_names_every_language():
    import importlib.util
    from livetips_m0.call_language import NAMES
    p = Path(__file__).resolve().parents[3] / "recorder" / "src" / "translate.py"
    spec = importlib.util.spec_from_file_location("lt_translate_pb381", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.LANG_NAMES == NAMES and "Czech" in mod.prompt_for("cs", "uk")
