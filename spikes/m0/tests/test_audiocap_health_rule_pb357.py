"""PB-357: the system audio health rule lives as one small block in three files (the tested LiveTipsCore copy and the two
standalone audiocap.swift copies). They must stay identical, and the old warning text must be gone."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FILES = [
    ROOT / "app/Sources/LiveTipsCore/SystemAudioHealth.swift",
    ROOT / "recorder/src/audiocap.swift",
    ROOT / "app/Helpers/audiocap.swift",
]


def block(path):
    text = path.read_text(encoding="utf-8")
    a = text.index("// PB-357 rule begin")
    b = text.index("// PB-357 rule end") + len("// PB-357 rule end")
    return text[a:b]


def test_rule_block_is_identical_in_all_copies():
    blocks = [block(p) for p in FILES]
    assert blocks[0] == blocks[1] == blocks[2]
    assert "frames >= 130000" in blocks[0]


def test_warning_text_and_causes():
    for p in FILES[1:]:
        t = p.read_text(encoding="utf-8")
        assert "speech will be chopped" not in t
        assert "of real time for 10 s" in t
        assert "part of the call audio is lost" in t
        assert "system audio started (" in t
        for cause in ("rate change", "output change", "no IO in 3 s"):
            assert 'build(cause: "' + cause + '")' in t
