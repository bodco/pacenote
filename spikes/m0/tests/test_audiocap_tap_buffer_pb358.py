"""PB-358: the rule that picks the tap's buffer lives as one block in three files (the tested LiveTipsCore copy and the two
standalone audiocap.swift copies). They must stay identical, and the system capture must read through it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FILES = [
    ROOT / "app/Sources/LiveTipsCore/SystemTapBuffer.swift",
    ROOT / "recorder/src/audiocap.swift",
    ROOT / "app/Helpers/audiocap.swift",
]


def block(path):
    text = path.read_text(encoding="utf-8")
    end = "// PB-358 rule end"
    return text[text.index("// PB-358 rule begin"):text.index(end) + len(end)]


def test_rule_block_is_identical_in_all_copies():
    blocks = [block(p) for p in FILES]
    assert blocks[0] == blocks[1] == blocks[2]


def test_system_capture_reads_the_tap_buffer():
    for p in FILES[1:]:
        t = p.read_text(encoding="utf-8")
        capture = t[t.index("final class SystemCapture"):t.index("// MARK: - Microphone")]
        assert "withTapBuffer(inInput, format: fmt, range: range)" in capture
        assert "AVAudioPCMBuffer(" not in capture
        # Round 1: the tap's place comes from the layouts read at build time, not from position or channel count alone.
        assert "tapBufferRange(aggregate:" in capture
        assert "inputLayout(clockDevice)" in capture and "inputLayout(aggID)" in capture


def test_rule_never_picks_by_position():
    rule = block(FILES[0])
    assert ".last(where:" not in rule and ".first(where:" not in rule
