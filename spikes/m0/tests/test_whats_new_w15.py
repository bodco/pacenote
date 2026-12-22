"""W15 (parity E6): What's new on Windows, the Mac's WhatsNew rules over rules/whatsnew-windows.yaml."""
import json

from livetips_m0 import whats_new as W
from livetips_m0.rules import DEFAULT_RULES


def i(id_, v, **kw):
    return {"id": id_, "version": v, "when": [], "setup_step": None, "title_en": id_, "title_uk": id_ + " uk",
            "body_en": "b", "body_uk": "b uk", **kw}


def test_pending_is_newer_than_seen_not_newer_than_current_newest_first():
    xs = [i("a", "0.34.1"), i("b", "0.35.0"), i("c", "0.35.2"), i("d", "0.36.0"), i("mac", "0.35.0", when=["provider:chatgpt"])]
    assert [x["id"] for x in W.pending(xs, "0.34.1", "0.35.2")] == ["c", "b"]
    assert W.pending(xs, None, "0.35.2") == []                 # a first start shows nothing
    assert [x["id"] for x in W.pending(xs, "0.34.1", "0.35.10")] == ["c", "b"]   # 10 > 2, not "1" < "2"
    assert [h["version"] for h in W.history(xs)] == ["0.36.0", "0.35.2", "0.35.0", "0.34.1"]


def test_a_first_start_saves_the_version_and_an_update_shows_its_items(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    f = tmp_path / "w.yaml"
    f.write_text("items:\n  - id: a\n    version: 0.34.1\n    title_en: A\n    title_uk: \"А\"\n    body_en: x\n    body_uk: y\n"
                 "  - id: b\n    version: 0.35.0\n    title_en: B\n    title_uk: Б\n    body_en: x\n    body_uk: y\n", encoding="utf-8")
    assert W.view("0.34.1", path=f)["pending"] == []
    assert W.last_seen() == "0.34.1"
    got = W.view("0.35.0", "uk", path=f)
    assert [x["title"] for x in got["pending"]] == ["Б"] and got["history"][0]["version"] == "0.35.0"
    assert W.main(["seen", "--current", "0.35.0"]) == 0
    assert json.loads(capsys.readouterr().out)["last_seen"] == "0.35.0"
    assert W.main(["seen", "--current", "0.34.9"]) == 0          # never goes back
    assert W.last_seen() == "0.35.0"
    assert W.main(["view", "--current", "latest"]) == 1


def test_the_windows_file_has_both_languages_versions_in_order_and_no_mac_words():
    xs = W.items(DEFAULT_RULES / W.FILE)
    assert xs, "rules/whatsnew-windows.yaml lists items"
    assert len({x["id"] for x in xs}) == len(xs)
    vs = [W.vt(x["version"]) for x in xs]
    assert vs == sorted(vs), "versions never go down"
    for x in xs:
        assert all(x[k].strip() for k in ("title_en", "title_uk", "body_en", "body_uk")), x["id"]
        assert set(x["when"]) <= W.FACTS and not x["setup_step"], x["id"]
        text = " ".join(x[k] for k in ("title_en", "title_uk", "body_en", "body_uk"))
        assert "\u2014" not in text and "\u2318" not in text and "Mac" not in text.replace("Machine", ""), x["id"]
    assert b"\r" not in (DEFAULT_RULES / W.FILE).read_bytes()
