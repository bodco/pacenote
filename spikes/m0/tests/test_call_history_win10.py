"""Windows slice 3 (W10): the call page data and the word search over a project's calls (livetips_m0.call_history)."""
import json

from livetips_m0 import call_history as CH


def _call(root, folder, stem, title, lines, tips=(), quality=None, notes=None):
    d = root / "live" / folder
    (d / ".work").mkdir(parents=True, exist_ok=True)
    md = d / (stem + ".md")
    md.write_text("# Live transcript: {}\n- Start: 2026-12-16 21:21\n\n".format(title) + "\n".join(lines) + "\n",
                  encoding="utf-8")
    if tips:
        (d / ".work" / (stem + ".tips.jsonl")).write_text("\n".join(json.dumps(t) for t in tips) + "\n", encoding="utf-8")
    if quality is not None:
        (d / ".work" / (stem + ".quality.json")).write_text(json.dumps(quality), encoding="utf-8")
    if notes is not None:
        (d / (stem + ".notes.md")).write_text(notes, encoding="utf-8")
    return md


def test_page_has_lines_shown_tips_and_numbers(tmp_path):
    md = _call(tmp_path, "2026-12-16-weekly", "2026-12-16-2121-weekly.app", "Weekly sync with Mike",
               ["[21:21:05] Me (en): Hi Mike", "[21:21:09] Mike (en): The budget moved to March"],
               tips=[{"kind": "tip", "uid": "a1", "t": "21:21:10", "gist": "Ask for the new date", "phrase": "When in March?"},
                     {"kind": "tip", "uid": "a1", "t": "21:21:11", "gist": "Ask for the new date"},        # the same card again
                     {"kind": "tip", "uid": "a2", "partial": True, "gist": "half"},                       # never shown
                     {"kind": "retract", "uid": "a1"},
                     {"kind": "situation", "uid": "s1", "gist": "not a card"}],
               quality={"call": {"minutes": 34, "lines": 2}, "local": {"tips_shown": 1, "help_now": 0}})
    p = CH.page(md)
    assert p["ok"] and p["title"] == "Weekly sync with Mike" and not p["cut"]
    assert [(l["t"], l["who"], l["text"]) for l in p["lines"]] == [("21:21:05", "Me", "Hi Mike"),
                                                                  ("21:21:09", "Mike", "The budget moved to March")]
    assert p["tips"] == [{"t": "21:21:10", "kind": "tip", "gist": "Ask for the new date", "detail": "",
                          "phrase": "When in March?"}]
    assert p["quality"]["call"]["minutes"] == 34
    assert len(p["tips"]) == p["quality"]["local"]["tips_shown"]


def test_page_of_a_bare_call_and_a_missing_one(tmp_path):
    md = _call(tmp_path, "2026-12-14-standup", "2026-12-14-1000-standup.app", "Standup", ["[10:00:01] Me (en): ok"])
    p = CH.page(md)
    assert p["ok"] and p["tips"] == [] and p["quality"] is None
    assert CH.page(tmp_path / "nope.md") == {"ok": False, "error": "transcript_missing"}


def test_search_finds_words_in_transcripts_and_notes_best_first(tmp_path):
    _call(tmp_path, "2026-12-15-sync", "2026-12-15-0900-sync.app", "Sync with Emily",
          ["[09:00:01] Emily (en): The invoice is late", "[09:00:05] Me (en): I will check the invoice today"])
    _call(tmp_path, "2026-12-16-weekly", "2026-12-16-2121-weekly.app", "Weekly sync with Mike",
          ["[21:21:05] Mike (en): Nothing new"], notes="# Notes\n- Mike sends the invoice plan by Friday\n")
    hits = CH.search(tmp_path, "invoice")["hits"]
    assert {h["id"] for h in hits} == {"2026-12-15-0900-sync.app.md", "2026-12-16-2121-weekly.app.md"}
    assert hits[0]["id"] == "2026-12-15-0900-sync.app.md" and hits[0]["t"] == "09:00:01"   # two matches beat one
    note_hit = next(h for h in hits if h["id"].startswith("2026-12-16"))
    assert note_hit["t"] == "" and "invoice plan" in note_hit["text"] and note_hit["title"] == "Weekly sync with Mike"
    assert CH.search(tmp_path, "zebra")["hits"] == []
    assert CH.search(tmp_path, "a")["hits"] == []                    # words of 3 letters or more only


def test_cli_prints_one_json_line(tmp_path, capsys):
    md = _call(tmp_path, "2026-12-16-weekly", "2026-12-16-2121-weekly.app", "Weekly", ["[21:21:05] Mike (en): budget"])
    assert CH.main(["page", "--md", str(md)]) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "Weekly"
    assert CH.main(["search", "--root", str(tmp_path), "--q", "budget", "--k", "500"]) == 0
    assert json.loads(capsys.readouterr().out)["hits"][0]["id"] == md.name
