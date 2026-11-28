"""PB-53 S2B: the walk roots and the linked section limit tuned on the measured 12.4 gate.

Measured on G0 (docs/en/bench/g0-baseline.md, PB-53-S2B): with 6 roots in seed order the person on the invite of the
Acme weekly status call is the 8th seed and never walked, and the "linked" section's 10 places are full before its
hop facts. The walk now starts from every seed (roots = seeds), the people on the invite first, and the linked
section holds 12 items. Invented data only, US names."""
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
    for key in ("linked", "roots", "seeds", "frontier", "nodes", "items", "chars"):
        assert rules[key] == REL.PREP_DEFAULTS[key], key
    assert rules["roots"] == rules["seeds"] == 12
    assert rules["linked"] == 12


def test_twelve_linked_items_fit_and_the_thirteenth_is_cut():
    P = dict(REL.load_prep(), per_source=40)
    items = [{"kind": "claim", "via": "hop2", "section": "linked", "source_id": n, "uri": "docs/acme/n{}.md".format(n),
              "src_title": "n{}".format(n), "said_at": "2026-11-01T00:00:00Z", "modality": "statement",
              "reason": "Linked to Mike (Mike is on the invite) through: Mike -> owns -> Acme item 13",
              "item_id": "{:016x}".format(n), "quotes": [{"quote": "Fact {}.".format(n), "locator": {}}]}
             for n in range(14)]
    out = REL.cut(items, P)
    assert [i["item_id"] for i in out] == ["{:016x}".format(n) for n in range(12)]
