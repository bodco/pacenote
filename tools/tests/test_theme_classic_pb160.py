"""PB-160 task 3: design/themes/_classic.js feeds the app (spec 3.4, decision 1, test 4 app side).
The generated Swift Classic and the generated tips `:root` shared-role variables equal the task 1 fixtures on every
token, `--check` fails on a hand edit of either new block, and `_classic.js` is in the lock."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_design_package import ROOT, THEMES, PKG, run_gen, scratch_repo  # noqa: E402
from test_theme_shared_pb160 import bump  # noqa: E402

FIX = ROOT / "tools" / "tests" / "fixtures" / "pb160"
SWIFT = PKG / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift"
TIPS = ROOT / "app" / "Resources" / "tips" / "tokens.css"
BEGIN_CLASSIC = "/* BEGIN GENERATED CLASSIC"
END_CLASSIC = "/* END GENERATED CLASSIC */"
BEGIN_THEMES = "/* BEGIN GENERATED THEMES"
# the tips variables that name a shared role (spec 3.4); everything else in :root stays hand-written
SHARED_VARS = ("bg", "surface", "surface-2", "text", "text-2", "text-3", "accent", "rec", "k-answer", "k-docs")


def read(p):
    return Path(p).read_bytes().decode("utf-8")


# --- Swift: PNTheme.classic(dark:) of the fixture against the generated one, field by field ---

def split_top(s):
    """split on commas that are not inside parentheses"""
    out, depth, cur = [], 0, ""
    for ch in s:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return out


def resolve(expr, dark):
    """the value of one init argument with p(light, dark) and `d ? a : b` resolved for the mode"""
    e = expr.strip()
    m = re.fullmatch(r"d \? (\S+) : (\S+)", e)
    if m:
        return m.group(1 if dark else 2)
    while True:
        m = re.search(r"\bp\(([^(),]+),\s*([^(),]+)\)", e)
        if not m:
            return re.sub(r"\s+", " ", e)
        e = e[:m.start()] + m.group(2 if dark else 1).strip() + e[m.end():]


def init_args(text, start):
    """{field: raw expr} of the PNTheme( ... ) call that begins at text[start:]"""
    i = text.index("PNTheme(", start) + len("PNTheme(")
    depth, j = 1, i
    while depth:
        depth += {"(": 1, ")": -1}.get(text[j], 0)
        j += 1
    body = re.sub(r"//[^\n]*", "", text[i:j - 1])
    args = {}
    for part in split_top(body):
        k, v = part.split(":", 1)
        args[k.strip()] = v.strip()
    return args


def fixture_classic(dark):
    fx = read(FIX / "PNTheme.classic.swift.txt")
    args = init_args(fx, fx.index("return PNTheme("))
    args["dark"] = "true" if dark else "false"          # the fixture passes its `d` parameter here
    return {k: resolve(v, dark) for k, v in args.items()}


def generated_classic(dark):
    sw = read(SWIFT)
    name = "classicDark" if dark else "classicLight"
    i = sw.index(f"static let {name} = PNTheme(")
    return {k: resolve(v, dark) for k, v in init_args(sw, i).items()}


def test_generated_swift_classic_equals_the_frozen_fixture_on_every_field():
    for dark in (False, True):
        want, got = fixture_classic(dark), generated_classic(dark)
        assert len(want) > 50, "the fixture parse found too few fields"
        assert got == want, {k: (want.get(k), got.get(k)) for k in set(want) | set(got) if want.get(k) != got.get(k)}


def test_the_hand_written_swift_classic_is_gone():
    swift = read(PKG / "Sources" / "PacenoteDesign" / "PNTheme.swift")
    assert "func classic(dark" not in swift and "static let classicLight" not in swift and "static let classicDark" not in swift
    assert "case (.classic, false): return .classicLight" in swift      # the caller stays as it was


# --- tips tokens.css: the shared-role variables of :root, light and both dark blocks ---

def css_blocks(text):
    """{'light', 'media-dark', 'attr-dark'} -> {var name: value} of the three :root forms in text"""
    def vars_of(body):
        return dict(re.findall(r"--([\w-]+):\s*([^;]+?)\s*;", re.sub(r"/\*.*?\*/", "", body, flags=re.S)))

    def body_after(marker):
        i = text.index(marker)
        j = text.index("{", i) + 1
        return text[j:text.index("}", j)]
    return {"light": vars_of(body_after(":root{")),
            "media-dark": vars_of(body_after(':root:not([data-theme="light"])')),
            "attr-dark": vars_of(body_after(':root[data-theme="dark"]'))}


def hand_part(tips):
    return tips[:tips.index(BEGIN_CLASSIC)]


def classic_part(tips):
    return tips[tips.index(BEGIN_CLASSIC):tips.index(END_CLASSIC) + len(END_CLASSIC)]


def test_tips_shared_roles_are_generated_and_equal_the_frozen_root():
    # --space-1..6 were hand-written in the fixture's :root and are generated since task 2 (test_theme_shared_pb160)
    want = {m: {k: v for k, v in d.items() if not k.startswith("space-")}
            for m, d in css_blocks(read(FIX / "tips-root.css.txt")).items()}
    tips = read(TIPS)
    got = css_blocks(classic_part(tips))
    hand = css_blocks(hand_part(tips))
    for mode in ("light", "media-dark", "attr-dark"):
        assert set(got[mode]) == set(SHARED_VARS), (mode, sorted(got[mode]))
        for name in SHARED_VARS:
            assert got[mode][name] == want[mode][name], (mode, name)
        # nothing else changed: hand-written + generated gives back every variable of the fixture, once
        assert not set(hand[mode]) & set(SHARED_VARS), (mode, "a shared role is still hand-written")
        assert {**hand[mode], **got[mode]} == want[mode], mode


def test_the_hand_written_tips_root_has_no_shared_role_variable():
    hand = hand_part(read(TIPS))
    for name in SHARED_VARS:
        assert not re.search(r"--" + re.escape(name) + r":", hand), name


def test_classic_block_sits_before_the_themes_block():
    # :root[data-theme="dark"] and [data-style][data-theme] have the same specificity: the later one wins, so the
    # Classic block must not come after the themes block (it would override Roadbook and Broadsheet dark)
    tips = read(TIPS)
    assert tips.index(END_CLASSIC) < tips.index(BEGIN_THEMES)
    assert tips.count(BEGIN_CLASSIC) == 1 and tips.count(END_CLASSIC) == 1


def test_tips_dark_blocks_keep_their_cascade_order():
    block = classic_part(read(TIPS))
    assert block.index(":root{") < block.index("prefers-color-scheme: dark") < block.index(':root[data-theme="dark"]')


# --- the source and the lock ---

def test_classic_source_exists_and_holds_every_published_token():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_web_theme
    src = (THEMES / "_classic.js").read_text()
    c = gen_web_theme.parse_js(src)
    assert "CLASSIC_L" in c and "CLASSIC_D" in c
    published = ("bg surface surface2 frame ink ink2 ink3 rule ruleStrong field focus accent onAccent actEdge link hlBg hlFg "
                 "markBg markFg markDot ready readyText notready notreadyText nrBg rec recText answer docs edge "
                 "fD fT fM caps rButton rCard rChip rField").split()
    for k in published:
        assert k in c["CLASSIC_L"] and k in c["CLASSIC_D"], k
    assert (c["CLASSIC_L"]["fD"], c["CLASSIC_L"]["fT"], c["CLASSIC_L"]["fM"]) == ("system-ui", "system-ui", "ui-monospace")
    assert (c["CLASSIC_L"]["rButton"], c["CLASSIC_L"]["rCard"], c["CLASSIC_L"]["rChip"], c["CLASSIC_L"]["rField"]) == (7, 14, 10, 6)
    assert chr(0x2014) not in src


def test_classic_source_is_in_the_lock(tmp_path):
    repo = scratch_repo(tmp_path)
    p = repo / "design" / "themes" / "_classic.js"
    p.write_text(p.read_text().replace("#F5F5F7", "#F5F5F8", 1))
    r = run_gen(repo)
    assert r.returncode == 2 and "bump" in r.stdout, r.stdout + r.stderr


def test_a_changed_classic_value_regenerates_swift_and_tips(tmp_path):
    repo = scratch_repo(tmp_path)
    p = repo / "design" / "themes" / "_classic.js"
    src = p.read_text()
    assert "rButton: 7" in src and "bg: '#1E1E20'" in src
    p.write_text(src.replace("bg: '#1E1E20'", "bg: '#1E1E21'", 1).replace("rButton: 7", "rButton: 9"))
    bump(repo)
    r = run_gen(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    swift = (repo / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift").read_text()
    dark = swift[swift.index("static let classicDark"):]
    assert "bg: 0x1E1E21" in dark and "radiusButton: 9" in dark
    tips = (repo / "app/Resources/tips/tokens.css").read_text()
    assert "--bg:#1E1E21;" in classic_part(tips)
    assert run_gen(repo, "--check").returncode == 0


def test_check_fails_on_a_hand_edit_of_the_classic_blocks(tmp_path):
    repo = scratch_repo(tmp_path)
    swift = "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift"
    sw = (repo / swift).read_text()
    i = sw.index("static let classicLight")
    tips = (repo / "app/Resources/tips/tokens.css").read_text()
    j = tips.index(BEGIN_CLASSIC)
    edits = ((swift, sw, sw[:i] + sw[i:].replace("rec: 0xFF3B30", "rec: 0xFF3B31", 1)),
             ("app/Resources/tips/tokens.css", tips, tips[:j] + tips[j:].replace("--rec:#FF3B30;", "--rec:#FF3B31;", 1)))
    for rel, good, bad in edits:
        assert bad != good, rel
        (repo / rel).write_text(bad)
        r = run_gen(repo, "--check")
        assert r.returncode == 1 and Path(rel).name in r.stdout, (rel, r.stdout)
        (repo / rel).write_text(good)
    assert run_gen(repo, "--check").returncode == 0


def test_the_web_outputs_do_not_move_in_this_task():
    # task 4 moves web Classic to _classic.js; until then the console files equal the task 1 fixtures byte for byte
    assert read(THEMES / "web" / "theme.css") == read(FIX / "web-theme.css.txt")
    assert read(THEMES / "web" / "webtheme_tokens.py") == read(FIX / "web-webtheme_tokens.py.txt")
