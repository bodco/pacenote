"""W8 (parity D3, slice 2): the Windows Prepare runs the Mac's Claude API way (apiprep) from the core and the call
adopts the brief. No real API: a fake model answers each pass."""
import datetime as dt
import json
from pathlib import Path

from livetips_m0 import apiprep, call_layout, prepcall
from livetips_m0.providers import FakeProvider
from livetips_m0.prompt import PromptBuilder
from livetips_m0.rules import Rules

BRIEF = "# Live Brief: Weekly sync with Mike (prep)\n\n## 1. Goal\nAgree the release date with Mike.\n\n## 7. Insight Bank\n- none\n"
CARDS = [{"id": "c1", "triggers": ["release date"], "gist": "The release moved to March 3", "say": "We ship on March 3."}]
FACTS = [{"id": "f1", "title": "Release", "text": "The release is on March 3.", "keywords": ["release"]}]


def fake_model(monkeypatch):
    answers = iter([BRIEF, "## 6. My update\nWe ship on March 3.", json.dumps(CARDS), json.dumps(FACTS)])
    seen = []

    def make(key, timeout=0, workspace_id=""):
        assert key == "test-key-not-real"
        def answer(model, user):
            seen.append(user)
            return next(answers)
        return FakeProvider(answer)
    monkeypatch.setattr(apiprep, "AnthropicProvider", make)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    return seen


def test_the_base_is_in_the_folder_the_recorder_makes_for_the_call(tmp_path):
    when = dt.datetime(2026, 12, 18, 9, 5)
    base = prepcall.base_for(tmp_path, "Weekly sync, with Mike!", when)
    assert base == tmp_path / "live" / "2026-12-18-weekly-sync-with-mike" / "prep-2026-12-18-0905-weekly-sync-with-mike"
    assert (base.parent / call_layout.WORK_DIR).is_dir()
    assert prepcall.slugify("   ") == "meeting"
    assert prepcall.langs_of("EN, uk,,x y,en") == ["en", "uk"]
    assert prepcall.langs_of("") == ["en"]


def test_the_request_has_the_fields_of_the_macs_packed_request(tmp_path):
    r = prepcall.request(tmp_path, "  Weekly   sync ", dt.datetime(2026, 12, 18, 9, 5), ["uk", "en"], "x" * 30_000, "S", "")
    for k in ("title", "when", "project_name", "root", "config", "audience", "call_type", "languages", "context",
              "files", "folders", "live", "notion", "skill", "base", "model", "use_project_folder", "brief_lang"):
        assert k in r, k
    assert r["title"] == "Weekly sync" and r["when"] == "2026-12-18 09:05" and r["brief_lang"] == "uk"
    assert len(r["context"]) == prepcall.CONTEXT_CAP
    assert apiprep.model_for(r["model"]) == apiprep.DEFAULT_MODEL


def test_prepare_writes_the_brief_cards_and_facts_through_apiprep(tmp_path, monkeypatch, capsys):
    seen = fake_model(monkeypatch)
    project = tmp_path / "Calls"
    ctx = tmp_path / "ctx.txt"
    ctx.write_text("Mike asks about the release date.", encoding="utf-8")
    code = prepcall.main(["prepare", "--project", str(project), "--title", "Weekly sync with Mike", "--langs", "en",
                          "--skill", str(tmp_path / "no-skill"), "--state", str(tmp_path / "state"),
                          "--context-file", str(ctx)])
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.strip()]
    res = lines[-1]
    assert code == 0, res
    assert res["prepared"] and res["error"] is None
    assert any(x.get("stage") == "model" for x in lines)          # the progress lines reach the shell
    brief = Path(res["brief"])
    assert brief.read_text(encoding="utf-8").startswith("# Live Brief: Weekly sync with Mike")
    assert "We ship on March 3." in brief.read_text(encoding="utf-8")
    base = res["base"]
    assert json.loads(call_layout.sidecar(base, ".cards.json").read_text(encoding="utf-8")) == CARDS
    assert json.loads(call_layout.sidecar(base, ".facts.json").read_text(encoding="utf-8")) == FACTS
    assert "Mike asks about the release date." in seen[0]           # the PM's context is in the pack
    assert "test-key-not-real" not in json.dumps(lines)


def test_prepare_without_a_key_says_so_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CLAUDE_API", raising=False)
    code = prepcall.main(["prepare", "--project", str(tmp_path), "--title", "Sync", "--state", str(tmp_path / "s")])
    res = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert code == 1 and not res["prepared"] and "No API key" in res["error"]
    assert not list((tmp_path / "live").rglob("*.brief.md"))


def test_the_call_adopts_the_chosen_brief_and_the_tips_engine_reads_it(tmp_path, monkeypatch, capsys):
    fake_model(monkeypatch)
    prepcall.main(["prepare", "--project", str(tmp_path), "--title", "Weekly sync with Mike", "--state", str(tmp_path / "s")])
    base = json.loads(capsys.readouterr().out.splitlines()[-1])["base"]
    folder = Path(base).parent
    md = folder / "2026-12-18-0907-weekly-sync-with-mike.app.md"
    md.write_text("", encoding="utf-8")
    assert prepcall.adopt(base, md) == [".brief.md", ".cards.json", ".facts.json"]
    stem = str(md)[:-3]
    assert call_layout.sidecar(stem, ".brief.md") == folder / "2026-12-18-0907-weekly-sync-with-mike.app.brief.md"
    assert call_layout.sidecar(stem, ".cards.json").parent.name == call_layout.WORK_DIR
    # the engine's own paths for this transcript (replay.build_engine) find the brief and the fact book
    pb = PromptBuilder(Rules(), {"tips_lang": "en", "langs": ["en"]}, brief_path=call_layout.sidecar(stem, ".brief.md"),
                       facts_path=call_layout.sidecar(stem, ".facts.json"), cards_path=call_layout.sidecar(stem, ".cards.json"))
    assert "Agree the release date with Mike." in pb._brief
    pb.refresh_facts()
    assert "March 3" in pb.corpus()
    # a second adopt never replaces what the call has
    call_layout.sidecar(stem, ".brief.md").write_text("# edited", encoding="utf-8")
    assert prepcall.adopt(base, md) == []
    assert call_layout.sidecar(stem, ".brief.md").read_text(encoding="utf-8") == "# edited"


def test_adopt_refuses_a_base_of_another_project_or_not_a_prep(tmp_path):
    other = tmp_path / "other" / "live" / "2026-12-18-x"
    other.mkdir(parents=True)
    (other / "prep-2026-12-18-0900-x.brief.md").write_text("# not this call", encoding="utf-8")
    call = tmp_path / "mine" / "live" / "2026-12-18-x"
    call.mkdir(parents=True)
    md = call / "2026-12-18-0901-x.app.md"
    md.write_text("", encoding="utf-8")
    assert prepcall.adopt(other / "prep-2026-12-18-0900-x", md) == []
    (call / "2026-12-18-0900-x.brief.md").write_text("# a call, not a prep", encoding="utf-8")
    assert prepcall.adopt(call / "2026-12-18-0900-x", md) == []
    assert prepcall.adopt(call / "prep-2026-12-18-0900-x", call / "notes.txt") == []
    assert not (call / "2026-12-18-0901-x.app.brief.md").exists()
