"""PB-6 T10b (design B3): the shot harness draws every "Delete call..." scene the design review asks for.

The design step judges PNGs named delete-call-<scene>-<light|dark>[-uk].png. This pins the scene list in
SheetShotsDelete.swift (the four T10a scenes plus a long title, a refusal message and a fully successful result) and
keeps Ukrainian dark shots for this set, so one render (LT_SHEETSHOTS_ONLY=delete-call) yields every file the review needs.
The window has a fixed width of 540 (CallDeleteView), so there is no narrow scene: a width the window cannot take is no evidence.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "app/Sources/LiveTips"
SCENES = {"defaults", "unreachable", "extras", "result", "long-title", "refused", "result-done"}


def _code_scenes() -> set:
    text = (SRC / "SheetShotsDelete.swift").read_text(encoding="utf-8")
    return set(re.findall(r'\bscene\("([a-z-]+)"', text))


def test_scene_list():
    assert _code_scenes() == SCENES


def test_delete_scenes_are_prefixed():
    text = (SRC / "SheetShotsDelete.swift").read_text(encoding="utf-8")
    assert 'Scene(name: "delete-call-" + name' in text


def test_ukrainian_dark_kept_for_delete_scenes():
    shots = (SRC / "SheetShots.swift").read_text(encoding="utf-8")
    assert '("en", ["light", "dark"]), ("uk", ["light", "dark"])' in shots
    assert 'static let ukDark = ["settings-memory", "delete-call"]' in shots
    assert 'if lang == "uk" && t == "dark" && !Self.ukDark.contains(where: { sc.name.hasPrefix($0) }) { continue }' in shots
