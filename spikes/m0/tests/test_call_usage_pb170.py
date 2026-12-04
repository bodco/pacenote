"""PB-170: call_usage in the analytics catalog (rules/analytics.yaml): per-role token numbers of a call, numbers and a
model id only, behind Help improve Pacenote, named in PRIVACY (EN and UK)."""
import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
CAT_FILE = ROOT / "rules" / "analytics.yaml"
CAT = yaml.safe_load(CAT_FILE.read_text(encoding="utf-8"))
ROLES = ["classify", "tips", "picture", "hedge", "wrapup"]


def test_payload_shape_is_minutes_plus_five_roles_of_numbers_and_a_model():
    ev = CAT["events"]["call_usage"]
    want = {"minutes": "minutes"}
    for r in ROLES:
        want.update({f"{r}_req": "count", f"{r}_in": "tokens", f"{r}_out": "tokens", f"{r}_cr": "tokens",
                     f"{r}_cw": "tokens", f"{r}_model": "model"})
    assert ev == want


def test_no_free_text_type_can_carry_a_prompt_or_an_answer():
    # every parameter is an int type or the model id pattern: no `code`, no list, no enum that could hold text
    for p, t in CAT["events"]["call_usage"].items():
        kind = CAT["types"][t]["kind"]
        assert kind in ("int", "pattern"), p
        if kind == "pattern":
            assert t == "model" and p.endswith("_model"), p
    assert CAT["types"]["tokens"]["kind"] == "int" and CAT["types"]["tokens"]["min"] == 0
    assert CAT["types"]["tokens"]["max"] >= 4_000_000     # PB-126: a preparation reads 1 to 4 million cache tokens


def test_call_ended_is_unchanged():
    assert "wrapup_req" not in CAT["events"]["call_ended"] and "classify_in" not in CAT["events"]["call_ended"]


def test_embedded_catalog_is_current():
    swift = (ROOT / "app" / "Sources" / "LiveTipsCore" / "AnalyticsCatalog.swift").read_text(encoding="utf-8")
    assert hashlib.sha256(CAT_FILE.read_bytes()).hexdigest() in swift, "run tools/gen_analytics_catalog.py"
    assert "call_usage" in swift


def test_the_app_gates_it_on_the_personal_switch_and_reads_numeric_fields_only():
    src = (ROOT / "app" / "Sources" / "LiveTipsCore" / "CallUsageEvents.swift").read_text(encoding="utf-8")
    assert "personalOn && mayGo" in src
    body = src.split("public static func params")[1].split("public static func hasRoles")[0]
    for text_field in ("text_head", '"tail"', '"text"', '"q"'):
        assert text_field not in body, text_field
    q = (ROOT / "app" / "Sources" / "LiveTipsCore" / "CallQualityEvents.swift").read_text(encoding="utf-8")
    assert '"tip_scored", "call_usage"' in q
    tr = (ROOT / "app" / "Sources" / "LiveTips" / "AnalyticsTracker.swift").read_text(encoding="utf-8")
    assert "CallUsageEvents.sendOnce" in tr


def test_privacy_names_the_token_numbers_en_and_uk_without_em_dash():
    en, uk = (ROOT / "PRIVACY.md").read_text(encoding="utf-8"), (ROOT / "PRIVACY.uk.md").read_text(encoding="utf-8")
    assert "Token numbers per call" in en and "never a prompt, an answer, a transcript or a name" in en
    assert "Кількість токенів за дзвінок" in uk and "ніколи промпт, відповідь, транскрипт чи ім'я" in uk
    assert chr(0x2014) not in en and chr(0x2014) not in uk
