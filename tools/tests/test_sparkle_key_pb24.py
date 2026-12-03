"""PB-24 (SEC-02, security audit 2026-11-16): the Sparkle key. The private key is never in the repo or a build log;
the build stops without the public key (unless a developer build says PACENOTE_SPARKLE_OFF=1); with the public key
the app's Info.plist carries SUPublicEDKey, so Sparkle installs only updates signed with the matching private key.
The build itself is never run here: only buildtools/sparkle_keys.sh, which bundle.sh runs before `swift build`."""
import base64
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
KEYS = APP / "buildtools" / "sparkle_keys.sh"
BUNDLE = APP / "buildtools" / "bundle.sh"
PUBLIC = base64.b64encode(bytes(range(32))).decode()        # a made-up public key: 32 bytes


def run(**env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("PACENOTE_SPARKLE")}
    e.update(env)
    return subprocess.run(["bash", str(KEYS)], capture_output=True, text=True, env=e, timeout=30)


def test_no_public_key_stops_the_build():
    r = run()
    assert r.returncode == 1 and r.stdout == ""
    assert "PACENOTE_SPARKLE_PUBLIC_KEY" in r.stderr and "PACENOTE_SPARKLE_OFF=1" in r.stderr


def test_developer_build_may_turn_updates_off():
    r = run(PACENOTE_SPARKLE_OFF="1")
    assert r.returncode == 0 and r.stdout.strip() == ""
    # the line the release skill looks for in the build log stays the same
    assert "sparkle: no PACENOTE_SPARKLE_PUBLIC_KEY in the environment, updates are off in this build" in r.stderr


def test_malformed_key_stops_the_build_even_with_off():
    for bad in ("not-a-key", base64.b64encode(b"x" * 64).decode(), PUBLIC[:-4]):
        r = run(PACENOTE_SPARKLE_PUBLIC_KEY=bad, PACENOTE_SPARKLE_OFF="1")
        assert r.returncode == 1 and r.stdout == "", bad
        assert bad not in r.stderr                                  # the value never goes to the log


def test_public_key_goes_into_info_plist_and_not_into_the_log():
    r = run(PACENOTE_SPARKLE_PUBLIC_KEY=PUBLIC)
    assert r.returncode == 0, r.stderr
    assert f"<key>SUPublicEDKey</key><string>{PUBLIC}</string>" in r.stdout
    assert "<key>SUFeedURL</key><string>https://pacenote.bodco.pm/appcast.xml</string>" in r.stdout
    assert PUBLIC not in r.stderr


def test_key_with_spaces_or_crlf_goes_into_info_plist_clean():
    for padded in (PUBLIC + "\r", " " + PUBLIC, PUBLIC + "\r\n", "\t" + PUBLIC + " "):
        r = run(PACENOTE_SPARKLE_PUBLIC_KEY=padded)
        assert r.returncode == 0, r.stderr
        assert f"<key>SUPublicEDKey</key><string>{PUBLIC}</string>" in r.stdout, repr(padded)
    blank = run(PACENOTE_SPARKLE_PUBLIC_KEY=" \r\n")
    assert blank.returncode == 1 and blank.stdout == ""          # only spaces is a missing key: the build stops


def test_bundle_checks_the_key_before_building():
    sh = BUNDLE.read_text()
    check = sh.index('bash "$HERE/buildtools/sparkle_keys.sh"')
    assert check < sh.index("swift build") and "$SPARKLE_KEYS" in sh
    # bundle.sh never takes a private key or runs the signing tool
    for s in (sh, KEYS.read_text()):
        assert "sign_update" not in s and "ed-key" not in s and "PRIVATE_KEY" not in s


def test_app_turns_updates_off_without_the_public_key():
    src = (APP / "Sources" / "LiveTips" / "UpdateService.swift").read_text()
    assert re.search(r'i\["SUPublicEDKey"\].*isEmpty', src)


def test_no_private_key_in_the_repo():
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
    flag = "--ed-" + "key-file"                    # built here, so this file does not match itself
    pem = "PRIVATE " + "KEY-----"
    hits = []
    for f in filter(None, files.split("\0")):
        p = ROOT / f
        if not p.is_file() or p.stat().st_size > 5_000_000:
            continue
        try:
            t = p.read_text(errors="ignore")
        except OSError:
            continue
        if flag in t or pem in t:
            hits.append(f)
    assert hits == []
