"""PB-280 (SX3 F2): the app and the server use one retrieve mode name. The server route (`RetrieveIn.mode`) accepts only
`prepare` and `live`. The contract, the Swift app and the Python live fallback must say the same two words: this test
fails the day one of them drifts (for example the old contract word `prep`)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTE_MODES = {"prepare", "live"}
CONTRACT = ROOT / "docs" / "specs" / "PB-122-object-contract.md"
SWIFT = ROOT / "app" / "Sources" / "LiveTipsCore" / "ServerPrep.swift"
PY = ROOT / "spikes" / "m0" / "livetips_m0" / "sx3" / "live_retrieve.py"


def _contract_modes():
    text = CONTRACT.read_text(encoding="utf-8")
    block = text[text.index("    RetrieveRequest:"):]
    m = re.search(r"mode: \{type: string, enum: \[([^\]]*)\]\}", block)
    assert m, "RetrieveRequest.mode enum not found"
    return {x.strip() for x in m.group(1).split(",")}


def test_contract_enum_is_the_routes_words():
    assert _contract_modes() == ROUTE_MODES


def test_swift_constants_are_the_routes_words():
    s = SWIFT.read_text(encoding="utf-8")
    prep = re.search(r'static let wireMode = "([^"]+)"', s)
    live = re.search(r'static let liveMode = "([^"]+)"', s)
    assert prep and live
    assert {prep.group(1), live.group(1)} == ROUTE_MODES


def test_swift_body_uses_the_constant_not_a_second_word():
    s = SWIFT.read_text(encoding="utf-8")
    assert '"mode": wireMode' in s
    assert not re.search(r'"mode":\s*"', s), "a literal mode word in a body: use ServerPrep.wireMode"


def test_python_constants_are_the_routes_words():
    s = PY.read_text(encoding="utf-8")
    prep = re.search(r'^MODE_PREPARE = "([^"]+)"', s, re.M)
    live = re.search(r'^MODE_LIVE = "([^"]+)"', s, re.M)
    assert prep and live
    assert {prep.group(1), live.group(1)} == ROUTE_MODES


def test_the_three_sides_agree():
    swift = SWIFT.read_text(encoding="utf-8")
    py = PY.read_text(encoding="utf-8")
    words = {
        "contract": _contract_modes(),
        "swift": {re.search(r'static let wireMode = "([^"]+)"', swift).group(1), re.search(r'static let liveMode = "([^"]+)"', swift).group(1)},
        "python": {re.search(r'^MODE_PREPARE = "([^"]+)"', py, re.M).group(1), re.search(r'^MODE_LIVE = "([^"]+)"', py, re.M).group(1)},
    }
    assert words["contract"] == words["swift"] == words["python"]
