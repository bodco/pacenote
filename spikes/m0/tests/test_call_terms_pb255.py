"""PB-255 (Transcript > the call's terms reach speech recognition): the Meeting Sheet produces a glossary (product,
client, vendor and tool names) that goes to Whisper's prompt even when the brief has no "Names and aliases" section,
and past transcripts of the project give suggested "heard as" variants. Owner answer 15.12: a suggestion only puts the
correct word into the recognizer prompt and never changes transcript text; it enters the PM dictionary after the PM's
yes in Settings. Invented data only (Moov, Plaid, DRB, Acme; US names)."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).absolute()
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[3] / "recorder" / "src"))

from test_fromfile_086 import T  # noqa: E402,F401  (module fixture: the recorder)

import prep_golden as G  # noqa: E402
from livetips_m0.sheet import build as B, glossary as SG, schema as S  # noqa: E402


def sheet_with(facts, theirs=None, **kw):
    s = {"schema": "pacenote.sheet/1", "title": "Moov weekly sync", "language": "en",
         "participants": {"ours": [{"name": "Mike Carter", "company": "Northpoint"}],
                          "theirs": theirs if theirs is not None else [{"name": "Emily Parker", "company": "Acme"}]},
         "blocks": [{"id": "b-overview", "type": "overview", "facts": [{"id": "f%d" % i, "text": t, "status": "found"}
                                                                       for i, t in enumerate(facts)]}]}
    s.update(kw)
    return s


FACTS = ["The Plaid connection fails for the DRB export.",
         "Emily wants the HubSpot import before Friday.",
         "The team moves the Moov payouts to the new account in December."]


# --- 1. the Meeting Sheet produces a glossary ------------------------------------------------------------------------

def test_sheet_glossary_has_companies_products_and_tools_not_people_or_common_words():
    g = SG.terms(sheet_with(FACTS))
    low = [t.casefold() for t in g]
    for t in ("Acme", "Northpoint", "Moov", "Plaid", "DRB", "HubSpot"):
        assert t.casefold() in low, (t, g)
    for t in ("Emily", "Parker", "Mike", "Carter", "The", "Friday", "December", "Team"):
        assert t.casefold() not in low, (t, g)
    assert g.index("Acme") < g.index("Plaid")            # the client and vendor names first
    assert len(g) == len(set(low))


def test_sheet_glossary_skips_gone_and_skipped_facts_and_keeps_its_limit():
    s = sheet_with(["Old note on Zendesk."])
    s["blocks"][0]["facts"][0]["diff"] = "gone"
    assert "Zendesk" not in SG.terms(s)
    many = sheet_with(["We use Tool%02dx now." % i for i in range(60)])
    assert len(SG.terms(many)) == SG.LIMIT


def test_cyrillic_sheet_gives_the_latin_names():
    s = sheet_with(["Інтеграція з Plaid падає на експорті DRB.", "Клієнт Moov чекає на оновлення."], language="uk")
    g = SG.terms(s)
    assert {"Plaid", "DRB", "Moov"} <= set(g)


def test_schema_accepts_a_glossary_list_only():
    assert not [e for e in S.validate({"glossary": ["Moov"]}) if "glossary" in e]
    assert [e for e in S.validate({"glossary": "Moov"}) if "glossary" in e]


def test_build_writes_the_glossary_into_the_sheet(tmp_path):
    root = G.make_project(tmp_path / "proj")
    req = G.request(root, "codex")
    fact = {"label": "Payments", "text": "The Plaid link breaks the DRB export for Moov.", "source_ids": ["s1"],
            "status": "found"}
    res = B.build(req, emit=lambda **k: None,
                  responder=lambda s, u: json.dumps({"goal": "", "blocks": {"overview": [fact]}}))
    assert res.get("done"), res
    sheet = json.loads(Path(res["sheet"]).read_text(encoding="utf-8"))
    assert {"Acme", "Plaid", "DRB", "Moov"} <= set(sheet["glossary"])
    assert "Emily" not in sheet["glossary"]


# --- 1. the recognizer uses the sheet glossary without a brief -------------------------------------------------------

def test_recorder_reads_the_sheet_glossary_and_falls_back_for_older_sheets(T):
    assert T.sheet_glossary(sheet_with([], glossary=["Moov", "Plaid", 3, ""])) == ["Moov", "Plaid"]
    old = sheet_with(["Plaid is down.", "Plaid again.", "DRB export.", "The DRB file."])     # no "glossary" key
    assert {"Plaid", "DRB"} <= set(T.sheet_glossary(old))
    assert T.sheet_glossary(None) == [] and T.sheet_glossary({"blocks": "x"}) == []


def test_prompt_takes_sheet_terms_before_or_after_the_brief(T):
    g = T.CallGlossary("Mike and Emily.", ["Lumenfield"])
    assert g.prompt() == "Mike and Emily. Lumenfield."
    assert g.add(["Moov", "lumenfield", "Plaid"]) == ["Moov", "Plaid"]          # the sheet (no brief needed)
    assert g.prompt() == "Mike and Emily. Lumenfield, Moov, Plaid."
    assert g.add(["HubSpot", "Moov"]) == ["HubSpot"]                             # the brief later: still added
    assert g.prompt().endswith("Moov, Plaid, HubSpot.")
    assert g.add(["Moov"]) == []


def test_prompt_follows_a_language_switch_and_a_muted_prompt(T):
    g = T.CallGlossary("Майк і Емілі.", [])
    g.add(["Moov"])
    assert g.switch(None) is None                    # English without its own prompt: no prompt, as before
    g.add(["Plaid"])
    assert g.prompt() is None
    assert g.switch("Mike and Emily.") == "Mike and Emily. Moov, Plaid."


def test_a_full_sheet_glossary_leaves_room_for_the_briefs_names(T):
    sheet = sheet_with([], glossary=["Vendorname%02d" % i for i in range(24)])
    brief = "# Brief\n\n## 5. Names and aliases\n- Kestrel: the client's product\n- Orbitex (the vendor)\n\n## 6. Next\n"
    g = T.CallGlossary("Mike and Emily.", [])
    g.add(T.sheet_glossary(sheet))
    g.add(T.glossary_terms(brief))
    assert len(T.sheet_glossary(sheet)) == T.SHEET_PROMPT_TERMS
    assert "Kestrel" in g.prompt() and "Orbitex" in g.prompt()


def test_recording_after_the_call_gets_the_sheet_terms_and_keeps_the_text(T, tmp_path, monkeypatch):
    from types import SimpleNamespace
    import numpy as np
    from test_fromfile_086 import load, write_wav
    F = load("lt_fromfile_pb255", "fromfile.py")
    monkeypatch.setitem(sys.modules, "webrtcvad", None)     # the energy VAD: webrtcvad hears no speech in a tone
    root = tmp_path / "root"
    root.mkdir()
    (root / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(T, "ROOT", root)
    out = tmp_path / "proj" / "live" / "2026-12-08-moov-sync" / "2026-12-08-1000-moov-sync.md"
    out.parent.mkdir(parents=True)
    sp = T.call_layout.sidecar_of(out, ".sheet.json")
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(sheet_with([], glossary=["Moov", "Plaid"])), encoding="utf-8")
    HV.save(root / HV.FILE, "proj", [{"word": "DRB", "heard": ["ERD"], "count": 2}])
    assert T.recording_terms(out) == ["Moov", "Plaid", "DRB"]        # the sheet first, waiting suggestions last
    prompts = []

    def fake(self, audio, language, prompt):
        prompts.append(prompt)
        return "The ERD export is late.", language or "en"
    monkeypatch.setattr(T.FakeWhisper, "transcribe", fake)
    sr = 16000
    tone = 0.3 * np.sin(2 * np.pi * 220 * np.arange(2 * sr) / sr).astype(np.float32)
    wav = tmp_path / "rec.wav"
    write_wav(wav, np.concatenate([tone, np.zeros(sr, dtype=np.float32), tone]))
    args = SimpleNamespace(from_file=str(wav), out=str(out), langs="en", model=None, slug="moov", people="Emily Clark",
                           title="Moov sync", prompt=None, ui_lang="en", fake_whisper=True, no_speakers=True,
                           speakers=0, source="file", source_ref="", when="2026-12-08 10:00:00", workspace="")
    assert F.run(args, T) == 0
    assert prompts and all(all(w in (p or "") for w in ("Moov", "Plaid", "DRB")) for p in prompts)
    assert "The ERD export is late." in out.read_text(encoding="utf-8")       # a waiting suggestion changes no text


# --- 2. suggested "heard as" variants from past transcripts ----------------------------------------------------------

import heard_variants as HV  # noqa: E402  (recorder/src)

PAST = [
    "[10:00:10] Emily (en): We need the Move payouts working.",
    "[10:00:12] Mike (en): Mu payouts failed again, and the plate link too.",
    "[10:00:14] Emily (en): The ERD export from Move is late; the plate token expired.",
    "[10:00:16] Mike (en): The ERD file is fine. Moving on.",
    "[10:00:18] Emily (en): Mu again.",
]


def test_variants_are_found_for_the_owner_examples():
    out = HV.suggest(["Moov", "Plaid", "DRB"], PAST)
    by = {s["word"]: s["heard"] for s in out}
    assert "Move" in by["Moov"] and "Mu" in by["Moov"]
    assert "plate" in [h.casefold() for h in by["Plaid"]]
    assert "ERD" in by["DRB"]
    assert "Moving" not in by["Moov"]                   # another word, not the name misheard
    assert "Emily" not in json.dumps(out) and "Mike" not in json.dumps(out)      # speaker labels are not text


def test_variants_need_two_sightings_skip_known_ones_and_correct_words():
    once = ["[10:00:10] Mike (en): Move it."]
    assert HV.suggest(["Moov"], once) == []
    known = {"moov": {"move"}}
    by = {s["word"]: s["heard"] for s in HV.suggest(["Moov"], PAST, known=known)}
    assert "Move" not in by.get("Moov", [])
    assert HV.suggest(["Moov"], ["[10:00:10] Mike (en): Moov and Moov again, Moov."]) == []
    many = ["[10:00:%02d] Mike (en): Mu Ma Mo Me Moo Mow Moe Mau" % i for i in range(5)]
    assert all(len(s["heard"]) <= HV.PER_WORD for s in HV.suggest(["Moov"], many))


def test_past_transcripts_are_the_projects_own_call_files(tmp_path):
    root = tmp_path / "proj"
    G.call(root, "2026-12-01", "1000", "moov-sync", ["Emily (en): Move payouts."], "# Notes\n\n- Moov payouts.\n")
    G.call(root, "2026-12-08", "1000", "moov-sync", ["Mike (en): Mu again."])
    now = root / "live" / "2026-12-15-moov-sync" / "2026-12-15-1000-moov-sync.md"
    now.parent.mkdir(parents=True)
    now.write_text("[10:00:10] Mike (en): this call\n", encoding="utf-8")
    files = HV.past_transcripts(root, exclude=now)
    names = sorted(p.name for p in files)
    assert names == ["2026-12-01-1000-moov-sync.md", "2026-12-08-1000-moov-sync.md"]   # no notes, not this call


def test_suggestions_file_keeps_dismissed_and_accepted_out(tmp_path):
    path = tmp_path / "heard-suggestions.json"
    HV.save(path, "northpoint", [{"word": "Moov", "heard": ["Move", "Mu"], "count": 4}])
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == HV.SCHEMA and data["suggestions"][0]["project"] == "northpoint"
    data["dismissed"] = [{"word": "Moov", "heard": "Mu"}]
    path.write_text(json.dumps(data), encoding="utf-8")
    HV.save(path, "northpoint", [{"word": "Moov", "heard": ["Move", "Mu"], "count": 5},
                                 {"word": "Plaid", "heard": ["plate"], "count": 2}])
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = {s["word"]: s["heard"] for s in data["suggestions"]}
    assert rows == {"Moov": ["Move"], "Plaid": ["plate"]}
    assert data["dismissed"] == [{"word": "Moov", "heard": "Mu"}]
    assert HV.pending_words(path, "northpoint") == ["Moov", "Plaid"]
    assert HV.pending_words(path, "other") == []
    assert HV.pending_words(tmp_path / "missing.json", "northpoint") == []


def test_a_pending_suggestion_never_changes_the_transcript_text(T, tmp_path):
    path = tmp_path / "heard-suggestions.json"
    HV.save(path, "northpoint", [{"word": "Moov", "heard": ["Move"], "count": 3}])
    entries = T.dictionary_entries([{"word": "Plaid"}])
    rules = T.dictionary_rules(entries)
    assert T.apply_dictionary("Move the payouts.", rules) == "Move the payouts."
    g = T.CallGlossary("Hi.", T.glossary_with_dictionary(T.dictionary_words(entries), HV.pending_words(path, "northpoint")))
    assert g.prompt() == "Hi. Plaid, Moov."            # the correct word only, never "Move"
    assert "Move" not in g.prompt()


# --- review round 1: many waiting suggestions never push the sheet or the brief out of the prompt ---------------------

MANY = [{"word": "Vendorname%02d" % i, "heard": ["Vendername%02d" % i], "count": 30 - i} for i in range(25)]
BRIEF = "# Brief\n\n## 5. Names and aliases\n- Kestrel: the client's product\n- Orbitex (the vendor)\n\n## 6. Next\n"


def test_many_waiting_suggestions_leave_the_sheet_and_brief_terms_in_the_live_prompt(T, tmp_path):
    path = tmp_path / "heard-suggestions.json"
    HV.save(path, "northpoint", MANY)
    g = T.call_glossary("Mike and Emily.", [], [], HV.pending_words(path, "northpoint"))
    g.add(T.sheet_glossary(sheet_with([], glossary=["Moov", "Plaid", "DRB"])))
    g.add(T.glossary_terms(BRIEF))
    p = g.prompt()
    assert all(w in p for w in ("Moov", "Plaid", "DRB", "Kestrel", "Orbitex")), p
    assert p.index("Orbitex") < p.index("Vendorname00")             # suggestions come after the sheet and the brief
    assert sum(1 for t in g.fitted() if t.startswith("Vendorname")) <= T.PENDING_PROMPT_TERMS
    assert len(p) - len("Mike and Emily. ") <= T.GLOSSARY_CHARS + 1


def test_start_of_call_wiring_keeps_waiting_suggestions_out_of_the_main_terms(T):
    g = T.call_glossary("Hi.", [{"word": "Testlum", "heard": ["Tesla"]}], ["Lumenfield"], ["Moov", "Testlum"])
    assert T.GLOSSARY == ["Testlum", "Lumenfield"]                    # the dictionary and config terms only
    assert g.prompt() == "Hi. Testlum, Lumenfield, Moov."             # a waiting word already present stays once
    g.add(["Plaid", "Moov"])
    assert g.prompt() == "Hi. Testlum, Lumenfield, Plaid, Moov."      # a sheet term takes its own place, never twice


def test_a_recording_with_many_suggestions_keeps_the_sheet_terms(T, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(T, "ROOT", root)
    out = tmp_path / "proj" / "live" / "2026-12-08-moov-sync" / "2026-12-08-1000-moov-sync.md"
    out.parent.mkdir(parents=True)
    sp = T.call_layout.sidecar_of(out, ".sheet.json")
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(sheet_with([], glossary=["Moov", "Plaid", "DRB"])), encoding="utf-8")
    HV.save(root / HV.FILE, "proj", MANY)
    terms = T.recording_terms(out)
    assert terms[:3] == ["Moov", "Plaid", "DRB"]
    assert len(terms) == 3 + T.PENDING_PROMPT_TERMS
    p = T.with_glossary("Mike and Emily.", terms)
    assert all(w in p for w in ("Moov", "Plaid", "DRB"))


def test_fitted_terms_are_what_the_prompt_really_holds(T):
    terms = ["Vendorname%02d" % i for i in range(30)]
    fit = T.fitted_terms(terms)
    assert 0 < len(fit) < len(terms)
    assert T.with_glossary("Hi.", terms) == "Hi. " + ", ".join(fit) + "."


def test_function_words_are_never_suggested():
    lines = ["[10:00:%02d] Mike (en): Not now. Not yet. So be it. So what." % i for i in range(3)]
    assert HV.suggest(["Notion", "Soap"], lines) == []
