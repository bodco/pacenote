"""PB-160 task 4: the web Classic comes from design/themes/_classic.js (spec 3.4, decision 1, test 4 web side).
The diff of the generated web outputs (web/theme.css, webtheme_tokens.py) to the task 1 fixtures is exactly the 11 colours
and 2 radii of 3.4, the added focus, accentEdge and chip radius, the values derived from them (cardBg follows surface2:
ansBg and ctaBg; the email bg, ink2, surface2, codeBg), and nothing else. Roadbook and Broadsheet stay byte for byte."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_design_package import ROOT  # noqa: E402

FIX = ROOT / "tools" / "tests" / "fixtures" / "pb160"
WEB = ROOT / "design" / "themes" / "web"
WEBJS = ROOT / "design" / "themes" / "_web.js"
PUBLISHED = ("bg", "surface", "surface2", "frame", "ink", "ink2", "ink3", "rule", "ruleStrong", "field", "accent",
             "onAccent", "link", "markBg", "markFg", "markDot", "hlBg", "hlFg", "ready", "readyText", "notready",
             "notreadyText", "nrBg", "rec", "recText", "answer", "docs", "edge", "fD", "fT", "fM", "caps")


def load(path):
    ns = {}
    exec(compile(Path(path).read_bytes().decode("utf-8"), str(path), "exec"), ns)
    return ns["TOKENS"], ns["MAIL"]


# what moves (spec 3.4). key: (before, after); before None = the key is new
TOKENS_LIGHT = {"bg": ("#FFFFFF", "#F5F5F7"), "surface2": ("#F5F5F7", "#EEEEF1"), "ink2": ("#48484A", "#3A3A3C"),
                "rec": ("#D70015", "#FF3B30"), "answer": ("#0A6CFF", "#0058B0"), "docs": ("#6B3FD1", "#7D3C9E"),
                "r": ("12px", "14px"), "rb": ("8px", "7px"),
                "ansBg": ("#F5F5F7", "#EEEEF1"), "ctaBg": ("#F5F5F7", "#EEEEF1"),       # derived from surface2
                "focus": (None, "#FFFFFF"), "accentEdge": (None, "#0A6CFF"), "rChip": (None, "10px")}
TOKENS_DARK = {"surface": ("#1E1E20", "#2C2C2E"), "surface2": ("#2C2C2E", "#3A3A3C"), "ready": ("#15803D", "#4CD964"),
               "answer": ("#4D9DFF", "#64B5FF"), "docs": ("#6B3FD1", "#D29BF5"),
               "r": ("12px", "14px"), "rb": ("8px", "7px"),
               "ansBg": ("#2C2C2E", "#3A3A3C"), "ctaBg": ("#2C2C2E", "#3A3A3C"),
               "focus": (None, "#2C2C2E"), "accentEdge": (None, "#0A6CFF"), "rChip": (None, "10px")}
MAIL_LIGHT = {"bg": ("#FFFFFF", "#F5F5F7"), "ink2": ("#48484A", "#3A3A3C"), "surface2": ("#F5F5F7", "#EEEEF1"),
              "codeBg": ("#F5F5F7", "#EEEEF1")}
MAIL_DARK = {"surface2": ("#2C2C2E", "#3A3A3C"), "codeBg": ("#2C2C2E", "#3A3A3C")}


def apply(old, moves):
    new = dict(old)
    for k, (before, after) in moves.items():
        assert old.get(k) == before, (k, old.get(k), before)
        new[k] = after
    return new


def test_token_and_mail_diff_to_the_fixture_is_exactly_the_spec_list():
    old_t, old_m = load(FIX / "web-webtheme_tokens.py.txt")
    new_t, new_m = load(WEB / "webtheme_tokens.py")
    assert set(old_t) == set(new_t)
    want_t = {k: dict(v) for k, v in old_t.items()}
    want_t["classic/light"] = apply(old_t["classic/light"], TOKENS_LIGHT)
    want_t["classic/dark"] = apply(old_t["classic/dark"], TOKENS_DARK)
    want_m = {k: dict(v) for k, v in old_m.items()}
    want_m["classic/light"] = apply(old_m["classic/light"], MAIL_LIGHT)
    want_m["classic/dark"] = apply(old_m["classic/dark"], MAIL_DARK)
    assert new_t == want_t
    assert new_m == want_m


BLOCK = re.compile(r"(\[data-style=[^{]*?)\{((?:[^{}]|\{[^{}]*\})*?)\}\n?")


def kebab(k):
    return re.sub(r"([A-Z0-9]+)", lambda m: "-" + m.group(1).lower(), k)


def test_theme_css_diff_to_the_fixture_is_exactly_the_same_list():
    old, new = (FIX / "web-theme.css.txt").read_bytes().decode(), (WEB / "theme.css").read_bytes().decode()
    ob = [(re.sub(r"\s+", " ", m.group(1)).strip(), m.group(2)) for m in BLOCK.finditer(old)]
    nb = [(re.sub(r"\s+", " ", m.group(1)).strip(), m.group(2)) for m in BLOCK.finditer(new)]
    # 3 styles x (light with auto, dark, auto inside the dark media query)
    assert len(ob) == len(nb) == 9 and [s for s, _ in ob] == [s for s, _ in nb]
    changed = 0
    for (sel, o), (_, n) in zip(ob, nb):
        if 'data-style="classic"' not in sel:
            assert o == n, sel
            continue
        ov = dict(re.findall(r"--pn-([\w-]+):\s*([^;]+);", o))
        nv = dict(re.findall(r"--pn-([\w-]+):\s*([^;]+);", n))
        # only the light block names data-theme="light"; the dark block and the auto block of the media query hold dark
        moves = TOKENS_LIGHT if 'data-theme="light"' in sel else TOKENS_DARK
        want = dict(ov)
        for k, (_, after) in moves.items():
            want[kebab(k)] = after
        assert nv == want, sel
        changed += 1
    assert changed == 3
    # everything outside the blocks (font faces, keyframes) is untouched
    assert BLOCK.sub("", old) == BLOCK.sub("", new)


def test_published_classic_keys_left_the_web_source_and_come_from_classic_js():
    web = WEBJS.read_text(encoding="utf-8")
    cl = re.search(r"const clL = .*?\n", web).group(0) + re.search(r"const clD = .*?\n", web).group(0)
    for k in PUBLISHED:
        assert not re.search(r"\b" + k + r"\s*:", cl), f"{k} is still defined in clL or clD of _web.js"
    for k in ("nrPad", "p1", "p2", "p3"):        # web-only Classic tokens stay
        assert re.search(r"\b" + k + r"\s*:", cl), k
    gen = (ROOT / "scripts" / "gen_web_theme.py").read_text(encoding="utf-8")
    assert "_classic.js" in gen


def test_boards_merge_the_same_classic_keys_as_the_generator():
    # the canvas boards run _web.js as JS: its CLK list must be the generator's CLASSIC_KEYS, and the Classic radii
    # of wt() come from the merged rCard, rButton, rField (WX.cl no longer has r, rb, rf)
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_web_theme
    web = WEBJS.read_text(encoding="utf-8")
    clk = re.search(r"const CLK = \[([^\]]*)\];", web).group(1)
    assert tuple(re.findall(r"'(\w+)'", clk)) == gen_web_theme.CLASSIC_KEYS
    assert "CLASSIC_L[k]" in web and "CLASSIC_D[k]" in web
    assert "base.rCard" in web and "base.rButton" in web and "base.rField" in web


def test_a_change_in_classic_js_moves_the_web_output():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_web_theme
    t = ROOT / "design" / "themes"
    args = [(t / n).read_text(encoding="utf-8") for n in ("_themes.js", "_web.js", "_shared.js", "_classic.js")]
    base = gen_web_theme.outputs(*args)
    args[3] = args[3].replace("rec: '#FF3B30'", "rec: '#FF3B31'")
    changed = gen_web_theme.outputs(*args)
    assert base != changed
    assert "#FF3B31" in changed[gen_web_theme.PY_OUT] and "#FF3B31" not in base[gen_web_theme.PY_OUT]
