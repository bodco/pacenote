"""W15 (parity G2): two-factor sign-in in Settings, in the core (livetips_m0.pn_account), as the Mac does it
(LiveTipsCore/TwoFactor.swift, LiveTips/TwoFactorSettings.swift, PacenoteAccount.twoFactor*).

A fake Pacenote server on 127.0.0.1 keeps one person's two-factor state and records what it was sent. Nothing
reaches a real server. Example people: Mike and Emily.
"""
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from livetips_m0 import pn_account as A

USER = "a" * 32
DEVICE = "b" * 32
SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
NEW_SECRET = "KRUGS4ZANFZSAYJAMZXXEZJAONSWG4TF"
CODES = ["k7m2p-9xqfd", "a1b2c-3d4e5", "f6g7h-8j9k0", "m1n2p-3q4r5", "s6t7u-8v9w0",
         "x1y2z-3a4b5", "c6d7e-8f9g0", "h1j2k-3m4n5", "p6q7r-8s9t0", "u1v2w-3x4y5"]


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def access_token(n: int) -> str:
    return "pna_" + b64("{}|{}|{}".format(USER, DEVICE, int(time.time()) + 900).encode()) + ".sig" + str(n)


class Fake:
    """The server's two-factor routes: one setup at a time, the old secret works until the new one is confirmed."""

    def __init__(self):
        self.seen = []
        self.sessions = 0
        self.enabled = False
        self.required = False
        self.offer = False
        self.left = 0
        self.pending = None
        self.secret = None
        self.uri = None              # None: the server sends a valid otpauth URI; a string: send this one
        self.expire_once = set()      # paths that answer 401 once (the access token ran out)
        self.refresh_status = 200

    def good_proof(self, body):
        return isinstance(body, dict) and (body.get("code") == "123456" or body.get("recovery_code") == "k7m2p9xqfd")

    def answer(self, method, path, body, auth):
        self.seen.append((method, path, body, auth))
        if path == "/v1/auth/refresh":
            if self.refresh_status != 200:
                return self.refresh_status, {"type": "invalid_token"}
            self.sessions += 1
            return 200, {"access_token": access_token(self.sessions), "refresh_token": "pnr_rotated_" + str(self.sessions),
                         "access_expires_in": 900, "refresh_expires_in": 5184000}
        if not auth.startswith("Bearer pna_"):
            return 401, {"type": "invalid_token"}
        if path in self.expire_once:
            self.expire_once.discard(path)
            return 401, {"type": "invalid_token"}
        if path == "/v1/me" and method == "GET":
            tf = {"enabled": self.enabled, "required": self.required, "offer": self.offer,
                  "recovery_codes_left": self.left}
            if self.enabled:
                tf["enabled_at"] = "2026-12-01T10:00:00Z"
            return 200, {"user": {"id": USER, "email": "mike@example.com", "name": "Mike"},
                         "auth": {"google": False, "password": True, "two_factor": tf}, "organizations": []}
        if path == "/v1/me/two-factor/setup":
            if self.enabled and not self.good_proof(body):
                return 401, {"type": "invalid_code"}
            self.pending = NEW_SECRET if self.enabled else SECRET
            uri = self.uri if self.uri is not None else \
                "otpauth://totp/Pacenote:mike%40example.com?secret={}&issuer=Pacenote".format(self.pending)
            return 200, {"setup_id": "su-2fa-1", "secret": self.pending, "otpauth_uri": uri}
        if path == "/v1/me/two-factor/confirm":
            if not self.pending or body.get("setup_id") != "su-2fa-1":
                return 410, {"type": "setup_expired"}
            if body.get("code") != "654321":
                return 401, {"type": "invalid_code"}
            first = not self.enabled
            self.enabled, self.secret, self.pending = True, self.pending, None
            if first:
                self.left = 10
                return 200, {"recovery_codes": CODES}
            return 200, {}
        if path == "/v1/me/two-factor/recovery-codes":
            if not self.enabled:
                return 409, {"type": "two_factor_off"}
            if not self.good_proof(body):
                return 401, {"type": "invalid_code"}
            self.left = 10
            return 200, {"recovery_codes": [c[::-1] for c in CODES]}
        if path == "/v1/me/two-factor" and method == "DELETE":
            if self.required:
                return 403, {"type": "two_factor_required_by_org"}
            if not self.good_proof(body):
                return 401, {"type": "invalid_code"}
            self.enabled, self.secret, self.left = False, None, 0
            return 204, None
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

        def do_DELETE(self):
            self.handle_one("DELETE")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    fake.api = "http://127.0.0.1:{}".format(srv.server_address[1])
    yield fake
    srv.shutdown()


SESSION = {"refresh_token": "pnr_old", "email": "mike@example.com", "user_id": USER, "device_id": DEVICE}


def run(fake, tmp_path, **req):
    req.setdefault("session", SESSION)
    return A.run(req, fake.api, {}, tmp_path, "0.1.0")


def sent(fake, path):
    return [(m, b) for m, p, b, _ in fake.seen if p == path]


def turn_on(server, tmp_path):
    s = run(server, tmp_path, op="two_factor_setup")
    c = run(server, tmp_path, op="two_factor_confirm", setup_id=s["setup"]["setup_id"], code="654 321")
    assert c["ok"], c
    return c


def test_status_reads_the_state_from_me(server, tmp_path):
    out = run(server, tmp_path, op="two_factor_status")
    assert out["ok"] and out["session"]["refresh_token"].startswith("pnr_rotated_")
    assert out["two_factor"] == {"enabled": False, "required": False, "offer": False, "recovery_left": 0,
                                 "enabled_at": "", "prompt": "none"}
    assert out["password"] is True
    server.required = True
    assert run(server, tmp_path, op="two_factor_status")["two_factor"]["prompt"] == "required"


def test_setup_then_confirm_turns_it_on_and_returns_ten_codes_once(server, tmp_path):
    s = run(server, tmp_path, op="two_factor_setup")
    assert s["ok"] and s["session"]["refresh_token"].startswith("pnr_rotated_")
    st = s["setup"]
    assert st["setup_id"] == "su-2fa-1" and st["secret"] == SECRET
    assert st["secret_grouped"] == "JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP"
    assert st["otpauth_uri"].startswith("otpauth://totp/Pacenote:mike%40example.com?secret=" + SECRET)
    assert sent(server, "/v1/me/two-factor/setup") == [("POST", {})], "the first setup has no proof"
    c = run(server, tmp_path, op="two_factor_confirm", setup_id="su-2fa-1", code="654 321")
    assert c["ok"] and c["recovery_codes"] == CODES and len(c["recovery_codes"]) == 10
    assert c["two_factor"]["enabled"] and c["two_factor"]["recovery_left"] == 10
    assert sent(server, "/v1/me/two-factor/confirm") == [("POST", {"setup_id": "su-2fa-1", "code": "654321"})]
    # once: a later status names how many are left, never the codes
    later = run(server, tmp_path, op="two_factor_status")
    assert CODES[0] not in json.dumps(later) and SECRET not in json.dumps(later)


def test_a_bad_server_uri_is_built_again_from_the_secret(server, tmp_path):
    server.uri = "otpauth://totp/Pacenote:mike?secret=" + SECRET + "&digits=8"
    st = run(server, tmp_path, op="two_factor_setup")["setup"]
    assert st["otpauth_uri"] == ("otpauth://totp/Pacenote:mike%40example.com?secret=" + SECRET
                                 + "&issuer=Pacenote&algorithm=SHA1&digits=6&period=30")


def test_a_wrong_code_gives_the_mac_settings_error(server, tmp_path):
    run(server, tmp_path, op="two_factor_setup")
    bad = run(server, tmp_path, op="two_factor_confirm", setup_id="su-2fa-1", code="111111")
    assert not bad["ok"] and bad["error"]["key"] == "account.2fa.err.code" and bad["session"]
    assert not server.enabled
    short = run(server, tmp_path, op="two_factor_confirm", setup_id="su-2fa-1", code="12")
    assert short["error"]["key"] == "auth.2fa.code.field"


def test_replace_needs_a_proof_and_swaps_only_on_confirm(server, tmp_path):
    turn_on(server, tmp_path)
    n = len(server.seen)
    none = run(server, tmp_path, op="two_factor_setup", replace=True)
    assert none["error"]["key"] == "account.2fa.proof.bad" and len(server.seen) == n, "nothing sent without a proof"
    assert run(server, tmp_path, op="two_factor_setup", proof="12 34")["error"]["key"] == "account.2fa.proof.bad"
    wrong = run(server, tmp_path, op="two_factor_setup", replace=True, proof="999 999")
    assert wrong["error"]["key"] == "account.2fa.err.code"
    ok = run(server, tmp_path, op="two_factor_setup", replace=True, proof="123-456")
    assert ok["ok"] and ok["setup"]["secret"] == NEW_SECRET
    assert sent(server, "/v1/me/two-factor/setup")[-1] == ("POST", {"code": "123456"})
    assert server.secret == SECRET, "the old secret works until the new one is confirmed"
    c = run(server, tmp_path, op="two_factor_confirm", setup_id="su-2fa-1", code="654321")
    assert c["ok"] and c["recovery_codes"] == [] and server.secret == NEW_SECRET


def test_recovery_codes_regenerate_with_a_proof(server, tmp_path):
    turn_on(server, tmp_path)
    assert run(server, tmp_path, op="two_factor_recovery")["error"]["key"] == "account.2fa.proof.bad"
    out = run(server, tmp_path, op="two_factor_recovery", proof="K7M2P-9XQFD")
    assert out["ok"] and len(out["recovery_codes"]) == 10 and out["recovery_codes"][0] == CODES[0][::-1]
    assert sent(server, "/v1/me/two-factor/recovery-codes")[-1] == ("POST", {"recovery_code": "k7m2p9xqfd"})
    assert out["session"]["refresh_token"].startswith("pnr_rotated_")


def test_off_with_a_proof_and_not_while_the_organization_requires_it(server, tmp_path):
    turn_on(server, tmp_path)
    assert run(server, tmp_path, op="two_factor_off", proof="")["error"]["key"] == "account.2fa.proof.bad"
    server.required = True
    held = run(server, tmp_path, op="two_factor_off", proof="123456")
    assert held["error"]["key"] == "account.2fa.err.required" and server.enabled
    server.required = False
    out = run(server, tmp_path, op="two_factor_off", proof="123 456")
    assert out["ok"] and not server.enabled and out["two_factor"]["enabled"] is False
    assert "recovery_codes" not in out
    assert sent(server, "/v1/me/two-factor")[-1] == ("DELETE", {"code": "123456"})


def test_an_expired_access_token_refreshes_once_and_retries(server, tmp_path):
    server.expire_once = {"/v1/me/two-factor/setup"}
    out = run(server, tmp_path, op="two_factor_setup")
    assert out["ok"] and out["setup"]["setup_id"] == "su-2fa-1"
    assert len(sent(server, "/v1/auth/refresh")) == 2 and len(sent(server, "/v1/me/two-factor/setup")) == 2
    assert out["session"]["refresh_token"] == "pnr_rotated_2", "the last turned-over token is the one to save"


def test_a_refused_refresh_ends_the_session(server, tmp_path):
    server.refresh_status = 401
    out = run(server, tmp_path, op="two_factor_setup")
    assert not out["ok"] and out["ended"] and out["error"]["key"] == "account.err.notSignedIn"
    assert "session" not in out
    nobody = A.run({"op": "two_factor_status"}, server.api, {}, tmp_path, "0.1.0")
    assert not nobody["ok"] and nobody["error"]["key"] == "account.err.notSignedIn"


def test_the_secret_and_codes_stay_out_of_errors(server, tmp_path):
    turn_on(server, tmp_path)
    for out in (run(server, tmp_path, op="two_factor_confirm", setup_id="su-2fa-1", code="111111"),
                run(server, tmp_path, op="two_factor_recovery", proof="000000")):
        text = json.dumps(out.get("error"))
        assert SECRET not in text and not any(c in text for c in CODES)


def test_helpers_match_the_mac():
    assert A.base32_clean("jbsw y3dp ehpk 3pxp") == "JBSWY3DPEHPK3PXP"
    assert A.base32_clean("JBSWY3DP") is None and A.base32_clean("JBSWY3DPEHPK3PX1") is None
    assert A.grouped_key("ABCDEFGHIJ") == "ABCD EFGH IJ"
    assert A.uri_valid("otpauth://totp/x?secret=" + SECRET, SECRET)
    assert not A.uri_valid("otpauth://hotp/x?secret=" + SECRET, SECRET)
    assert not A.uri_valid("otpauth://totp/x?secret=" + SECRET + "&period=60", SECRET)
    assert A.two_factor_state(None) is None and A.two_factor_state({"enabled": "yes"}) is None
    assert A.two_factor_state({"enabled": False, "offer": True})["prompt"] == "offer"
