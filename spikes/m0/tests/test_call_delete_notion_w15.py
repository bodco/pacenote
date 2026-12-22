"""W15 (parity C11): the Notion step of Delete call in the core (call_delete_notion.py; the Mac's CallDeleteNotion and
CallDelete.notionKind rules, CoreChecks CallDeleteNotionPlaceChecks)."""
import json

from livetips_m0 import call_delete_notion as dn

PAGE = "0123456789abcdef0123456789abcdef"
URL = f"https://www.notion.so/Weekly-sync-{PAGE}"
B1, B2, SUB = "1" * 32, "2" * 32, "3" * 32


class Fake:
    """Notion as a dict of objects; every request is kept."""

    def __init__(self, objs=None, fail=None):
        self.objs, self.fail, self.sent = dict(objs or {}), dict(fail or {}), []

    def __call__(self, method, path, body):
        self.sent.append((method, path, body))
        if (method, path) in self.fail:
            return self.fail[(method, path)]
        oid = path.rsplit("/", 1)[-1]
        if method == "GET":
            return ("ok", self.objs[oid]) if oid in self.objs else ("http", 404, "Could not find")
        return ("ok", {"id": oid})


def call(tmp_path):
    md = tmp_path / "live" / "2026-12-04-weekly-sync" / "2026-12-04-1000-weekly-sync.app.md"
    md.parent.mkdir(parents=True)
    md.write_text("# Weekly sync\n", encoding="utf-8")
    return md


def test_the_kind_is_the_macs_own_section_or_unconfirmed():
    own = {"url": URL, "page_id": PAGE, "created": True}
    sec = {"url": URL, "page_id": PAGE, "created": False}
    assert dn.kind(own, None) == dn.OWN
    assert dn.kind(sec, {"page_id": PAGE, "ids": [B1]}) == dn.SECTION
    assert dn.kind(sec, {"page_id": "f" * 32}) == dn.UNCONFIRMED          # the blocks are another page's
    assert dn.kind(sec, None) == dn.UNCONFIRMED
    assert dn.kind({"url": URL, "created": True}, None) == dn.UNCONFIRMED   # a record from before: no page id
    assert dn.kind({"url": URL, "page_id": "e" * 32, "created": True}, None) == dn.UNCONFIRMED
    assert dn.notion_id("a/0123abcd-4567-89ab-cdef-0123456789AB?x=" + PAGE) == PAGE   # the last id wins


def test_remember_keeps_an_earlier_created_for_the_same_page(tmp_path):
    md = call(tmp_path)
    assert dn.remember(md, {"ok": False, "url": URL}) is None
    dn.remember(md, {"ok": True, "url": URL, "page_id": PAGE, "created": True})
    got = dn.remember(md, {"ok": True, "url": URL, "page_id": PAGE, "created": False})   # find_page found it again
    assert got["created"] is True
    assert dn.plan(md) == {"exists": True, "kind": dn.OWN, "url": URL, "extras": []}
    assert dn.record_path(md).name == "2026-12-04-1000-weekly-sync.app.notion-page.json"
    assert b"\r" not in dn.record_path(md).read_bytes()


def test_an_own_page_goes_to_the_trash_and_the_link_is_cleared(tmp_path):
    md = call(tmp_path)
    dn.remember(md, {"ok": True, "url": URL, "page_id": PAGE, "created": True})
    f = Fake({PAGE: {"id": PAGE}})
    assert dn.delete(md, f) == {"state": "deleted"}
    assert f.sent == [("GET", f"/pages/{PAGE}", None), ("PATCH", f"/pages/{PAGE}", {"in_trash": True})]
    assert dn.plan(md)["exists"] is False
    assert json.loads(dn.record_path(md).read_text("utf-8"))["page_id"] == PAGE   # the ids stay


def test_a_page_in_the_trash_is_already_gone_and_a_404_is_no_access():
    ids = {"page": PAGE, "kind": dn.OWN}
    assert dn.run(ids, Fake({PAGE: {"id": PAGE, "in_trash": True}})) == {"state": "already_gone"}
    f = Fake()
    assert dn.run(ids, f) == {"state": "failed", "error": dn.NO_ACCESS}
    assert [m for m, _, _ in f.sent] == ["GET"]                                   # nothing written
    assert dn.run(ids, Fake(fail={("GET", f"/pages/{PAGE}"): ("transport", "offline")})) == {"state": "failed", "error": "offline"}


def test_a_section_never_writes_the_pms_page_and_checks_each_block_is_still_on_it(tmp_path):
    md = call(tmp_path)
    dn.remember(md, {"ok": True, "url": URL, "page_id": PAGE, "created": False})
    dn.blocks_path(md).write_text(json.dumps({"page_id": PAGE, "ids": [B1, PAGE], "footer": [B2, B1],
                                              "transcript_pages": [SUB], "legacy": ["4" * 32]}), encoding="utf-8")
    ids = dn.journal(json.loads(dn.record_path(md).read_text("utf-8")), json.loads(dn.blocks_path(md).read_text("utf-8")))
    assert ids == {"page": PAGE, "kind": dn.SECTION, "blocks": [B1, B2], "subpages": [SUB]}
    on = {"parent": {"page_id": PAGE}}
    f = Fake({B1: {"id": B1, **on}, B2: {"id": B2, "parent": {"page_id": "9" * 32}}, SUB: {"id": SUB, **on}})
    assert dn.delete(md, f) == {"state": "failed", "error": dn.NOT_ON_PAGE}
    writes = [(m, p) for m, p, _ in f.sent if m != "GET"]
    assert writes == [("DELETE", f"/blocks/{B1}"), ("PATCH", f"/pages/{SUB}")]    # B2 moved away: left alone
    assert all(PAGE not in p for _, p, _ in f.sent)
    assert dn.plan(md)["exists"] is True                                          # a failure keeps the link for Retry


def test_unconfirmed_sends_nothing_and_delete_without_a_token_fails(tmp_path, capsys):
    f = Fake()
    assert dn.run({"page": PAGE, "kind": dn.UNCONFIRMED}, f)["state"] == "failed" and f.sent == []
    md = call(tmp_path)
    dn.remember(md, {"ok": True, "url": URL, "page_id": PAGE, "created": True})
    import os
    os.environ.pop("NOTION_TOKEN", None)
    assert dn.main(["delete", "--md", str(md)]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == dn.NOT_CONNECTED
    assert dn.main(["plan", "--md", str(md)]) == 0
    assert json.loads(capsys.readouterr().out)["kind"] == dn.OWN


D1, R1 = "4" * 32, "5" * 32


def links(md, d):
    from livetips_m0 import notion_links
    p = notion_links.path_for(dn.call_language._named_to_md(md))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d), encoding="utf-8")
    return p


def test_the_pages_made_from_the_call_are_listed_by_kind_then_name_and_tasks_are_not(tmp_path):
    md = call(tmp_path)
    links(md, {"risks": {"vendor may slip": {"id": R1, "url": "https://notion.so/r"}},
               "decisions": {"use plan b": {"id": D1}, "a bad one": {"id": "../users/" + D1}},
               "tasks": {"send the plan": {"id": "6" * 32}}})
    got = dn.plan(md)["extras"]
    assert [(x["type"], x["name"], x["ok"]) for x in got] == [
        ("decisions", "a bad one", False), ("decisions", "use plan b", True), ("risks", "vendor may slip", True)]
    assert got[0]["id"] == "" and got[2]["url"] == "https://notion.so/r"
    assert dn.plan(call(tmp_path / "x"))["extras"] == []          # no .notion.json: nothing


def test_ticked_extras_go_to_the_trash_and_leave_the_links_file(tmp_path):
    md = call(tmp_path)
    p = links(md, {"decisions": {"use plan b": {"id": D1}}, "risks": {"vendor may slip": {"id": R1}, "gone": {"id": "7" * 32}}})
    f = Fake({D1: {"id": D1}, R1: {"id": R1, "in_trash": False}, "7" * 32: {"id": "7" * 32, "in_trash": True}})
    out = dn.delete_extras(md, f)
    assert out["state"] == "deleted" and out["error"] is None
    assert [x["state"] for x in out["items"]] == ["deleted", "already_gone", "deleted"]
    assert ("PATCH", f"/pages/{D1}", {"in_trash": True}) in f.sent and ("PATCH", f"/pages/{'7' * 32}", {"in_trash": True}) not in f.sent
    assert json.loads(p.read_text(encoding="utf-8")) == {"decisions": {}, "risks": {}}


def test_a_lost_page_is_no_access_kept_in_the_file_and_the_rest_still_run(tmp_path):
    md = call(tmp_path)
    p = links(md, {"decisions": {"use plan b": {"id": D1}}, "risks": {"vendor may slip": {"id": R1}}})
    out = dn.delete_extras(md, Fake({R1: {"id": R1}}))
    assert out["state"] == "failed" and out["error"] == dn.NO_ACCESS
    assert [x["state"] for x in out["items"]] == ["failed", "deleted"]
    assert list(json.loads(p.read_text(encoding="utf-8"))["decisions"]) == ["use plan b"]


def test_the_extras_cli_needs_a_token(tmp_path, capsys, monkeypatch):
    md = call(tmp_path)
    links(md, {"decisions": {"use plan b": {"id": D1}}})
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    assert dn.main(["extras", "--md", str(md)]) == 1
    assert json.loads(capsys.readouterr().out) == {"state": "failed", "error": dn.NOT_CONNECTED, "ok": False}
