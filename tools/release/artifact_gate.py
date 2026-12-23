#!/usr/bin/env python3
"""PB-202: the artifact gate for a built LiveTips.app. No AI tokens, no network.

    python3 tools/release/artifact_gate.py <path to LiveTips.app> [variant]      (variant: pacenote by default)
    python3 tools/release/artifact_gate.py --dmg <Pacenote.dmg> [--app-name Pacenote.app] [--no-readme]      (PB-244)

The --dmg mode checks a disk image the way a download reaches a person: a copy gets the quarantine attribute and
hdiutil mounts it read-only at its default place under /Volumes (no -mountpoint). The volume must be what PB-206's
"Move to Applications" offer keys on (a path under /Volumes/ on a read-only volume, AppLocation.classify), then
tools/check_dmg.py checks the mounted folder (background, .DS_Store, the link to /Applications, the app name, Read me
first). Nothing is launched; the offer on screen is checked by a person on the Mac.

One line per check, "PASS <check>: <detail>" or "FAIL <check>: <detail>", then a summary; exit 0 only when every
check passes (1 = a check failed, 2 = bad arguments or not a Mac). Every check runs even after a failure, and an
exception, a missing tool or a timeout is a FAIL line, never a traceback and never a silent pass.

Checks: minos of every Mach-O slice <= MIN_OS (read from app/buildtools/bundle.sh, the one source); codesign
--verify --deep --strict; code signature identifiers of the app and both audiocap helpers; the files bundle.sh always
copies into the app; both audiocap helpers start with --help (from a copy that carries the quarantine attribute when
spctl says the build is notarized; a build that is not notarized runs them without quarantine and says the quarantine
part was skipped, so the gate never hangs on Gatekeeper or shows a dialog); a fresh APPROOT in a temp folder
(setup.sh install core, then setup.sh check core and the installed helper).

The checked .app is never written to and never launched: copies go to a temp folder, and only the two audiocap
helpers (which exit after --help) run. Python 3.9 compatible and stdlib only (the Mac's system python3 runs it).
"""
import fnmatch
import importlib.util
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUNDLE_SH = os.path.join(ROOT, "app", "buildtools", "bundle.sh")
VARIANTS = os.path.join(ROOT, "app", "variants")
SETUP_SH_REL = "Contents/Resources/setup.sh"
TIMEOUT = 60
# The value a browser download carries: `<flags>;<hex time>;<agent>;<uuid>`. PB-214 compared the shape with real
# downloads on the Mac (Chrome writes 0081; a Safari download was not available) and a DMG tagged with this shape
# propagated it to the copied app.
QUARANTINE = "0083;5fc0ffee;Safari;00000000-0000-0000-0000-000000000000"
NOT_NOTARIZED_REASON = ("PB-214: an unapproved quarantined helper of a not notarized build waits for the user's "
                        "Open Anyway, not a defect of the helper")

# Paths inside the app. From the copy lines of bundle.sh; the files it writes only when something is set
# (google_oauth.json, the icon, Sparkle's optional XPC parts) are left out on purpose.
REQUIRED_FILES = [
    "Contents/Info.plist",
    "Contents/MacOS/LiveTips",
    "Contents/Helpers/audiocap",
    "Contents/Frameworks/Sparkle.framework",
    "Contents/Resources/setup.sh",
    "Contents/Resources/tips/index.html",
    "Contents/Resources/tips/tokens.css",
    "Contents/Resources/tips/tips.css",
    "Contents/Resources/tips/feed.js",
    "Contents/Resources/tips/speakers.js",
    "Contents/Resources/tips/tips.js",
    "Contents/Resources/i18n/en.json",
    "Contents/Resources/i18n/uk.json",
    "Contents/Resources/core/VERSION",
    "Contents/Resources/core/config.json",
    "Contents/Resources/core/bin/lt",
    "Contents/Resources/core/bin/audiocap",
    "Contents/Resources/core/src/transcriber.py",
    "Contents/Resources/core/src/semantic.py",
    "Contents/Resources/core/src/fromfile.py",
    "Contents/Resources/core/src/fetchlink.py",
    "Contents/Resources/core/src/call_layout.py",
    "Contents/Resources/core/src/rehearsal_memory.py",
    "Contents/Resources/core/src/translate.py",
    "Contents/Resources/core/src/asr_choice.py",
    "Contents/Resources/core/src/heard_variants.py",       # PB-255: the transcriber imports it
    "Contents/Resources/core/src/language_offer.py",       # PB-267: the transcriber imports it
    "Contents/Resources/core/src/meeting_end.py",          # D10: the transcriber imports it (inactive on the Mac)
    "Contents/Resources/core/bin/read_delta.py",
    "Contents/Resources/engine/VERSION",
    "Contents/Resources/engine/rules",
    "Contents/Resources/engine/spikes/m0/livetips_m0",
    "Contents/Resources/python/recorder.lock",
    "Contents/Resources/python/tips.lock",
    "Contents/Resources/python/voices.lock",
    "Contents/Resources/google/picker.html",
    "Contents/Resources/skill/SKILL.md",
    "Contents/Resources/notion-mirror/mirror.py",
    "Contents/Resources/notion-mirror/run.sh",
    "Contents/Resources/notion-mirror/install.sh",
    "Contents/Resources/notion-mirror/README.md",
    "Contents/Resources/notion-mirror/README.uk.md",
    "Contents/Resources/notion-mirror/mirror.config.example.json",
]
# What bundle.sh copies with a wildcard: (folder in the app, repo folder it copies from, pattern, file inside a match).
# Expanded from the repo at run time, so a new font or language needs no edit here. A pattern that matches nothing in
# the repo stays in the list as is and fails, never passes silently.
GLOB_COPIES = [
    ("Contents/Resources/Fonts", "app/Resources/Fonts", "*.ttf", ""),
    ("Contents/Resources/Fonts", "app/Resources/Fonts", "OFL-*.txt", ""),
    ("Contents/Resources", "app/Resources/InfoPlist", "*.lproj", "InfoPlist.strings"),
    ("Contents/Resources/skill/references", "skill/references", "*.md", ""),
]


def required_files(root=ROOT):
    """REQUIRED_FILES plus every file a GLOB_COPIES entry expands to in the repo at `root`."""
    out = list(REQUIRED_FILES)
    for app_dir, src_dir, pattern, inner in GLOB_COPIES:
        src = os.path.join(root, *src_dir.split("/"))
        names = sorted(n for n in (os.listdir(src) if os.path.isdir(src) else []) if fnmatch.fnmatch(n, pattern))
        for name in names or [pattern]:
            out.append("/".join(p for p in (app_dir, name, inner) if p))
    return out

# Helpers that must start with --help and the code signature identifier each one gets from bundle.sh.
HELPERS = [
    ("Contents/Helpers/audiocap", ".audiocap"),
    ("Contents/Resources/core/bin/audiocap", ".recorder-audiocap"),
]

MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",   # thin, both byte orders
    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca",   # universal (fat)
}


# ---- pure logic (runs anywhere, tested over captured output) --------------------------------------------------------

def read_min_os(text):
    """MIN_OS from bundle.sh text: the first MIN_OS="x.y" assignment. None when absent."""
    m = re.search(r'^\s*MIN_OS="([0-9]+(?:\.[0-9]+)*)"', text, re.M)
    return m.group(1) if m else None


def ver_tuple(v):
    """'14.4' -> (14, 4); '14.4.0' equals '14.4' and '14.10' is above '14.4'. ValueError on anything else."""
    parts = [int(p) for p in str(v).strip().split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def newer_than(have, limit):
    return ver_tuple(have) > ver_tuple(limit)


def parse_minos(otool_text):
    """The minimum macOS of every slice in `otool -arch all -l` output: `minos` of LC_BUILD_VERSION (and of the newer
    version-min commands) and `version` of LC_VERSION_MIN_MACOSX only; the `version` lines of other commands
    (LC_SOURCE_VERSION, LC_ID_DYLIB, LC_LOAD_DYLIB) are not a minimum OS. Returns a list of version strings."""
    out, cmd = [], ""
    for line in otool_text.splitlines():
        w = line.split()
        if len(w) >= 2 and w[0] == "cmd":
            cmd = w[1]
        elif len(w) >= 2 and w[0] == "minos":
            out.append(w[1])
        elif len(w) >= 2 and w[0] == "version" and cmd == "LC_VERSION_MIN_MACOSX":
            out.append(w[1])
    return out


def minos_verdict(versions, min_os):
    """(ok, detail). No version found is a FAIL: a Mach-O whose minimum OS is unknown is not proven old enough."""
    if not versions:
        return False, "no minos found"
    bad = sorted({v for v in versions if newer_than(v, min_os)}, key=ver_tuple)
    if bad:
        return False, "minos %s is newer than %s" % (", ".join(bad), min_os)
    return True, "minos %s" % max(versions, key=ver_tuple)


def parse_identifier(codesign_text):
    """`Identifier=...` of `codesign -dv` output (it goes to stderr). None when absent."""
    m = re.search(r"^Identifier=(.+)$", codesign_text, re.M)
    return m.group(1).strip() if m else None


def missing_files(app, required=None):
    return [p for p in (required_files() if required is None else required) if not os.path.exists(os.path.join(app, p))]


def is_macho(path):
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        with open(path, "rb") as f:
            return f.read(4) in MACHO_MAGICS
    except OSError:
        return False


def macho_files(app):
    """Every Mach-O file under the app (by magic bytes: dylibs and frameworks without an exec bit count too)."""
    found = []
    for base, _dirs, files in os.walk(app):
        for n in files:
            p = os.path.join(base, n)
            if is_macho(p):
                found.append(p)
    return sorted(found)


def variant_bundle_id(variant, env=None):
    env = os.environ if env is None else env
    if env.get("LIVETIPS_BUNDLE_ID"):                 # bundle.sh honors it, so does the gate
        return env["LIVETIPS_BUNDLE_ID"]
    with open(os.path.join(VARIANTS, variant + ".json"), encoding="utf-8") as f:
        return json.load(f)["bundleID"]


# ---- checks (need a Mac and a built app) ----------------------------------------------------------------------------

def sh(args, timeout=TIMEOUT, env=None):
    """(rc, stdout + stderr). A missing tool or a timeout is rc 127 / 124 with a text, never an exception."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except FileNotFoundError:
        return 127, "%s not found" % args[0]
    except subprocess.TimeoutExpired:
        return 124, "%s timed out after %ss" % (args[0], timeout)


def check_minos(app, min_os):
    files = macho_files(app)
    if not files:
        return False, "no Mach-O file in the app"
    bad = []
    for f in files:
        rc, out = sh(["otool", "-arch", "all", "-l", f])
        rel = os.path.relpath(f, app)
        if rc != 0:
            bad.append("%s (otool rc %s: %s)" % (rel, rc, out.strip()[:80]))
            continue
        ok, why = minos_verdict(parse_minos(out), min_os)
        if not ok:
            bad.append("%s (%s)" % (rel, why))
    if bad:
        return False, "%d of %d Mach-O files: %s" % (len(bad), len(files), "; ".join(bad))
    return True, "%d Mach-O files, every slice <= %s" % (len(files), min_os)


def check_codesign(app):
    rc, out = sh(["codesign", "--verify", "--deep", "--strict", app])
    return rc == 0, "codesign --verify --deep --strict rc %s%s" % (rc, "" if rc == 0 else ": " + out.strip()[:200])


def check_identifiers(app, bundle_id):
    bad = []
    for rel, ident in [(".", bundle_id)] + [(r, bundle_id + s) for r, s in HELPERS]:
        target = app if rel == "." else os.path.join(app, rel)
        rc, out = sh(["codesign", "-dv", target])
        got = parse_identifier(out) if rc == 0 else None
        if got != ident:
            bad.append("%s is %s, want %s" % (rel if rel != "." else "app", got or "unsigned", ident))
    if bad:
        return False, "; ".join(bad)
    return True, "app and %d helpers carry %s identifiers" % (len(HELPERS), bundle_id)


def check_files(app):
    required = required_files()
    miss = missing_files(app, required)
    if miss:
        return False, "missing: " + ", ".join(miss)
    return True, "%d required files present" % len(required)


def check_engine_imports(app):
    """PB-348: every engine entry module's top-level imports are in the tips.lock the app installs from."""
    if not hasattr(sys, "stdlib_module_names"):
        return True, "skipped: this python3 is older than 3.10 (run tools/engine_imports.py on a newer one)"
    spec = importlib.util.spec_from_file_location("engine_imports", os.path.join(ROOT, "tools", "engine_imports.py"))
    ei = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ei)
    res = os.path.join(app, "Contents", "Resources")
    with open(os.path.join(res, "python", "tips.lock"), encoding="utf-8") as f:
        gaps = ei.static_gaps(f.read(), Path(res) / "engine" / "spikes" / "m0", launchers=[])
    if gaps:
        return False, "; ".join(gaps[:6])
    return True, "every entry module's imports are in tips.lock"


def check_info_plist(app, bundle_id, min_os):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception as e:  # noqa: BLE001 - any unreadable plist is one FAIL line
        return False, "Info.plist unreadable: %s" % e
    bad = []
    if info.get("CFBundleIdentifier") != bundle_id:
        bad.append("CFBundleIdentifier %s, want %s" % (info.get("CFBundleIdentifier"), bundle_id))
    lsmin = info.get("LSMinimumSystemVersion")
    try:
        if lsmin is None or ver_tuple(lsmin) != ver_tuple(min_os):
            bad.append("LSMinimumSystemVersion %s, want %s" % (lsmin, min_os))
    except ValueError:
        bad.append("LSMinimumSystemVersion %r is not a version" % lsmin)
    return (False, "; ".join(bad)) if bad else (True, "bundle id and LSMinimumSystemVersion %s" % min_os)


def copy_app(app, dest):
    rc, out = sh(["ditto", app, dest], timeout=300)
    if rc != 0:
        raise RuntimeError("ditto failed rc %s: %s" % (rc, out.strip()[:120]))


def is_notarized(rc, text):
    """True only when `spctl -a -t exec -vv` accepted the app as notarized. Fail safe: rejected, `Unnotarized Developer
    ID`, a missing spctl (127), a timeout (124), disabled assessments or empty output all mean not notarized."""
    return rc == 0 and re.search(r"^source=Notarized Developer ID\s*$", text, re.M) is not None


def notarization(app):
    """(notarized, short reason) for the app, from spctl (read only, never shows a dialog)."""
    rc, out = sh(["spctl", "-a", "-t", "exec", "-vv", app])
    src = re.search(r"^source=(.+)$", out, re.M)
    return is_notarized(rc, out), "spctl rc %s, %s" % (rc, src.group(1).strip() if src else out.strip()[:60] or "no output")


def run_helpers(copy, rels):
    """Problems of running every helper in `rels` with --help from `copy` (empty list when all answer with usage)."""
    bad = []
    for rel in rels:
        rc, out = sh([os.path.join(copy, rel), "--help"], timeout=20)
        if rc == 124:
            bad.append("%s timed out after 20s" % rel)
        elif rc != 0 or "usage" not in out.lower():
            bad.append("%s rc %s: %s" % (rel, rc, out.strip().replace("\n", " ")[:120]))
    return bad


def check_quarantined_helpers(copy, tmp):
    """Both helpers start with --help. A notarized build runs them from its own second copy that carries the quarantine
    attribute (what a downloaded app has). A build that is not notarized (today's beta) is never given the attribute:
    PB-214 proved on the Mac (macOS 27.2.1, ad-hoc build) that such a helper is not broken, it waits in `_dyld_start` for
    Gatekeeper's decision, which only the user's Open Anyway gives, so it cannot answer --help (rc 124) and a gate has
    no one to click. The helpers run from the copy with any quarantine removed (that still proves they start on this
    macOS), and the line says the quarantine part was skipped and why."""
    rels = [rel for rel, _s in HELPERS]
    notarized, why = notarization(copy)
    if not notarized:
        sh(["xattr", "-dr", "com.apple.quarantine", copy])   # ditto keeps a quarantine the source app may carry
        bad = run_helpers(copy, rels)
        if bad:
            return False, "; ".join(bad) + " (run without quarantine, build not notarized: %s)" % why
        return True, ("%d helpers answer --help; quarantine part skipped, build not notarized (%s); %s"
                      % (len(rels), why, NOT_NOTARIZED_REASON))
    qcopy = os.path.join(tmp, "quarantined", os.path.basename(copy))
    copy_app(copy, qcopy)                                   # fresh-approot keeps a copy without quarantine
    rc, out = sh(["xattr", "-wr", "com.apple.quarantine", QUARANTINE, qcopy])
    if rc != 0:
        # -r is not in every xattr; set it on the helpers themselves
        for rel in rels:
            rc, out = sh(["xattr", "-w", "com.apple.quarantine", QUARANTINE, os.path.join(qcopy, rel)])
            if rc != 0:
                return False, "could not set the quarantine attribute: %s" % out.strip()[:100]
    bad = run_helpers(qcopy, rels)
    if bad:
        return False, "; ".join(bad) + " (notarized build, quarantined copy)"
    return True, "%d helpers answer --help with the quarantine attribute (notarized: %s)" % (len(rels), why)


def check_fresh_approot(copy, tmp):
    """setup.sh install core into an empty APPROOT (no network step), then setup.sh check core and the installed helper."""
    approot = os.path.join(tmp, "approot")
    os.makedirs(approot)
    res = os.path.join(copy, "Contents", "Resources")
    env = dict(os.environ, APPROOT=approot, BUNDLE=res, PACENOTE_INSTALL_STAGE=os.path.join(tmp, "stage"))
    os.makedirs(env["PACENOTE_INSTALL_STAGE"])
    rc, out = sh(["/bin/bash", os.path.join(res, "setup.sh"), "install", "core"], env=env)
    if rc != 0:
        return False, "install core rc %s: %s" % (rc, out.strip()[-160:])
    rc, out = sh(["/bin/bash", os.path.join(res, "setup.sh"), "check", "core"], env=env)
    verdict = [l for l in out.splitlines() if l.startswith(("OK", "MISSING"))]
    if rc != 0 or not verdict or not verdict[-1].startswith("OK"):
        return False, "check core after install: %s" % (verdict[-1] if verdict else out.strip()[-120:])
    rc, out = sh([os.path.join(approot, "bin", "audiocap"), "--help"], timeout=20)
    if rc != 0 or "usage" not in out.lower():
        return False, "installed bin/audiocap --help rc %s: %s" % (rc, out.strip()[:100])
    return True, "install core, check core (%s) and the installed audiocap in a fresh APPROOT" % verdict[-1]


# ---- the disk image (PB-244) ----------------------------------------------------------------------------------------

def parse_attach_mount_points(plist_bytes):
    """Mount points from `hdiutil attach -plist` stdout (system-entities[].mount-point). [] for unreadable output."""
    try:
        data = plistlib.loads(plist_bytes)
    except Exception:  # noqa: BLE001 - garbage in is "no mount point", which the caller turns into a FAIL line
        return []
    return [e["mount-point"] for e in data.get("system-entities", []) if isinstance(e, dict) and e.get("mount-point")]


def disk_image_offer_verdict(mount_point, read_only, app_name="Pacenote.app"):
    """(ok, detail): the app on this volume is what AppLocation.classify calls .diskImage (a path under /Volumes/ on a
    read-only volume), so PB-206's Move to Applications offer is shown when it is started from the image."""
    app_path = os.path.join(mount_point or "", app_name)
    under = bool(mount_point) and app_path.startswith("/Volumes/")
    detail = "%s, %s volume" % (app_path, "read-only" if read_only else "writable")
    if under and read_only:
        return True, detail + ": a disk image for PB-206's offer"
    why = [] if under else ["not under /Volumes/"]
    if not read_only:
        why.append("not read-only")
    return False, detail + ": " + " and ".join(why) + ", PB-206 would not offer Move to Applications"


ATTACH_ARGS = ["/usr/bin/hdiutil", "attach", "-nobrowse", "-noautoopen", "-noverify"]


def _detach(mount_point):
    """Detach, retry with -force; a WARN line when it still fails (never silent)."""
    out = ""
    for args in (["/usr/bin/hdiutil", "detach", mount_point], ["/usr/bin/hdiutil", "detach", "-force", mount_point]):
        for _ in range(3):
            rc, out = sh(args)
            if rc == 0:
                return True
    print("WARN detach: %s still mounted: %s" % (mount_point, out.strip()[:160]))
    return False


def check_dmg_image(dmg, app_name="Pacenote.app", need_readme=True):
    """List of (name, ok, detail) for a .dmg on a Mac: quarantined copy, format UDZO, mounted as Finder would (no
    -readonly) under /Volumes, the volume read-only, then the check_dmg checks."""
    tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import check_dmg  # noqa: E402 - lazy, so the .app gate never depends on the DMG tools

    out = []
    tmp = tempfile.mkdtemp(prefix="artifact-gate-dmg-")
    mount_point = None
    try:
        copy = os.path.join(tmp, os.path.basename(dmg))
        shutil.copyfile(dmg, copy)
        rc, msg = sh(["xattr", "-w", "com.apple.quarantine", QUARANTINE, copy])
        out.append(("dmg-quarantine", rc == 0, "copy carries com.apple.quarantine" if rc == 0
                    else "xattr rc %s: %s" % (rc, msg.strip()[:120])))
        ok, name, detail = check_dmg.image_format_line(copy)
        out.append(("dmg-" + name, ok, detail))
        try:
            # No -readonly: the volume is mounted the way Finder mounts a download, so the read-only check below can
            # fail for a writable image format instead of always passing.
            r = subprocess.run(ATTACH_ARGS + ["-plist", copy], capture_output=True, timeout=300)
            rc, plist, err = r.returncode, r.stdout, r.stderr.decode("utf-8", "replace")
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, plist, err = 124, b"", str(e)
        points = parse_attach_mount_points(plist) if rc == 0 else []
        if not points:
            out.append(("dmg-mount", False, "hdiutil attach rc %s: %s" % (rc, err.strip()[-160:] or "no mount point")))
            return out
        mount_point = points[0]
        read_only = bool(os.statvfs(mount_point).f_flag & os.ST_RDONLY)
        ok, detail = disk_image_offer_verdict(mount_point, read_only, app_name)
        app_q = sh(["xattr", "-p", "com.apple.quarantine", os.path.join(mount_point, app_name)])
        detail += "; app quarantine %s" % ("set" if app_q[0] == 0 else "not reported")
        out.append(("dmg-offer-location", ok, detail))
        for ok, name, detail in check_dmg.check_folder(mount_point, app_name, need_readme):
            out.append(("dmg-" + name, ok, detail))
        return out
    except Exception as e:  # noqa: BLE001 - one FAIL line, never a traceback
        out.append(("dmg", False, "%s: %s" % (type(e).__name__, e)))
        return out
    finally:
        if mount_point:
            _detach(mount_point)
        shutil.rmtree(tmp, ignore_errors=True)


def dmg_main(argv):
    """argv after --dmg: <path> [--app-name NAME] [--no-readme]."""
    args = list(argv)
    need_readme = "--no-readme" not in args
    args = [a for a in args if a != "--no-readme"]
    app_name = "Pacenote.app"
    if "--app-name" in args:
        i = args.index("--app-name")
        if i + 1 >= len(args):
            print("FAIL args: --app-name needs a value")
            return 2
        app_name = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1 or not os.path.isfile(args[0]):
        print("FAIL dmg: usage --dmg <Pacenote.dmg> [--app-name Pacenote.app] [--no-readme]")
        return 2
    if sys.platform != "darwin":
        print("FAIL platform: the gate needs a Mac (hdiutil, xattr)")
        return 2
    dmg = os.path.abspath(args[0])
    print("artifact gate: disk image %s, app %s" % (dmg, app_name))
    results = []
    for name, ok, detail in check_dmg_image(dmg, app_name, need_readme):
        print("%s %s: %s" % ("PASS" if ok else "FAIL", name, detail))
        results.append((name, ok))
    sys.stdout.flush()
    print(summary(results))
    return 1 if any(not ok for _n, ok in results) else 0


# ---- driver -------------------------------------------------------------------------------------------------------

def guarded(name, fn, *a):
    try:
        ok, detail = fn(*a)
    except Exception as e:  # noqa: BLE001 - a crashing check must be a FAIL line
        ok, detail = False, "%s: %s" % (type(e).__name__, e)
    print("%s %s: %s" % ("PASS" if ok else "FAIL", name, detail))
    sys.stdout.flush()
    return ok


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__.split("\n\n")[0])
        return 2
    if argv[1] == "--dmg":
        return dmg_main(argv[2:])
    app =os.path.abspath(argv[1])
    variant = argv[2] if len(argv) > 2 else os.environ.get("LIVETIPS_VARIANT", "pacenote")
    if sys.platform != "darwin":
        print("FAIL platform: the gate needs a Mac (otool, codesign, ditto, xattr)")
        return 2
    if not os.path.isdir(os.path.join(app, "Contents")):
        print("FAIL app: %s is not an .app folder" % app)
        return 2
    try:
        bundle_id = variant_bundle_id(variant)
    except (OSError, KeyError, ValueError) as e:
        print("FAIL variant: %s (%s)" % (variant, e))
        return 2
    try:
        with open(BUNDLE_SH, encoding="utf-8") as f:
            min_os = read_min_os(f.read())
    except OSError:
        min_os = None
    if not min_os:
        print("FAIL min-os: MIN_OS not found in %s" % BUNDLE_SH)
        return 2
    print("artifact gate: %s, variant %s, bundle id %s, MIN_OS %s" % (app, variant, bundle_id, min_os))
    results = [
        ("files", guarded("files", check_files, app)),
        ("minos", guarded("minos", check_minos, app, min_os)),
        ("codesign", guarded("codesign", check_codesign, app)),
        ("identifiers", guarded("identifiers", check_identifiers, app, bundle_id)),
        ("info-plist", guarded("info-plist", check_info_plist, app, bundle_id, min_os)),
        ("engine-imports", guarded("engine-imports", check_engine_imports, app)),
    ]
    tmp = tempfile.mkdtemp(prefix="artifact-gate-")
    try:
        copy = os.path.join(tmp, os.path.basename(app))
        try:
            copy_app(app, copy)
            results.append(("helpers-quarantine", guarded("helpers-quarantine", check_quarantined_helpers, copy, tmp)))
            results.append(("fresh-approot", guarded("fresh-approot", check_fresh_approot, copy, tmp)))
        except Exception as e:  # noqa: BLE001
            print("FAIL copy: %s" % e)
            results.append(("copy", False))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(summary(results))
    return 1 if any(not ok for _n, ok in results) else 0


def summary(results):
    """The last line. It names the failed checks, so a runner that keeps only the tail of the output still shows them."""
    failed = [n for n, ok in results if not ok]
    if failed:
        return "artifact gate: FAIL (%d checks, %d failed: %s)" % (len(results), len(failed), ", ".join(failed))
    return "artifact gate: PASS (%d checks, 0 failed)" % len(results)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
