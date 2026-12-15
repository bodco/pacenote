"""PB-162 T0 and T0b: section 11 of the AI routes spec records a verdict per provider."""
import re
from pathlib import Path

SPEC = Path(__file__).absolute().parents[2] / "docs" / "specs" / "PB-162-ai-routes-v1.md"
VERDICTS = ("allowed", "not allowed", "unclear")
PROVIDERS = ("Anthropic", "OpenAI", "Google")


def section11() -> str:
    text = SPEC.read_text(encoding="utf-8")
    m = re.search(r"^## 11\. .*?(?=^## 12\. )", text, re.S | re.M)
    assert m, "section 11 missing"
    return m.group(0)


def rows():
    out = {}
    for line in section11().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) >= 6 and cells[0] in PROVIDERS:
            out[cells[0]] = cells
    return out


def test_three_providers_with_verdict_date_and_url():
    r = rows()
    assert set(r) == set(PROVIDERS)
    for name, c in r.items():
        assert "https://" in c[1], name
        assert re.search(r"\d{4}-\d{2}-\d{2}", c[2]), name
        assert c[4].strip("*").lower() in VERDICTS, name
        assert c[5], name


def test_each_provider_has_read_date_and_real_clause():
    for name, c in rows().items():
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", c[2]), (name, "date must be only the read date")
        clause = c[3].lower()
        assert len(c[3]) >= 60, (name, "clause too short")
        assert not clause.startswith(("none", "not read", "n/a", "-")), name
        assert "not read" not in clause and "not fetched" not in clause, name


def test_risk_accepted_paragraph_and_later_route():
    text = section11()
    assert "Risk accepted by the owner" in text
    assert "apps_plan_accounts" in text
    assert "Sign in with ChatGPT" in text


def test_flag_off_unless_allowed():
    for name, c in rows().items():
        if c[4].strip("*").lower() != "allowed":
            assert "off" in c[5].lower(), name


def test_no_em_dash():
    assert chr(0x2014) not in section11()
