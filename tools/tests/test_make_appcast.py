"""03.12: the appcast description is the CHANGELOG section of its version. Since 0.16.0 it was always empty: the header
pattern matched across lines. --notes-link none leaves the GitHub link out, so Sparkle shows the description."""
import importlib.util
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "make_appcast.py"
_spec = importlib.util.spec_from_file_location("make_appcast", TOOL)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)
LOG = ("# Changelog\n\n## 0.9.2 (2026-12-03)\n\n- **First.** More text\n  wrapped on the next line.\n- **Second.**\n\n"
       "## 0.9.1 (2026-12-01)\n\n- **Old.**\n")


def _log(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(LOG, encoding="utf-8")
    return str(p)


def test_the_section_of_the_version_only(tmp_path):
    p = _log(tmp_path)
    assert m.notes_html(p, "0.9.2") == "<ul><li>First. More text</li><li>Second.</li></ul>"
    assert m.notes_html(p, "0.9.1") == "<ul><li>Old.</li></ul>"
    assert m.notes_html(p, "0.9.3") == ""


def test_max_items(tmp_path):
    assert m.notes_html(_log(tmp_path), "0.9.2", max_items=1) == "<ul><li>First. More text</li></ul>"


def _run(tmp_path, *extra):
    dmg = tmp_path / "a.dmg"
    dmg.write_bytes(b"x")
    out = tmp_path / "appcast.xml"
    r = subprocess.run([sys.executable, str(TOOL), "--version", "0.9.2", "--build", "5", "--dmg", str(dmg), "--url",
                        "https://example.com/a.dmg", "--signature", "A" * 64, "--notes", _log(tmp_path), "--out", str(out),
                        *extra], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out.read_text(encoding="utf-8")


def test_description_and_link(tmp_path):
    x = _run(tmp_path)
    assert "<li>First. More text</li>" in x and "<sparkle:releaseNotesLink>" in x


def test_notes_link_none_leaves_the_link_out(tmp_path):
    x = _run(tmp_path, "--notes-link", "none")
    assert "<li>Second.</li>" in x and "releaseNotesLink" not in x


def test_the_version_wins_over_unreleased(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(LOG.replace("## 0.9.2", "## Unreleased\n\n- **Next.**\n\n## 0.9.2"), encoding="utf-8")
    assert m.notes_html(str(p), "0.9.2") == "<ul><li>First. More text</li><li>Second.</li></ul>"
    assert m.notes_html(str(p), "0.9.3") == "<ul><li>Next.</li></ul>"   # not released yet: the Unreleased block
