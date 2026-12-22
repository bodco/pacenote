"""W15 (parity D13, PB-109): call series put together by hand, the Mac's CallSeriesBook in the core."""
import json

from livetips_m0 import call_series as S
from livetips_m0 import commitments, prepcall


def call(root, stamp, slug, title):
    folder = root / "live" / (stamp[:10] + "-" + slug)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / ("%s-%s.app.md" % (stamp, slug))
    p.write_text("# Live transcript: %s\n\n**[10:00:01] Mike:** hello\n" % title, encoding="utf-8", newline="")
    return p.name


def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "support"))
    root = tmp_path / "Pacenote"
    a = call(root, "2026-12-01-1000", "weekly-sync", "Weekly sync")
    b = call(root, "2026-12-08-1000", "weekly-sync", "Weekly sync")
    c = call(root, "2026-12-10-1500", "budget-review-with-emily", "Budget review with Emily")
    d = call(root, "2026-12-15-1000", "weekly-sync-2", "Weekly sync 2")
    return root, a, b, c, d


def test_without_a_book_a_series_is_the_same_title(tmp_path, monkeypatch):
    root, a, b, c, d = setup(tmp_path, monkeypatch)
    v = S.view(root, b)
    assert v["ok"] and not v["manual"] and [m["id"] for m in v["members"]] == [b, a]
    assert d in [s["id"] for s in v["suggested"]] and c not in [s["id"] for s in v["suggested"]]
    assert [e["id"] for e in v["earlier"]] == [d, c]
    assert S.prep_request(root, "Weekly sync") == {}
    assert [e["id"] for e in S.view(root, b, "2026-12-10")["earlier"]] == [c]


def test_a_picked_call_joins_and_a_taken_out_one_leaves(tmp_path, monkeypatch):
    root, a, b, c, d = setup(tmp_path, monkeypatch)
    v = S.act(root, "add", {"file": b, "call": c})
    assert v["manual"] and {m["id"] for m in v["members"]} == {a, b, c}
    v = S.act(root, "rename", {"file": b, "name": "  Weekly   with Emily "})
    assert v["name"] == "Weekly with Emily"
    v = S.act(root, "take_out", {"file": b, "call": a})
    assert {m["id"] for m in v["members"]} == {b, c} and a in [e["id"] for e in v["earlier"]]
    assert [m["id"] for m in S.view(root, a)["members"]] == [a], "a call taken out joins no series by its title"
    assert S.view(root, c)["name"] == "Weekly with Emily"
    book = json.loads((tmp_path / "support" / "call-series.json").read_text(encoding="utf-8"))
    assert book["series"][0]["project"] == "Pacenote" and book["series"][0]["titles"] == ["weeklysync"]
    assert book["alone"] == ["Pacenote|2026-12-01-1000-weekly-sync"]
    assert not S.act(root, "add", {"file": b, "call": "2026-01-01-1000-other.app.md"})["ok"]
    assert not S.act(root, "delete", {"file": b})["ok"]


def test_the_brief_reads_the_series_calls_and_its_open_items(tmp_path, monkeypatch):
    root, a, b, c, d = setup(tmp_path, monkeypatch)
    S.act(root, "add", {"file": b, "call": c})
    commitments.append(str(root / "live"), [{"op": "add", "id": "c-1", "text": "send the budget", "owner": "Emily",
                                             "project": "Pacenote", "series": "Pacenote|budgetreviewwithemily", "call": c,
                                             "t": "15:01:00", "created": "2026-12-10T15:01:00Z", "due": "", "by": "app"}])
    r = S.prep_request(root, "Weekly sync")
    assert r["series_name"] == "Weekly sync" and [p.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for p in r["series_calls"]] == [c, b, a]
    assert r["series_open"] == ["- Emily: send the budget [2026-12-10-1500-budget-review-with-emily]"]
    # another title skips the calls picked into a manual series (CallSeriesBook.excluded)
    assert S.prep_request(root, "Budget review with Emily") == {"series_exclude": ["2026-12-10-1500-budget-review-with-emily"]}
    import datetime as dt
    req = prepcall.request(root, "Weekly sync", dt.datetime(2026, 12, 22, 10, 0), ["en"], "", "", "")
    assert req["series_name"] == "Weekly sync" and len(req["series_calls"]) == 3


def test_an_unreadable_book_is_put_aside(tmp_path, monkeypatch):
    root, a, b, c, d = setup(tmp_path, monkeypatch)
    (tmp_path / "support").mkdir()
    (tmp_path / "support" / "call-series.json").write_text("{broken", encoding="utf-8")
    assert not S.view(root, b)["manual"]
    assert [p.name for p in (tmp_path / "support").iterdir() if p.name.startswith("call-series.unreadable-")]
