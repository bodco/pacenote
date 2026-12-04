"""PB-160 task 5: the JSON output design/themes/web/pacenote-theme-tokens.v1.json (spec 3.3, 4.1, tests 1, 2, 3, 4, 5, 6, 10).
The public names below are a second, hand-written copy of the approved table (decision 3): a typo in the generator's table
cannot freeze itself into the key snapshot."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_design_package import ROOT, THEMES, PKG, run_gen, scratch_repo  # noqa: E402

JSON_PATH = THEMES / "web" / "pacenote-theme-tokens.v1.json"
SNAPSHOT = ROOT / "tools" / "tests" / "fixtures" / "theme-tokens-keys-v1.txt"
SWIFT = PKG / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift"
TIPS = ROOT / "app" / "Resources" / "tips" / "tokens.css"
GEN_WEB = THEMES / "web"
# public name -> source key (spec 3.3, approved 04.12)
MAP = {"background": "bg", "surface": "surface", "surfaceAlt": "surface2", "frame": "frame", "text": "ink",
       "textSecondary": "ink2", "textTertiary": "ink3", "line": "rule", "edge": "edge", "highlightBackground": "hlBg",
       "lineStrong": "ruleStrong", "fieldBorder": "field", "focus": "focus", "accent": "accent", "onAccent": "onAccent",
       "accentEdge": "actEdge", "link": "link", "markBackground": "markBg", "markForeground": "markFg",
       "markDot": "markDot", "success": "ready", "successText": "readyText", "warning": "notready",
       "warningText": "notreadyText", "warningPlate": "nrBg", "recording": "rec", "recordingText": "recText",
       "answer": "answer", "docs": "docs", "highlightForeground": "hlFg"}
SWIFT_NAMES = {"roadbook": ("roadbookLight", "roadbookDark"), "broadsheet": ("broadsheetLight", "broadsheetDark"),
               "classic": ("classicLight", "classicDark")}


def doc():
    return json.loads(JSON_PATH.read_text(encoding="utf-8"))


def leaves(node, prefix=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from leaves(v, f"{prefix}.{k}" if prefix else k)
    else:
        yield prefix, node


def all_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from all_keys(v)


def swift_colors(name):
    block = re.search(r"static let " + name + r" = PNTheme\((.*?)\n\s*border:[^\n]*\)\n", SWIFT.read_text(), re.S)
    assert block, name
    out = {}
    for src in MAP.values():
        m = re.search(r"\b" + src + r": (0x[0-9A-F]{6}|nil)", block.group(1))
        assert m, (name, src)
        out[src] = "transparent" if m.group(1) == "nil" else "#" + m.group(1)[2:]
    return out


def load_web():
    ns = {}
    p = GEN_WEB / "webtheme_tokens.py"
    exec(compile(p.read_bytes().decode("utf-8"), str(p), "exec"), ns)
    return ns["TOKENS"]


# --- test 1: --check covers the JSON ---

def test_the_json_is_written_and_check_is_green_on_a_clean_tree():
    assert JSON_PATH.exists()
    assert run_gen(ROOT, "--check").returncode == 0


def test_check_fails_when_the_json_differs_from_the_generator_output(tmp_path):
    repo = scratch_repo(tmp_path)
    assert run_gen(repo, "--check").returncode == 0
    p = repo / "design" / "themes" / "web" / "pacenote-theme-tokens.v1.json"
    good = p.read_bytes()
    p.write_bytes(good.replace(b'"#FFD60A"', b'"#FFD60B"', 1))
    r = run_gen(repo, "--check")
    assert r.returncode == 1 and "pacenote-theme-tokens.v1.json" in r.stdout, r.stdout
    p.unlink()
    r = run_gen(repo, "--check")
    assert r.returncode == 1 and "pacenote-theme-tokens.v1.json" in r.stdout, r.stdout


# --- test 2: deterministic bytes ---

def test_the_json_bytes_are_deterministic_sorted_lf_and_ascii(tmp_path):
    repo = scratch_repo(tmp_path)
    p = repo / "design" / "themes" / "web" / "pacenote-theme-tokens.v1.json"
    first = p.read_bytes()
    p.unlink()
    assert run_gen(repo).returncode == 0
    assert p.read_bytes() == first == JSON_PATH.read_bytes()
    text = first.decode("ascii")
    assert "\r" not in text and text.endswith("}\n") and not text.endswith("\n\n")
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


# --- test 3: six themes, one key set ---

def test_six_themes_with_the_same_key_set_and_no_volya():
    d = doc()
    assert sorted(d["themes"]) == ["broadsheet", "classic", "roadbook"]
    sets = set()
    for style, modes in d["themes"].items():
        assert sorted(modes) == ["dark", "light"], style
        for mode, t in modes.items():
            assert sorted(t) == ["color", "font", "radius"], (style, mode)
            sets.add(json.dumps({g: sorted(t[g]) for g in t}, sort_keys=True))
    assert len(sets) == 1
    assert "volya" not in json.dumps(d).lower()


def test_header_fields():
    d = doc()
    assert d["schema"] == 1 and type(d["schema"]) is int
    assert d["version"] == (PKG / "VERSION").read_text().strip()
    lock = (PKG / "themes.lock").read_text()
    assert d["sourceSha256"] == re.search(r"source-sha256 ([0-9a-f]{64})", lock).group(1)


# --- test 5: the key snapshot never shrinks ---

def test_every_line_of_the_key_snapshot_is_still_in_the_json():
    have = {p for p, _ in leaves(doc())}
    want = [ln for ln in SNAPSHOT.read_text().splitlines() if ln]
    assert len(want) >= 255 and len(set(want)) == len(want)
    assert not [ln for ln in want if ln not in have]


def test_the_colour_names_are_the_approved_thirty():
    for style, modes in doc()["themes"].items():
        for mode, t in modes.items():
            assert sorted(t["color"]) == sorted(MAP), (style, mode)


# --- test 6: shape and values ---

def test_shape_colours_fonts_radii_spacing_and_no_weight():
    d = doc()
    shared = {m.group(1): m.group(2) for m in
              re.finditer(r"^\s*'([^']+)':\s*\"([^\"]*)\",?\s*$", (THEMES / "_shared.js").read_text(), re.M)}
    for style, modes in d["themes"].items():
        for mode, t in modes.items():
            for k, v in t["color"].items():
                assert v == "transparent" or re.fullmatch(r"#[0-9A-F]{6}", v), (style, mode, k, v)
            for role in ("display", "text", "mono"):
                f = t["font"][role]
                assert f["family"] and f["stack"] and f["stack"] == shared[f["family"]], (style, mode, role)
            assert type(t["font"]["uppercaseLabels"]) is bool
            for k, v in t["radius"].items():
                assert type(v) is int and v >= 0, (style, mode, k, v)
    assert d["spacing"] == {"1": 4, "2": 8, "3": 12, "4": 16, "5": 20, "6": 24}
    assert "weight" not in {k.lower() for k in all_keys(d)}


def test_fonts_caps_and_radii_per_style():
    d = doc()["themes"]
    cl = d["classic"]["light"]["font"]
    assert [cl[r]["family"] for r in ("display", "text", "mono")] == ["system-ui", "system-ui", "ui-monospace"]
    assert cl["uppercaseLabels"] is False
    rb = d["roadbook"]["dark"]["font"]
    assert (rb["display"]["family"], rb["text"]["family"], rb["mono"]["family"]) == ("Barlow Condensed", "Barlow", "JetBrains Mono")
    assert rb["uppercaseLabels"] is True and d["broadsheet"]["light"]["font"]["uppercaseLabels"] is False
    for mode in ("light", "dark"):
        assert d["classic"][mode]["radius"] == {"button": 7, "card": 14, "chip": 10, "field": 6}
        for style in ("roadbook", "broadsheet"):
            assert d[style][mode]["radius"] == {"button": 0, "card": 0, "chip": 0, "field": 0}


def test_stacks_equal_the_matching_web_css_font_variables():
    css = (GEN_WEB / "theme.css").read_text()
    for style, modes in doc()["themes"].items():
        for mode, t in modes.items():
            block = re.search(r'\[data-style="' + style + r'"\]\[data-theme="' + mode + r'"\](?:,\n[^{]*)? \{(.*?)\n\}', css, re.S).group(1)
            for role, var in (("display", "font-display"), ("text", "font-text"), ("mono", "font-mono")):
                assert f"--pn-{var}: {t['font'][role]['stack']};" in block, (style, mode, role)


# --- test 4 for the JSON: parity with the other outputs ---

def test_colours_equal_the_generated_swift():
    d = doc()["themes"]
    for style, names in SWIFT_NAMES.items():
        for mode, name in zip(("light", "dark"), names):
            sw = swift_colors(name)
            for pub, src in MAP.items():
                assert d[style][mode]["color"][pub] == sw[src], (style, mode, pub)


def test_colours_equal_the_generated_web_tokens():
    tokens, d = load_web(), doc()["themes"]
    for style in SWIFT_NAMES:
        for mode in ("light", "dark"):
            w = tokens[f"{style}/{mode}"]
            for pub, src in MAP.items():
                if src in ("focus", "actEdge") and style != "classic":
                    continue          # the web outputs have these for Classic only (task 4)
                want = w["accentEdge" if src == "actEdge" else src]
                assert d[style][mode]["color"][pub] == (want or "transparent"), (style, mode, pub)
            if style == "classic":
                r = d[style][mode]["radius"]
                assert (f"{r['card']}px", f"{r['button']}px", f"{r['field']}px", f"{r['chip']}px") == (w["r"], w["rb"], w["rf"], w["rChip"])


def test_colours_equal_the_web_css():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_web_theme
    css, d = (GEN_WEB / "theme.css").read_text(), doc()["themes"]
    for style in SWIFT_NAMES:
        for mode in ("light", "dark"):
            block = re.search(r'\[data-style="' + style + r'"\]\[data-theme="' + mode + r'"\](?:,\n[^{]*)? \{(.*?)\n\}', css, re.S).group(1)
            for pub, src in MAP.items():
                if src in ("focus", "actEdge") and style != "classic":
                    continue
                key = "accent-edge" if src == "actEdge" else gen_web_theme.kebab(src)
                m = re.search(r"--pn-" + re.escape(key) + r": ([^;]*);", block)
                assert m and d[style][mode]["color"][pub] == (m.group(1) or "transparent"), (style, mode, pub)


def test_uppercase_labels_equal_the_caps_of_the_generated_swift():
    d = doc()["themes"]
    for style, names in SWIFT_NAMES.items():
        for mode, name in zip(("light", "dark"), names):
            block = re.search(r"static let " + name + r" = PNTheme\((.*?)\n\s*border:", SWIFT.read_text(), re.S).group(1)
            caps = re.search(r"\bcaps: (true|false)", block).group(1) == "true"
            assert d[style][mode]["font"]["uppercaseLabels"] is caps, (style, mode)


def test_colours_equal_the_tips_css():
    css, d = TIPS.read_text(), doc()["themes"]
    for style in ("roadbook", "broadsheet"):
        for mode in ("light", "dark"):
            block = re.search(r'\[data-style="' + style + r'"\]\[data-theme="' + mode + r'"\]\{(.*?)\n\}', css, re.S).group(1)
            for pub, src in MAP.items():
                var = "--pn-" + re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), src)
                m = re.search(re.escape(var) + r":([^;]*);", block)
                assert m and d[style][mode]["color"][pub] == m.group(1), (style, mode, pub)
    # Classic: the shared roles the tips :root takes from _classic.js
    roles = {"bg": "background", "surface": "surface", "surface-2": "surfaceAlt", "text": "text", "text-2": "textSecondary",
             "text-3": "textTertiary", "accent": "link", "rec": "recording", "k-answer": "answer", "k-docs": "docs"}
    cl = re.search(r"BEGIN GENERATED CLASSIC.*?END GENERATED CLASSIC", css, re.S).group(0)
    light = re.search(r":root\{(.*?)\}", cl, re.S).group(1)
    dark = re.search(r':root\[data-theme="dark"\]\{(.*?)\}', cl, re.S).group(1)
    for mode, body in (("light", light), ("dark", dark)):
        for var, pub in roles.items():
            assert f"--{var}:{d['classic'][mode]['color'][pub]};" in body, (mode, var)


# --- test 10: no long dashes ---

def test_no_long_dash_in_the_json_and_the_snapshot():
    for p in (JSON_PATH, SNAPSHOT):
        assert chr(0x2014) not in p.read_text(encoding="utf-8"), p.name
