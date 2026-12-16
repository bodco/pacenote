"""PB-272: batched embedding shows what one-by-one embedding showed on the reference calls (same vectors: the fake
embedder; the real int8 model is the Mac step: tools/bench_embed_batches_pb272.py --model-dir ...)."""
from pathlib import Path

import pytest

import replay_local as R
from test_replay_local import _call, _cfg, fake_embed

FIX = Path(__file__).resolve().parents[2] / "Fixtures"


def _shows(lines, facts, cards, cfg, out, batch_s):
    client = R.ReplayClient(fake_embed)
    paths = R.run(lines, facts, cards, cfg, client, out, "call", batch_s=batch_s)
    shown = R.shows(paths["tips"], R._title_ids(facts))
    return sorted((x["kind"], x["key"]) for x in shown), client


@pytest.mark.parametrize("batch_s", [6.0, 10.0])
def test_batches_show_what_single_lines_showed_on_the_sync_call(tmp_path, batch_s):
    md = _call(tmp_path)
    lines = R.load_lines(md, tmp_path / "call.md.timing.jsonl")
    facts, cards = tmp_path / "call.facts.json", tmp_path / "call.cards.json"
    one, c1 = _shows(lines, facts, cards, _cfg(), tmp_path / "one", 0.0)
    bat, c2 = _shows(lines, facts, cards, _cfg(), tmp_path / "bat", batch_s)
    assert one and bat == one
    assert c2.calls < c1.calls                    # fewer requests


@pytest.mark.parametrize("name", ["demo-call", "golden-call"])
def test_batches_show_what_single_lines_showed_on_the_reference_calls(tmp_path, name):
    md = FIX / f"{name}.md"
    timing = FIX / f"{name}.md.timing.jsonl"
    lines = R.load_lines(md, timing if timing.exists() else None)
    facts = FIX / f"{name}.facts.json"
    cfg = _cfg(semantic_fact_min=0.4, semantic_margin=0.05, semantic_line_strong=0.18)
    one, c1 = _shows(lines, facts, None, cfg, tmp_path / "one", 0.0)
    bat, c2 = _shows(lines, facts, None, cfg, tmp_path / "bat", 6.0)
    assert bat == one
    assert c2.calls <= c1.calls


def test_nothing_to_match_embeds_no_line(tmp_path):
    md = _call(tmp_path)
    lines = R.load_lines(md, tmp_path / "call.md.timing.jsonl")
    client = R.ReplayClient(fake_embed)
    R.run(lines, None, None, _cfg(), client, tmp_path / "out", "call", batch_s=6.0)
    assert client.calls == 0                      # no fact, no card: not a line, not the anchors
