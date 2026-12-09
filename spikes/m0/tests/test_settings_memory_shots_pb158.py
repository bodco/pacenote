"""PB-158: the shot harness draws exactly the Settings > Project memory scenes the design review asks for.

The design step judges PNGs named settings-memory-<scene>-<light|dark>[-uk].png. This pins the scene list in
SheetShotsMemory.swift to the table in docs/design/PB-158-design-review.md, and keeps Ukrainian dark shots for this set,
so a one-off render (LT_SHEETSHOTS_ONLY=settings-memory) yields every file the review needs.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "app/Sources/LiveTips"
SCENES = {"on", "collapsed", "off", "empty", "long-name", "delete-confirm", "engine-missing", "large-store", "narrow"}


def _code_scenes() -> set:
    text = (SRC / "SheetShotsMemory.swift").read_text(encoding="utf-8")
    return set(re.findall(r'\bmem\("([a-z-]+)"', text))


def test_scene_list_matches_design_review():
    assert _code_scenes() == SCENES
    doc = (ROOT / "docs/design/PB-158-design-review.md").read_text(encoding="utf-8")
    for name in SCENES:
        assert f"`settings-memory-{name}`" in doc, name


def test_memory_scenes_are_registered_and_prefixed():
    shots = (SRC / "SheetShots.swift").read_text(encoding="utf-8")
    assert "s += memoryScenes()" in shots
    mem = (SRC / "SheetShotsMemory.swift").read_text(encoding="utf-8")
    assert 'Scene(name: "settings-memory-" + name' in mem


def test_ukrainian_dark_kept_for_memory_scenes():
    shots = (SRC / "SheetShots.swift").read_text(encoding="utf-8")
    assert '("en", ["light", "dark"]), ("uk", ["light", "dark"])' in shots
    assert 'static let ukDark = ["settings-memory", "delete-call"]' in shots
    assert 'if lang == "uk" && t == "dark" && !Self.ukDark.contains(where: { sc.name.hasPrefix($0) }) { continue }' in shots
