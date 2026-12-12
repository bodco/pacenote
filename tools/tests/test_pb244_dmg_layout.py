"""PB-244: the disk image opens as an install window (Pacenote left, Applications right, a background with an arrow).

tools/make_dmg.py makes the laid-out image, tools/check_dmg.py checks a mounted image or a .dmg. The parts that need no
macOS (layout numbers, the .DS_Store writer, the background pictures, the checker's verdicts, the Read me first text)
run anywhere. The last test builds and checks a real image and runs on a Mac only (the gate's `tools` step runs it
there); it prints the check_dmg lines so the result can be attached to the task.
"""
import importlib.util
import os
import re
import struct
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
DMG_DIR = TOOLS / "dmg"
README = ROOT / "app" / "buildtools" / "dmg" / "Read me first.txt"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mk():
    return _load("make_dmg", TOOLS / "make_dmg.py")


@pytest.fixture(scope="module")
def chk():
    _load("make_dmg", TOOLS / "make_dmg.py")
    return _load("check_dmg", TOOLS / "check_dmg.py")


def png_size(path):
    data = Path(path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


# ---- layout numbers ---------------------------------------------------------------------------------------------

def test_app_left_applications_right_same_row(mk):
    loc = mk.icon_locations("Pacenote.app")
    assert loc["Pacenote.app"][0] < loc["Applications"][0]
    assert loc["Pacenote.app"][1] == loc["Applications"][1]
    w, h = mk.WINDOW_SIZE
    half = mk.ICON_SIZE // 2
    for name, (x, y) in loc.items():
        # icon plus its label (about 24 pt) stays in the safe area, so a title bar counted in the bounds cuts nothing
        assert half < x < w - half and y - half > 0 and y + half + 24 <= mk.SAFE_HEIGHT <= h, name


def test_no_readme_entry_when_the_image_has_none(mk):
    assert set(mk.icon_locations("Pacenote Dev.app", None)) == {"Pacenote Dev.app", "Applications"}


def test_window_is_fixed_and_matches_the_background(mk):
    bwsp = mk.finder_window_settings()
    assert bwsp["WindowBounds"] == "{{%d, %d}, {%d, %d}}" % (mk.WINDOW_ORIGIN + mk.WINDOW_SIZE)
    assert bwsp["ShowToolbar"] is False and bwsp["ShowSidebar"] is False
    assert bwsp["ShowStatusBar"] is False and bwsp["ShowPathbar"] is False
    assert png_size(DMG_DIR / "background.png") == mk.WINDOW_SIZE


def test_background_pictures_1x_and_2x(mk):
    w, h = mk.WINDOW_SIZE
    assert png_size(DMG_DIR / "background.png") == (w, h)
    assert png_size(DMG_DIR / "background@2x.png") == (2 * w, 2 * h)


def decode_png_rows(path):
    import zlib
    data = Path(path).read_bytes()
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if tag == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif tag == b"IDAT":
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    stride = 1 + 3 * w
    assert all(raw[i * stride] == 0 for i in range(h))        # filter None, as the generator writes
    return [raw[i * stride + 1:(i + 1) * stride] for i in range(h)]


@pytest.mark.parametrize("scale,name", [(1, "background.png"), (2, "background@2x.png")])
def test_committed_background_is_what_the_generator_draws(mk, scale, name):
    gen = _load("make_background_pb244", DMG_DIR / "make_background.py")
    assert [bytes(r) for r in gen.draw(scale).rows] == decode_png_rows(DMG_DIR / name)


def test_background_text_lines_are_the_read_me_instruction(mk):
    assert mk.LINE_EN == "Drag Pacenote to Applications"
    text = README.read_text(encoding="utf-8")
    assert mk.LINE_EN in text.split("\n\n")[1]          # criterion 3: step 1 is the first thing after the title
    assert mk.LINE_UK in text


# ---- the .DS_Store ---------------------------------------------------------------------------------------------

def test_ds_store_round_trip(mk, tmp_path):
    path = tmp_path / ".DS_Store"
    mk.write_ds_store(str(path), b"ALIASBYTES", "Pacenote.app", "Read me first.txt")
    facts = mk.read_ds_store(str(path))
    loc = mk.icon_locations("Pacenote.app")
    assert facts["Iloc"] == loc
    assert facts["WindowBounds"] == mk.finder_window_settings()["WindowBounds"]
    assert facts["backgroundType"] == 2
    assert facts["backgroundImageAlias"] == b"ALIASBYTES"
    assert facts["iconSize"] == float(mk.ICON_SIZE)


# ---- the Read me first text ------------------------------------------------------------------------------------

def test_read_me_first_starts_with_the_instruction():
    lines = README.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("Pacenote {VERSION}")
    assert lines[2].startswith("1. Drag Pacenote to Applications")


def test_render_readme_fills_the_version(mk):
    out = mk.render_readme(README.read_text(encoding="utf-8"), "0.33.0")
    assert "{VERSION}" not in out and "Pacenote 0.33.0 (beta)" in out
    assert mk.render_readme("v {{VERSION}} and {VERSION}", "1.2.3") == "v 1.2.3 and 1.2.3"


# ---- check_dmg: pure verdicts -----------------------------------------------------------------------------------

def good_facts(mk):
    return {
        "entries": ["Pacenote.app", "Applications", "Read me first.txt", ".background", ".DS_Store"],
        "background_files": ["background.tiff"],
        "has_ds_store": True,
        "alias_target": "/Applications",
        "app_names": ["Pacenote.app"],
        "readme_first_step": "1. Drag Pacenote to Applications.",
        "ds": {
            "Iloc": mk.icon_locations("Pacenote.app"),
            "WindowBounds": mk.finder_window_settings()["WindowBounds"],
            "backgroundType": 2,
            "backgroundImageAlias": b"x",
        },
    }


def verdicts(chk, facts):
    return {name: ok for ok, name, _ in chk.evaluate(facts, "Pacenote.app")}


def test_check_passes_a_good_image(mk, chk):
    v = verdicts(chk, good_facts(mk))
    assert v and all(v.values()), v


@pytest.mark.parametrize("break_it,check", [
    (lambda f: f.update(has_ds_store=False), "ds_store"),
    (lambda f: f.update(background_files=[]), "background"),
    (lambda f: f.update(alias_target="/Volumes/Other/Applications"), "applications_alias"),
    (lambda f: f.update(alias_target=None), "applications_alias"),
    (lambda f: f.update(app_names=["LiveTips.app"]), "app_name"),
    (lambda f: f.update(app_names=["Pacenote.app", "Other.app"]), "app_name"),
    (lambda f: f.update(readme_first_step="1. Open it."), "read_me_first"),
    (lambda f: f["ds"]["Iloc"].update({"Applications": (10, 10)}), "layout"),
    (lambda f: f["ds"].update(backgroundType=0), "background_set"),
    (lambda f: f.update(ds=None), "layout"),
])
def test_check_fails_each_defect(mk, chk, break_it, check):
    f = good_facts(mk)
    break_it(f)
    assert verdicts(chk, f)[check] is False


def test_collect_facts_reads_a_staged_folder(mk, chk, tmp_path):
    (tmp_path / "Pacenote.app" / "Contents").mkdir(parents=True)
    (tmp_path / ".background").mkdir()
    (tmp_path / ".background" / "background.tiff").write_bytes(b"II*\x00")
    (tmp_path / "Read me first.txt").write_text("Pacenote 1 (beta)\n\n1. Drag Pacenote to Applications.\n", encoding="utf-8")
    try:
        os.symlink("/Applications", tmp_path / "Applications")
    except (OSError, NotImplementedError):
        pytest.skip("no symlinks here")
    mk.write_ds_store(str(tmp_path / ".DS_Store"), b"a", "Pacenote.app", "Read me first.txt")
    facts = chk.collect_facts(str(tmp_path))
    v = verdicts(chk, facts)
    assert all(v.values()), v
    assert facts["alias_target"] == "/Applications" and facts["app_names"] == ["Pacenote.app"]


def test_own_build_line_needs_no_readme(mk, chk):
    f = good_facts(mk)
    f["app_names"] = ["Pacenote Dev.app"]
    f["readme_first_step"] = None
    f["ds"]["Iloc"] = mk.icon_locations("Pacenote Dev.app", None)
    ok = {n: o for o, n, _ in chk.evaluate(f, "Pacenote Dev.app", need_readme=False)}
    assert all(ok.values()) and "read_me_first" not in ok


def test_check_cli_rejects_a_missing_path(chk):
    assert chk.main(["/no/such/place.dmg"]) == 2


# ---- the artifact gate's disk image step: what PB-206's offer needs ---------------------------------------------

@pytest.fixture(scope="module")
def gate():
    return _load("artifact_gate_pb244", TOOLS / "release" / "artifact_gate.py")


ATTACH_PLIST = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>system-entities</key><array>
<dict><key>content-hint</key><string>GUID_partition_scheme</string><key>dev-entry</key><string>/dev/disk9</string></dict>
<dict><key>content-hint</key><string>Apple_HFS</string><key>dev-entry</key><string>/dev/disk9s1</string>
<key>mount-point</key><string>/Volumes/Pacenote 0.33.0 1</string></dict>
</array></dict></plist>"""


def test_gate_reads_the_mount_point_from_hdiutil(gate):
    assert gate.parse_attach_mount_points(ATTACH_PLIST) == ["/Volumes/Pacenote 0.33.0 1"]
    assert gate.parse_attach_mount_points(b"hdiutil: attach failed") == []


@pytest.mark.parametrize("mp,ro,ok", [
    ("/Volumes/Pacenote 0.33.0", True, True),
    ("/Volumes/Pacenote 0.33.0", False, False),       # a writable volume is "the person's choice", no offer
    ("/private/var/folders/x/pn-chk-1", True, False),  # a -mountpoint temp folder proves nothing about /Volumes
    (None, True, False),
])
def test_gate_offer_location_matches_applocation(gate, mp, ro, ok):
    assert gate.disk_image_offer_verdict(mp, ro, "Pacenote.app")[0] is ok


def test_applocation_still_keys_the_offer_on_volumes_and_read_only():
    """The gate mirrors AppLocation.classify; if the Swift condition changes, this test points at the gate."""
    src = (ROOT / "app" / "Sources" / "LiveTipsCore" / "AppLocation.swift").read_text(encoding="utf-8")
    assert 'p.hasPrefix("/Volumes/") && isReadOnlyVolume { return .diskImage }' in src


def test_background_has_one_drawing_source():
    """make_background.py draws the pictures from make_dmg.py's numbers; the PowerShell file only calls it, so it
    cannot redraw them at a stale size (round 2: it had its own $H = 440 while the window is 468)."""
    ps1 = DMG_DIR / "make_background.ps1"
    if ps1.exists():
        src = ps1.read_text(encoding="utf-8")
        assert "make_background.py" in src
        assert "System.Drawing" not in src and not re.search(r"\$(W|H)\s*=\s*\d", src)


def test_gate_mounts_like_finder_and_checks_the_format(gate, monkeypatch, tmp_path):
    """Without -readonly the read-only check can fail for a writable image; the UDZO format line is reported too."""
    import types
    calls = []
    fake_chk = types.SimpleNamespace(
        image_format_line=lambda p: (False, "read_only_format", "image format UDRW"),
        check_folder=lambda root, app, readme: [])
    monkeypatch.setitem(sys.modules, "check_dmg", fake_chk)
    monkeypatch.setattr(gate, "sh", lambda args, **kw: (0, ""))

    def fake_run(args, **kw):
        calls.append(args)
        return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"stop here")
    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    dmg = tmp_path / "Pacenote.dmg"
    dmg.write_bytes(b"x")
    res = {n: ok for n, ok, _ in gate.check_dmg_image(str(dmg))}
    attach = [a for a in calls if "attach" in a]
    assert attach and "-readonly" not in attach[0] and "-mountpoint" not in attach[0]
    assert res["dmg-read_only_format"] is False


def test_gate_dmg_mode_rejects_bad_arguments(gate, capsys):
    assert gate.main(["artifact_gate.py", "--dmg"]) == 2
    assert gate.main(["artifact_gate.py", "--dmg", "/no/such/Pacenote.dmg"]) == 2
    assert gate.main(["artifact_gate.py", "--dmg", "x.dmg", "--app-name"]) == 2


# ---- the real image (Mac only) ---------------------------------------------------------------------------------

def _py():
    """The Mac's system python3 when there is one (the release scripts may run it), else this interpreter."""
    return "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable


def _stub_app(root, name):
    macos = Path(root) / name / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    (macos / "LiveTips").write_text("#!/bin/sh\n", encoding="utf-8")
    return str(Path(root) / name)


@pytest.mark.skipif(sys.platform != "darwin", reason="hdiutil and Finder data need macOS")
@pytest.mark.parametrize("app_name,with_readme", [("Pacenote.app", True), ("Pacenote Dev.app", False)])
def test_real_image_is_built_and_passes_check_dmg(mk, chk, capsys, tmp_path, app_name, with_readme):
    import subprocess
    app = _stub_app(tmp_path / "src", app_name)
    out = tmp_path / "out.dmg"
    cmd = [_py(), str(TOOLS / "make_dmg.py"), "--app", app, "--volname", "Pacenote T%d" % os.getpid(), "--out", str(out)]
    if with_readme:
        cmd += ["--readme", str(README), "--version", "0.0.0"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    # a download carries the quarantine attribute: the image must still mount and pass (PB-214 shape)
    gate = _load("artifact_gate_pb244", TOOLS / "release" / "artifact_gate.py")
    subprocess.run(["/usr/bin/xattr", "-w", "com.apple.quarantine", gate.QUARANTINE, str(out)], check=True, timeout=60)
    chk_cmd = [_py(), str(TOOLS / "check_dmg.py"), str(out), "--app-name", app_name] + ([] if with_readme else ["--no-readme"])
    c = subprocess.run(chk_cmd, capture_output=True, text=True, timeout=600)
    with capsys.disabled():
        print("\n[%s] python %s, make_dmg RC 0, check_dmg RC %d" % (app_name, subprocess.run(
            [_py(), "-c", "import sys;print(sys.version.split()[0])"], capture_output=True, text=True).stdout.strip(), c.returncode))
        print(c.stdout.rstrip())
    assert c.returncode == 0, c.stdout + c.stderr
    # criterion 4: the artifact gate mounts a quarantined copy under /Volumes and checks PB-206's precondition
    g_cmd = [_py(), str(TOOLS / "release" / "artifact_gate.py"), "--dmg", str(out), "--app-name", app_name] + (
        [] if with_readme else ["--no-readme"])
    a = subprocess.run(g_cmd, capture_output=True, text=True, timeout=600)
    with capsys.disabled():
        print("[%s] artifact_gate --dmg RC %d" % (app_name, a.returncode))
        print(a.stdout.rstrip())
    assert a.returncode == 0, a.stdout + a.stderr
    assert "PASS dmg-offer-location" in a.stdout and "WARN detach" not in a.stdout
