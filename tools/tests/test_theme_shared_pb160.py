"""PB-160 task 2: spacing and font stacks live in design/themes/_shared.js (spec 3.2, test 7 and the stack part of
test 6). One source: PN.Space, --space-1..6 in the GENERATED block of tokens.css and the web font stacks all come from it,
the lock covers it, and the hand-written copies are gone."""
import importlib.util
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_design_package import ROOT, THEMES, PKG, run_gen, scratch_repo  # noqa: E402

SWIFT = PKG / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift"
TIPS = ROOT / "app" / "Resources" / "tips" / "tokens.css"
SHARED = THEMES / "_shared.js"
BEGIN = "/* BEGIN GENERATED THEMES"
SCALE = (4, 8, 12, 16, 20, 24)


def web_module():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_web_theme
    return gen_web_theme


def load_gen():
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("gen_theme_under_test", ROOT / "scripts" / "gen-theme.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bump(repo, version="1.1.1"):
    (repo / "Packages" / "PacenoteDesign" / "VERSION").write_text(version + "\n")
    log = repo / "Packages" / "PacenoteDesign" / "CHANGELOG.md"
    log.write_text(log.read_text().replace("## 1.1.0", f"## {version}\n\n- test bump.\n\n## 1.1.0", 1))


def test_shared_source_holds_the_scale_and_every_stack():
    spec = web_module().parse_shared(SHARED.read_text())
    assert spec["SPACE"] == list(SCALE)
    stacks = spec["FONT_STACK"]
    assert stacks["system-ui"] == "-apple-system, system-ui, 'Helvetica Neue', Arial, sans-serif"
    assert stacks["ui-monospace"] == "ui-monospace, 'SF Mono', Menlo, monospace"
    assert stacks["Barlow Condensed"] == "'Barlow Condensed', 'Arial Narrow', sans-serif"
    assert set(stacks) >= {"Barlow", "Inter Tight", "JetBrains Mono", "IBM Plex Mono"}


def test_classic_fonts_in_the_web_source_are_the_system_faces():
    # task 4 moved the Classic fonts from CLB of _web.js to _classic.js (the one Classic)
    web = (THEMES / "_web.js").read_text()
    clb = re.search(r"const CLB = \{([^\n]*)\};", web).group(1)
    assert not re.search(r"\bf[DTM]\s*:", clb)
    classic = web_module().parse_js((THEMES / "_classic.js").read_text())
    for k in ("CLASSIC_L", "CLASSIC_D"):
        assert (classic[k]["fD"], classic[k]["fT"], classic[k]["fM"]) == ("system-ui", "system-ui", "ui-monospace"), k
    gen = (ROOT / "scripts" / "gen_web_theme.py").read_text()
    # the strip of the SYS stack and the Classic mono special case are gone
    assert 'replace("fD: SYS' not in gen and 'if style != "classic"' not in gen


def test_system_faces_map_to_the_system_face_in_swift():
    g = load_gen()
    assert g.SWIFT_FACE["system-ui"] == ".system" and g.SWIFT_FACE["ui-monospace"] == ".system"
    assert g.SWIFT_FACE["Barlow"] == ".barlow"


def test_spacing_and_stacks_have_one_source_in_the_outputs():
    swift, tips = SWIFT.read_text(), TIPS.read_text()
    assert re.search(r"extension PN \{\s*public enum Space \{", swift)
    for i, v in enumerate(SCALE, 1):
        assert f"public static let x{i}: CGFloat = {v}" in swift
    gen_block = tips[tips.index(BEGIN):]
    assert ":root{" in gen_block and all(f"--space-{i}:{v}px;" in gen_block for i, v in enumerate(SCALE, 1))
    css = (THEMES / "web" / "theme.css").read_text()
    stacks = web_module().parse_shared(SHARED.read_text())["FONT_STACK"]
    assert f"--pn-font-text: {stacks['system-ui']};" in css and f"--pn-font-mono: {stacks['ui-monospace']};" in css


def test_web_font_stacks_of_every_theme_are_the_stack_of_the_family_it_names():
    web = web_module()
    stacks = web.parse_shared(SHARED.read_text())["FONT_STACK"]
    c = web.parse_js((THEMES / "_themes.js").read_text())
    c.update(web.parse_js((THEMES / "_web.js").read_text()))
    web.merge_classic(c, web.parse_js((THEMES / "_classic.js").read_text()))   # as outputs() does (task 4)
    css = (THEMES / "web" / "theme.css").read_text()
    for (style, mode), key in web.PALETTES.items():
        block = css[css.index(f'[data-style="{style}"][data-theme="{mode}"]'):]
        block = block[:block.index("}")]
        for role, var in (("fD", "display"), ("fT", "text"), ("fM", "mono")):
            want = stacks[c[key][role].split(",")[0].strip()]
            assert f"--pn-font-{var}: {want};" in block, (style, mode, role)
    assert c["clL"]["fD"] == c["clL"]["fT"] == "system-ui" and c["clD"]["fM"] == "ui-monospace"


def test_the_hand_written_copies_are_gone():
    assert "enum Space" not in (PKG / "Sources" / "PacenoteDesign" / "PacenoteTheme.swift").read_text()
    assert "--space-" not in TIPS.read_text().split(BEGIN)[0]


def test_shared_source_is_in_the_lock(tmp_path):
    repo = scratch_repo(tmp_path)
    p = repo / "design" / "themes" / "_shared.js"
    p.write_text(p.read_text().replace("[4, 8, 12, 16, 20, 24]", "[4, 8, 12, 16, 20, 28]", 1))
    r = run_gen(repo)
    assert r.returncode == 2 and "bump" in r.stdout, r.stdout + r.stderr


def test_a_changed_scale_or_stack_regenerates_every_output(tmp_path):
    repo = scratch_repo(tmp_path)
    p = repo / "design" / "themes" / "_shared.js"
    p.write_text(p.read_text().replace("[4, 8, 12, 16, 20, 24]", "[4, 8, 12, 16, 20, 28]", 1)
                 .replace("'SF Mono', Menlo, monospace", "'SF Mono', Menlo, Consolas, monospace", 1))
    bump(repo)
    r = run_gen(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "x6: CGFloat = 28" in (repo / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift").read_text()
    assert "--space-6:28px;" in (repo / "app/Resources/tips/tokens.css").read_text()
    assert "Menlo, Consolas, monospace" in (repo / "design/themes/web/theme.css").read_text()
    assert run_gen(repo, "--check").returncode == 0


def test_check_fails_on_a_hand_edit_of_the_spacing_outputs(tmp_path):
    repo = scratch_repo(tmp_path)
    edits = (("Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift", "x1: CGFloat = 4", "x1: CGFloat = 5"),
             ("app/Resources/tips/tokens.css", "--space-1:4px;", "--space-1:5px;"))
    for rel, old, new in edits:
        p = repo / rel
        good = p.read_text()
        assert old in good, rel
        p.write_text(good.replace(old, new, 1))
        r = run_gen(repo, "--check")
        assert r.returncode == 1 and Path(rel).name in r.stdout, (rel, r.stdout)
        p.write_text(good)
    assert run_gen(repo, "--check").returncode == 0
