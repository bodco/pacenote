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
    # the core (stage 2: AIRouteAdapter), the app and CoreChecks
    assert manifest.count('.product(name: "PacenoteCallsCore", package: "PacenoteCalls")') == 3
    menu = (APP_SRC / "MenuBar.swift").read_text()
    # PB-164 fix round 8: the start is launchAsync (lock and files off the main thread) and launchCommit (main thread)
    assert menu.count("func launchAsync(") == 1 and menu.count("private func launchCommit(") == 1
    launch = menu[menu.index("func launchAsync("):menu.index("func confirmSwitch")]
    assert "MeetingCallLock.acquire(" in launch and "CallStartPlan.plan(for: .pacenote(" in launch
    # the lock is taken before the engine writes the start's files and before it starts the recorder
    assert (launch.index("MeetingCallLock.acquire(") < launch.index("engine.prepareStart(")
            < launch.index("CallEngine.shared.beginCommit("))
    # freed when the start fails: every refusal of launchCommit lets the lock go, the engine keeps it for the call
    commit = launch[launch.index("private func launchCommit("):]
    assert "lock.release()" in commit
    for refusal in ("if let early { free(); return early }", "resume: nil) { free(); return e }",
                    "case .refused(let e)?: free(); return e", "case nil: free(); return", "if err != nil { free();"):
        assert refusal in commit, refusal
    assert "CallEngine.shared.meetingLock = lock" in commit
    engine = (APP_SRC / "CallEngine.swift").read_text()
    assert "self.meetingLock?.release(); self.meetingLock = nil" in engine
    assert "MeetingCallLock.calendarEventID(" in (APP_SRC / "CalendarService.swift").read_text()
    # no second implementation in the app
    for f in APP_SRC.rglob("*.swift"):
        assert not re.search(r"\b(class|struct|enum) (MeetingCallLock|CallStartPlan)\b|protocol CallHost\b", f.read_text()), f.name


CORE_SRC = ROOT / "app" / "Sources" / "LiveTipsCore"
STAGE2_TYPES = ("CallCalendarEvent", "CallCalendarEventID", "CallCalendarDay", "CallBriefFreshness", "CallSession",
                "CallEndedEvent", "CallServerSync", "CallAIRoute", "CallAIRoutePlan", "CallAIRouteReport", "CallAIJob",
                "PrepOwnership")


def _code(path):
    return re.sub(r"//.*", "", path.read_text())


def test_package_0_2_0_has_the_stage_2_parts():
    assert (PKG / "VERSION").read_text().strip() == "0.2.0"
    s = "".join(_code(p) for p in PKG_SRC.glob("*.swift"))
    for decl in ("var calendar: CallCalendarSource?", "var aiRoutes: [CallAIRoute]", "func callEnded(_ event: CallEndedEvent)",
                 "public protocol CallCalendarSource", "public enum CallBriefFreshness", "public final class CallSession",
                 "public enum CallServerSync", "public enum CallAIRoutePlan", "public struct CallAIRouteReport"):
        assert decl in s, decl
    # a 0.1.0 host builds unchanged: every new CallHost member has a default
    ext = s[s.index("public extension CallHost"):]
    for d in ("var calendar: CallCalendarSource? { nil }", "var aiRoutes: [CallAIRoute] { [] }", "func callEnded(_ event: CallEndedEvent) {}"):
        assert d in ext, d
    # the sync goes only through the host's client: the package opens no connection of its own
    for bad in ("URLSession", "NSURLConnection", "Network.framework", "import Network"):
        assert bad not in s, bad
    # the route kinds in the owner's order: model on this Mac, signed-in account, API key
    kinds = s[s.index("public enum Kind"):]
    assert kinds.index("case localModel") < kinds.index("case signedInAccount") < kinds.index("case apiKey")


def test_app_uses_the_package_for_calendar_ids_freshness_and_ai_routes():
    google = (APP_SRC / "GoogleService.swift").read_text()
    assert "CallCalendarEventID.google(eventID: e.id, start: e.start)" in google
    assert '"g:" + e.id' not in google                          # no second way to make the id
    assert "CallCalendarEventID.isGoogle(id)" in (APP_SRC / "CalendarService.swift").read_text()
    home = (APP_SRC / "HomeData.swift").read_text()
    for call in ("CallBriefFreshness.occurrence(", "CallBriefFreshness.belongsToHeld(", "CallBriefFreshness.isCurrent("):
        assert call in home, call
    assert "3 * 86400" not in home and "3 * 3600" not in home    # the windows live in the package
    fresh = (APP_SRC / "Freshness.swift").read_text()
    assert "CallBriefFreshness.changes(" in fresh and "CallBriefFreshness.isStale(" in fresh and "CallBriefFreshness.Rules(json:" in fresh
    assert "enumerator(at:" not in fresh and "staleHours * 3600" not in fresh
    # the AI order of every job goes through the package, with Pacenote's own order (no behaviour change)
    settings = _code(CORE_SRC / "Settings.swift")
    order = settings[settings.index("public func order(_ job: String, connected: Set<String>)"):][:400]
    assert "AIRouteAdapter.order(" in order and "AIChain.order(" not in order
    adapter = _code(CORE_SRC / "AIRouteAdapter.swift")
    assert "import PacenoteCallsCore" in adapter and "origin: .pacenote(order: own)" in adapter
    assert "let own = AIChain.order(" in adapter
    engine = (APP_SRC / "CallEngine.swift").read_text()
    assert 'AIRouteAdapter.report(job: "after_notes"' in engine and ".line)" in engine
    # no second implementation in the app or its core
    for f in list(APP_SRC.rglob("*.swift")) + list(CORE_SRC.rglob("*.swift")):
        for t in STAGE2_TYPES:
            assert not re.search(r"\b(class|struct|enum|protocol) " + t + r"\b", f.read_text()), (f.name, t)
    assert not (CORE_SRC / "Presentation.swift").read_text().count("func belongsToHeld")


def test_sample_host_uses_the_calendar_the_routes_and_the_call_end():
    main = _code(SAMPLE / "Sources" / "HostSample" / "main.swift")
    for part in ("CallCalendarSource", "CallCalendarEventID.google(", "CallCalendarDay.events(", "CallSession.start(",
                 "session.end()", "func callEnded(_ event: CallEndedEvent)", "CallServerSync.send(", "CallAIRoutePlan.order(",
                 "CallAIRouteReport.run(", ".signedInAccount", ".localModel", ".apiKey"):
        assert part in main, part


def test_sample_host_depends_on_the_packages_by_path():
    manifest = (SAMPLE / "Package.swift").read_text()
    assert '.package(path: "../../Packages/PacenoteCalls")' in manifest
    assert '.package(path: "../../Packages/PacenoteDesign")' in manifest
    main = (SAMPLE / "Sources" / "HostSample" / "main.swift").read_text()
    # stage 2: the lock is taken through CallSession (MeetingCallLock.acquire inside the package)
    assert "CallHost" in main and "CallSession.start(" in main and ".hostApp" in main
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
    assert "### New in 0.2.0" in en and "### Нове в 0.2.0" in uk
    for s in (en, uk):
        for t in ("CallCalendarEventID.google", "CallBriefFreshness", "CallSession", "CallServerSync", "CallAIRoutePlan",
                  "CallAIRouteReport", ".signedInAccount", 'from: "0.2.0"'):
            assert t in s, t
    assert "## 0.2.0" in (PKG / "CHANGELOG.md").read_text() and "callsPackagePB145s2" in dev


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
