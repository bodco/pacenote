"""PB-15 A11 (spec docs/specs/PB-15-call-analysis-presets.md, 8, 10.5, 13): release-1 docs of call analysis.

The user guide gets the person's analysis in EN and UK together, the 0.8.7 principle is amended in both languages,
the UI names the docs quote are the app's own i18n strings, and What's new and CHANGELOG (Unreleased) carry it.
Pure file checks, no app, no model call.
"""
import json
import re
from pathlib import Path

REPO = Path(__file__).absolute().parents[3]
DOCS = {"en": REPO / "docs/en/live-tips.md", "uk": REPO / "docs/uk/live-tips.md"}
I18N = {l: REPO / f"app/Resources/i18n/{l}.json" for l in ("en", "uk")}
HEADING = "### 14.1z17 "
LD = chr(0x2014)

# UI names the section quotes: they must be the app's exact strings, so the docs never drift from the app.
KEYS = ["analysis.title", "analysis.again", "analysis.run_with", "analysis.for_me", "analysis.runs", "analysis.delete",
        "analysis.auto", "analysis.sees_none", "analysis.better", "analysis.went_well", "analysis.next_time",
        "analysis.not_observed", "analysis.na", "preset.regular", "preset.sales", "preset.project", "preset.cs",
        "preset.recruiting", "preset.support"]

PRINCIPLE = {"en": "Tips never score people; the call analysis scores a call against a standard",
             "uk": "Підказки ніколи не оцінюють людей; аналіз дзвінка оцінює дзвінок за стандартом"}


def section(lang):
    text = DOCS[lang].read_text("utf-8")
    start = text.find(HEADING)
    assert start >= 0, f"{lang}: no section {HEADING.strip()}"
    end = text.find("\n### ", start + 1)
    return text[start:end if end > 0 else len(text)]


def flat(s):
    """The section as one line: a quoted UI text may wrap in the markdown source."""
    return re.sub(r"\s*\n\s*", " ", s)


def i18n(lang):
    return json.loads(I18N[lang].read_text("utf-8"))


def test_section_in_both_languages():
    en, uk = section("en"), section("uk")
    assert "PB-15" in en.splitlines()[0] or "(beta)" in en.splitlines()[0]
    assert "(бета)" in uk.splitlines()[0]
    # both sit right before 14.2, in the same place of the guide
    for lang in DOCS:
        text = DOCS[lang].read_text("utf-8")
        assert text.find(HEADING) < text.find("\n### 14.2 "), lang
    # the same shape: as many bullets in both
    count = lambda s: len(re.findall(r"^- \*\*", s, re.M))
    assert count(en) == count(uk) and count(en) >= 6, (count(en), count(uk))


def test_section_quotes_the_app_strings():
    for lang in DOCS:
        s, strings = flat(section(lang)), i18n(lang)
        for k in KEYS:
            v = strings[k]
            assert v in s, f"{lang}: {k} = {v!r} is not quoted in the section"


def test_section_states_release_1_limits():
    en, uk = flat(section("en")), flat(section("uk"))
    # only the person sees it, the transcript goes only to the person's own AI, nothing to Pacenote's server
    assert "Only you see this analysis." in en and "Цей аналіз бачите лише ви." in uk
    assert "own AI" in en and "власн" in uk
    assert "server" in en and "сервер" in uk
    # a project that keeps call text on this Mac gets no cloud analysis
    assert i18n("en")["analysis.local_only"] in en and i18n("uk")["analysis.local_only"] in uk
    # the quality bar of the replay is a gate, not a claim
    assert "docs/en/bench/call-analysis-replay.md" in en and "docs/uk/bench/call-analysis-replay.md" in uk


def test_principle_amended_in_0_8_7():
    for lang, marker in (("en", "### 14.1i "), ("uk", "### 14.1i ")):
        text = DOCS[lang].read_text("utf-8")
        start = text.find(marker)
        part = text[start:text.find("\n### ", start + 1)]
        assert PRINCIPLE[lang] in part, f"{lang}: the 0.8.7 principle is not amended"
        assert "14.1z17" in part, f"{lang}: the amendment points to the new section"


def test_no_long_dash_in_the_new_text():
    for lang in DOCS:
        assert LD not in section(lang), lang
    assert LD not in (REPO / "rules/whatsnew.yaml").read_text("utf-8")
    unreleased = (REPO / "CHANGELOG.md").read_text("utf-8").split("\n## ")[1]
    assert LD not in unreleased


def test_whatsnew_item():
    text = (REPO / "rules/whatsnew.yaml").read_text("utf-8")
    m = re.search(r"  - id: call_analysis\n((?:    .*\n)+)", text)
    assert m, "whatsnew.yaml has no call_analysis item"
    fields = dict(re.findall(r'    (\w+): "?(.*?)"?\n', m.group(1)))
    for f in ("version", "title_en", "title_uk", "body_en", "body_uk"):
        assert fields.get(f), f
    assert "try" not in fields      # no FeatureRegistry entry for it; CoreChecks whatsNewD3 checks a try id exists
    assert "Settings" in fields["body_en"] and "Налаштування" in fields["body_uk"]
    # versions never go down (also checked by CoreChecks whatsNewD3)
    versions = re.findall(r"^    version: (\S+)$", text, re.M)
    key = lambda v: tuple(int(x) for x in v.split("."))
    assert versions == sorted(versions, key=key)


def test_changelog_entry():
    # anywhere in the file: at release the Unreleased entries move under the version's heading
    text = (REPO / "CHANGELOG.md").read_text("utf-8")
    entries = [e for e in re.split(r"\n(?=- \*\*)", text) if "(PB-15)" in e]
    assert any("14.1z17" in e and "principle" in e for e in entries), "no PB-15 docs entry in the CHANGELOG"
