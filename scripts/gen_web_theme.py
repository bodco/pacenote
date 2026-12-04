"""Pacenote web theme (PB-144): the web console theme built from design/themes, called by scripts/gen-theme.py.

Ported from the server's scripts/gen-web-theme.py (redesign 0.23.0, block 8) so the app repo is the one generator. It
reads `_themes.js` (Roadbook and Broadsheet), `_classic.js` (Classic, the one definition shared with the app: the
published colours, fonts, `caps` and radii, PB-160), `_web.js` (the web-only tokens: borders, hero type, the web-only Classic
values) and the font stacks of `_shared.js`, and returns the two files the server serves:

  design/themes/web/theme.css            CSS custom properties per [data-style] x [data-theme] (light, dark, auto = the
                                         visitor's system), the motion keyframes, @font-face
  design/themes/web/webtheme_tokens.py   the same palettes as a dict (TOKENS), plus MAIL: what the emails inline per
                                         style and mode

The server takes these two files as they are (DEVELOPMENT.md, "Design package and themes"). Fonts are referenced as
woff2 under /static/fonts/ (what the server ships).
"""
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "design" / "themes" / "web"
CSS_OUT = OUT_DIR / "theme.css"
PY_OUT = OUT_DIR / "webtheme_tokens.py"
STYLES = {"classic": "cl", "roadbook": "rb", "broadsheet": "bs"}
PALETTES = {("classic", "light"): "clL", ("classic", "dark"): "clD", ("roadbook", "light"): "rbL",
            ("roadbook", "dark"): "rbD", ("broadsheet", "light"): "bsL", ("broadsheet", "dark"): "bsD"}
COLORS = ("bg", "surface", "surface2", "frame", "ink", "ink2", "ink3", "rule", "ruleStrong", "field", "accent", "onAccent",
          "link", "markBg", "markFg", "markDot", "hlBg", "hlFg", "ready", "readyText", "notready", "notreadyText", "nrBg",
          "rec", "recText", "answer", "docs", "edge", "p1", "p2", "p3")
FONTS = [("Barlow Condensed", "BarlowCondensed", [(600, "SemiBold"), (700, "Bold"), (800, "ExtraBold")]),
         ("Barlow", "Barlow", [(400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold")]),
         ("Inter Tight", "InterTight", [(400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold"),
                                        (800, "ExtraBold"), (900, "Black")]),
         ("JetBrains Mono", "JetBrainsMono", [(400, "Regular"), (600, "SemiBold")]),
         ("IBM Plex Mono", "IBMPlexMono", [(400, "Regular"), (500, "Medium")])]


def parse_shared(src: str) -> dict:
    """_shared.js: {"SPACE": [int, ...], "FONT_STACK": {family: css stack}} (one quoted entry per line)."""
    space = re.search(r"const SPACE = \[([^\]]*)\];", src)
    stack = re.search(r"const FONT_STACK = \{(.*?)\n  \};", src, flags=re.S)
    assert space and stack, "_shared.js must define SPACE and FONT_STACK"
    fonts = dict(re.findall(r"^\s*'([^']+)':\s*\"([^\"]*)\",?\s*$", stack.group(1), flags=re.M))
    assert fonts, "FONT_STACK has no entries"
    return {"SPACE": [int(x) for x in space.group(1).split(",")], "FONT_STACK": fonts}


def parse_js(src: str) -> dict:
    """{const name: dict} for flat object literals, Object.assign({}, BASE, {...}) resolved."""
    consts = {}
    pair = re.compile(r"(\w+)\s*:\s*('(?:[^']*)'|-?\d+(?:\.\d+)?)")

    def fields(body):
        return {k: v[1:-1] if v.startswith("'") else (float(v) if "." in v else int(v)) for k, v in pair.findall(body)}

    for m in re.finditer(r"const (\w+) = \{([^{}]*)\};", src):
        consts[m.group(1)] = fields(m.group(2))
    for m in re.finditer(r"const (\w+) = Object\.assign\(\{\}, (\w+), \{([^{}]*)\}\);", src):
        d = dict(consts[m.group(2)])
        d.update(fields(m.group(3)))
        consts[m.group(1)] = d
    return consts


def parse_wx(src: str) -> dict:
    """The WX block of _web.js: {cl|rb|bs: {r, rb, rf, bw, ...}} without the motion sub-object."""
    out = {}
    for m in re.finditer(r"(\w\w): \{ id: '(\w\w)',(.*?)mo: \{", src, flags=re.S):
        out[m.group(1)] = {k: (v[1:-1] if v.startswith("'") else v) for k, v in
                           re.findall(r"(\w+): ('(?:[^']*)'|-?\d+(?:\.\d+)?)", m.group(3))}
    assert set(out) == {"cl", "rb", "bs"}, out.keys()
    return out


# the Classic keys that come from _classic.js (PB-160, spec 3.4): the published colours, fonts and caps. p1..p3 and the rest
# of the web Classic stay in _web.js.
CLASSIC_KEYS = tuple(k for k in COLORS if k not in ("p1", "p2", "p3")) + ("fD", "fT", "fM", "caps", "focus", "actEdge",
                                                                          "rButton", "rCard", "rChip", "rField")


def merge_classic(c: dict, classic: dict) -> None:
    """clL and clD: the web-only values of _web.js under the published values of _classic.js."""
    for key, src in (("clL", "CLASSIC_L"), ("clD", "CLASSIC_D")):
        c[key] = dict(c[key], **{k: classic[src][k] for k in CLASSIC_KEYS})


def tokens(style: str, mode: str, c: dict, wx: dict, stacks: dict) -> dict:
    """Everything a page or an email needs for one style and mode; the derived values follow WC-WebConsole r16."""
    sid = STYLES[style]
    t = dict(c[PALETTES[(style, mode)]])
    x = dict(wx[sid])
    if sid == "cl":        # the radii of the one Classic: card, button, field
        x.update(r=f"{t['rCard']}px", rb=f"{t['rButton']}px", rf=f"{t['rField']}px")

    def fam(k: str) -> str:
        return stacks[str(t[k]).split(",")[0].strip()]

    v = {k: t[k] for k in COLORS if k in t}
    v.update({
        "style": style, "mode": mode,
        "fontDisplay": fam("fD"), "fontText": fam("fT"),
        "fontMono": fam("fM"),
        "caps": t["caps"], "lblCase": t["lblCase"], "bTrack": t["bLS"], "lblTrack": t["lblLS"], "dTrack": t["dLS"],
        "iTrack": t["iLS"], "heroW": t["heroW"], "bSize": f"{t['bSize']}px", "tabSize": f"{t['tabSize']}px",
        "statusR": "50%" if t["stR"] != "0" else "0", "nrPad": t["nrPad"],
        "r": x["r"], "rb": x["rb"], "rf": x["rf"], "bw": x["bw"], "h2Track": x["h2LS"], "heroCase": x["heroCase"],
        "nameW": x["nameW"], "nameTrack": x["nameLS"], "nameCase": x["nameCase"],
        # selection (zones, segments, the picked card), the active tab underline, cards, section heads
        "selBg": t["hlBg"] if sid == "rb" else t["ink"] if sid == "bs" else t["accent"],
        "selFg": "#0D0D0B" if sid == "rb" else t["bg"] if sid == "bs" else t["onAccent"],
        "tabOn": t["hlBg"] if sid == "rb" else t["link"],
        "cardBd": t["rule"] if sid == "cl" else t["ruleStrong"],
        "cardTop": "4px solid " + t["ink"] if sid == "bs" else "none",
        "secBd": "0" if sid == "cl" else "3px solid " + t["ruleStrong"], "secPad": "0" if sid == "cl" else "12px",
        "tgR": "99px" if sid == "cl" else "0",
        "btnBg": t["accent"], "btnFg": t["onAccent"],
        # the site (WS-SiteHome r16, wt() in _web.js): hero, the highlighted word, the answer card, the phrase, footer
        "heroSize": f"{x['heroSize']}px", "heroTrack": x["heroLS"], "heroLH": x["heroLH"], "h2Size": f"{x['h2Size']}px",
        "nameSize": f"{x['nameSize']}px", "hiBg": x["hiBg"], "hiPad": x["hiPad"],
        "hiFg": "#0D0D0B" if sid == "rb" else t["link"], "phBg": x["phBg"], "phPad": x["phPad"],
        "phFg": "#0D0D0B" if sid == "rb" else t["ink"], "ansBg": t[x["cardBg"]],
        "ansBd": "transparent" if x["cardBd"] == "transparent" else t[x["cardBd"]], "ansTop": x["cardTop"],
        "ansBar": x["cardBar"], "footBd": "1px solid " + t["rule"] if sid == "cl" else "3px solid " + t["ruleStrong"],
        "ctaBg": t["hlBg"] if sid == "rb" else t["accent"] if sid == "bs" else t["surface2"],
        "ctaFg": "#0D0D0B" if sid == "rb" else "#FFFFFF" if sid == "bs" else t["ink"],
        "ring": "steps(4, end)" if sid == "rb" else "cubic-bezier(.3,0,.2,1)",
        "draw": "steps(6, end)" if sid == "rb" else "cubic-bezier(.45,0,.2,1)",
    })
    if sid == "cl":        # Classic only (Roadbook and Broadsheet do not define them): the console does not use them yet
        v.update({"focus": t["focus"], "accentEdge": t["actEdge"], "rChip": f"{t['rChip']}px"})
    for k in ("markBg", "hlBg", "nrBg"):
        if not v.get(k):
            v[k] = "transparent"
    return v


def mail(style: str, mode: str, c: dict, tk: dict) -> dict:
    """The email skin, as skin() in the EM-Emails board (r13). Plain CSS values, inlined by the server's mail code."""
    sid, dark = STYLES[style], mode == "dark"
    t = c[PALETTES[(style, mode)]]
    rule, ink = "1px solid " + t["rule"], t["ink"]
    page = (("#000000" if sid == "cl" else t["surface2"]) if dark
            else {"bs": "#F1F1F3", "rb": "#E9E9E4", "cl": "#F5F5F7"}[sid])
    return {
        "page": page, "bg": t["bg"], "ink": ink, "ink2": t["ink2"], "ink3": t["ink3"], "rule": t["rule"],
        "surface2": t["surface2"], "link": t["link"],
        "fontDisplay": tk["fontDisplay"], "fontText": tk["fontText"], "fontMono": tk["fontMono"],
        "caps": t["caps"], "titleW": str(t["tW"]), "titleTrack": t["iLS"], "nameTrack": t["bLS"],
        "lblW": str(t["lblW"]), "lblTrack": t["lblLS"], "lblCase": t["lblCase"],
        "rad": "8px" if sid == "cl" else "0", "rad2": "14px" if sid == "cl" else "0",
        "cardBd": rule if sid == "cl" else "1px solid " + t["frame"] if sid == "rb" else "0",
        "cardTop": ("6px solid " + (t["accent"] if dark else ink) if sid == "rb" else "3px solid " + ink if sid == "bs"
                    else rule),
        "headRule": "1px solid " + ink if sid == "bs" else rule,
        "h1Size": {"rb": "32px", "bs": "34px", "cl": "24px"}[sid],
        "codeWide": "1" if sid == "bs" else "", "codePad": "14px 0" if sid == "bs" else "12px 22px",
        "codeBg": "#FFD60A" if sid == "rb" else "transparent" if sid == "bs" else t["surface2"],
        "codeFg": "#0D0D0B" if sid == "rb" else ink, "codeRule": "1px solid " + ink if sid == "bs" else "0",
        "codeSize": "52px" if sid == "bs" else "36px",
        "factTop": rule if sid == "cl" else "3px solid " + t["ruleStrong"],
        "warnBar": (t["accent"] if dark else "#FFD60A") if sid == "rb" else t["link"] if sid == "bs" else t["accent"],
        "markBg": t.get("markBg") or "transparent", "markFg": t["markFg"], "markDot": t["markDot"],
    }


def kebab(k: str) -> str:
    return re.sub(r"([A-Z0-9]+)", lambda m: "-" + m.group(1).lower(), k)


def css_vars(t: dict) -> str:
    return "\n".join(f"  --pn-{kebab(k)}: {val};" for k, val in t.items() if k not in ("style", "mode"))


def build(c: dict, wx: dict, stacks: dict, font_base: str = "/static/fonts/") -> tuple:
    all_t = {f"{s}/{m}": tokens(s, m, c, wx, stacks) for s in STYLES for m in ("light", "dark")}
    all_m = {k: mail(*k.split("/"), c, t) for k, t in all_t.items()}
    css = ["/* GENERATED by scripts/gen-theme.py (Pacenote app repo) from design/themes (_themes.js, _web.js). */",
           "/* Do not edit by hand: change the design source and run the script again. */",
           "/* data-style=\"classic|roadbook|broadsheet\" data-theme=\"light|dark|auto\" on <html>, or on a preview. */", ""]
    for fam, file, weights in FONTS:
        for w, name in weights:
            css.append(f"@font-face {{ font-family: '{fam}'; font-weight: {w}; font-style: normal; font-display: swap; "
                       f"src: url('{font_base}{file}-{name}.woff2') format('woff2'); }}")
    css.append("")
    for s in STYLES:
        light, dark = all_t[f"{s}/light"], all_t[f"{s}/dark"]
        css.append(f'[data-style="{s}"][data-theme="light"],\n[data-style="{s}"][data-theme="auto"] {{\n'
                   f"  color-scheme: light;\n{css_vars(light)}\n}}")
        css.append(f'[data-style="{s}"][data-theme="dark"] {{\n  color-scheme: dark;\n{css_vars(dark)}\n}}')
        css.append(f'@media (prefers-color-scheme: dark) {{\n  [data-style="{s}"][data-theme="auto"] {{\n'
                   f"  color-scheme: dark;\n{css_vars(dark)}\n  }}\n}}")
    css.append("@keyframes pn-draw { 0% { stroke-dashoffset: 1; opacity: 1 } 60%, 85% { stroke-dashoffset: 0; opacity: 1 } "
               "100% { stroke-dashoffset: 0; opacity: 0 } }")
    css.append("@media (prefers-reduced-motion: reduce) { .pn-m { animation: none !important; "
               "stroke-dashoffset: 0 !important } }")
    py = ['"""GENERATED by scripts/gen-theme.py (Pacenote app repo) from design/themes (_themes.js, _web.js). Do not edit by hand.',
          "", 'TOKENS["roadbook/dark"]["accent"] is a colour; the emails inline these (mail.py)."""', "",
          "TOKENS: dict[str, dict[str, str]] = " + json.dumps(all_t, indent=2, sort_keys=True, default=str), "",
          "# The email skin per style and mode (EM-Emails r13); mail.py inlines it, mail/marks/ has the matching marks.",
          "MAIL: dict[str, dict[str, str]] = " + json.dumps(all_m, indent=2, sort_keys=True), ""]
    return "\n".join(css) + "\n", "\n".join(py)


def outputs(themes_js: str, web_js: str, shared_js: str, classic_js: str) -> dict:
    """{path: text} of the two web files for the given sources."""
    c = parse_js(themes_js)
    c.update(parse_js(web_js))
    for k in PALETTES.values():
        assert k in c, f"{k} not found in design/themes"
    merge_classic(c, parse_js(classic_js))
    css, py = build(c, parse_wx(web_js), parse_shared(shared_js)["FONT_STACK"])
    return {CSS_OUT: css, PY_OUT: py}
