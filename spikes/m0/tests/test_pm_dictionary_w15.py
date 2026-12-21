"""W15 (parity A8b, PB-255): the PM dictionary and the heard-as suggestions for the Windows Settings."""
import json

from livetips_m0 import pm_dictionary as pd


def write(p, o):
    p.write_text(json.dumps(o), encoding="utf-8")


def test_the_dictionary_is_saved_into_config_and_keeps_its_other_keys(tmp_path):
    write(tmp_path / "config.json", {"me_lang": "uk", "dictionary": []})
    rows = pd.save(tmp_path, [{"word": " Lumenfield ", "heard": "Lumen field, lumen field, Lumenfield"},
                              {"word": "lumenfield", "heard": ["Loomen"]}, {"word": ""}, "Plaid"])
    assert rows == [{"word": "Lumenfield", "heard": ["Lumen field", "Loomen"]}, {"word": "Plaid", "heard": []}]
    cfg = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert cfg["me_lang"] == "uk" and cfg["dictionary"] == rows


def test_add_moves_a_suggestion_into_the_dictionary_and_dismiss_remembers_it(tmp_path):
    write(tmp_path / "config.json", {"dictionary": [{"word": "Moov", "heard": ["move"]}]})
    write(tmp_path / "heard-suggestions.json", {"schema": pd.SCHEMA, "dismissed": [], "suggestions": [
        {"project": "Acme", "word": "Moov", "heard": ["Move", "moove"], "count": 3},
        {"project": "Acme", "word": "Plaid", "heard": ["plate"], "count": 2},
        {"project": "Other", "word": "Plaid", "heard": ["plate"], "count": 1}]})
    v = pd.view(tmp_path)
    assert [(s["project"], s["word"], s["heard"]) for s in v["suggestions"]] == [
        ("Acme", "Moov", "moove"), ("Acme", "Plaid", "plate"), ("Other", "Plaid", "plate")], "move is in the dictionary"
    pd.accept(tmp_path, {"project": "Acme", "word": "Moov", "heard": "moove"})
    assert pd.dictionary(tmp_path) == [{"word": "Moov", "heard": ["move", "moove"]}]
    pd.remove(tmp_path, {"project": "Acme", "word": "Plaid", "heard": "plate"}, dismiss=True)
    f = json.loads((tmp_path / "heard-suggestions.json").read_text(encoding="utf-8"))
    assert f["dismissed"] == [{"word": "Plaid", "heard": "plate"}]
    assert [(s["project"], s["word"]) for s in pd.suggestions(tmp_path)] == [("Other", "Plaid")]


def test_a_missing_or_foreign_file_has_no_suggestions(tmp_path):
    assert pd.view(tmp_path) == {"ok": True, "dictionary": [], "suggestions": []}
    write(tmp_path / "heard-suggestions.json", {"schema": "other/1", "suggestions": [{"word": "x", "heard": ["y"]}]})
    assert pd.suggestions(tmp_path) == [] and pd.remove(tmp_path, {"word": "x", "heard": "y"}, True) is False
