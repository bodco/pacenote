"""PB-32 S1 (FB2, D56): the output language resolver, the recorder adapter and the per-call sidecar.
The shared fixture table (Fixtures/output_language_cases.json) is also run by CoreChecks on the Swift resolver."""
import json
import re
from pathlib import Path

import pytest

from livetips_m0 import call_language as CL
from livetips_m0.callnotes import call_lang

APP = Path(__file__).absolute().parents[3]
CASES = json.loads((APP / "Fixtures/output_language_cases.json").read_text("utf-8"))


@pytest.mark.parametrize("c", CASES["resolve"], ids=lambda c: c["name"])
def test_resolve_cases(c):
    i = c["input"]
    assert CL.resolve(i.get("explicit"), i.get("dominant"), i.get("start_langs"), i.get("client_language", ""),
                      i.get("settings", "")) == c["expect"]


@pytest.mark.parametrize("c", CASES["hint"], ids=lambda c: c["text"] or "empty")
def test_hint_cases(c):
    assert CL.hint_from_client_language(c["text"]) == c["expect"]


@pytest.mark.parametrize("c", CASES["adapter"], ids=lambda c: c["name"])
def test_adapter_cases(c):
    sp = CL.spoken(c["transcript"], c["meta"])
    assert sp.dominant == c["dominant"]
    assert sp.languages() == c["languages"]


@pytest.mark.parametrize("c", CASES["toggle"], ids=lambda c: c["name"])
def test_toggle_cases(c):
    assert CL.toggle_languages(CL.spoken(c["transcript"], c["meta"]), c["start_langs"], c["after_call"]) == c["expect"]


@pytest.mark.parametrize("c", CASES["stale"], ids=lambda c: str(c["artifacts"]))
def test_stale_cases(c):
    assert CL.stale_artifacts(c["artifacts"], c["output"]) == c["expect"]


def test_without_the_recorder_field_it_is_todays_tag_majority():
    """Criterion 3: no dominant_language yet (PB-30 not merged, old call) gives the same value as callnotes.call_lang."""
    for c in CASES["adapter"]:
        if c["meta"] is None and re.search(r"\(\w\w\):", c["transcript"]):
            assert CL.spoken(c["transcript"]).dominant == call_lang(c["transcript"])


def test_regression_wrong_tags_with_a_dominant_field():
    """The reported bug: a Ukrainian call whose lines are mostly tagged en. With the recorder's dominant field the
    output language is Ukrainian; without it the old tag majority (en) stays, as today."""
    text = next(c["transcript"] for c in CASES["adapter"] if c["name"].startswith("wrong tags"))
    assert CL.resolve(dominant=CL.spoken(text).dominant) == "en"
    assert CL.resolve(dominant=CL.spoken(text, {"dominant_language": "uk"}).dominant) == "uk"


def test_the_interface_language_is_not_an_input():
    import inspect
    names = set(inspect.signature(CL.resolve).parameters) | set(inspect.signature(CL.output_language).parameters)
    assert not {n for n in names if "interface" in n or "ui" == n or "l10n" in n}


def test_language_names():
    assert CL.language_name("uk") == "Ukrainian" and CL.language_name("UK-ua") == "Ukrainian"
    assert CL.language_name("sv") == "Swedish"     # PB-381: every language of the pickers has a name
    assert CL.language_name("xx") == "xx"          # no name: written as the code, no crash
    assert CL.language_name(None) == "English"


def test_python_tables_match_the_rules_file():
    import yaml
    d = yaml.safe_load((APP / "rules/output_language.yaml").read_text("utf-8"))
    assert d["spoken_min_share"] == CL.SPOKEN_MIN_SHARE and d["max_languages"] == CL.MAX_LANGUAGES
    assert d["default"] == CL.DEFAULT and d["names"] == CL.NAMES
    assert tuple(d["client_language_hints"].items()) == CL.CLIENT_HINTS
    assert tuple(d["sidecar"]["fields"]["artifacts"]) == CL.ARTIFACTS
    assert d["sidecar"]["file"].startswith("<stem>" + CL.SIDECAR_SUFFIX)


def test_swift_resolver_carries_the_same_tables():
    s = (APP / "app/Sources/LiveTipsCore/CallLanguage.swift").read_text("utf-8")
    for key, code in CL.CLIENT_HINTS:
        assert f'("{key}", "{code}")' in s
    for code, name in CL.NAMES.items():
        assert f'("{code}", "{name}")' in s        # PB-381: CallLanguage.all, the pickers' list
    assert f"spokenMinShare = {CL.SPOKEN_MIN_SHARE}" in s and f"maxLanguages = {CL.MAX_LANGUAGES}" in s
    assert 'suffix = ".outlang.json"' in s


# ---- the per-call sidecar

def _call(tmp_path):
    d = tmp_path / "live" / "2026-11-21-sync"
    d.mkdir(parents=True)
    t = d / "2026-11-21-1000-sync.app.md"
    t.write_text("x", "utf-8")
    return t


def test_sidecar_absent_is_nothing_chosen(tmp_path):
    t = _call(tmp_path)
    assert CL.read_sidecar(t) == {"output_language": None, "set_by": None, "artifacts": {}}
    assert CL.output_language(t, "", None, start_langs=["uk"]) == "uk"


def test_sidecar_roundtrip_lives_in_work_and_keeps_fields(tmp_path):
    t = _call(tmp_path)
    CL.write_sidecar(t, artifact="notes", written_in="uk")
    CL.write_sidecar(t, output_language="EN")
    CL.write_sidecar(t, artifact="followup", written_in="uk")
    p = CL.sidecar_path(t)
    assert p.parent.name == ".work" and p.name == "2026-11-21-1000-sync.app.outlang.json"
    assert CL.read_sidecar(t) == {"output_language": "en", "set_by": "user", "artifacts": {"notes": "uk", "followup": "uk"}}
    assert CL.stale_artifacts(CL.read_sidecar(t)["artifacts"], "en") == ["notes", "followup"]
    assert CL.output_language(t, "", {"dominant_language": "uk"}) == "en"      # the explicit choice wins


def test_sidecar_ignores_bad_input_and_survives_a_half_written_file(tmp_path):
    t = _call(tmp_path)
    CL.write_sidecar(t, output_language="auto", artifact="nope", written_in="uk")
    assert CL.read_sidecar(t)["output_language"] is None and CL.read_sidecar(t)["artifacts"] == {}
    for bad in ("", "{", "[]", '{"output_language": 5, "artifacts": "x"}'):
        CL.sidecar_path(t).write_text(bad, "utf-8")
        assert CL.read_sidecar(t) == {"output_language": None, "set_by": None, "artifacts": {}}


def test_no_long_dash_in_the_new_files():
    for f in ("rules/output_language.yaml", "spikes/m0/livetips_m0/call_language.py",
              "app/Sources/LiveTipsCore/CallLanguage.swift", "Fixtures/output_language_cases.json"):
        assert "\u2014" not in (APP / f).read_text("utf-8"), f


def test_intentional_client_followup_is_fresh_until_replaced(tmp_path):
    t = _call(tmp_path)
    CL.write_sidecar(t, output_language="en", artifact="notes", written_in="uk")
    CL.write_sidecar(t, artifact="followup", written_in="uk", followup_uses_client_language=True)
    CL.write_sidecar(t, output_language="fr")
    sidecar = CL.read_sidecar(t)
    assert sidecar["artifacts"]["followup"] == "uk"
    assert CL.stale_artifacts(
        sidecar["artifacts"], sidecar["output_language"], sidecar["followup_uses_client_language"]
    ) == ["notes"]

    CL.write_sidecar(t, artifact="followup", written_in="uk")
    sidecar = CL.read_sidecar(t)
    assert "followup_uses_client_language" not in sidecar
    assert CL.stale_artifacts(sidecar["artifacts"], sidecar["output_language"]) == ["notes", "followup"]


def test_no_dominant_field_uses_the_largest_share():
    assert CL.spoken("", {"languages": {"en": 0.3, "uk": 0.7}}).dominant == "uk"


def test_named_and_plain_transcript_share_one_sidecar(tmp_path):
    plain = _call(tmp_path)
    named = plain.with_name(plain.name[:-3] + ".named.md")
    assert CL.sidecar_path(named) == CL.sidecar_path(plain)
    CL.write_sidecar(plain, output_language="en")
    assert CL.read_sidecar(named)["output_language"] == "en"


def _recorder_meta(tmp_path, body):
    """The recorder's real place: <project>/video/<stem>.recording.json, ".app" and ".md" stripped (RecordingFiles.metaPath)."""
    f = tmp_path / "video" / "2026-11-21-1000-sync.recording.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(body), "utf-8")


def test_adapter_loads_the_call_meta_from_the_recorders_file(tmp_path):
    t = _call(tmp_path)
    _recorder_meta(tmp_path, {"dominant_language": "uk"})
    assert CL.meta_path(t) == tmp_path / "video" / "2026-11-21-1000-sync.recording.json"
    text = "[00:00:01] Mike (en): hi"
    assert CL.output_language(t, text) == "uk"
    assert CL.output_language(t.with_name(t.name[:-3] + ".named.md"), text) == "uk"       # one call, one file
    assert CL.output_language(t, text, {}) == "en"       # an explicit meta is not replaced


def test_adapter_ignores_a_file_next_to_the_transcript(tmp_path):
    """The old lookup wrote <stem>.recording.json beside the transcript; the recorder never does."""
    t = _call(tmp_path)
    (t.parent / ".work").mkdir()
    (t.parent / ".work" / "2026-11-21-1000-sync.app.recording.json").write_text(json.dumps({"dominant_language": "uk"}), "utf-8")
    assert CL.load_meta(t) is None


def test_equal_shares_without_a_dominant_field_pick_the_same_language_as_swift(tmp_path):
    """Ties: the first code alphabetically, whatever order the metadata lists them in (the shared fixture holds the case too)."""
    sp = CL.spoken("", {"languages": {"uk": 0.5, "en": 0.5}})
    assert sp.dominant == "en" and sp.languages() == ["en", "uk"]
    assert CL.spoken("", {"languages": ["uk", "en"]}).dominant == "uk"      # a list keeps its own order
