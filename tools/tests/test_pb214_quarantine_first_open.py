"""PB-214: the app and its helpers after a real download (quarantine, Gatekeeper).

What the Mac run found (docs/qa/PB-214-qa.md): a helper of an ad-hoc signed app that carries com.apple.quarantine and
has not been approved by the user waits in `_dyld_start` for Gatekeeper and never answers, from /Applications and from
the mounted DMG alike. The app never starts such a helper: it runs the recorder core from APPROOT (a copy that
setup.sh strips of the quarantine). These tests keep that true. The static ones run anywhere; the last one needs a Mac.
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
SETUP_SH = ROOT / "app" / "Resources" / "setup.sh"
SWIFT_DIR = ROOT / "app" / "Sources" / "LiveTips"
_spec = importlib.util.spec_from_file_location("artifact_gate", ROOT / "tools" / "release" / "artifact_gate.py")
g = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(g)

QUARANTINE = "0083;6b19d89d;Safari;EBF1B4CF-AB3F-4006-811A-08BF1F4885D7"


def test_setup_sh_strips_quarantine_from_the_installed_core_after_copying_it():
    text = SETUP_SH.read_text(encoding="utf-8")
    body = text.split("install:core)", 1)[1].split(";;", 1)[0]
    strip = re.search(r'xattr -dr com\.apple\.quarantine "\$APPROOT/bin" "\$APPROOT/src"', body)
    assert strip, "install:core must strip the quarantine from APPROOT/bin and APPROOT/src"
    assert body.index('mv -f "$APPROOT/bin/.$n.new"') < strip.start(), "strip after the binaries are in place"


def test_only_the_dev_capture_test_runs_the_bundle_helper():
    # A helper started from inside the downloaded bundle hangs until the user approves the app. The engine, the probe
    # and the input list use APPROOT/bin/audiocap; only `--capture-test` (a developer command, launched through
    # LaunchServices after the first open) may name the bundle's Contents/Helpers/audiocap.
    users = sorted(p.name for p in SWIFT_DIR.rglob("*.swift")
                   if "Contents/Helpers/audiocap" in p.read_text(encoding="utf-8"))
    # PB-205 reads the bundled helper's Mach-O header (its minimum macOS) in CallEngine and SystemProbe; reading is
    # fine, starting it is not: neither file may hand that path to a Process or to probeHelper.
    assert users == ["CallEngine.swift", "SystemProbe.swift", "main.swift"], users
    probe = (SWIFT_DIR / "SystemProbe.swift").read_text(encoding="utf-8").split("static func systemCheck()", 1)[1][:900]
    assert "probeHelper" not in probe and "Process()" not in probe
    main = (SWIFT_DIR / "main.swift").read_text(encoding="utf-8")
    assert re.search(r"func captureTest\(seconds: Int\) \{\s*\n\s*let helper = Bundle\.main\.bundleURL", main)


def test_call_engine_probes_the_approot_copy_not_the_bundle():
    text = (SWIFT_DIR / "CallEngine.swift").read_text(encoding="utf-8")
    probe = text.split("func ensureAudioHelper()", 1)[1][:400]
    assert 'appendingPathComponent("bin/audiocap")' in probe and "Helpers" not in probe


def test_verify_core_strips_the_quarantine_of_every_core_file_it_copies_back():
    # FileManager.copyItem keeps com.apple.quarantine (checked on the Mac), so a restored bin/audiocap would carry it
    # and hang under Gatekeeper, and the 4 s probe of ensureAudioHelper counts a still-running helper as fine.
    text = (SWIFT_DIR / "CallEngine.swift").read_text(encoding="utf-8")
    body = text.split("func verifyCore()", 1)[1].split("\n    }\n", 1)[0]
    copy = body.index("try fm.copyItem(atPath: src, toPath: tmp)")
    strip = body.index('removexattr(tmp, "com.apple.quarantine", 0)')
    replace = body.index("fm.replaceItemAt(")
    assert copy < strip < replace


def test_gate_line_for_an_unapproved_build_names_the_proven_reason(monkeypatch, tmp_path):
    calls = []

    def fake(args, timeout=None, env=None):
        args = [str(a) for a in args]
        calls.append(args)
        if args[0] == "spctl":
            return 3, "/x/LiveTips.app: rejected\nsource=no usable signature\n"
        if args[-1] == "--help":
            return 0, "usage: audiocap [--help]"
        return 0, ""

    monkeypatch.setattr(g, "sh", fake)
    ok, why = g.check_quarantined_helpers(str(tmp_path / "LiveTips.app"), str(tmp_path))
    assert ok, why
    assert "quarantine part skipped" in why and "Open Anyway" in why and "PB-214" in why
    assert not [c for c in calls if c[0] == "xattr" and c[1] in ("-w", "-wr")]   # no quarantine, so no 20 s hang, no dialog


def test_quarantine_value_has_the_shape_of_a_browser_download():
    assert re.fullmatch(r"[0-9a-f]{4};[0-9a-f]{1,8};[A-Za-z]+;[0-9A-Fa-f-]{36}", g.QUARANTINE)


@pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS xattr")
def test_install_core_from_a_quarantined_bundle_leaves_no_quarantine(tmp_path):
    bundle = tmp_path / "Resources"
    (bundle / "core" / "src").mkdir(parents=True)
    (bundle / "core" / "bin").mkdir()
    for rel, body in {"core/src/transcriber.py": "x = 1\n", "core/bin/audiocap": "#!/bin/sh\necho usage\n",
                      "core/config.json": "{}\n", "core/VERSION": "0.0.0-1\n"}.items():
        (bundle / rel).write_text(body, encoding="utf-8")
    subprocess.run(["xattr", "-wr", "com.apple.quarantine", QUARANTINE, str(bundle)], check=True)
    # premise: a plain copy of a quarantined file keeps the quarantine
    plain = tmp_path / "plain-cp"
    shutil.copy(bundle / "core" / "bin" / "audiocap", plain)
    assert subprocess.run(["xattr", "-p", "com.apple.quarantine", str(plain)], capture_output=True).returncode == 0
    approot, stage = tmp_path / "approot", tmp_path / "stage"
    approot.mkdir(); stage.mkdir()
    env = dict(os.environ, APPROOT=str(approot), BUNDLE=str(bundle), PACENOTE_INSTALL_STAGE=str(stage))
    r = subprocess.run(["/bin/bash", str(SETUP_SH), "install", "core"], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    for rel in ("bin/audiocap", "src/transcriber.py"):
        q = subprocess.run(["xattr", "-p", "com.apple.quarantine", str(approot / rel)], capture_output=True)
        assert q.returncode != 0, "%s kept the quarantine" % rel
    assert subprocess.run([str(approot / "bin" / "audiocap")], capture_output=True, timeout=20).returncode == 0
