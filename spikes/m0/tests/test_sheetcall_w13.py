"""Parity D5, D3, B15, B21 (W13): the Meeting Sheet flow of the Mac's Swift re-homed in the core (sheetcall.py).
No model: the build is a fake that writes what sheet/build.py writes."""
import datetime as dt
import json
from pathlib import Path

from livetips_m0 import call_layout as CL
from livetips_m0 import sheetcall as SC
from livetips_m0.sheet import presets as P
from livetips_m0.sheet import schema as S


def _req(root, **kw):
    r = {"project": {"root": str(root), "slug": "acme", "name": "Acme"}, "title": "Sync with Mike",
         "when": "2026-12-18 15:00", "languages": ["en", "uk"], "context": "Mike wants the date", "route": "api",
         "has_key": True, "app_root": str(root / "support")}
    r.update(kw)
    return r


def _sheet(title="Sync with Mike"):
    rules = P.load_rules()
    s = P.new_sheet(rules, "client_sync", {"title": title, "start": "2026-12-18T15:00:00+02:00"},
                    {"ours": [], "theirs": [{"name": "Mike"}]}, "en", "api", {"slug": "acme", "root": "x"})
    return s


def fake_build(calls):
    def build(req, refresh=False, emit=None):
        calls.append((req, refresh))
        emit(progress=0.5, stage="model")
        base = req["base"]
        s = _sheet()
        CL.sidecar_mk(base, ".sheet.json").write_text(json.dumps(s), encoding="utf-8")
        CL.sidecar_mk(base, ".brief.md").write_text("# Live Brief: Sync with Mike (prep)\n", encoding="utf-8")
        CL.sidecar_mk(base, ".cards.json").write_text("[]", encoding="utf-8")
        return {"done": True, "sheet": str(CL.sidecar(base, ".sheet.json")), "route": req["route"], "cost_usd": 0.2,
                "readiness": {"state": "almost"}, "version": 1}
    return build


def test_a_chosen_size_plan_reaches_the_build(tmp_path):
    assert SC.request(_req(tmp_path, plan="compress"))["plan"] == "compress"
    assert SC.request(_req(tmp_path, plan="compress"))["on_too_much"] == "compress"
    assert "plan" not in SC.request(_req(tmp_path, plan="cut everything"))


def test_request_has_the_mac_keys(tmp_path):
    r = SC.request(_req(tmp_path, event={"id": "evt@1", "end": "2026-12-18T15:30:00+02:00"},
                        sources=[{"path": str(tmp_path)}, {"uri": "https://acme.com"}, {"text": "notes", "title": "Paste"}, {"type": "web_page", "uri": "https://acme.com/team", "path": "C:/x.txt", "parent_uri": "https://acme.com", "secret": 1}]))
    assert r["meeting"]["title"] == "Sync with Mike" and r["meeting"]["event_id"] == "evt@1"
    assert r["meeting"]["end"].startswith("2026-12-18T15:30"), "B25: the calendar end reaches meeting_ref"
    assert r["language"] == "en" and r["languages"] == ["en", "uk"]
    assert r["base"].replace("\\", "/").endswith("live/2026-12-18-sync-with-mike/prep-2026-12-18-1500-sync-with-mike")
    assert r["reuse"] is True and r["on_too_much"] == "passes" and r["timeout"] == 1500
    assert [s.get("type") for s in r["sources"]] == ["folder", None, "text", "web_page"] and "secret" not in r["sources"][3]
    assert any(d.startswith("Read(") and "support" in d for d in r["deny_read"])
    live = SC.request(_req(tmp_path, live={"transcript": str(tmp_path / "x.md")}, correction="It is Friday"))
    assert live["reuse"] is False and live["control_wait_s"] == 0
    assert live["sources"][-1]["type"] == "transcript"
    assert live["context"].startswith("Latest explicit correction") and "transcript so far (x.md)" in live["context"]


def test_prepare_builds_snapshots_and_names_failures(tmp_path):
    calls = []
    out = SC.prepare(_req(tmp_path), emit=lambda **k: None, build=fake_build(calls))
    assert out["prepared"] and out["brief"] and out["cost_usd"] == 0.2
    assert json.loads(CL.sidecar(out["base"], ".prep.json").read_text(encoding="utf-8"))["route"] == "api"
    assert calls[0][1] is False
    found = SC.find_call(_req(tmp_path))
    assert found["found"] and found["base"] == out["base"] and found["fresh"]["prepared_at"]
    assert SC.find_call(_req(tmp_path, when="2026-12-19 15:00"))["found"] is False
    again = SC.prepare(_req(tmp_path, refresh=True, base=out["base"]), emit=lambda **k: None, build=fake_build(calls))
    assert again["prepared"] and calls[-1][1] is True
    assert json.loads(CL.sidecar(out["base"], ".prep.json").read_text(encoding="utf-8"))["refresh_of"]

    def broken(req, refresh=False, emit=None):
        return {"error": "Claude Code: Please run /login", "code": 5}
    bad = SC.prepare(_req(tmp_path, route="code", claude=""), emit=lambda **k: None, build=broken)
    assert bad == {"prepared": False, "cause": "no_claude_code", "key": "prep.err.noClaude", "error": "prep.err.noClaude"}
    bad = SC.prepare(_req(tmp_path), emit=lambda **k: None, build=broken)
    assert (bad["prepared"], bad["cause"], bad["key"]) == (False, "bad_key", "prep.err.badKey")
    assert SC.prepare(_req(tmp_path, has_key=False), build=broken)["cause"] == "no_key"
    assert SC.prepare(_req(tmp_path, project={}), build=broken)["key"] == "sheet.noProject.offer"


def test_a_sheet_made_during_the_call_replaces_the_calls_files(tmp_path):
    folder = CL.folder(tmp_path / "live", "2026-12-18", "sync-with-mike", create=True)
    md = folder / "2026-12-18-1500-sync-with-mike.app.md"
    md.write_text("# call\n", encoding="utf-8")
    stem = str(md)[:-3]
    CL.sidecar_mk(stem, ".brief.md").write_text("old brief", encoding="utf-8")
    inbox = tmp_path / "inbox.jsonl"
    calls = []
    out = SC.prepare(_req(tmp_path, live={"transcript": str(md), "inbox": str(inbox)}), emit=lambda **k: None,
                     build=fake_build(calls))
    assert out["prepared"] and ".sheet.json" in out["adopted"] and ".brief.md" in out["adopted"]
    assert CL.sidecar(stem, ".brief.prev.md").read_text(encoding="utf-8") == "old brief"
    assert CL.sidecar(stem, ".brief.md").read_text(encoding="utf-8").startswith("# Live Brief")
    assert json.loads(inbox.read_text(encoding="utf-8"))["text"] == "refresh context"
    assert calls[0][0]["reuse"] is False
    other = tmp_path / "elsewhere" / "prep-x"
    assert SC.adopt(str(other), str(md), late=True) == []


def test_edits_keep_unknown_keys_and_recheck_readiness(tmp_path):
    base = SC.request(_req(tmp_path))["base"]
    s = _sheet()
    s["future_key"] = {"kept": True}
    p = CL.sidecar_mk(base, ".sheet.json")
    p.write_text(json.dumps(s), encoding="utf-8")
    out = SC.edit(p, {"op": "add_fact", "block": "questions", "text": "When do we ship?"})
    assert out["changed"]
    s2 = json.loads(p.read_text(encoding="utf-8"))
    assert s2["future_key"] == {"kept": True} and s2["readiness"]["state"] in ("ready", "almost", "not_ready")
    fid = next(f["id"] for b in s2["blocks"] for f in b["facts"] if f["text"] == "When do we ship?")
    assert fid.startswith("u-questions-")
    assert SC.edit(p, {"op": "edit_fact", "fact": fid, "text": "  "})["changed"] is False
    assert SC.edit(p, {"op": "edit_fact", "fact": fid, "text": "Ship date?"})["changed"]
    assert SC.edit(p, {"op": "delete_fact", "fact": fid})["changed"]
    s3 = json.loads(p.read_text(encoding="utf-8"))
    assert fid in s3["deleted_facts"] and not S.validate(s3, P.method_names(P.load_rules()))
    assert SC.add_fact(s3, "questions", "Again", "now") != fid, "a deleted fact's id is never given again"
    b0 = sorted(s3["blocks"], key=lambda b: b["order"])[0]["id"]
    assert SC.apply_edit(s3, {"op": "block", "block": b0, "action": "up"}) is False
    assert SC.apply_edit(s3, {"op": "block", "block": b0, "action": "down"})
    assert SC.apply_edit(s3, {"op": "block", "block": b0, "action": "hide"}) and not next(b for b in s3["blocks"] if b["id"] == b0)["visible"]


def test_conflicts_and_gaps():
    s = {"blocks": [{"id": "b-company", "type": "company", "facts": [
        {"id": "a", "text": "50 people", "status": "conflict", "conflict_with": ["b"], "source_ids": ["s1"]},
        {"id": "b", "text": "80 people", "status": "conflict", "conflict_with": ["a"], "source_ids": ["s2"]}]}],
        "sources": [{"id": "s2", "type": "web_page"}],
        "readiness": {"state": "not_ready", "gaps": [{"id": "g1", "fact": "a", "text": "Check size", "severity": "blocker"},
                                                     {"id": "g2", "text": "Owner?", "severity": "warning"}]}}
    k = json.loads(json.dumps(s))
    assert SC.apply_edit(k, {"op": "settle", "fact": "a", "keep": "b"})
    assert [f["id"] for f in k["blocks"][0]["facts"]] == ["b"] and k["blocks"][0]["facts"][0]["status"] == "edited"
    both = json.loads(json.dumps(s))
    assert SC.apply_edit(both, {"op": "settle", "fact": "a", "question": "50 or 80 people?"})
    q = next(b for b in both["blocks"] if b["type"] == "questions")["facts"][0]
    assert q["from_web"] is True, "PB-37: a question about a researched fact stays local"
    g = json.loads(json.dumps(s))
    assert SC.apply_edit(g, {"op": "gap", "gap": "g1", "action": "mark_checked"})
    assert g["readiness"]["state"] == "almost" and g["blocks"][0]["facts"][0]["status"] == "edited"
    assert SC.apply_edit(g, {"op": "gap", "gap": "g2", "action": "drop_check"})
    assert g["readiness"] == {"state": "ready", "gaps": [], "dropped": ["g2"]}


def test_versions_and_use(tmp_path):
    base = SC.request(_req(tmp_path))["base"]
    p = CL.sidecar_mk(base, ".sheet.json")
    s1, s2 = _sheet("First"), _sheet("Second")
    p.with_name(p.name.replace(".sheet.json", ".sheet.v1.json")).write_text(json.dumps(s1), encoding="utf-8")
    p.write_text(json.dumps(s2), encoding="utf-8")
    assert SC.versions(p) == [1]
    out = SC.use_version(p, 1)
    assert out["used"] and out["saved_as"] == 2
    assert json.loads(p.read_text(encoding="utf-8"))["title"] == s1["title"]
    assert SC.versions(p) == [1, 2] and CL.sidecar(base, ".brief.md").exists()
    assert SC.sheets_on_disk(tmp_path) == [p], "a .v<N> copy is never the current sheet"


def test_presets_list():
    out = SC.presets()
    assert any(x["id"] == "client_sync" for x in out["presets"]) and "questions" in out["blocks"]
