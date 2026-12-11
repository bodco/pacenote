"""PB-15 A20 (spec docs/specs/PB-15-call-analysis-presets.md, 6.1, 6.5, 7.2, 8, 10.5, 13): release-2 docs.

The lead's view of call analysis in the guide (EN and UK together), the privacy paragraph of 10.5 word for word in
PRIVACY.md and PRIVACY.uk.md with the principle sentence of section 8, the 0.8.7 principle no longer saying only the
person sees the analysis, the roadmap line out of Next, What's new and CHANGELOG (Unreleased). Pure file checks.
"""
import json
import re
from pathlib import Path

REPO = Path(__file__).absolute().parents[3]
DOCS = {"en": REPO / "docs/en/live-tips.md", "uk": REPO / "docs/uk/live-tips.md"}
PRIVACY = {"en": REPO / "PRIVACY.md", "uk": REPO / "PRIVACY.uk.md"}
ROADMAP = {"en": REPO / "docs/en/roadmap.md", "uk": REPO / "docs/uk/roadmap.md"}
I18N = {l: REPO / f"app/Resources/i18n/{l}.json" for l in ("en", "uk")}
LD = chr(0x2014)

# Spec 10.5, the owner-approved privacy paragraph (amended 04.12, Decision 1 (b)), word for word, except the first
# sentence, reworded by PB-122 legal-T1 (11.12) for projects kept on the Pacenote server (SX3 section 10).
PARAGRAPH = {
    "en": "The call analysis never sends the transcript to Pacenote's server; in a project kept on the server the "
          "transcript is already stored there with the call's files, encrypted (see Your calls and projects on the "
          "Pacenote server). When your organization turns on the lead's view of "
          "call analysis, the server receives the scores and criterion levels of your shared analyses. Only if an owner, "
          "admin or C-level of your organization also turns on evidence, and you have been told in the app, does it also "
          "receive the analysis's explanations, short quotes (at most 20 words) and suggested phrases, for calls made after "
          "that, except private calls and projects that keep call text on your Mac. Quotes can include what other people on "
          "the call said. The Sales scorecard sends no quotes.",
    "uk": "Аналіз дзвінка ніколи не надсилає транскрипт на сервер Pacenote; у проєкті, що зберігається на сервері, "
          "транскрипт уже зберігається там разом із файлами дзвінка, зашифрований (див. Ваші дзвінки і проєкти на "
          "сервері Pacenote). Коли ваша організація вмикає для керівника перегляд "
          "аналізу дзвінків, сервер отримує оцінки і рівні критеріїв ваших спільних аналізів. Лише якщо власник, адмін чи "
          "C-level вашої організації вмикає ще й докази і вас попереджено в застосунку, сервер отримує також пояснення "
          "аналізу, короткі цитати (до 20 слів) і запропоновані фрази, для дзвінків після цього, крім приватних дзвінків і "
          "проєктів, що тримають текст дзвінків на вашому Mac. Цитати можуть містити слова інших учасників дзвінка. "
          "Скоркарта продажів не надсилає цитат.",
}
# Spec 8: the principle sentence the privacy page states.
PRINCIPLE = {"en": "Tips never score people; the call analysis scores a call against a standard, only where the team "
                   "turns it on",
             "uk": "Підказки ніколи не оцінюють людей; аналіз дзвінка оцінює дзвінок за стандартом, лише там, де це "
                   "вмикає команда"}

# UI names the lead-view text quotes: the app's own strings, so the docs never drift from the app.
KEYS = ["team.lead_view", "team.lead_view.off", "team.lead_view.scores", "team.lead_view.evidence",
        "analysis.sees_scores", "analysis.sees_evidence", "teamtab.analysis.scores_only",
        "teamtab.overview.average", "analysis.delete"]


def flat(s):
    return re.sub(r"\s*\n\s*", " ", s)


def part(text, heading):
    start = text.find(heading)
    assert start >= 0, heading
    end = text.find("\n### ", start + 1)
    return text[start:end if end > 0 else len(text)]


def bullet(section, title):
    m = re.search(r"^- \*\*" + re.escape(title) + r".*?(?=^- \*\*|\Z)", section, re.M | re.S)
    assert m, title
    return flat(m.group(0))


def i18n(lang):
    return json.loads(I18N[lang].read_text("utf-8"))


def test_privacy_paragraph_of_10_5_word_for_word():
    for lang in PRIVACY:
        text = flat(PRIVACY[lang].read_text("utf-8"))
        assert PARAGRAPH[lang] in text, f"{lang}: the 10.5 paragraph is not in {PRIVACY[lang].name}"
        assert PRINCIPLE[lang] in text, f"{lang}: the section 8 sentence is not in {PRIVACY[lang].name}"
        assert LD not in text, lang


def test_privacy_lead_and_server_bullets_name_the_analysis():
    en, uk = PRIVACY["en"].read_text("utf-8"), PRIVACY["uk"].read_text("utf-8")
    # the Organizations bullet (what the lead sees) points to the call analysis
    org_en = next(l for l in en.splitlines() if l.startswith("- **Organizations"))
    org_uk = next(l for l in uk.splitlines() if l.startswith("- **Організації"))
    assert "call analysis" in org_en and "аналіз" in org_uk
    # one call analysis bullet in each language, the transcript only to the person's own AI
    ca_en = [l for l in en.splitlines() if l.startswith("- **Call analysis")]
    ca_uk = [l for l in uk.splitlines() if l.startswith("- **Аналіз дзвінків")]
    assert len(ca_en) == 1 and len(ca_uk) == 1
    assert "under your own key or account" in ca_en[0] and "під вашим власним ключем чи акаунтом" in ca_uk[0]
    # removal: off, lowered, private, deleted
    for word in ("off", "private", "Delete analysis"):
        assert word in ca_en[0], word
    for word in ("вимик", "приватн", i18n("uk")["analysis.delete"]):
        assert word in ca_uk[0], word


def test_principle_no_longer_release_1():
    for lang, stale in (("en", "In this release only you see the analysis"), ("uk", "У цьому релізі аналіз")):
        p = flat(part(DOCS[lang].read_text("utf-8"), "### 14.1i "))
        assert stale not in p, f"{lang}: 14.1i still says only the person sees the analysis"
        assert PRINCIPLE[lang] in p, lang
        assert "14.1z17" in p and "14.1z5" in p, lang


def test_guide_lead_view_section():
    titles = {"en": "What reaches Pacenote's server", "uk": "Що потрапляє на сервер Pacenote"}
    for lang in DOCS:
        s = flat(part(DOCS[lang].read_text("utf-8"), "### 14.1z17 "))
        strings = i18n(lang)
        for k in KEYS:
            assert strings[k] in s, f"{lang}: {k} = {strings[k]!r} is not quoted in 14.1z17"
        b = bullet(part(DOCS[lang].read_text("utf-8"), "### 14.1z17 "), titles[lang])
        assert "20" in b and "24" in b and "400" in b, lang
        assert LD not in s, lang
    en = bullet(part(DOCS["en"].read_text("utf-8"), "### 14.1z17 "), titles["en"])
    for words in ("never", "What went well", "hard flag", "private", "employer", "Who viewed my calls"):
        assert words in en, words
    uk = bullet(part(DOCS["uk"].read_text("utf-8"), "### 14.1z17 "), titles["uk"])
    for words in ("ніколи", i18n("uk")["analysis.went_well"], "приватн", "роботодав", "Хто переглядав мої дзвінки"):
        assert words in uk, words


def test_who_sees_a_call_names_the_analysis():
    for lang, title in (("en", "Who sees a call."), ("uk", "Хто бачить дзвінок.")):
        b = bullet(part(DOCS[lang].read_text("utf-8"), "### 14.1z5 "), title)
        assert "14.1z17" in b, f"{lang}: Who sees a call does not point to the call analysis"


def test_roadmap_line_out_of_next():
    lines = {"en": "**Call analysis against a standard.**", "uk": "**Аналіз дзвінка за стандартом.**"}
    heads = {"en": ("### Now", "### Next", "### Later", "## What shipped"),
             "uk": ("### Зараз", "### Далі", "### Пізніше", "## Що вже випущено")}
    for lang in ROADMAP:
        text = ROADMAP[lang].read_text("utf-8")
        h_now, h_next, h_later, h_shipped = heads[lang]
        assert all(text.count(h) == 1 for h in heads[lang]), lang
        nxt = text[text.find(h_next):text.find(h_later)]
        now = text[text.find(h_now):text.find(h_next)]
        shipped = text[text.find(h_shipped):]
        assert lines[lang] not in nxt, f"{lang}: the call analysis is still planned"
        # until the release it sits in Now with its version; the release step moves it to What shipped
        assert (lines[lang] in now and "0.29" in now) or "0.29" in shipped, f"{lang}: no call analysis with its version"
        assert LD not in text, lang


def test_whatsnew_lead_item():
    text = (REPO / "rules/whatsnew.yaml").read_text("utf-8")
    items = dict(re.findall(r"  - id: (\w+)\n((?:    .*\n)+)", text))
    assert "call_analysis_lead" in items
    fields = dict(re.findall(r'    (\w+): "?(.*?)"?\n', items["call_analysis_lead"]))
    for f in ("version", "title_en", "title_uk", "body_en", "body_uk"):
        assert fields.get(f), f
    assert "try" not in fields
    assert "Settings > Team" in fields["body_en"] and "Налаштування > Команда" in fields["body_uk"]
    # the release-1 item no longer says only the person sees the analysis: both ship in the same version
    first = dict(re.findall(r'    (\w+): "?(.*?)"?\n', items["call_analysis"]))
    assert "only you see it" not in first["body_en"] and "бачите його лише ви" not in first["body_uk"]
    versions = re.findall(r"^    version: (\S+)$", text, re.M)
    key = lambda v: tuple(int(x) for x in v.split("."))
    assert versions == sorted(versions, key=key)
    assert LD not in text


def test_changelog_entry():
    text = (REPO / "CHANGELOG.md").read_text("utf-8")
    unreleased = text.split("\n## ")[1]
    entries = [e for e in re.split(r"\n(?=- \*\*)", text) if "(PB-15)" in e]
    assert any("privacy policy" in e and "lead" in e for e in entries), "no PB-15 release-2 docs entry"
    assert LD not in unreleased
