"""PB-130 (Continue call): the second end updates the call's Notion page in place (--page --fill --resumed): one Pacenote
section, one transcript sub-page of this call with the whole transcript, the old one in the trash, the footer last.
A normal call (no --resumed) makes the same Notion calls as before (T22)."""
import json
import os
import re
from pathlib import Path

import pytest

from livetips_m0 import wrapup_notion as W
from test_wrapup_main import PROPS, call, out  # noqa: F401  (the fixture and the helper of the end-to-end tests)

GOLDEN = Path(__file__).parent / "golden" / "pb130_wrapup_calls.json"
PART1 = "\n".join("[10:00:0{}] Me (en): part one line {}".format(i, i) for i in range(6)) + "\n"
PART2 = "--- call continued 10:30:00 ---\n[10:30:01] Me (en): we are back\n[10:30:05] Other (en): part two line\n"


def _shape(calls) -> list:
    """The Notion calls without ids and clock times: method, path kind, body keys, child block types."""
    out_ = []
    for m, p, b in calls:
        p = re.sub(r"[0-9a-f]{32}|p\d+|b\d+_\d+|near", "<id>", p)
        kinds = [c.get("type") for c in (b or {}).get("children", [])] if isinstance(b, dict) else []
        out_.append([m, p, sorted((b or {}).keys()) if isinstance(b, dict) else [], kinds])
    return out_


def _normal_runs(call):
    shapes = {}
    assert W.main(call.base + ["--when", "2026-10-01T09:30:00+00:00"]) == 0
    shapes["create"] = _shape(call.calls)
    del call.calls[:]
    call.state["pages"] = [{"id": "near", "url": "u-near", "properties": {"Date": {"date": {"start": "2026-10-01T10:05:00"}}}}]
    assert W.main(call.base) == 0
    shapes["existing"] = _shape(call.calls)
    return shapes


def test_normal_call_makes_the_same_notion_calls_as_before(call, capsys):
    """T22 (AC15): golden recorded on the code before PB-130."""
    got = _normal_runs(call)
    if os.environ.get("PB130_WRITE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(got, indent=1), "utf-8")
    assert got == json.loads(GOLDEN.read_text("utf-8"))


# ---------------------------------------------------------------- a Notion with state
def _text(b: dict) -> str:
    body = b.get(b.get("type"), {}) or {}
    if b.get("type") == "child_page":
        return body.get("title", "")
    return "".join((t.get("text") or {}).get("content", "") for t in body.get("rich_text", []))


class FakeNotion:
    """Pages with top-level blocks; a trashed page leaves its parent's children (as Notion lists them)."""

    def __init__(self):
        self.pages, self.calls, self.n, self.fail_trash, self.db = {}, [], 0, 0, []
        self.fail_sub_add = 0           # review B3: the next N adds of blocks to a transcript sub-page fail

    def nid(self) -> str:
        self.n += 1
        return "%032x" % (0xC0FFEE000 + self.n)

    def block(self, b: dict) -> dict:
        b = json.loads(json.dumps(b))
        b["id"] = self.nid()
        return b

    def page(self, pid: str) -> dict:
        return self.pages[pid]

    def writes(self) -> list:
        return [c for c in self.calls if c[0] in ("PATCH", "POST", "DELETE") and not c[1].endswith("/query")]

    def kids(self, pid: str) -> list:
        return self.pages[pid]["children"]

    def sub_pages(self, pid: str) -> list:
        return [b for b in self.kids(pid) if b["type"] == "child_page"]

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/data_sources/ds1":
            return {"properties": PROPS}
        if path.endswith("/query"):
            return {"results": [self.public(p) for p in self.db]}
        if method == "POST" and path == "/pages":
            pid = self.nid()
            title = "".join(t["text"]["content"] for t in (body["properties"].get("title") or {}).get("title", []))
            pg = {"id": pid, "url": "https://notion.so/x-" + pid, "properties": body["properties"], "children": [],
                  "in_trash": False, "parent": body["parent"], "title": title}
            pg["children"] = [self.block(b) for b in body.get("children", [])]
            self.pages[pid] = pg
            if body["parent"]["type"] == "page_id":
                self.kids(body["parent"]["page_id"]).append({"id": pid, "type": "child_page", "child_page": {"title": title}})
            return {"id": pid, "url": pg["url"]}
        m = re.match(r"^/blocks/([0-9a-f]+)/children", path)
        if m and method == "GET":
            return {"results": list(self.kids(m.group(1))), "has_more": False}
        if m and method == "PATCH":
            if self.fail_sub_add and self.pages.get(m.group(1), {}).get("parent", {}).get("type") == "page_id":
                self.fail_sub_add -= 1
                raise RuntimeError("PATCH /blocks/x/children -> 502: connection dropped")
            kids = self.kids(m.group(1))
            new = [self.block(b) for b in body["children"]]
            at = len(kids) if not body.get("after") else next(k for k, b in enumerate(kids) if b["id"] == body["after"]) + 1
            kids[at:at] = new
            return {"results": [{"id": b["id"]} for b in new]}
        m = re.match(r"^/pages/([0-9a-f]+)$", path)
        if m and method == "GET":
            p = self.pages.get(m.group(1))
            if p is None:
                raise RuntimeError("GET https://api.notion.com/v1/pages/x -> 404: {\"code\": \"object_not_found\"}")
            return self.public(p)
        if m and method == "PATCH":
            p = self.pages[m.group(1)]
            if "in_trash" in body:
                if self.fail_trash:
                    self.fail_trash -= 1
                    raise RuntimeError("PATCH /pages/x -> 500: busy")
                p["in_trash"] = True
                par = p["parent"].get("page_id")
                if par:
                    self.pages[par]["children"] = [b for b in self.kids(par) if b["id"] != p["id"]]
            p["properties"].update(body.get("properties") or {})
            return {}
        m = re.match(r"^/blocks/([0-9a-f]+)$", path)
        if m and method in ("PATCH", "DELETE"):
            for pg in self.pages.values():
                for k, b in enumerate(pg["children"]):
                    if b["id"] == m.group(1):
                        if method == "DELETE":
                            del pg["children"][k]
                        else:
                            b.update({kk: vv for kk, vv in body.items()})
                        return {}
            return {}
        return {}

    def public(self, p):
        return {"id": p["id"], "url": p["url"], "properties": p["properties"], "in_trash": p["in_trash"]}


@pytest.fixture
def fake(call, monkeypatch):
    f = FakeNotion()
    monkeypatch.setattr(W, "notion", f)
    clean = call.tmp / "clean.md"
    clean.write_text(PART1, encoding="utf-8")
    return f


def _meeting_pages(f):
    return [p for p in f.pages.values() if p["parent"]["type"] == "data_source_id"]


def _resume(call):
    """Part 2 ended: the transcript and its clean copy hold both parts."""
    (call.tmp / "clean.md").write_text(PART1 + PART2, encoding="utf-8")
    call.md.write_text(call.md.read_text(encoding="utf-8") + PART2, encoding="utf-8")


def _record(call) -> dict:
    return json.loads(W._owned_path(call.md).read_text("utf-8"))


def _part1(call, fake, capsys):
    assert W.main(call.base + ["--when", "2026-10-01T09:30:00+00:00"]) == 0
    res = out(capsys)
    pid = res["page_id"]
    return pid, res["url"]


def test_resumed_run_replaces_section_and_subpage(call, fake, capsys):
    """T14 (AC10): one section, one sub-page of this call with the whole transcript, the old one in the trash, the
    footer last; a part 1 notes fill and a Regenerate keep the record's transcript_pages and footer."""
    pid, url = _part1(call, fake, capsys)
    first_sub = fake.sub_pages(pid)[0]["id"]
    assert _record(call)["transcript_pages"] == [first_sub] and len(_record(call)["footer"]) == 2
    assert W.main(call.base + ["--page", url, "--fill"]) == 0 and out(capsys)["ok"]        # part 1 notes fill
    assert W.main(call.base + ["--page", url]) == 0 and out(capsys)["ok"]                  # Regenerate by the PM
    rec = _record(call)
    assert rec["transcript_pages"] == [first_sub] and len(rec["footer"]) == 2, rec
    _resume(call)
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 0
    res = out(capsys)
    assert res["ok"] and res["notes"] == "ready" and not res["created"]
    kids = fake.kids(pid)
    subs = fake.sub_pages(pid)
    assert len(subs) == 1 and subs[0]["id"] != first_sub
    assert fake.page(first_sub)["in_trash"] is True
    body = "\n".join(_text(b) for b in fake.kids(subs[0]["id"]))
    assert "part one line 0" in body and "call continued 10:30:00" in body and "part two line" in body
    assert _record(call)["transcript_pages"] == [subs[0]["id"]]
    h2 = [_text(b) for b in kids if b["type"] == "heading_2"]
    assert h2.count("Summary") == 1 and not [t for t in h2 if t.startswith("Pacenote:")], h2
    assert kids[-2]["type"] == "divider" and _text(kids[-1]).startswith("Notes by Pacenote")
    assert [k["id"] for k in kids].index(subs[0]["id"]) > [_text(k) for k in kids].index("Summary")
    assert len(_meeting_pages(fake)) == 1                                    # no second meeting page


def test_resumed_run_converges_after_a_failed_trash(call, fake, capsys):
    """T14 (b): the trash fails once: two sub-pages listed; the next run leaves one of this call."""
    pid, url = _part1(call, fake, capsys)
    _resume(call)
    fake.fail_trash = 1
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 1
    assert len(fake.sub_pages(pid)) == 2 and len(_record(call)["transcript_pages"]) == 2
    out(capsys)
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 0
    assert len(fake.sub_pages(pid)) == 1 and _record(call)["transcript_pages"] == [fake.sub_pages(pid)[0]["id"]]


def test_resumed_run_converges_after_a_failed_subpage_add(call, fake, capsys, monkeypatch):
    """Review B3: a long transcript takes more than one request; the second one fails after the new sub-page exists.
    The partial sub-page is recorded at once, so the next run trashes it with the old one: one live sub-page."""
    pid, url = _part1(call, fake, capsys)
    _resume(call)
    many = [W.para("line %d" % k) for k in range(130)]                  # 90 with the page, the rest by a second request
    monkeypatch.setattr(W, "transcript_blocks", lambda text: list(many))
    fake.fail_sub_add = 1
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 1
    out(capsys)
    assert len(fake.sub_pages(pid)) == 2 and len(_record(call)["transcript_pages"]) == 2     # the partial one is listed
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 0
    subs = fake.sub_pages(pid)
    assert len(subs) == 1 and _record(call)["transcript_pages"] == [subs[0]["id"]]
    assert len(fake.kids(subs[0]["id"])) == 130


def _page_with_earlier_call(fake):
    """A meeting page that already holds an earlier call's section and its sub-page with the same title."""
    pid = fake.nid()
    pg = {"id": pid, "url": "https://notion.so/x-" + pid, "properties": {"Date": {"date": {"start": "2026-10-01T10:05:00"}}},
          "children": [], "in_trash": False, "parent": {"type": "data_source_id"}, "title": "Weekly sync"}
    fake.pages[pid] = pg
    fake.db.append(pg)
    for b in [W.h(2, "Pacenote: summary (09:10)"), W.para("earlier call"), W.h(3, "Transcript (Pacenote)")]:
        pg["children"].append(fake.block(b))
    fake("POST", "/pages", {"parent": {"type": "page_id", "page_id": pid},
                                       "properties": {"title": {"title": W.rt("Transcript (Pacenote) · Weekly sync")}}})
    other = pg["children"][-1]["id"]
    for b in W.footer_blocks("en"):
        pg["children"].append(fake.block(b))
    return pid, other


def test_resumed_run_never_touches_another_calls_subpage(call, fake, capsys):
    """T14 (c): the page has an earlier call's section and a sub-page of the same title: both stay."""
    pid, other = _page_with_earlier_call(fake)
    assert W.main(call.base + ["--title", "Weekly sync"]) == 0
    res = out(capsys)
    assert res["page_id"] == pid and not res.get("created")
    ours = _record(call)["transcript_pages"][0]
    _resume(call)
    assert W.main(call.base + ["--page", res["url"] or pid, "--fill", "--resumed", "--title", "Weekly sync"]) == 0
    assert out(capsys)["ok"]
    subs = [b["id"] for b in fake.sub_pages(pid)]
    assert other in subs and ours not in subs and len(subs) == 2
    assert fake.page(other)["in_trash"] is False
    assert any(_text(b) == "earlier call" for b in fake.kids(pid))
    assert _text(fake.kids(pid)[-1]).startswith("Notes by Pacenote")


def test_set_owned_keeps_keys_it_does_not_own(call, fake):
    """T14b: same page keeps transcript_pages and footer, drops legacy when not passed; another page or a broken
    record carries nothing over."""
    p = W._owned_path(call.md)
    p.write_text(json.dumps({"page_id": "A", "ids": ["x"], "legacy": ["l"], "transcript_pages": ["t"], "footer": ["d", "f"]}), encoding="utf-8")
    W.set_owned(call.md, "A", ["y"])
    assert json.loads(p.read_text(encoding="utf-8")) == {"page_id": "A", "ids": ["y"], "transcript_pages": ["t"], "footer": ["d", "f"]}
    W.set_owned(call.md, "B", ["z"])
    assert json.loads(p.read_text(encoding="utf-8")) == {"page_id": "B", "ids": ["z"]}
    p.write_text("{broken", encoding="utf-8")
    W.set_owned(call.md, "B", ["z"])
    assert json.loads(p.read_text(encoding="utf-8")) == {"page_id": "B", "ids": ["z"]}


def test_resumed_run_finds_the_subpage_of_an_older_version(call, fake, capsys):
    """T15: no transcript_pages in the record: the first sub-page after this call's section is replaced and recorded."""
    pid, url = _part1(call, fake, capsys)
    old = fake.sub_pages(pid)[0]["id"]
    rec = _record(call)
    rec.pop("transcript_pages")
    rec.pop("footer")
    W._owned_path(call.md).write_text(json.dumps(rec), encoding="utf-8")
    _resume(call)
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 0
    subs = fake.sub_pages(pid)
    assert len(subs) == 1 and subs[0]["id"] != old and fake.page(old)["in_trash"]
    assert _record(call)["transcript_pages"] == [subs[0]["id"]]
    assert _text(fake.kids(pid)[-1]).startswith("Notes by Pacenote")


def test_older_version_sub_page_after_another_calls_section_is_not_taken(call, fake, capsys):
    """T15: this call's sub-page is gone and another call's section and sub-page follow: nothing is trashed."""
    pid, url = _part1(call, fake, capsys)
    mine = fake.sub_pages(pid)[0]["id"]
    rec = _record(call)
    rec.pop("transcript_pages")
    W._owned_path(call.md).write_text(json.dumps(rec), encoding="utf-8")
    fake.kids(pid)[:] = [b for b in fake.kids(pid) if b["id"] != mine]
    fake.kids(pid).append(fake.block(W.h(2, "Pacenote: summary (11:00)")))
    fake("POST", "/pages", {"parent": {"type": "page_id", "page_id": pid},
                            "properties": {"title": {"title": W.rt("Transcript (Pacenote) · Weekly sync")}}})
    later = fake.sub_pages(pid)[-1]["id"]
    (call.tmp / "2026-10-01-1000-weekly.notes.md").unlink()    # the section stays as recorded (Regenerate takes the last one)
    _resume(call)
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 0
    assert fake.page(later)["in_trash"] is False and later in [b["id"] for b in fake.sub_pages(pid)]


def test_resumed_run_with_failed_notes_keeps_the_section(call, fake, capsys):
    """T16: no notes for the whole call: the part 1 section stays, the transcript is replaced, notes: failed."""
    pid, url = _part1(call, fake, capsys)
    before = [(b["id"], _text(b)) for b in fake.kids(pid) if b["type"] != "child_page"][:-2]
    (call.tmp / "2026-10-01-1000-weekly.notes.md").unlink()
    _resume(call)
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 0
    res = out(capsys)
    assert res["ok"] and res["notes"] == "failed"
    after = [(b["id"], _text(b)) for b in fake.kids(pid) if b["type"] != "child_page"][:-2]
    assert after == before
    assert "part two line" in "\n".join(_text(b) for b in fake.kids(fake.sub_pages(pid)[0]["id"]))


@pytest.mark.parametrize("shape", ["missing", "in_trash", "archived"])
def test_resumed_run_on_a_gone_page_writes_nothing(call, fake, capsys, shape):
    """T16b: 404 object_not_found, a page in the trash (200 with in_trash) or archived: page_gone, no write at all."""
    pid, url = _part1(call, fake, capsys)
    if shape == "missing":
        del fake.pages[pid]
    else:
        fake.pages[pid]["in_trash" if shape == "in_trash" else "archived"] = True
        fake.public = lambda p: {"id": p["id"], "url": p["url"], "properties": p["properties"],
                                 "in_trash": p["in_trash"], "archived": p.get("archived", False)}
    _resume(call)
    del fake.calls[:]
    assert W.main(call.base + ["--page", url, "--fill", "--resumed"]) == 1
    res = out(capsys)
    assert res["ok"] is False and res["code"] == "page_gone"
    assert not fake.writes()


def test_without_resumed_a_missing_page_still_fails_as_before(call, fake, capsys):
    pid, url = _part1(call, fake, capsys)
    del fake.pages[pid]
    assert W.main(call.base + ["--page", url, "--fill"]) == 1
    res = out(capsys)
    assert res["ok"] is False and "code" not in res and "404" in res["error"]
