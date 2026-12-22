"""F3 on Windows: the Notion local copy, the Mac's NotionMirrorBuiltin rules (CoreChecks PB-167) and the run."""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from livetips_m0 import notion_mirror as M  # noqa: E402

T0 = 1_800_000_000.0


def test_schedule_every_two_hours_in_the_day():
    assert M.due(T0, None, 9) and not M.due(T0, None, 6) and not M.due(T0, None, 22)
    assert M.due(T0, None, 7) and M.due(T0, None, 21)
    assert not M.due(T0, T0 - 3600, 12) and M.due(T0, T0 - 2 * 3600, 12)
    assert M.due(T0, T0 + 600, 12)                       # a clock moved back runs again


def test_outcome_is_this_runs_own():
    started, ended = T0, T0 + 120
    fresh = {"result": "OK", "last_run_utc": T0 + 1, "pages": 4472, "mode": "incremental", "errors": []}
    r = M.outcome(0, "done", fresh, started, ended)
    assert r["result"] == "OK" and r["pages"] == 4472 and r["finished_at"] == ended and M.health(r, ended) == "ok"
    partial = {"result": "PARTIAL (2 errors)", "last_run_utc": T0 + 1, "pages": 10, "errors": ["tasks: HTTP 403: x", "risks: HTTP 404: y"]}
    r = M.outcome(2, "", partial, started, ended)
    assert r["result"] == "PARTIAL" and len(r["errors"]) == 2 and M.health(r, ended) == "partial"
    old = {"result": "OK", "last_run_utc": T0 - 86_400, "pages": 4472}
    r = M.outcome(1, "start\nNo Notion token: set NOTION_TOKEN\n", old, started, ended)
    assert r["result"] == "FAILED" and r["errors"] == ["No Notion token: set NOTION_TOKEN"]
    r = M.outcome(0, "2026-12-02T10:00:00+02:00 another run is in progress, exit\n", old, started, ended)
    assert r["result"] == "SKIPPED" and M.health(r, ended) == "skipped"
    assert M.outcome(1, "", fresh, started, ended)["result"] == "FAILED"
    assert M.health({"result": "OK", "finished_at": T0}, T0 + 25 * 3600) == "stale" and M.health(None, T0) == "none"


def test_status_file_and_plain_words():
    st = M.parse_status("# Notion mirror status\n\n- result: PARTIAL (2 errors)\n- last_run_utc: 2026-12-02T08:00:00.000Z\n"
                        "- pages_in_mirror: 12\n- error: tasks: HTTP 403: a\n- error: risks 1a2b3c4d: write failed: [Errno 13] Permission denied\n")
    assert st["errors"] == ["tasks: HTTP 403: a", "risks 1a2b3c4d: write failed: [Errno 13] Permission denied"]
    assert st["pages"] == 12 and st["last_run_utc"] == 1796198400.0
    cases = [
        ('tasks: HTTP 403: {"code":"restricted_resource"}', ("nmb.err.noAccess", {"db": "tasks"})),
        ("meetings 1a2b3c4d: HTTP 404: not found", ("nmb.err.noAccess", {"db": "meetings"})),
        ("No Projects database visible to this integration: share the page with it", ("nmb.err.noAccess", {"db": "projects"})),
        ("tasks: HTTP 401: unauthorized", ("nmb.err.auth", {})),
        ("tasks: HTTP 429: rate limited", ("nmb.err.rate", {})),
        ("tasks: HTTP 502: bad gateway", ("nmb.err.notion", {})),
        ("tasks: HTTP 0: <urlopen error [Errno 11001] getaddrinfo failed>", ("nmb.err.offline", {})),
        ("tasks 1a2b3c4d: write failed: [WinError 5] Access is denied", ("nmb.err.disk", {})),
        ("tasks 1a2b3c4d: path collision with 9f8e7d6c", ("nmb.err.collision", {"db": "tasks"})),
        ("No Notion token: set NOTION_TOKEN or secrets_file + token_env in the config", ("nmb.err.noToken", {})),
        ("mirror.config.json missing or invalid", ("nmb.err.config", {})),
        ("orphan check: odd", ("nmb.err.other", {"text": "orphan check: odd"})),
        (M.NO_SCRIPT, ("nm.noMirror", {})),
        (M.CANNOT_START + "Permission denied", ("nmb.err.start", {"text": "Permission denied"})),
    ]
    for raw, (key, args) in cases:
        assert M.plain(raw) == {"key": key, "args": args}, raw
    pe = M.plain_errors(["tasks: HTTP 401: a", "risks: HTTP 401: b", "x: HTTP 429: c", "y: HTTP 502: d", "z: HTTP 0: e"])
    assert [p["key"] for p in pe] == ["nmb.err.auth", "nmb.err.rate", "nmb.err.notion"]


def test_section_and_config_keep_no_secret(tmp_path):
    sec = M.section("root-1", meetings=" m-1 ", tasks="", decisions="d-1")
    assert sec == {"databases": {"meetings": "m-1", "decisions": "d-1"}, "root_page_id": "root-1"}
    cfg = M.write_config(tmp_path, sec, str(tmp_path / "work"))
    assert cfg["secrets_file"] == "" and cfg["token_env"] == "NOTION_TOKEN" and cfg["managed_by"] == "live-tips"
    assert cfg["work_root"] == str(tmp_path / "work") and cfg["pacenote"] == sec and cfg["configs_dir"] == ""
    assert "date_property" in cfg                       # the example's options
    raw = M.config_path(tmp_path).read_bytes()
    assert b"\r" not in raw and b"token" not in raw.replace(b"token_env", b"")


def test_a_run_reads_its_own_status_and_never_passes_google(tmp_path, monkeypatch):
    work = tmp_path / "work"
    M.write_config(tmp_path, M.section("r"), str(work))
    seen = {}

    def runner(cmd, cwd, env, stdout, stderr, timeout, creationflags):
        seen.update(cmd=cmd, env=env)
        (work / "_notion").mkdir(parents=True, exist_ok=True)
        (work / "_notion" / "MIRROR_STATUS.md").write_text(
            "- result: OK\n- last_run_utc: 2099-01-01T00:00:00.000Z\n- pages_in_mirror: 3\n- mode: full\n", encoding="utf-8")
        stdout.write("done\n")
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(M, "script_path", lambda: Path(__file__))     # any file that exists
    last = M.launch(tmp_path, ["--full"], {"NOTION_TOKEN": "secret-value", "PN_GOOGLE": "{}"}, runner=runner,
                    clock=lambda: 1_800_000_000.0)
    assert last["result"] == "OK" and last["pages"] == 3
    assert seen["cmd"][-1] == "--full" and seen["env"]["NOTION_MIRROR_CONFIG"] == str(M.config_path(tmp_path))
    assert seen["env"]["NOTION_TOKEN"] == "secret-value" and "PN_GOOGLE" not in seen["env"]
    assert "secret-value" not in (M.home_dir(tmp_path) / M.LAST_RUN).read_text(encoding="utf-8")
    v = M.view(tmp_path, now=1_800_000_100.0)
    assert v["set_up"] and v["on"] and v["health"] == "ok" and v["folder"] == str(work / "_notion")


def test_a_run_that_cannot_start_is_a_failed_run(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "script_path", lambda: tmp_path / "gone" / "mirror.py")
    last = M.launch(tmp_path, [], {}, clock=lambda: T0)
    assert last["result"] == "FAILED" and [p["key"] for p in M.plain_errors(last["errors"])] == ["nm.noMirror"]
    assert not M.due(T0 + 600, M.last_run(tmp_path)["finished_at"], 12) and M.due(T0 + 7200, T0, 12)

    def boom(*a, **k):
        raise OSError("The system cannot find the file specified")
    monkeypatch.setattr(M, "script_path", lambda: Path(__file__))
    last = M.launch(tmp_path, [], {}, runner=boom, clock=lambda: T0)
    assert M.plain_errors(last["errors"])[0]["key"] == "nmb.err.start"


def test_the_script_sits_where_the_core_finds_it():
    assert M.script_path().is_file() and M.script_path().parent.name == "notion-mirror"
    assert (M.script_path().parent / "mirror.config.example.json").is_file()


def test_cli_tick_waits_when_busy_or_off_and_without_a_token(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "NOTION_TOKEN"}
    env["PYTHONPATH"] = os.path.join(os.path.dirname(__file__), "..")

    def cli(*args, stdin="{}"):
        r = subprocess.run([sys.executable, "-m", "livetips_m0.notion_mirror", *args, "--data", str(tmp_path)],
                           input=stdin, capture_output=True, text=True, env=env, timeout=60)
        return json.loads(r.stdout.strip().splitlines()[-1])
    assert cli("status") == {"set_up": False, "on": False, "folder": "", "last": None, "health": "none", "errors": []}
    assert cli("tick")["ran"] is False                   # not set up
    M.write_config(tmp_path, M.section("r"), str(tmp_path / "work"))
    assert cli("tick", "--busy")["ran"] is False and M.last_run(tmp_path) is None
    out = cli("run")
    assert out["ran"] is False and out["errors"][0]["key"] == "nmb.err.noToken"
    assert cli("off")["on"] is False
