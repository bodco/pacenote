"""PB-76 (Volya theme 3/4): the tips window, compact card, after the call, floating strip and What to record picker in Volya.
One test per acceptance line, read from the files the app ships (tips.css, tips.js, the Swift sources)."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
TIPS_CSS = (APP / "Resources" / "tips" / "tips.css").read_text(encoding="utf-8")
TIPS_JS = (APP / "Resources" / "tips" / "tips.js").read_text(encoding="utf-8")
SRC = APP / "Sources" / "LiveTips"
PKG = ROOT / "Packages" / "PacenoteDesign" / "Sources" / "PacenoteDesign"   # PB-144: themes and shared components
MARK = "PB-76 (Volya theme 3/4)"


def volya_block():
    """The PB-76 block: from its marker to the Daybook block (23.12), which ends tips.css."""
    i = TIPS_CSS.rindex("/*", 0, TIPS_CSS.index(MARK))
    return TIPS_CSS[i:TIPS_CSS.index("/* ================= Daybook")]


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
    assert "STYLES = ['classic', 'roadbook', 'broadsheet', 'volya', 'daybook']" in TIPS_JS


# --- acceptance: no blur ---

def test_no_blur_in_tips_or_in_the_changed_swift_views():
    assert "backdrop-filter" not in TIPS_CSS and "blur(" not in TIPS_CSS
    for f in ("FloatingCallControls.swift", "RecordingPicker.swift", "AfterCall.swift"):
        t = (SRC / f).read_text(encoding="utf-8")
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
    strip = (SRC / "FloatingCallControls.swift").read_text(encoding="utf-8")
    assert 'control("end", "stop.fill", "menubar.endCall", tint: PN.isVolya ? PN.C.text : PN.C.danger)' in strip


def test_end_call_button_is_a_white_secondary_button():
    css = volya_block()
    group = [b for s, b in rules(css) if '[data-style="volya"] .endcall' in [x.strip() for x in s.split(",")] and "background:var(--pn-surface)" in b]
    assert group and "border:var(--v-ctl)" in group[0] and "color:var(--pn-ink)" in group[0]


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
    s = (SRC / "FloatingCallControls.swift").read_text(encoding="utf-8")
    assert "static var width: CGFloat { PN.isVolya ? 60 : 52 }" in s
    assert "private var side: CGFloat { PN.isVolya ? 42 : 36 }" in s
    assert s.count("PN.r(10, volya: 12)") >= 2
    assert "PN.r(11, volya: 12)" in s
    assert ".frame(width: side, height: side)" in s


def test_recording_picker_is_rounded_with_a_2pt_accent_row_in_volya():
    s = (SRC / "RecordingPicker.swift").read_text(encoding="utf-8")
    assert s.count("PN.r(12, volya: 16)") == 2
    assert "lineWidth: PN.isVolya ? 2 : 1.5" in s
    assert "PN.C.accentFill : PN.C.accent" in s


def test_volya_radius_helper_keeps_the_other_styles():
    t = (PKG / "PacenoteTheme.swift").read_text(encoding="utf-8")
    assert "static func r(_ v: CGFloat, volya: CGFloat) -> CGFloat { isVolya ? volya : r(v) }" in t
    assert "static func r(_ v: CGFloat) -> CGFloat { roundLook ? v : 0 }" in t
    # Classic and Daybook draw the radius as written; Roadbook and Broadsheet stay square
    assert "var roundLook: Bool { classicLook || PNThemeModel.shared.style == .daybook }" in t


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


# --- review round 1: the cascade, resolved over the whole tips.css (no browser in the gate) ---
# A small resolver: an element path (root first) of nodes {tag, cls, attrs, states}; a selector part matches
# right to left with descendant combinators; the winner is !important, then specificity, then source order.

_TOK = re.compile(r'\*|[a-zA-Z][\w-]*|\.[\w-]+|#[\w-]+|\[[\w-]+(?:="[^"]*")?\]|:not\([^()]*\)|::?[\w-]+(?:\([^()]*\))?')


def _node(tag, cls="", states=(), **attrs):
    return {"tag": tag, "cls": set(cls.split()), "attrs": {k.replace("_", "-"): v for k, v in attrs.items()}, "states": set(states)}


def _add(*specs):
    return tuple(map(sum, zip((0, 0, 0), *specs)))


def _simple(tok, n):
    """(matches, specificity) of one simple selector against a node."""
    if tok == "*":
        return True, (0, 0, 0)
    if tok.startswith("."):
        return tok[1:] in n["cls"], (0, 1, 0)
    if tok.startswith("#"):
        return n["attrs"].get("id") == tok[1:], (1, 0, 0)
    if tok.startswith("["):
        m = re.match(r'\[([\w-]+)(?:="([^"]*)")?\]', tok)
        k, v = m.group(1), m.group(2)
        return (k in n["attrs"] and (v is None or n["attrs"][k] == v)), (0, 1, 0)
    if tok.startswith(":not("):
        inner = [_simple(t, n) for t in _TOK.findall(tok[5:-1])]
        return not all(ok for ok, _ in inner), _add(*[s for _, s in inner])
    if tok.startswith("::"):
        return False, (0, 0, 1)
    if tok.startswith(":"):
        name = tok[1:]
        return (n["tag"] == "html" if name == "root" else name in n["states"]), (0, 1, 0)
    return n["tag"] == tok, (0, 0, 1)


def _compound(c, n):
    res = [_simple(t, n) for t in _TOK.findall(c)]
    return all(ok for ok, _ in res), _add(*[s for _, s in res])


def _match(part, path):
    comps = part.replace(">", " ").split()
    ok, spec = _compound(comps[-1], path[-1])
    if not ok:
        return None
    total, i = spec, len(path) - 2
    for c in reversed(comps[:-1]):
        while i >= 0 and not _compound(c, path[i])[0]:
            i -= 1
        if i < 0:
            return None
        total = _add(total, _compound(c, path[i])[1])
        i -= 1
    return total


def _flat_rules(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@[^{;]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", css)   # @media, @keyframes, @font-face: outside the base cascade
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def win(path, names, css=None):
    """The winning (property, value) among the given property names for the last node of the path."""
    best = None
    for order, (sel, body) in enumerate(_flat_rules(TIPS_CSS if css is None else css)):
        specs = [s for s in (_match(p.strip(), path) for p in sel.split(",")) if s is not None]
        if not specs:
            continue
        for decl in body.split(";"):
            if ":" not in decl:
                continue
            k, v = decl.split(":", 1)
            k = k.strip()
            if k in names:
                key = ("!important" in v, max(specs), order)
                if best is None or key >= best[0]:
                    best = (key, k, v.replace("!important", "").strip())
    return best and (best[1], best[2])


BG = ("background", "background-color")


def _root(theme):
    return [_node("html", data_style="volya", data_theme=theme), _node("body")]


def test_resolver_sees_the_shared_red_confirm_and_square_split():
    # the resolver itself: without the Volya style the shared rules win (red confirm, square split pane)
    base = [_node("html", data_theme="light"), _node("body")]
    assert win(base + [_node("section", "sys ask"), _node("div", "strip"), _node("button", "sbtn danger")], BG) == ("background", "var(--pn-rec,var(--danger-text))")
    assert win(base + [_node("div", "app pm-split", id="app"), _node("section", "present pm dk", id="present")], ("border-radius",)) == ("border-radius", "0")


def test_end_call_confirm_is_not_red_in_volya_light_and_dark_and_on_hover():
    for theme in ("light", "dark"):
        for states in ((), ("hover",)):
            p = _root(theme) + [_node("section", "sys ask", id="askStrip"), _node("div", "strip"), _node("button", "sbtn danger", states)]
            assert win(p, BG) == ("background", "var(--pn-ink)"), (theme, states, win(p, BG))
            assert win(p, ("color",)) == ("color", "var(--pn-surface)")
            border = win(p, ("border", "border-color"))[1]
            assert "rec" not in border and "danger" not in border, border
    # Cancel stays a quiet transparent button, so the two are told apart
    cancel = _root("light") + [_node("section", "sys ask"), _node("div", "strip"), _node("button", "sbtn ghostish")]
    assert win(cancel, BG)[1] == "transparent"
    # the role and the action are kept: tips.js still marks the danger button and sends its id
    assert "b.role === 'danger' ? ' danger'" in TIPS_JS and 'data-act="ask-b" data-b="${esc(b.id)}"' in TIPS_JS


def test_split_slide_pane_is_a_rounded_framed_card_also_swapped():
    for theme in ("light", "dark"):
        for app_cls in ("app pm-split", "app pm-split pm-swap"):
            p = _root(theme) + [_node("div", app_cls, id="app"), _node("section", "present pm dk sv", id="present")]   # tips.js: 'present pm dk sv' in the split view
            assert win(p, ("overflow-y", "overflow"))[1] in ("auto", "hidden")   # the content is clipped to the rounded corners
            assert win(p, ("border-radius",)) == ("border-radius", "var(--pn-radius-card)"), (theme, app_cls)
            for side in ("top", "right", "bottom", "left"):
                fam = ("border", "border-" + side, "border-" + side + "-width", "border-" + side + "-style", "border-" + side + "-color",
                       "border-width", "border-style", "border-color")
                assert win(p, fam) == ("border", "var(--v-frame)"), (theme, app_cls, side, win(p, fam))


def test_slide_indicators_colleague_ink3_mine_accent():
    for theme in ("light", "dark"):
        for app_cls in ("app", "app pm-split", "app pm-split pm-swap"):
            pre = _root(theme) + [_node("div", app_cls, id="app"), _node("section", "present pm dk", id="present")]
            track = pre + [_node("div", "dk-top"), _node("div", "dk-track", id="dkTrack")]
            for state in ("cur", "done"):
                assert win(track + [_node("button", "dk-seg " + state)], BG) == ("background", "var(--pn-accent)"), (theme, app_cls, state)
                assert win(track + [_node("button", "dk-seg o " + state)], BG) == ("background", "var(--pn-ink3)"), (theme, app_cls, state)
            cards = pre + [_node("div", "dk-cards", id="dkCards")]
            mine = cards + [_node("section", "dk-card cur"), _node("div", "dk-head"), _node("span", "dk-num")]
            other = cards + [_node("section", "dk-card cur other"), _node("div", "dk-head"), _node("span", "dk-num")]
            assert win(mine, BG) == ("background", "var(--pn-accent)")
            assert win(other, BG) == ("background", "var(--pn-ink3)")
            assert win(other, ("color",)) == ("color", "var(--pn-surface)")
            badge = cards + [_node("section", "dk-card cur other"), _node("div", "dk-head"), _node("span", "dk-who other")]
            assert win(badge, ("color",)) == ("color", "var(--pn-ink3)")


def test_colleague_number_text_is_readable_on_ink3():
    # Volya Light ink3 #6B6B6B on the surface #FFFFFF; Dark ink3 #CACACA with the surface #0A3142
    tokens = (APP / "Resources" / "tips" / "tokens.css").read_text(encoding="utf-8")
    for blk, ink3, surf in (('[data-style="volya"][data-theme="light"]', "6B6B6B", "FFFFFF"), ('[data-style="volya"][data-theme="dark"]', "CACACA", "0A3142")):
        body = tokens[tokens.index(blk + "{"):]
        body = body[:body.index("}")]
        assert "--pn-ink3:#" + ink3 in body and "--pn-surface:#" + surf in body
        assert _ratio(ink3, surf) >= 4.5, (blk, _ratio(ink3, surf))
