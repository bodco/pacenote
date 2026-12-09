"""PB-207 QA: the plain-words install step and the permissions step (texts and wiring, no Swift needed)."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
I18N = ROOT / "app" / "Resources" / "i18n"
SRC = ROOT / "app" / "Sources"


def cat(lang):
    return json.loads((I18N / (lang + ".json")).read_text(encoding="utf-8"))


def ph(s):
    return sorted(re.findall(r"\{\w+\}", s))


def test_catalogs_same_keys_and_placeholders():
    en, uk = cat("en"), cat("uk")
    assert set(en) == set(uk)
    assert [k for k in en if ph(en[k]) != ph(uk[k])] == []


def test_new_keys_have_no_long_dash():
    for lang in ("en", "uk"):
        c = cat(lang)
        bad = [k for k, v in c.items()
               if "\u2014" in v and (k.startswith(("perm.", "cl.tech.", "cl.time.")) or k == "cl.req.head2")]
        assert bad == []


def test_install_step_names_no_python():
    # names, reasons, notes and loader texts; only cl.tech.* (under Details) may name the technical parts
    keys = ["cl.req.speech", "cl.req.speech.why", "cl.req.search", "cl.req.search.why", "cl.req.engine",
            "cl.req.engine.why", "cl.req.head2", "cl.note.link", "setup.python.missing", "setup.python.own",
            "setup.loader.now", "setup.loader.eta", "cl.time.note", "onb.install.title", "onb.install.body",
            "setup.interrupted", "setup.blocked"]
    for lang in ("en", "uk"):
        c = cat(lang)
        bad = [k for k in keys if any(w in c[k].lower() for w in ("python", "mlx", "bge"))]
        assert bad == [], (lang, bad)


def test_every_state_and_pane_text_exists():
    for lang in ("en", "uk"):
        c = cat(lang)
        for k in ("perm.state.granted", "perm.state.notAsked", "perm.state.denied", "perm.openSettings", "perm.pane",
                  "perm.pane.microphone", "perm.pane.systemAudio", "perm.pane.screen", "perm.pane.calendars"):
            assert c.get(k), (lang, k)


def test_every_static_L_key_used_by_the_new_code_exists():
    en = cat("en")
    used = set()
    for f in ("PermissionsStep.swift", "ComponentsChecklist.swift", "Setup.swift"):
        used |= set(re.findall(r'L\("([a-zA-Z0-9_.]+)"', (SRC / "LiveTips" / f).read_text(encoding="utf-8")))
    static = sorted(k for k in used if not k.endswith("."))
    assert [k for k in static if k not in en] == []
    for g in ("speech", "search", "engine"):
        assert "cl.tech." + g in en and "cl.req." + g in en and "cl.req." + g + ".why" in en


def test_onboarding_delegates_permissions_to_the_new_step():
    t = (SRC / "LiveTips" / "Onboarding.swift").read_text(encoding="utf-8")
    assert "Privacy_Microphone" not in t and "PermissionsStep(m: m)" in t
