"""PB-160 task 6 (spec 4.7, tests 8 and 9): themes.lock also records the SHA-256 of the generated JSON, and the generator
stops when the JSON changes under an unchanged VERSION. The old lock form (two lines, as on main) is still read as a base."""
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_design_package import PKG, ROOT, run_gen, scratch_repo  # noqa: E402

JSON_REL = "design/themes/web/pacenote-theme-tokens.v1.json"
LOCK_REL = "Packages/PacenoteDesign/themes.lock"
SWIFT_REL = "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift"
LOCK_RE = r"version (\S+)\nsource-sha256 ([0-9a-f]{64})\njson-sha256 ([0-9a-f]{64})\n"


def json_sha(repo):
    return hashlib.sha256((repo / JSON_REL).read_bytes()).hexdigest()


def old_form(lock):
    return "".join(lock.splitlines(True)[:2])


def change_rule(repo):
    """a changed default of NEW_DEFAULTS that reaches the JSON (the card radius of Roadbook and Broadsheet)"""
    g = repo / "scripts" / "gen-theme.py"
    s = g.read_text()
    assert '"rCard": 0' in s
    g.write_text(s.replace('"rCard": 0', '"rCard": 2', 1))


def test_lock_records_the_json_hash():
    lock = (ROOT / LOCK_REL).read_text()
    m = re.fullmatch(LOCK_RE, lock)
    assert m, lock
    assert m.group(1) == (PKG / "VERSION").read_text().strip()
    raw = (ROOT / JSON_REL).read_bytes().replace(b"\r\n", b"\n")  # a CRLF checkout (autocrlf) hashes as the generator's LF
    assert m.group(3) == hashlib.sha256(raw).hexdigest()


def test_changed_default_stops_the_generator_under_the_old_version(tmp_path):
    repo = scratch_repo(tmp_path)
    assert run_gen(repo, "--check").returncode == 0
    change_rule(repo)
    before = {r: (repo / r).read_bytes() for r in (JSON_REL, LOCK_REL, SWIFT_REL)}
    r = run_gen(repo)
    assert r.returncode == 2 and "bump" in r.stdout and "json" in r.stdout.lower(), r.stdout + r.stderr
    assert {k: (repo / k).read_bytes() for k in before} == before  # nothing was written
    # a bumped version with its section lets the same rule change through, and the lock follows the new JSON
    (repo / "Packages/PacenoteDesign/VERSION").write_text("1.1.1\n")
    log = repo / "Packages/PacenoteDesign/CHANGELOG.md"
    log.write_text(log.read_text().replace("## 1.1.0", "## 1.1.1\n\n- Card radius default.\n\n## 1.1.0", 1))
    r = run_gen(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    m = re.fullmatch(LOCK_RE, (repo / LOCK_REL).read_text())
    assert m and m.group(1) == "1.1.1" and m.group(3) == json_sha(repo)
    assert run_gen(repo, "--check").returncode == 0


def test_old_lock_form_of_main_is_a_base_and_is_upgraded(tmp_path):
    """main's lock then: two lines, version 1.0.0, while VERSION says a newer one"""
    repo = scratch_repo(tmp_path)
    lock = repo / LOCK_REL
    now = (repo / "Packages/PacenoteDesign/VERSION").read_text().strip()
    lock.write_text(old_form(lock.read_text()).replace("version " + now, "version 1.0.0", 1))
    assert run_gen(repo, "--check").returncode == 1  # the lock is stale, not unreadable
    r = run_gen(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    m = re.fullmatch(LOCK_RE, lock.read_text())
    assert m and m.group(1) == now and m.group(3) == json_sha(repo)
    assert run_gen(repo, "--check").returncode == 0


def test_old_lock_form_under_the_current_version_is_refused(tmp_path):
    """else a stripped lock would turn the JSON guard off: change a rule and write without a bump"""
    repo = scratch_repo(tmp_path)
    lock = repo / LOCK_REL
    lock.write_text(old_form(lock.read_text()))
    change_rule(repo)
    before = {r: (repo / r).read_bytes() for r in (JSON_REL, LOCK_REL)}
    r = run_gen(repo)
    assert r.returncode == 2 and "themes.lock" in r.stdout, r.stdout + r.stderr
    assert {k: (repo / k).read_bytes() for k in before} == before


def test_old_lock_form_still_guards_the_source(tmp_path):
    repo = scratch_repo(tmp_path)
    lock = repo / LOCK_REL
    lock.write_text(old_form(lock.read_text()))
    themes = repo / "design" / "themes" / "_themes.js"
    themes.write_text(themes.read_text().replace("bg:'#1C1A17'", "bg:'#1C1A18'", 1))
    r = run_gen(repo)
    assert r.returncode == 2 and "bump" in r.stdout, r.stdout + r.stderr


def test_malformed_json_line_is_an_unreadable_lock(tmp_path):
    repo = scratch_repo(tmp_path)
    lock = repo / LOCK_REL
    good = lock.read_text()
    lock.write_text(good.replace("json-sha256 ", "json-sha256 zz", 1))
    change_rule(repo)
    r = run_gen(repo)
    assert r.returncode == 2 and "themes.lock" in r.stdout, r.stdout + r.stderr
