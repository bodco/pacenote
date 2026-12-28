"""PB-213: tools/release/vm_smoke, the clean macOS VM smoke script. Nothing here creates a VM or downloads anything:
the tool runs through an injected runner, and the dry run never calls it."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "tools" / "release" / "vm_smoke"
TOOL = DIR / "vm_smoke.py"
EM = chr(0x2014)
EN = json.loads((ROOT / "app" / "Resources" / "i18n" / "en.json").read_text(encoding="utf-8"))


def load():
    spec = importlib.util.spec_from_file_location("vm_smoke", TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Boom:
    def __call__(self, *a, **k):
        raise AssertionError("runner called: %r" % (a,))


class Rec:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **k):
        self.calls.append(list(argv))
        return 0, ""


def mkdmg(tmp_path):
    dmg = tmp_path / "Pacenote.dmg"
    dmg.write_bytes(b"x")
    return dmg


def test_dry_run_prints_plan_and_touches_nothing(tmp_path, capsys):
    m = load()
    rc = m.main(["--dry-run", "--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path / "st")],
                runner=Boom(), free_bytes=lambda p: 10 ** 13)
    out = capsys.readouterr().out
    assert rc == 0
    assert "DRY RUN" in out
    assert out.index("14.4") < out.index("latest")  # one at a time, in this order
    assert "delete" in out and "onboarding to the Done step" in out
    assert not (tmp_path / "st" / "state.json").exists()


def test_refuses_with_the_number_when_disk_is_short(tmp_path, capsys):
    m = load()
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path)], runner=Boom(),
                free_bytes=lambda p: 5 * 10 ** 9)
    err = capsys.readouterr().err
    assert rc == 3
    assert "%d GB" % m.NEED_GB in err and "5 GB" in err


def test_disk_check_comes_before_anything_else(tmp_path):
    m = load()
    r = Rec()
    m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path)], runner=r, free_bytes=lambda p: 0)
    assert r.calls == []


def test_deletes_only_vms_it_made(tmp_path):
    m = load()
    state = m.State(tmp_path)
    state.add("pnsmoke-14.4-1")
    r = Rec()
    assert m.delete_owned("pnsmoke-14.4-1", state, r) is True
    assert r.calls == [["tart", "delete", "pnsmoke-14.4-1"]]
    for name in ("my-dev-vm", "pnsmoke-14.4-2", "pnsmoke-"):
        r2 = Rec()
        assert m.delete_owned(name, state, r2) is False
        assert r2.calls == []


def test_registry_survives_a_restart(tmp_path):
    m = load()
    m.State(tmp_path).add("pnsmoke-latest-9")
    assert "pnsmoke-latest-9" in m.State(tmp_path).names()


def test_live_run_needs_a_base_for_14_4(tmp_path, capsys, monkeypatch):
    m = load()
    monkeypatch.delenv(m.SOURCE_VAR_14_4, raising=False)
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path)], runner=Boom(),
                free_bytes=lambda p: 10 ** 13)
    assert rc == 2
    assert m.SOURCE_VAR_14_4 in capsys.readouterr().err


def test_missing_dmg_is_a_usage_error(tmp_path):
    m = load()
    assert m.main(["--dry-run", "--dmg", str(tmp_path / "nope.dmg"), "--state-dir", str(tmp_path)],
                  runner=Boom(), free_bytes=lambda p: 0) == 2


def test_report_marks_unverified_and_failures(tmp_path):
    m = load()
    p = tmp_path / "r.md"
    m.write_report(p, [("14.4", [("install", True, "ok"), ("onboarding to the Done step", False, "timeout")])], live=False)
    t = p.read_text(encoding="utf-8")
    assert "NOT VERIFIED" in t and "FAIL" in t and EM not in t


def test_files_have_no_em_dash_and_docs_exist():
    assert (DIR / "README.md").is_file()
    for f in list(DIR.glob("*")) + [ROOT / "DEVELOPMENT.md"]:
        if f.is_file():
            assert EM not in f.read_text(encoding="utf-8"), f


def test_cli_dry_run_subprocess(tmp_path):
    p = subprocess.run([sys.executable, str(TOOL), "--dry-run", "--dmg", str(mkdmg(tmp_path)),
                        "--state-dir", str(tmp_path / "st")], capture_output=True, text=True)
    assert p.returncode == 0 and "DRY RUN" in p.stdout


class Fake:
    """A runner that behaves like a healthy Tart; `fail` makes one command (by its word) fail."""

    def __init__(self, listing="", fail=None):
        self.calls, self.listing, self.fail = [], listing, fail

    def __call__(self, argv, **k):
        self.calls.append(list(argv))
        if argv[:2] == ["tart", "list"]:
            return 0, self.listing
        if "sw_vers" in argv:
            return 0, "14.4.1"
        if self.fail and self.fail in argv:
            return 1, "boom"
        if argv[:2] == ["tart", "clone"]:
            self.listing += " " + argv[3]
        if argv[:2] == ["tart", "delete"]:
            self.listing = self.listing.replace(argv[2], "")
        return 0, ""

    def words(self):
        return [c[1] for c in self.calls]


def live_env(monkeypatch, m):
    monkeypatch.setenv(m.SOURCE_VAR_14_4, "some-base-image")
    monkeypatch.setenv(m.SOURCE_VAR_LATEST, "some-latest-image")


def test_live_sequence_one_vm_at_a_time(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    f = Fake()
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(tmp_path / "r.md")],
                runner=f, free_bytes=lambda p: 10 ** 13)
    assert rc == 0
    names = [c[2] for c in f.calls if c[1] == "clone"] and [c[3] for c in f.calls if c[1] == "clone"]
    assert len(names) == 2 and "-14.4-" in names[0] and "-latest-" in names[1]
    kinds = [(c[1], c[-1]) for c in f.calls if c[1] in ("clone", "delete")]
    assert [k[0] for k in kinds] == ["clone", "delete", "clone", "delete"]
    assert kinds[1][1] == names[0]
    assert m.State(tmp_path).names() == []


def test_failed_step_still_deletes_and_reports(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    f = Fake(fail="sh")
    rep = tmp_path / "r.md"
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(rep), "--only", "14.4"],
                runner=f, free_bytes=lambda p: 10 ** 13)
    assert rc == 1
    assert "delete" in f.words() and "stop" in f.words()
    assert "FAIL" in rep.read_text(encoding="utf-8")


def test_name_is_recorded_before_the_clone(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    seen = []

    class Spy(Fake):
        def __call__(self, argv, **k):
            if argv[1] == "clone":
                seen.append(m.State(tmp_path).names())
            return super().__call__(argv, **k)

    m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(tmp_path / "r.md"),
            "--only", "latest"], runner=Spy(), free_bytes=lambda p: 10 ** 13)
    assert len(seen[0]) == 1 and seen[0][0].startswith(m.PREFIX)


def test_an_existing_vm_name_stops_the_run_and_is_not_deleted(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    monkeypatch.setattr(m, "vm_name", lambda t: "pnsmoke-latest-1")
    f = Fake(listing="pnsmoke-latest-1 my-dev-vm")
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(tmp_path / "r.md"),
                 "--only", "latest"], runner=f, free_bytes=lambda p: 10 ** 13)
    assert rc == 1
    assert "clone" not in f.words() and "delete" not in f.words()


def test_no_broad_cleanup_in_the_source():
    t = TOOL.read_text(encoding="utf-8")
    for bad in ('"prune"', "rmtree", "os.remove", "unlink", "rm -rf /"):
        assert bad not in t, bad


def test_disk_is_measured_on_the_tart_home(tmp_path, monkeypatch):
    m = load()
    asked = []
    monkeypatch.setenv("TART_HOME", str(tmp_path / "tarthome"))
    m.main(["--dry-run", "--dmg", str(mkdmg(tmp_path))], runner=Boom(),
           free_bytes=lambda p: asked.append(str(p)) or 10 ** 13)
    assert asked == [str(tmp_path / "tarthome")]


def test_dry_run_labels_equal_the_live_run_labels(tmp_path, monkeypatch, capsys):
    m = load()
    live_env(monkeypatch, m)
    rep = tmp_path / "r.md"
    m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(rep), "--only", "latest"],
           runner=Fake(), free_bytes=lambda p: 10 ** 13)
    live = [ln[2:].split(": ", 1)[0].split(" ", 1)[1] for ln in rep.read_text(encoding="utf-8").splitlines()
            if ln.startswith("- ")]
    assert live == m.step_labels()
    capsys.readouterr()
    m.main(["--dry-run", "--dmg", str(mkdmg(tmp_path)), "--only", "latest"], runner=Boom(), free_bytes=lambda p: 10 ** 13)
    out = capsys.readouterr().out
    for i, label in enumerate(m.step_labels()):
        assert "  %d. %s" % (i + 1, label) in out


def test_the_walk_outlasts_install_and_the_runner_outlasts_the_walk():
    m = load()
    assert m.ONBOARD_SECONDS >= 600 and m.STEP_TIMEOUT > m.ONBOARD_SECONDS
    assert "set deadline to (current date) + 90" in m.guest_scripts("Pacenote.app", 90)[2][1]  # a clock, not passes


def test_the_clone_gets_its_own_long_timeout(tmp_path, monkeypatch):
    """Pulling a base of about 25 GB can outlast STEP_TIMEOUT: a slow pull must not read as a FAIL."""
    m = load()
    live_env(monkeypatch, m)
    seen = {}

    class T(Fake):
        def __call__(self, argv, **k):
            if argv[1] == "clone":
                seen["timeout"] = k.get("timeout")
            return super().__call__(argv, **k)

    m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(tmp_path / "r.md"),
            "--only", "latest"], runner=T(), free_bytes=lambda p: 10 ** 13)
    assert seen["timeout"] == m.CLONE_TIMEOUT and m.CLONE_TIMEOUT >= 4 * 3600


def onboard_script(m, app="Pacenote.app"):
    return dict(m.guest_scripts(app))["onboarding to the Done step"]


def test_the_walk_ends_on_the_done_step_by_the_apps_own_strings():
    """Get ready is a Home button of an upcoming call (home.getReady); a clean VM has none, so the walk could never
    end. The end is the onboarding Done step: both its buttons, read from the app's en.json."""
    m = load()
    assert [EN[k] for k in m.DONE_KEYS] == list(m.DONE_TEXTS)
    assert set(m.DONE_KEYS) == {"onb.done.practiceCta", "onb.done.home"}
    s = onboard_script(m)
    for text in m.DONE_TEXTS:
        assert '"%s"' % text in s
    assert '"%s"' % EN["home.getReady"] not in s


def test_the_walk_clicks_only_onboarding_buttons_and_never_the_practice_call():
    m = load()
    assert [EN[k] for k in m.WALK_KEYS] == list(m.WALK_LABELS)
    for k in ("onb.welcome.cta", "common.continue", "onboarding.claude.continueNoKey", "onb.tools.skip",
              "download.installSelected", "download.continue", "cl.cta.none"):  # primaryLabel and the Install step
        assert k in m.WALK_KEYS, k
    for never in ("onb.done.practiceCta", "onb.done.home", "onb.later"):
        assert EN[never] not in m.WALK_LABELS, never
    s = onboard_script(m)
    assert "AXDefaultButton" not in s
    assert s.index("return") < s.index("click pick")  # the Done check comes before any click of a pass


def test_the_walk_reads_only_the_onboarding_window():
    """Continue, Skip and Open Home are also in sign-in, storage, wizard windows and the menu bar: only the onboarding
    window (its title from en.json) is read and clicked."""
    m = load()
    assert EN[m.WINDOW_KEY] == m.WINDOW_TITLE
    s = onboard_script(m)
    assert 'set winTitle to "%s"' % m.WINDOW_TITLE in s and "every window whose name is winTitle" in s
    assert "repeat with w in windows" not in s


def test_the_walk_finds_the_process_by_bundle_id_from_the_installed_app():
    m = load()
    s = onboard_script(m, "Mike Demo.app")
    assert 'PlistBuddy -c "Print :CFBundleIdentifier" "/Applications/Mike Demo.app/Contents/Info.plist"' in s
    assert "bundle identifier is bid" in s and 'process "' not in s


def test_a_corrupt_state_file_stops_and_is_kept(tmp_path, monkeypatch, capsys):
    """A state.json that does not parse is never read as empty: cleanup and a live run stop, the file stays as it is."""
    m = load()
    live_env(monkeypatch, m)
    (tmp_path / "state.json").write_text("{not json", encoding="utf-8")
    assert m.main(["--cleanup", "--state-dir", str(tmp_path)], runner=Fake(listing="pnsmoke-latest-1")) != 0
    f = Fake()
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(tmp_path / "r.md")],
                runner=f, free_bytes=lambda p: 10 ** 13)
    assert rc == 2 and "clone" not in f.words() and "delete" not in f.words()
    assert "state.json" in capsys.readouterr().err
    assert (tmp_path / "state.json").read_text(encoding="utf-8") == "{not json"


def test_no_path_in_output_or_report(tmp_path, capsys, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    dmg = mkdmg(tmp_path)
    rep = tmp_path / "r.md"
    m.main(["--dmg", str(dmg), "--state-dir", str(tmp_path), "--report", str(rep)], runner=Fake(),
           free_bytes=lambda p: 10 ** 13)
    m.main(["--dry-run", "--dmg", str(dmg)], runner=Boom(), free_bytes=lambda p: 10 ** 13)
    all_text = capsys.readouterr().out + rep.read_text(encoding="utf-8")
    assert str(tmp_path) not in all_text.replace(str(rep), "")


def test_missing_latest_source_names_its_own_variable(tmp_path, capsys, monkeypatch):
    m = load()
    monkeypatch.delenv(m.SOURCE_VAR_LATEST, raising=False)
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--only", "latest"], runner=Boom(),
                free_bytes=lambda p: 10 ** 13)
    assert rc == 2 and m.SOURCE_VAR_LATEST in capsys.readouterr().err


def test_app_name_reaches_every_guest_script_and_is_scoped():
    m = load()
    for label, script in m.guest_scripts("Mike Demo.app"):
        assert "Mike Demo.app" in script, label
    assert "/Applications/*.app" not in " ".join(s for _, s in m.guest_scripts("Pacenote.app"))


def test_version_step_fails_14_4_target_on_another_macos(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)

    class V(Fake):
        def __call__(self, argv, **k):
            if "sw_vers" in argv:
                self.calls.append(list(argv))
                return 0, "15.1"
            return super().__call__(argv, **k)

    f = V()
    rep = tmp_path / "r.md"
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(rep), "--only", "14.4"],
                runner=f, free_bytes=lambda p: 10 ** 13)
    assert rc == 1 and "delete" in f.words()
    assert "wanted 14.4" in rep.read_text(encoding="utf-8")


def test_disk_is_checked_again_before_each_clone(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    seq = iter([10 ** 13, 10 ** 13, 10 ** 9])  # main, clone 1, clone 2 short
    f = Fake()
    rc = m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(tmp_path / "r.md")],
                runner=f, free_bytes=lambda p: next(seq))
    assert rc == 1 and [c[1] for c in f.calls].count("clone") == 1


def test_cleanup_deletes_only_recorded_vms(tmp_path):
    m = load()
    st = m.State(tmp_path)
    st.add("pnsmoke-latest-5")
    f = Fake(listing="pnsmoke-latest-5 pnsmoke-latest-6 my-dev-vm")
    assert m.cleanup(st, f) == 0
    deleted = [c[2] for c in f.calls if c[1] == "delete"]
    assert deleted == ["pnsmoke-latest-5"]


def test_failed_clone_leaves_no_state_and_no_false_alarm(tmp_path, monkeypatch):
    m = load()
    live_env(monkeypatch, m)
    f = Fake(fail="clone")
    rep = tmp_path / "r.md"
    m.main(["--dmg", str(mkdmg(tmp_path)), "--state-dir", str(tmp_path), "--report", str(rep), "--only", "latest"],
           runner=f, free_bytes=lambda p: 10 ** 13)
    assert m.State(tmp_path).names() == [] and "delete" not in f.words()
    assert "NOT deleted" not in rep.read_text(encoding="utf-8")
