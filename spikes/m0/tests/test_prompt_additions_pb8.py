"""PB-8 (owner request 25.11, rules/prompts.yaml): the PM's additions go at the very end of every prompt, after the
safety and language rules, on every AI route (the engine's prompts are the same text for every provider); without
additions every prompt is byte for byte as before; each generated artifact keeps a stamp."""
import json
import re
import types
from pathlib import Path

import pytest
import yaml

from livetips_m0 import prompt_additions as PA

ROOT = Path(__file__).resolve().parents[3]
RULES = yaml.safe_load((ROOT / "rules/prompts.yaml").read_text("utf-8"))
SWIFT = (ROOT / "app/Sources/LiveTipsCore/PromptAdditions.swift").read_text("utf-8")
ADD = "Always name the owner of each action item. Keep {LANG} and {braces} as written."


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Additions for every prompt in the file the app writes, given to the engine by LT_PROMPT_ADDITIONS."""
    p = tmp_path / "state" / "prompt-additions.json"
    p.parent.mkdir()
    p.write_text(json.dumps({"schema_version": 1, "prompts": {i: {"text": ADD + " (" + i + ")", "updated": "2026-11-25T10:00:00Z"}
                                                              for i in PA.IDS}}), "utf-8")
    monkeypatch.setenv(PA.ENV, str(p))
    return p


def block(pid):
    return PA.BLOCK.replace("{SCOPE}", PA.SCOPE[pid]).replace("{TEXT}", ADD + " (" + pid + ")")


def test_the_rules_file_and_both_helpers_agree():
    assert tuple(RULES["ids"]) == PA.IDS
    assert tuple((k, tuple(v)) for k, v in RULES["groups"].items()) == PA.GROUPS
    assert RULES["block"] == PA.BLOCK and RULES["scope"] == PA.SCOPE
    assert RULES["env"] == PA.ENV and RULES["max_chars"] == PA.MAX_CHARS
    assert RULES["stamp"]["file"] == PA.STAMP_SUFFIX and tuple(RULES["stamp"]["ids"]) == PA.STAMP_IDS
    # the Swift twin carries the same block text and scope lines (JSON-escaped in a Swift string literal)
    assert json.dumps(PA.BLOCK)[1:-1] in SWIFT
    assert all('"%s": "%s"' % (k, v) in SWIFT for k, v in PA.SCOPE.items())
    assert chr(0x2014) not in PA.BLOCK + "".join(PA.SCOPE.values())


def test_without_additions_every_prompt_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv(PA.ENV, raising=False)
    assert PA.append("X {LANG}", "notes") == "X {LANG}" and PA.block("tips") == ""
    monkeypatch.setenv(PA.ENV, str(tmp_path / "missing.json"))
    assert PA.load() == {} and PA.stamp("brief") == {"version": "default"}
    (tmp_path / "bad.json").write_text("{not json")
    monkeypatch.setenv(PA.ENV, str(tmp_path / "bad.json"))
    assert PA.load() == {}
    (tmp_path / "blank.json").write_text(json.dumps({"prompts": {"notes": {"text": "  \n ", "updated": "x"}}}))
    monkeypatch.setenv(PA.ENV, str(tmp_path / "blank.json"))
    assert PA.load() == {} and PA.append("A", "notes") == "A"


def test_append_is_last_and_keeps_braces(store):
    out = PA.append("Rules. Write in {LANG}.".replace("{LANG}", "English"), "followup")
    assert out.startswith("Rules. Write in English.")
    assert out.endswith(ADD + " (followup)")
    assert "{LANG} and {braces}" in out
    assert out.index("Write in English") < out.index("THE PM'S ADDITIONS") < out.index(ADD)
    assert "the rule above wins" in out


def test_the_file_is_read_again_when_it_changes(store):
    assert PA.text("notes").endswith("(notes)")
    store.write_text(json.dumps({"prompts": {"notes": {"text": "Shorter please", "updated": "2026-11-26T08:00:00Z"}}}))
    import os
    os.utime(store, (1, 1))
    assert PA.text("notes") == "Shorter please" and PA.text("tips") == ""
    store.write_text(json.dumps({"prompts": {"notes": {"text": "x" * 5000, "updated": "d"}}}))
    os.utime(store, (2, 2))
    assert len(PA.text("notes")) == PA.MAX_CHARS


class Prov:
    def __init__(self):
        self.systems = []

    def complete(self, model, system, user, max_tokens, cache_ttl=None):
        self.systems.append(system[0]["text"])
        return types.SimpleNamespace(text="## Summary\nok\n## Topics\n- t", error=None, model=model, input_tokens=1,
                                     cache_write_5m=0, cache_write_1h=0, cache_read=0, output_tokens=1)


def test_notes_summary_and_recap_get_their_additions_last_and_a_stamp(tmp_path, store):
    from livetips_m0 import callnotes as CN
    md = tmp_path / "2026-11-25-1000-sync.md"
    md.write_text("# Live transcript: Sync\n[10:00:01] Me (en): We ship on Friday, 3 tickets left.\n")
    prov = Prov()
    assert CN.make_notes(md, "m", "en", provider=prov)["ok"]
    part, merge, *rest = prov.systems
    meeting = prov.systems[-1]
    assert part.endswith(block("notes")) and "Write in English" in part.split("THE PM'S ADDITIONS")[0]
    assert merge.endswith(block("notes") + block("summary"))
    assert meeting.endswith(block("summary") + block("recap"))
    assert meeting.index("Write in English") < meeting.index("THE PM'S ADDITIONS")
    st = PA.read_stamps(md)
    assert st["notes"] == {"version": "additions", "date": "2026-11-25T10:00:00Z"}
    assert set(st) == {"notes", "summary", "recap"}
    assert PA.stamp_path(md).parent.name in (tmp_path.name, ".work")


def test_notes_without_additions_send_the_old_prompts_and_stamp_default(tmp_path, monkeypatch):
    from livetips_m0 import callnotes as CN
    monkeypatch.delenv(PA.ENV, raising=False)
    md = tmp_path / "2026-11-25-1000-sync.md"
    md.write_text("# Live transcript: Sync\n[10:00:01] Me (en): Friday.\n")
    prov = Prov()
    CN.make_notes(md, "m", "en", provider=prov)
    assert not any("THE PM'S ADDITIONS" in s for s in prov.systems)
    assert prov.systems[0] == CN.PART_SYS.format(LANG="English", NAMES="")
    assert PA.read_stamps(md)["summary"] == {"version": "default"}


def test_followup_draft_and_revise(tmp_path, store, monkeypatch, capsys):
    from livetips_m0 import followup
    md = tmp_path / "call.md"
    md.write_text("[13:01:04] Emily (en): We sign next week.\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(followup, "ask_json", lambda system, *a: (seen.append(system), ({"subject": "S", "body": "B"}, None))[1])
    assert followup.main(["--md", str(md), "--lang", "en"]) == 0
    d = tmp_path / "d.json"
    d.write_text(json.dumps({"subject": "S", "body": "B"}))
    assert followup.main(["--md", str(md), "--lang", "en", "--draft", str(d), "--instruction", "Shorter"]) == 0
    assert all(s.endswith(block("followup")) and s.index("English") < s.index("THE PM'S ADDITIONS") for s in seen)
    assert PA.read_stamps(md) == {"followup": {"version": "additions", "date": "2026-11-25T10:00:00Z"}}


def test_an_edit_during_a_notes_run_changes_neither_its_prompts_nor_its_stamp(tmp_path, store):
    """Review r1: the stamp was read at the end of the run, so an edit in Settings during a long run gave it the new
    date while the prompts had the old text. Now one snapshot at the start feeds the prompts and the stamp."""
    from livetips_m0 import callnotes as CN
    md = tmp_path / "2026-11-25-1000-sync.md"
    md.write_text("# Live transcript: Sync\n[10:00:01] Me (en): We ship on Friday, 3 tickets left.\n")

    class Editing(Prov):
        def complete(self, *a, **k):
            store.write_text(json.dumps({"prompts": {i: {"text": "Much longer new text for " + i, "updated": "2026-11-26T09:00:00Z"}
                                                     for i in PA.IDS}}), "utf-8")
            return super().complete(*a, **k)
    prov = Editing()
    CN.make_notes(md, "m", "en", provider=prov)
    assert len(prov.systems) >= 3 and not any("Much longer new text" in s for s in prov.systems)
    assert all(v == {"version": "additions", "date": "2026-11-25T10:00:00Z"} for v in PA.read_stamps(md).values())


def test_an_edit_during_a_sheet_build_changes_neither_its_prompt_nor_its_stamp(tmp_path, store):
    """Review r1: the sheet stamp was read at the end of the build; now the build's one snapshot feeds both."""
    from livetips_m0.sheet import build as B
    from test_sheet_pipeline_0100 import ANSWER, _project, _req
    root, a, b = _project(tmp_path)
    req = _req(root, a, b)
    seen = []

    def responder(system, user):
        seen.append(system)
        store.write_text(json.dumps({"prompts": {"sheet": {"text": "Much longer new sheet text", "updated": "2026-11-26T09:00:00Z"}}}), "utf-8")
        return "```json\n" + json.dumps(ANSWER) + "\n```"
    assert B.build(req, emit=lambda **k: None, responder=responder).get("done")
    assert seen and all(s.endswith(block("sheet")) for s in seen)
    assert PA.read_stamps(req["base"] + ".md") == {"sheet": {"version": "additions", "date": "2026-11-25T10:00:00Z"}}


def test_a_followup_revise_stamps_the_additions_it_used(tmp_path, store, monkeypatch, capsys):
    from livetips_m0 import followup
    md = tmp_path / "call.md"
    md.write_text("[13:01:04] Emily (en): We sign next week.\n", encoding="utf-8")
    monkeypatch.setattr(followup, "ask_json", lambda system, *a: ({"subject": "S", "body": "B"}, None))
    assert followup.main(["--md", str(md), "--lang", "en"]) == 0
    store.write_text(json.dumps({"prompts": {"followup": {"text": "Shorter please", "updated": "2026-11-26T09:00:00Z"}}}), "utf-8")
    d = tmp_path / "d.json"
    d.write_text(json.dumps({"subject": "S", "body": "B"}))
    assert followup.main(["--md", str(md), "--lang", "en", "--draft", str(d), "--instruction", "Shorter"]) == 0
    assert PA.read_stamps(md) == {"followup": {"version": "additions", "date": "2026-11-26T09:00:00Z"}}


def test_the_notion_summary_gets_the_summary_additions_last(store, monkeypatch):
    from livetips_m0 import wrapup_notion as W
    prov = Prov()
    with pytest.raises(Exception):      # the fake answer is not the wrap-up JSON; only the prompt matters here
        W.claude_wrapup("[10:00:01] Me (en): Friday.", "", "m", "en", provider=prov)
    assert prov.systems[0].endswith(block("summary"))
    assert prov.systems[0].index("English") < prov.systems[0].index("THE PM'S ADDITIONS")
    monkeypatch.delenv(PA.ENV)
    prov2 = Prov()
    with pytest.raises(Exception):
        W.claude_wrapup("[10:00:01] Me (en): Friday.", "", "m", "en", provider=prov2)
    assert prov2.systems[0] == W.SYSTEM.replace("{LANG}", "English")


@pytest.mark.parametrize("notes", [None, {"tldr": ""}, {"tldr": "From the call notes."}])
def test_the_notion_wrapup_stamps_the_summary_only_when_its_prompt_wrote_it(tmp_path, store, monkeypatch, notes):
    from livetips_m0 import wrapup_notion as W
    md = tmp_path / "2026-11-25-1000-call.md"
    md.write_text("[10:00:01] Me (en): Friday.", "utf-8")
    used = {}
    monkeypatch.setattr(W, "meeting_ids", lambda a: {"meetings_db": "db"})
    monkeypatch.setattr(W, "schema", lambda db: {"date": "Date"})
    monkeypatch.setattr(W, "call_material", lambda a: ({}, "plain", ""))
    monkeypatch.setattr(W, "call_info", lambda a: {"start": "2026-11-25T10:00:00"})
    monkeypatch.setattr(W, "wait_meeting", lambda md, wait: notes)
    monkeypatch.setattr(W, "claude_wrapup", lambda *x, pa_store=None, **k: used.update(store=pa_store) or {"summary": "s"})
    monkeypatch.setattr(W, "meeting_blocks", lambda *x: [])
    monkeypatch.setattr(W, "wrapup_blocks", lambda *x: [])
    monkeypatch.setattr(W, "charge", lambda c: None)
    monkeypatch.setattr(W, "find_page", lambda *x: None)
    monkeypatch.setattr(W, "create_page", lambda *x: {"ok": True})
    a = types.SimpleNamespace(md=md, find_only=False, page=None, wait_notes=0, model="m", dry_run=False)
    W.run(a, {})
    stamps = PA.read_stamps(md)
    if notes and notes["tldr"]:
        assert "summary" not in stamps      # the call notes wrote it and stamp it themselves
    else:
        assert stamps["summary"] == {"version": "additions", "date": "2026-11-25T10:00:00Z"}
        assert used["store"]["summary"]["text"] == ADD + " (summary)"   # the prompt and the stamp share one snapshot


def test_followup_without_its_call_writes_no_stamp(tmp_path, monkeypatch, capsys):
    """A draft for a call file that is not there leaves no <stem>.prompts.json (or its lock) behind in the folder."""
    from livetips_m0 import followup
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(followup, "draft", lambda md, lang, model, **k: {"subject": "S"})
    assert followup.main(["--md", "x.md"]) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def test_meeting_sheet_on_packed_and_claude_routes(store):
    from livetips_m0.sheet import prompt as PR
    s = PR.system("en", ["en"])
    assert s.startswith(PR.contract("en", ["en"])) and s.endswith(block("sheet"))
    a = PR.agent_prompt({"meeting": {"title": "Sync"}}, "- overview", [], {}, {}, "en", ["en"])
    assert a.endswith("Your final message is the JSON object only." + block("sheet"))
    assert a.count("THE PM'S ADDITIONS") == 1


def test_brief_on_packed_routes(store, monkeypatch):
    from livetips_m0 import codexprep, localprep
    asked = {}

    class P(codexprep.Preparation):
        def __init__(self):
            self.request = {"title": "Sync", "languages": ["en"], "skill": "", "brief_lang": "en"}
            self.route, self.head_route, self.label = "codex", "codex", "Codex"

        def ask(self, name, system, user, max_tokens):
            asked[name] = system
            return "[]" if name in ("cards", "facts") else "# Brief\n- ok"

    monkeypatch.setattr(localprep, "build_pack_ex", lambda *a, **k: ("pack", [], {}, {}))
    monkeypatch.setattr(localprep, "skill_rules", lambda *a: "")
    monkeypatch.setattr(localprep, "as_list", lambda *a: [{"x": 1}])
    P().contents()
    assert asked["brief"].endswith(block("brief")) and "THE PM'S ADDITIONS" not in asked["speech"]


def test_tips_and_help_now_last_in_the_tip_request_never_in_classify(store):
    from livetips_m0.engine import SOS_EVENT
    from livetips_m0.prompt import HELP_NOW_MARK, PromptBuilder
    from livetips_m0.rules import Rules
    assert SOS_EVENT.startswith(HELP_NOW_MARK)
    pb = PromptBuilder(Rules(), {"title": "t", "langs": ["en"]})
    tip = pb.user("tip", "direct question", ["[10:00:01] Mike (en): When?"], {})
    assert tip.endswith(block("tips")) and tip.index("Tips language:") < tip.index("THE PM'S ADDITIONS")
    sos = pb.user("tip", "sales cards first\n" + SOS_EVENT, [], {})
    assert sos.endswith(block("tips") + block("help_now"))
    assert "THE PM'S ADDITIONS" not in pb.user("classify", "", [], {})
    assert all("THE PM'S ADDITIONS" not in b["text"] for b in pb.blocks)   # the cached rules stay the same


def test_stamps_merge_and_keep_other_ids(tmp_path, store):
    base = tmp_path / "live" / "2026-11-25-sync" / "prep-2026-11-25-1000-sync"
    base.parent.mkdir(parents=True)
    PA.write_stamps(str(base) + ".md", ("sheet",), store={})
    PA.write_stamps(str(base) + ".md", ("brief",))
    got = json.loads(PA.stamp_path(str(base) + ".md").read_text())
    assert got == {"schema_version": 1, "prompts": {"sheet": {"version": "default"},
                                                     "brief": {"version": "additions", "date": "2026-11-25T10:00:00Z"}}}
    assert PA.stamp_path(str(base) + ".md").parent.name == ".work"      # a call folder: service files in .work/
    assert PA.stamp_path(tmp_path / "x.named.md") == PA.stamp_path(tmp_path / "x.md")


def test_defaults_are_the_live_constants_and_never_any_additions(store, capsys):
    from livetips_m0 import callnotes, engine, localprep, prompt
    from livetips_m0.sheet import prompt as sheet_prompt
    d = PA.defaults()
    assert set(d) == set(PA.IDS) and all(v.strip() for v in d.values())
    assert localprep.BRIEF_SYS in d["brief"] and sheet_prompt.CONTRACT == d["sheet"]
    assert prompt.TIP_TASK in d["tips"] and d["help_now"] == engine.SOS_EVENT
    assert callnotes.PART_SYS in d["notes"] and callnotes.MEETING_SYS in d["recap"] and callnotes.MEETING_SYS in d["summary"]
    assert "model_prompt" not in d["followup"] and "follow-up" in d["followup"].lower()
    assert not any(ADD in v for v in d.values())
    assert PA.main(["--defaults"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["ok"] and out["defaults"]["help_now"] == engine.SOS_EVENT


def test_the_stamp_file_is_never_read_as_a_source():
    from livetips_m0.sheet import lookup
    assert "x.prompts.json".endswith(lookup.GEN_SUFFIX)
    assert "x.prompts.json.lock".endswith(lookup.GEN_SUFFIX)


def test_no_stray_stamp_files_are_tracked():
    """A test run must never leave a stamp next to the sources (x.prompts.json reached git once)."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "*.prompts.json", "*.prompts.json.lock"], cwd=ROOT,
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        pytest.skip("git not available")
    assert out.strip() == ""


def test_lt_adopts_the_stamp_with_the_other_prep_files():
    lt = (ROOT / "recorder/bin/lt").read_text("utf-8")
    exts = re.search(r'exts = \(([^)]*)\)', lt).group(1)
    assert '".prompts.json"' in exts
