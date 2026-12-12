#!/usr/bin/env python3
"""PB-244: make the Pacenote disk image with an install window, with no manual Finder step and no Finder AppleScript.

    python3 tools/make_dmg.py --app <path>/Pacenote.app --volname "Pacenote 0.33.0" --out <path>/Pacenote-0.33.0.dmg
                              [--readme "app/buildtools/dmg/Read me first.txt"] [--version 0.33.0]
                              [--background-dir tools/dmg]

The image opens a Finder window of a fixed size: Pacenote on the left, the Applications link on the right, a background
with an arrow and the line "Drag Pacenote to Applications" (Ukrainian under it). The window is described in a
.DS_Store that this script writes itself (tools/dmg/vendor: ds_store and mac_alias, MIT, the same pair dmgbuild uses),
so it runs from an SSH session where no Finder is available. The image is built on a writable copy, the .DS_Store is
written last (the background alias is made from the mounted file), then the copy is converted to a compressed UDZO.

Image contents: <app name>, Applications (a link to /Applications), "Read me first.txt" (when --readme is given),
.background/background.tiff (the 1x and 2x pictures of tools/dmg joined by tiffutil) and .DS_Store.

The pure parts (layout numbers, the .DS_Store writer and reader) run anywhere; building needs macOS (hdiutil, ditto,
tiffutil). The vendored libraries need no install; the Mac test runs the CLI with the system /usr/bin/python3.
"""
import argparse
import math
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "dmg", "vendor")
DMG_DIR = os.path.join(HERE, "dmg")

# One source for the picture and the Finder layout (tools/dmg/make_background.py draws from the same numbers).
WINDOW_ORIGIN = (200, 120)
WINDOW_SIZE = (640, 468)            # the 1x background is exactly this; the 2x picture is double
# Finder's WindowBounds may or may not include the 28 pt title bar, so everything sits in the top SAFE_HEIGHT and the
# strip below it is plain paper: the window is right either way.
SAFE_HEIGHT = 440
ICON_SIZE = 96
TEXT_SIZE = 13
APP_CENTER = (170, 190)             # icon centers (Finder's Iloc is the center of the icon)
APPLICATIONS_CENTER = (470, 190)
README_CENTER = (320, 365)
LINE_EN = "Drag Pacenote to Applications"
LINE_UK = "Перетягніть Pacenote в Applications"
APPLICATIONS = "Applications"
README_NAME = "Read me first.txt"
BACKGROUND_DIR = ".background"
BACKGROUND_NAME = "background.tiff"
TIMEOUT = 300


def _vendor():
    if VENDOR not in sys.path:
        sys.path.insert(0, VENDOR)


def icon_locations(app_name, readme_name=README_NAME):
    """Finder icon centers by item name (no readme entry when the image has none)."""
    loc = {app_name: APP_CENTER, APPLICATIONS: APPLICATIONS_CENTER}
    if readme_name:
        loc[readme_name] = README_CENTER
    return loc


def finder_window_settings():
    """The bwsp record: a fixed window with no toolbar, sidebar, path bar or status bar."""
    x, y = WINDOW_ORIGIN
    w, h = WINDOW_SIZE
    return {
        "WindowBounds": "{{%d, %d}, {%d, %d}}" % (x, y, w, h),
        "ShowStatusBar": False,
        "ShowToolbar": False,
        "ShowPathbar": False,
        "ShowSidebar": False,
        "ShowTabView": False,
        "ContainerShowSidebar": False,
        "PreviewPaneVisibility": False,
        "SidebarWidth": 0,
    }


def icon_view_settings(alias_bytes):
    """The icvp record: icon view, no sorting, our icon size, the background picture given by an alias."""
    return {
        "viewOptionsVersion": 1,
        "backgroundType": 2,
        "backgroundImageAlias": alias_bytes,
        "backgroundColorRed": 1.0,
        "backgroundColorGreen": 1.0,
        "backgroundColorBlue": 1.0,
        "gridOffsetX": 0.0,
        "gridOffsetY": 0.0,
        "gridSpacing": 100.0,
        "arrangeBy": "none",
        "showIconPreview": True,
        "showItemInfo": False,
        "labelOnBottom": True,
        "textSize": float(TEXT_SIZE),
        "iconSize": float(ICON_SIZE),
        "scrollPositionX": 0.0,
        "scrollPositionY": 0.0,
    }


def write_ds_store(path, alias_bytes, app_name, readme_name=README_NAME):
    _vendor()
    from ds_store import DSStore
    with DSStore.open(path, "w+") as d:
        d["."]["vSrn"] = ("long", 1)
        d["."]["bwsp"] = finder_window_settings()
        d["."]["icvp"] = icon_view_settings(alias_bytes)
        d["."]["icvl"] = (b"type", b"icnv")
        for name, point in icon_locations(app_name, readme_name).items():
            d[name]["Iloc"] = point


def read_ds_store(path):
    """The facts the layout promises: Iloc by name, WindowBounds, backgroundType, backgroundImageAlias, iconSize."""
    _vendor()
    from ds_store import DSStore
    out = {"Iloc": {}}
    with DSStore.open(path, "r") as d:
        for e in d:
            code = e.code.decode("latin_1") if isinstance(e.code, bytes) else e.code
            if code == "Iloc":
                out["Iloc"][e.filename] = tuple(e.value)
            elif code == "bwsp":
                out["WindowBounds"] = e.value.get("WindowBounds")
            elif code == "icvp":
                for k in ("backgroundType", "backgroundImageAlias", "iconSize"):
                    out[k] = e.value.get(k)
    return out


def render_readme(text, version):
    """Both spellings: the file has {VERSION}; the older release scripts replaced {{VERSION}}."""
    return text.replace("{{VERSION}}", version).replace("{VERSION}", version)


def _run(args, timeout=TIMEOUT):
    r = subprocess.run(args, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip()[-400:]
        raise RuntimeError("%s failed (RC %d): %s" % (os.path.basename(args[0]), r.returncode, tail))
    return r.stdout


def _tree_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _detach(device):
    for force in (False, True):
        cmd = ["/usr/bin/hdiutil", "detach", device] + (["-force"] if force else [])
        for attempt in range(4):
            r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT)
            if r.returncode == 0:
                return True
            time.sleep(1.5 * (attempt + 1))
    return False


def _join_background(dmg_dir, out_tiff):
    one = os.path.join(dmg_dir, "background.png")
    two = os.path.join(dmg_dir, "background@2x.png")
    for p in (one, two):
        if not os.path.isfile(p):
            raise RuntimeError("missing background picture: " + p)
    _run(["/usr/bin/tiffutil", "-cathidpicheck", one, two, "-out", out_tiff])


def build_dmg(app, volname, out, dmg_dir=DMG_DIR, readme=None, version="", app_name=None):
    """Make the laid-out UDZO image `out` from `app`. Raises RuntimeError with a plain cause."""
    if sys.platform != "darwin":
        raise RuntimeError("making the image needs macOS (hdiutil, ditto, tiffutil)")
    app = app.rstrip("/")
    if not os.path.isdir(app):
        raise RuntimeError("not a folder: " + app)
    app_name = app_name or os.path.basename(app)
    _vendor()
    from mac_alias import Alias

    work = tempfile.mkdtemp(prefix="pn-dmg-")
    device = None
    try:
        stage = os.path.join(work, "stage")
        os.makedirs(os.path.join(stage, BACKGROUND_DIR))
        _run(["/usr/bin/ditto", app, os.path.join(stage, app_name)])
        os.symlink("/Applications", os.path.join(stage, APPLICATIONS))
        readme_name = None
        if readme:
            readme_name = README_NAME
            with open(readme, encoding="utf-8") as f:
                text = render_readme(f.read(), version)
            with open(os.path.join(stage, README_NAME), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        _join_background(dmg_dir, os.path.join(stage, BACKGROUND_DIR, BACKGROUND_NAME))

        megabytes = int(math.ceil(_tree_bytes(stage) * 1.25 / 1048576.0)) + 16
        rw = os.path.join(work, "rw.dmg")
        _run(["/usr/bin/hdiutil", "create", "-srcfolder", stage, "-volname", volname, "-fs", "HFS+",
              "-format", "UDRW", "-size", "%dm" % megabytes, "-ov", rw])
        info = plistlib.loads(_run(["/usr/bin/hdiutil", "attach", "-readwrite", "-noverify", "-noautoopen",
                                    "-nobrowse", "-plist", rw]))
        ents = info.get("system-entities", [])
        device = ents[0]["dev-entry"]          # the whole disk: detaching it detaches the volume too
        mount = next((e["mount-point"] for e in ents if e.get("mount-point")), None)
        if not mount:
            raise RuntimeError("the writable image did not mount")

        alias = Alias.for_file(os.path.join(mount, BACKGROUND_DIR, BACKGROUND_NAME))
        write_ds_store(os.path.join(mount, ".DS_Store"), alias.to_bytes(), app_name, readme_name)
        for junk in (".Trashes", ".fseventsd"):
            shutil.rmtree(os.path.join(mount, junk), ignore_errors=True)
        subprocess.run(["/bin/sync"], timeout=TIMEOUT)
        if not _detach(device):
            raise RuntimeError("could not detach the writable image")
        device = None

        if os.path.exists(out):
            os.remove(out)
        _run(["/usr/bin/hdiutil", "convert", rw, "-format", "UDZO", "-imagekey", "zlib-level=9", "-o", out])
        return out
    finally:
        if device:
            _detach(device)
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Make the Pacenote disk image with an install window.")
    ap.add_argument("--app", required=True, help="the .app to put on the image")
    ap.add_argument("--volname", required=True, help='volume name, for example "Pacenote 0.33.0"')
    ap.add_argument("--out", required=True, help="the .dmg to write (replaced when it exists)")
    ap.add_argument("--readme", help='the "Read me first.txt" source; {VERSION} is replaced by --version')
    ap.add_argument("--version", default="", help="version text for the readme")
    ap.add_argument("--background-dir", default=DMG_DIR, help="folder with background.png and background@2x.png")
    ap.add_argument("--app-name", help="name of the app inside the image (default: the .app folder name)")
    a = ap.parse_args(argv)
    try:
        build_dmg(a.app, a.volname, a.out, a.background_dir, a.readme, a.version, a.app_name)
    except (RuntimeError, OSError, LookupError, subprocess.SubprocessError) as e:
        print("make_dmg: %s" % e, file=sys.stderr)
        return 1
    print("make_dmg: wrote %s" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
