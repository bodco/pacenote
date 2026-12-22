"""F1 on Windows: Google links read into the brief (gdocs.find_links, GoogleText ports, read_links, the prepare hook).

The text checks are the Mac's CoreChecks (GoogleLink, GoogleText); the reading runs against a fake Google."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from livetips_m0 import gcal, gdocs, sheetcall  # noqa: E402

LINKS = gcal.EXTRA["links"]
CLIENT = {"client_id": "cid.apps.googleusercontent.com", "client_secret": "s"}


def para(t, style="NORMAL_TEXT", bullet=False):
    p = {"elements": [{"textRun": {"content": t + "\n"}}], "paragraphStyle": {"namedStyleType": style}}
    if bullet:
        p["bullet"] = {"listId": "l"}
    return {"paragraph": p}


def shape(t):
    return {"shape": {"text": {"textElements": [{"textRun": {"content": t + "\n"}}]}}}


def test_links_are_found_once_with_their_kinds():
    txt = ("See https://docs.google.com/document/d/1AbcDEFghijkLMNOP_qrs/edit?tab=t.0 and "
           "https://docs.google.com/spreadsheets/d/1SheetIdABCDEFGHIJK/edit#gid=0, "
           "https://docs.google.com/presentation/d/1SlidesIdABCDEFGHIJ/edit. Also "
           "https://drive.google.com/file/d/1FileIdABCDEFGHIJKL/view and again "
           "https://docs.google.com/document/d/1AbcDEFghijkLMNOP_qrs/edit")
    ls = gdocs.find_links(txt)
    assert [x["kind"] for x in ls] == ["doc", "sheet", "slides", "file"]
    assert ls[0]["id"] == "1AbcDEFghijkLMNOP_qrs" and ls[1]["url"].endswith("gid=0")
    assert gdocs.find_links("https://docs.google.com/forms/d/e/x/viewform") == []
    assert gdocs.parse_link("https://drive.google.com/open?id=1FileIdABCDEFGHIJKL") == ("file", "1FileIdABCDEFGHIJKL")


def test_google_text_matches_the_mac():
    table = {"table": {"tableRows": [{"tableCells": [{"content": [para("Phase")]}, {"content": [para("Cost")]}]}]}}
    dt = gdocs.doc_text({"title": "Pilot plan", "body": {"content": [para("Scope", "HEADING_1"), para("Five users", bullet=True),
                                                                      table, para("  ")]}})
    assert dt.startswith("# Pilot plan\n") and "## Scope" in dt and "- Five users" in dt and "| Phase | Cost |" in dt
    tt = gdocs.doc_text({"title": "T", "tabs": [
        {"tabProperties": {"title": "One"}, "documentTab": {"body": {"content": [para("A")]}}},
        {"tabProperties": {"title": "Two"}, "documentTab": {"body": {"content": [para("B")]}}}]})
    assert "# One" in tt and "# Two" in tt and "A\n" in tt and "B\n" in tt
    st = gdocs.slides_text({"title": "Deck", "slides": [{"pageElements": [shape("Why a pilot")],
                                                          "slideProperties": {"notesPage": {"pageElements": [shape("Say the hour a day")]}}}]})
    assert "## Slide 1" in st and "Why a pilot" in st and "Speaker notes: Say the hour a day" in st
    sh = gdocs.sheet_text("Budget", [{"range": "'Plan A'!A1:Z1000", "values": [["Item", "Cost"], ["QA", 100]]}], max_rows=1)
    assert "## Plan A" in sh and "| Item | Cost |" in sh and "(1 of 2 rows included)" in sh
    assert "(1 of 25 sheets included)" in gdocs.sheet_text("Budget", [{"range": "Plan!A1:B2", "values": [["A"]]}], total_sheets=25)
    assert "sheets included" not in gdocs.sheet_text("B", [], total_sheets=0)
    assert gdocs.visible_titles({"sheets": [{"properties": {"title": "Plan"}}, {"properties": {"title": "Payroll", "hidden": True}},
                                            {"properties": {"title": "Notes", "hidden": False}}]}) == (["Plan", "Notes"], 1)
    sh3 = gdocs.sheet_text("Budget", [{"range": "Plan!A1:B2", "values": [["A"]]}], total_sheets=1, hidden_skipped=2)
    assert "(2 hidden sheets skipped)" in sh3 and "sheets included" not in sh3
    assert "(1 hidden sheet skipped)" in gdocs.sheet_text("B", [], hidden_skipped=1) and "hidden" not in gdocs.sheet_text("B", [])


class FakeGoogle:
    """Docs, Sheets and Slides for one account; `refuse` maps an id to a status."""

    def __init__(self, refuse=None):
        self.refuse = refuse or {}
        self.seen = []

    def __call__(self, method, url, headers, body):
        self.seen.append((method, url, headers.get("Authorization", "")))
        for gid, st in self.refuse.items():
            if gid in url:
                return st, {}, b"{}"
        if "docs.googleapis.com/v1/documents/" in url:
            return 200, {}, json.dumps({"title": "Pilot plan", "body": {"content": [para("Five users", bullet=True)]}}).encode()
        if "slides.googleapis.com" in url:
            return 200, {}, json.dumps({"title": "Deck", "slides": [{"pageElements": [shape("Why a pilot")]}]}).encode()
        if "values:batchGet" in url:
            assert "ranges=%27Plan%27" in url and "Payroll" not in url
            return 200, {}, json.dumps({"valueRanges": [{"range": "Plan!A1:B2", "values": [["Item", "Cost"]]}]}).encode()
        if "sheets.googleapis.com" in url:
            return 200, {}, json.dumps({"properties": {"title": "Budget"}, "sheets": [
                {"properties": {"title": "Plan"}}, {"properties": {"title": "Payroll", "hidden": True}}]}).encode()
        return 404, {}, b"{}"


def post_ok(url, form):
    return {"access_token": "at-" + form.get("refresh_token", "")}


def test_read_links_keeps_copies_and_names_what_failed(tmp_path):
    text = ("https://docs.google.com/document/d/1DocIdABCDEFGHIJKLM/edit "
            "https://docs.google.com/spreadsheets/d/1SheetIdABCDEFGHIJK/edit "
            "https://docs.google.com/presentation/d/1SlidesIdABCDEFGHIJ/edit "
            "https://docs.google.com/document/d/1WordFileABCDEFGHIJ/edit "
            "https://drive.google.com/file/d/1FileIdABCDEFGHIJKL/view")
    g = FakeGoogle(refuse={"1WordFileABCDEFGHIJ": 400})
    acc = [{"email": "mike@example.com", "scopes": LINKS, "refresh_token": "rt1"},
           {"email": "emily@example.com", "scopes": [], "refresh_token": "rt2"}]
    r = gdocs.read_links(text, tmp_path / "google", CLIENT, acc, http=g, post=post_ok)
    assert r["status"] == {"1DocIdABCDEFGHIJKLM": "ok", "1SheetIdABCDEFGHIJK": "ok", "1SlidesIdABCDEFGHIJ": "ok",
                           "1WordFileABCDEFGHIJ": "not_native", "1FileIdABCDEFGHIJKL": "denied"}
    doc = Path(r["copies"]["1DocIdABCDEFGHIJKLM"])
    assert doc.name == "google-doc-1DocIdABCDEFGHIJ.md" and "- Five users" in doc.read_text(encoding="utf-8")
    assert doc.read_text(encoding="utf-8").startswith("<!-- Read from Google (https://docs.google.com/document/d/1DocIdABCDEFGHIJKLM/edit)")
    assert "(1 hidden sheet skipped)" in Path(r["copies"]["1SheetIdABCDEFGHIJK"]).read_text(encoding="utf-8")
    assert len(r["problems"]) == 2 and r["connected"] is True and len(r["links"]) == 5
    assert all(a == "Bearer at-rt1" for _, _, a in g.seen)      # only the account that allowed links
    none = gdocs.read_links(text, tmp_path / "g2", CLIENT, [acc[1]], http=g, post=post_ok)
    assert set(none["status"].values()) == {"denied"} and not none["copies"]
    assert gdocs.read_links("no links here", tmp_path / "g3", CLIENT, acc, http=g)["copies"] == {}


def test_prepare_hook_reads_links_and_never_leaves_the_token_behind(tmp_path, monkeypatch):
    seen = {}

    def fake_from_env(text, folder, env):
        seen["text"], seen["folder"] = text, folder
        env.pop("PN_GOOGLE", None)
        return {"connected": True, "copies": {"1DocIdABCDEFGHIJKLM": str(tmp_path / "x.md")},
                "status": {"1DocIdABCDEFGHIJKLM": "ok"}, "problems": [],
                "links": ["https://docs.google.com/document/d/1DocIdABCDEFGHIJKLM/edit"]}
    monkeypatch.setattr(gdocs, "from_env", fake_from_env)
    env = {"PN_GOOGLE": json.dumps({"client": CLIENT, "accounts": []})}
    req = {"context": "Plan: https://docs.google.com/document/d/1DocIdABCDEFGHIJKLM/edit",
           "project": {"root": str(tmp_path)}, "sources": [{"uri": "https://example.com"}]}
    lines = []
    sheetcall.google_links(req, lambda **kw: lines.append(kw), env)
    assert "PN_GOOGLE" not in env and lines == [{"progress": 0.01, "stage": "google"}]
    assert req["google"]["status"] == {"1DocIdABCDEFGHIJKLM": "ok"} and Path(seen["folder"]) == tmp_path / "live" / "google"
    assert req["sources"][-1] == {"uri": "https://docs.google.com/document/d/1DocIdABCDEFGHIJKLM/edit"}
    # no links: the variable is dropped without reading; no variable: nothing happens
    env2 = {"PN_GOOGLE": "{}"}
    sheetcall.google_links({"context": "nothing"}, lambda **kw: lines.append(kw), env2)
    assert env2 == {} and len(lines) == 1
    req3 = {"context": "https://docs.google.com/document/d/1DocIdABCDEFGHIJKLM/edit"}
    sheetcall.google_links(req3, lambda **kw: None, {})
    assert "google" not in req3


def test_from_env_pops_the_variable_even_when_broken(tmp_path):
    env = {"PN_GOOGLE": "not json"}
    assert gdocs.from_env("x", tmp_path, env) is None and env == {}
    env = {"PN_GOOGLE": json.dumps({"client": {}, "accounts": []})}
    assert gdocs.from_env("x", tmp_path, env) == {"connected": False} and env == {}
