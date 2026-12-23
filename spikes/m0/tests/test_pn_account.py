"""W12 (parity G1, G3): the Pacenote account of the Windows client in the core (livetips_m0.pn_account).

A fake Pacenote server on 127.0.0.1 answers like the real one (server 0.21.0 routes), signs entitlements with a fresh
Ed25519 key, and records what it was sent. Nothing reaches a real server. Example people: Mike and Emily.
"""
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from livetips_m0 import ed25519_pure
from livetips_m0 import pn_account as A

USER = "a" * 32
DEVICE = "b" * 32
ORG = "c" * 32


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def access_token(user=USER, device=DEVICE) -> str:
    return "pna_" + b64("{}|{}|{}".format(user, device, int(time.time()) + 900).encode()) + ".sig"


# RFC 8032 section 7.1, tests 1 and 2
RFC = [("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
       ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")]


@pytest.mark.parametrize("pub,msg,sig", RFC)
def test_ed25519_verifies_the_rfc_vectors_and_refuses_a_changed_byte(pub, msg, sig):
    p, m, s = bytes.fromhex(pub), bytes.fromhex(msg), bytes.fromhex(sig)
    assert ed25519_pure.verify(p, m, s)
    assert not ed25519_pure.verify(p, m + b"x", s)
    assert not ed25519_pure.verify(p, m, s[:-1] + bytes([s[-1] ^ 1]))
    assert not ed25519_pure.verify(p, m, s[:10])


crypto = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat  # noqa: E402

KEY = crypto.Ed25519PrivateKey.generate()
KEYS = {"pn-ent-test": b64(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))}


def jws(payload: dict, kid="pn-ent-test", key=KEY) -> str:
    h = b64(json.dumps({"alg": "EdDSA", "kid": kid}).encode())
    b = b64(json.dumps(payload).encode())
    return h + "." + b + "." + b64(key.sign((h + "." + b).encode()))


def ent_record(org=ORG, user=USER, device=DEVICE, exp_in=86400, modules=None, trial_days=None):
    now = int(time.time())
    plan = {"id": "solo", "name": "Solo", "display_as": "Solo", "version": 1}
    if trial_days is not None:
        plan["trial"] = {"days": 14, "ends_at": A.iso(now + trial_days * 86400 - 60), "state": "active"}
    return {"org_id": org, "sub": user, "device_id": device, "iat": now, "exp": now + exp_in, "plan": plan,
            "modules": modules or {"live_tips": {"level": "on"}, "server_sync": {"level": "on"}},
            "quotas": {"storage_mb": {"limit": 100, "used": 100, "state": "exhausted"}}}


class Fake:
    def __init__(self):
        self.seen = []
        self.platforms = {"macos", "web", "windows"}
        self.two_factor = False
        self.refresh_status = 200
        self.records = [ent_record()]
        self.sessions = 0
        self.handoff = (200, {"url": "https://console.example.com/auth/app?t=one-time"})

    def answer(self, method, path, body, auth):
        self.seen.append((method, path, body, auth))
        pair = {"access_token": access_token(), "refresh_token": "pnr_" + str(self.sessions), "access_expires_in": 900,
                "refresh_expires_in": 5184000}
        if path in ("/v1/auth/email/login", "/v1/auth/email/verify", "/v1/auth/password/reset"):
            if body["device"]["platform"] not in self.platforms:
                return 422, {"detail": [{"loc": ["body", "device", "platform"], "msg": "Input should be 'macos' or 'web'"}]}
            if path.endswith("login") and body["password"] != "correct horse battery":
                return 401, {"type": "invalid_credentials", "status": 401}
            if self.two_factor:
                return 401, {"type": "two_factor_required", "challenge_id": "ch-1", "expires_in": 300}
            self.sessions += 1
            return 200, dict(pair, refresh_token="pnr_" + str(self.sessions))
        if path == "/v1/auth/two-factor/verify":
            if body.get("code") != "123456":
                return 401, {"type": "invalid_code", "attempts_left": 2}
            return 200, pair
        if path == "/v1/auth/email/register":
            return 202, {"signup_id": "su-1", "expires_in": 900, "resend_in": 60}
        if path == "/v1/auth/refresh":
            if self.refresh_status != 200:
                return self.refresh_status, {"type": "invalid_token"}
            self.sessions += 1
            return 200, dict(pair, refresh_token="pnr_rotated_" + str(self.sessions))
        if path == "/v1/auth/logout":
            return 204, None
        if path == "/v1/auth/methods":
            return 200, {"google": True, "email": True}
        if path == "/v1/me":
            return 200, {"user": {"id": USER, "email": "mike@example.com", "name": "Mike"}, "default_org_id": ORG,
                         "organizations": [{"id": ORG, "name": "Mike", "kind": "personal", "org_role": "owner",
                                            "plan": "solo", "entitlements_etag": "e1"}]}
        if path == "/v1/entitlements":
            return 200, {"orgs": [{"org_id": r["org_id"], "signed": jws(r), "etag": "e1"} for r in self.records],
                         "offline_grace_days": 14, "beta": {"all_plans_free": True}}
        if path == "/v1/catalog":
            return 404, {}
        if path == "/v1/console/handoff":
            return self.handoff
        return 404, {}


@pytest.fixture
def server():
    fake = Fake()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def handle_one(self, method):
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            st, o = fake.answer(method, self.path, body, self.headers.get("authorization", ""))
            raw = b"" if o is None else json.dumps(o).encode()
            self.send_response(st)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self.handle_one("GET")

        def do_POST(self):
            self.handle_one("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    fake.api = "http://127.0.0.1:{}".format(srv.server_address[1])
    yield fake
    srv.shutdown()


def run(fake, tmp_path, **req):
    return A.run(req, fake.api, KEYS, tmp_path, "0.1.0")


def test_login_saves_a_session_and_returns_the_account_and_verified_rights(server, tmp_path):
    out = run(server, tmp_path, op="login", email=" mike@example.com ", password="correct horse battery", device_name="MIKE-PC")
    assert out["ok"] and out["session"]["refresh_token"] == "pnr_1"
    assert out["session"]["user_id"] == USER and out["session"]["device_id"] == DEVICE
    assert out["account"]["email"] == "mike@example.com" and out["account"]["default_org"] == ORG
    r = out["rights"]
    assert r["basis"] == "live" and r["plan"] == "Solo" and r["levels"]["live_tips"] == "on"
    assert r["levels"]["server_sync"] == "on" and r["quotas_exhausted"] == ["storage_mb"]
    login = next(b for m, p, b, _ in server.seen if p == "/v1/auth/email/login")
    assert login["device"] == {"name": "MIKE-PC", "platform": "windows", "app_version": "0.1.0"}
    assert login["email"] == "mike@example.com"
    # the Mac's cache format, the signed strings as they came
    c = json.loads((tmp_path / "state" / "entitlements.json").read_text(encoding="utf-8"))
    assert c["orgs"] and c["org_etags"] == {ORG: "e1"} and c["schema"] == 1
    # the password never reaches the answer
    assert "correct horse" not in json.dumps(out)


def test_a_server_without_the_windows_platform_gets_web(server, tmp_path):
    server.platforms = {"macos", "web"}
    out = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")
    assert out["ok"], out
    sent = [b["device"]["platform"] for m, p, b, _ in server.seen if p == "/v1/auth/email/login"]
    assert sent == ["windows", "web"]


def test_wrong_password_names_the_problem_without_a_session(server, tmp_path):
    out = run(server, tmp_path, op="login", email="mike@example.com", password="wrong password!!")
    assert not out["ok"] and out["error"]["key"] == "account.err.credentials" and "session" not in out


def test_two_factor_challenge_then_code(server, tmp_path):
    server.two_factor = True
    out = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")
    assert out["ok"] and out["two_factor"]["challenge_id"] == "ch-1" and "session" not in out
    bad = run(server, tmp_path, op="two_factor", challenge_id="ch-1", code="111 111", email="mike@example.com")
    assert bad["error"]["key"] == "account.err.code" and bad["error"]["args"] == {"n": 2}
    good = run(server, tmp_path, op="two_factor", challenge_id="ch-1", code="123 456", email="mike@example.com")
    assert good["ok"] and good["session"]["refresh_token"].startswith("pnr_")
    assert run(server, tmp_path, op="two_factor", challenge_id="ch-1", code="12")["error"]["key"] == "account.err.twoFactorFormat"


def test_register_checks_the_password_locally_first(server, tmp_path):
    short = run(server, tmp_path, op="register", email="emily@example.com", password="short")
    assert short["error"]["key"] == "account.err.weakShort"
    assert not any(p == "/v1/auth/email/register" for _, p, _, _ in server.seen)
    ok = run(server, tmp_path, op="register", email="emily@example.com", password="a long enough phrase", name="Emily", locale="uk")
    assert ok == {"ok": True, "signup_id": "su-1", "expires_in": 900, "resend_in": 60}
    reg = next(b for _, p, b, _ in server.seen if p == "/v1/auth/email/register")
    assert reg == {"email": "emily@example.com", "password": "a long enough phrase", "name": "Emily", "locale": "uk"}
    v = run(server, tmp_path, op="verify", signup_id="su-1", code="1234 5678", email="emily@example.com")
    assert v["ok"] and v["session"]
    assert next(b for _, p, b, _ in server.seen if p == "/v1/auth/email/verify")["code"] == "12345678"


def test_status_rotates_the_refresh_token(server, tmp_path):
    s = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")["session"]
    out = run(server, tmp_path, op="status", session=s)
    assert out["signed_in"] and out["session"]["refresh_token"].startswith("pnr_rotated_")
    assert out["rights"]["basis"] == "live"


def test_a_refused_refresh_ends_the_session_and_drops_the_cache(server, tmp_path):
    s = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")["session"]
    server.refresh_status = 401
    out = run(server, tmp_path, op="status", session=s)
    assert out == {"ok": True, "signed_in": False, "ended": True}
    assert not (tmp_path / "state" / "entitlements.json").exists()


def test_a_5xx_refresh_keeps_the_session(server, tmp_path):
    s = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")["session"]
    server.refresh_status = 503
    out = run(server, tmp_path, op="status", session=s)
    assert not out["ok"] and not out.get("ended") and "session" not in out


def test_offline_keeps_the_cached_rights(server, tmp_path):
    s = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")["session"]
    out = A.run({"op": "status", "session": s}, "http://127.0.0.1:9", KEYS, tmp_path, "0.1.0")
    assert out["offline"] and out["signed_in"] and out["rights"]["basis"] == "live" and "ended" not in out


def test_logout_tells_the_server_and_forgets(server, tmp_path):
    s = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")["session"]
    out = run(server, tmp_path, op="logout", session=s)
    assert out["ended"] and any(p == "/v1/auth/logout" for _, p, _, _ in server.seen)
    assert not (tmp_path / "state" / "entitlements.json").exists()


def test_the_account_keeps_the_trimmed_me_for_call_analysis_and_logout_drops_it(server, tmp_path):
    # C13 (CallAnalysisMeCache): the after-call switch's default reads it offline, for this person only
    from livetips_m0 import call_analysis_team as CAT
    s = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")["session"]
    cache = tmp_path / "state" / CAT.CACHE
    assert cache.exists() and "mike@example.com" not in cache.read_text(encoding="utf-8")
    assert CAT.read_cache(tmp_path / "state", USER)["organizations"][0]["kind"] == "personal"
    run(server, tmp_path, op="logout", session=s)
    assert not cache.exists()


@pytest.mark.parametrize("before", [{"device": "e" * 32}, {"user": "d" * 32}])
def test_a_new_sign_in_reads_the_plan_again_when_the_cached_one_was_signed_for_another(server, tmp_path, before):
    """The session ended without Sign out, so the old rights stay cached: fresh, with the same etag, but signed for
    the last sign-in's device (or another person). They used to count as fresh, and the plan was Solo for 6 hours."""
    now = time.time()
    A.write_cache(tmp_path, {"schema": 1, "fetched_at": A.iso(now - 60), "org_etags": {ORG: "e1"},
                             "orgs": [jws(ent_record(**before))]})
    out = run(server, tmp_path, op="login", email="mike@example.com", password="correct horse battery")
    assert out["rights"]["basis"] == "live" and out["rights"]["plan"] == "Solo"
    s = out["session"]
    n = sum(p == "/v1/entitlements" for _, p, _, _ in server.seen)
    assert run(server, tmp_path, op="status", session=s)["rights"]["basis"] == "live"
    assert sum(p == "/v1/entitlements" for _, p, _, _ in server.seen) == n, "a plan that counts is not read again"


def test_resolve_trusts_only_this_person_this_device_and_the_variant_key(tmp_path):
    now = time.time()
    good = {"orgs": [jws(ent_record())], "fetched_at": A.iso(now)}
    assert A.resolve(good, USER, DEVICE, now, KEYS)["basis"] == "live"
    assert A.resolve(good, "d" * 32, DEVICE, now, KEYS)["basis"] == "soloFallback"
    assert A.resolve(good, USER, "e" * 32, now, KEYS)["basis"] == "soloFallback"
    other = crypto.Ed25519PrivateKey.generate()
    forged = {"orgs": [jws(ent_record(modules={"teams": {"level": "on"}}), key=other)]}
    assert A.resolve(forged, USER, DEVICE, now, KEYS)["levels"]["teams"] == "off"
    assert A.resolve(good, None, None, now, KEYS)["basis"] == "signedOut"


def test_resolve_stale_closed_module_and_trial(tmp_path):
    now = time.time()
    rec = ent_record(exp_in=-3600, modules={"live_tips": {"level": "off"}}, trial_days=3)
    c = {"orgs": [jws(rec)], "fetched_at": A.iso(now - 3 * 86400)}
    r = A.resolve(c, USER, DEVICE, now, KEYS)
    assert r["basis"] == "stale" and r["stale_days"] == 3
    assert r["levels"]["live_tips"] == "off" and "live_tips" in r["locked"]
    assert r["trial_days_left"] == 3
    # metered modules stay off while the catalog says they are not available
    assert r["levels"]["pacenote_ai_tips"] == "off" and "pacenote_ai_tips" not in r["locked"]


def test_due_after_six_hours_or_a_new_etag():
    now = time.time()
    c = {"orgs": ["x"], "fetched_at": A.iso(now - 60), "org_etags": {ORG: "e1"}}
    assert not A.due(c, now, {ORG: "e1"})
    assert A.due(c, now, {ORG: "e2"})
    assert A.due(dict(c, fetched_at=A.iso(now - 7 * 3600)), now, {})
    assert A.due({}, now, {})


def test_helpers_match_the_mac_rules():
    assert A.password_problem("a" * 9) == "too_short" and A.password_problem("a" * 10) is None
    assert A.password_problem("a" * 129) == "too_long"
    assert A.email_looks_valid("emily@example.com") and not A.email_looks_valid("emily@example")
    assert A.proof("k7m2p-9xqfd") == {"recovery_code": "k7m2p9xqfd"} and A.proof("12 34 56") == {"code": "123456"}
    assert A.message({"type": "locked", "status": 429, "retry_after": 75})["args"] == {"time": "1:15"}
    assert A.message({"type": "", "status": 426})["key"] == "account.err.update"
    assert A.access_identity(access_token()) == (USER, DEVICE) and A.access_identity("pna_xx") is None
    assert A.device_info("", "")["name"] == "Windows PC"


def test_no_server_in_this_build(tmp_path):
    assert A.run({"op": "methods"}, "", KEYS, tmp_path, "x")["error"]["key"] == "account.err.noServer"
    assert A.run({"op": "methods"}, "http://example.com", KEYS, tmp_path, "x")["error"]["key"] == "account.err.noServer"


def test_main_reads_stdin_and_prints_one_json(server, tmp_path, monkeypatch, capsys):
    import io
    import sys
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"op": "methods"}).encode())))
    assert A.main(["--api", server.api, "--keys", json.dumps(KEYS)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "google": True, "email": True}


def test_the_console_gets_a_one_time_link_on_its_own_host_and_the_turned_over_session(server, tmp_path):
    s = {"refresh_token": "pnr_old", "email": "mike@example.com", "user_id": USER, "device_id": DEVICE}
    out = run(server, tmp_path, op="console_handoff", session=s, console="https://console.example.com")
    assert out["ok"] and out["url"] == "https://console.example.com/auth/app?t=one-time"
    assert out["session"]["refresh_token"].startswith("pnr_rotated_"), "the refreshed session is saved"
    body = next(b for m, p, b, a in server.seen if p == "/v1/console/handoff")
    assert body == {"next": "/me"} and next(a for m, p, b, a in server.seen if p == "/v1/console/handoff").startswith("Bearer ")
    assert run(server, tmp_path, op="console_handoff", session=s, console="https://console.example.com", next="/org/x")["url"]
    assert next(b for m, p, b, a in reversed(server.seen) if p == "/v1/console/handoff") == {"next": "/org/x"}
    server.handoff = (200, {"url": "https://evil.example.org/auth/app?t=1"})
    out = run(server, tmp_path, op="console_handoff", session=s, console="https://console.example.com")
    assert "url" not in out and out["console_error"]["key"] == "console.failed" and out["session"]
    server.handoff = (404, {})
    assert run(server, tmp_path, op="console_handoff", session=s, console="https://console.example.com")["console_error"]["key"] == "console.err.old"
    assert run(server, tmp_path, op="console_handoff", console="https://console.example.com") == {"ok": True, "signed_in": False}


def test_the_console_opens_on_the_organization_the_person_runs():
    me = {"default_org": "p1", "orgs": [{"id": "p1", "manages": False}, {"id": "t1", "manages": True}]}
    assert A.console_path(me) == "/org/t1" and A.console_path(None) == "/me"
    assert A.safe_next("//evil.example.org") == "" and A.safe_next("https://x") == "" and A.safe_next("/org/t1") == "/org/t1"


def test_steps_that_write_the_rights_at_once_do_not_break_each_other(tmp_path):
    """Windows refuses to replace a file another step holds; both steps used one temporary name."""
    broken = []

    def write(n):
        try:
            for k in range(40):
                A.write_cache(tmp_path, {"etag": "{}-{}".format(n, k), "pad": "x" * 20000})
        except OSError as e:
            broken.append(e)
    ts = [threading.Thread(target=write, args=(n,)) for n in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert broken == [] and A.read_cache(tmp_path)["etag"].endswith("-39")
    assert [p.name for p in (tmp_path / "state").iterdir()] == ["entitlements.json"]
