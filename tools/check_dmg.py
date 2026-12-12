#!/usr/bin/env python3
"""PB-244: the release gate's check of a Pacenote disk image. No network, nothing is written to the image.

    python3 tools/check_dmg.py <Pacenote.dmg | a mounted volume folder> [--app-name Pacenote.app] [--no-readme]

A .dmg is mounted read-only (no Finder browse, no auto-open) at a temp mount point and detached in every case.
One line per check, "PASS <check>: <detail>" or "FAIL <check>: <detail>"; exit 0 only when all pass, 1 when a check
failed, 2 for a bad argument. Checks: .DS_Store present; .background holds the picture; Applications is a link to
/Applications; exactly one app and it has the expected name; "Read me first.txt" starts with the install step; the
.DS_Store puts the app left of Applications on one row, in the fixed window, with a background picture set.

The facts are collected first and judged after (collect_facts, evaluate), so the judging runs and is tested without a
Mac. Stdlib plus the vendored ds_store (the Mac test runs the CLI with the system /usr/bin/python3).
--no-readme skips the Read me first check for a build line that ships none (the own build).
"""
import os
import plistlib
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_dmg as md  # noqa: E402

TIMEOUT = 120


def collect_facts(root):
    entries = sorted(os.listdir(root))
    bg_dir = os.path.join(root, md.BACKGROUND_DIR)
    link = os.path.join(root, md.APPLICATIONS)
    alias_target = os.readlink(link) if os.path.islink(link) else None
    readme_step = None
    readme = os.path.join(root, md.README_NAME)
    if os.path.isfile(readme):
        with open(readme, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.strip().startswith("1."):
                    readme_step = line.strip()
                    break
    ds = None
    ds_path = os.path.join(root, ".DS_Store")
    if os.path.isfile(ds_path):
        try:
            ds = md.read_ds_store(ds_path)
        except Exception:  # noqa: BLE001 - an unreadable .DS_Store is a failed check, not a traceback
            ds = None
    return {
        "entries": entries,
        "background_files": sorted(os.listdir(bg_dir)) if os.path.isdir(bg_dir) else [],
        "has_ds_store": os.path.isfile(ds_path),
        "alias_target": alias_target,
        "app_names": [e for e in entries if e.endswith(".app")],
        "readme_first_step": readme_step,
        "ds": ds,
    }


def evaluate(facts, app_name="Pacenote.app", need_readme=True):
    """List of (ok, check, detail). need_readme=False for a build line that ships no Read me first."""
    out = []

    def add(ok, name, detail):
        out.append((bool(ok), name, detail))

    add(facts["has_ds_store"], "ds_store", ".DS_Store " + ("present" if facts["has_ds_store"] else "missing"))
    bg = facts["background_files"]
    add(bg, "background", "%s/ holds %s" % (md.BACKGROUND_DIR, ", ".join(bg) if bg else "nothing"))
    target = facts["alias_target"]
    add(target == "/Applications", "applications_alias",
        "%s -> %s" % (md.APPLICATIONS, target if target else "not a link"))
    apps = facts["app_names"]
    add(apps == [app_name], "app_name", "apps on the image: %s (expected %s)" % (", ".join(apps) or "none", app_name))
    step = facts["readme_first_step"] or ""
    if need_readme:
        add(md.LINE_EN in step, "read_me_first", "first step: %s" % (step or "no Read me first.txt"))

    ds = facts["ds"]
    if not ds:
        add(False, "layout", ".DS_Store missing or unreadable")
        add(False, "background_set", ".DS_Store missing or unreadable")
        return out
    loc = ds.get("Iloc", {})
    app_pt, apps_pt = loc.get(app_name), loc.get(md.APPLICATIONS)
    ok = bool(app_pt and apps_pt and app_pt[0] < apps_pt[0] and app_pt[1] == apps_pt[1])
    bounds = ds.get("WindowBounds")
    expected = md.finder_window_settings()["WindowBounds"]
    add(ok and bounds == expected, "layout",
        "%s at %s, Applications at %s, window %s" % (app_name, app_pt, apps_pt, bounds))
    add(ds.get("backgroundType") == 2 and bool(ds.get("backgroundImageAlias")), "background_set",
        "backgroundType %s, alias %s" % (ds.get("backgroundType"), "set" if ds.get("backgroundImageAlias") else "missing"))
    return out


def check_folder(root, app_name="Pacenote.app", need_readme=True):
    return evaluate(collect_facts(root), app_name, need_readme)


def image_format_line(path):
    """(ok, "read_only_format", detail): PB-206's "Move to Applications" offer keys on a read-only volume under
    /Volumes; a compressed UDZO image always mounts read-only, a writable one would not. macOS only (hdiutil)."""
    fmt = "unknown"
    info = subprocess.run(["/usr/bin/hdiutil", "imageinfo", "-plist", path], capture_output=True, timeout=TIMEOUT)
    if info.returncode == 0:
        fmt = str(plistlib.loads(info.stdout).get("Format", "unknown"))
    return (fmt == "UDZO", "read_only_format", "image format %s (UDZO mounts read-only, which PB-206's offer needs)" % fmt)


def check_image(path, app_name="Pacenote.app", need_readme=True):
    """Mount a .dmg read-only, check it, always detach. A folder is checked in place."""
    if os.path.isdir(path):
        return check_folder(path, app_name, need_readme)
    if sys.platform != "darwin":
        return [(False, "mount", "mounting a .dmg needs macOS; pass a mounted folder instead")]
    mnt = tempfile.mkdtemp(prefix="pn-chk-")
    attached = False
    try:
        format_line = image_format_line(path)
        r = subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-noverify",
                            "-plist", "-mountpoint", mnt, path], capture_output=True, timeout=TIMEOUT)
        if r.returncode != 0:
            return [(False, "mount", "hdiutil attach RC %d: %s" % (r.returncode, r.stderr.decode("utf-8", "replace").strip()[-200:]))]
        attached = True
        return [format_line] + check_folder(mnt, app_name, need_readme)
    except Exception as e:  # noqa: BLE001 - a timeout or odd image is a FAIL line, never a traceback
        return [(False, "check", "%s: %s" % (type(e).__name__, e))]
    finally:
        if attached:
            for force in (False, True):
                ok = False
                for _ in range(3):
                    d = subprocess.run(["/usr/bin/hdiutil", "detach", mnt] + (["-force"] if force else []),
                                       capture_output=True, timeout=TIMEOUT)
                    if d.returncode == 0:
                        ok = True
                        break
                if ok:
                    break
            if not ok:
                print("WARN detach: %s still mounted (hdiutil detach -force failed)" % mnt)
        try:
            os.rmdir(mnt)
        except OSError:
            pass


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    app_name = "Pacenote.app"
    need_readme = "--no-readme" not in argv
    argv = [a for a in argv if a != "--no-readme"]
    if "--app-name" in argv:
        i = argv.index("--app-name")
        try:
            app_name = argv[i + 1]
            del argv[i:i + 2]
        except IndexError:
            print("check_dmg: --app-name needs a value", file=sys.stderr)
            return 2
    if len(argv) != 1 or not os.path.exists(argv[0]):
        print("usage: check_dmg.py <Pacenote.dmg | mounted folder> [--app-name Pacenote.app] [--no-readme]",
              file=sys.stderr)
        return 2
    results = check_image(argv[0], app_name, need_readme)
    for ok, name, detail in results:
        print("%s %s: %s" % ("PASS" if ok else "FAIL", name, detail))
    failed = sum(1 for ok, _, _ in results if not ok)
    print("%d checks, %d failed" % (len(results), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
