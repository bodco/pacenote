"""PB-162 T12 (docs/specs/PB-162-ai-routes-v1.md 6.1, 6.2, 9, 11.2, 13 AC2 and AC4): limits as data. The routes object of
GET /v1/ai/routes built from RouteState, state/ai-accounts.json and the spend book, on the shared fixtures
(Fixtures/pb162_routes_fixtures.json, CoreChecks appsRoutesPB162 reads the same file), and its Ed25519 signature over
the exact body bytes."""
import base64
import copy
import json
import struct
import time
from pathlib import Path

import pytest

from livetips_m0 import apps_ask as A
from livetips_m0 import apps_crypto as C
from livetips_m0 import apps_routes as AR
from livetips_m0 import routing as R

FIX = json.loads((Path(__file__).resolve().parents[3] / "Fixtures" / "pb162_routes_fixtures.json").read_text(encoding="utf-8"))
CASES = {c["name"]: c for c in FIX["cases"]}
ROUTE_KEYS = {"route", "kind", "connected", "usable", "state", "reason", "retry_at", "windows", "cap", "app_ceiling",
              "model", "rejected_status"}
STATES = {"ok", "alert", "capped", "out", "not_connected", "key_rejected", "not_offered"}
REASONS = {None, "auth", "limit", "credit", "quota", "no_key", "missing", "rejected", "unsupported_platform",
           "provider_terms"}


def _has_tz_database() -> bool:
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo("America/New_York")
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.parametrize("case", FIX["cases"], ids=lambda c: c["name"])
def test_routes_object_matches_the_fixture(case):
    if case["input"].get("tz") and not _has_tz_database():
        pytest.skip("no IANA time zone database (on Windows: pip install tzdata)")
    assert AR.build(copy.deepcopy(case["input"])) == case["expected"]


@pytest.mark.parametrize("case", FIX["cases"], ids=lambda c: c["name"])
def test_routes_object_has_the_fixed_shape_and_known_words(case):
    out = AR.build(copy.deepcopy(case["input"]))
    assert set(out) == {"as_of", "executor", "chain", "chosen", "routes"}
    assert sorted(r["route"] for r in out["routes"]) == sorted(R.ROUTES)
    for r in out["routes"]:
        assert set(r) == ROUTE_KEYS
        assert r["state"] in STATES and r["reason"] in REASONS
        if r["route"] in AR.KEY:                      # a key route always carries the token's ceiling, never null
            assert set(r["app_ceiling"]) == {"monthly_usd", "spent_usd", "reserved_usd", "left_usd"}
            assert r["usable"] == (r["state"] in ("ok", "alert") and r["app_ceiling"]["left_usd"] > 0)
        else:
            assert r["app_ceiling"] is None and r["usable"] == (r["state"] in ("ok", "alert"))
        if r["state"] == "not_offered":
            assert r["reason"] == "provider_terms" and r["windows"] == [] and r["route"] in ("code", "codex")


def test_nothing_but_numbers_and_words_leaves():
    """6.1: never a key, an account's email, a ledger line or any text, even when the state files hold them."""
    for case in FIX["cases"]:
        body = json.dumps(AR.build(copy.deepcopy(case["input"])))
        for canary in FIX["canaries"]:
            assert canary not in body


def test_no_gemini_plan_route_and_switch_off_by_default():
    """11.2: Gemini is a key route only; with no switch the plan routes are not_offered."""
    inp = copy.deepcopy(CASES["spec_example_6_1"]["input"])
    inp["switches"] = {}
    inp["connected"] = list(R.ROUTES)
    by = {r["route"]: r for r in AR.build(inp)["routes"]}
    assert by["code"]["state"] == by["codex"]["state"] == "not_offered"
    assert by["code"]["connected"] is True and by["code"]["windows"] == []
    assert by["gemini"]["kind"] == "api_key" and by["gemini"]["state"] != "not_offered"


def test_a_cap_given_as_a_bare_number_is_a_limit_not_none():
    """The engine's provider_caps form {"claude": 50} (no alert share) is a limit, never shown as no limit."""
    inp = copy.deepcopy(CASES["month_end_local_month_is_ahead_of_utc"]["input"])
    inp["caps"] = {"claude": 20}
    inp["spend"] = {"claude": {"spent_usd": 19.0, "reserved_usd": 0.0}}
    api = AR.build(inp)["routes"][0]
    assert api["route"] == "api" and api["cap"]["monthly_usd"] == 20.0 and api["cap"]["alert_percent"] is None
    assert api["state"] == "ok" and api["cap"]["left_usd"] == 1.0
    inp["spend"]["claude"]["spent_usd"] = 20.0
    assert AR.build(inp)["routes"][0]["state"] == "capped"


def test_windows_executor_plan_routes_follow_the_gate():
    """Section 9 and 11.2: off the Mac a connected plan route is not_offered (as AskGate says provider_terms), one
    that is not connected is unsupported_platform."""
    by = {r["route"]: r for r in AR.build(copy.deepcopy(CASES["windows_executor_unsupported_platform"]["input"]))["routes"]}
    assert (by["code"]["state"], by["code"]["reason"]) == ("not_connected", "unsupported_platform")
    assert (by["codex"]["state"], by["codex"]["reason"], by["codex"]["connected"]) == ("not_offered", "provider_terms", True)


@pytest.mark.skipif(not _has_tz_database(), reason="no IANA time zone database (on Windows: pip install tzdata)")
def test_month_end_is_the_first_instant_of_the_next_local_month():
    kyiv_dec = 1796292930                                       # 2026-12-03T10:15:30Z
    assert AR.iso(AR.month_end(kyiv_dec, "Europe/Kyiv")) == "2026-12-31T22:00:00Z"
    assert AR.iso(AR.month_end(1804680000, "Europe/Kyiv")) == "2027-03-31T21:00:00Z"     # summer time from 28.03
    assert AR.iso(AR.month_end(1804680000, "America/New_York")) == "2027-04-01T04:00:00Z"
    assert AR.iso(AR.month_end(1798756200, "Europe/Kyiv")) == "2027-01-31T22:00:00Z"     # already January locally


# --- the signature (6.1, 8.1, 8.3) ------------------------------------------------------------------------------------

def _lp(b: bytes) -> bytes:
    return struct.pack(">I", len(b)) + b


def test_signing_message_is_label_and_length_prefixed_fields():
    s = FIX["signing"]
    body = s["body"].encode("utf-8")
    want = b"pacenote/v1/ai/routes" + _lp(s["token_id"].encode()) + _lp(s["executor_id"].encode()) + _lp(body)
    assert AR.signing_message(s["token_id"], s["executor_id"], body) == want


def test_fixture_signature_verifies_and_is_reproduced():
    s = FIX["signing"]
    seed, pub = bytes.fromhex(s["seed_hex"]), bytes.fromhex(s["public_hex"])
    assert C.signing_public_key(seed) == pub
    wire = {"token_id": s["token_id"], "executor_id": s["executor_id"], "body": s["body"], "signature": s["signature"]}
    assert AR.verify_routes(wire, pub, s["token_id"], s["executor_id"]) == json.loads(s["body"])
    # Ed25519 of pyca is deterministic (RFC 8032): signing the same body again gives the fixture's signature
    again = AR.sign_routes(json.loads(s["body"]), seed, s["token_id"], body=s["body"].encode("utf-8"))
    assert again == wire


@pytest.mark.parametrize("what", ["body", "token_id", "executor_id", "signature", "key"])
def test_a_changed_byte_or_another_token_or_executor_fails(what):
    s = FIX["signing"]
    pub = bytes.fromhex(s["public_hex"])
    wire = {"token_id": s["token_id"], "executor_id": s["executor_id"], "body": s["body"], "signature": s["signature"]}
    token, executor = s["token_id"], s["executor_id"]
    if what == "body":
        wire["body"] = wire["body"].replace("8.4", "9.4", 1)
    elif what == "token_id":
        token = wire["token_id"] = "tok_02"
    elif what == "executor_id":
        executor = wire["executor_id"] = "ex_02"
    elif what == "signature":
        sig = bytearray(base64.b64decode(wire["signature"]))
        sig[0] ^= 1
        wire["signature"] = base64.b64encode(bytes(sig)).decode()
    else:
        pub = C.signing_public_key(bytes(32))
    assert AR.verify_routes(wire, pub, token, executor) is None


def test_the_body_must_name_the_executor_it_is_signed_for():
    """A body signed by ex_01's key but claiming ex_02 inside is refused even with a valid signature."""
    s = FIX["signing"]
    seed = bytes.fromhex(s["seed_hex"])
    obj = json.loads(s["body"])
    obj["executor"]["id"] = "ex_02"
    body = AR.body_bytes(obj)
    sig = C.sign(seed, b"pacenote/v1/ai/routes" + _lp(s["token_id"].encode()) + _lp(s["executor_id"].encode()) + _lp(body))
    wire = {"token_id": s["token_id"], "executor_id": s["executor_id"], "body": body.decode("utf-8"),
            "signature": base64.b64encode(sig).decode()}
    assert AR.verify_routes(wire, bytes.fromhex(s["public_hex"]), s["token_id"], s["executor_id"]) is None


def test_sign_routes_round_trips_a_built_object():
    s = FIX["signing"]
    seed = bytes.fromhex(s["seed_hex"])
    obj = AR.build(copy.deepcopy(CASES["outs_retry_at_rejected_and_past_until"]["input"]))
    wire = AR.sign_routes(obj, seed, "tok_01")
    assert set(wire) == {"token_id", "executor_id", "body", "signature"} and wire["executor_id"] == "ex_01"
    assert AR.verify_routes(wire, C.signing_public_key(seed), "tok_01", "ex_01") == obj


# --- from the state files ---------------------------------------------------------------------------------------------

def test_snapshot_reads_route_state_accounts_and_the_spend_book(tmp_path):
    now = time.time()
    month = time.strftime("%Y-%m")
    (tmp_path / "ai-routes.json").write_text(json.dumps({
        "codex": {"down": True, "reason": "auth", "since": now - 60, "checked": now - 60, "error": "canary-sk-ant-x"}}),
        encoding="utf-8")
    (tmp_path / "ai-accounts.json").write_text(json.dumps({
        "code": {"at": now - 30, "limited": False, "email": "mike@example.com",
                 "windows": [{"name": "five_hour", "used_percent": 96.0, "resets_at": now + 3600}]}}), encoding="utf-8")
    rows = [{"at": month + "-02T10:00:00+0200", "job": "prep", "route": "api", "usd": 30.0},
            {"at": month + "-02T11:00:00+0200", "job": "ask", "token": "tok_01", "route": "api", "usd": 2.0},
            {"at": "1999-01-02T11:00:00+0200", "job": "ask", "token": "tok_01", "route": "api", "usd": 500.0}]
    (tmp_path / "spend-ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (tmp_path / "ai-reservations.json").write_text(json.dumps({"reservations": [
        {"id": "h1", "route": "api", "provider": "claude", "token": "tok_01", "usd": 0.5, "month": month}]}),
        encoding="utf-8")
    out = AR.snapshot(str(tmp_path), now=now, tz="Europe/Kyiv", executor={"id": "ex_01", "platform": "macos", "busy": None},
                      chain=list(R.CHAIN_DEFAULT), chosen_ask="code", connected=["code", "codex", "api", "local"],
                      local_model="gemma4:26b", caps={"claude": {"monthly_usd": 40, "alert_percent": 80}},
                      token_id="tok_01", app_ceiling=5.0, release={"code": True, "codex": True},
                      switches={"code": True, "codex": True})
    by = {r["route"]: r for r in out["routes"]}
    assert by["code"]["state"] == "alert" and by["code"]["windows"][0]["used_percent"] == 96.0
    assert by["codex"]["state"] == "out" and by["codex"]["reason"] == "auth"
    cap = by["api"]["cap"]
    assert (cap["spent_usd"], cap["reserved_usd"], cap["left_usd"]) == (32.0, 0.5, 7.5) and by["api"]["state"] == "alert"
    assert by["api"]["app_ceiling"] == {"monthly_usd": 5.0, "spent_usd": 2.0, "reserved_usd": 0.5, "left_usd": 2.5}
    body = json.dumps(out)
    assert "canary-sk-ant-x" not in body and "mike@example.com" not in body


def test_snapshot_with_missing_files_is_empty_not_an_error(tmp_path):
    out = AR.snapshot(str(tmp_path), now=1796292930, tz="Europe/Kyiv",
                      executor={"id": "ex_01", "platform": "macos", "busy": None}, chain=list(R.CHAIN_DEFAULT),
                      chosen_ask="api", connected=["api"], local_model="gemma4:26b", caps={}, token_id="tok_01",
                      app_ceiling=None, release={"code": True, "codex": True}, switches={})
    by = {r["route"]: r for r in out["routes"]}
    assert by["api"]["state"] == "ok" and by["api"]["cap"] is None
    # no ceiling given is a ceiling of 0 (8.2): the key route is not usable, as the spend book refuses it
    assert by["api"]["app_ceiling"] == {"monthly_usd": 0.0, "spent_usd": 0.0, "reserved_usd": 0.0, "left_usd": 0.0}
    assert by["api"]["usable"] is False


@pytest.mark.parametrize("ceiling", [None, 0, 5.0])
def test_usable_on_a_key_route_is_what_the_spend_book_says(tmp_path, ceiling):
    """6.1: the routes object never says usable where the spend book refuses, and says usable where it lets the ask go."""
    from livetips_m0.ask_spend import SpendBook
    kw = dict(now=time.time(), tz="Europe/Kyiv", executor={"id": "ex_01", "platform": "macos", "busy": None},
              chain=list(R.CHAIN_DEFAULT), chosen_ask="api", connected=["api"], local_model=None, caps={},
              token_id="tok_01", app_ceiling=ceiling, release={}, switches={})
    api = {r["route"]: r for r in AR.snapshot(str(tmp_path), **kw)["routes"]}["api"]
    assert api["state"] == "ok"
    refused = SpendBook(str(tmp_path), caps={}, token_id="tok_01", app_ceiling=ceiling).check("api")
    assert api["usable"] == (refused is None)
    assert api["usable"] is (ceiling == 5.0)


def test_chosen_ask_is_a_route_name_or_null():
    """Built from allowed words only: anything but a route name in chosen_ask leaves as null."""
    inp = copy.deepcopy(CASES["spec_example_6_1"]["input"])
    inp["chosen_ask"] = "canary-sk-ant-never"
    assert AR.build(inp)["chosen"] == {"ask": None}
    inp["chosen_ask"] = "codex"
    assert AR.build(inp)["chosen"] == {"ask": "codex"}


# --- 6.2: retry_at of the free routes in paid_fallback_not_allowed ----------------------------------------------------

def test_free_retry_at_is_the_earliest_of_the_free_routes():
    routes = CASES["outs_retry_at_rejected_and_past_until"]["expected"]["routes"]
    # free routes: code 12:00, codex 10:20, local 10:20; api (10:15) is paid and does not count
    assert AR.free_retry_at({"routes": routes}) == "2026-12-03T10:20:00Z"
    assert AR.free_retry_at({"routes": []}) is None
    assert AR.free_retry_at({}) is None


def test_paid_fallback_not_allowed_carries_retry_at_of_the_free_routes(tmp_path):
    from livetips_m0 import apps_rules
    from livetips_m0.ask_gate import AskGate
    from livetips_m0.providers import Completion, Provider

    class Leg(Provider):
        calls = 0

        def complete(self, **kw):
            self.calls += 1
            return Completion(model="m", t_start=0.0, t_done=0.0, text="x")

    st = R.RouteState(str(tmp_path / "ai-routes.json"))
    st.mark_down("code", "limit", until=time.time() + 3600)
    code, api = Leg(), Leg()
    rec = R.CallRecorder()
    g = AskGate(mode="free_only", rules=apps_rules.load(), plan_switches={"code": True}, platform="macos")
    rp = R.RoutedProvider("ask", "code", {"code": code, "api": api}, state=st, chain=["code", "api"], recorder=rec, gate=g)
    limits = {"as_of": "2026-12-03T10:15:03Z",
              "routes": [{"route": "code", "retry_at": "2026-12-03T12:00:00Z"},
                         {"route": "api", "retry_at": "2026-12-03T10:16:00Z"}]}
    out = A.run(A.parse_request({
        "token_id": "tok_01", "executor_id": "ex_01", "client_request_id": "c1", "issued_at": "2026-12-03T10:15:00Z",
        "reply_key": "rk", "job": "ask", "messages": [{"role": "user", "content": "What should I ask Emily?"}],
        "max_output_tokens": 800, "fallback": {"mode": "free_only"}, "routes": None, "proof": "p"}),
        rp, rec, model="claude-sonnet-5-5", ask_id="ask_01", limits=limits,
        executor={"id": "ex_01", "platform": "macos", "app_version": "0.29.0"}, cost_usd=None)
    assert code.calls == 0 and api.calls == 0
    assert out["type"] == "paid_fallback_not_allowed" and out["retry_at"] == "2026-12-03T12:00:00Z"
