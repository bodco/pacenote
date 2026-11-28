"""PB-53 S2B: the walk roots and the linked section limit tuned on the measured 12.4 gate.

Measured on G0 (docs/en/bench/g0-baseline.md, PB-53-S2B): with 6 roots in seed order the person on the invite of the
Acme weekly status call is the 8th seed and never walked, and the "linked" section's 10 places are full before its
hop facts. The walk now starts from every seed (roots = seeds), the people on the invite first. Fix round 1: a row
that renders the same text as a kept row of its source is dropped, a source holds 3 items (was 2) and the linked
section 14 (was 10); with that the v1 coverage line and the ledger case (gold_prep version 2) pass too. Invented
data only, US names."""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from test_evidence_related_pb53_s1 import _select, env, world  # noqa: E402,F401

from livetips_m0.evidence import related as REL  # noqa: E402

RULES = Path(REL.__file__).resolve().parents[4] / "rules" / "evidence.yaml"


def _seeds():
    tasks = [{"id": "c-task-{}".format(n), "name": "task {}".format(n), "why": "open", "kind": "task"} for n in range(6)]
    return tasks + [{"id": "e-decision", "name": "go-live stays", "why": "Decision", "kind": "decision"},
                    {"id": "e-mike", "name": "Mike", "why": "Mike is on the invite", "kind": "person"},
                    {"id": "e-module", "name": "reporting module", "why": "named in the call", "kind": "alias"}]


def test_the_walk_starts_from_every_seed_with_the_invite_people_first(env, monkeypatch):
    root, path = world(env)
    sd = _seeds()
    seen = {}

    def walk(st, roots, **kw):
        seen.update(roots=list(roots), roots_cap=kw["roots_cap"])
        return [], [], {"cards": 0, "truncated": False, "nodes_cut": False}
    monkeypatch.setattr(REL, "seeds", lambda *a, **k: [dict(s) for s in sd])
    monkeypatch.setattr(REL, "walk", walk)
    b = _select(root, path)
    assert seen["roots"] == ["e-mike"] + [s["id"] for s in sd if s["kind"] != "person"]
    assert seen["roots_cap"] >= len(seen["roots"])               # the 8th seed (Mike before S2B) is walked
    assert [s["id"] for s in b["_seeds"]] == [s["id"] for s in sd]   # the seeds themselves keep the 5.2 order


def test_the_walk_order_changes_nothing_without_a_person_seed(env, monkeypatch):
    root, path = world(env)
    sd = [s for s in _seeds() if s["kind"] != "person"]
    seen = {}

    def walk(st, roots, **kw):
        seen["roots"] = list(roots)
        return [], [], {"cards": 0, "truncated": False, "nodes_cut": False}
    monkeypatch.setattr(REL, "seeds", lambda *a, **k: [dict(s) for s in sd])
    monkeypatch.setattr(REL, "walk", walk)
    _select(root, path)
    assert seen["roots"] == [s["id"] for s in sd]


def test_rules_and_defaults_agree_on_the_tuned_limits():
    rules = yaml.safe_load(RULES.read_text(encoding="utf-8"))["prep"]
    for key in ("linked", "roots", "seeds", "frontier", "nodes", "items", "chars", "per_source"):
        assert rules[key] == REL.PREP_DEFAULTS[key], key
    assert rules["roots"] == rules["seeds"] == 12
    assert rules["linked"] == 14                      # 10 until S2B
    assert rules["per_source"] == 3                   # 2 until S2B


def _fact(n, source=None, quote=None, reason="Linked to Mike (Mike is on the invite) through: Mike -> owns -> Acme item 13"):
    sid = n if source is None else source
    return {"kind": "claim", "via": "hop2", "section": "linked", "source_id": sid, "uri": "docs/acme/n{}.md".format(sid),
            "src_title": "n{}".format(sid), "said_at": "2026-11-01T00:00:00Z", "modality": "statement",
            "reason": reason, "item_id": "{:016x}".format(n),
            "quotes": [{"quote": quote or "Fact {}.".format(n), "locator": {}}]}


def test_fourteen_linked_items_fit_and_the_fifteenth_is_cut():
    P = dict(REL.load_prep(), per_source=40)
    out = REL.cut([_fact(n) for n in range(16)], P)
    assert [i["item_id"] for i in out] == ["{:016x}".format(n) for n in range(14)]


def test_three_items_of_one_source_fit_and_the_fourth_is_cut():
    """The per-source limit is 3 since S2B: on G0 the third item of a call transcript (Acme's change freeze, item 13
    waiting for client confirmation) was the v1 prep fact the limit of 2 cut. Old code: the third item was cut."""
    out = REL.cut([_fact(n, source=7) for n in range(5)] + [_fact(9)], REL.load_prep())
    assert [i["item_id"] for i in out] == ["{:016x}".format(n) for n in (0, 1, 2, 9)]


def test_a_copy_that_renders_the_same_text_takes_no_place():
    """Two claims of one task (its due date and its owner) quoted from one line of one source with the same reason
    render the same row; the PM sees it once and the copy takes no per-source or section place (G0: "I will send the
    pilot timeline by Thursday." twice).
    Old code: the copy was a second row and used one of its source's places."""
    same = [_fact(0, source=7, quote="I will send the pilot timeline by Thursday."),
            _fact(1, source=7, quote="I will send the pilot timeline by Thursday.")]
    rest = [_fact(n, source=7) for n in (2, 3)]
    out = REL.cut(same + rest, REL.load_prep())
    assert [i["item_id"] for i in out] == ["{:016x}".format(n) for n in (0, 2, 3)]
    texts = [i["text_rendered"] for i in out]
    assert len(set(t.split("] ", 1)[1] for t in texts)) == len(texts)


def _with_twin(monkeypatch):
    """The text search returns, next to its first fact with a quote, a copy of it under another key (another predicate
    of the same task on the same line), as on G0."""
    from livetips_m0.evidence import search as SE
    orig = SE.search
    keys = []

    def search(*a, **k):
        res = orig(*a, **k)
        fact = next(i for i in res["items"] if i.get("kind") == "claim" and i.get("quotes"))
        twin = dict(fact, nkey=str(fact.get("nkey")) + "|owner")
        res["items"] = list(res["items"]) + [twin]
        keys[:] = ["claim:" + str(fact.get("nkey")), "claim:" + twin["nkey"]]
        return res
    monkeypatch.setattr(SE, "search", search)
    return keys


def _texts(b):
    return [(i["source_id"], i["text_rendered"].split("] ", 1)[1]) for i in b["items"] if i.get("source_id") is not None]


def test_select_shows_a_same_text_copy_once(env, monkeypatch):
    root, path = world(env)
    keys = _with_twin(monkeypatch)
    b = _select(root, path)
    assert sum(1 for i in b["items"] if i["item_key"] in keys) == 1      # the fact is shown, its copy is not
    assert len(_texts(b)) == len(set(_texts(b)))


def test_an_unticked_item_does_not_come_back_through_its_copy(env, monkeypatch):
    """PM edits win: once the PM unticks the shown row, its same-text copy (another item_id) stays out too, and the
    other items keep their ranks (the unticked item is not part of the text score scale). Without the S2B guard the
    copy took the unticked row's place."""
    root, path = world(env)
    keys = _with_twin(monkeypatch)
    b = _select(root, path)
    first = next(i for i in b["items"] if i["item_key"] in keys)
    text = (first["source_id"], first["text_rendered"].split("] ", 1)[1])
    b2 = _select(root, path, exclude_items=[first["item_id"]])
    assert not [i for i in b2["items"] if i["item_key"] in keys]        # neither the unticked row nor its copy
    assert text not in _texts(b2)
    rest = lambda blk: {i["item_key"]: i["rank"] for i in blk["items"] if i["item_key"] not in keys}
    assert all(rest(b2)[k] == r for k, r in rest(b).items() if k in rest(b2))   # the others keep their ranks


def test_the_same_quote_with_another_reason_or_source_stays():
    """Only a copy of the same rendered text in the same source goes: the same words from another source, or reached
    through another path (another reason line), are kept."""
    q = "I will send the pilot timeline by Thursday."
    items = [_fact(0, source=7, quote=q), _fact(1, source=8, quote=q),
             _fact(2, source=7, quote=q, reason="Matches the call: pilot, timeline")]
    out = REL.cut(items, REL.load_prep())
    assert [i["item_id"] for i in out] == ["{:016x}".format(n) for n in range(3)]
