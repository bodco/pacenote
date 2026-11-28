"""PB-145 stage 1: the call parts another Mac app uses ship as a versioned Swift package (Packages/PacenoteCalls), the
app uses it by path with no second implementation, a sample host app builds against it, and the package stays
neutral. The lock itself (a real second process) and the start plan are tested in CoreChecks (CallLockChecks.swift)."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).absolute().parents[2]
PKG = ROOT / "Packages" / "PacenoteCalls"
PKG_SRC = PKG / "Sources" / "PacenoteCallsCore"
SAMPLE = ROOT / "Samples" / "HostSample"
APP_SRC = ROOT / "app" / "Sources" / "LiveTips"
PUBLIC_HOSTS = {"github.com", "semver.org"}


def test_package_has_a_version_a_changelog_section_and_a_library():
    version = (PKG / "VERSION").read_text().strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert re.search(r"^## " + re.escape(version) + r"$", (PKG / "CHANGELOG.md").read_text(), re.M)
    assert '.library(name: "PacenoteCallsCore"' in (PKG / "Package.swift").read_text()


def test_package_reads_no_app_state():
    # the code only: the doc comments name what the package does not read
    s = "".join(re.sub(r"//.*", "", p.read_text()) for p in PKG_SRC.glob("*.swift"))
    assert "public protocol CallHost" in s
    for decl in ("var storageRoot: URL", "var currentUser: CallUser?", "var currentOrg: CallOrg?",
                 "var server: CallServerClient?", "func log(_ line: String)"):
        assert decl in s, decl
    # no import of the app, no app singletons or app-wide stores: what the package needs comes from the host
    for bad in ("LiveTipsCore", "AppState", "Bundle.main", "UserDefaults.standard", ".shared", "import SwiftUI", "L(\""):
        assert bad not in s, bad


def test_app_uses_the_package_for_the_lock_and_the_start_plan():
    manifest = (ROOT / "app" / "Package.swift").read_text()
    assert '.package(path: "../Packages/PacenoteCalls")' in manifest
    assert manifest.count('.product(name: "PacenoteCallsCore", package: "PacenoteCalls")') == 2   # the app and CoreChecks
    menu = (APP_SRC / "MenuBar.swift").read_text()
    launch = menu[menu.index("private func launchChecked"):menu.index("func confirmSwitch")]
    assert "MeetingCallLock.acquire(" in launch and "CallStartPlan.plan(for: .pacenote(" in launch
    # the lock is taken before the engine starts, freed when the start fails, kept by the engine for the call
    assert launch.index("MeetingCallLock.acquire(") < launch.index("CallEngine.shared.start(")
    assert "lock?.release()" in launch and "CallEngine.shared.meetingLock = lock" in launch
    engine = (APP_SRC / "CallEngine.swift").read_text()
    assert "self.meetingLock?.release(); self.meetingLock = nil" in engine
    assert "MeetingCallLock.calendarEventID(" in (APP_SRC / "CalendarService.swift").read_text()
    # no second implementation in the app
    for f in APP_SRC.rglob("*.swift"):
        assert not re.search(r"\b(class|struct|enum) (MeetingCallLock|CallStartPlan)\b|protocol CallHost\b", f.read_text()), f.name


def test_sample_host_depends_on_the_packages_by_path():
    manifest = (SAMPLE / "Package.swift").read_text()
    assert '.package(path: "../../Packages/PacenoteCalls")' in manifest
    assert '.package(path: "../../Packages/PacenoteDesign")' in manifest
    main = (SAMPLE / "Sources" / "HostSample" / "main.swift").read_text()
    assert "CallHost" in main and "MeetingCallLock.acquire(" in main and ".hostApp" in main
    assert "import AppKit" not in main and "import SwiftUI" not in main     # building or running it opens no window


@pytest.mark.skipif(shutil.which("swift") is None, reason="no Swift toolchain")
def test_sample_host_builds(tmp_path):
    # the gate's swift step builds app/; this builds the sample host on every tools run (cache next to the gate's)
    cache = Path(os.environ.get("PN_SAMPLE_SCRATCH") or tmp_path / "scratch")
    r = subprocess.run(["swift", "build", "--package-path", str(SAMPLE), "--scratch-path", str(cache)],
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]


def test_docs_describe_the_package_in_english_and_ukrainian():
    dev = (ROOT / "DEVELOPMENT.md").read_text()
    assert "## Calls package" in dev and "calls-vMAJOR.MINOR.PATCH" in dev
    en, uk = (PKG / "README.md").read_text(), (PKG / "README.uk.md").read_text()
    for s in (en, uk):
        assert "calls-vMAJOR.MINOR.PATCH" in s and "git subtree split --prefix Packages/PacenoteCalls" in s
        assert "Samples/HostSample" in s and "CallHost" in s
    assert "## Версії і теги" in uk


def test_package_and_sample_stay_neutral():
    tracked = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "Packages/PacenoteCalls",
                              "Samples/HostSample"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    files = [ROOT / rel for rel in tracked]
    assert len(files) >= 8, tracked
    for f in files:
        s = f.read_text(errors="ignore").lower()
        assert "bodco" not in s and chr(0x2014) not in s, f.name     # no host name, no long dash
        assert "/users/" not in s and "/home/" not in s, f.name
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", s), f.name
        hosts = set(re.findall(r"https?://([\w.-]+)", s)) - PUBLIC_HOSTS
        assert not hosts, (f.name, hosts)
