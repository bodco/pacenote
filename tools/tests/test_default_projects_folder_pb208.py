"""PB-208 (QA): the default projects folder and the Prepare brief offer, checked from the sources.

Swift cannot run here, so the contract is pinned in text: keys exist in both languages with the same placeholders,
every key is used by code, the resolve order is kept, the Prepare brief stop sets the flag, docs EN and UK both say it.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
I18N = ROOT / "app" / "Resources" / "i18n"
SRC = ROOT / "app" / "Sources"
KEYS = ["onboarding.folder.why", "onboarding.folder.error", "sheet.noProject.offer", "sheet.noProject.create"]


def _d(lang):
    return json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))


def _all_swift():
    return "\n".join(p.read_text(encoding="utf-8") for p in (SRC / "LiveTips").glob("*.swift"))


def test_keys_in_both_languages_with_same_placeholders():
    en, uk = _d("en"), _d("uk")
    for k in KEYS:
        assert k in en and k in uk, k
        assert re.findall(r"\{(\w+)\}", en[k]) == re.findall(r"\{(\w+)\}", uk[k]), k
        assert "\u2014" not in en[k] + uk[k], k
    assert "{e}" in en["onboarding.folder.error"]


def test_every_key_is_used_by_code():
    code = _all_swift()
    for k in KEYS:
        assert f'L("{k}"' in code, k


def test_resolve_order_and_never_replaces_a_setting():
    t = (SRC / "LiveTipsCore" / "ProjectSetup.swift").read_text(encoding="utf-8")
    body = t[t.index("public static func resolve"):]
    body = body[: body.index("\n    }\n")]
    assert body.index("!current.isEmpty") < body.index('"work"') < body.index("exists(path)") < body.index("create(path)")
    assert "error.localizedDescription" in body          # a failure is returned, not swallowed


def test_onboarding_runs_default_on_show_and_on_continue():
    t = (SRC / "LiveTips" / "Onboarding.swift").read_text(encoding="utf-8")
    assert re.search(r"\.onAppear \{ m\.defaultWorkFolder\(\)", t)          # onboarding reopened on this step
    assert re.search(r"case \.folder: m\.defaultWorkFolder\(\); m\.applyFolders\(\); SampleProjectMaker\.makeOnce", t)


def test_prepare_brief_without_project_offers_a_project():
    d = (SRC / "LiveTips" / "MeetingSheetDraft.swift").read_text(encoding="utf-8")
    assert re.search(r"guard model\.root != nil else \{ needsProject = true;", d)
    p = (SRC / "LiveTips" / "MeetingSheetPrep.swift").read_text(encoding="utf-8")
    assert p.count("SheetNoProjectOffer(draft: draft)") == 2                 # Quick and Expert


def test_docs_and_changelog():
    for lang in ("en", "uk"):
        assert "PB-208" in (ROOT / "docs" / lang / "live-tips.md").read_text(encoding="utf-8"), lang
    assert "Pacenote Projects" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
