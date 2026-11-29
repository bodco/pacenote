"""PB-130 (Calls > Continue an ended call with live tips): T13b (the notes rewrite at the second end reads both parts)
and the Python half of T20 (the analytics, usage and quality rules know a continued call)."""
from pathlib import Path
from types import SimpleNamespace

import yaml

from livetips_m0 import callnotes

ROOT = Path(__file__).resolve().parents[3]
CALL = "2026-11-26-1400-weekly-sync-with-northwind.app.md"
PART1 = "[14:00:05] Emily Carter: Let us review the Northwind rollout plan.\n"
PART2 = "[14:52:10] Ryan Hayes: The pricing page update goes out on Friday.\n"
TRANSCRIPT = ("# Live transcript: Weekly sync with Northwind\n- Start: 2026-11-26 14:00\n\n" + PART1
              + "\n--- end of recording 14:20:00 ---\n\n--- call continued 14:52:07 ---\n" + PART2)


class FakeModel:
    def __init__(self, fail=False):
        self.prompts, self.fail = [], fail

    def complete(self, model, system, user, max_tokens, cache_ttl=None):
        self.prompts.append(user)
        if self.fail:
            return SimpleNamespace(error="offline", text="", model=model, input_tokens=0, cache_write_5m=0,
                                   cache_write_1h=0, cache_read=0, output_tokens=0)
        return SimpleNamespace(error=None, text="## Meeting notes\n### TL;DR\nRollout and pricing.\n", model=model,
                               input_tokens=10, cache_write_5m=0, cache_write_1h=0, cache_read=0, output_tokens=10)


def _call(tmp_path, monkeypatch):
    monkeypatch.setattr(callnotes.call_layout, "place", lambda name, folder: Path(folder) / name)
    md = tmp_path / CALL
    md.write_text(TRANSCRIPT, encoding="utf-8")
    return md


def test_rewrite_reads_the_named_file_over_both_parts(tmp_path, monkeypatch):
    md = _call(tmp_path, monkeypatch)
    (tmp_path / CALL.replace(".md", ".named.md")).write_text(TRANSCRIPT.replace("Ryan Hayes", "Ryan Hayes (named)"), encoding="utf-8")
    fake = FakeModel()
    assert callnotes.make_notes(md, "claude-sonnet-5-5", "en", provider=fake, rewrite=True)["ok"]
    assert fake.prompts and "Ryan Hayes (named)" in fake.prompts[0] and "Emily Carter" in fake.prompts[0]
    assert fake.prompts[0].index("call continued") < fake.prompts[0].index("Ryan Hayes (named)")


def test_rewrite_without_a_named_file_reads_the_whole_transcript(tmp_path, monkeypatch):
    md = _call(tmp_path, monkeypatch)          # speakers off in part 2: the recorder removed the part 1 .named.md (T10b)
    fake = FakeModel()
    assert callnotes.make_notes(md, "claude-sonnet-5-5", "en", provider=fake, rewrite=True)["ok"]
    assert fake.prompts and PART1.strip()[11:] in fake.prompts[0] and PART2.strip()[11:] in fake.prompts[0]


def test_a_model_failure_keeps_the_part1_notes(tmp_path, monkeypatch):
    md = _call(tmp_path, monkeypatch)
    notes = tmp_path / CALL.replace(".md", ".notes.md")
    notes.write_bytes(b"## Meeting notes\npart 1 notes\n")
    try:
        r = callnotes.make_notes(md, "claude-sonnet-5-5", "en", provider=FakeModel(fail=True), rewrite=True)
        assert not r.get("ok")
    except RuntimeError:
        pass
    assert notes.read_bytes() == b"## Meeting notes\npart 1 notes\n"


def _yaml(name):
    return yaml.safe_load((ROOT / "rules" / name).read_text(encoding="utf-8"))


def test_rules_know_a_continued_call():
    a = _yaml("analytics.yaml")
    assert a["events"]["call_resumed"] == {"n": "small", "gap_min": "minutes", "end_reason": "code"}
    assert a["events"]["call_ended"]["resumed"] == "small"
    assert a["values"]["call_resumed.end_reason"] == ["end_call", "meeting_end", "up_next", "orphan"]
    assert _yaml("usage.yaml")["events"]["call_resumed"] == ["n"]
    q = (ROOT / "rules" / "quality.yaml").read_text(encoding="utf-8")
    assert "sum of call_ended.tips over the call's parts" in q
