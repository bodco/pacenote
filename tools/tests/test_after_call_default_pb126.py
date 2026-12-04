"""PB-126 (owner, 04.12, option c): the after-call notes run on Sonnet and Settings shows no after-call model picker.

Since PB-127 the stored `models.analysis` feeds no model request (wrapup_notion ignores --model), so a picker bound
to it would promise a choice that does nothing. Reads the Swift sources directly (no Swift needed).
"""
import re
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[2] / "app" / "Sources"


def _swift_files():
    return sorted(SOURCES.rglob("*.swift"))


def test_no_settings_view_shows_the_after_call_model_picker():
    bound = re.compile(r"\$[\w.]*models\.analysis")      # any SwiftUI binding to the stored after-call model
    hits = [f"{p.relative_to(SOURCES)}:{n}" for p in _swift_files()
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if bound.search(line)]
    assert not hits, f"a view still offers the after-call model picker: {hits}"


def test_callnotes_is_not_wired_to_the_stored_after_call_model():
    # Wiring models.analysis into callnotes would move old installs (stored claude-opus-5-5) to Opus.
    engine = (SOURCES / "LiveTips" / "CallEngine.swift").read_text(encoding="utf-8")
    calls = [line for line in engine.splitlines() if "livetips_m0.callnotes" in line or "CallSpeakers.rewriteArgs(" in line]
    assert len(calls) >= 3, f"expected the two callnotes runs and the speaker rewrite, found {calls}"
    for line in calls:
        assert "models.analysis" not in line, line
        assert "sonnet" in line, line
