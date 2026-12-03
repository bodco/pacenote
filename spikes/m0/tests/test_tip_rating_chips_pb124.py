"""PB-124 (SX14): tip rating reasons as one-click chips.

Acceptance: one-click reasons when rating a tip (wrong fact, too late, too long, not relevant, not for this client),
free text stays optional, telemetry gets the reason without text, and rules/analytics.yaml lists the reason codes only.
The app's tips window (app/Resources/tips/tips.js), the skill's window (recorder/src/prompter.html), the native filter
(Prompter.swift) and the catalog must carry the same five codes."""
import hashlib
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
TIPS = (ROOT / "app" / "Resources" / "tips" / "tips.js").read_text(encoding="utf-8")
REC = (ROOT / "recorder" / "src" / "prompter.html").read_text(encoding="utf-8")
PROMPTER = (ROOT / "app" / "Sources" / "LiveTips" / "Prompter.swift").read_text(encoding="utf-8")
CAT_FILE = ROOT / "rules" / "analytics.yaml"
CAT = yaml.safe_load(CAT_FILE.read_text(encoding="utf-8"))

CODES = ["wrong_fact", "late", "too_long", "off_topic", "not_for_client"]
LABELS_EN = {"wrong_fact": "Wrong fact", "late": "Too late", "too_long": "Too long", "off_topic": "Not relevant",
             "not_for_client": "Not for this client"}


def _list(src: str, pattern: str) -> list[str]:
    m = re.search(pattern, src)
    assert m, pattern
    return re.findall(r"'([a-z_]+)'", m.group(1))


def test_tips_window_offers_the_five_chips():
    assert _list(TIPS, r"const REASONS = \[([^\]]*)\]") == CODES


def test_tips_window_labels_en_and_uk():
    blocks = re.findall(r"reasons: \{([^}]*)\}", TIPS)
    assert len(blocks) == 2, "one reasons block per language (en, uk)"
    en = dict(re.findall(r"(\w+): '([^']*)'", blocks[0]))
    uk = dict(re.findall(r"(\w+): '([^']*)'", blocks[1]))
    assert en == LABELS_EN
    assert set(uk) == set(CODES) and all(uk.values())
    assert uk["not_for_client"] == "Не для цього клієнта"


def test_one_click_on_a_chip_sends_the_rating():
    # the rate-reason handler sends the rating itself: Save is only for the optional comment
    m = re.search(r"case 'rate-reason': \{(.*?)\n      \}", TIPS, re.S)
    assert m and "sendRate(card)" in m.group(1)


def test_telemetry_gets_the_code_never_the_comment():
    m = re.search(r"usage\('tip_rated', \{([^}]*)\}\)", TIPS)
    assert m, "tip_rated usage call"
    keys = re.findall(r"(\w+):", m.group(1))
    assert keys == ["kind", "verdict", "reason"] and "comment" not in m.group(1)
    assert CAT["events"]["tip_rated"] == {"kind": "code", "verdict": "code", "reason": "code"}


def test_catalog_lists_the_codes_only():
    vals = CAT["values"]["tip_rated.reason"]
    assert vals[:5] == CODES and set(vals) - set(CODES) == {"not_now"}   # not_now: builds before PB-124 still send it
    code_re = CAT["types"]["code"]["re"]
    assert all(re.fullmatch(code_re, v) for v in vals)


def test_embedded_catalog_is_current():
    swift = (ROOT / "app" / "Sources" / "LiveTipsCore" / "AnalyticsCatalog.swift").read_text(encoding="utf-8")
    assert hashlib.sha256(CAT_FILE.read_bytes()).hexdigest() in swift, "run tools/gen_analytics_catalog.py"
    assert '"tip_rated.reason":["wrong_fact","late","too_long","off_topic","not_for_client","not_now"]' in swift


def test_native_filter_keeps_the_new_codes():
    m = re.search(r'let reasons = .*?\.filter \{ \[([^\]]*)\]\.contains', PROMPTER)
    assert m and re.findall(r'"([a-z_]+)"', m.group(1)) == CODES


def test_skill_window_offers_the_same_chips_en_and_uk():
    assert _list(REC, r"var REASONS = \[([^\]]*)\]") == CODES
    for code in CODES:
        assert len(re.findall(rf"r_{code}: '[^']+'", REC)) == 2, code   # en and uk
    assert "r_not_now" not in REC
