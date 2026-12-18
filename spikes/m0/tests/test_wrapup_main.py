"""wrapup_notion.main end to end with a fake Notion, a fake `lt wrapup-data` and a fake model (pinned before the split)."""
import json
import types

import pytest

from livetips_m0 import wrapup_notion as W

PROPS = {"Name": {"type": "title"}, "Date": {"type": "date"}, "Summary": {"type": "rich_text"},
         "Project": {"type": "select"}, "Workspace": {"type": "relation"}}
NOTES = """# Call notes: weekly

## Meeting notes
### TL;DR
We agreed.
### Recap
1. **Release plan.** We went through the release and picked a day.
### Decisions
- [10:00:02] **Mike Johnson**: Ship Friday
### Action items
- [10:00:03] **Emily Clark**: send the deck (due: Thursday)
### Topics
#### Release [10:00:01]
Outcome: Friday.
- [10:00:02] Mike wants Friday.

## Summary
The release.
"""


@pytest.fixture
def call(tmp_path, monkeypatch):
    md = tmp_path / "2026-10-01-1000-weekly.md"
    md.write_text("# Live transcript: Weekly sync\n- Start: 2026-10-01 10:00:00\n- Languages: Me = en, allowed = en\n\n"
                  "[10:00:01] Me (en): hello\n", encoding="utf-8")
    clean = tmp_path / "clean.md"
    clean.write_text("\n".join("[10:00:0{}] Me (en): line \\*{}".format(i, i) for i in range(6)), encoding="utf-8")
    (tmp_path / "2026-10-01-1000-weekly.brief.md").write_text("The brief", encoding="utf-8")
    (tmp_path / "2026-10-01-1000-weekly.edits.jsonl").write_text(json.dumps({"action": "onme_add", "after": {"text": "Send deck"}}) + "\n", encoding="utf-8")
    cfg = tmp_path / "proj.md"
    cfg.write_text("- **meetings_db**: `collection://ds1`\n- **workspace_page_id**: `ws1`\n", encoding="utf-8")
    stats = {"transcript": {"clean_file": str(clean), "lines_real": 6, "langs": {"en": 6}}, "tips": {"shown": 2}}
    monkeypatch.setattr(W.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout="log\n" + json.dumps(stats)))
    seen = {}
    # PB-127: the page is the call's ready notes; any model request fails the test
    (tmp_path / "2026-10-01-1000-weekly.notes.md").write_text(NOTES, encoding="utf-8")
    from livetips_m0 import routing

    def boom(*a, **k):
        raise AssertionError("a model request was made")
    monkeypatch.setattr(routing, "provider_from_env", boom)
    monkeypatch.setenv("LT_LEDGER", str(tmp_path / "spend.json"))
    calls, state = [], {"pages": []}

    def notion(method, path, body=None):
        calls.append((method, path, body))
        if path == "/data_sources/ds1":
            return {"properties": PROPS}
        if path.endswith("/query"):
            return {"results": state["pages"]}
        if method == "POST" and path == "/pages":
            return {"id": "p%d" % len(calls), "url": "https://notion.so/new"}
        if method == "PATCH" and path.endswith("/children"):
            return {"results": [{"id": "b%d_%d" % (len(calls), i)} for i in range(len(body["children"]))]}
        return {}
    monkeypatch.setattr(W, "notion", notion)
    base = ["--md", str(md), "--project-config", str(cfg), "--lt", "py", "lt", "--project-name", "Demo"]
    return types.SimpleNamespace(md=md, base=base, calls=calls, state=state, seen=seen, tmp=tmp_path, notion=notion)


def out(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_new_page(call, capsys):
    assert W.main(call.base + ["--when", "2026-10-01T09:30:00+00:00"]) == 0
    res = out(capsys)
    assert res["ok"] and res["created"] and res["url"] == "https://notion.so/new" and res["cost_usd"] == 0 and res["notes"] == "ready"
    page = [c for c in call.calls if c[0] == "POST" and c[1] == "/pages"][0][2]
    props = page["properties"]
    assert props["Name"]["title"][0]["text"]["content"] == "Weekly sync: Release plan "
    assert props["Date"]["date"]["start"].startswith("2026-10-01T")
    assert props["Summary"]["rich_text"][0]["text"]["content"] == "We agreed."
    assert props["Project"] == {"select": {"name": "Demo"}} and props["Workspace"] == {"relation": [{"id": "ws1"}]}
    assert page["parent"] == {"type": "data_source_id", "data_source_id": "ds1"}
    assert "children" not in page                                        # the blocks go in by append: only append reports their ids
    kinds = [b["type"] for b in next(c for c in call.calls if c[0] == "PATCH" and c[1].endswith("/children"))[2]["children"]]
    assert kinds[0] == "heading_2" and "bulleted_list_item" in kinds and kinds[-1] == "heading_2"
    assert not (call.tmp / "spend.json").exists()                     # PB-127: nothing to charge
    tp = [c for c in call.calls if c[0] == "POST" and c[1] == "/pages"][1][2]
    assert tp["parent"]["type"] == "page_id" and tp["properties"]["title"]["title"][0]["text"]["content"].startswith("Transcript · Weekly sync: Release plan")
    last_write = [c for c in call.calls if c[0] != "GET"][-1]
    assert last_write[0] == "PATCH" and last_write[2]["children"][0]["type"] == "divider"
    assert not [c for c in call.calls if c[0] == "GET" and "/children" in c[1]]     # ownership comes from the write responses, not a scan


def test_existing_page(call, capsys):
    call.state["pages"] = [{"id": "far", "url": "u-far", "properties": {"Date": {"date": {"start": "2026-10-01T12:00:00+00:00"}}}},
                           {"id": "near", "url": "u-near", "properties": {"Date": {"date": {"start": "2026-10-01T10:05:00"}}},
                            "Project": {"select": {"name": "x"}}},
                           {"id": "bad", "properties": {}}]
    assert W.main(call.base + ["--title", "Renamed"]) == 0
    res = out(capsys)
    assert res["ok"] and not res["created"]
    patches = [c for c in call.calls if c[0] == "PATCH"]
    target = patches[0][1].split("/")[2]
    assert patches[0][1] == "/pages/" + target and set(patches[0][2]["properties"]) == {"Project", "Workspace"}
    assert patches[1][1] == "/blocks/" + target + "/children" and patches[1][2]["children"][0]["type"] == "heading_2"
    tp = [c for c in call.calls if c[0] == "POST" and c[1] == "/pages"][0][2]
    assert tp["properties"]["title"]["title"][0]["text"]["content"].endswith("Renamed")


def test_dry_run_find_only_and_errors(call, capsys, tmp_path, monkeypatch):
    assert W.main(call.base + ["--dry-run"]) == 0
    res = out(capsys)
    assert res["dry_run"] and res["name"] == "Release plan" and res["ids"]["meetings_db"] == "ds1"
    assert W.main(call.base + ["--find-only"]) == 0
    assert out(capsys) == {"ok": True, "found": False, "url": None}
    assert W.main(["--md", str(call.md), "--lt", "py", "lt"]) == 1
    assert "no Meetings database" in out(capsys)["error"]
    assert W.main(["--md", str(call.md), "--lt", "py", "lt", "--meetings-db", "collection://ds1", "--dry-run"]) == 0
    capsys.readouterr()
    monkeypatch.setattr(W.subprocess, "run", lambda *a, **k: types.SimpleNamespace(
        stdout=json.dumps({"transcript": {"clean_file": str(tmp_path / "clean.md"), "lines_real": 2}})))
    assert W.main(call.base) == 1 and "fewer than 5" in out(capsys)["error"]


def test_pm_corrections(tmp_path):
    f = tmp_path / "e.jsonl"
    rows = [{"action": "onme_add", "after": {"text": "A"}}, {"action": "onme_remove", "before": {"text": "B"}},
            {"action": "onme_edit", "before": {"text": "C"}, "after": {"text": "D"}}, {"action": "remove", "before": {"gist": "E"}},
            {"action": "edit", "after": {"gist": "F", "phrase": "P", "items": ["x", "y"]}}, {"action": "edit", "after": {"gist": "G"}},
            {"action": "other"}, [1, 2]]
    f.write_text("\n".join(json.dumps(r) for r in rows) + "\nbad\n", encoding="utf-8")
    lines = W.pm_corrections(f).splitlines()[3:]
    assert lines == ["- On the PM (added by the PM): A", "- NOT on the PM (removed by the PM): B",
                     '- Corrected by the PM: "C" is really "D"', "- Wrong or irrelevant (removed by the PM): E",
                     "- Corrected by the PM: F (P): x; y", "- Corrected by the PM: G"]
    assert W.pm_corrections(tmp_path / "none") == ""
    f.write_text(json.dumps({"action": "other"}), encoding="utf-8")
    assert W.pm_corrections(f) == ""


def test_retry_later(monkeypatch):
    waits = []
    monkeypatch.setattr(W.time, "sleep", waits.append)
    assert W.retry_later(429, 0) and W.retry_later(529, 2) and not W.retry_later(529, 3) and not W.retry_later(400, 0)
    assert waits == [2, 8]


def test_pacenote_blocks(tmp_path):
    b = W.pacenote_blocks({}, tmp_path / "x.md", False, W.TXT["en"])
    assert b[0]["type"] == "heading_3" and "Preparation: none" in b[2]["bulleted_list_item"]["rich_text"][0]["text"]["content"]


def test_http_retries_then_fails(monkeypatch):
    import io
    import urllib.error
    waits, tries = [], []

    def urlopen(req, timeout):
        tries.append(req.get_method())
        if len(tries) == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "busy", {}, io.BytesIO(b"slow down"))
        if len(tries) == 2:
            class R:
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self):
                    return b'{"ok": 1}'
            return R()
        raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b"nope"))
    monkeypatch.setattr(W.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(W.time, "sleep", waits.append)
    assert W.http("POST", "https://api.notion.com/v1/pages?x=1", {"A": "b"}, {"k": 1}) == {"ok": 1} and waits == [2]
    with pytest.raises(RuntimeError) as e:
        W.http("GET", "https://api.notion.com/v1/pages?x=1", {})
    assert str(e.value) == "GET https://api.notion.com/v1/pages -> 400: nope"


def test_notion_sends_the_token_header(monkeypatch):
    seen = {}
    monkeypatch.setenv("NOTION_TOKEN", "tok")
    monkeypatch.setattr(W, "http", lambda m, url, headers, body=None: seen.update(m=m, url=url, h=headers) or {})
    W.notion("GET", "/users/me")
    assert seen["url"] == W.NOTION + "/users/me" and seen["h"]["Authorization"] == "Bearer tok"


def _stateful_notion(call, monkeypatch):
    """A fake Notion that keeps each page's blocks: ids are assigned on write, `after` is honoured, DELETE removes."""
    pages, n, log = {}, [0], []

    def new_id():
        n[0] += 1
        return "blk%03d" % n[0]

    def put(pid, blocks, after=None):
        kids = pages.setdefault(pid, [])
        add = [dict(b, id=new_id()) for b in blocks]
        at = len(kids) if after is None else next(i for i, b in enumerate(kids) if b["id"] == after) + 1
        kids[at:at] = add
        return [{"id": b["id"]} for b in add]

    def fake(method, path, body=None):
        log.append((method, path))
        if method == "POST" and path == "/pages":
            r = call.notion(method, path, body)
            r["id"] = "%032x" % (len(pages) + 1)      # a real page id, so --page accepts it
            put(r["id"], body.get("children", []))
            return r
        if path.startswith("/blocks/") and "/children" in path:
            pid = path.split("/")[2]
            if method == "GET":
                return {"results": list(pages.get(pid, [])), "has_more": False}
            return {"results": put(pid, body["children"], body.get("after"))}
        if method == "DELETE":
            for kids in pages.values():
                kids[:] = [b for b in kids if "/blocks/" + b["id"] != path]
            return {}
        if method == "GET" and path.startswith("/pages/"):
            return {"id": path.split("/")[2], "url": "https://notion.so/new", "properties": {}}
        return call.notion(method, path, body)
    monkeypatch.setattr(W, "notion", fake)
    return pages, log


def test_regenerate_after_a_write_archives_only_what_pacenote_wrote(call, capsys, monkeypatch):
    """PB-32 round 2: create a page, let the PM type a paragraph inside the Summary section, Regenerate: it survives."""
    pages, log = _stateful_notion(call, monkeypatch)
    assert W.main(call.base + ["--when", "2026-10-01T09:30:00+00:00"]) == 0
    pid = next(iter(pages))                  # the first page written is the meeting page
    assert W._owned_path(call.md).exists()
    kids = pages[pid]
    heading = next(i for i, b in enumerate(kids) if b["type"] == "heading_2")
    pm = {"id": "pm1", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": "PM note"}}]}}
    kids.insert(heading + 2, pm)
    generated = {b["id"] for b in kids[heading + 1:] if b["id"] != "pm1"}
    log.clear()
    capsys.readouterr()
    assert W.main(call.base + ["--page", pid]) == 0
    deleted = {p.split("/")[2] for m, p in log if m == "DELETE"}
    assert "pm1" not in deleted and "pm1" in {b["id"] for b in pages[pid]}
    assert deleted and deleted <= generated


def test_a_block_the_pm_adds_before_the_first_regenerate_is_not_archived(call, capsys, monkeypatch):
    """PB-32 round 4: ownership is the ids Notion returned for Pacenote's own writes, so an edit that lands right after the
    first wrap-up, before any later scan, is never claimed."""
    pages, log = _stateful_notion(call, monkeypatch)
    assert W.main(call.base + ["--when", "2026-10-01T09:30:00+00:00"]) == 0
    pid = next(iter(pages))
    kids = pages[pid]
    heading = next(i for i, b in enumerate(kids) if b["type"] == "heading_2")
    kids.insert(heading + 1, {"id": "pm0", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": "PM"}}]}})
    log.clear()
    capsys.readouterr()
    assert W.main(call.base + ["--page", pid]) == 0
    assert "pm0" not in {p.split("/")[2] for m, p in log if m == "DELETE"} and "pm0" in {b["id"] for b in pages[pid]}
    res = out(capsys)
    assert "legacy_blocks" not in res                                       # a preserved manual block is not "out of date"
    assert W.call_language.read_sidecar(call.md)["artifacts"]["notion"] == "en"
