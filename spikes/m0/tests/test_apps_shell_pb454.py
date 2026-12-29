"""PB-454 (parity H23): Ask your computer on Windows. livetips_m0.apps_shell holds the Mac's rules (AppsSettings,
AppsTokens, AppsLinkService.aiAnswer) for the Windows shell: these tests pin them against the Mac's shared fixture
(Fixtures/pb385_link_answers.json), make a token on a fake server with an executor made here, and run one ask end to
end on a Windows executor with canaries, then look for them in every file and log line."""
import base64
import json
import logging
import os
import time
from pathlib import Path

import pytest

import test_apps_link_pb162 as T
from livetips_m0 import apps_crypto as ac
from livetips_m0 import apps_link as L
from livetips_m0 import apps_rules
from livetips_m0 import apps_shell as A
from livetips_m0 import routing as R

FIX = json.loads((Path(__file__).resolve().parents[3] / "Fixtures" / "pb385_link_answers.json").read_text(encoding="utf-8"))


def case(need):
    return next(c["answer"] for c in FIX["cases"] if c["need"] == need)


# --- the settings ----------------------------------------------------------------------------------------------------

def test_everything_is_off_by_default_and_a_damaged_file_reads_as_off(tmp_path):
    s = A.read(tmp_path)
    assert s == {"enabled": False, "explanationSeen": False, "planRoutes": {"code": False, "codex": False},
                 "appsMayUseKeys": False, "tokens": {}}
    (tmp_path / "state").mkdir()
    A.path_of(tmp_path).write_text("{not json", encoding="utf-8")
    assert A.read(tmp_path) == s
    assert A.decode([1, 2]) == s


def test_the_pipe_answers_are_the_macs_for_the_fixture_settings():
    s = A.decode(FIX["stores"]["settings"])
    assert {"plan_switches": A.plan_switches_answer(s)} == case({"need": "plan_switches"})
    assert {"token": A.token_answer(s, "tok_mike")} == case({"need": "token", "token_id": "tok_mike"})
    assert {"token": A.token_answer(s, "tok_emily")} == case({"need": "token", "token_id": "tok_emily"})


def test_token_settings_are_normalized_as_the_mac_does():
    assert A.normalized_token({"routes": ["local", "api", "code", "local", "nope"], "appCeiling": 0}) == \
        {"routes": ["code", "local"], "appCeiling": 0.0}                   # a key route needs a ceiling
    assert A.normalized_token({"routes": ["api", "local"], "appCeiling": 12.346}) == {"routes": ["api", "local"], "appCeiling": 12.35}
    assert A.normalized_token({"routes": ["api"], "appCeiling": float("inf")})["appCeiling"] == 0.0
    assert A.normalized_token({"routes": ["api"], "appCeiling": True})["routes"] == []


def test_changes_from_the_screen_and_no_gemini_plan_switch(tmp_path):
    s = A.default_state()
    s = A.changed(s, {"what": "plan", "route": "gemini", "on": True})
    assert "gemini" not in s["planRoutes"]
    s = A.changed(s, {"what": "add_token", "id": "tok_mike"})
    assert s["tokens"]["tok_mike"] == {"routes": ["local"], "appCeiling": 0.0}       # the local model, no money
    s = A.changed(s, {"what": "token", "id": "tok_mike", "routes": ["api", "local"], "appCeiling": 5})
    s = A.changed(s, {"what": "add_token", "id": "tok_emily"})
    s = A.changed(s, {"what": "prune", "keep": ["tok_mike"]})
    s = A.changed(s, {"what": "enabled", "on": True})
    s = A.changed(s, {"what": "keys", "on": True})
    s = A.changed(s, {"what": "explained"})
    assert s["tokens"] == {"tok_mike": {"routes": ["api", "local"], "appCeiling": 5.0}}
    assert s["enabled"] and s["appsMayUseKeys"] and s["explanationSeen"]
    A.write(tmp_path, s)
    assert A.read(tmp_path) == s
    assert b"\r\n" not in A.path_of(tmp_path).read_bytes()


def test_plan_routes_are_not_offered_on_this_computer():
    """11.2 and rules/apps.yaml: a plan route runs only on the person's Mac; on Windows the switches stay unavailable,
    whatever the file says."""
    rel = A.release_values()
    assert rel == {"code": True, "codex": True}
    s = A.changed(A.default_state(), {"what": "plan", "route": "code", "on": True})
    assert A.plan_route_state(s, "code", rel) == "unavailable"
    assert A.plan_route_state(s, "code", rel, platform="macos") == "on"
    assert A.plan_route_state(s, "codex", rel, platform="macos") == "off"
    assert not apps_rules.plan_account_offered(apps_rules.load(), "code", {"code": True}, A.PLATFORM)


def test_the_asks_of_the_last_24_hours_without_any_text():
    now = 1_800_000_000.0
    lines = [
        {"event": "started", "ask_id": "a1", "token": "tok_mike", "at": now - 60},
        {"event": "call", "ask_id": "a1", "route": "local"},
        {"event": "call", "ask_id": "a1", "route": "api"},
        {"event": "finished", "ask_id": "a1", "route": "api", "status": "answered", "billed": True,
         "usage": {"input_tokens": 40, "output_tokens": 12, "cost_usd": 0.01},
         "attempts": [{"route": "local"}, {"route": "api"}]},
        {"event": "started", "ask_id": "a2", "token": "tok_mike", "at": now - 30},
        {"event": "call", "ask_id": "a2", "route": "local"},
        {"event": "started", "ask_id": "old", "token": "tok_mike", "at": now - 90000},
    ]
    text = "\n".join(json.dumps(x) for x in lines) + "\n{half"
    rows = A.ask_rows(text, now)
    assert [r["ask_id"] for r in rows] == ["a2", "a1"]
    assert rows[0]["status"] == "unfinished" and rows[0]["route"] == "local"
    assert rows[1]["switched"] and rows[1]["billed"] and rows[1]["input_tokens"] == 40 and rows[1]["cost_usd"] == 0.01


# --- the executor's keys and the token ---------------------------------------------------------------------------------

class FakeApi:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def call(self, method, path, body=None):
        self.calls.append((method, path, json.loads(body) if body else None))
        return self.answers.get((method, path), (500, b"{}"))


def _decode(s):
    assert s.startswith(A.STRING_PREFIX)
    raw = s[len(A.STRING_PREFIX):]
    o = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    assert set(o) == {"token_id", "executor_id", "secret", "enc_pk", "sign_pk"}
    return {k: (base64.urlsafe_b64decode(v + "=" * (-len(v) % 4)) if k in ("secret", "enc_pk", "sign_pk") else v)
            for k, v in o.items()}


def test_a_token_is_made_with_the_hash_of_its_bearer_and_its_string_holds_the_executors_public_keys():
    rec = A.new_executor()
    me = A.identity(rec)
    assert me and me["executor_id"].startswith("ex_") and len(me["enc_pk"]) == 32 and len(me["sign_pk"]) == 32
    api = FakeApi({("POST", "/v1/ai/tokens"): (201, b'{"id": "tok_mike"}')})
    secret = os.urandom(32)
    out = A.server_step(api, {"op": "create", "name": "  Mike's phone ", "executor": rec}, secret=lambda: secret)
    assert out["ok"] and out["token_id"] == "tok_mike"
    bearer, request_key = ac.split_token_secret(secret)
    method, path, body = api.calls[0]
    assert body == {"name": "Mike's phone", "scopes": ["ai:ask", "ai:read"], "executor_id": me["executor_id"],
                    "bearer_hash": A.bearer_hash(bearer)}
    assert len(body["bearer_hash"]) == 64 and bearer.hex() not in json.dumps(body)
    assert base64.b64decode(out["request_key"]) == request_key
    f = _decode(out["token_string"])
    assert f == {"token_id": "tok_mike", "executor_id": me["executor_id"], "secret": secret, "enc_pk": me["enc_pk"],
                 "sign_pk": me["sign_pk"]}
    # the seal to the string's key opens with the record's private key: the executor can read what the app sends
    sealed = ac.seal(b"hello", f["enc_pk"], "ask", "tok_mike", me["executor_id"])
    assert ac.open_sealed(sealed, base64.b64decode(rec["encKey"]), "ask", "tok_mike", me["executor_id"]) == b"hello"


def test_a_refused_create_and_a_bad_name_say_why_without_any_key():
    rec = A.new_executor()
    api = FakeApi({("POST", "/v1/ai/tokens"): (403, b'{"type": "consent_off", "detail": "x"}')})
    out = A.server_step(api, {"op": "create", "name": "Emily", "executor": rec})
    assert out == {"ok": False, "error": "server", "code": 403, "type": "consent_off"}
    assert A.server_step(api, {"op": "create", "name": " ", "executor": rec})["error"] == "bad_name"
    assert A.server_step(api, {"op": "create", "name": "x" * 81, "executor": rec})["error"] == "bad_name"
    assert A.server_step(api, {"op": "create", "name": "Emily", "executor": {"executorID": "ex_1"}})["error"] == "vault"


def test_revoke_takes_a_gone_token_as_done_and_consent_reads_the_organization():
    api = FakeApi({("DELETE", "/v1/ai/tokens/tok%2F1"): (404, b""), ("GET", "/v1/ai/consent"): (200, b'{"enabled": true}'),
                   ("PUT", "/v1/ai/consent"): (204, b""),
                   ("GET", "/v1/ai/tokens"): (200, b'{"items": [{"id": "tok_mike", "name": "Mike", "executor_id": "ex_1", "bearer_hash": "h"}, {"name": "no id"}]}')})
    assert A.server_step(api, {"op": "revoke", "token_id": "tok/1"}) == {"ok": True}
    assert A.server_step(api, {"op": "consent"}) == {"ok": True, "enabled": True, "allowed_by_organization": True}
    assert A.server_step(api, {"op": "set_consent", "enabled": False}) == {"ok": True}
    assert api.calls[-1] == ("PUT", "/v1/ai/consent", {"enabled": False})
    items = A.server_step(api, {"op": "tokens"})["items"]
    assert items == [{"id": "tok_mike", "name": "Mike", "executor_id": "ex_1", "created_at": None, "last_used_at": None}]


def test_the_ai_answer_comes_from_settings_ai_and_names_no_key(tmp_path):
    (tmp_path / "state").mkdir()
    plan = {"connected": ["code", "api", "openai", "local"],
            "sidecar": {"routes": {"prep": "local", "tips": "api", "after": "code"}, "chain": ["code", "api", "local"], "auto": True}}
    (tmp_path / "state" / "ai-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (tmp_path / "settings.json").write_text(json.dumps({"providerBudgets": {"claude": {"monthlyUSD": 20, "alertPercent": 80}}}), encoding="utf-8")
    a = A.ai_answer(tmp_path)
    assert set(a) == set(FIX["stores"]["ai"])                          # the Mac's shape
    assert a["chosen_ask"] == "local" and a["chain"] == ["code", "api", "local"]
    assert a["connected"] == ["api", "code", "local"]                  # never openai or gemini: the link has no keys
    assert a["cfg"]["api_key_env"] == "CLAUDE_API" and a["cfg"]["provider_caps"] == {"claude": 20.0}
    assert a["caps"] == {"claude": {"monthly_usd": 20.0, "alert_percent": 80.0}}
    assert "sk-ant" not in json.dumps(a)


# --- one ask on a Windows executor, end to end, with canaries ------------------------------------------------------------

class WinHost(T.FakeHost):
    """The link's host as the Windows shell answers it: the executor and the token made by apps_shell."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path, chain=("local", "code"), chosen="local")
        self.platform = A.PLATFORM
        rec = A.new_executor(lambda: "ex_01")
        self.rec = rec
        self.enc_sk, self.sign_seed = base64.b64decode(rec["encKey"]), base64.b64decode(rec["signSeed"])
        me = A.identity(rec)
        self.enc_pk, self.sign_pk = me["enc_pk"], me["sign_pk"]
        made = A.server_step(FakeApi({("POST", "/v1/ai/tokens"): (201, b'{"id": "tok_01"}')}),
                             {"op": "create", "name": "Mike", "executor": rec}, secret=lambda: self.secrets["tok_01"])
        self.token_string = made["token_string"]
        self.keys = {"tok_01": ac.split_token_secret(self.secrets["tok_01"])}
        assert base64.b64decode(made["request_key"]) == self.keys["tok_01"][1]
        s = A.changed(A.changed(A.default_state(), {"what": "add_token", "id": "tok_01"}), {"what": "plan", "route": "code", "on": True})
        self.tok = A.token_answer(s, "tok_01")
        self.switches = A.plan_switches_answer(s)


def test_one_ask_on_a_windows_executor_answers_and_leaves_no_text_or_key_in_a_file_or_a_log(tmp_path, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    host = WinHost(tmp_path)
    r = T.Running(tmp_path, host=host)
    try:
        rid, sk = r.ask()
        out = T.open_reply(r.fake.reply(), sk)
        assert out["status"] == "answered" and out["answer"]["text"] == T.CANARY_A and out["route"]["used"] == "local"
        assert out["executor"]["platform"] == "windows"
        plan = {x["route"]: x for x in out["limits"]["routes"]}
        assert plan["code"]["state"] == "not_offered" and plan["local"]["state"] == "ok"     # the switch is on, the platform says no
        assert T.until(lambda: "reply sent (status 200)" in caplog.text)
    finally:
        r.close()
    seen = caplog.text + "".join(capsys.readouterr())
    canaries = [T.CANARY_Q, T.CANARY_A, T.ACCESS, host.token_string, host.rec["encKey"], host.rec["signSeed"],
                T.b64(host.secrets["tok_01"]), T.b64(host.keys["tok_01"][0]), T.b64(host.keys["tok_01"][1]),
                host.keys["tok_01"][0].hex()]
    files = b"".join(p.read_bytes() for p in Path(tmp_path).rglob("*") if p.is_file())
    for c in canaries:
        assert c not in seen
        assert c.encode() not in files
