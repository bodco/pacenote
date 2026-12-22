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
    assert dn.plan(md) == {"exists": True, "kind": dn.OWN, "url": URL}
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
