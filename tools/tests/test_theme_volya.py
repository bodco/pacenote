"""PB-74 (Volya theme 1/4): Volya is the fourth style in Settings > General > Style, with tokens from the handoff spec
(research/volya-theme-design-handoff-2026-11-23.md, sections 3.1 to 3.4), the Volya fonts, Route P in Volya colours,
rounded statuses, no big numbers, the menu bar icon unchanged and the build default unchanged.
One test per acceptance line; the values are read from the files the app ships (generated tokens, i18n, tips.js)."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
PKG = ROOT / "Packages" / "PacenoteDesign" / "Sources" / "PacenoteDesign"   # PB-144: themes and shared components
THEME = PKG / "PNTheme.swift"
TOKENS = PKG / "PNTheme+Tokens.swift"
CSS = APP / "Resources" / "tips" / "tokens.css"
TIPS_CSS = APP / "Resources" / "tips" / "tips.css"
TIPS_JS = APP / "Resources" / "tips" / "tips.js"
FONTS = APP / "Resources" / "Fonts"
VOLYA_SRC = ROOT / "design" / "themes" / "themes.volya.js"


def swift_theme(name):
    m = re.search(r"static let " + name + r" = PNTheme\((.*?)\)\n\n", TOKENS.read_text(), re.S)
    assert m, name + " not generated into PNTheme+Tokens.swift"
    return m.group(1)


def field(body, key):
    m = re.search(r"\b" + key + r": (\w+\((?:[^()]|\([^()]*\))*\)|[^,\n)]+)", body)
    assert m, key
    return m.group(1).strip()


def css_block(mode):
    m = re.search(r'\[data-style="volya"\]\[data-theme="' + mode + r'"\]\{(.*?)\n\}', CSS.read_text(), re.S)
    assert m, "no Volya " + mode + " block in tokens.css"
    return dict(re.findall(r"--([\w-]+):([^;]+);", m.group(1)))


# Spec 3.1: (Light, Dark) per token
SPEC = {
    "bg": ("F4F6FA", "032331"), "surface": ("FFFFFF", "0A3142"), "surface2": ("F4F6FA", "062A39"), "frame": ("E6E6E9", "475E69"),
    "ink": ("111008", "FFFFFF"), "ink2": ("585858", "F3F3F3"), "ink3": ("6B6B6B", "CACACA"), "rule": ("E6E6E9", "26424E"),
    "ruleStrong": ("032331", "FFFFFF"), "field": ("858585", "A9B8BF"), "focus": ("E8F9FC", "2B6C86"), "accent": ("39D1E8", "39D1E8"),
    "onAccent": ("111008", "032331"), "actEdge": ("2B6C86", "39D1E8"), "link": ("2B6C86", "39D1E8"), "hlBg": ("39D1E8", "39D1E8"),
    "hlFg": ("111008", "032331"), "markFg": ("032331", "FFFFFF"), "markDot": ("0A6CFF", "4D9DFF"), "spDot": ("0A6CFF", "4D9DFF"),
    "ready": ("12A150", "22C55E"), "readyText": ("0A7A4A", "4ADE80"), "notready": ("F06000", "FF8A3D"),
    "notreadyText": ("111008", "FFAE6B"), "rec": ("FF5A52", "FF5A52"), "recText": ("C40F18", "FF9089"), "danger": ("D92D20", "FF6B5E"),
    "answer": ("2B6C86", "39D1E8"), "docs": ("6B3FD1", "C2A3FF"), "edge": ("FFFFFF", "032331"),
}


# --- acceptance: Volya is a fourth style in the picker, for everyone; the default does not move ---

def test_volya_is_offered_after_broadsheet_and_the_default_stays():
    src = THEME.read_text()
    assert re.search(r"case classic, roadbook, broadsheet, volya\b", src)
    assert "static let pickable: [PNStyle] = [.roadbook, .broadsheet, .volya, .daybook]" in src
    # PB-152: the package's buildDefault stays Roadbook (the shot modes reset to it); the app's default comes from the build
    assert "static let buildDefault: PNStyle = .roadbook" in src
    core = (APP / "Sources" / "LiveTipsCore" / "Settings.swift").read_text()
    # PB-152: the config's default style comes from the build (PNDefaultStyle), Broadsheet without it
    assert "public var appearanceStyle = AppConfig.buildDefaultStyle" in core
    assert 'forInfoDictionaryKey: "PNDefaultStyle"' in core
    assert not re.search(r'appearanceStyle\s*=\s*"volya"', core)


def test_bundle_writes_the_default_style_pb152():
    sh = (APP / "buildtools" / "bundle.sh").read_text()
    # PB-23: the default comes from the build variant (app/variants/<id>.json), Broadsheet for the standard build
    assert 'DEFAULT_STYLE="${PACENOTE_DEFAULT_STYLE:-$VARIANT_STYLE}"' in sh
    assert json.loads((APP / "variants" / "pacenote.json").read_text())["defaultStyle"] == "broadsheet"
    assert "roadbook|broadsheet|volya|daybook) ;;" in sh
    assert "<key>PNDefaultStyle</key><string>$DEFAULT_STYLE</string>" in sh


def test_style_card_text_en_and_uk():
    en = json.loads((APP / "Resources" / "i18n" / "en.json").read_text())
    uk = json.loads((APP / "Resources" / "i18n" / "uk.json").read_text())
    assert en["set.appearance.volya"] == "Volya" and uk["set.appearance.volya"] == "Volya"
    assert en["set.appearance.volyaDesc"] == "Deep blue panels, a turquoise accent, rounded shapes."
    assert uk["set.appearance.volyaDesc"] == "Глибокі сині панелі, бірюзовий акцент, округлі форми."


def test_tips_window_takes_volya_at_start_and_on_change():
    js = TIPS_JS.read_text()
    assert "const STYLES = ['classic', 'roadbook', 'broadsheet', 'volya', 'daybook'];" in js
    assert "style: STYLES.includes(PREFS.ui_style)" in js
    assert "setStyle(st) { if (STYLES.includes(st))" in js


# --- acceptance: tokens in PNTheme and tokens.css, Light and Dark ---

@pytest.mark.parametrize("mode,i,name", [("light", 0, "volyaLight"), ("dark", 1, "volyaDark")])
def test_spec_colours_in_swift_and_css(mode, i, name):
    body = swift_theme(name)
    assert field(body, "style") == ".volya"
    css = css_block(mode)
    for k, v in SPEC.items():
        if k == "danger":
            # PN.C.danger is error text in today's screens: it stays the rec text (contrast), the spec value is CSS only
            assert field(body, k) == "0x" + SPEC["recText"][i] and contrast(SPEC["recText"][i], SPEC["bg"][i]) >= 4.5
        else:
            assert field(body, k) == "0x" + v[i], f"{name}.{k}"
            css_name = "pn-" + re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), k)
            assert css[css_name].upper() == "#" + v[i], f"{mode} --{css_name}"
    assert css["pn-danger"].upper() == "#" + SPEC["danger"][i]
    assert field(body, "nrBg") == "nil" and css["pn-nr-bg"] == "transparent", "Needs you is never a filled plate"
    assert field(body, "hlBg") == "0x39D1E8"


def test_new_tokens_light_and_dark():
    light, dark = swift_theme("volyaLight"), swift_theme("volyaDark")
    assert field(light, "panelBg") == "0x032331" and field(dark, "panelBg") == "nil", "Dark panels are glass cards"
    for b in (light, dark):
        assert field(b, "panelInk") == "0xFFFFFF" and field(b, "panelInk2") == "0xCACACA"
        assert field(b, "panelRule") == "PNRGBA(0xFFFFFF, 0.14)" and field(b, "glassBorder") == "PNRGBA(0xFFFFFF, 0.27)"
        assert field(b, "panelDecor") == "0x2B6C86" and field(b, "darkFieldBg") == "0x485259"
        assert field(b, "glassTop") == "PNRGBA(0x00415B, 0.9)" and field(b, "glassBottom") == "PNRGBA(0x132F4F, 0.9)"
        for k, v in (("radiusButton", "16"), ("radiusCard", "16"), ("radiusGlass", "24"), ("radiusChip", "16"), ("radiusSegment", "12"),
                     ("radiusField", "8"), ("radiusTile", "4"), ("radiusCheckbox", "6"), ("radiusWindow", "12"), ("border", "2"), ("hairline", "1")):
            assert field(b, k) == v, k
    assert field(light, "tileBg") == "PNRGBA(0xF4F6FA, 1)" and field(dark, "tileBg") == "PNRGBA(0xFFFFFF, 0.12)"
    assert field(light, "chipShadow").startswith("PNShadow(y: 12, blur: 5, color: PNRGBA(0x182D46, 0.05)")
    assert field(dark, "chipShadow") == "nil"
    assert css_block("dark")["pn-glass-fill"] == "linear-gradient(160deg,rgba(0,65,91,0.9),rgba(19,47,79,0.9))"
    assert css_block("light")["pn-radius-button"] == "16px" and css_block("light")["pn-radius-card"] == "16px"


def test_roadbook_and_broadsheet_stay_square_and_flat():
    for name in ("roadbookDark", "roadbookLight", "broadsheetLight", "broadsheetDark"):
        b = swift_theme(name)
        for k in ("radiusButton", "radiusCard", "radiusGlass", "radiusChip", "radiusField", "radiusCheckbox", "radiusWindow"):
            assert field(b, k) == "0", f"{name}.{k}"
        assert field(b, "ruleHeavy") == "3" and field(b, "chipShadow") == "nil" and field(b, "popShadow") == "nil"
    css = CSS.read_text()
    for style in ("roadbook", "broadsheet"):
        for mode in ("light", "dark"):
            m = re.search(r'\[data-style="' + style + r'"\]\[data-theme="' + mode + r'"\]\{(.*?)\n\}', css, re.S)
            assert "--pn-panel-bg" not in m.group(1) and "--shadow-card:none;" in m.group(1)


def lum(h):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("i", [0, 1])
def test_contrast_spec_3_2(i):
    v = {k: SPEC[k][i] for k in SPEC}
    for ground in ("bg", "surface"):
        for text in ("ink", "ink2", "ink3", "readyText", "notreadyText", "recText", "link"):
            assert contrast(v[text], v[ground]) >= 4.5, f"{text} on {ground}: {contrast(v[text], v[ground]):.2f}"
        assert contrast(v["field"], v[ground]) >= 3, "field and toggle edges at least 3:1"
    assert contrast(v["onAccent"], v["accent"]) >= 4.5
    assert contrast(v["ink"], v["focus"]) >= 4.5, "text on the current item"
    if i == 0:
        assert v["link"] != "39D1E8", "the turquoise is never text on a light ground"


def white_on_accent_fill_selectors(css):
    """Selectors in tips.css that draw hard white text on the accent fill (the main buttons in the tips window)."""
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        decl = body.replace(" ", "")
        if "background:var(--accent-fill" in decl and re.search(r"(^|;)color:#fff\b", decl):
            out += [s.strip() for s in sel.split(",") if not s.strip().startswith("[data-style")]
    # a rule for every style ([data-style] sel) that moves the button off the accent fill and sets its own text
    # colour (Help, the paused Resume) already takes it out of white on turquoise
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        decl = body.replace(" ", "")
        if "background:" in decl and "accent-fill" not in decl and re.search(r"(^|;)color:", decl):
            for s in sel.split(","):
                s = s.strip()
                if s.startswith("[data-style] ") and s[len("[data-style] "):] in out:
                    out.remove(s[len("[data-style] "):])
    return out


def style_text_colour(css, style, selector):
    """The last colour a [data-style] override gives to the selector, or None."""
    want = f'[data-style="{style}"] {selector}'
    colour = None
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if want in [s.strip() for s in sel.split(",")]:
            m = re.search(r"(?:^|;)\s*color:\s*([^;]+)", body)
            if m:
                colour = m.group(1).strip()
    return colour


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_tips_window_text_on_turquoise_is_readable(mode):
    """Review r11 blocker: in Volya the tips window's main buttons drew white on #39D1E8 (1.83:1)."""
    css = re.sub(r"/\*.*?\*/", "", TIPS_CSS.read_text(), flags=re.S)
    fill = css_block(mode)["accent-fill"].strip().lstrip("#")
    sels = white_on_accent_fill_selectors(css)
    assert ".btn1" in sels and ".dk-b.pri" in sels, sels
    for sel in sels:
        colour = style_text_colour(css, "volya", sel)
        assert colour == "var(--pn-on-accent)", f"{sel}: Volya keeps white text on the turquoise ({contrast('FFFFFF', fill):.2f}:1)"
    on = css_block(mode)["pn-on-accent"].strip().lstrip("#")
    assert contrast(on, fill) >= 4.5, f"on-accent {on} on {fill}: {contrast(on, fill):.2f}"


# --- acceptance: Route P in Volya colours; rounded statuses; no big highlighted numbers ---

def test_route_p_in_volya_colours():
    light, dark = swift_theme("volyaLight"), swift_theme("volyaDark")
    assert field(light, "markBg") == "nil" and field(dark, "markBg") == "nil", "no plate under the mark"
    assert field(light, "markFg") == "0x032331" and field(dark, "markFg") == "0xFFFFFF"
    assert field(light, "markDot") == "0x0A6CFF" and field(dark, "markDot") == "0x4D9DFF", "the dot stays the Classic blue"


def test_statuses_are_round():
    for name in ("volyaLight", "volyaDark"):
        assert field(swift_theme(name), "statusSquare") == "false"
    assert css_block("light")["pn-status-radius"] == "50%" and css_block("dark")["pn-status-radius"] == "50%"
    for name in ("volyaLight", "volyaDark"):
        assert float(field(swift_theme(name), "radiusChip")) >= 14, "Volya status pills are round"
    for name in ("roadbookLight", "roadbookDark", "broadsheetLight", "broadsheetDark"):
        assert float(field(swift_theme(name), "radiusChip")) == 0, "Roadbook and Broadsheet status pills stay square"
    layout, home = (SRC / "HomeLayout.swift").read_text(), (SRC / "HomeWindow.swift").read_text()
    assert "cornerRadius: t.style == .classic ? 14 : t.radiusChip" in layout, "the problems pill on Home uses radiusChip"
    assert "in: RoundedRectangle(cornerRadius: t.radiusChip)" in layout, "Home's tag plate is round in Volya"
    assert "cornerRadius: classic ? 99 : t.radiusChip" in home, "StatePill uses radiusChip"


def test_no_big_highlighted_numbers():
    for name in ("volyaLight", "volyaDark"):
        b = swift_theme(name)
        assert float(field(b, "bigNum")) <= 36 and float(field(b, "titleSize")) <= 36, "numbers no larger than a title"
    m = re.search(r"case \.volya: return Countdown\(pre: (\d+), num: (\d+), unit: (\d+)", (SRC / "HomeLayout.swift").read_text())
    assert m and int(m.group(2)) <= 36, "Home's countdown is a title-sized line in Volya"
    home = (SRC / "HomeWindow.swift").read_text()
    assert "let quiet = t.style == .volya || t.style == .daybook" in home and "numSize: CGFloat = quiet ? t.countdown.num : 56" in home, "the short hero's 56 pt number is not used in Volya"
    prep = (SRC / "MeetingSheetPrep.swift").read_text()
    assert "let big: CGFloat = th.numSize(56) == 56 ? 56 : th.countdown.num" in prep, "the Meeting Sheet size count is title-sized in Volya"
    assert "homeDisplay(56, th.heroWeight)" not in prep
    stats = (SRC / "StatsScreen.swift").read_text()
    assert "let size = t.numSize(40)" in stats, "Statistics numbers are title-sized in Volya"
    assert "homeDisplay(40, numWeight)" not in stats
    lay = (SRC / "HomeLayout.swift").read_text()
    assert "func numSize(_ size: CGFloat) -> CGFloat { style == .volya || style == .daybook ? min(size, bigNum) : size }" in lay


# Titles (not numbers) set larger than 36 pt by a literal; keyed by their text, not by line.
BIG_TITLES = ("sheet.ui.none",)


def display_size_args(src):
    """(size argument, rest of the call) of every homeDisplay( call, split at the first top-level comma."""
    out = []
    for m in re.finditer(r"homeDisplay\(", src):
        i, depth, start = m.end(), 0, m.end()
        while i < len(src):
            ch = src[i]
            if ch in "([":
                depth += 1
            elif ch in ")]":
                if depth == 0:
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                break
            i += 1
        line = src[src.rfind("\n", 0, m.start()) + 1:src.find("\n", i)]
        out.append((src[start:i], line))
    return out


def test_every_big_literal_display_size_is_capped_in_volya():
    """Sweep, not a list of known sites: a number set in the display face with a literal size above 36 pt must go
    through PNTheme.numSize (title-sized in Volya). Titles (titleWeight or listed in BIG_TITLES) are not numbers.
    Limit: only literal sizes inside homeDisplay( are seen; a size passed in a variable or parameter is not."""
    bad, calls = [], []
    for f in sorted(SRC.glob("*.swift")) + sorted(PKG.glob("*.swift")):   # PB-144: the package holds moved views
        for arg, line in display_size_args(f.read_text()):
            calls.append(arg)
            if "numSize(" in arg or not any(int(n) > 36 for n in re.findall(r"\b\d+\b", arg)):
                continue
            if "titleWeight" in line or any(k in line for k in BIG_TITLES):
                continue
            bad.append(f.name + ": " + line.strip())
    assert len(calls) > 20 and any("numSize(" in a for a in calls), "the sweep found too few homeDisplay( calls"
    assert not bad, "big numbers not capped in Volya:\n" + "\n".join(bad)


# --- acceptance: menu bar icon unchanged ---

def test_menu_bar_icon_does_not_follow_the_style():
    src = (SRC / "Brand.swift").read_text()
    body = src[src.index("static func menuBarImage(_ state"):src.index("static func menuBarImage(recording")]
    assert "pnTheme" not in body and "PNThemeModel" not in body and ".volya" not in body


# --- acceptance: Hanken Grotesk and Inter ---

FACES = {"HankenGrotesk-Medium.ttf": "HankenGrotesk-Medium", "HankenGrotesk-SemiBold.ttf": "HankenGrotesk-SemiBold",
         "Inter-Regular.ttf": "Inter-Regular", "Inter-Medium.ttf": "Inter-Medium", "Inter-SemiBold.ttf": "Inter-SemiBold"}


def test_volya_faces_are_wired():
    for name in ("volyaLight", "volyaDark"):
        b = swift_theme(name)
        assert field(b, "display") == ".hankenGrotesk" and field(b, "text") == ".inter" and field(b, "mono") == ".jetBrainsMono"
    src = THEME.read_text()
    assert 'case .hankenGrotesk: return "HankenGrotesk-" + label(pick([500, 600]))' in src
    assert 'case .inter: return "Inter-" + label(pick([400, 500, 600]))' in src
    css = TIPS_CSS.read_text()
    for f in FACES:
        assert f"url('../Fonts/{f}')" in css, f + " has no @font-face in tips.css"


def ps_name(path):
    """PostScript name (name table, id 6) of a TrueType file, without fontTools."""
    import struct
    d = path.read_bytes()
    n = struct.unpack(">H", d[4:6])[0]
    for i in range(n):
        tag, _, off, _ = struct.unpack(">4sIII", d[12 + 16 * i:28 + 16 * i])
        if tag == b"name":
            _, count, so = struct.unpack(">HHH", d[off:off + 6])
            for j in range(count):
                pid, eid, _, nid, ln, o = struct.unpack(">HHHHHH", d[off + 6 + 12 * j:off + 18 + 12 * j])
                if nid == 6:
                    raw = d[off + so + o:off + so + o + ln]
                    return raw.decode("utf-16-be") if pid in (0, 3) else raw.decode("latin-1")
    return None


FONTS_BUNDLED = all((FONTS / f).exists() for f in FACES)


@pytest.mark.xfail(not FONTS_BUNDLED, strict=True,
                   reason="Volya fonts follow-up (split from PB-74): the Hanken Grotesk and Inter TTFs and OFL texts "
                          "are not in Resources/Fonts yet")
def test_volya_font_files_are_bundled_with_their_licences():
    for f, ps in FACES.items():
        assert (FONTS / f).exists(), f
        assert ps_name(FONTS / f) == ps, f + ": PostScript name must match PNFonts.postScriptName"
    assert (FONTS / "OFL-hankengrotesk.txt").exists() and (FONTS / "OFL-inter.txt").exists()


def test_texts_do_not_promise_fonts_that_are_not_bundled():
    """Until the TTFs ship, CHANGELOG and docs EN/UK must say Volya falls back to the system font."""
    if FONTS_BUNDLED:
        pytest.skip("the Volya font files are bundled")
    texts = {"CHANGELOG.md": "system font", "docs/en/live-tips.md": "system font",
             "docs/uk/live-tips.md": "системний шрифт"}
    for rel, phrase in texts.items():
        t = (ROOT / rel).read_text()
        para = t[t.index("**Volya,"):]
        para = para[:para.index("\n- **")] if rel == "CHANGELOG.md" else para[:para.index("\n\n")]
        assert "Hanken Grotesk" in para and phrase in para, rel + " must say the Volya fonts come later"


def test_ukrainian_screenshot_pass_stays_classic_and_roadbook():
    """The Ukrainian redesign shot pass hung after Roadbook (18.11) and was kept to Classic and Roadbook;
    a loop over PNStyle.allCases must not pull Volya into it."""
    src = (SRC / "ShotMode.swift").read_text()
    m = re.search(r"for st in PNStyle\.allCases where (.*?) \{", src[src.index("func redesignShots("):])
    assert m, "redesignShots no longer loops over PNStyle.allCases"
    cond = m.group(1)
    assert "uk" in cond and ".broadsheet" in cond and ".volya" in cond and ".daybook" in cond, cond


# --- the generator: every theme source is in the repo (PB-144: design/themes), so --check always runs ---

def test_generator_is_up_to_date():
    assert VOLYA_SRC.exists()
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen-theme.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
