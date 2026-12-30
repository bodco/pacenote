"""W15 (parity G7): product analytics v2 of the Windows client (livetips_m0.analytics) against a local fake server."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from livetips_m0 import analytics as an
from livetips_m0 import app_settings, call_layout, quality

REPO = Path(__file__).resolve().parents[3]  # the repo: spikes/m0/tests/<this file>
RULES = REPO / "rules"
NOW = 1797854400.0          # 2026-12-21T12:00:00Z (asserted below)


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setenv("LT_SUPPORT_DIR", str(d))
    monkeypatch.setattr(an, "RULES", RULES)
    monkeypatch.setattr(app_settings, "SCHEMA_PATH", RULES / "settings.schema.json")
    an._CAT.update(path=None, cat=None)
    return d


class Fake:
    """A local Pacenote server: records every request; `answer(path, body, headers)` gives (status, json)."""

    def __init__(self, answer):
        self.requests, self.answer = [], answer
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                b = json.loads(raw) if raw else {}
                fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                      "body": b})
                ans = fake.answer(self.path, b, self.headers)
                st, o = ans[0], ans[1]
                out = json.dumps(o).encode()
                self.send_response(st)
                for k, v in (ans[2] if len(ans) > 2 else {}).items():     # PB-338: an answer may carry headers (Retry-After)
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.api = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def telemetry(self):
        return [r for r in self.requests if r["path"].startswith("/v1/telemetry/")]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def fake():
    made = []

    def make(answer):
        f = Fake(answer)
        made.append(f)
        return f
    yield make
    for f in made:
        f.close()


def hdr(d):
    return an.header_of(d, app_version="0.25.0", ui_lang="en", line="prod", now=NOW)


def open_events(d):
    p = an.queue_dir(d) / "open.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_now_is_the_day_of_the_fixture():
    assert an.iso(NOW) == "2026-12-21T12:00:00Z"


def test_catalog_is_the_repo_yaml_not_a_copy(data):
    cat = an.catalog()
    assert "call_usage" in cat["events"] and cat["events"]["call_usage"]["prep_in"] == "tokens"
    assert cat["screens"]["sheet_expert"] == ["1", "2", "3", "4", "5"]
    assert "off" in cat["enums"]["quality_skip"]          # quoted in the yaml: a string, not a boolean


# --- consent ---------------------------------------------------------------------------------------------------------

def test_consent_on_by_default_as_on_the_mac_and_the_switch(data, capsys):
    assert an.main(["consent", "--get"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["ok"] and got["on"] is True and got["default"] is True
    assert an.track(data, "app_launch", {"cold": True}, now=NOW)["queued"] is True

    # off: nothing is queued
    assert an.main(["consent", "--off"]) == 0
    capsys.readouterr()
    assert an.track(data, "app_launch", {"cold": True}, now=NOW) == {"ok": True, "queued": False, "why": "consent_off"}
    assert an.flush(data, "http://127.0.0.1:9", None, hdr(data), now=NOW)["sent"] == 0

    assert an.main(["consent", "--on"]) == 0
    on = json.loads(capsys.readouterr().out)
    assert on["on"] is True and on["share_usage"] and on["usage_log"]
    assert an.track(data, "app_launch", {"cold": True}, now=NOW)["queued"] is True
    assert [e["e"] for e in open_events(data)] == ["app_launch"]

    # off again: the queue is cleared (no organization keeps it) and the install id is forgotten
    assert an.main(["consent", "--off"]) == 0
    off = json.loads(capsys.readouterr().out)
    assert off["on"] is False and off["waiting"] == 0
    assert open_events(data) == [] and an.batches(data) == []
    assert an.telemetry_state(data) == {"install": "", "month": "", "since": "", "sent_until": "", "sent_at": ""}
    assert json.loads((data / "settings.json").read_text(encoding="utf-8"))["shareUsage"] is False


def test_switch_off_keeps_only_an_org_shared_events(data):
    an.consent(data, True, {}, None, {}, NOW)
    an.track(data, "sign_out", {}, o="ORG-A", signed_in=True, now=NOW)
    an.track(data, "app_quit", {"session_min": 3}, signed_in=True, now=NOW)          # the default org: none
    an.track(data, "call_usage", {"minutes": 5, "tips_req": 1}, o="org-a", signed_in=True, now=NOW)
    an.consent(data, False, {"org-a": "on"}, None, hdr(data), NOW)
    kept = [e for p in an.batches(data) for e in an.read_batch(p)[1]["events"]]
    assert [(e["e"], e.get("o")) for e in kept] == [("sign_out", "org-a"), ("action", "org-a")]
    # and while the switch is off, an event of that organization still goes in (D45), others do not
    assert an.track(data, "risk_added", {}, o="org-a", policy={"org-a": "on"}, signed_in=True, now=NOW)["queued"]
    assert not an.track(data, "risk_added", {}, o="org-b", policy={"org-a": "on"}, signed_in=True, now=NOW)["queued"]


# --- validation -------------------------------------------------------------------------------------------------------

def test_unknown_event_or_prop_refused(data, capsys):
    an.consent(data, True, {}, None, {}, NOW)
    assert an.track(data, "made_up_event", {}, now=NOW) == {"ok": False, "error": "unknown_event", "queued": False}
    assert an.main(["track", "--event", "made_up_event"]) == 0
    assert json.loads(capsys.readouterr().out)["error"] == "unknown_event"
    # free text, a wrong type and a value outside the closed list each lose only themselves
    r = an.track(data, "call_started", {"type": "general", "title": "Weekly with Mike and Emily", "sales": "yes",
                                        "from": "somewhere"}, now=NOW)
    assert r["queued"] and r["dropped"] == ["from", "sales", "title"]
    assert an.track(data, "hotkey", {"name": "Emily said hi"}, now=NOW)["dropped"] == ["name"]
    assert an.track(data, "app_quit", {"session_min": 5.0}, now=NOW)["dropped"] == ["session_min"]
    assert an.track(data, "app_quit", {"session_min": 99999}, now=NOW)["dropped"] == ["session_min"]
    assert an.track(data, "call_usage", {"tips_model": "Sonnet 4.5 by Mike"}, now=NOW)["dropped"] == ["tips_model"]
    # a screen not in the catalog, and a screen event without a screen, are not sent at all
    assert an.track(data, "screen_view", {}, scr="mikes_page", now=NOW)["queued"] is False
    assert an.track(data, "action", {"name": "start_call"}, now=NOW)["queued"] is False
    assert an.main(["track", "--event", "x", "--props", "[1]"]) == 2
    evs = open_events(data)
    assert evs[0]["e"] == "call_started" and evs[0]["p"] == {"type": "general"}
    assert evs[1] == {"e": "action", "t": "2026-12-21T12:00:00Z", "s": evs[0]["s"], "seq": 2, "scr": "launch",
                      "p": {"name": "start_call"}, "_auth": False}           # the button behind call_started
    assert "Mike" not in (an.queue_dir(data) / "open.jsonl").read_text(encoding="utf-8")
    assert all(e["s"] == evs[0]["s"] for e in evs) and [e["seq"] for e in evs] == list(range(1, len(evs) + 1))


def test_screen_view_from_and_session_rules(data):
    an.consent(data, True, {}, None, {}, NOW)
    an.track(data, "screen_view", {}, scr="home", now=NOW)
    an.track(data, "screen_view", {}, scr="home", now=NOW + 1)                 # the same view twice: one
    an.track(data, "screen_view", {"sub": "General"}, scr="settings", now=NOW + 5)
    an.track(data, "risk_added", {}, now=NOW + 5 + 31 * 60)                   # 31 minutes later: a new session
    e = open_events(data)
    assert [(x["e"], x.get("scr"), x.get("p")) for x in e[:2]] == [
        ("screen_view", "home", {"from": "launch"}), ("screen_view", "settings", {"from": "home", "sub": "general"})]
    assert e[2]["e"] == "risk_added" and e[3] == dict(e[3], e="action", scr="settings", p={"name": "add_risk"})
    assert e[2]["s"] != e[0]["s"] and e[2]["seq"] == 1


def test_launch_and_quit_facts(data):
    an.consent(data, True, {}, None, {}, NOW)
    first = an.launch(data, "0.24.0", 1200, False, {}, None, now=NOW)
    assert first["crashed"] is False and first["updated_from"] is None and first["snapshot_due"] is True
    # the run before ended without quit, and the version changed
    again = an.launch(data, "0.25.0", None, False, {}, None, now=NOW + 60)
    assert again["crashed"] is True and again["updated_from"] == "0.24.0"
    an.quit_app(data, hdr(data), False, {}, None, now=NOW + 120)
    names = [e["e"] for p in an.batches(data) for e in an.read_batch(p)[1]["events"]]
    assert names == ["app_launch", "perf", "app_launch", "app_update", "crash_prev_session", "app_quit"]
    assert an.load_state(data)["analytics.cleanQuit"] is True
    assert an.launch(data, "0.25.0", None, False, {}, None, now=NOW + 180)["crashed"] is False


def test_an_update_install_writes_the_clean_mark_before_the_installer_ends_the_app():
    """PB-471, the found cause: on Windows the updater starts the installer and ends the shell at once
    (std::process::exit(0) in tauri-plugin-updater's install), so RunEvent::Exit and its `quit` step never run and the
    next start said the previous session crashed. Every update install of the shell has to write the clean mark from
    the updater's on_before_exit hook. On the base `pn_update_install` calls `download_and_install` on `app.updater()`,
    which has no hook, and this test fails there."""
    shell = REPO / "win" / "app" / "src-tauri" / "src"
    if not shell.is_dir():
        pytest.skip("no Windows shell in this checkout")
    src = (shell / "lib.rs").read_text(encoding="utf-8")
    start = src.index("async fn pn_update_install(")
    body = src[start:src.index("\n}\n", start)]
    assert ".updater()" not in body, "the plain updater has no on_before_exit hook"
    hook = body.find(".on_before_exit(")
    assert hook >= 0 and "mark_clean(" in body[hook:body.find(".build()", hook)], "the hook writes the clean mark"
    assert body.index(".on_before_exit(") < body.index("download_and_install(")
    for f in sorted(shell.glob("*.rs")):
        text = f.read_text(encoding="utf-8")
        installs = text.count("download_and_install(") + text.count(".install(&bytes")
        assert installs <= text.count(".on_before_exit("), f"{f.name}: an update install without the clean mark hook"


def test_a_clean_mark_alone_ends_a_session_without_a_crash(data):
    """PB-471: the update install ends the app without the Exit event, so the shell writes the clean mark by itself
    (op `clean`: no events, no session, no network), also when the Exit's `quit` step failed; a killed process writes
    nothing."""
    an.consent(data, True, {}, None, {}, NOW)
    an.launch(data, "0.36.1", None, False, {}, None, now=NOW)
    assert an.main(["clean"]) == 0                                    # an update install
    assert an.load_state(data)["analytics.cleanQuit"] is True
    ok = an.launch(data, "0.36.1", None, False, {}, None, now=NOW + 60)
    assert ok["crashed"] is False
    killed = an.launch(data, "0.36.1", None, False, {}, None, now=NOW + 120)   # the run before was killed: no mark
    assert killed["crashed"] is True
    an.main(["clean"])
    an.main(["clean", "--off"])                                       # an install that failed: the app goes on
    assert an.launch(data, "0.36.1", None, False, {}, None, now=NOW + 180)["crashed"] is True
    names = [e["e"] for e in open_events(data)]
    assert names.count("crash_prev_session") == 2 and "app_quit" not in names


def test_a_clean_mark_works_with_the_switch_off_and_a_fresh_folder(data):
    an.consent(data, False, {}, None, {}, NOW)
    assert an.main(["clean"]) == 0
    assert an.load_state(data)["analytics.cleanQuit"] is True
    assert an.launch(data, "0.36.1", None, False, {}, None, now=NOW + 60)["crashed"] is False


# --- queue, batches, flush -------------------------------------------------------------------------------------------

def test_queue_and_flush_anonymous(data, fake):
    srv = fake(lambda p, b, h: (202, {"accepted": len(b.get("events", []))}))
    an.consent(data, True, {}, None, {}, NOW)
    an.track(data, "app_launch", {"cold": True, "after_update": False}, o="org-a", now=NOW)
    an.track(data, "perf", {"what": "app_ready", "ok": True}, ms=99_999_999, now=NOW)
    r = an.flush(data, srv.api, None, hdr(data), now=NOW)
    assert r["ok"] and r["sent"] == 1 and r["events_sent"] == 2 and r["waiting"] == 0
    (req,) = srv.telemetry()
    assert req["path"] == "/v1/telemetry/batch"
    assert req["headers"]["content-type"] == "application/json" and req["headers"]["user-agent"] == "Pacenote"
    assert "authorization" not in req["headers"]
    b = req["body"]
    assert b["schema"] == 2 and b["platform"] == "windows" and b["line"] == "prod" and b["app_version"] == "0.25.0"
    assert b["install"] == an.telemetry_state(data)["install"] and b["ui_lang"] == "en"
    assert b["arch"] in ("x86_64", "arm64") and b["os_version"] in ("10.0", "11.0") and b["rules_version"]
    assert b["sent_at"] == "2026-12-21T12:00:00Z"
    assert [e["e"] for e in b["events"]] == ["app_launch", "perf"]
    assert all("o" not in e and "_auth" not in e for e in b["events"])     # the anonymous route never names an org
    assert b["events"][1]["ms"] == 3_600_000
    assert an.batches(data) == [] and open_events(data) == []


def test_signed_in_route_refreshes_and_returns_the_session(data, fake):
    def answer(p, b, h):
        if p == "/v1/auth/refresh":
            assert b == {"refresh_token": "r-1"}
            return 200, {"access_token": "pna_x", "refresh_token": "r-2", "access_expires_in": 900}
        if p == "/v1/telemetry/events":
            return (202, {}) if h.get("Authorization") == "Bearer pna_x" else (401, {})
        return (202, {}) if p == "/v1/telemetry/batch" and "Authorization" not in h else (404, {})
    srv = fake(answer)
    an.consent(data, True, {}, None, {}, NOW)
    an.track(data, "sign_in", {"method": "password", "new_account": False}, o="ORG-A", signed_in=True, now=NOW)
    an.track(data, "app_quit", {"session_min": 1}, now=NOW)                    # tracked signed out: anonymous
    r = an.flush(data, srv.api, {"refresh_token": "r-1", "email": "mike@example.com"}, hdr(data), now=NOW)
    assert r["sent"] == 2 and r["session"]["refresh_token"] == "r-2" and "ended" not in r, r
    ev = next(x for x in srv.telemetry() if x["path"] == "/v1/telemetry/events")
    assert ev["headers"]["pacenote-problems"] == "2" and ev["headers"]["user-agent"].startswith("Pacenote-Windows/")
    assert [(e["e"], e.get("o")) for e in ev["body"]["events"]] == [("sign_in", "org-a"), ("action", "org-a")]
    # without a session the signed-in batch waits (and the anonymous one goes)
    an.track(data, "sign_out", {}, signed_in=True, now=NOW)
    r2 = an.flush(data, srv.api, None, hdr(data), now=NOW)
    assert r2["signed_out"] == 1 and r2["waiting"] == 1
    # sign-out: what waits for the account goes now or never
    srv.answer = lambda p, b, h: (503, {}) if p == "/v1/telemetry/events" else answer(p, b, h)
    r3 = an.flush(data, srv.api, {"refresh_token": "r-1"}, hdr(data), sign_out=True, now=NOW)
    assert r3["dropped_signed_in"] == 2 and r3["waiting"] == 0


def _two_batches(d):
    an.consent(d, True, {}, None, {}, NOW)
    an.track(d, "risk_added", {}, now=NOW)
    an.seal(d, hdr(d), NOW)
    an.track(d, "decision_added", {}, now=NOW + 1)
    an.seal(d, hdr(d), NOW + 1)
    names = [p.name for p in an.batches(d)]
    assert len(names) == 2 and names == sorted(names)
    return names


def test_pb199_batch_refused_for_good_is_kept_while_newer_ones_go(data, fake):
    def answer(p, b, h):
        return (422, {"type": "bad"}) if b["events"][0]["e"] == "risk_added" else (202, {})
    srv = fake(answer)
    old, new = _two_batches(data)
    r = an.flush(data, srv.api, None, hdr(data), now=NOW + 2)
    assert [s["outcome"] for s in r["sends"]] == ["skip", "done"] and r["skipped"] == 1 and r["sent"] == 1
    assert [p.name for p in an.batches(data)] == [old]           # the refused one stays, the newer one went
    assert "retry_in" not in r and an.load_state(data).get("next_try") == 0
    # 14 days later it goes for good
    r2 = an.flush(data, srv.api, None, hdr(data), now=NOW + 15 * 86400)
    assert r2["skipped"] == 1 and an.batches(data) == []
    # 400 and 413 drop the batch at once
    _two_batches(data)
    srv.answer = lambda p, b, h: (413, {})
    assert an.flush(data, srv.api, None, hdr(data), now=NOW + 2)["dropped"] == 2 and an.batches(data) == []


def test_transient_failure_keeps_the_queue_and_waits(data, fake):
    srv = fake(lambda p, b, h: (503, {}))
    names = _two_batches(data)
    r = an.flush(data, srv.api, None, hdr(data), now=NOW + 2)
    assert r["retry_in"] == 60 and r["sent"] == 0 and len(srv.telemetry()) == 1      # stopped at the first failure
    assert [p.name for p in an.batches(data)] == names
    held = an.flush(data, srv.api, None, hdr(data), now=NOW + 30)
    assert held["held"] == "backoff" and len(srv.telemetry()) == 1
    assert an.flush(data, srv.api, None, hdr(data), now=NOW + 70)["retry_in"] == 120     # 1, 2, 4 ... minutes
    # offline (nothing listens) is a retry too
    assert an.flush(data, "http://127.0.0.1:9", None, hdr(data), force=True, now=NOW + 80)["sends"][0]["status"] == 0
    srv.answer = lambda p, b, h: (202, {})
    ok = an.flush(data, srv.api, None, hdr(data), force=True, now=NOW + 90)
    assert ok["sent"] == 2 and an.batches(data) == [] and an.load_state(data)["failures"] == 0


def test_chunks_split_by_count_and_size():
    small = [{"e": "help_now", "n": i} for i in range(an.MAX_EVENTS + 1)]
    assert [len(c) for c in an.chunks(small)] == [an.MAX_EVENTS, 1]
    big = [{"e": "x", "pad": "a" * 100_000} for _ in range(6)]
    assert [len(c) for c in an.chunks(big)] == [4, 2]
    assert an.outcome(0) == an.outcome(401) == an.outcome(429) == an.outcome(500) == "retry"
    assert an.backoff(1) == 60 and an.backoff(10) == 3600


# --- PB-338: the server's Retry-After (the Mac's Analytics.retryWait, Queue.settle, CoreChecks TelemetryQueueChecks) -----

def test_pb338_retry_wait_rules():
    t0 = NOW
    w = an.retry_wait
    assert w(429, "3600", 1, t0) == 3600                                   # Retry-After 3600 is an hour
    assert w(429, None, 1, t0) == 3600 and w(429, "soon", 1, t0) == 3600   # a 429 without a usable Retry-After: an hour
    assert w(503, None, 3, t0) == 240                                      # other failures keep the 1, 2, 4 minutes
    assert w(429, "5", 1, t0) == 60 and w(429, "999999", 1, t0) == 6 * 3600   # kept between 1 minute and 6 hours
    assert w(429, "Mon, 21 Dec 2026 14:00:00 GMT", 1, t0) == 7200          # an HTTP date (NOW is 12:00:00Z)
    assert w(429, "Mon, 21 Dec 2026 11:00:00 GMT", 1, t0) == 60            # a date in the past: the minimum
    assert w(503, "120", 1, t0) == 120                                     # a 503 with Retry-After obeys it too


def test_pb338_a_429_holds_every_send_for_the_retry_after_and_survives_a_restart(data, fake):
    srv = fake(lambda p, b, h: (429, {}, {"Retry-After": "3600"}))
    names = _two_batches(data)
    r = an.flush(data, srv.api, None, hdr(data), now=NOW + 2)
    assert r["retry_in"] == 3600 and r["sent"] == 0 and len(srv.telemetry()) == 1
    assert [p.name for p in an.batches(data)] == names                     # the same batch files, kept untouched
    # still held 30 minutes later, and a forced send (sign-out) does not go past the server's word either
    for force in (False, True):
        held = an.flush(data, srv.api, None, hdr(data), force=force, now=NOW + 1800)
        assert held["held"] == "retry_after" and 1790 <= held["retry_in"] <= 1802 and len(srv.telemetry()) == 1, held
    assert an.load_state(data)["hold_until"] == NOW + 2 + 3600            # kept on disk: a restart reads it
    srv.answer = lambda p, b, h: (202, {})
    ok = an.flush(data, srv.api, None, hdr(data), now=NOW + 2 + 3601)      # the hold ended
    assert ok["sent"] == 2 and an.batches(data) == []
    assert not an.load_state(data).get("hold_until")


def test_pb338_a_5xx_with_retry_after_obeys_it_and_without_it_keeps_the_backoff(data, fake):
    srv = fake(lambda p, b, h: (503, {}, {"Retry-After": "600"}))
    _two_batches(data)
    r = an.flush(data, srv.api, None, hdr(data), now=NOW + 2)
    assert r["retry_in"] == 600 and an.flush(data, srv.api, None, hdr(data), now=NOW + 300)["held"] == "retry_after"
    srv.answer = lambda p, b, h: (503, {})
    r2 = an.flush(data, srv.api, None, hdr(data), now=NOW + 700)
    assert r2["retry_in"] == 120                                           # the second failure in a row: 1, 2 minutes


def test_pb338_a_sign_out_under_a_hold_still_drops_what_waits_for_the_account(data, fake):
    srv = fake(lambda p, b, h: (429, {}, {"Retry-After": "3600"}))
    an.consent(data, True, {}, None, {}, NOW)
    an.track(data, "app_launch", {"cold": True, "after_update": False}, now=NOW)
    assert an.flush(data, srv.api, None, hdr(data), now=NOW + 1)["retry_in"] == 3600
    an.track(data, "sign_out", {}, signed_in=True, now=NOW + 2)
    r = an.flush(data, srv.api, None, hdr(data), sign_out=True, now=NOW + 3)
    assert r["dropped_signed_in"] == 2 and len(srv.telemetry()) == 1        # nothing was sent under the hold
    assert [json.loads(p.read_text())["route"] for p in an.batches(data)] == ["batch"]


def test_pb338_the_signed_in_route_reads_retry_after_too(data, fake):
    def answer(p, b, h):
        if p == "/v1/auth/refresh":
            return 200, {"access_token": "pna_x", "refresh_token": "r-2", "access_expires_in": 900}
        return (429, {}, {"Retry-After": "1800"}) if p == "/v1/telemetry/events" else (202, {})
    srv = fake(answer)
    an.consent(data, True, {}, None, {}, NOW)
    an.track(data, "sign_in", {"method": "password", "new_account": False}, o="ORG-A", signed_in=True, now=NOW)
    r = an.flush(data, srv.api, {"refresh_token": "r-1", "email": "mike@example.com"}, hdr(data), now=NOW + 1)
    assert r["retry_in"] == 1800 and r["waiting"] == 1, r
    assert an.flush(data, srv.api, {"refresh_token": "r-1"}, hdr(data), now=NOW + 60)["held"] == "retry_after"


# --- a call: call_ended, call_quality, tip_scored, call_usage --------------------------------------------------------

def _call(tmp_path):
    live = tmp_path / "proj" / "live"
    folder = live / "2026-12-21-weekly-sync"
    work = folder / ".work"
    work.mkdir(parents=True)
    stem = "2026-12-21-1000-weekly-sync.app"
    md = folder / (stem + ".md")
    md.write_text("# Weekly sync\n\n**[10:00:05] Mike:** Can we ship on Friday?\n"
                  "**[10:00:20] Me:** Let me check.\n", encoding="utf-8", newline="")
    tips = [
        {"kind": "tip", "uid": "t1", "at": "10:00:06", "src": "10:00:05", "gist": "Ask what Friday depends on"},
        {"kind": "tip", "uid": "t1", "at": "10:00:07", "src": "10:00:05", "gist": "Ask what Friday depends on"},
        {"kind": "answer", "uid": "sos1", "at": "10:00:09"},
        {"kind": "situation", "asks": [{"what": "Can we ship on Friday?"}, {"what": "Who owns QA?"},
                                       {"what": "Emily joined", "type": "update"}]},
        {"kind": "situation", "asks": [{"what": "can we   SHIP on friday?"}, {"what": "Who owns QA?", "unheard": True}]},
    ]
    (work / (stem + ".tips.jsonl")).write_text("\n".join(json.dumps(t) for t in tips) + "\n{\"kind\": \"situ",
                                               encoding="utf-8", newline="")
    llm = [
        {"role": "classify", "input": 1000, "output": 20, "cache_read": 500, "cache_write_5m": 10, "model": "haiku-4.5",
         "text_head": "Mike said something"},
        {"role": "classify", "input": 1200, "output": 30, "cache_read": 0, "cache_write_1h": 5, "model": "haiku-4.5"},
        {"role": "tip", "input": 3000, "output": 120.4, "cache_read": 2000, "model": "sonnet-4.5", "q": "the words"},
        {"role": "situation", "input": 800, "output": 60, "model": "Sonnet 4.5 (Emily)"},
        {"role": "hedge_extra", "input": 3000, "output": 0, "model": "sonnet-4.5"},
        {"role": "tip_prep", "input": 999, "output": 9, "model": "sonnet-4.5"},
    ]
    (work / (stem + ".llm.jsonl")).write_text("\n".join(json.dumps(r) for r in llm) + "\n", encoding="utf-8", newline="")
    (work / (stem + ".prep-usage.json")).write_text(json.dumps(
        {"runs": 2, "input": 9000, "output": 1500, "cache_read": 0, "cache_write": 300, "model": "sonnet-4.5"}),
        encoding="utf-8", newline="")
    local = quality.compute(md, rules=quality.load_rules(RULES))["local"]
    q = {"format_version": 1, "rules_version": "0.3.0",
         "call": {"minutes": 42, "type": "auto", "brief": "chosen", "storage_mode": "local",
                  "ended": "2026-12-21T10:45:00Z"},
         "local": local,
         "eligibility": {"eligible": True, "why": "judged"},
         "judge": {"state": "done", "route": "code", "model": "sonnet-4.5", "seconds": 61,
                   "tips_judged": 1, "summary": {"useful_avg": 3.5, "timely_pct": 100, "correct_pct": 100,
                                                 "concrete_pct": 50},
                   "tips": [{"kind": "tip", "useful": 4, "timely": True, "correct": "yes", "concrete": False,
                             "redundant": False, "reason_code": "good", "reason": "Mike liked it", "lag_s": 1,
                             "rated": "used", "uid": "t1"}]}}
    qp = work / (stem + ".quality.json")
    qp.write_text(json.dumps(q, indent=2), encoding="utf-8", newline="")
    return md, qp, stem, live


def test_call_events_from_a_fixture_call(data, tmp_path, capsys):
    md, qp, stem, live = _call(tmp_path)
    (data / "state").mkdir(exist_ok=True)
    tag = an.call_tag(stem)
    (data / "state" / "spend-ledger.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"call": tag, "job": "after_notes", "input": 4000, "output": 700, "cache_read": 0, "cache_write": 0,
         "model": "sonnet-4.5"},
        {"call": tag, "job": "judge", "input": 5000, "output": 100, "model": "sonnet-4.5"},
        {"call": "000000000000", "job": "after_notes", "input": 1, "output": 1, "model": "sonnet-4.5"}]) + "\n",
        encoding="utf-8", newline="")
    an.consent(data, True, {}, None, {}, NOW)
    ended = {"minutes": 42, "rated": 1, "recorded": False, "lines": 2, "brief": "chosen", "stop_ms": 800}
    r = an.call_events(data, md=md, ended=ended, now=NOW)
    assert r["queued"] == ["call_ended", "call_quality", "tip_scored", "call_usage"]
    ev = {e["e"]: e["p"] for e in open_events(data)}
    # PB-177: call_ended counts the same asks as call_quality (distinct, case and spaces folded, updates left out)
    assert r["asks"] == 2 and ev["call_ended"]["asks"] == ev["call_quality"]["asks"] == 2
    assert ev["call_ended"] == {"minutes": 42, "tips": 1, "rated": 1, "asks": 2, "recorded": False, "lines": 2,
                                "brief": "chosen", "stop_ms": 800}
    cq = ev["call_quality"]
    assert cq["judged"] is True and cq["why"] == "judged" and cq["type"] == "general" and cq["tips"] == 1
    assert cq["asks_open"] == 1 and cq["useful_avg"] == 70 and cq["provider"] == "claude" and cq["model"] == "sonnet-4.5"
    assert ev["tip_scored"] == {"kind": "tip", "provider": "claude", "rated": "used", "type": "general",
                                "brief": "chosen", "storage_mode": "local", "useful": 4, "timely": True,
                                "concrete": False, "redundant": False, "correct": "yes", "reason": "good", "lag": 1}
    # PB-170: per role numbers; a model outside the `model` type and rows of other roles are left out
    assert ev["call_usage"] == {
        "minutes": 42,
        "prep_req": 2, "prep_in": 9000, "prep_out": 1500, "prep_cr": 0, "prep_cw": 300, "prep_model": "sonnet-4.5",
        "classify_req": 2, "classify_in": 2200, "classify_out": 50, "classify_cr": 500, "classify_cw": 15,
        "classify_model": "haiku-4.5",
        "tips_req": 1, "tips_in": 3000, "tips_out": 120, "tips_cr": 2000, "tips_cw": 0, "tips_model": "sonnet-4.5",
        "picture_req": 1, "picture_in": 800, "picture_out": 60, "picture_cr": 0, "picture_cw": 0,
        "hedge_req": 1, "hedge_in": 3000, "hedge_out": 0, "hedge_cr": 0, "hedge_cw": 0, "hedge_model": "sonnet-4.5",
        "wrapup_req": 1, "wrapup_in": 4000, "wrapup_out": 700, "wrapup_cr": 0, "wrapup_cw": 0,
        "wrapup_model": "sonnet-4.5"}
    text = (an.queue_dir(data) / "open.jsonl").read_text(encoding="utf-8")
    assert "Mike" not in text and "Emily" not in text and "the words" not in text and "t1" not in text
    sent = json.loads(qp.read_text(encoding="utf-8"))["sent"]
    assert set(sent) == {"call_quality", "tip_scored", "call_usage"} and sent["tip_scored"] == 1
    # each once: a second sweep (by the live folder, CLI) queues nothing more
    assert an.main(["call", "--live", str(live)]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["queued"] == [] and again["files"] == 1


def test_call_quality_waits_for_final_and_usage_for_the_settle(data, tmp_path):
    md, qp, stem, live = _call(tmp_path)
    q = json.loads(qp.read_text(encoding="utf-8"))
    q.pop("judge")                                         # eligible, the judge not run yet: not final
    qp.write_text(json.dumps(q), encoding="utf-8", newline="")
    an.consent(data, True, {}, None, {}, NOW)
    assert an.call_events(data, md=md, now=NOW)["queued"] == []
    q["judge"] = {"state": "failed"}
    qp.write_text(json.dumps(q), encoding="utf-8", newline="")
    early = an.parse_iso("2026-12-21T10:50:00Z")      # 5 minutes after the call's end
    assert an.call_events(data, md=md, now=early)["queued"] == ["call_quality"]
    ev = {e["e"]: e["p"] for e in open_events(data)}
    assert ev["call_quality"]["judged"] is False and ev["call_quality"]["why"] == "failed"
    assert an.call_events(data, md=md, now=NOW)["queued"] == ["call_usage"]


def test_call_with_the_switch_off_is_closed_and_never_sent_later(data, tmp_path):
    md, qp, stem, live = _call(tmp_path)
    an.consent(data, False, {}, None, {}, NOW)
    r = an.call_events(data, md=md, ended={"minutes": 42, "tips": 1, "rated": 0, "recorded": False}, now=NOW)
    assert r["queued"] == [] and open_events(data) == []
    sent = json.loads(qp.read_text(encoding="utf-8"))["sent"]
    assert sent["tip_scored"] == 0 and "call_usage" in sent          # closed with the switch off
    an.consent(data, True, {}, None, {}, NOW)
    assert an.call_events(data, md=md, now=NOW + 60)["queued"] == []


def test_files_are_lf_and_have_no_em_dash():
    here = Path(__file__).resolve().parents[1]
    for p in (here / "livetips_m0" / "analytics.py", Path(__file__)):
        b = p.read_bytes()
        assert b"\r\n" not in b and "\u2014".encode() not in b


def test_cli_flush_takes_the_session_on_stdin(data, fake, monkeypatch, capsys):
    import io
    import sys

    def answer(p, b, h):
        if p == "/v1/auth/refresh":
            return 200, {"access_token": "pna_y", "refresh_token": "r-9"}
        return 202, {}
    srv = fake(answer)
    an.consent(data, True, {}, None, {}, NOW)
    assert an.main(["track", "--event", "sign_out", "--signed-in", "--org", "org-a"]) == 0
    assert json.loads(capsys.readouterr().out)["queued"] is True
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"session": {"refresh_token": "r-8"}}).encode())))
    assert an.main(["flush", "--api", srv.api, "--app-version", "0.25.0", "--line", "dev"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["sent"] == 1 and out["session"]["refresh_token"] == "r-9" and out["waiting"] == 0
    (req,) = srv.telemetry()
    assert req["path"] == "/v1/telemetry/events" and req["body"]["line"] == "dev"
    assert "r-8" not in json.dumps(out) and "pna_y" not in json.dumps(out)


def test_call_ended_takes_recorded_from_the_call_s_recording_when_the_shell_does_not_say(data, tmp_path):
    md, qp, stem, live = _call(tmp_path)
    meta = call_layout.recording_meta(md)
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text('{"parts": []}\n', encoding="utf-8", newline="")
    an.call_events(data, md=md, ended={"minutes": 30, "rated": 0}, now=NOW)
    ev = {e["e"]: e["p"] for e in open_events(data)}
    assert ev["call_ended"]["recorded"] is True and ev["call_ended"]["minutes"] == 30
