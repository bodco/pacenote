"""PB-170: call_usage in the analytics catalog (rules/analytics.yaml): per-role token numbers of a call, numbers and a
model id only, behind Help improve Pacenote, named in PRIVACY (EN and UK)."""
import hashlib
import os
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
CAT_FILE = ROOT / "rules" / "analytics.yaml"
CAT = yaml.safe_load(CAT_FILE.read_text(encoding="utf-8"))
ROLES = ["prep", "classify", "tips", "picture", "hedge", "wrapup"]
REC = ROOT / "recorder"


def test_payload_shape_is_minutes_plus_six_roles_of_numbers_and_a_model():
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
    send_usage = tr.split("private func sendUsage")[1].split("private func sendQuality")[0]
    assert "usageQueue.async" in send_usage and "CallUsageEvents.sendOnce" in send_usage   # fix round 1 (B2): off the main thread
    base = (ROOT / "app" / "Sources" / "CoreChecks" / "MainThreadIOBaseline.swift").read_text(encoding="utf-8")
    assert "CallUsageEvents." not in base


def _load_lt():
    import importlib.machinery
    import importlib.util
    import sys
    loader = importlib.machinery.SourceFileLoader("lt_cli_pb170", str(REC / "bin" / "lt"))
    spec = importlib.util.spec_from_loader("lt_cli_pb170", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_cli_pb170"] = mod
    loader.exec_module(mod)
    return mod


def test_automatic_pick_carries_the_numbers_of_the_same_preparation(tmp_path):
    """Fix round 1 (B1): lt prep-check --adopt-prep copies <prep>.prep-usage.json of the prep whose brief it adopted,
    never the numbers of another prep."""
    import json
    lt = _load_lt()
    folder = tmp_path / "proj" / "live" / "2026-12-04-renewal"
    (folder / ".work").mkdir(parents=True)
    old = folder / "prep-2026-12-04-0900-renewal"
    new = folder / "prep-2026-12-04-0950-renewal"
    Path(str(old) + ".brief.md").write_text("# Live Brief: Renewal\n", encoding="utf-8")
    (folder / ".work" / (old.name + ".prep-usage.json")).write_text(json.dumps({"runs": 1, "input": 1}), encoding="utf-8")
    Path(str(new) + ".brief.md").write_text("# Live Brief: Renewal\n", encoding="utf-8")
    own = {"runs": 1, "input": 40000, "output": 29800, "cache_read": 1890000, "cache_write": 190000, "model": "claude-sonnet-5-5"}
    (folder / ".work" / (new.name + ".prep-usage.json")).write_text(json.dumps(own), encoding="utf-8")
    os.utime(str(old) + ".brief.md", (1, time.time() - 600))
    os.utime(folder / ".work" / (old.name + ".prep-usage.json"), (1, time.time()))     # newer numbers of the older prep
    call = folder / "2026-12-04-1000-renewal.app"
    got = lt.adopt_prep(str(call))
    assert got[".brief.md"] == new.name + ".brief.md"
    assert got[".prep-usage.json"] == new.name + ".prep-usage.json"
    assert json.loads((folder / ".work" / "2026-12-04-1000-renewal.app.prep-usage.json").read_text(encoding="utf-8")) == own


def test_automatic_pick_without_numbers_adopts_none(tmp_path):
    lt = _load_lt()
    folder = tmp_path / "proj" / "live" / "2026-12-04-renewal"
    (folder / ".work").mkdir(parents=True)
    Path(str(folder / "prep-2026-12-04-0950-renewal") + ".brief.md").write_text("# Live Brief: Renewal\n", encoding="utf-8")
    got = lt.adopt_prep(str(folder / "2026-12-04-1000-renewal.app"))
    assert ".brief.md" in got and ".prep-usage.json" not in got


def test_the_app_copies_the_numbers_with_the_chosen_and_the_late_preparation():
    eng = (ROOT / "app" / "Sources" / "LiveTips" / "CallEngine.swift").read_text(encoding="utf-8")
    late = eng.split("func adoptLatePrep")[1].split("func adoptPrep")[0]
    chosen = eng.split("func adoptPrep")[1].split("sheetPreset")[0]
    assert "CallUsageEvents.prepSuffix" in late and "CallUsageEvents.prepSuffix" in chosen
    fresh = (ROOT / "app" / "Sources" / "LiveTips" / "Freshness.swift").read_text(encoding="utf-8")
    assert "CallUsageEvents.prepUsage" in fresh


def test_privacy_names_the_token_numbers_en_and_uk_without_em_dash():
    en, uk = (ROOT / "PRIVACY.md").read_text(encoding="utf-8"), (ROOT / "PRIVACY.uk.md").read_text(encoding="utf-8")
    assert "Token numbers per call" in en and "never a prompt, an answer, a transcript or a name" in en
    assert "Кількість токенів за дзвінок" in uk and "ніколи промпт, відповідь, транскрипт чи ім'я" in uk
    assert chr(0x2014) not in en and chr(0x2014) not in uk
