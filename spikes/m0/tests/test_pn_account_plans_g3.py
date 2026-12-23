"""Parity G3: compare plans and the per-feature gates of the Windows client (PlansView.swift, ModuleGate.swift,
SelfServe.swift, Entitlements.Rights.state) in the core (livetips_m0.pn_account). A fake Pacenote server on 127.0.0.1;
nothing reaches a real server. Example people: Mike and Emily.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from livetips_m0 import pn_account as A

T = pytest.importorskip("test_pn_account")
ORG, USER, DEVICE, KEYS = T.ORG, T.USER, T.DEVICE, T.KEYS

PLANS = {"beta": True, "plans": [
    {"id": "solo", "name": "Solo", "description": "For one person", "price": None, "trial_days": 0, "teams": False,
     "included": [{"id": "live_tips", "label": "Live tips"}], "missing": [{"id": "teams", "label": "Teams"}],
     "quotas": [{"id": "storage_mb", "label": "Storage", "limit": 100, "period": ""}]},
    {"id": "team", "name": "Team", "price": {"amount_cents": 1200, "currency": "USD", "per": "seat_month"},
     "trial_days": 14, "teams": True, "included": [{"id": "live_tips", "label": "Live tips"}, {"id": "teams", "label": "Teams"}],
     "missing": [], "quotas": [{"id": "seats", "label": "Seats", "limit": None}]},
    {"name": "no id, dropped"}]}


class PlansFake(T.Fake):
    def __init__(self):
        super().__init__()
        self.choose = (200, {"ok": True})
        self.plans = (200, PLANS)

    def answer(self, method, path, body, auth):
        if path == "/v1/plans":
            self.seen.append((method, path, body, auth))
            return self.plans
        if path == "/v1/orgs/{}/plan".format(ORG) and method == "POST":
            self.seen.append((method, path, body, auth))
            return self.choose
        if path == "/v1/orgs" and method == "POST":
            self.seen.append((method, path, body, auth))
            return 201, {"id": "d" * 32, "name": body["name"]}
        return super().answer(method, path, body, auth)


@pytest.fixture
def server():
    fake = PlansFake()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def one(self, method):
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
            self.one("GET")

        def do_POST(self):
            self.one("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fake.api = "http://127.0.0.1:{}".format(srv.server_address[1])
    yield fake
    srv.shutdown()


def signed_in(fake, tmp_path):
    out = A.run({"op": "login", "email": "mike@example.com", "password": "correct horse battery"}, fake.api, KEYS, tmp_path, "0.1.0")
    assert out["ok"], out
    return out


def run(fake, tmp_path, session, **req):
    return A.run(dict(req, session=session), fake.api, KEYS, tmp_path, "0.1.0")


def test_plans_come_in_the_servers_order_with_price_trial_and_limits(server, tmp_path):
    s = signed_in(server, tmp_path)["session"]
    out = run(server, tmp_path, s, op="plans")
    assert out["ok"] and out["beta"] is True and [p["id"] for p in out["plans"]] == ["solo", "team"]
    team = out["plans"][1]
    assert team["price"] == {"amount_cents": 1200, "currency": "USD", "per": "seat_month", "min_seats": 1}
    assert team["trial_days"] == 14 and team["teams"] is True and team["quotas"][0]["limit"] is None
    assert out["plans"][0]["included"][0] == {"id": "live_tips", "label": "Live tips", "level": ""}
    # the turned-over refresh token comes back to be saved
    assert out["session"]["refresh_token"] != s["refresh_token"]


def test_an_old_server_without_plans_says_so(server, tmp_path):
    s = signed_in(server, tmp_path)["session"]
    server.plans = (404, {})
    assert run(server, tmp_path, s, op="plans")["error"]["key"] == "account.err.plansOld"


def test_plans_need_a_sign_in(server, tmp_path):
    out = A.run({"op": "plans"}, server.api, KEYS, tmp_path, "0.1.0")
    assert not out["ok"] and out["error"]["key"] == "account.err.notSignedIn"


def test_choose_plan_posts_the_plan_and_makes_the_rights_due(server, tmp_path):
    s = signed_in(server, tmp_path)["session"]
    out = run(server, tmp_path, s, op="choose_plan", org=ORG, plan="team")
    assert out["ok"] and out["done"]
    sent = [b for m, p, b, _ in server.seen if p.endswith("/plan")]
    assert sent == [{"plan": "team"}]
    c = json.loads((tmp_path / "state" / "entitlements.json").read_text(encoding="utf-8"))
    assert c["fetched_at"] is None
    assert A.due(c, time.time(), {})


def test_a_downgrade_that_does_not_fit_names_what(server, tmp_path):
    s = signed_in(server, tmp_path)["session"]
    server.choose = (409, {"type": "plan_misfit", "misfit": [{"label": "Seats", "used": 3, "limit": 1}]})
    out = run(server, tmp_path, s, op="choose_plan", org=ORG, plan="solo")
    assert not out["ok"] and out["misfit"] == ["Seats: 3 / 1"] and out["error"]["key"] == "account.err.misfit"
    server.choose = (403, {"type": "forbidden"})
    assert run(server, tmp_path, s, op="choose_plan", org=ORG, plan="solo")["error"]["key"] == "account.err.askOwner"


@pytest.mark.parametrize("org,plan", [("../admin", "team"), (ORG, "team/../x"), ("", "team"), (ORG, "")])
def test_ids_never_reach_a_path_unchecked(server, tmp_path, org, plan):
    s = signed_in(server, tmp_path)["session"]
    n = len(server.seen)
    out = run(server, tmp_path, s, op="choose_plan", org=org, plan=plan)
    assert out["error"]["key"] == "account.err.badRequest" and len(server.seen) == n


def test_start_team_creates_the_organization(server, tmp_path):
    s = signed_in(server, tmp_path)["session"]
    assert run(server, tmp_path, s, op="start_team", name="   ", plan="team")["error"]["key"] == "account.err.teamName"
    out = run(server, tmp_path, s, op="start_team", name="  Emily's team ", plan="team")
    assert out["ok"] and out["org"] == "d" * 32
    assert [b for m, p, b, _ in server.seen if p == "/v1/orgs"] == [{"name": "Emily's team", "plan": "team"}]


def test_rights_carry_what_a_closed_entry_says(tmp_path):
    rec = T.ent_record(modules={"live_tips": {"level": "on"}, "recording": {"level": "audio", "required_plan": "team"},
                                "transcribe": {"level": "off", "required_plan": "team"}})
    rec["can_request_plan"] = True
    rec["quotas"] = {"storage_mb": {"limit": 100, "used": 90, "state": "warn", "period": "month",
                                    "resets_at": "2026-12-01T00:00:00Z"}}
    c = {"orgs": [T.jws(rec)], "fetched_at": A.iso(time.time())}
    r = A.resolve(c, USER, DEVICE, time.time(), KEYS)
    assert r["basis"] == "live" and r["can_request_plan"] is True and r["plan_id"] == "solo"
    assert r["required_plan"] == {"recording": "team", "transcribe": "team"}
    assert r["ranks"]["recording"] == ["off", "audio", "video"] and r["levels"]["recording"] == "audio"
    assert r["quotas"]["storage_mb"]["state"] == "warn" and r["quotas"]["storage_mb"]["resets_at"] == "2026-12-01T00:00:00Z"
    assert r["quota_module"]["storage_mb"] == "server_sync"
    # signed out: no plan to name, nothing to request
    out = A.resolve(c, None, None, time.time(), KEYS)
    assert out["required_plan"] == {} and out["can_request_plan"] is False and out["quotas"] == {}
