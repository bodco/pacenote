"""The AI side of the Windows client (livetips_m0.ai_setup): routes per job, what is connected, health, model lists."""
import io
import json
import os
import urllib.error

import pytest

from livetips_m0 import ai_setup as A


def facts(code=True, codex=False, models=(), state=None):
    clis = {"code": "C:/bin/claude.exe" if code else None, "code_signed_in": code,
            "codex": "C:/bin/codex.cmd" if codex else None, "codex_signed_in": codex}
    return clis, list(models), state or {}


def test_defaults_follow_the_mac_and_live_tips_never_go_local():
    s = A.normalize({})
    assert (s["prep"], s["tips"], s["after"], s["autoSwitch"]) == ("code", "api", "code", True)
    assert [e["route"] for e in s["chain"]] == A.DEFAULT_ORDER and all(e["on"] for e in s["chain"])
    assert A.normalize({"tips": "local"})["tips"] == "api"
    assert A.normalize({"prep": "nonsense"})["prep"] == "code"
    s = A.normalize({"chain": [{"route": "gemini", "on": False}, {"route": "gemini"}, {"route": "x"}], "localFallback": False})
    assert s["chain"][0] == {"route": "gemini", "on": False}
    assert {"route": "local", "on": False} in s["chain"] and len(s["chain"]) == 6


def test_a_job_moves_to_what_is_connected_and_a_new_account_takes_prep_and_after():
    s = A.normalize({"seen": []})
    out = A.adopt(s, {"api"})
    assert (out["prep"], out["tips"], out["after"]) == ("api", "api", "api")
    assert out["seen"] == ["api"]
    out2 = A.adopt(out, {"api", "codex"})          # the ChatGPT account just signed in
    assert (out2["prep"], out2["after"], out2["tips"]) == ("codex", "codex", "api")
    first_look = A.adopt(A.normalize({}), {"code", "api"})   # seen None: nothing adopted, nothing moved
    assert (first_look["prep"], first_look["tips"]) == ("code", "api")
    assert A.pick("tips", "code", {"local"}) == "code"      # tips never on the local model: the choice stays


def test_a_rejected_key_is_not_connected():
    env = {"CLAUDE_API": "k", "OPENAI_API_KEY": "", "GEMINI_API_KEY": "g"}
    clis, models, _ = facts(code=False)
    state = {"api": {"down": True, "reason": "auth", "rejected": 401}}
    assert A.connected(env, clis, models, state) == {"gemini"}
    assert A.connected(env, clis, ["gemma4:26b"], {}) == {"api", "gemini", "local"}


def test_the_job_environment_and_the_sidecar_block_carry_no_key():
    s = A.normalize({"prep": "openai", "openaiPrep": "gpt-6-astra", "geminiFallback": True, "autoSwitch": False})
    e = A.job_env(s, "prep", [])
    assert e["LT_AI_ROUTE"] == "openai" and e["LT_OPENAI_MODEL"] == "gpt-6-astra" and e["LT_AI_AUTO"] == "0"
    assert json.loads(e["LT_AI_CHAIN"]) == ["code", "codex", "api", "openai", "gemini"]   # no local model downloaded
    assert e["LT_GEMINI_FALLBACK"] == "1" and e["LT_LOCAL_FALLBACK"] == "1"
    assert A.job_env(s, "tips", ["m"])["LT_LOCAL_FALLBACK"] == "0"
    assert A.job_env(s, "ask", [])["LT_AI_ROUTE"] == s["after"]
    b = A.sidecar_block(s, [], "S", "C:/bin/claude.exe")
    assert b["routes"] == {"prep": "openai", "tips": "api", "after": "code"} and b["openai_models"]["prep"] == "gpt-6-astra"
    assert not any("KEY" in k or "API" == k for k in e)


def test_health_names_a_rejected_key_no_credit_and_a_job_without_ai():
    s = A.normalize({})
    ok = A.health(s, {"code", "api"}, {})
    assert ok == {"level": "ok", "items": []}
    h = A.health(s, {"code", "api"}, {"api": {"down": True, "reason": "auth", "rejected": 401}})
    assert h["level"] == "bad" and h["items"][0]["reason"] == "key_rejected"
    h = A.health(s, {"code"}, {"code": {"down": True, "reason": "credit"}})
    assert h["level"] == "bad" and h["items"][0]["reason"] == "no_credit"
    h = A.health(s, {"code", "api"}, {"gemini": {"down": True, "reason": "limit", "until": 9e12}})
    assert h["level"] == "warn" and h["items"][0]["used"] is False
    gone = A.health(s, {"code", "api"}, {"code": {"down": True, "reason": "limit", "until": 1}}, now=10)
    assert gone["level"] == "ok"
    h = A.health(s, set(), {})
    assert h["level"] == "bad" and {i["job"] for i in h["items"]} == {"prep", "tips", "after"}
    assert A.health(s, {"local"}, {})["items"][0]["job"] == "tips"


def test_the_model_lists_keep_text_models_newest_first():
    g = {"models": [{"name": "models/gemini-4-argon", "displayName": "Gemini 4 Argon", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-3.8-flash-image", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/text-embedding", "supportedGenerationMethods": ["embedContent"]}], "nextPageToken": "p2"}
    entries, nxt = A.parse("gemini", g)
    assert [e["id"] for e in A.ordered(entries)] == ["gemini-4-argon", "gemini-3.5-flash-lite"] and nxt == "p2"
    assert entries[0]["label"].startswith("Gemini 4 Argon \u00b7") and entries[0]["known"]
    o = {"data": [{"id": "gpt-6-luna", "created": 5}, {"id": "gpt-6-luna-2026-11-04", "created": 6}, {"id": "gpt-7-nova", "created": 9},
                  {"id": "whisper-2"}, {"id": "gpt-6-realtime", "created": 7}]}
    ids = [e["id"] for e in A.ordered(A.parse("openai", o)[0])]
    assert ids == ["gpt-7-nova", "gpt-6-luna"]
    assert A.parse("openai", o)[0][1]["known"] is False      # no price yet: listed, counted as nothing
    c = {"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "created_at": "2026-10-01T00:00:00Z"},
                  {"id": "claude-instant-1"}], "has_more": True, "last_id": "claude-opus-5-5"}
    entries, nxt = A.parse("claude", c)
    assert [e["id"] for e in entries] == ["claude-opus-5-5"] and nxt == "claude-opus-5-5" and entries[0]["created"] > 0
    assert A.version("gpt-6.1-sol") == 6.1 and A.version("claude-opus-5-5") == 5.5 and A.version("gemini-4-argon") == 4
    lst = A.choices("openai", [], "gpt-old")
    assert lst[-1]["id"] == "gpt-old" and len(lst) == 6


def test_the_catalog_uses_a_fresh_cache_the_provider_or_the_builtin_list(tmp_path):
    calls = []

    def get(url, headers, timeout=15.0):
        calls.append((url, headers))
        return {"data": [{"id": "gpt-7-nova", "created": 9}]}

    out = A.catalog(tmp_path, "openai", "", now=100)
    assert out["source"] == "builtin" and not calls
    out = A.catalog(tmp_path, "openai", "sk-test", now=100, get=get)
    assert out["source"] == "live" and out["entries"][0]["id"] == "gpt-7-nova"
    assert calls[0][1] == {"Authorization": "Bearer sk-test"} and "sk-test" not in calls[0][0]
    assert "sk-test" not in A.cache_path(tmp_path, "openai").read_text(encoding="utf-8")
    assert A.catalog(tmp_path, "openai", "sk-test", now=200, get=get)["source"] == "cache" and len(calls) == 1

    def fail(url, headers, timeout=15.0):
        raise urllib.error.HTTPError(url, 401, "no", {}, io.BytesIO(b""))

    out = A.catalog(tmp_path, "openai", "sk-test", force=True, now=300, get=fail)
    assert out["source"] == "cache" and out["error"] == "401"


def test_set_status_and_plan_through_run(tmp_path, monkeypatch):
    clis, models, state = facts(code=True, codex=True, models=["gemma4:26b"])
    monkeypatch.setattr(A, "facts", lambda data, env=None: (clis, models, state, str(data / "state" / "ai-state.json")))
    env = {"CLAUDE_API": "k-secret", "GEMINI_API_KEY": ""}
    out = A.run({"op": "set", "patch": {"prep": "codex", "tips": "local", "geminiFallback": True, "nonsense": 1}}, tmp_path, env)
    assert out["settings"]["prep"] == "codex" and out["settings"]["tips"] == "api" and out["settings"]["geminiFallback"]
    assert "nonsense" not in out["settings"]
    ways = {w["route"]: w for w in out["ways"]}
    assert ways["api"]["has_key"] and ways["api"]["connected"] and not ways["gemini"]["has_key"]
    assert ways["codex"]["installed"] and ways["code"]["signed_in"] and ways["local"]["models"] == ["gemma4:26b"]
    text = json.dumps(out) + (tmp_path / "state" / "ai-plan.json").read_text(encoding="utf-8")
    assert "k-secret" not in text, "a key never leaves the environment"
    plan = json.loads((tmp_path / "state" / "ai-plan.json").read_text(encoding="utf-8"))
    assert plan["jobs"]["prep"]["LT_AI_ROUTE"] == "codex" and "local" in json.loads(plan["jobs"]["prep"]["LT_AI_CHAIN"])
    assert plan["clis"]["codex"] == "C:/bin/codex.cmd"
    assert A.run({"op": "catalog", "provider": "nope"}, tmp_path, env)["ok"] is False
    cat = A.run({"op": "catalog", "provider": "gemini"}, tmp_path, env)
    assert cat["source"] == "builtin" and {"gemini-3.8-flash", "gemini-3.5-flash-lite"} <= {e["id"] for e in cat["entries"]}
    assert A.run({"op": "ping", "route": "nope"}, tmp_path, env)["ok"] is False


def test_ping_reports_the_state_the_check_left(tmp_path):
    from livetips_m0 import routing
    sp = str(tmp_path / "state" / "ai-state.json")

    def run(route):
        routing.RouteState(sp).mark_down(route, "credit", error="credit balance is too low")
        return 0

    out = A.ping("api", tmp_path, run=run)
    assert out == {"ok": True, "route": "api", "answered": False, "down": True, "reason": "credit"}


def test_sign_in_files_are_only_looked_at(tmp_path):
    assert A.claude_signed_in(str(tmp_path)) is False
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / ".credentials.json").write_text("{}", encoding="utf-8")
    assert A.claude_signed_in(str(tmp_path)) is True
    assert A.codex_signed_in(None, str(tmp_path)) is None
    (tmp_path / "auth.json").write_text("{}", encoding="utf-8")
    assert A.codex_signed_in("codex", str(tmp_path)) is True


@pytest.mark.skipif(not os.environ.get("PN_LIVE_PROVIDERS"), reason="real provider lists only on request (PN_LIVE_PROVIDERS=1)")
def test_real_provider_lists_with_the_owners_keys(tmp_path):
    """PN_LIVE_PROVIDERS=1 with the keys in the environment by name (from the owner's secrets file, never printed)."""
    for provider, var in (("claude", "CLAUDE_API"), ("openai", "OPENAI_API_KEY"), ("gemini", "GEMINI_API_KEY")):
        key = os.environ.get(var, "")
        if not key:
            continue
        out = A.catalog(tmp_path, provider, key, force=True)
        assert out["source"] == "live" and out["entries"], provider


def _ledger(tmp_path, rows):
    p = tmp_path / "state" / "spend-ledger.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    import time as _t
    month = _t.strftime("%Y-%m")
    p.write_text("".join(json.dumps({"at": at.replace("M", month), "route": r, "usd": u}) + "\n" for at, r, u in rows), encoding="utf-8")


def _budgets(tmp_path, **pb):
    (tmp_path / "settings.json").write_text(json.dumps({"providerBudgets": pb}), encoding="utf-8")


def test_spending_levels_follow_the_mac():
    b = {"monthlyUSD": 10.0, "alertPercent": 80.0}
    assert [A.spend_level(x, b) for x in (7.9, 8.0, 10.0)] == ["ok", "alert", "capped"]
    assert A.spend_level(99, {"monthlyUSD": 0.0, "alertPercent": 80.0}) == "ok"
    assert A.caps({"claude": {"monthlyUSD": 5.0}, "openai": {"monthlyUSD": 0.0}}) == {"claude": 5.0}


def test_spending_rows_alerts_once_a_month_and_the_limit_reaches_every_child(tmp_path):
    _budgets(tmp_path, claude={"monthlyUSD": 10, "alertPercent": 50}, openai={"monthlyUSD": 2})
    _ledger(tmp_path, [("M-03T10:00:00", "api", 6.0), ("2001-01-01T00:00:00", "api", 50.0), ("M-04T10:00:00", "openai", 2.5),
                       ("M-04T11:00:00", "code", 3.0)])
    env = {"CLAUDE_API": "k", "OPENAI_API_KEY": "o"}
    rows = {r["provider"]: r for r in A.spending(tmp_path, env)}
    assert set(rows) == {"claude", "openai"}, "only the providers with a key"
    assert (rows["claude"]["spent"], rows["claude"]["level"]) == (6.0, "alert")
    assert rows["openai"]["level"] == "capped"
    first = A.due_alerts(tmp_path, env, month="2099-01")
    assert {(a["provider"], a["level"]) for a in first} == {("claude", "alert"), ("openai", "capped")}
    assert A.due_alerts(tmp_path, env, month="2099-01") == [], "once a month per level"
    h = A.health(A.normalize({"tips": "openai"}), {"code", "openai", "api"}, {}, spend=list(rows.values()))
    assert h["level"] == "bad" and {i["reason"] for i in h["items"]} == {"spend_alert", "spend_capped"}
    e = A.job_env(A.normalize({}), "prep", [], A.caps(A.budgets(tmp_path)))
    assert json.loads(e["LT_PROVIDER_CAPS"]) == {"claude": 10.0, "openai": 2.0}
    assert "LT_PROVIDER_CAPS" not in A.job_env(A.normalize({}), "prep", [], {})


def test_the_engine_gets_the_provider_caps_from_settings(tmp_path, monkeypatch):
    from livetips_m0 import app_settings
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    _budgets(tmp_path, gemini={"monthlyUSD": 3, "alertPercent": 90}, claude={"monthlyUSD": -1})
    side = app_settings.sidecar()
    assert side["provider_caps"] == {"gemini": 3.0}
    st, rejected = app_settings.set_values({"providerBudgets": {"claude": {"monthlyUSD": 25}}})
    assert st["providerBudgets"]["claude"]["monthlyUSD"] == 25 and st["providerBudgets"]["gemini"]["monthlyUSD"] == 3
    assert app_settings.set_values({"providerBudgets": {"openai": {"alertPercent": 0}}})[1] == ["providerBudgets.openai.alertPercent"]
