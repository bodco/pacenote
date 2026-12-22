"""W15 (parity E5): the Pacenote browser's pure part on Windows, the same checks as CoreChecks browserCapture0100."""
from datetime import datetime, timezone

from livetips_m0.sheet import browser as B

PROF = "https://www.linkedin.com/in/emily-parker-lf/?trk=x"


def test_kinds_addresses_and_plans_match_the_mac():
    assert B.kind(PROF) == "linkedin_profile"
    assert B.kind("https://www.linkedin.com/in/emily-parker-lf/details/skills/") == "linkedin_detail"
    assert B.kind("https://www.linkedin.com/company/lumenfield/") == "linkedin_company"
    assert B.kind("https://lumenfield.example/about") == "web"
    assert not B.is_linkedin("https://linkedin.com.example/in/x")
    assert B.from_input("lumenfield.example/about") == "https://lumenfield.example/about"
    assert B.from_input("javascript:alert(1)") is None and B.from_input("file:///etc/hosts") is None
    assert B.from_input("two words") is None and B.from_input("") is None
    p = B.plan(PROF, ["skills", "experience", "unknown"])
    assert [s["url"] for s in p["steps"]] == ["https://www.linkedin.com/in/emily-parker-lf/",
                                              "https://www.linkedin.com/in/emily-parker-lf/details/experience/",
                                              "https://www.linkedin.com/in/emily-parker-lf/details/skills/"]
    assert p["offers_sections"] and [s["section"] for s in p["steps"][1:]] == ["experience", "skills"]
    assert len(B.plan(PROF)["steps"]) == 6
    site = B.plan("https://lumenfield.example/team")
    assert len(site["steps"]) == 1 and not site["offers_sections"] and site["steps"][0]["section"] is None
    assert len(B.plan("https://www.linkedin.com/in/emily-parker-lf/details/skills/")["steps"]) == 1
    assert (B.pause(0), B.pause(1), B.pause(7), B.pause(0.5)) == (3, 6, 6, 4.5)
    assert B.slug("https://www.lumenfield.example/about/team") == "lumenfield-example-about-team"
    assert B.same("https://www.linkedin.com/in/x/", "https://linkedin.com/in/x") and not B.same("", "https://a.example")


def test_contacts_never_kept():
    t, n = B.scrub("Mail emily.parker@lumenfield.example, call +1 512 555 0142 or (512) 555-0199. 2018 - 2023 · 5 yrs. 50,000+ users.")
    assert n == 3 and "@" not in t and "555" not in t
    assert "2018 - 2023" in t and "50,000+ users" in t
    h, n = B.scrub_html('<a href="https://x.example/u/123456789012">Call 512 555 0142</a>')
    assert n == 1 and "123456789012" in h and "[phone removed]" in h


def test_a_capture_is_two_files_without_contacts(tmp_path):
    d = datetime(2026, 11, 12, 1, 2, 3, tzinfo=timezone.utc)
    parts = [{"url": "https://www.linkedin.com/in/emily-parker-lf/", "title": "Emily Parker | LinkedIn",
              "html": "<main><h1>Emily Parker</h1><p>emily@lumenfield.example</p></main>",
              "text": "Emily Parker\nemily@lumenfield.example", "section": None},
             {"url": "https://www.linkedin.com/in/emily-parker-lf/details/skills/", "title": "Skills | Emily Parker | LinkedIn",
              "html": "<main><ul><li>Python</li></ul></main>", "text": "Python", "section": "skills"}]
    r = B.assemble(B.profile_base(PROF), "linkedin_profile", parts, True, d, tmp_path / "sources")
    assert r["html_path"].endswith("emily-parker-lf-20261112-010203.html") and r["text_path"].endswith(".txt")
    assert len(r["pages"]) == 2 and r["pages"][1]["section"] == "skills" and r["contacts_removed"] == 1
    html = open(r["html_path"], encoding="utf-8").read()
    txt = open(r["text_path"], encoding="utf-8").read()
    assert "@lumenfield" not in html and "@lumenfield" not in txt
    assert 'data-pacenote-page="https://www.linkedin.com/in/emily-parker-lf/details/skills/"' in html
    assert 'name="pacenote:session" content="signed_in"' in html and r["captured_at"] == "2026-11-12T01:02:03Z"
    assert b"\r" not in open(r["html_path"], "rb").read()


def test_sheetcall_capture_saves_into_the_calls_folder_and_gives_a_stored_source(tmp_path, capsys):
    import json

    from livetips_m0 import sheetcall as SC
    support, root = tmp_path / "data", tmp_path / "Acme"
    (support / "state" / "sheet").mkdir(parents=True)
    root.mkdir()
    cap = {"start": "https://lumenfield.example/team", "kind": "web", "signed_in": False,
           "parts": [{"url": "https://lumenfield.example/team", "title": "Team | Lumenfield",
                      "html": "<main><h2>Mike Chen</h2><p>Head of Ops, mike@lumenfield.example</p></main>",
                      "text": "Mike Chen\nHead of Ops, mike@lumenfield.example\n" + "We run the Lumenfield platform team. " * 20,
                      "section": None}]}
    (support / "state" / "sheet" / "browser-capture.json").write_text(json.dumps(cap), encoding="utf-8")
    req = {"title": "Lumenfield weekly", "app_root": str(support), "project": {"slug": "acme", "root": str(root)}}
    r = SC.capture(req)
    src = r["source"]
    assert src["type"] == "web_page" and src["uri"] == "https://lumenfield.example/team" and not src.get("empty")
    txt = open(src["path"], encoding="utf-8").read()
    assert "Mike Chen" in txt and "@lumenfield" not in txt and "[email removed]" in txt
    assert str(root) in src["path"] and "browser" in src["path"]
    # the request names no file: a path there is never read
    rp = tmp_path / "req.json"
    rp.write_text(json.dumps({**req, "parts_file": str(tmp_path / "x.json")}), encoding="utf-8")
    assert SC.main(["capture", "--request", str(rp)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["source"]["title"]
    cap["start"] = "file:///C:/Windows/win.ini"
    (support / "state" / "sheet" / "browser-capture.json").write_text(json.dumps(cap), encoding="utf-8")
    assert SC.main(["capture", "--request", str(rp)]) == 3


def test_the_plan_cli_normalizes_the_address(capsys):
    import json
    assert B.main(["plan", "--url", "lumenfield.example/about"]) == 0
    o = json.loads(capsys.readouterr().out)
    assert o["url"] == "https://lumenfield.example/about" and len(o["plan"]["steps"]) == 1
    assert B.main(["plan", "--url", PROF, "--sections", "skills"]) == 0
    assert [s["section"] for s in json.loads(capsys.readouterr().out)["plan"]["steps"]] == [None, "skills"]
    assert B.main(["plan", "--url", "javascript:alert(1)"]) == 1
