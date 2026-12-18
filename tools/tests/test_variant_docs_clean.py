"""The Prod build (variant pacenote) ships docs/, rules/ and the i18n files and refuses any file that names another
variant's host, key or bundle id (bundle.sh, PB-23). The NO_VISUAL gate does not bundle, so check the same here: a doc
line that named the Dev bundle id stopped the Prod build after PB-278."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_prod_variant_finds_no_other_variant_values_in_shipped_text():
    files = sorted(str(p) for p in [*(ROOT / "docs/en").rglob("*.md"), *(ROOT / "docs/uk").rglob("*.md"),
                                    *(ROOT / "rules").rglob("*.yaml"), *(ROOT / "app/Resources/i18n").glob("*.json")])
    r = subprocess.run([sys.executable, "-I", str(ROOT / "app/buildtools/variant.py"), "check", "pacenote", *files],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_dev_variant_finds_no_prod_bundle_id_in_shipped_text():
    # The Dev build strips Prod hosts from the docs it ships (bundle.sh), but not bundle ids: after PB-278 the two ids
    # differ, so a doc line naming the Prod id stopped the Dev build.
    files = sorted(str(p) for p in [*(ROOT / "docs/en").rglob("*.md"), *(ROOT / "docs/uk").rglob("*.md"),
                                    *(ROOT / "rules").rglob("*.yaml"), *(ROOT / "app/Resources/i18n").glob("*.json")])
    r = subprocess.run([sys.executable, "-I", str(ROOT / "app/buildtools/variant.py"), "check", "volya", *files],
                       capture_output=True, text=True)
    assert "bundleID" not in r.stderr, r.stderr
