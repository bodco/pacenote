"""PB-455 (parity C13, PB-15 A19): Settings > Team on Windows, over livetips_m0.team_settings. Ported from the Mac's
CoreChecks callAnalysisTeamSettingsPB15 (CallAnalysisTeamSettings.swift): who sees which control, the levels of the
lead's view and the evidence confirmation, the request bodies, and the page's reads and writes against a fake server.
Synthetic data: Mike and Emily, example.com, no real id, key or token."""
import json

import pytest

from livetips_m0 import call_sync as CS
from livetips_m0 import server_step as SS
from livetips_m0 import team_settings as TS

ACME, HOOLI, PERSONAL = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "99999999-9999-9999-9999-999999999999", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
T1, T2, T3 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"


def org(oid, kind="team", role="member", c_level=False, leads=(), teams=True, policy="off", name="Acme"):
    g = {"id": oid, "name": name, "kind": kind, "org_role": role, "plan": "team", "c_level": c_level,
         "leads_teams": list(leads), "flags": {"teams": teams}}
    if policy is not None:
        g["analysis"] = {"policy": policy, "evidence_since": "2026-12-04T10:15:30.123456+00:00" if policy == "evidence" else None,
                         "epoch": 1, "default_preset": "regular", "preset": "regular", "preset_source": "org_default_no_team",
                         "team_types": [], "project_types": []}
    return g


def me(*orgs):
    return {"user": {"id": "u1", "email": "mike@example.com", "name": "Mike"}, "organizations": list(orgs)}


# --- 1) who sees which control (10.3, 6.1 "Who switches it", Decision 3 (a)) -------------------------------------------------

@pytest.mark.parametrize("role", ["owner", "admin"])
def test_owner_and_admin_set_every_team_the_default_and_the_leads_view(role):
    c = TS.controls(org(ACME, role=role))
    assert c["all_teams"] and c["org_default"] and c["lead_view"] and c["any"]
    assert TS.sets_team(c, T1) and TS.sets_team(c, T3.upper())            # ids in any case


def test_c_level_by_flag_gets_the_same_and_a_team_lead_only_their_own_teams():
    c = TS.controls(org(ACME, role="member", c_level=True))
    assert c["all_teams"] and c["org_default"] and c["lead_view"]
    lead = TS.controls(org(ACME, role="member", leads=[T1.upper()]))
    assert not lead["all_teams"] and TS.sets_team(lead, T1) and not TS.sets_team(lead, T2)
    assert not lead["org_default"] and not lead["lead_view"] and lead["any"]
    # /v1/me may name a led team as an object with its id
    assert TS.sets_team(TS.controls(org(ACME, leads=[{"id": T2, "name": "Support"}])), T2)


def test_a_member_sets_nothing_and_a_personal_space_has_no_team_controls():
    m = TS.controls(org(ACME, role="member"))
    assert m == {"all_teams": False, "led_teams": [], "org_default": False, "lead_view": False, "any": False}
    assert not TS.sets_team(m, T1)
    assert not TS.controls(org(PERSONAL, kind="personal", role="owner", policy=None))["any"]
    no_teams = TS.controls(org(ACME, role="owner", teams=False))
    assert not no_teams["all_teams"] and no_teams["org_default"] and no_teams["lead_view"]    # no team types to set, the rest stays
    unflagged = org(ACME, role="owner")
    del unflagged["flags"]                                                  # a /v1/me with no flags: teams are off, as on the Mac
    assert not TS.controls(unflagged)["all_teams"] and TS.controls(unflagged)["lead_view"]


def test_the_page_lists_only_the_organizations_with_a_control_in_me_order():
    mixed = me(org(PERSONAL, kind="personal", role="owner", policy=None), org(ACME, role="member"),
               org(HOOLI, role="member", leads=[T2], name="Hooli"))
    assert [o["id"] for o in TS.orgs_of(mixed)] == [HOOLI] and TS.orgs_of(mixed)[0]["name"] == "Hooli"
    assert TS.orgs_of(me(org(PERSONAL, kind="personal", role="owner", policy=None), org(ACME, role="member"))) == []
    assert TS.orgs_of(None) == [] and TS.orgs_of({"organizations": "x"}) == []


def test_teams_in_name_order_and_a_lead_gets_only_their_own():
    raw = [{"id": T2, "name": "Support", "team_type": "support"}, {"id": T1, "name": "Field", "team_type": None},
           {"id": T3, "name": "Accounts"}, {"name": "No id"}]
    owner, lead = TS.controls(org(ACME, role="owner")), TS.controls(org(ACME, leads=[T1]))
    assert [t["name"] for t in TS.teams_of(raw, owner)] == ["Accounts", "Field", "Support"]
    assert [t["id"] for t in TS.teams_of(raw, lead)] == [T1]
    by = {t["id"]: t["team_type"] for t in TS.teams_of(raw, owner)}
    assert by == {T2: "support", T1: None, T3: None}                       # null and missing: the organization default


# --- 2) the levels, the plan and the evidence confirmation -------------------------------------------------------------------

def test_choices_and_steps_follow_the_plan():
    on = lambda cs: [c["level"] for c in cs if c["enabled"]]
    assert [c["level"] for c in TS.choices("off", True)] == ["off", "scores", "evidence"]
    assert on(TS.choices("off", True)) == ["off", "scores", "evidence"] and on(TS.choices("off", False)) == ["off"]
    assert on(TS.choices("scores", False)) == ["off", "scores"] and on(TS.choices("evidence", False)) == ["off", "scores", "evidence"]
    assert TS.step("off", "scores", False) == "needs_plan" and TS.step("scores", "evidence", False) == "needs_plan"
    assert TS.step("evidence", "off", False) == "send" and TS.step("scores", "off", False) == "send"
    assert TS.step("scores", "scores", True) == "nothing" and TS.step("off", "scores", True) == "send"
    assert TS.step("off", "evidence", True) == "confirm" and TS.step("scores", "evidence", True) == "confirm"
    assert TS.step("evidence", "scores", True) == "send"


def test_the_switch_turns_the_view_on_at_scores_never_at_evidence():
    assert TS.toggled(True, "off") == "scores" and TS.toggled(True, "evidence") == "evidence" and TS.toggled(True, "scores") == "scores"
    assert TS.toggled(False, "evidence") == "off" and TS.toggled(False, "scores") == "off"
    assert TS.step("off", TS.toggled(True, "off"), True) == "send" and TS.step("off", TS.toggled(True, "off"), False) == "needs_plan"


def test_evidence_has_no_body_until_the_box_is_ticked():
    assert TS.policy_body("evidence", False) is None
    assert TS.policy_body("evidence", True) == {"policy": "evidence", "evidence_consent": True}
    assert TS.policy_body("off", False) == {"policy": "off"} and TS.policy_body("scores", True) == {"policy": "scores"}
    assert TS.policy_body("everything", True) is None                      # a level this app does not know


def test_team_type_and_default_bodies_check_the_presets_file():
    keys = [p["key"] for p in TS.presets("en")]
    assert "regular" in keys and "sales" in keys
    assert TS.team_type_body("sales") == {"team_type": "sales"} and TS.team_type_body(None) == {"team_type": None}
    assert TS.team_type_body("nonsense") is None and TS.default_body("support") == {"default_preset": "support"}
    assert TS.default_body("nonsense") is None
    uk = {p["key"]: p for p in TS.presets("uk")}
    assert uk["regular"]["name"] == "Звичайний" and uk["regular"]["when"]


def test_the_servers_answers():
    st = TS.state_of({"policy": "scores", "default_preset": "support", "evidence_since": None, "epoch": 3})
    assert st == {"policy": "scores", "default_preset": "support", "evidence_since": None, "epoch": 3}
    assert TS.state_of({"policy": "scores"})["default_preset"] == "regular"
    assert TS.state_of({"policy": "all"}) is None and TS.state_of("x") is None       # a level this app does not know: none
    assert TS.problem_key(200, {}) is None and TS.problem_key(204, None) is None
    assert TS.problem_key(403, {"type": "plan"}) == "team.err.plan" and TS.problem_key(403, {"type": "role"}) == "team.only_leads"
    assert TS.problem_key(500, {}) == "team.err.server" and TS.problem_key(422, None) == "team.err.server"


# --- 3) the steps against a fake server ----------------------------------------------------------------------------------------

class Api:
    """GET /v1/me, GET and PATCH /v1/orgs/{id}/analysis and /teams/{team}; records every request."""

    def __init__(self, orgs, analysis=None, teams=None, patch=(200, None), down=False):
        self.me, self.sent, self.down = me(*orgs), [], down
        self.analysis = analysis or {"policy": "off", "default_preset": "regular", "evidence_since": None, "epoch": 1}
        self.teams, self.patch = teams if teams is not None else [], patch

    def call(self, method, path, body=None, **kw):
        if self.down:
            raise CS.Offline("no network")
        self.sent.append((method, path, json.loads(body) if body else None))
        if method == "GET" and path == "/v1/me":
            return 200, json.dumps(self.me).encode()
        if method == "GET" and path.endswith("/analysis"):
            return 200, json.dumps(self.analysis).encode()
        if method == "GET" and path.endswith("/teams"):
            return 200, json.dumps(self.teams).encode()
        if method == "PATCH":
            code, o = self.patch
            if code == 200:
                if path.endswith("/analysis"):
                    self.analysis = {**self.analysis, **json.loads(body)}
                o = o if o is not None else (self.analysis if path.endswith("/analysis") else {})
            return code, json.dumps(o or {}).encode()
        return 404, b"{}"

    def patches(self):
        return [s for s in self.sent if s[0] == "PATCH"]


def step(api, op, **a):
    return TS.step_of(api, dict(a, op=op))


def test_orgs_op_lists_the_organizations_with_their_controls():
    api = Api([org(ACME, role="owner"), org(PERSONAL, kind="personal", role="owner", policy=None)])
    out = step(api, "orgs")
    assert out["ok"] and [o["id"] for o in out["orgs"]] == [ACME] and out["orgs"][0]["controls"]["lead_view"] is True
    assert api.sent == [("GET", "/v1/me", None)]


def test_view_reads_the_servers_settings_not_the_cached_block_and_the_teams_the_person_may_set():
    teams = [{"id": T2, "name": "Support", "team_type": "support"}, {"id": T1, "name": "Field"}]
    api = Api([org(ACME, leads=[T1])], analysis={"policy": "scores", "default_preset": "sales", "evidence_since": None, "epoch": 2}, teams=teams)
    out = step(api, "view", org=ACME.upper(), lang="en")
    assert out["ok"] and out["state"]["policy"] == "scores" and out["state"]["default_preset"] == "sales"
    assert [t["id"] for t in out["teams"]] == [T1]                          # a lead sees only their team
    assert out["controls"]["lead_view"] is False and any(p["key"] == "support" for p in out["presets"])
    paths = [p for _, p, _ in api.sent]
    assert f"/v1/orgs/{ACME}/analysis" in paths and f"/v1/orgs/{ACME}/teams" in paths


def test_view_of_an_organization_with_no_control_asks_nothing_about_it():
    api = Api([org(ACME, role="member")])
    out = step(api, "view", org=ACME)
    assert out == {"ok": False, "error": "not_allowed"} and [p for _, p, _ in api.sent] == ["/v1/me"]
    assert step(api, "view", org="not-an-id") == {"ok": False, "error": "not_allowed"}


def test_set_level_sends_the_policy_and_evidence_only_with_the_consent():
    api = Api([org(ACME, role="owner")])
    out = step(api, "set_level", org=ACME, level="scores")
    assert out["ok"] and out["state"]["policy"] == "scores" and api.patches() == [("PATCH", f"/v1/orgs/{ACME}/analysis", {"policy": "scores"})]
    refused = step(api, "set_level", org=ACME, level="evidence", confirmed=False)
    assert refused == {"ok": False, "error": "needs_confirm"} and len(api.patches()) == 1
    done = step(api, "set_level", org=ACME, level="evidence", confirmed=True)
    assert done["ok"] and api.patches()[-1][2] == {"policy": "evidence", "evidence_consent": True}
    assert step(api, "set_level", org=ACME, level="nope")["error"] == "bad_level"


def test_only_the_organization_default_and_the_lead_view_belong_to_a_manager():
    lead = Api([org(ACME, leads=[T1])])
    assert step(lead, "set_level", org=ACME, level="scores")["error"] == "not_allowed"
    assert step(lead, "set_default", org=ACME, preset="sales")["error"] == "not_allowed"
    assert lead.patches() == []
    owner = Api([org(ACME, role="owner")])
    out = step(owner, "set_default", org=ACME, preset="sales")
    assert out["ok"] and owner.patches() == [("PATCH", f"/v1/orgs/{ACME}/analysis", {"default_preset": "sales"})]
    assert step(owner, "set_default", org=ACME, preset="nonsense")["error"] == "bad_preset" and len(owner.patches()) == 1


def test_set_team_type_for_a_team_the_person_may_set_and_back_to_the_default():
    lead = Api([org(ACME, leads=[T1])])
    assert step(lead, "set_team", org=ACME, team=T2, preset="sales")["error"] == "not_allowed" and lead.patches() == []
    ok = step(lead, "set_team", org=ACME, team=T1.upper(), preset="sales")
    assert ok["ok"] and lead.patches() == [("PATCH", f"/v1/orgs/{ACME}/teams/{T1}", {"team_type": "sales"})]
    back = step(lead, "set_team", org=ACME, team=T1, preset=None)
    assert back["ok"] and lead.patches()[-1][2] == {"team_type": None}
    assert step(lead, "set_team", org=ACME, team=T1, preset="nonsense")["error"] == "bad_preset"
    assert step(lead, "set_team", org=ACME, team="../x", preset="sales")["error"] == "not_allowed"


def test_a_refused_write_names_the_problem_for_the_page():
    plan = Api([org(ACME, role="owner")], patch=(403, {"type": "plan"}))
    assert step(plan, "set_level", org=ACME, level="scores") == {"ok": False, "problem": "team.err.plan", "code": 403}
    role = Api([org(ACME, role="owner")], patch=(403, {"type": "role"}))
    assert step(role, "set_level", org=ACME, level="off")["problem"] == "team.only_leads"
    bad = Api([org(ACME, role="owner")], patch=(500, {"detail": "boom"}))
    out = step(bad, "set_default", org=ACME, preset="sales")
    assert out["problem"] == "team.err.server" and out["code"] == 500 and out["ok"] is False


def test_the_core_runs_through_run_step_signed_in_only():
    out = SS.run_step({"op": "orgs"}, "https://api.example.test", "test", lambda a, r: TS.step_of(a, r))
    assert out == {"ok": False, "error": "not signed in", "signed_in": False}
    assert TS.OPS == ("orgs", "view", "set_level", "set_default", "set_team", "lead_items", "set_lead_items")    # PB-451 adds the owner's switch
