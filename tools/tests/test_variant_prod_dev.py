"""PB-278 (Lines: Prod and Dev get separate bundle ids, app part). Prod = variant pacenote, Dev = variant volya.
The ids are written here on purpose: this is the place that pins them (the app sources never name a variant's id)."""
import importlib.util
import json
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOL = ROOT / "app/buildtools/variant.py"
_spec = importlib.util.spec_from_file_location("variant_tool", TOOL)
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)
sys.path.insert(0, str(HERE))
import variant_render  # noqa: E402

PROD_ID = "io.github.example.livetips"
DEV_ID = "io.github.bodco.pacenote.dev"
OWN_BUILD_ID = "io.github.bodco.pacenote"   # the owner's daily own build (retired later, not in this task)
GOLDEN = HERE / "fixtures/info_plist_pacenote.golden.xml"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(TOOL), *args], capture_output=True, text=True)


def info(vid):
    return plistlib.loads(variant_render.render(vid).encode())


def write_variants(tmp_path):
    for vid in ("pacenote", "volya"):
        (tmp_path / f"{vid}.json").write_text((ROOT / f"app/variants/{vid}.json").read_text())
    return tmp_path


def test_prod_keeps_its_bundle_id_and_dev_differs():
    assert v.load("pacenote")["bundleID"] == PROD_ID
    assert v.load("volya")["bundleID"] == DEV_ID != PROD_ID
    assert "bundleID" not in v.load("volya")["shared"]
    assert f"VARIANT_BUNDLE_ID={PROD_ID}" in run("env", "pacenote").stdout
    assert f"VARIANT_BUNDLE_ID={DEV_ID}" in run("env", "volya").stdout


def test_two_variants_cannot_share_a_bundle_id_unless_listed(tmp_path):
    base = write_variants(tmp_path)
    v.validate_all(base)
    cfg = json.loads((base / "volya.json").read_text())
    cfg["bundleID"] = PROD_ID
    cfg.pop("carryFrom")
    (base / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match="same bundle id"):
        v.validate_all(base)
    cfg["shared"] = ["bundleID"]
    (base / "volya.json").write_text(json.dumps(cfg))
    v.validate_all(base)    # a variant that lists it as shared may keep it


def test_prod_dev_and_own_build_have_three_different_support_folders():
    folders = [v.folder(i) for i in (PROD_ID, OWN_BUILD_ID, DEV_ID)]
    assert folders == ["LiveTips", "LiveTips-pacenote", "LiveTips-dev"]
    assert len(set(folders)) == 3
    # no other variant file of this repo has an id ending in ".dev" (its folder would be Dev's)
    others = [f.stem for f in (ROOT / "app/variants").glob("*.json") if f.stem != "volya"
              and v.folder(json.loads(f.read_text())["bundleID"]) == "LiveTips-dev"]
    assert others == []


def test_prod_info_plist_is_byte_for_byte_as_before():
    now = variant_render.render("pacenote").encode()
    assert now == GOLDEN.read_bytes().replace(b"\r\n", b"\n")      # a Windows checkout may turn the fixture's LF into CRLF
    assert b"badge" not in now and b"carryFrom" not in now and b"dataFolder" not in now


def test_dev_info_plist_has_the_new_id_the_dev_feed_and_the_dev_key():
    d = info("volya")
    assert d["CFBundleIdentifier"] == DEV_ID
    assert d["SUFeedURL"] == "https://pacenote-volya-api.bodco.pm/updates/appcast.xml"
    assert d["SUPublicEDKey"] == variant_render.TEST_KEY    # the build's PACENOTE_SPARKLE_PUBLIC_KEY, never a literal in a file
    assert d["CFBundleURLTypes"][0]["CFBundleURLName"] == DEV_ID + ".call-link"
    assert d["PNVariant"]["id"] == "volya" and d["PNVariant"]["api"] == "https://pacenote-volya-api.bodco.pm"
    assert d["PNVariant"]["badge"] == "Dev"
    p = info("pacenote")
    assert p["CFBundleIdentifier"] == PROD_ID and p["SUFeedURL"] == "https://pacenote.bodco.pm/appcast.xml"
    assert "badge" not in p["PNVariant"] and "carryFromBundleID" not in p["PNVariant"]


def test_dev_badge_comes_from_the_variant_file():
    assert v.load("volya")["badge"] == "Dev" and v.load("pacenote")["badge"] == ""
    assert "<key>badge</key><string>Dev</string>" in run("plist", "volya").stdout
    assert "badge" not in run("plist", "pacenote").stdout


@pytest.mark.parametrize("bad", ["x" * 13, "Dev\nlab", 5])
def test_a_bad_badge_stops_the_build(tmp_path, bad):
    cfg = json.loads((ROOT / "app/variants/volya.json").read_text())
    cfg["badge"] = bad
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match="badge"):
        v.load("volya", tmp_path)


def test_carry_over_names_the_old_shared_id_only_in_the_dev_variant():
    assert v.load("volya")["carryFrom"] == {"bundleID": PROD_ID}    # the old Volya app had the shared id
    assert "carryFrom" not in v.load("pacenote")
    assert f"<key>carryFromBundleID</key><string>{PROD_ID}</string>" in run("plist", "volya").stdout
    assert "carryFrom" not in run("plist", "pacenote").stdout
    # Dev's own Info.plist is clean, and Prod's id anywhere else in Dev is still a leak
    assert v.leaks("volya", run("plist", "volya").stdout) == []
    assert v.leaks("volya", f"<key>CFBundleIdentifier</key><string>{PROD_ID}</string>") == [f"bundleID {PROD_ID}"]


@pytest.mark.parametrize("carry", [{"bundleID": "nodots"}, {"bundleID": DEV_ID}, {"folder": "x"}, "x"])
def test_a_bad_carry_from_stops_the_build(tmp_path, carry):
    cfg = json.loads((ROOT / "app/variants/volya.json").read_text())
    cfg["carryFrom"] = carry
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match="carryFrom"):
        v.load("volya", tmp_path)


def test_dev_keeps_its_data_in_its_own_work_folder_entry():
    # Review round 1 (B1): with a work folder the data root was <work>/Tools/LiveTips for every build, so Dev wrote
    # into Prod's data. Dev opts in to its own folder in the variant file; Prod and the own build keep "LiveTips".
    assert v.load("volya")["ownDataFolder"] is True and v.folder(DEV_ID) == "LiveTips-dev"
    assert "ownDataFolder" not in v.load("pacenote")
    assert "<key>dataFolder</key><string>LiveTips-dev</string>" in run("plist", "volya").stdout
    assert "dataFolder" not in run("plist", "pacenote").stdout


@pytest.mark.parametrize("cfg", [{"ownDataFolder": "yes"}, {"ownDataFolder": 1}, {"ownDataFolder": None}])
def test_a_bad_own_data_folder_stops_the_build(tmp_path, cfg):
    base = json.loads((ROOT / "app/variants/volya.json").read_text())
    base.update(cfg)
    (tmp_path / "volya.json").write_text(json.dumps(base))
    with pytest.raises(v.VariantError, match="ownDataFolder"):
        v.load("volya", tmp_path)


def test_carry_over_needs_its_own_data_folder(tmp_path):
    cfg = json.loads((ROOT / "app/variants/volya.json").read_text())
    cfg.pop("ownDataFolder")
    (tmp_path / "volya.json").write_text(json.dumps(cfg))
    with pytest.raises(v.VariantError, match="carryFrom needs ownDataFolder"):
        v.load("volya", tmp_path)
