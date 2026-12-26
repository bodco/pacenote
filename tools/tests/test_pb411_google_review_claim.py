"""PB-411: no text may claim the app is in Google's review (verification was not submitted)."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "Resources" / "i18n"
DOCS = [ROOT / "docs" / "en" / "live-tips.md", ROOT / "docs" / "uk" / "live-tips.md"]
CLAIM = re.compile(r"in Google.s review|на перевірці в Google", re.I)


def _texts():
    for name in ("en.json", "uk.json"):
        for k, v in json.loads((RES / name).read_text(encoding="utf-8")).items():
            yield f"{name}:{k}", v
    for p in DOCS:
        yield str(p.name), p.read_text(encoding="utf-8").replace("\n", " ")
    for p in (ROOT / "win" / "app" / "src").rglob("*"):
        if p.suffix in (".ts", ".tsx", ".json", ".rs") and p.is_file():
            yield str(p), p.read_text(encoding="utf-8", errors="ignore")


def test_no_review_claim_anywhere():
    found = [k for k, v in _texts() if isinstance(v, str) and CLAIM.search(v)]
    assert not found, found


def test_unverified_text_explains_and_keeps_steps():
    for name in ("en.json", "uk.json"):
        v = json.loads((RES / name).read_text(encoding="utf-8"))["google.unverified"]
        assert "Advanced" in v and "Go to Pacenote" in v and "hasn't verified" in v
