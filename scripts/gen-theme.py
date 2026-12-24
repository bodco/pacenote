#!/usr/bin/env python3
"""Pacenote theme generator: the one place the themes are built from (PB-144).

Source (in git, the only copy): design/themes/
  _themes.js        Roadbook and Broadsheet palettes and style parameters (the canvas boards embed this file)
  themes.volya.js   Volya Light and Dark (PB-74, from the Volya handoff spec)
  themes.daybook.js Daybook Light and Dark and the colours of projects (the app and the tips window only)
  _web.js           the web-only tokens (borders, hero type, the web-only Classic values); Classic's published values come from _classic.js
  _shared.js        the spacing scale (SPACE) and the CSS stack of each font family (FONT_STACK), same for every style
  _classic.js       Classic, the one definition (PB-160): the app's values (CLASSIC_L, CLASSIC_D)

Writes:
  Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift   PNTheme.roadbookDark / roadbookLight /
                                              broadsheetLight / broadsheetDark / volyaLight / volyaDark / daybookLight / daybookDark,
                                              PNProjectPalette, PN.Space, and
                                              PNTheme.classicLight / classicDark (from _classic.js)
  app/Resources/tips/tokens.css               the block between the GENERATED THEMES markers (--space-1..6, then data-style x
                                              data-theme) and the block between the GENERATED CLASSIC markers (the
                                              shared-role variables of :root, light and both dark forms, from _classic.js)
  design/themes/web/theme.css                 the web console theme (scripts/gen_web_theme.py)
  design/themes/web/webtheme_tokens.py        the same palettes as a dict, plus the email skin
  design/themes/web/pacenote-theme-tokens.v1.json   the theme data for client apps that are not Swift (PB-160, schema 1: six
                                              themes, readable key names, fonts, radii, spacing; it only ever grows)
  Packages/PacenoteDesign/themes.lock         the package version, the hash of the source and the hash of the generated JSON

A changed source or a changed generated JSON needs a new package version: the generator stops when the source hash or
the JSON hash differs from themes.lock while Packages/PacenoteDesign/VERSION is still the version in the lock (bump VERSION and add a CHANGELOG section first). It
also stops when a bumped VERSION has no "## VERSION" section in Packages/PacenoteDesign/CHANGELOG.md, and when
themes.lock is missing or unreadable (restore it from git).

The tokens added with Volya (panel, glass, tile, shadows, the radii of spec 3.4) exist for every style; Roadbook and
Broadsheet take the defaults of tok() below, which keep them as they were (square, no shadow).

Classic is generated from _classic.js, which holds the values of the look the app had (the old hand-written
PNTheme.classic and the shared roles of the :root block of tokens.css), so "Classic without regressions" is a test:
tools/tests/test_theme_classic_pb160.py compares the output with the frozen fixtures. The web Classic takes its published
values from _classic.js too (PB-160 task 4); _web.js keeps the web-only ones.

Usage:  python3 scripts/gen-theme.py [--check]
  --check  exit 1 when a generated file differs from what is on disk (CI, the ship checklist, tools/tests)
"""
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_web_theme  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
THEMES_DIR = REPO / "design" / "themes"
THEMES_SRC = THEMES_DIR / "_themes.js"
VOLYA_SRC = THEMES_DIR / "themes.volya.js"
DAYBOOK_SRC = THEMES_DIR / "themes.daybook.js"
WEB_SRC = THEMES_DIR / "_web.js"
SHARED_SRC = THEMES_DIR / "_shared.js"
CLASSIC_SRC = THEMES_DIR / "_classic.js"
PACKAGE = REPO / "Packages" / "PacenoteDesign"
SWIFT_OUT = PACKAGE / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift"
LOCK = PACKAGE / "themes.lock"
JSON_OUT = THEMES_DIR / "web" / "pacenote-theme-tokens.v1.json"
CSS_OUT = REPO / "app" / "Resources" / "tips" / "tokens.css"
BEGIN, END = "/* BEGIN GENERATED THEMES (scripts/gen-theme.py, do not edit) */", "/* END GENERATED THEMES */"
# Classic's shared-role variables (PB-160): written before the themes block, because :root[data-theme="dark"] and
# [data-style][data-theme] have the same specificity and the later one wins
BEGIN_CL, END_CL = "/* BEGIN GENERATED CLASSIC (scripts/gen-theme.py, do not edit) */", "/* END GENERATED CLASSIC */"


def parse_js(src: str):
    """Returns {const name: dict} with Object.assign({}, BASE, {...}) resolved."""
    consts = {}
    pair = re.compile(r"(\w+)\s*:\s*('(?:[^']*)'|-?\d+(?:\.\d+)?)")

    def fields(body):
        d = {}
        for k, v in pair.findall(body):
            d[k] = v[1:-1] if v.startswith("'") else (float(v) if "." in v else int(v))
        return d

    for m in re.finditer(r"const (\w+) = \{([^{}]*)\};", src):
        consts[m.group(1)] = fields(m.group(2))
    for m in re.finditer(r"const (\w+) = Object\.assign\(\{\}, (\w+), \{([^{}]*)\}\);", src):
        d = dict(consts[m.group(2)])
        d.update(fields(m.group(3)))
        consts[m.group(1)] = d
    return consts


def hexv(s):
    """'#0D0D0B' -> 0x0D0D0B literal text; 'transparent' or '' -> None."""
    if not s or s == "transparent":
        return None
    assert re.fullmatch(r"#[0-9A-Fa-f]{6}", s), s
    return "0x" + s[1:].upper()


def rgba(s):
    """'#RRGGBB' or 'rgba(r,g,b,a)' -> ('0xRRGGBB', alpha)."""
    if s.startswith("#"):
        return hexv(s), 1.0
    m = re.fullmatch(r"rgba\((\d+),(\d+),(\d+),([\d.]+)\)", s.replace(" ", ""))
    assert m, s
    r, g, b, a = int(m.group(1)), int(m.group(2)), int(m.group(3)), float(m.group(4))
    return f"0x{r:02X}{g:02X}{b:02X}", a


def shadow(s):
    """'0 y blur rgba(...)' -> (y, blur, rgba string), or None for 'none'."""
    if s == "none":
        return None
    x, y, blur, col = s.split(" ", 3)
    assert x == "0", s
    return int(y), int(blur), col


def num(v):
    f = float(v)
    return str(int(f)) if f == int(f) else str(f)


# Tokens added with Volya (PB-74). A style that does not set them keeps its look: the values below are what it draws
# today (square corners, 1.5 pt control lines, the 3 pt heavy rule, no shadow) or come from its own palette.
NEW_DEFAULTS = {"ruleHeavy": 3, "rButton": 0, "rCard": 0, "rGlass": 0, "rChip": 0, "rSegment": 0, "rField": 0, "rTile": 0,
                "rCheckbox": 0, "rWindow": 0, "border": 1.5, "hairline": 1, "chipShadow": "none", "popShadow": "none"}


def tok(t, k):
    """A token added with Volya: the style's own value, else the default that keeps the style as it was."""
    if k in t:
        return t[k]
    if k in NEW_DEFAULTS:
        return NEW_DEFAULTS[k]
    return {"panelBg": t["surface2"], "panelInk": t["ink"], "panelInk2": t["ink2"], "panelRule": t["rule"], "panelDecor": t["rule"],
            "glassBorder": t["frame"], "glassTop": t["surface"], "glassBottom": t["surface"], "tileBg": t["surface2"],
            "tileInk": t["link"], "darkFieldBg": t["surface2"], "placeholder": t["ink3"], "danger": t["recText"]}[k]


def req(t, k):
    v = hexv(t[k])
    assert v, f"{k} must be a colour"
    return v


def opt(t, k):
    return hexv(t.get(k, "transparent")) or "nil"


def em(s):
    s = str(s)
    return "0" if s in ("0", "") else s.replace("em", "")


def derived(t):
    """Same rules as the tail of _themes.js."""
    sp = t["markDot"] if str(t.get("markDot", "")).startswith("#") else (
        "#4D9DFF" if t.get("markBg") == "transparent" and re.match(r"#[0-3]", t["bg"]) else "#0A6CFF")
    return sp


def swift_rgba(v):
    h, a = rgba(v)
    return f"PNRGBA({h}, {num(a)})"


def swift_shadow(v):
    sh = shadow(v)
    if sh is None:
        return "nil"
    h, a = rgba(sh[2])
    return f"PNShadow(y: {sh[0]}, blur: {sh[1]}, color: PNRGBA({h}, {num(a)}))"


# The family a theme names -> its PNFace. The system faces (PB-160, Classic) are PNFace.system: PNTheme.font draws the
# mono role in the monospaced design of the system font.
SWIFT_FACE = {"Barlow Condensed": ".barlowCondensed", "Barlow": ".barlow", "Inter Tight": ".interTight",
              "JetBrains Mono": ".jetBrainsMono", "IBM Plex Mono": ".plexMono", "Hanken Grotesk": ".hankenGrotesk",
              "Inter": ".inter", "system-ui": ".system", "ui-monospace": ".system"}


def swift_space(scale):
    """PN.Space (x1...xN) from SPACE of _shared.js: same names and values the hand-written enum had."""
    items = "\n".join(f"        public static let x{i}: CGFloat = {v}" for i, v in enumerate(scale, 1))
    return f"extension PN {{\n    public enum Space {{\n{items}\n    }}\n}}\n"


def css_space(scale):
    """--space-1...N inside the GENERATED block of tokens.css (the scale is the same for every style)."""
    items = "\n".join(f"  --space-{i}:{v}px;" for i, v in enumerate(scale, 1))
    return f":root{{\n{items}\n}}"


def swift_projects(p):
    """PNProjectPalette from DBP of themes.daybook.js: the fill of a selected block, the tint of a block by mode."""
    row = lambda k: ", ".join(hexv(p[f"{k}{i}"]) for i in range(1, 9))
    return ("/// The colours of projects on the Day screen; the index is the slot of ProjectColours.\npublic enum PNProjectPalette {\n"
            f"    /// A selected block; white text on it.\n    public static let fill: [UInt32] = [{row('f')}]\n"
            f"    /// The tint and the edge of a block, Light and Dark.\n    public static let light: [UInt32] = [{row('l')}]\n"
            f"    public static let dark: [UInt32] = [{row('d')}]\n"
            "    /// PB-373: the slots given automatically and offered in Settings, in this order (the others stay for old files).\n"
            f"    public static let automatic: [Int] = [{', '.join(str(int(i) - 1) for i in p['auto'].split(','))}]\n"
            "    /// The name of each slot (the key of its text is proj.colour.<name>).\n"
            "    public static let names: [String] = [" + ", ".join('"' + p[f"id{i}"] + '"' for i in range(1, 9)) + "]\n}\n")


def swift_theme(name, style, dark, t):
    rb = style == "roadbook"
    font = SWIFT_FACE
    panel = tok(t, "panelBg")
    face = lambda k: font[t[k].split(",")[0].strip()]
    nrbg = opt(t, "nrBg")
    # legacy roles of PN.C: turn = ready text, on-me = not-ready text, danger = rec text (PB-74: also in Volya, because
    # PN.C.danger is error TEXT in today's screens and Volya's #D92D20 is 4.47:1 on its page; the spec's danger for
    # borders and icons is --pn-danger in tokens.css)
    lines = [
        f"    public static let {name} = PNTheme(",
        f"        style: .{style}, dark: {'true' if dark else 'false'},",
        f"        bg: {req(t,'bg')}, surface: {req(t,'surface')}, surface2: {req(t,'surface2')}, frame: {req(t,'frame')},",
        f"        ink: {req(t,'ink')}, ink2: {req(t,'ink2')}, ink3: {req(t,'ink3')},",
        f"        rule: {req(t,'rule')}, ruleStrong: {req(t,'ruleStrong')}, field: {req(t,'field')}, focus: {req(t,'focus')},",
        f"        accent: {req(t,'accent')}, onAccent: {req(t,'onAccent')}, actEdge: {req(t,'actEdge')}, link: {req(t,'link')},",
        f"        hlBg: {opt(t,'hlBg')}, hlFg: {req(t,'hlFg')},",
        f"        markBg: {opt(t,'markBg')}, markFg: {req(t,'markFg')}, markDot: {req(t,'markDot')}, spDot: {hexv(derived(t))},",
        f"        ready: {req(t,'ready')}, readyText: {req(t,'readyText')},",
        f"        notready: {req(t,'notready')}, notreadyText: {req(t,'notreadyText')}, nrBg: {nrbg},",
        f"        rec: {req(t,'rec')}, recText: {req(t,'recText')},",
        f"        answer: {req(t,'answer')}, docs: {req(t,'docs')}, edge: {req(t,'edge')},",
        f"        turn: {req(t,'readyText')}, onMe: {req(t,'notreadyText')}, danger: {req(t,'recText')}, pending: {req(t,'notreadyText')}, pendingFill: {req(t,'notready')},",
        f"        caps: {'true' if t['caps']=='uppercase' else 'false'}, radiusButton: {num(tok(t,'rButton'))}, radiusCard: {num(tok(t,'rCard'))}, ruleHeavy: {num(tok(t,'ruleHeavy'))}, statusSquare: {'true' if t['stR']=='0' else 'false'},",
        f"        display: {face('fD')}, text: {face('fT')}, mono: {face('fM')},",
        f"        bSize: {t['bSize']}, bigBtn: {t['bigBtn']}, tabSize: {t['tabSize']}, secSize: {t['secSize']}, titleSize: {t['titleSize']}, bigNum: {t['bigNum']},",
        f"        bTrack: {em(t['bLS'])}, secTrack: {em(t['secLS'])}, lblTrack: {em(t['lblLS'])}, dTrack: {em(t['dLS'])},",
        f"        ringSteps: {4 if rb else 'nil'}, drawSteps: {6 if rb else 'nil'}, barSteps: {3 if rb else 'nil'}, barRound: {'false' if rb else 'true'},",
        f"        panelBg: {'nil' if panel == 'glass' else hexv(panel)}, panelInk: {hexv(tok(t,'panelInk'))}, panelInk2: {hexv(tok(t,'panelInk2'))}, panelRule: {swift_rgba(tok(t,'panelRule'))}, panelDecor: {hexv(tok(t,'panelDecor'))},",
        f"        glassBorder: {swift_rgba(tok(t,'glassBorder'))}, glassTop: {swift_rgba(tok(t,'glassTop'))}, glassBottom: {swift_rgba(tok(t,'glassBottom'))},",
        f"        tileBg: {swift_rgba(tok(t,'tileBg'))}, tileInk: {hexv(tok(t,'tileInk'))}, darkFieldBg: {hexv(tok(t,'darkFieldBg'))}, placeholder: {hexv(tok(t,'placeholder'))},",
        f"        chipShadow: {swift_shadow(tok(t,'chipShadow'))}, popShadow: {swift_shadow(tok(t,'popShadow'))},",
        f"        radiusGlass: {num(tok(t,'rGlass'))}, radiusChip: {num(tok(t,'rChip'))}, radiusSegment: {num(tok(t,'rSegment'))}, radiusField: {num(tok(t,'rField'))}, radiusTile: {num(tok(t,'rTile'))}, radiusCheckbox: {num(tok(t,'rCheckbox'))}, radiusWindow: {num(tok(t,'rWindow'))},",
        f"        border: {num(tok(t,'border'))}, hairline: {num(tok(t,'hairline'))})",
    ]
    return "\n".join(lines)


CSS_FONT = {"Barlow Condensed": "'Barlow Condensed'", "Barlow": "'Barlow'", "Inter Tight": "'Inter Tight'",
            "JetBrains Mono": "'JetBrains Mono'", "IBM Plex Mono": "'IBM Plex Mono'", "Hanken Grotesk": "'Hanken Grotesk'",
            "Inter": "'Inter'"}


def css_rgba(v):
    h, a = rgba(v)
    if a == 1:
        return "#" + h[2:]
    return f"rgba({int(h[2:4], 16)},{int(h[4:6], 16)},{int(h[6:8], 16)},{num(a)})"


def css_shadow(v):
    sh = shadow(v)
    return "none" if sh is None else f"0 {sh[0]}px {sh[1]}px {css_rgba(sh[2])}"


def px(v):
    return "0" if float(v) == 0 else num(v) + "px"


def swift_classic(name, dark, t):
    """PNTheme.classicLight / classicDark from _classic.js (PB-160). Not swift_theme(): Classic's legacy roles (turn,
    onMe, danger, pending, pendingFill), its radii and its sizes are its own values, not the derived ones of the other
    styles. The panel and glass roles take tok()'s defaults (they follow surface, ink, rule and frame), as they did."""
    nrbg = opt(t, "nrBg")
    lines = [
        f"    public static let {name} = PNTheme(",
        f"        style: .classic, dark: {'true' if dark else 'false'},",
        f"        bg: {req(t,'bg')}, surface: {req(t,'surface')}, surface2: {req(t,'surface2')}, frame: {req(t,'frame')},",
        f"        ink: {req(t,'ink')}, ink2: {req(t,'ink2')}, ink3: {req(t,'ink3')},",
        f"        rule: {req(t,'rule')}, ruleStrong: {req(t,'ruleStrong')}, field: {req(t,'field')}, focus: {req(t,'focus')},",
        f"        accent: {req(t,'accent')}, onAccent: {req(t,'onAccent')}, actEdge: {req(t,'actEdge')}, link: {req(t,'link')},",
        f"        hlBg: {opt(t,'hlBg')}, hlFg: {req(t,'hlFg')},",
        f"        markBg: {opt(t,'markBg')}, markFg: {req(t,'markFg')}, markDot: {req(t,'markDot')}, spDot: {req(t,'markDot')},",
        f"        ready: {req(t,'ready')}, readyText: {req(t,'readyText')},",
        "        // \"not ready\": light = text in ink on an orange plate, dark = orange text without a plate (Tokens r3, notready-plate)",
        f"        notready: {req(t,'notready')}, notreadyText: {req(t,'notreadyText')}, nrBg: {nrbg},",
        f"        rec: {req(t,'rec')}, recText: {req(t,'recText')},",
        f"        answer: {req(t,'answer')}, docs: {req(t,'docs')}, edge: {req(t,'edge')},",
        f"        turn: {req(t,'turn')}, onMe: {req(t,'onMe')}, danger: {req(t,'danger')}, pending: {req(t,'pending')}, pendingFill: {req(t,'pendingFill')},",
        f"        caps: {'true' if t['caps']=='uppercase' else 'false'}, radiusButton: {num(t['rButton'])}, radiusCard: {num(t['rCard'])}, ruleHeavy: {num(t['ruleHeavy'])}, statusSquare: false,",
        f"        display: {SWIFT_FACE[t['fD']]}, text: {SWIFT_FACE[t['fT']]}, mono: {SWIFT_FACE[t['fM']]},",
        f"        bSize: {t['bSize']}, bigBtn: {t['bigBtn']}, tabSize: {t['tabSize']}, secSize: {t['secSize']}, titleSize: {t['titleSize']}, bigNum: {t['bigNum']},",
        "        bTrack: 0, secTrack: 0, lblTrack: 0, dTrack: 0,",
        "        ringSteps: nil, drawSteps: nil, barSteps: nil, barRound: true,",
        f"        panelBg: {hexv(tok(t,'panelBg'))}, panelInk: {hexv(tok(t,'panelInk'))}, panelInk2: {hexv(tok(t,'panelInk2'))}, panelRule: {swift_rgba(tok(t,'panelRule'))}, panelDecor: {hexv(tok(t,'panelDecor'))},",
        f"        glassBorder: {swift_rgba(tok(t,'glassBorder'))}, glassTop: {swift_rgba(tok(t,'glassTop'))}, glassBottom: {swift_rgba(tok(t,'glassBottom'))},",
        f"        tileBg: {swift_rgba(tok(t,'tileBg'))}, tileInk: {hexv(tok(t,'tileInk'))}, darkFieldBg: {hexv(tok(t,'darkFieldBg'))}, placeholder: {hexv(tok(t,'placeholder'))},",
        f"        chipShadow: {swift_shadow(tok(t,'chipShadow'))}, popShadow: {swift_shadow(tok(t,'popShadow'))},",
        f"        radiusGlass: {num(t['rGlass'])}, radiusChip: {num(t['rChip'])}, radiusSegment: {num(t['rSegment'])}, radiusField: {num(t['rField'])}, radiusTile: {num(t['rTile'])}, radiusCheckbox: {num(t['rCheckbox'])}, radiusWindow: {num(t['rWindow'])},",
        f"        border: {num(t['border'])}, hairline: {num(t['hairline'])})",
    ]
    return "\n".join(lines)


# tips variable -> the source key it takes (the tips --accent is the link colour, as in css_block's `leg`)
CLASSIC_TIPS = (("bg", "bg"), ("surface", "surface"), ("surface-2", "surface2"), ("text", "ink"), ("text-2", "ink2"),
                ("text-3", "ink3"), ("accent", "link"), ("rec", "rec"), ("k-answer", "answer"), ("k-docs", "docs"))


def css_classic(light, dark):
    """The shared-role variables of the tips :root (light, and the two dark forms the file has), from _classic.js."""
    v = lambda t, pad: "\n".join(f"{pad}--{n}:{t[k]};" for n, k in CLASSIC_TIPS)
    return (f"{BEGIN_CL}\n:root{{\n{v(light, '  ')}\n}}\n"
            f"@media (prefers-color-scheme: dark){{\n  :root:not([data-theme=\"light\"]){{\n{v(dark, '    ')}\n  }}\n}}\n"
            f":root[data-theme=\"dark\"]{{\n{v(dark, '  ')}\n}}\n{END_CL}")


def css_block(style, mode, t):
    rb = style == "roadbook"
    fam = lambda k: CSS_FONT[t[k].split(",")[0].strip()]
    fb = {"fD": ", 'Arial Narrow', sans-serif" if rb else ", -apple-system, sans-serif",
          "fT": ", -apple-system, sans-serif", "fM": ", ui-monospace, Menlo, monospace"}
    c = lambda k: t[k] if t.get(k) and t[k] != "transparent" else "transparent"
    v = []
    add = lambda n, val: v.append(f"  --pn-{n}:{val};")
    for k in ("bg", "surface", "surface2", "frame", "ink", "ink2", "ink3", "rule", "ruleStrong", "field", "focus", "accent", "onAccent",
              "actEdge", "link", "hlBg", "hlFg", "markBg", "markFg", "markDot", "ready", "readyText", "notready", "notreadyText", "nrBg",
              "rec", "recText", "answer", "docs", "edge"):
        add(re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), k), c(k))
    add("sp-dot", derived(t))
    add("nr-pad", t["nrPad"])
    add("radius-button", px(tok(t, "rButton"))); add("radius-card", px(tok(t, "rCard")))
    add("rule-heavy", px(tok(t, "ruleHeavy"))); add("status-radius", "0" if t["stR"] == "0" else "50%")
    add("caps", t["caps"]); add("font-display", fam("fD") + fb["fD"]); add("font-text", fam("fT") + fb["fT"]); add("font-mono", fam("fM") + fb["fM"])
    add("d-track", t["dLS"] if t["dLS"] != "0" else "0"); add("l-track", t["lblLS"] if t["lblLS"] != "0" else "0")
    add("ring", "1.6s " + ("steps(4,end)" if rb else "cubic-bezier(.3,0,.2,1)"))
    add("draw", "1.6s " + ("steps(6,end)" if rb else "cubic-bezier(.45,0,.2,1)"))
    add("bar-ease", "steps(3,end)" if rb else "ease-in-out"); add("bar-radius", "0" if rb else "99px")
    # PB-74: tokens added with Volya, written only for the styles that set them, so the Roadbook and Broadsheet blocks
    # stay byte for byte as they were (CSS that uses these later gives a fallback)
    if "panelBg" in t:
        panel = tok(t, "panelBg")
        add("panel-bg", "transparent" if panel == "glass" else panel)
        add("panel-ink", tok(t, "panelInk")); add("panel-ink2", tok(t, "panelInk2")); add("panel-rule", css_rgba(tok(t, "panelRule")))
        add("panel-decor", tok(t, "panelDecor")); add("glass-border", css_rgba(tok(t, "glassBorder")))
        add("glass-fill", f"linear-gradient(160deg,{css_rgba(tok(t, 'glassTop'))},{css_rgba(tok(t, 'glassBottom'))})")
        add("tile-bg", css_rgba(tok(t, "tileBg"))); add("tile-ink", tok(t, "tileInk"))
        add("dark-field-bg", tok(t, "darkFieldBg")); add("placeholder", tok(t, "placeholder")); add("danger", tok(t, "danger"))
        add("chip-shadow", css_shadow(tok(t, "chipShadow"))); add("pop-shadow", css_shadow(tok(t, "popShadow")))
        for n, k in (("glass", "rGlass"), ("chip", "rChip"), ("segment", "rSegment"), ("field", "rField"), ("tile", "rTile"),
                     ("checkbox", "rCheckbox"), ("window", "rWindow")):
            add("radius-" + n, px(tok(t, k)))
        add("border", px(tok(t, "border"))); add("hairline", px(tok(t, "hairline")))
    # the names tips.css already uses, so the tips window takes the style without a rewrite (block 3 refines it)
    leg = {"bg": "bg", "surface": "surface", "surface-2": "surface2", "border": "rule", "separator": "rule", "text": "ink",
           "text-2": "ink2", "text-3": "ink3", "accent": "link", "accent-fill": "accent", "brand": "markDot", "rec": "rec",
           "danger-text": "recText", "k-answer": "answer", "k-docs": "docs", "k-turn": "readyText", "k-onme": "notreadyText",
           "k-neutral": "ink2"}
    for n, k in leg.items():
        v.append(f"  --{n}:{t[k]};")
    for n, k in (("accent-soft", "link"), ("danger-soft", "recText"), ("k-answer-soft", "answer"), ("k-turn-soft", "readyText"),
                 ("k-onme-soft", "notreadyText"), ("k-docs-soft", "docs"), ("k-neutral-soft", "ink2")):
        v.append(f"  --{n}:color-mix(in srgb,{t[k]} 14%,transparent);")
    v.append(f"  --shadow-card:{css_shadow(tok(t, 'chipShadow'))};")
    return f'[data-style="{style}"][data-theme="{mode}"]{{\n' + "\n".join(v) + "\n}"


# The public names of the JSON (spec 3.3, approved by the owner 04.12, frozen by the additive-only rule): source key ->
# public key. The source's short keys are never public. This is the one place the mapping lives.
JSON_COLORS = (("bg", "background"), ("surface", "surface"), ("surface2", "surfaceAlt"), ("frame", "frame"), ("ink", "text"),
               ("ink2", "textSecondary"), ("ink3", "textTertiary"), ("rule", "line"), ("edge", "edge"),
               ("hlBg", "highlightBackground"), ("ruleStrong", "lineStrong"), ("field", "fieldBorder"), ("focus", "focus"),
               ("accent", "accent"), ("onAccent", "onAccent"), ("actEdge", "accentEdge"), ("link", "link"),
               ("markBg", "markBackground"), ("markFg", "markForeground"), ("markDot", "markDot"), ("ready", "success"),
               ("readyText", "successText"), ("notready", "warning"), ("notreadyText", "warningText"),
               ("nrBg", "warningPlate"), ("rec", "recording"), ("recText", "recordingText"), ("answer", "answer"),
               ("docs", "docs"), ("hlFg", "highlightForeground"))
JSON_RADII = (("rButton", "button"), ("rCard", "card"), ("rChip", "chip"), ("rField", "field"))
JSON_THEMES = (("roadbook", "rbL", "rbD"), ("broadsheet", "bsL", "bsD"), ("classic", "CLASSIC_L", "CLASSIC_D"))
JSON_SCHEMA = 1


def json_color(t, k):
    """'#RRGGBB' upper case, or 'transparent' for a colour the theme does not set (nil in the app); anything else (an
    alpha colour) is not in schema 1 and stops the generator."""
    v = t.get(k, "transparent")
    if not v or v == "transparent":
        return "transparent"
    assert re.fullmatch(r"#[0-9A-Fa-f]{6}", v), f"{k}: {v} is not a colour schema 1 can publish"
    return v.upper()


def json_theme(t, stacks):
    """One theme and mode of the JSON. Radii go through tok(), so a changed default of NEW_DEFAULTS moves the JSON."""
    def face(k):
        family = t[k].split(",")[0].strip()
        return {"family": family, "stack": stacks[family]}

    return {"color": {pub: json_color(t, src) for src, pub in JSON_COLORS},
            "font": {"display": face("fD"), "text": face("fT"), "mono": face("fM"), "uppercaseLabels": t["caps"] == "uppercase"},
            "radius": {pub: int(tok(t, src)) for src, pub in JSON_RADII}}


def json_text(version, sha, c, classic, shared) -> str:
    """pacenote-theme-tokens.v1.json (spec 3.3): sorted keys, two-space indent, LF, ASCII, trailing newline, no timestamp."""
    pal = dict(c, CLASSIC_L=classic["CLASSIC_L"], CLASSIC_D=classic["CLASSIC_D"])
    themes = {name: {"light": json_theme(pal[light], shared["FONT_STACK"]), "dark": json_theme(pal[dark], shared["FONT_STACK"])}
              for name, light, dark in JSON_THEMES}
    doc = {"schema": JSON_SCHEMA, "version": version, "sourceSha256": sha, "themes": themes,
           "spacing": {str(i): v for i, v in enumerate(shared["SPACE"], 1)}}
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def source_hash(paths) -> str:
    """sha256 over the theme source files, in a fixed order (names included, so a renamed file counts)."""
    h = hashlib.sha256()
    for p in paths:
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def lock_text(version: str, sha: str, json_sha: str) -> str:
    return f"version {version}\nsource-sha256 {sha}\njson-sha256 {json_sha}\n"


def lock_problem(version: str, sha: str, lock: str, changelog: str = "", json_sha: str = ""):
    """None when the lock may be (re)written for this version, source hash and JSON hash, else the reason it may not.
    A missing or unreadable lock (for example with merge conflict markers) stops the generator too: the lock is in
    git, and writing a new one over it would turn the version guard off. The old lock form (no json-sha256 line, as on
    main before 1.1.0) is read as a base only under an older version (the bump of 1.1.0); under the current version it is refused."""
    m = re.fullmatch(r"version (\S+)\nsource-sha256 ([0-9a-f]{64})\n(?:json-sha256 ([0-9a-f]{64})\n)?", lock or "")
    if not m:
        return ("Packages/PacenoteDesign/themes.lock is missing or unreadable: restore it from git (git checkout -- "
                "Packages/PacenoteDesign/themes.lock), then run the generator again")
    if m.group(1) == version and m.group(2) != sha:
        return (f"the theme source changed but Packages/PacenoteDesign/VERSION is still {version}: bump it and add a "
                "CHANGELOG section, then run the generator again")
    if m.group(1) == version and m.group(3) and json_sha and m.group(3) != json_sha:
        return (f"the generated theme JSON changed (a generator rule such as NEW_DEFAULTS, or the source) but "
                f"Packages/PacenoteDesign/VERSION is still {version}: bump it and add a CHANGELOG section, then run "
                "the generator again")
    if m.group(1) == version and not m.group(3):
        return (f"Packages/PacenoteDesign/themes.lock has no json-sha256 line for version {version}, so the JSON guard would be off: "
                "restore it from git (git checkout -- Packages/PacenoteDesign/themes.lock), then run the generator again")
    if m.group(1) != version and not re.search(r"^## " + re.escape(version) + r"$", changelog, re.M):
        return (f"Packages/PacenoteDesign/VERSION is {version} but Packages/PacenoteDesign/CHANGELOG.md has no "
                f"'## {version}' section: add it, then run the generator again")
    return None


def main():
    check = "--check" in sys.argv
    c = parse_js(THEMES_SRC.read_text())
    c.update(parse_js(VOLYA_SRC.read_text()))
    c.update(parse_js(DAYBOOK_SRC.read_text()))
    sets = [("roadbookDark", "roadbook", True, "rbD"), ("roadbookLight", "roadbook", False, "rbL"),
            ("broadsheetLight", "broadsheet", False, "bsL"), ("broadsheetDark", "broadsheet", True, "bsD"),
            ("volyaLight", "volya", False, "vlL"), ("volyaDark", "volya", True, "vlD"),
            ("daybookLight", "daybook", False, "dbL"), ("daybookDark", "daybook", True, "dbD")]
    for _, _, _, k in sets:
        assert k in c, f"{k} not found in {THEMES_DIR}"

    swift = ["// GENERATED by scripts/gen-theme.py from design/themes/_themes.js, themes.volya.js and themes.daybook.js.",
             "// Do not edit by hand: change the design source and run the script again (python3 scripts/gen-theme.py).",
             "", "import SwiftUI", "", "extension PNTheme {"]
    swift += [swift_theme(n, s, d, c[k]) + "\n" for n, s, d, k in sets]
    swift.append("}\n")
    shared = gen_web_theme.parse_shared(SHARED_SRC.read_text())
    scale = shared["SPACE"]
    swift.append(swift_space(scale))
    classic = parse_js(CLASSIC_SRC.read_text())
    swift.append("// Classic from design/themes/_classic.js (PB-160).\nextension PNTheme {")
    swift.append(swift_classic("classicLight", False, classic["CLASSIC_L"]) + "\n")
    swift.append(swift_classic("classicDark", True, classic["CLASSIC_D"]) + "\n}\n")
    swift.append(swift_projects(c["DBP"]))
    swift_text = "\n".join(swift)

    blocks = css_space(scale) + "\n" + "\n".join(css_block(s, "dark" if d else "light", c[k]) for _, s, d, k in sets)
    anim = ("@keyframes pn-draw{0%{stroke-dashoffset:1;opacity:1}60%,85%{stroke-dashoffset:0;opacity:1}100%{stroke-dashoffset:0;opacity:0}}\n"
            "@keyframes pn-ping{0%{transform:scale(1);opacity:.6}70%,100%{transform:scale(2.4);opacity:0}}\n"
            "@keyframes pn-bar{0%,100%{transform:scaleY(.25)}50%{transform:scaleY(1)}}\n"
            "@media (prefers-reduced-motion:reduce){.pn-m{animation:none!important}}")
    css_gen = f"{BEGIN}\n{blocks}\n{anim}\n{END}"
    css = CSS_OUT.read_text()
    if BEGIN in css:
        css_new = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END), lambda _: css_gen, css, flags=re.S)
    else:
        css_new = css.rstrip("\n") + "\n\n" + css_gen + "\n"
    css_cl = css_classic(classic["CLASSIC_L"], classic["CLASSIC_D"])
    if BEGIN_CL in css_new:
        css_new = re.sub(re.escape(BEGIN_CL) + r".*?" + re.escape(END_CL), lambda _: css_cl, css_new, flags=re.S)
    else:
        css_new = css_new.replace(BEGIN, css_cl + "\n" + BEGIN, 1)

    web = gen_web_theme.outputs(THEMES_SRC.read_text(), WEB_SRC.read_text(), SHARED_SRC.read_text(),
                                  CLASSIC_SRC.read_text())
    version = (PACKAGE / "VERSION").read_text().strip()
    sha = source_hash([THEMES_SRC, VOLYA_SRC, DAYBOOK_SRC, WEB_SRC, SHARED_SRC, CLASSIC_SRC])
    lock_cur = LOCK.read_text() if LOCK.exists() else ""
    json_out = json_text(version, sha, c, classic, shared)
    json_sha = hashlib.sha256(json_out.encode()).hexdigest()
    files = [(SWIFT_OUT, swift_text), (CSS_OUT, css_new), (LOCK, lock_text(version, sha, json_sha)), (JSON_OUT, json_out)] + list(web.items())

    if check:
        stale = [str(p.relative_to(REPO)) for p, new in files if not p.exists() or p.read_text() != new]
        if stale:
            print("generated theme files are out of date (" + ", ".join(stale) + "): run python3 scripts/gen-theme.py")
            sys.exit(1)
        print("theme files are up to date")
        return
    changelog = (PACKAGE / "CHANGELOG.md").read_text() if (PACKAGE / "CHANGELOG.md").exists() else ""
    problem = lock_problem(version, sha, lock_cur, changelog, json_sha)
    if problem:
        print(problem)
        sys.exit(2)
    for p, new in files:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(new.encode())  # LF on every platform (write_text gives CRLF on Windows)
    print("wrote " + ", ".join(str(p.relative_to(REPO)) for p, _ in files) + f" from {THEMES_DIR.relative_to(REPO)}")


if __name__ == "__main__":
    main()
