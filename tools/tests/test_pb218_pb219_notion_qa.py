"""PB-218 / PB-219 QA: Notion destination pickers (pages offered, reload on open, not-shared note).

Source-level checks (Swift cannot run here): each fails on the base commit and passes on the branch.
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "Resources" / "i18n"
SRC = ROOT / "app" / "Sources" / "LiveTips"
FILES = ["NotionTargets.swift", "NotionSetup.swift", "NotionAuth.swift", "NotionTasksSettings.swift", "SettingsView.swift"]
KEY = re.compile(r'\bL\("([A-Za-z0-9_.]+)"')
NEW_KEYS = ["ntset.refreshList", "ntset.creating", "ntset.noTable", "ntset.pagesHeader", "ntset.pageHelp", "ntset.nothingShared",
            "ntset.notShared", "ntset.notShared.key", "ntset.choosePages", "ntset.table.made", "ntset.table.reused"]
EM = chr(0x2014)


def _json(name):
    return json.loads((RES / name).read_text(encoding="utf-8"))


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _popover():
    t = _src("NotionTargets.swift")
    return t.split("struct NotionDBSearchPopover")[1].split("struct NotionDBRow")[0]


def test_picker_does_not_filter_to_databases():
    pop = _popover()
    assert 'kind == "data_source"' not in pop
    assert "NotionDestinationOffer.offer(" in pop and "o.pages" in pop


def test_empty_state_names_the_table_and_offers_pages():
    en = _json("en.json")
    assert "Notion table" in en["ntset.noTable"] and "database" in en["ntset.noTable"]
    assert "ntset.noTable" in _popover()


def test_no_load_once_guards_remain():
    t = _src("NotionTargets.swift")
    assert "dest.items.isEmpty && !dest.busy" not in t
    assert "dest.reloadIfStale()" in t
    assert "dest.items.isEmpty && model.notionConnected" not in _src("NotionTasksSettings.swift")
    sv = _src("SettingsView.swift")
    assert "!dest.searched && !dest.busy" not in sv and "!m.searched && !m.busy" not in sv


def test_refresh_control_and_choose_pages_in_picker():
    pop = _popover()
    assert "dest.find()" in pop and "ntset.refreshList" in pop
    assert "NotionNotSharedNote()" in pop
    note = _src("NotionTargets.swift").split("struct NotionNotSharedNote")[1].split("struct NotionDBSearchPopover")[0]
    assert "auth.connect()" in note and "ntset.choosePages" in note


def test_choose_pages_keeps_stored_destinations():
    # connect() must only ever fill what is missing (toCreate); it must not reset the stored ids
    auth = _src("NotionAuth.swift")
    claim = auth.split("private func claim")[1].split("private func keep")[0]
    for field in ("notionMeetingsDB =", "notionTasks.database =", "notionDecisionsDB =", "notionRisksDB ="):
        assert field not in claim, field


def test_table_schema_is_the_connect_schema():
    s = (SRC.parent / "LiveTipsCore" / "NotionDestinationOffer.swift").read_text(encoding="utf-8")
    assert "NotionBlueprint.databaseBody(" in s
    assert "NotionBlueprint.databases(" in s
    setup = _src("NotionSetup.swift").split("func createTable")[1].split("func use(")[0]
    assert "NotionDestinationOffer.createBody" in setup and "NotionWorkspaceSetup.apply" in setup
    assert "createMeetings" not in setup          # no second schema


def test_create_table_does_not_duplicate_on_a_failed_read():
    setup = _src("NotionSetup.swift").split("func createTable")[1].split("func use(")[0]
    # the children read is a `try`, not `try?`: a failure stops before POST /databases
    assert "childDatabases(try await" in setup


def test_new_i18n_keys_in_both_languages_with_same_placeholders():
    en, uk = _json("en.json"), _json("uk.json")
    ph = re.compile(r"\{(\w+)\}")
    for k in NEW_KEYS:
        assert k in en and k in uk, k
        assert set(ph.findall(en[k])) == set(ph.findall(uk[k])), k
        assert en[k].strip() and uk[k].strip(), k


def test_every_literal_key_resolves():
    en, uk = _json("en.json"), _json("uk.json")
    missing = [(f, k) for f in FILES for k in set(KEY.findall(_src(f))) if not k.endswith(".") and (k not in en or k not in uk)]
    assert not missing, missing


def test_no_em_dash_in_added_lines():
    out = subprocess.run(["git", "diff", "main...HEAD", "-U0"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout
    bad = [l for l in out.splitlines() if l.startswith("+") and not l.startswith("+++") and EM in l]
    assert not bad, bad[:3]


def test_docs_en_uk_mention_both_changes():
    for lang in ("en", "uk"):
        d = (ROOT / "docs" / lang / "live-tips.md").read_text(encoding="utf-8")
        assert "Choose pages in Notion" in d or "Обрати сторінки в Notion" in d, lang
    assert "Choose pages in Notion" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_corechecks_registers_new_check():
    cc = (ROOT / "app" / "Sources" / "CoreChecks" / "main.swift").read_text(encoding="utf-8")
    assert "pb218: a page that is not a database is offered" in cc and "pb219: a loaded list reloads on open" in cc


def test_tasks_section_database_picker_does_not_hide_pages():
    """AC1 names Tasks. NotionTasksSection (default view, not under Advanced) has its own Database picker."""
    t = _src("NotionTasksSettings.swift")
    picker = t.split("private var databasePicker")[1].split("labelsHidden")[0]
    assert 'kind == "data_source"' not in picker or "page" in picker, "Tasks > Database picker lists databases only: pages are hidden"
