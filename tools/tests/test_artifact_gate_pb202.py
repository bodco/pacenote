"""PB-202: tools/release/artifact_gate.py, the gate for a built LiveTips.app.

The parts that run anywhere (parsers, the minos comparison, the required-file list, MIN_OS from bundle.sh, the CLI on a
bad path) run on Windows too. The real run needs a Mac and a built app: set ARTIFACT_GATE_APP to the .app and the tests
at the bottom check a healthy build and three deliberately broken copies (newer minos, a missing file, a bad signature).
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "release" / "artifact_gate.py"
_spec = importlib.util.spec_from_file_location("artifact_gate", TOOL)
g = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(g)

# Shaped like `otool -arch all -l` output: two slices of a universal binary, with the decoy `version` lines other load
# commands carry. Real output is compared on the Mac run (see the note of PB-202).
BUILD_VERSION = """\
Load command 9
      cmd LC_BUILD_VERSION
  cmdsize 32
 platform 1
    minos %s
      sdk 15.2
   ntools 1
     tool 3
  version 1115.7.3
Load command 10
      cmd LC_SOURCE_VERSION
  cmdsize 16
  version 0.0
Load command 11
          cmd LC_LOAD_DYLIB
      cmdsize 56
         name /usr/lib/libSystem.B.dylib (offset 24)
   time stamp 2 Thu Jan  1 01:00:02 1970
      current version 1351.0.0
compatibility version 1.0.0
"""
FAT = "Mach header\n" + BUILD_VERSION % "14.4" + "Mach header\n" + BUILD_VERSION % "14.4"
OLD_STYLE = """\
Load command 8
      cmd LC_VERSION_MIN_MACOSX
  cmdsize 16
  version 10.13
      sdk 10.15
"""


def test_min_os_comes_from_bundle_sh():
    text = (ROOT / "app" / "buildtools" / "bundle.sh").read_text(encoding="utf-8")
    assert g.read_min_os(text) == "14.4"
    assert g.read_min_os("echo no value here") is None
    assert g.read_min_os('# MIN_OS="9.9" in a comment\nMIN_OS="15.0"; X=1') == "15.0"


def test_the_gate_holds_no_second_copy_of_min_os():
    src = TOOL.read_text(encoding="utf-8")
    assert not re.search(r'MIN_OS\s*=\s*["\']\d', src), "MIN_OS must be read from bundle.sh only"


def test_version_compare_is_numeric_not_text():
    assert g.newer_than("14.10", "14.4")
    assert not g.newer_than("14.4.0", "14.4")
    assert not g.newer_than("13.0", "14.4")
    assert g.newer_than("14.4.1", "14.4")
    assert g.newer_than("15.0", "14.4")
    with pytest.raises(ValueError):
        g.ver_tuple("n/a")


def test_parse_minos_reads_every_slice_and_skips_decoys():
    assert g.parse_minos(FAT) == ["14.4", "14.4"]
    assert g.parse_minos(OLD_STYLE) == ["10.13"]
    assert g.parse_minos("      cmd LC_SOURCE_VERSION\n  version 0.0\n") == []


def test_one_new_slice_fails_the_binary():
    mixed = BUILD_VERSION % "14.4" + BUILD_VERSION % "26.0"
    ok, why = g.minos_verdict(g.parse_minos(mixed), "14.4")
    assert not ok and "26.0" in why
    ok, why = g.minos_verdict(g.parse_minos(FAT), "14.4")
    assert ok and "14.4" in why


def test_no_minos_found_is_a_failure_not_a_pass():
    ok, why = g.minos_verdict([], "14.4")
    assert not ok and "no minos" in why


def test_parse_identifier_from_codesign_stderr():
    out = "Executable=/x/audiocap\nIdentifier=com.example.livetips.audiocap\nFormat=Mach-O thin (arm64)\n"
    assert g.parse_identifier(out) == "com.example.livetips.audiocap"
    assert g.parse_identifier("code object is not signed at all") is None


def test_glob_copies_expand_from_the_repo_and_fail_closed(tmp_path):
    req = g.required_files()
    assert "Contents/Resources/Fonts/Barlow-Regular.ttf" in req
    assert "Contents/Resources/Fonts/OFL-barlow.txt" in req
    assert {"Contents/Resources/en.lproj/InfoPlist.strings", "Contents/Resources/uk.lproj/InfoPlist.strings"} <= set(req)
    assert "Contents/Resources/skill/references/checks.md" in req
    assert not any("*" in r for r in req)
    # a repo where a wildcard source matches nothing: the pattern itself stays required, so the check fails
    empty = g.required_files(str(tmp_path))
    assert "Contents/Resources/Fonts/*.ttf" in empty and "Contents/Resources/*.lproj/InfoPlist.strings" in empty


def test_required_files_and_missing_files(tmp_path):
    for rel in g.required_files():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    assert g.missing_files(str(tmp_path)) == []
    (tmp_path / "Contents/Resources/setup.sh").unlink()
    assert g.missing_files(str(tmp_path)) == ["Contents/Resources/setup.sh"]
    ok, why = g.check_files(str(tmp_path))
    assert not ok and "setup.sh" in why


# Required files bundle.sh copies with a wildcard of their folder, not by name: the wildcard copy line and the source file.
WILDCARD_DIRS = {
    "Contents/Resources/i18n": ('"$HERE/Resources/i18n/"*.json', "app/Resources/i18n"),
    "Contents/Resources/python": ('"$HERE/Resources/python/"*.lock', "app/Resources/python"),
}


# Names bundle.sh also uses outside the copy line: `lt` is in the chmod find line (`-name lt`), so only the copy's source
# path proves the copy.
QUALIFIED_NAMES = {"lt": "bin/lt"}


def stale_entries(bundle_sh_text, root=ROOT):
    """Required entries that bundle.sh no longer copies: the file name (or the wildcard of GLOB_COPIES) is absent from the
    code lines of bundle.sh, matched as a whole name (`lt` does not match `ltx`). A name that bundle.sh also uses for
    something else is matched with its source path (QUALIFIED_NAMES). Comments are stripped first, so a name
    left only in a comment does not hide a rename. It proves the name is still copied, not to which folder: `VERSION`
    and `audiocap` each appear twice in bundle.sh, and either occurrence counts."""
    code = "\n".join(re.sub(r"(^|\s)#.*$", "", line) for line in bundle_sh_text.splitlines())
    stale = []
    for rel in g.REQUIRED_FILES:
        folder, name = rel.rsplit("/", 1)
        if folder in WILDCARD_DIRS:
            line, src = WILDCARD_DIRS[folder]
            if line not in code or not (Path(root) / src / name).exists():
                stale.append(rel)
        elif not re.search(r"(?<![\w.\-])%s(?![\w.\-])" % re.escape(QUALIFIED_NAMES.get(name, name)), code):
            stale.append(rel)
    stale += [app_dir + "/" + pattern for app_dir, _, pattern, _ in g.GLOB_COPIES if pattern not in code]
    return stale


def test_no_required_entry_is_stale_against_bundle_sh():
    sh = (ROOT / "app" / "buildtools" / "bundle.sh").read_text(encoding="utf-8")
    assert stale_entries(sh) == []
    # proof the check bites: a rename in bundle.sh (picker.html -> chooser.html, the old name kept in a comment) and a
    # dropped wildcard copy are both reported
    renamed = sh.replace("picker.html", "chooser.html") + "\n# was picker.html\n"
    assert stale_entries(renamed) == ["Contents/Resources/google/picker.html"]
    # whole names only: read_delta.pyc is not read_delta.py
    assert stale_entries(sh.replace("read_delta.py", "read_delta.pyc")) == ["Contents/Resources/core/bin/read_delta.py"]
    assert stale_entries(sh.replace("*.ttf", "*.otf")) == ["Contents/Resources/Fonts/*.ttf"]
    assert "Contents/Resources/i18n/en.json" in stale_entries(sh.replace('/i18n/"*.json', '/i18n/"en-*.json'))
    # a dropped copy of core/bin/lt is reported although `-name lt` (the chmod find line) still holds the bare name
    assert '"$LT/bin/lt" ' in sh
    assert stale_entries(sh.replace('"$LT/bin/lt" ', "")) == ["Contents/Resources/core/bin/lt"]


def test_required_files_are_what_bundle_sh_copies():
    """Every required entry with a source in the repo still has that source (a file removed from the repo)."""
    sh = (ROOT / "app" / "buildtools" / "bundle.sh").read_text(encoding="utf-8")
    sources = {
        "Contents/Resources/setup.sh": ROOT / "app/Resources/setup.sh",
        "Contents/Resources/tips/index.html": ROOT / "app/Resources/tips/index.html",
        "Contents/Resources/tips/tips.js": ROOT / "app/Resources/tips/tips.js",
        "Contents/Resources/python/recorder.lock": ROOT / "app/Resources/python/recorder.lock",
        "Contents/Resources/python/tips.lock": ROOT / "app/Resources/python/tips.lock",
        "Contents/Resources/google/picker.html": ROOT / "app/Resources/google/picker.html",
        "Contents/Resources/core/bin/lt": ROOT / "recorder/bin/lt",
        "Contents/Resources/core/src/transcriber.py": ROOT / "recorder/src/transcriber.py",
        "Contents/Resources/core/config.json": ROOT / "recorder/config.json",
        "Contents/Resources/skill/SKILL.md": ROOT / "skill/SKILL.md",
        "Contents/Resources/notion-mirror/mirror.py": ROOT / "notion-mirror/mirror.py",
        "Contents/Resources/engine/spikes/m0/livetips_m0": ROOT / "spikes/m0/livetips_m0",
    }
    for rel, src in sources.items():
        assert rel in g.REQUIRED_FILES
        assert src.exists(), "bundle.sh copies %s but the source is gone" % src
    assert "$CORE/bin/audiocap" in sh and "Helpers/audiocap" in sh
    assert {r for r, _ in ((h[0], 0) for h in g.HELPERS)} <= set(g.REQUIRED_FILES)


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("otool") or not shutil.which("codesign"),
                    reason="real otool and codesign output needs a Mac")
def test_parsers_read_real_tool_output():
    out = subprocess.run(["otool", "-arch", "all", "-l", "/bin/ls"], capture_output=True, text=True).stdout
    versions = g.parse_minos(out)
    assert versions and all(g.ver_tuple(v) for v in versions)
    sig = subprocess.run(["codesign", "-dv", "/bin/ls"], capture_output=True, text=True)
    assert g.parse_identifier(sig.stdout + sig.stderr)


def test_macho_detection_by_magic(tmp_path):
    thin, fat, text, empty = tmp_path / "thin", tmp_path / "fat.dylib", tmp_path / "a.py", tmp_path / "e"
    thin.write_bytes(b"\xcf\xfa\xed\xfe" + b"\0" * 20)
    fat.write_bytes(b"\xca\xfe\xba\xbe" + b"\0" * 20)     # no exec bit needed
    text.write_text("print(1)")
    empty.write_bytes(b"")
    found = [os.path.basename(p) for p in g.macho_files(str(tmp_path))]
    assert found == ["fat.dylib", "thin"]


def test_bundle_id_from_variant_and_override():
    assert g.variant_bundle_id("pacenote", env={}) == "io.github.example.livetips"
    assert g.variant_bundle_id("pacenote", env={"LIVETIPS_BUNDLE_ID": "com.example.other"}) == "com.example.other"
    with pytest.raises(OSError):
        g.variant_bundle_id("no-such-variant", env={})


def test_a_crashing_check_is_a_fail_line(capsys):
    def boom():
        raise RuntimeError("tool exploded")
    assert g.guarded("x", boom) is False
    assert capsys.readouterr().out.startswith("FAIL x: RuntimeError: tool exploded")


def test_missing_tool_and_timeout_do_not_raise():
    rc, out = g.sh(["definitely-not-a-tool-pb202"])
    assert rc == 127 and "not found" in out
    rc, out = g.sh([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)
    assert rc == 124 and "timed out" in out


def test_cli_fails_on_a_bad_path_and_prints_no_traceback(tmp_path):
    r = subprocess.run([sys.executable, str(TOOL), str(tmp_path / "nope.app")], capture_output=True, text=True)
    assert r.returncode == 2
    assert r.stdout.startswith("FAIL") and "Traceback" not in r.stdout + r.stderr


def test_summary_names_the_failed_checks():
    assert g.summary([("files", True), ("minos", False), ("codesign", False)]) == \
        "artifact gate: FAIL (3 checks, 2 failed: minos, codesign)"
    assert g.summary([("files", True)]) == "artifact gate: PASS (1 checks, 0 failed)"


SPCTL_NOTARIZED = "/x/LiveTips.app: accepted\nsource=Notarized Developer ID\norigin=Developer ID Application: Example\n"
SPCTL_UNNOTARIZED = "/x/LiveTips.app: rejected\nsource=Unnotarized Developer ID\norigin=Developer ID Application: Example\n"
SPCTL_ADHOC = "/x/LiveTips.app: rejected\nsource=no usable signature\n"


def test_is_notarized_fails_safe():
    assert g.is_notarized(0, SPCTL_NOTARIZED)
    assert not g.is_notarized(3, SPCTL_UNNOTARIZED)
    assert not g.is_notarized(0, SPCTL_UNNOTARIZED)          # "Unnotarized" holds "notarized": an exact source line only
    assert not g.is_notarized(3, SPCTL_ADHOC)
    assert not g.is_notarized(3, SPCTL_NOTARIZED)            # a non-zero rc never counts
    assert not g.is_notarized(127, "spctl not found")
    assert not g.is_notarized(124, "spctl timed out after 60s")
    assert not g.is_notarized(0, "")


class FakeSh:
    """Stands in for g.sh: records every call; spctl answers `spctl`, a helper `--help` answers `helper`."""

    def __init__(self, spctl, helper=(0, "usage: audiocap [--help]"), copies=None):
        self.spctl, self.helper, self.calls, self.copies = spctl, helper, [], copies

    def __call__(self, args, timeout=None, env=None):
        args = [str(a) for a in args]
        self.calls.append(args)
        if args[0] == "spctl":
            return self.spctl
        if args[0] == "ditto":
            return 0, ""
        if args[-1] == "--help":
            return self.helper
        return 0, ""

    def quarantine_writes(self):
        return [c for c in self.calls if c[0] == "xattr" and c[1] in ("-w", "-wr")]

    def helper_runs(self):
        return [c for c in self.calls if c[-1] == "--help"]


def test_unnotarized_build_never_gets_quarantine_and_passes(monkeypatch, tmp_path):
    # the round-4 blocker: today's beta is not notarized, a quarantined helper hangs under Gatekeeper (rc 124 on the Mac)
    fake = FakeSh((3, SPCTL_UNNOTARIZED))
    monkeypatch.setattr(g, "sh", fake)
    ok, why = g.check_quarantined_helpers(str(tmp_path / "LiveTips.app"), str(tmp_path))
    assert ok, why
    assert fake.quarantine_writes() == []
    assert len(fake.helper_runs()) == len(g.HELPERS)
    assert "quarantine part skipped" in why and "not notarized" in why and "Unnotarized Developer ID" in why
    assert ["xattr", "-dr", "com.apple.quarantine", str(tmp_path / "LiveTips.app")] in fake.calls


@pytest.mark.parametrize("spctl", [(127, "spctl not found"), (124, "spctl timed out after 60s"), (3, SPCTL_ADHOC)])
def test_no_spctl_verdict_takes_the_safe_path(monkeypatch, tmp_path, spctl):
    fake = FakeSh(spctl)
    monkeypatch.setattr(g, "sh", fake)
    ok, why = g.check_quarantined_helpers(str(tmp_path / "LiveTips.app"), str(tmp_path))
    assert ok and "skipped" in why and fake.quarantine_writes() == []


def test_notarized_build_runs_helpers_from_a_second_quarantined_copy(monkeypatch, tmp_path):
    fake = FakeSh((0, SPCTL_NOTARIZED))
    monkeypatch.setattr(g, "sh", fake)
    copy = str(tmp_path / "LiveTips.app")
    ok, why = g.check_quarantined_helpers(copy, str(tmp_path))
    assert ok and "with the quarantine attribute" in why
    qcopy = os.path.join(str(tmp_path), "quarantined", "LiveTips.app")
    assert ["ditto", copy, qcopy] in fake.calls
    writes = fake.quarantine_writes()
    assert writes and all(w[-1].startswith(qcopy) for w in writes)       # never on the copy fresh-approot uses
    runs = fake.helper_runs()
    assert len(runs) == len(g.HELPERS) and all(r[0].startswith(qcopy) for r in runs)


def test_a_helper_that_times_out_fails(monkeypatch, tmp_path):
    for spctl in ((0, SPCTL_NOTARIZED), (3, SPCTL_UNNOTARIZED)):
        monkeypatch.setattr(g, "sh", FakeSh(spctl, helper=(124, "audiocap timed out after 20s")))
        ok, why = g.check_quarantined_helpers(str(tmp_path / "LiveTips.app"), str(tmp_path))
        assert not ok and "timed out" in why


def test_a_helper_without_usage_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(g, "sh", FakeSh((3, SPCTL_UNNOTARIZED), helper=(0, "")))
    ok, why = g.check_quarantined_helpers(str(tmp_path / "LiveTips.app"), str(tmp_path))
    assert not ok and "Contents/Helpers/audiocap rc 0" in why


def test_dev_doc_names_the_command():
    doc = (ROOT / "DEVELOPMENT.md").read_text(encoding="utf-8")
    assert "tools/release/artifact_gate.py" in doc


# ---- the real run: a Mac and a built app (ARTIFACT_GATE_APP=/path/to/LiveTips.app) -----------------------------------

APP = os.environ.get("ARTIFACT_GATE_APP", "")
mac = pytest.mark.skipif(sys.platform != "darwin" or not APP or not os.path.isdir(APP),
                         reason="needs a Mac and ARTIFACT_GATE_APP=<built LiveTips.app>")


def gate(app):
    r = subprocess.run([sys.executable, str(TOOL), str(app)], capture_output=True, text=True)
    return r.returncode, r.stdout


def lines(out):
    return {l.split(":")[0].split(" ", 1)[1]: l.split(" ", 1)[0] for l in out.splitlines() if l[:5] in ("PASS ", "FAIL ")}


@pytest.fixture
def broken(tmp_path):
    dest = tmp_path / "LiveTips.app"
    subprocess.run(["ditto", APP, str(dest)], check=True)
    return dest


@mac
def test_a_healthy_build_passes_every_check():
    rc, out = gate(APP)
    assert rc == 0, out
    assert set(lines(out).values()) == {"PASS"}
    assert {"files", "minos", "codesign", "identifiers", "helpers-quarantine", "fresh-approot"} <= set(lines(out))


@mac
def test_newer_minos_fails(broken):
    helper = broken / "Contents/MacOS/LiveTips"          # a binary the gate reads but never runs
    subprocess.run(["vtool", "-set-build-version", "macos", "99.0", "99.0", "-replace", "-output", str(helper), str(helper)],
                   check=True)
    rc, out = gate(broken)
    assert rc == 1 and lines(out)["minos"] == "FAIL" and "99.0" in out


@mac
def test_missing_file_fails(broken):
    (broken / "Contents/Resources/setup.sh").unlink()
    rc, out = gate(broken)
    assert rc == 1 and lines(out)["files"] == "FAIL" and "setup.sh" in out


@mac
def test_bad_signature_fails(broken):
    (broken / "Contents/Resources/i18n/en.json").write_text("{}")     # a sealed resource changed after signing
    rc, out = gate(broken)
    assert rc == 1 and lines(out)["codesign"] == "FAIL"


# ---- a fixture app on any Mac with clang (runs in `mac_build.py --steps tools`, no built LiveTips.app needed) --------
# A tiny C program built for MIN_OS stands in for the app binary and both audiocap helpers (it prints a usage line on
# --help and exits). The bundle is ad-hoc signed with the identifiers bundle.sh gives, then broken. The checks are called
# directly (the CLI would fail `files` on this small bundle). The only binaries run are the fixture's own helpers, by
# helpers-quarantine, which sees an ad-hoc (not notarized) build and so never writes the quarantine attribute.

HELPER_C = r'''
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) { if (argc > 1 && !strcmp(argv[1], "--help")) puts("usage: audiocap [--help]"); return 0; }
'''
SILENT_C = "int main(void) { return 0; }\n"
fixture_mac = pytest.mark.skipif(
    sys.platform != "darwin" or not all(shutil.which(t) for t in ("clang", "codesign", "otool", "vtool", "ditto", "xattr")),
    reason="needs a Mac with clang, codesign, otool, vtool")

def _run(args):
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True)
    assert r.returncode == 0, "%s: %s" % (args[0], r.stdout + r.stderr)


@pytest.fixture
def fixture_app(tmp_path):
    import plistlib
    min_os = g.read_min_os((ROOT / "app" / "buildtools" / "bundle.sh").read_text(encoding="utf-8"))
    bid = g.variant_bundle_id("pacenote", env={})
    src, exe = tmp_path / "helper.c", tmp_path / "helper"
    src.write_text(HELPER_C)
    _run(["clang", "-O1", "-mmacosx-version-min=" + min_os, "-o", exe, src])
    app = tmp_path / "LiveTips.app"
    for rel in ("Contents/MacOS/LiveTips",) + tuple(h for h, _ in g.HELPERS):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(exe, app / rel)
    (app / "Contents/Resources/i18n").mkdir(parents=True)
    (app / "Contents/Resources/i18n/en.json").write_text('{"a": "b"}')
    with open(app / "Contents/Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bid, "CFBundleExecutable": "LiveTips", "CFBundlePackageType": "APPL",
                       "CFBundleName": "LiveTips", "LSMinimumSystemVersion": min_os}, f)
    for rel, suffix in g.HELPERS:
        _run(["codesign", "--force", "-s", "-", "-i", bid + suffix, app / rel])
    _run(["codesign", "--force", "-s", "-", "-i", bid, app])
    return app, min_os, bid


@fixture_mac
def test_fixture_app_passes_minos_codesign_and_identifiers(fixture_app):
    app, min_os, bid = fixture_app
    assert g.check_minos(str(app), min_os)[0], g.check_minos(str(app), min_os)
    assert g.check_codesign(str(app))[0], g.check_codesign(str(app))
    assert g.check_identifiers(str(app), bid)[0], g.check_identifiers(str(app), bid)


@fixture_mac
def test_fixture_app_with_newer_minos_fails(fixture_app):
    app, min_os, _ = fixture_app
    exe = app / "Contents/MacOS/LiveTips"
    _run(["vtool", "-set-build-version", "macos", "99.0", "99.0", "-replace", "-output", exe, exe])
    ok, why = g.check_minos(str(app), min_os)
    assert not ok and "99.0" in why and "Contents/MacOS/LiveTips" in why


@fixture_mac
def test_fixture_app_with_a_changed_resource_fails_codesign(fixture_app):
    app, _, _ = fixture_app
    (app / "Contents/Resources/i18n/en.json").write_text("{}")
    ok, why = g.check_codesign(str(app))
    assert not ok and "rc 0" not in why


@fixture_mac
def test_fixture_app_with_a_wrong_helper_identifier_fails(fixture_app):
    app, _, bid = fixture_app
    _run(["codesign", "--force", "-s", "-", "-i", "com.example.wrong", app / g.HELPERS[0][0]])
    ok, why = g.check_identifiers(str(app), bid)
    assert not ok and "com.example.wrong" in why


@fixture_mac
def test_fixture_app_not_notarized_helpers_pass_without_quarantine(fixture_app, tmp_path):
    # the round-4 blocker on a real ad-hoc bundle: it must not hang (the old code timed out here) and must say why the
    # quarantine part was skipped
    app, _, _ = fixture_app
    work = tmp_path / "work"
    work.mkdir()
    copy = work / "LiveTips.app"
    _run(["ditto", app, copy])
    assert not g.notarization(str(copy))[0]
    ok, why = g.check_quarantined_helpers(str(copy), str(work))
    assert ok and "quarantine part skipped" in why, why
    for rel, _ in g.HELPERS:
        r = subprocess.run(["xattr", "-p", "com.apple.quarantine", str(copy / rel)], capture_output=True, text=True)
        assert r.returncode != 0, "the quarantine attribute was written on a build that is not notarized"


@fixture_mac
def test_fixture_app_with_a_helper_that_prints_no_usage_fails(fixture_app, tmp_path):
    app, _, _ = fixture_app
    src, exe = tmp_path / "silent.c", tmp_path / "silent"
    src.write_text(SILENT_C)
    _run(["clang", "-O1", "-o", exe, src])
    work = tmp_path / "work"
    work.mkdir()
    copy = work / "LiveTips.app"
    _run(["ditto", app, copy])
    shutil.copy2(exe, copy / g.HELPERS[1][0])
    ok, why = g.check_quarantined_helpers(str(copy), str(work))
    assert not ok and g.HELPERS[1][0] in why and "timed out" not in why, why
