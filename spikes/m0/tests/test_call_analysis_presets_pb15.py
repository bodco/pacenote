"""PB-15 A1 (spec docs/specs/PB-15-call-analysis-presets.md, 4.2, 9, 10.2): rules/call-analysis.yaml is valid.
The same table as CoreChecks callAnalysisPresetsPB15, which reads the file with the Swift subset parser
(CallAnalysisPresets.parse); test_layout_fits_the_swift_parser keeps the file inside that subset."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "rules/call-analysis.yaml"
SALES = yaml.safe_load((ROOT / "rules/sales.yaml").read_text(encoding="utf-8"))
LONG_DASH = chr(0x2014)

NAMES = [
    ("regular", "Regular", "Звичайний"),
    ("sales", "Sales", "Продажі"),
    ("project", "Project and Product", "Проєкт і продукт"),
    ("cs", "Customer success / Account management", "Клієнтський успіх / акаунт-менеджмент"),
    ("recruiting", "Recruiting", "Рекрутинг"),
    ("support", "Support", "Підтримка"),
]
# spec 4.2: (key, weight, may be N/A), in order; Regular's weights are the A2 score fixture's
TABLE = {
    "regular": [("goal", 2, False), ("agenda", 1, True), ("everyone_heard", 2, False), ("decisions", 3, False),
                ("tasks", 3, False), ("open_questions", 1, True), ("recap", 2, False)],
    "sales": [("pain_value", 3, False), ("objections_answered", 3, True), ("talk_share", 2, False),
              ("next_step_dated", 3, False)],
    "project": [("status", 2, False), ("blockers", 3, True), ("scope_decisions", 3, False), ("risks", 2, False),
                ("estimates", 2, True), ("stakeholder_questions", 2, True), ("next_step", 3, False)],
    "cs": [("goals_restated", 3, False), ("value_shown", 3, False), ("health_signals", 2, False),
           ("risks_acknowledged", 3, True), ("expansion", 2, True), ("commitments", 3, False),
           ("next_touchpoint", 2, False)],
    "recruiting": [("role_explained", 1, False), ("questions_tied", 3, False), ("follow_ups", 3, False),
                   ("candidate_talks", 2, False), ("evidence_captured", 3, False), ("candidate_questions", 2, True),
                   ("next_step", 2, False)],
    "support": [("problem_restated", 3, False), ("clarifying_questions", 2, False), ("empathy", 2, False),
                ("cause_or_workaround", 3, False), ("confirmed", 3, False), ("expectations", 2, False),
                ("escalation", 2, True)],
}
CRIT_TEXTS = ["name", "standard", "test", "phrase"]


def _file():
    return yaml.safe_load(PATH.read_text(encoding="utf-8"))


def _scored(p):
    return [c for c in p["criteria"] if c.get("kind") != "flag"]


def _longest_sentence(s: str) -> int:
    """Words of the longest sentence, as CallAnalysisPresets.longestSentence counts them."""
    return max((len(x.split()) for x in re.split(r"[.!?](?=\s|$)", s)), default=0)


def test_top_level():
    f = _file()
    assert f["schema_version"] == 1
    assert f["default_preset"] == "regular"
    assert 0 < f["max_sentence_words"] <= 30


def test_six_presets_with_names_of_10_2():
    f = _file()
    assert [p["key"] for p in f["presets"]] == [k for k, _, _ in NAMES]
    for p, (k, en, uk) in zip(f["presets"], NAMES):
        assert (p["name_en"], p["name_uk"]) == (en, uk), k


def test_criteria_weights_and_na_as_in_4_2():
    na = 0
    for p in _file()["presets"]:
        got = [(c["key"], c.get("weight"), c.get("na_allowed", False)) for c in _scored(p)]
        assert got == TABLE[p["key"]], p["key"]
        keys = [c["key"] for c in p["criteria"]]
        assert len(keys) == len(set(keys)), p["key"]
        na += sum(1 for c in _scored(p) if c.get("na_allowed"))
        for c in p["criteria"]:
            assert c.get("kind", "") in ("", "flag"), c["key"]
            if c.get("kind") == "flag":
                assert "weight" not in c and not c.get("na_allowed"), c["key"]
            else:
                assert c["weight"] in (1, 2, 3), c["key"]
            has_when = bool(c.get("na_when_en") or c.get("na_when_uk"))
            assert has_when == bool(c.get("na_allowed")), f"{p['key']}.{c['key']}: na_when only with na_allowed"
    assert na == 10


def test_every_text_in_en_and_uk_short_and_without_long_dash():
    f = _file()
    cap = f["max_sentence_words"]
    for p in f["presets"]:
        fields = [(p, "name"), (p, "when")]
        for c in p["criteria"]:
            fields += [(c, t) for t in CRIT_TEXTS]
            if c.get("na_allowed"):
                fields.append((c, "na_when"))
        for obj, base in fields:
            for lang in ("en", "uk"):
                v = obj.get(f"{base}_{lang}")
                where = f"{p['key']}.{obj.get('key')}.{base}_{lang}"
                assert isinstance(v, str) and v.strip(), where
                assert LONG_DASH not in v, where
                assert _longest_sentence(v) <= cap, where
    assert LONG_DASH not in PATH.read_text(encoding="utf-8")


def test_recruiting_hard_flag_is_the_only_one():
    flags = [f"{p['key']}.{c['key']}" for p in _file()["presets"] for c in p["criteria"] if c.get("kind") == "flag"]
    assert flags == ["recruiting.unlawful_questions"]


def test_tone_criterion_checks_a_behavior():
    support = next(p for p in _file()["presets"] if p["key"] == "support")
    empathy = next(c for c in support["criteria"] if c["key"] == "empathy")
    assert "in their own words before" in empathy["test_en"]


def test_sales_preset_uses_existing_sales_methods():
    f = _file()
    with_methods = [p["key"] for p in f["presets"] if p.get("method_criteria")]
    assert with_methods == ["sales"]
    s = next(p for p in f["presets"] if p["key"] == "sales")
    assert s["method_weight"] == 3
    assert s["method_default"] in SALES["methods"]
    assert s["method_default"] == SALES["default_method"]
    method_keys = {c["key"] for m in SALES["methods"].values() for c in m.get("criteria", [])}
    assert all(m.get("criteria") for m in SALES["methods"].values())
    own = {c["key"] for c in s["criteria"]}
    assert not own & method_keys, own & method_keys


def test_layout_fits_the_swift_parser():
    """One scalar per line at the indents CallAnalysisPresets.parse reads; every text double-quoted."""
    allowed = {0: None, 2: "- ", 4: "", 6: "- ", 8: ""}
    for n, line in enumerate(PATH.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        assert indent in allowed, f"line {n}: indent {indent}"
        if allowed[indent] == "- ":
            assert body.startswith("- key: "), f"line {n}: an item starts with '- key:'"
            body = body[2:]
        m = re.fullmatch(r"([a-z_]+):(?: (.*))?", body)
        assert m, f"line {n}: one 'key: value' per line"
        k, v = m.group(1), m.group(2) or ""
        assert not v.startswith(("{", "[", "|", ">", "'")), f"line {n}: no flow or block scalars"
        if re.search(r"_(en|uk)$", k):
            assert v.startswith('"') and v.endswith('"'), f"line {n}: a text is double-quoted"
        # the Swift reader knows only \" inside quotes; PyYAML would accept more and the two would disagree
        assert not re.search(r'\\[^"]', v), f"line {n}: the only escape is \\\""
