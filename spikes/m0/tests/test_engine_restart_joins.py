"""QA live (0.36.1): the tips engine died in a call and nothing started it again. The shell starts it once more now
(win/app/src-tauri/src/keeper.rs, --context-so-far): what the call already said and
what the window already shows is known to the new engine, never tipped or shown again."""
import json
import os
import stat

import pytest

from conftest import FIX
from test_tip_frequency_restart_pb121 import CFG, _Stop


def _join(tmp_path, monkeypatch, from_start=False):
    from livetips_m0 import live
    from livetips_m0.providers import FakeProvider
    md = tmp_path / "demo-call.md"
    md.write_text((FIX / "demo-call.md").read_text(encoding="utf-8"), encoding="utf-8")
    tips = tmp_path / "demo-call.app.tips.jsonl"
    shown = [{"kind": "risk", "t": "10:00:05", "gist": "Risk: The vendor can miss May"},
             {"kind": "tip", "t": "10:00:07", "trigger": "topic_primer", "topic": "Pricing", "say": "Forty seats."}]
    tips.write_text("".join(json.dumps(r) + "\n" for r in shown), encoding="utf-8")
    got = {}
    monkeypatch.setattr(live.LiveRun, "step", lambda self: (got.update(run=self), (_ for _ in ()).throw(_Stop()))[1])
    cfg = dict(CFG, tips_out=str(tips), budget={"ledger": str(tmp_path / "s.json"), "call_soft_usd": 1,
                                               "call_hard_usd": 2, "monthly_hard_usd": 100})
    with pytest.raises(_Stop):
        live.run(cfg, md, tmp_path / "out", None, provider=FakeProvider(lambda m, u: "{}", 0.0, 0.0), from_start=from_start,
                 context_so_far=not from_start)
    return got["run"], tips, shown


def test_a_restarted_engine_knows_the_call_so_far_and_shows_nothing_twice(tmp_path, monkeypatch):
    run, tips, shown = _join(tmp_path, monkeypatch)
    eng = run.eng
    assert "the vendor can miss may" in eng.risks_shown and "Pricing" in eng.cd_primer_topics
    assert len(eng.history) == run.rows_seen == run.n > 0
    assert eng.context_until == run.n - 1                       # context only: the next line is the first to be tipped
    assert run.t_md.pos == run.md.stat().st_size
    assert [json.loads(x) for x in tips.read_text(encoding="utf-8").splitlines()][:2] == shown


def test_the_first_engine_of_a_call_starts_with_nothing(tmp_path, monkeypatch):
    run, _, _ = _join(tmp_path, monkeypatch, from_start=True)
    assert run.n == run.rows_seen == 0 and not run.eng.history and not run.eng.risks_shown


def test_an_unwritable_tips_file_ends_the_engine_and_leaves_the_call_alone(tmp_path):
    """What QA saw: the engine ends at its first write. It must end (the shell sees that and restarts it), not hang."""
    md = tmp_path / "demo-call.md"
    md.write_text((FIX / "demo-call.md").read_text(encoding="utf-8"), encoding="utf-8")
    before = md.read_bytes()
    tips = tmp_path / "demo-call.app.tips.jsonl"
    tips.write_text('{"kind": "tip", "t": "10:00:07", "say": "Forty seats."}\n', encoding="utf-8")
    os.chmod(tips, stat.S_IREAD)
    if os.access(tips, os.W_OK):
        pytest.skip("this account writes read-only files")
    from livetips_m0 import live
    from livetips_m0.providers import FakeProvider
    try:
        with pytest.raises(PermissionError):
            live.run(dict(CFG, call_kind="auto", tips_out=str(tips), budget={"ledger": str(tmp_path / "s.json")}), md, tmp_path / "out", None,
                     provider=FakeProvider(lambda m, u: "{}", 0.0, 0.0), from_start=True, idle_min=0.05)
    finally:
        os.chmod(tips, stat.S_IREAD | stat.S_IWRITE)
    assert md.read_bytes() == before and tips.read_text(encoding="utf-8").count("\n") == 1
