"""PB-76 (Volya theme 3/4): the tips window, compact card, after the call, floating strip and What to record picker in Volya.
One test per acceptance line, read from the files the app ships (tips.css, tips.js, the Swift sources)."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
TIPS_CSS = (APP / "Resources" / "tips" / "tips.css").read_text()
TIPS_JS = (APP / "Resources" / "tips" / "tips.js").read_text()
SRC = APP / "Sources" / "LiveTips"
MARK = "PB-76 (Volya theme 3/4)"


def volya_block():
    """The PB-76 block: from its marker to the end of tips.css."""
    i = TIPS_CSS.rindex("/*", 0, TIPS_CSS.index(MARK))
    return TIPS_CSS[i:]


def rules(css):
    """(selector list, body) pairs of the flat rules in a CSS text (no nesting except @media, which is skipped)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}@]+)\{([^{}]*)\}", css)]


def body_of(sel_part):
    return [b for s, b in rules(volya_block()) if sel_part in [x.strip() for x in s.split(",")]]


# --- acceptance: CSS under [data-style=volya] only; Roadbook and Broadsheet unchanged ---

def test_every_rule_of_the_block_is_volya_scoped():
    rs = rules(volya_block())
    assert len(rs) > 40
    for sel, _ in rs:
        for part in sel.split(","):
            assert part.strip().startswith('[data-style="volya"]'), part


def test_the_block_is_the_end_of_the_file_so_earlier_rules_are_untouched():
    # nothing after the block but Volya rules and its own @media; the shared [data-style] rules above are not edited
    tail = TIPS_CSS[TIPS_CSS.index(MARK):]
    assert tail.count("PB-76") >= 1
    assert "[data-style=\"roadbook\"]" not in tail and "[data-style=\"broadsheet\"]" not in tail


def test_tips_js_has_no_new_branch_for_the_other_styles():
    assert "STYLES = ['classic', 'roadbook', 'broadsheet', 'volya']" in TIPS_JS


# --- acceptance: no blur ---

def test_no_blur_in_tips_or_in_the_changed_swift_views():
    assert "backdrop-filter" not in TIPS_CSS and "blur(" not in TIPS_CSS
    for f in ("FloatingCallControls.swift", "RecordingPicker.swift", "AfterCall.swift"):
        t = (SRC / f).read_text()
        assert "NSVisualEffectView" not in t and ".ultraThinMaterial" not in t and ".regularMaterial" not in t, f


def test_dark_cards_are_glass_without_blur():
    css = volya_block()
    assert re.search(r'\[data-theme="dark"\] \.after\.full\{[^}]*var\(--pn-glass-fill\)[^}]*var\(--pn-glass-border\)[^}]*var\(--pn-radius-glass\)', css)
    assert re.search(r'\[data-theme="dark"\] body\.card \.tcard\{[^}]*var\(--pn-glass-fill\)', css)


# --- acceptance: no big numbers ---

def test_slide_timer_and_time_left_are_chips_not_big_numbers():
    for sel in ('[data-style="volya"] .dk-rem', '[data-style="volya"] .present .clock', '[data-style="volya"] .pm-clock .clock'):
        bodies = body_of(sel)
        assert bodies, sel
        sizes = [int(m) for b in bodies for m in re.findall(r"font-size:(\d+)px", b)]
        assert sizes and max(sizes) < 20, (sel, sizes)
        assert any("border-radius:var(--pn-radius-chip)" in b for b in bodies), sel
    assert re.search(r"\.dk-rem\{[^}]*font-size:28px", TIPS_CSS)      # the shared 28 px rule exists: Volya overrides it
    assert body_of('[data-style="volya"] .timer')


# --- acceptance: End call is not red ---

def test_end_call_is_not_red_in_volya():
    css = volya_block()
    for sel in ('[data-style="volya"] .endcall', '[data-style="volya"] .tc-end:hover', '[data-style="volya"] .tc-link.tc-danger'):
        bodies = [b for s, b in rules(css) if sel in [x.strip() for x in s.split(",")]]
        assert bodies, sel
        for b in bodies:
            assert "--rec" not in b and "--pn-rec" not in b and "danger" not in b, sel
    # the strip: End uses the text colour in Volya, danger elsewhere
    strip = (SRC / "FloatingCallControls.swift").read_text()
    assert 'control("end", "stop.fill", "menubar.endCall", tint: PN.isVolya ? PN.C.text : PN.C.danger)' in strip


def test_end_call_button_is_a_white_secondary_button():
    css = volya_block()
    group = [b for s, b in rules(css) if '[data-style="volya"] .endcall' in [x.strip() for x in s.split(",")] and "background:var(--pn-surface)" in b]
    assert group and "border:var(--v-frame)" in group[0] and "color:var(--pn-ink)" in group[0]


# --- acceptance: tips window shapes (tip card, buttons, tabs, menus), colleague slides ---

def test_tip_card_buttons_tabs_and_menus_are_rounded_in_volya():
    css = volya_block()
    assert re.search(r'\.hero\{[^}]*border-radius:var\(--pn-radius-card\)[^}]*background:var\(--pn-focus\)', css)
    assert re.search(r'\.btn1\{background:var\(--pn-accent\);color:var\(--pn-on-accent\)', css)
    assert re.search(r'\.tab\[aria-selected="true"\]\{background:var\(--pn-accent\)[^}]*var\(--pn-on-accent\)', css)
    assert re.search(r'\.menu,\[data-style="volya"\] \.popover[^{]*\{[^}]*var\(--pn-radius-card\)', css)
    assert re.search(r'\.btn2[^{]*\{[^}]*border-radius|\.tc-b\{[^}]*border-radius|\.btn1,\[data-style="volya"\] \.btn2[^{]*\{[^}]*border-radius:var\(--pn-radius-button\)', css)


def test_colleague_slides_ink3_and_mine_accent():
    css = volya_block()
    assert re.search(r'\.dk-who\.other\{color:var\(--pn-ink3\)', css)
    assert re.search(r'\.dk-who\.me\{color:var\(--pn-link\)', css)


def test_heading_text_does_not_use_a_weight_the_face_lacks():
    # Hanken Grotesk is declared at 500 and 600 only
    heading = [b for s, b in rules(volya_block()) if '[data-style="volya"] .hero .say' in [x.strip() for x in s.split(",")]]
    assert heading and "font-weight:600" in heading[0]
    assert "font-weight:800" not in volya_block()


# --- acceptance: compact card and after the call ---

def test_compact_card_and_after_call_are_rounded_cards():
    css = volya_block()
    assert re.search(r'body\.card \.tcard\{[^}]*border-radius:var\(--pn-radius-card\)', css)
    assert re.search(r'\.present,\[data-style="volya"\] \.after\.full\{[^}]*border-radius:var\(--pn-radius-card\)', css)


# --- acceptance: floating strip and What to record picker ---

def test_floating_strip_is_60_pt_with_42_pt_targets_and_radius_12():
    s = (SRC / "FloatingCallControls.swift").read_text()
    assert "static var width: CGFloat { PN.isVolya ? 60 : 52 }" in s
    assert "private var side: CGFloat { PN.isVolya ? 42 : 36 }" in s
    assert s.count("PN.r(10, volya: 12)") >= 2
    assert "PN.r(11, volya: 12)" in s
    assert ".frame(width: side, height: side)" in s


def test_recording_picker_is_rounded_with_a_2pt_accent_row_in_volya():
    s = (SRC / "RecordingPicker.swift").read_text()
    assert s.count("PN.r(12, volya: 16)") == 2
    assert "lineWidth: PN.isVolya ? 2 : 1.5" in s
    assert "PN.C.accentFill : PN.C.accent" in s


def test_volya_radius_helper_keeps_the_other_styles():
    t = (SRC / "PacenoteTheme.swift").read_text()
    assert "static func r(_ v: CGFloat, volya: CGFloat) -> CGFloat { isVolya ? volya : r(v) }" in t
    assert "static func r(_ v: CGFloat) -> CGFloat { classicLook ? v : 0 }" in t     # unchanged


# --- contrast of the tip card in Dark (spec 3.2: text at least 4.5) ---

def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_dark_tip_card_text_has_contrast_on_the_focus_surface():
    # Dark focus #2B6C86: accent #39D1E8 and ink3 #CACACA fail 4.5 on it; the card's text uses ink and ink2 there
    assert _ratio("39D1E8", "2B6C86") < 4.5 and _ratio("FFFFFF", "2B6C86") >= 4.5 and _ratio("F3F3F3", "2B6C86") >= 4.5
    dark = [(s, b) for s, b in rules(volya_block()) if s.startswith('[data-style="volya"][data-theme="dark"] .hero')]
    assert dark
    colors = " ".join(b for _, b in dark)
    assert "var(--pn-ink3)" not in colors and "var(--pn-link)" not in colors and "var(--pn-accent)" not in colors
    sels = " ".join(s for s, _ in dark)
    for part in (".kind", ".meta", ".q", ".src"):
        assert part in sels, part


def test_no_inherited_heavy_weight_survives_in_volya():
    css = volya_block()
    assert re.search(r'\.tab\[aria-selected="true"\]\{[^}]*font-weight:600', css)
    assert re.search(r'\.tc-tip\.xlong \.tc-key\{font-weight:600', css)
    assert ':not([aria-pressed="true"]):hover' in css
