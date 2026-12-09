"""PB-210 QA: the onboarding Google Calendar offer (static checks of the sources; Swift runs only through the gate)."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "app" / "Sources"
I18N = ROOT / "app" / "Resources" / "i18n"
EM = chr(0x2014)


def keys(lang):
    return json.loads((I18N / (lang + ".json")).read_text(encoding="utf-8"))


def test_gcal_keys_in_both_languages_with_same_placeholders():
    en, uk = keys("en"), keys("uk")
    gk = [k for k in en if k.startswith("gcal.offer.")]
    assert len(gk) >= 7
    for k in gk:
        assert k in uk, k
        assert re.findall(r"\{\w+\}", en[k]) == re.findall(r"\{\w+\}", uk[k]), k
        assert EM not in en[k] and EM not in uk[k], k
    assert set(gk) == {k for k in uk if k.startswith("gcal.offer.")}


def test_every_key_the_card_uses_exists_in_both_languages():
    en, uk = keys("en"), keys("uk")
    card = (SRC / "LiveTips" / "GoogleCalendarOfferCard.swift").read_text(encoding="utf-8")
    used = set(re.findall(r'L\("([\w.]+)"', card))
    assert used
    for k in used:
        assert k in en and k in uk, k


def test_offer_scopes_are_identity_plus_calendar_only():
    core = (SRC / "LiveTipsCore" / "GoogleCalendar.swift").read_text(encoding="utf-8")
    assert "GoogleScopes.identity + GoogleScopes.calendar" in core
    g = (SRC / "LiveTipsCore" / "GoogleCore.swift").read_text(encoding="utf-8")
    cal = re.search(r"static let calendar = \[(.*?)\]", g, re.S).group(1)
    urls = re.findall(r'"(https://[^"]+)"', cal)
    assert len(urls) == 2 and all(u.endswith(".readonly") for u in urls)
    assert all("/auth/calendar." in u for u in urls)


def test_card_passes_the_offer_scopes_not_the_all_in_one_set():
    card = (SRC / "LiveTips" / "GoogleCalendarOfferCard.swift").read_text(encoding="utf-8")
    assert "scopes: GoogleCalendarOffer.scopes" in card
    svc = (SRC / "LiveTips" / "GoogleService.swift").read_text(encoding="utf-8")
    # existing callers keep the old behavior: the default is still the all-in-one set
    assert "scopes: [String] = GoogleScopes.all" in svc


def test_renewals_pass_the_accounts_own_scopes_not_the_default():
    # fix round 1: "Sign in again" and the Drive picker consent used addAccount(hint:) with the default (all scopes),
    # which asked a calendar-only account for drive.file, Docs and Meet
    for name in ("GooglePage.swift", "GooglePicker.swift"):
        src = (SRC / "LiveTips" / name).read_text(encoding="utf-8")
        calls = re.findall(r"addAccount\(hint:[^\n]*", src)
        assert calls, name
        for c in calls:
            assert "scopes: GoogleAccount.renewScopes(" in c, (name, c)
    core = (SRC / "LiveTipsCore" / "GoogleCalendar.swift").read_text(encoding="utf-8")
    assert "func renewScopes(" in core


def test_card_is_placed_in_the_tools_step_and_only_offer_states_show_it():
    tools = (SRC / "LiveTips" / "OnboardingTools.swift").read_text(encoding="utf-8")
    assert "GoogleCalendarOfferCard()" in tools
    card = (SRC / "LiveTips" / "GoogleCalendarOfferCard.swift").read_text(encoding="utf-8")
    assert "s != .hidden" in card
    assert 'L("gcal.offer.unverified")' in card


def test_docs_changelog_en_uk_mention_the_offer_and_the_testing_limit():
    en = (ROOT / "docs" / "en" / "live-tips.md").read_text(encoding="utf-8")
    uk = (ROOT / "docs" / "uk" / "live-tips.md").read_text(encoding="utf-8")
    for t in (en, uk):
        assert "PB-210" in t and "calendar.events.readonly" in t
    assert "after 7 days" in en
    assert "через 7 днів" in uk
    assert "Google Calendar in onboarding" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
