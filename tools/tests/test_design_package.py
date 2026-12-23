"""PB-144: the theme source is in git, one generator builds the app, the tips window and the web console from it, the
themes and the shared components ship as a versioned Swift package, a new theme needs a version bump, the board
generator reads the same source."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).absolute().parents[2]
THEMES = ROOT / "design" / "themes"
PKG = ROOT / "Packages" / "PacenoteDesign"
PKG_SRC = PKG / "Sources" / "PacenoteDesign"
APP_SRC = ROOT / "app" / "Sources" / "LiveTips"
GEN = ROOT / "scripts" / "gen-theme.py"
PUBLIC_HOSTS = {"fonts.googleapis.com", "fonts.gstatic.com", "github.com", "www.w3.org", "semver.org"}

# what the generator reads and writes, relative to the repo (copied into a scratch repo for the drift and bump tests)
GEN_FILES = ["scripts/gen-theme.py", "scripts/gen_web_theme.py", "design/themes/_themes.js",
             "design/themes/themes.volya.js", "design/themes/themes.daybook.js", "design/themes/_web.js", "design/themes/_shared.js", "design/themes/_classic.js",
             "design/themes/web/theme.css", "design/themes/web/pacenote-theme-tokens.v1.json",
             "design/themes/web/webtheme_tokens.py", "Packages/PacenoteDesign/VERSION",
             "Packages/PacenoteDesign/themes.lock", "Packages/PacenoteDesign/CHANGELOG.md",
             "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift", "app/Resources/tips/tokens.css"]


def scratch_repo(tmp_path):
    for rel in GEN_FILES:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    return tmp_path


def run_gen(repo, *args):
    return subprocess.run([sys.executable, str(repo / "scripts" / "gen-theme.py"), *args], capture_output=True, text=True)


# --- acceptance 1: the source is in the repo, every style in Light and Dark ---

def test_theme_source_is_in_the_repo_with_every_style_light_and_dark():
    src = "".join((THEMES / n).read_text() for n in ("_themes.js", "themes.volya.js", "themes.daybook.js", "_web.js"))
    for const in ("rbL", "rbD", "bsL", "bsD", "vlL", "vlD", "clL", "clD"):
        assert re.search(r"const " + const + r" = Object\.assign", src), const


def test_generators_read_only_the_repo_source():
    for f in (GEN, ROOT / "scripts" / "gen_web_theme.py", ROOT / "design" / "boards" / "build.py"):
        s = f.read_text()
        assert "redesign-src" not in s and "/home/" not in s, f.name


# --- acceptance 2: one generator, a check that fails on drift ---

def test_generated_files_are_up_to_date():
    r = run_gen(ROOT, "--check")
    assert r.returncode == 0, r.stdout + r.stderr


def _flip_last_hex_digit(s):
    """the same text with the last hex digit of the last 64-digit hash changed (the lock's JSON hash)"""
    m = list(re.finditer(r"[0-9a-f]{64}", s))[-1]
    last = s[m.end() - 1]
    return s[:m.end() - 1] + ("0" if last != "0" else "1") + s[m.end():]


def _drift_tokens_css(s):
    """a change inside the GENERATED block (text outside it is carried over and is not drift)"""
    begin = s.index("GENERATED")
    i = s.index("#", begin)
    return s[:i + 1] + ("0" if s[i + 1] != "0" else "1") + s[i + 2:]


DRIFTS = {
    "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift": lambda s: s.replace("0xFFD60A", "0xFFD60B", 1),
    "design/themes/web/theme.css": lambda s: s.replace("#FFD60A", "#FFD60B", 1),
    "design/themes/web/webtheme_tokens.py": lambda s: s.replace('"#1C1A17"', '"#1C1A18"', 1),
    "design/themes/web/pacenote-theme-tokens.v1.json": lambda s: s.replace('"#1C1A17"', '"#1C1A18"', 1),
    "app/Resources/tips/tokens.css": _drift_tokens_css,
    "Packages/PacenoteDesign/themes.lock": _flip_last_hex_digit,
}


def test_check_fails_when_any_generated_file_drifts(tmp_path):
    repo = scratch_repo(tmp_path)
    assert run_gen(repo, "--check").returncode == 0
    for rel, drift in DRIFTS.items():
        p = repo / rel
        good = p.read_text()
        bad = drift(good)
        assert bad != good, rel
        p.write_text(bad)
        r = run_gen(repo, "--check")
        assert r.returncode == 1 and rel in r.stdout, (rel, r.stdout)
        p.write_text(good)
    assert run_gen(repo, "--check").returncode == 0


def test_web_console_theme_comes_from_the_same_source():
    css = (THEMES / "web" / "theme.css").read_text()
    py = (THEMES / "web" / "webtheme_tokens.py").read_text()
    for style in ("classic", "roadbook", "broadsheet"):
        for mode in ("light", "dark"):
            assert f'[data-style="{style}"][data-theme="{mode}"]' in css
            assert f'"{style}/{mode}"' in py
    # the Roadbook Dark ground of the app tokens is the ground of the web theme
    assert "bg: 0x1C1A17" in (PKG_SRC / "PNTheme+Tokens.swift").read_text()
    assert '"bg": "#1C1A17"' in py


# --- acceptance 3: a local package with a version, a changelog, the app depends by path ---

def test_package_has_a_version_and_a_changelog_section():
    version = (PKG / "VERSION").read_text().strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert re.search(r"^## " + re.escape(version) + r"$", (PKG / "CHANGELOG.md").read_text(), re.M)
    assert (PKG / "themes.lock").read_text().startswith(f"version {version}\n")
    manifest = (PKG / "Package.swift").read_text()
    assert '.library(name: "PacenoteDesign"' in manifest


def test_app_depends_on_the_package_by_path_and_has_no_copy_of_the_themes():
    manifest = (ROOT / "app" / "Package.swift").read_text()
    assert '.package(path: "../Packages/PacenoteDesign")' in manifest
    assert '.product(name: "PacenoteDesign", package: "PacenoteDesign")' in manifest
    assert "@_exported import PacenoteDesign" in (APP_SRC / "main.swift").read_text()
    for f in APP_SRC.rglob("*.swift"):
        s = f.read_text()
        assert not re.search(r"\bstruct PNTheme\b|static let \w+ = PNTheme\(|enum PNStyle\b|struct PNPrimaryButtonStyle\b"
                             r"|struct RouteMark\b|struct PNBadge\b|struct LTCard\b|static let markD\b", s), f.name


def test_package_holds_the_generic_components():
    s = "".join(p.read_text() for p in PKG_SRC.glob("*.swift"))
    for decl in ("public struct PNTheme", "public enum PNStyle", "public struct PNPrimaryButtonStyle",
                 "public struct PNSecondaryButtonStyle", "public struct PNTertiaryButtonStyle", "public struct PNHeroButtonStyle",
                 "public struct PNBadge", "public struct LTCard", "public struct IconTile", "public struct WindowHeader",
                 "public struct PNTextRole", "public struct RouteMark", "public struct PacenoteSymbol", "public enum Brand"):
        assert decl in s, decl
    # the package does not depend on the app
    assert "LiveTipsCore" not in s and "SheetShots" not in s and "L(\"" not in s


# --- acceptance 4: a new theme only with a version bump ---

def test_changed_source_needs_a_version_bump(tmp_path):
    repo = scratch_repo(tmp_path)
    themes = repo / "design" / "themes" / "_themes.js"
    themes.write_text(themes.read_text().replace("bg:'#1C1A17'", "bg:'#1C1A18'", 1))
    r = run_gen(repo)
    assert r.returncode == 2 and "bump" in r.stdout, r.stdout + r.stderr
    assert "bg: 0x1C1A17" in (repo / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift").read_text()
    (repo / "Packages" / "PacenoteDesign" / "VERSION").write_text("1.0.1\n")
    # a bumped version without its CHANGELOG section is refused as well
    r = run_gen(repo)
    assert r.returncode == 2 and "## 1.0.1" in r.stdout, r.stdout + r.stderr
    assert "bg: 0x1C1A17" in (repo / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift").read_text()
    log = repo / "Packages" / "PacenoteDesign" / "CHANGELOG.md"
    log.write_text(log.read_text().replace("## 1.0.0", "## 1.0.1\n\n- Roadbook Dark ground.\n\n## 1.0.0", 1))
    r = run_gen(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "bg: 0x1C1A18" in (repo / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift").read_text()
    assert (repo / "Packages" / "PacenoteDesign" / "themes.lock").read_text().startswith("version 1.0.1\n")
    assert run_gen(repo, "--check").returncode == 0


@pytest.mark.parametrize("lock", [None, "<<<<<<< HEAD\nversion 1.0.0\n=======\nversion 1.0.1\n>>>>>>> other\n"])
def test_missing_or_unreadable_lock_stops_the_generator(tmp_path, lock):
    repo = scratch_repo(tmp_path)
    p = repo / "Packages" / "PacenoteDesign" / "themes.lock"
    if lock is None:
        p.unlink()
    else:
        p.write_text(lock)
    themes = repo / "design" / "themes" / "_themes.js"
    themes.write_text(themes.read_text().replace("bg:'#1C1A17'", "bg:'#1C1A18'", 1))
    r = run_gen(repo)
    assert r.returncode == 2 and "themes.lock" in r.stdout, r.stdout + r.stderr
    assert "bg: 0x1C1A17" in (repo / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift").read_text()
    assert (p.read_text() == lock) if lock is not None else not p.exists()


# --- acceptance 5: the board generator embeds the same source ---

def test_board_generator_embeds_the_repo_theme_source(tmp_path):
    src = tmp_path / "boards"
    src.mkdir()
    # a decoy _web.js next to the board sources must lose to the repo's; a piece only in --src still comes from there
    (src / "_web.js").write_text("const DECOY_WEB_THEME = 1;\n")
    (src / "_probe.part.html").write_text("<i>probe part</i>\n")
    (src / "XX-Probe.src.html").write_text("<!--meta Probe 100 80-->\n<div>{{w.t.ink}}</div>\n%%INCLUDE(_probe.part.html)%%\n"
                                            "<!--script-->\n%%INCLUDE(_web.js)%%\nconst rows = [];\nreturn { rows };\n")
    r = subprocess.run([sys.executable, str(ROOT / "design" / "boards" / "build.py"), "--src", str(src), "--out",
                        str(tmp_path / "out"), "XX-Probe"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    out = (tmp_path / "out" / "XX-Probe.dc.html").read_text()
    assert (THEMES / "_themes.js").read_text() in out
    assert (THEMES / "_web.js").read_text() in out and "DECOY_WEB_THEME" not in out
    # the web Classic reads its published values from _classic.js (PB-160 task 4): it comes in right before _web.js
    assert (THEMES / "_classic.js").read_text() + (THEMES / "_web.js").read_text() in out
    assert "<i>probe part</i>" in out


# --- acceptance 6: docs EN and UK ---

def test_docs_describe_the_package_in_english_and_ukrainian():
    dev = (ROOT / "DEVELOPMENT.md").read_text()
    assert "## Design package and themes" in dev and "design-vMAJOR.MINOR.PATCH" in dev
    en, uk = (PKG / "README.md").read_text(), (PKG / "README.uk.md").read_text()
    for s in (en, uk):
        assert "design-vMAJOR.MINOR.PATCH" in s and "git subtree split --prefix Packages/PacenoteDesign" in s
        assert "PNFonts.directories" in s
    assert "## Версії і теги" in uk


def test_package_and_theme_files_stay_neutral():
    # the files in git only: ignored caches (.build, .pytest_cache, __pycache__) may hold machine paths
    tracked = subprocess.run(["git", "ls-files", "Packages/PacenoteDesign", "design/themes", "design/boards/build.py"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    files = [ROOT / rel for rel in tracked]
    assert len(files) > 10, tracked
    for f in files:
        s = f.read_text(errors="ignore").lower()
        assert "bodco" not in s and chr(0x2014) not in s, f.name     # no host name, no long dash
        # no machine-specific path and no address or host beyond the public ones the files need
        assert "/users/" not in s and "/home/" not in s, f.name
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", s), f.name
        hosts = set(re.findall(r"https?://([\w.-]+)", s)) - PUBLIC_HOSTS
        assert not hosts, (f.name, hosts)
