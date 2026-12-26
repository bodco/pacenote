"""PB-23 (White-label W6): app/variants/<id>.json and app/buildtools/variant.py, the build side of a variant.
bundle.sh itself is not run here (it signs and builds an app); its use of variant.py is checked as text."""
import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "app/buildtools/variant.py"
BUNDLE = ROOT / "app/buildtools/bundle.sh"
_spec = importlib.util.spec_from_file_location("variant_tool", TOOL)
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)


def run(*args):
    return subprocess.run([sys.executable, "-I", str(TOOL), *args], capture_output=True, text=True)


def test_both_variants_are_complete():
    assert v.ids() == ["pacenote", "volya"]
    for vid in v.ids():
        cfg = v.load(vid)
        assert cfg["name"] and cfg["bundleID"] and cfg["mark"]["shape"] and cfg["urls"]["api"] and cfg["entitlementKeys"]
    assert run("validate").returncode == 0


def test_the_dev_build_defaults_to_daybook_and_its_own_server():
    cfg = v.load("volya")
    assert cfg["defaultStyle"] == "daybook"   # owner 24.12: the Dev app opens in Daybook (10.12 to 24.12: Volya)
    assert "defaultStyle" not in cfg["shared"]
    assert cfg["urls"]["api"] == "https://pacenote-volya-api.bodco.pm"
    assert cfg["urls"]["console"] == "https://pacenote-volya-admin.bodco.pm"
    assert list(cfg["entitlementKeys"]) == ["pn-ent-volya-1"]


def test_no_pacenote_value_in_the_volya_config():
    cfg0 = json.loads((ROOT / "app/variants/volya.json").read_text())
    cfg0.pop("carryFrom")    # PB-278: the one field that names Prod's bundle id on purpose (tested in test_variant_prod_dev.py)
    text = json.dumps(cfg0, indent=1)
    assert v.leaks("volya", text) == []
    # and the guard does see one when it is there
    assert "host pacenote-api.bodco.pm" in v.leaks("volya", text.replace("pacenote-volya-api", "pacenote-api"))
    assert "kid pn-ent-1" in v.leaks("volya", '{"pn-ent-1": "x"}')


def test_hosts_match_whole():
    assert v.leaks("volya", "https://pacenote-volya-api.bodco.pm/v1") == []
    assert v.leaks("volya", "https://pacenote-api.bodco.pm.evil.example/") == []
    assert v.leaks("volya", "https://pacenote/problems/code_expired") == []
    assert v.leaks("volya", "see pacenote.bodco.pm.") == ["host pacenote.bodco.pm"]
    assert v.leaks("volya", "HTTPS://PACENOTE-ADMIN.BODCO.PM/org") == ["host pacenote-admin.bodco.pm"]


def test_shared_fields_are_allowed_and_nothing_else(tmp_path):
    for vid in ("pacenote", "volya"):
        (tmp_path / f"{vid}.json").write_text((ROOT / f"app/variants/{vid}.json").read_text())
    # PB-278: Dev shares the name on purpose, no longer the bundle id: Prod's id in a Dev Info.plist is a leak
    assert "bundleID" not in v.load("volya")["shared"]
    assert v.leaks("volya", "<string>Pacenote</string>", tmp_path, path="x.txt") == []
    assert v.leaks("volya", "<string>io.github.example.livetips</string>", tmp_path) == ["bundleID io.github.example.livetips"]
    cfg = json.loads((tmp_path / "volya.json").read_text())
    cfg["shared"] = ["name"]
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    assert v.leaks("volya", "io.github.bodco.pacenote.dev", tmp_path) == []   # its own value too
    assert v.leaks("volya", '"CFBundleName" = "Pacenote";', tmp_path, path="InfoPlist.strings") == []   # shared name
    cfg["bundleID"] = "io.github.example.volya"
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    assert v.leaks("volya", "io.github.example.livetips", tmp_path) == ["bundleID io.github.example.livetips"]
    cfg["shared"] = ["urls"]
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match="shared"):
        v.load("volya", tmp_path)


# PB-23 fix round 1: a Volya with its own name and bundle id (the reviewer's probe)
BUNDLED = ["rules", "spikes/m0/livetips_m0", "recorder/src", "recorder/bin", "recorder/config.json", "skill",
           "notion-mirror", "app/Resources", "app/Helpers"]
EXTS = {".py", ".yaml", ".yml", ".json", ".md", ".js", ".html", ".css", ".sh", ".strings", ".txt", ".swift", ".plist"}


def own_identity(tmp_path):
    for vid in ("pacenote", "volya"):
        (tmp_path / f"{vid}.json").write_text((ROOT / f"app/variants/{vid}.json").read_text())
    cfg = json.loads((tmp_path / "volya.json").read_text())
    cfg.update(name="Volya", bundleID="io.github.example.volya", shared=[])
    cfg.pop("carryFrom", None)
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    return tmp_path


def bundled_files():
    for d in BUNDLED:
        base = ROOT / d
        for f in ([base] if base.is_file() else base.rglob("*")):
            if f.is_file() and (f.suffix in EXTS or f.name == "lt") and "__pycache__" not in f.parts and "generated" not in f.parts:
                yield f


def info_plist(vid, base):
    cfg = v.load(vid, base)
    return ('<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
            f"<key>CFBundleIdentifier</key><string>{cfg['bundleID']}</string>"
            f"<key>CFBundleName</key><string>{cfg['name']}</string>"
            f"<key>CFBundleDisplayName</key><string>{cfg['name']}</string>"
            + v.plist(vid, base) + "</dict></plist>")


def test_own_name_and_bundle_id_build_clean_over_the_bundled_trees(tmp_path):
    base = own_identity(tmp_path)
    files = list(bundled_files())
    assert len(files) > 20
    for vid in ("pacenote", "volya"):
        def as_bundled(f):   # bundle.sh renames the app in InfoPlist.strings before the check
            t = f.read_text(encoding="utf-8", errors="replace")
            return v.rename(t, v.load(vid, base)["name"]) if f.name == "InfoPlist.strings" else t
        hits = [f"{f.relative_to(ROOT)}: {h}" for f in files for h in v.leaks(vid, as_bundled(f), base, path=str(f))]
        assert hits == [], (vid, hits[:6])
        assert v.leaks(vid, info_plist(vid, base), base, path="Info.plist") == []
    # each variant's Info.plist in the other build is caught, by bundle id and by name
    assert "bundleID io.github.example.livetips" in v.leaks("volya", info_plist("pacenote", base), base, path="Info.plist")
    assert "name Pacenote" in v.leaks("volya", info_plist("pacenote", base), base, path="Info.plist")
    assert "name Volya" in v.leaks("pacenote", info_plist("volya", base), base, path="Info.plist")
    # the name stops a build only where it names the app: CFBundleName / CFBundleDisplayName
    strings = '"CFBundleName" = "Pacenote";\n"NSMicrophoneUsageDescription" = "Pacenote transcribes your voice";\n'
    assert v.leaks("volya", strings, base, path="x/InfoPlist.strings") == ["name Pacenote"]
    assert v.leaks("volya", strings, base, path="x/notes.md") == []
    assert v.leaks("volya", v.rename(strings, "Volya"), base, path="x/InfoPlist.strings") == []
    assert v.leaks("pacenote", '"CFBundleDisplayName" = "Volya";', base, path="InfoPlist.strings") == ["name Volya"]


def test_own_name_and_bundle_id_build_clean_over_the_binary(tmp_path):
    """The SwiftPM binary bundle.sh copies into the app (a `swift build` of this tree; skipped when there is none)."""
    newest = max(f.stat().st_mtime for d in ("LiveTips", "LiveTipsCore") for f in (ROOT / "app/Sources" / d).glob("*.swift"))
    bins = sorted((p for p in (ROOT / "app/.build/release/LiveTips", ROOT / "app/.build/debug/LiveTips")
                   if p.is_file() and p.stat().st_mtime >= newest), key=lambda p: p.stat().st_mtime)
    if not bins:
        pytest.skip("no LiveTips binary newer than the sources in app/.build (run swift build in app/)")
    base = own_identity(tmp_path)
    text = bins[-1].read_bytes().decode("latin-1")
    assert "io.github.example.livetips" not in text
    assert v.leaks("volya", text, base, path="LiveTips") == []
    assert v.leaks("pacenote", text, base, path="LiveTips") == []


def test_variants_never_share_a_support_folder(tmp_path):
    assert v.folder("io.github.example.livetips") == "LiveTips" and v.folder("io.github.example.volya") == "LiveTips-volya"
    v.validate_all(own_identity(tmp_path))
    cfg = json.loads((tmp_path / "volya.json").read_text())
    cfg["bundleID"] = "com.example.livetips"
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match="folder LiveTips"):
        v.validate_all(tmp_path)


@pytest.mark.parametrize("change,msg", [
    (lambda c: c.update(id="other"), "id must match"),
    (lambda c: c.update(defaultStyle="neon"), "defaultStyle"),
    (lambda c: c["mark"].update(shape="star"), "mark.shape"),
    (lambda c: c["mark"].update(ink="blue"), "mark.ink"),
    (lambda c: c["urls"].update(api=""), "urls.api is required"),
    (lambda c: c["urls"].update(privacy="http://example.com"), "urls.privacy"),
    (lambda c: c["urls"].pop("terms"), "urls must have"),
    (lambda c: c.update(entitlementKeys={}), "entitlementKeys"),
    (lambda c: c.update(bundleID="nodots"), "bundleID"),
])
def test_a_broken_variant_stops_the_build(tmp_path, change, msg):
    cfg = json.loads((ROOT / "app/variants/volya.json").read_text())
    change(cfg)
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match=msg):
        v.load("volya", tmp_path)


def test_unknown_variant():
    r = run("env", "nope")
    assert r.returncode == 1 and "unknown variant 'nope'" in r.stderr
    assert run("env", "../pacenote").returncode == 1


def test_env_is_shell_safe_and_complete():
    out = run("env", "volya")
    assert out.returncode == 0
    vals = dict(shlex.split(line)[0].split("=", 1) for line in out.stdout.splitlines())
    assert vals == {"VARIANT_ID": "volya", "VARIANT_NAME": "Pacenote", "VARIANT_BUNDLE_ID": "io.github.bodco.pacenote.dev",
                    "VARIANT_STYLE": "daybook",
                    "VARIANT_APPCAST": "https://pacenote-volya-api.bodco.pm/updates/appcast.xml",
                    "VARIANT_MARK": "route-p #1C1D21 #0A6CFF #FFFFFF #E6E8ED"}


def test_plist_entry_is_valid_and_carries_the_runtime_values():
    import plistlib
    for vid in ("pacenote", "volya"):
        frag = run("plist", vid).stdout
        doc = plistlib.loads(('<?xml version="1.0"?><plist version="1.0"><dict>' + frag + "</dict></plist>").encode())
        d = doc["PNVariant"]
        cfg = v.load(vid)
        assert d["id"] == vid and d["entitlementKeys"] == cfg["entitlementKeys"]
        for k in ("api", "console", "site", "website", "privacy", "terms", "telemetry", "source"):
            assert d[k] == cfg["urls"][k]
        assert "appcast" not in d    # the feed goes to SUFeedURL, not to the app
    assert v.leaks("volya", run("plist", "volya").stdout) == []
    assert v.leaks("volya", run("plist", "pacenote").stdout) != []


def test_check_command_exit_codes(tmp_path):
    good, bad = tmp_path / "good.plist", tmp_path / "bad.plist"
    good.write_text(run("plist", "volya").stdout)
    bad.write_text(run("plist", "pacenote").stdout)
    assert run("check", "volya", str(good)).returncode == 0
    r = run("check", "volya", str(good), str(bad))
    assert r.returncode == 1 and "pacenote-api.bodco.pm" in r.stderr
    assert run("check", "pacenote", str(bad)).returncode == 0
    assert run("check", "pacenote", str(good)).returncode == 1


def test_rename_sets_only_the_two_names(tmp_path):
    src = (ROOT / "app/Resources/InfoPlist/en.lproj/InfoPlist.strings").read_text()
    out = v.rename(src, 'Volya "Desk"')
    assert '"CFBundleName" = "Volya Desk";' in out and '"CFBundleDisplayName" = "Volya Desk";' in out
    assert out.count("Pacenote") == src.count("Pacenote") - 2
    f = tmp_path / "InfoPlist.strings"; f.write_text(src)
    assert run("name", str(f), "Pacenote").returncode == 0 and f.read_text() == src


def test_bundle_sh_takes_the_variant_and_has_no_pacenote_host():
    s = BUNDLE.read_text()
    assert subprocess.run(["bash", "-n", str(BUNDLE)]).returncode == 0
    assert 'VARIANT="${4:-${LIVETIPS_VARIANT:-pacenote}}"' in s
    for step in ('variant.py" env "$VARIANT"', 'variant.py" plist "$VARIANT_ID"', 'variant.py" check "$VARIANT_ID"',
                 'variant.py" name "$f" "$APP_NAME"', 'make_icon.swift" "$ICONSET" $VARIANT_MARK',
                 "<key>CFBundleName</key><string>$APP_NAME</string>", 'variant-$VARIANT_ID'):
        assert step in s, step
    assert v.leaks("volya", s) == [] and v.leaks("pacenote", s) == []
    # the leak check runs before the app is signed
    assert s.index('variant.py" check') < s.index('codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID" "$APP"')


def test_make_icon_takes_the_mark():
    s = (ROOT / "app/buildtools/make_icon.swift").read_text()
    assert "args.count == 7" in s and 'args[2] == "route-p"' in s
    assert not re.search(r"rgb\(0x(1C1D21|0A6CFF|FFFFFF|E6E8ED)\)", s)


def test_support_address_reaches_the_plist_and_must_be_an_email(tmp_path):
    """PB-178: Help > Ask about Pacenote > Write to support. Pacenote has an address, Volya none; a bundled app reads the plist only."""
    import plistlib
    for vid, want in (("pacenote", True), ("volya", False)):
        frag = run("plist", vid).stdout
        d = plistlib.loads(('<?xml version="1.0"?><plist version="1.0"><dict>' + frag + "</dict></plist>").encode())["PNVariant"]
        assert d["support"] == v.load(vid).get("support", "") and ("@" in d["support"]) is want
    cfg = json.loads((ROOT / "app/variants/pacenote.json").read_text())
    for bad in ("not-an-email", "a@b.c?cc=x@y.z", "two words@x.y"):
        cfg["support"] = bad
        (tmp_path / "pacenote.json").write_text(json.dumps(cfg))
        with pytest.raises(v.VariantError, match="support"):
            v.load("pacenote", tmp_path)


# PB-278 (18.12): the volya variant did not build from main: the bundled guides (Help) name the Prod website,
# console and feed, and bundle.sh's variant check stopped. bundle.sh now rewrites the guide copies first.
STRIP = ROOT / "app/buildtools/strip_foreign_hosts.py"


def _strip_tool():
    spec = importlib.util.spec_from_file_location("strip_tool", STRIP)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("vid", ["pacenote", "volya"])
def test_bundled_guides_pass_the_variant_check_after_the_strip(vid, tmp_path):
    copies = []
    for lang in ("en", "uk"):
        d = tmp_path / lang
        d.mkdir()
        dst = d / "live-tips.md"
        dst.write_text((ROOT / f"docs/{lang}/live-tips.md").read_text(encoding="utf-8"), encoding="utf-8")
        copies.append(str(dst))
    r = subprocess.run([sys.executable, "-I", str(STRIP), vid, *copies], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert run("check", vid, *copies).returncode == 0


def test_bundle_sh_strips_the_guides_before_the_variant_check():
    text = BUNDLE.read_text(encoding="utf-8")
    strip_at = text.index("buildtools/strip_foreign_hosts.py")
    assert 'strip_foreign_hosts.py" "$VARIANT_ID" "$ENG/docs/en/live-tips.md" "$ENG/docs/uk/live-tips.md"' in text
    assert strip_at > text.index('"$ENG/docs/uk/live-tips.md"')
    assert strip_at < text.index('variant.py" check "$VARIANT_ID"')


def test_strip_maps_urls_the_variant_has_and_labels_the_rest():
    m = _strip_tool()
    src = ("Sign in at the console (https://pacenote-admin.bodco.pm/login). Feed: `https://pacenote.bodco.pm/appcast.xml`.\n"
           "Read the [privacy policy](https://pacenote.bodco.pm/privacy/). Site: pacenote.bodco.pm, "
           "published from github.com/bodco/pacenote.bodco.pm.\n")
    out = m.strip("volya", src, path="docs/en/live-tips.md")
    assert "https://pacenote-volya-admin.bodco.pm/login" in out
    assert "https://pacenote-volya-api.bodco.pm/updates/appcast.xml" in out
    assert "Read the privacy policy." in out
    assert "Site: the Pacenote website, published from the Pacenote website." in out
    assert m.left("volya", out) == 0
    uk = m.strip("volya", "Сайт: pacenote.bodco.pm.", path="x/docs/uk/live-tips.md")
    assert uk == "Сайт: сайт Pacenote."
    assert m.strip("pacenote", src, path="docs/en/live-tips.md") == src
