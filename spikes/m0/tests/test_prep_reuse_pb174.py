"""PB-174 (tester 04.12): the same preparation ran twice, 78 s each, 3 minutes apart, for one unchanged event.
A plain Prepare whose input equals the last build's reuses that sheet (one model call, no new version); any change to
what the model would read builds again. Invented fixtures only (Emily Parker, Mike Carter, Lumenfield)."""
import json
import time
from pathlib import Path

from livetips_m0.sheet import build as B
from test_sheet_pipeline_0100 import ANSWER, _project, _req  # noqa: E402


def _counting():
    calls = []

    def responder(system, user):
        calls.append(1)
        return json.dumps(ANSWER)
    return responder, calls


def _app_req(root, a, b, interactive, **kw):
    """What SheetRunner sends: the keys that differ between two requests for one event differ here too (who started
    it, the control file, the AI chain and its models, the Google state, the binaries). No "today": the app sends none."""
    r = _req(root, a, b)
    r.pop("today", None)
    r.update(kw)
    r.update({"control": str(root / ("ctl-%d.json" % interactive)), "control_wait_s": 30 if interactive else 0,
              "chain": ["fake"] + (["gemini"] if interactive else []), "models": {"api": "sonnet" if interactive else "opus"},
              "google": {"connected": interactive}, "lt": ["python3", "/x/bin/lt"], "timeout": 1500,
              "deny_read": ["/x/%d" % interactive], "min_claude": "2.0.0", "reuse": True})
    return r


def _quiet(**kw):
    pass


def test_two_requests_for_one_unchanged_event_build_once(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    t = time.time()
    first = B.build(_app_req(root, a, b, interactive=True), emit=_quiet, responder=resp)
    t_first = time.time() - t
    assert first.get("done"), first
    t = time.time()
    second = B.build(_app_req(root, a, b, interactive=False), emit=_quiet, responder=resp)
    t_second = time.time() - t
    assert second.get("done") and second.get("reused") is True, second
    assert len(calls) == 1                                  # one build: the model was asked once
    base = first["sheet"][:-len(".sheet.json")]
    assert Path(base + ".sheet.v1.json").exists() and not Path(base + ".sheet.v2.json").exists()
    assert second["sheet"] == first["sheet"] and second["version"] == 1
    assert second["readiness"] == first["readiness"] and second["facts"] == first["facts"]
    assert second["conflicts"] == first["conflicts"] and second["cost_usd"] == 0 and second["tokens"] == {}
    print(f"\nPB-174 fake route: first build {t_first * 1000:.0f} ms, second request {t_second * 1000:.0f} ms, "
          f"model calls {len(calls)}")


def test_changed_source_text_builds_again(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    assert B.build(_app_req(root, a, b, True), emit=_quiet, responder=resp).get("done")
    b.write_text("Emily Parker, VP Operations. Team page lists 85.\n", encoding="utf-8")
    res = B.build(_app_req(root, a, b, False), emit=_quiet, responder=resp)
    assert res.get("done") and not res.get("reused") and len(calls) == 2 and res["version"] == 2


def test_changed_context_preset_or_model_builds_again(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    assert B.build(_app_req(root, a, b, True), emit=_quiet, responder=resp).get("done")
    for change in ({"context": "Emily asked about the pilot price"}, {"preset": "repeat_call"}, {"model": "opus"},
                   {"method": "meddic"}):
        n = len(calls)
        res = B.build(_app_req(root, a, b, False, **change), emit=_quiet, responder=resp)
        assert res.get("done") and not res.get("reused") and len(calls) == n + 1, change


def test_refresh_always_asks_the_model_and_the_next_prepare_builds(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    first = B.build(_app_req(root, a, b, True), emit=_quiet, responder=resp)
    res = B.build(_app_req(root, a, b, False, base=first["sheet"][:-len(".sheet.json")]), refresh=True, emit=_quiet,
                  responder=resp)
    assert res.get("done") and not res.get("reused") and len(calls) == 2
    again = B.build(_app_req(root, a, b, False), emit=_quiet, responder=resp)
    assert not again.get("reused") and len(calls) == 3      # the refreshed sheet is not the one the key was made for


def test_another_day_builds_again(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    assert B.build(_app_req(root, a, b, True, today="2026-11-12"), emit=_quiet, responder=resp).get("done")
    assert B.build(_app_req(root, a, b, False, today="2026-11-12"), emit=_quiet, responder=resp).get("reused")
    res = B.build(_app_req(root, a, b, False, today="2026-11-13"), emit=_quiet, responder=resp)
    assert not res.get("reused") and len(calls) == 2


def test_missing_or_edited_sheet_files_build_again(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    first = B.build(_app_req(root, a, b, True), emit=_quiet, responder=resp)
    base = first["sheet"][:-len(".sheet.json")]
    Path(base + ".cards.json").unlink()                     # a file the live call reads is gone
    assert not B.build(_app_req(root, a, b, False), emit=_quiet, responder=resp).get("reused")
    Path(base + ".sheet.json").write_text("{}", encoding="utf-8")   # the sheet is not the one the key was made for
    assert not B.build(_app_req(root, a, b, False), emit=_quiet, responder=resp).get("reused")
    assert len(calls) == 3


def test_failed_pass_leaves_no_key(tmp_path):
    root, a, b = _project(tmp_path)
    calls = []

    def flaky(system, user):
        calls.append(1)
        return "no json here" if len(calls) == 1 else json.dumps(ANSWER)
    B.build(_app_req(root, a, b, True), emit=_quiet, responder=flaky)
    res = B.build(_app_req(root, a, b, False), emit=_quiet, responder=flaky)
    assert res.get("done") and not res.get("reused") and len(calls) == 2


def test_without_the_reuse_flag_every_build_asks_the_model(tmp_path):
    root, a, b = _project(tmp_path)
    resp, calls = _counting()
    for _ in range(2):
        r = _app_req(root, a, b, True)
        r.pop("reuse")
        assert not B.build(r, emit=_quiet, responder=resp).get("reused")
    assert len(calls) == 2


_CHILD = """
import json, sys
from livetips_m0.sheet import build as B
from test_sheet_pipeline_0100 import ANSWER
req = json.load(open(sys.argv[1], encoding="utf-8"))
def resp(system, user):
    with open(sys.argv[2], "a", encoding="utf-8") as f:
        f.write("call\\n")
    return json.dumps(ANSWER)
print(json.dumps(B.build(req, emit=lambda **k: None, responder=resp)))
"""


def test_two_app_prepares_in_separate_processes_with_auto_picked_sources_build_once(tmp_path):
    """The app's own shape: no sources listed (the engine picks the series, the project state and folder files from
    the project folder, where the first build writes its own files), no "today", two sidecar processes."""
    import os
    import subprocess
    import sys
    root = tmp_path / "Lumenfield"
    (root / "live").mkdir(parents=True)
    (root / "notes").mkdir()
    (root / "about.md").write_text("Lumenfield sells lighting software. Team of 120.\n", encoding="utf-8")
    (root / "notes" / "emily-parker.md").write_text("Emily Parker, VP Operations, asked about pilots.\n", encoding="utf-8")
    (root / "notes" / "lumenfield-intro-agenda.md").write_text("Agenda: reporting pain, pilot scope.\n", encoding="utf-8")
    counter = tmp_path / "calls.txt"
    here = Path(__file__).resolve().parent
    outs = []
    for i, interactive in enumerate((True, False)):
        r = {"meeting": {"title": "Lumenfield intro", "start": "2026-11-13T16:00:00+02:00", "tz": "Europe/Kyiv",
                         "end": "2026-11-13T16:30:00+02:00", "event_id": "evt-1"},
             "participants": {"ours": [{"name": "Mike Carter"}], "theirs": [{"name": "Emily Parker"}]},
             "preset": "sales_intro", "language": "en", "languages": ["en"], "route": "fake", "model": "sonnet",
             "project": {"slug": "lumenfield", "root": str(root), "config": ""}, "call_type": "external",
             "audience": "client", "context": "", "sources": [], "folders": [], "options": {"folder_days": 30},
             "use_project_folder": True, "live": str(root / "live"),
             "base": str(root / "live" / "prep-2026-11-13-1600-lumenfield-intro"), "app_root": str(tmp_path / "app"),
             "notion": {"connected": False}, "auto_pick": 12, "on_too_much": "passes",
             "tracker_folders": [str(root / "live")], "method": "bant", "sales": True, "reuse": True,
             "control": str(tmp_path / "ctl.json"), "control_wait_s": 30 if interactive else 0,
             "chain": ["fake"], "models": {"api": "sonnet"}, "google": {"connected": False}, "timeout": 1500}
        p = tmp_path / ("req-%d.json" % i)
        p.write_text(json.dumps(r), encoding="utf-8")
        env = dict(os.environ, PYTHONHASHSEED=str(11 + i * 31),
                   PYTHONPATH=os.pathsep.join([str(here.parent), str(here), os.environ.get("PYTHONPATH", "")]))
        cp = subprocess.run([sys.executable, "-c", _CHILD, str(p), str(counter)], cwd=str(here.parent), env=env,
                            capture_output=True, text=True, timeout=300, encoding="utf-8")
        assert cp.returncode == 0, cp.stderr[-2000:]
        outs.append(json.loads(cp.stdout.strip().splitlines()[-1]))
    assert outs[0].get("done"), outs[0]
    first = json.loads(Path(outs[0]["sheet"]).read_text(encoding="utf-8"))
    picked = {Path(s["path"]).name for s in first["sources"] if s.get("type") == "folder_file" and s.get("path")}
    assert {"about.md", "emily-parker.md"} <= picked, picked        # the engine picked the project's files itself
    assert outs[1].get("reused") is True, outs[1].get("notes")
    assert counter.read_text(encoding="utf-8").count("call") == 1
    assert not list(root.rglob("*.sheet.v2.json"))


def test_a_page_the_agent_would_fetch_itself_has_no_key():
    src = [{"id": "s1", "type": "web", "uri": "https://example.com/lumenfield", "fetch": True, "access": "ok"}]
    assert B.reuse_key({"route": "code"}, "2026-11-12", "sys", "blocks", "one", src, {}, set()) is None
    assert B.reuse_key({"route": "code"}, "2026-11-12", "sys", "blocks", "one", src, {"s1": "page text"}, set())
