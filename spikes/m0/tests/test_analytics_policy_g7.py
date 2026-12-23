"""Parity G7: the organization's signed analytics policy (D45, Rights.analyticsPolicy) and the daily settings_snapshot
of the Windows client. The policy comes only from records that verify for this person and device; the snapshot holds
types, yes or no and buckets, never a name, a key or an address. Example people: Mike and Emily.
"""
import json
import time
from pathlib import Path

import pytest

from livetips_m0 import analytics as an
from livetips_m0 import app_settings
from livetips_m0 import pn_account as A

T = pytest.importorskip("test_pn_account")
REPO = Path(__file__).resolve().parents[3]
RULES = REPO / "rules"
NOW = 1797854400.0          # 2026-12-21T12:00:00Z
TEAM = "e" * 32


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setenv("LT_SUPPORT_DIR", str(d))
    monkeypatch.setattr(an, "RULES", RULES)
    monkeypatch.setattr(app_settings, "SCHEMA_PATH", RULES / "settings.schema.json")
    an._CAT.update(path=None, cat=None)
    return d


def cache(*recs, **extra):
    return dict({"orgs": [T.jws(r) for r in recs], "fetched_at": A.iso(time.time())}, **extra)


def test_the_policy_comes_from_the_signed_records_only():
    team = T.ent_record(org=TEAM)
    team["usage_analytics"] = "on"
    me = T.ent_record()
    me["usage_analytics"] = "everything"          # not a value of the contract: dropped
    c = cache(me, team, default_org=T.ORG, org_names={TEAM: "Acme"})
    r = A.resolve(c, T.USER, T.DEVICE, time.time(), T.KEYS)
    assert r["analytics_policy"] == {TEAM: "on"}
    assert r["default_org"] == T.ORG and r["analytics_orgs"] == ["Acme"]
    # a record signed by another key, or for another device, gives nothing
    forged = cache(T.ent_record(org=TEAM, device="f" * 32))
    assert A.resolve(forged, T.USER, T.DEVICE, time.time(), T.KEYS)["analytics_policy"] == {}
    # signed out: no policy and no organization
    out = A.resolve(c, None, None, time.time(), T.KEYS)
    assert out["analytics_policy"] == {} and out["default_org"] == "" and out["analytics_orgs"] == []


def test_member_choice_names_no_organization():
    team = T.ent_record(org=TEAM)
    team["usage_analytics"] = "member_choice"
    r = A.resolve(cache(T.ent_record(), team, org_names={TEAM: "Acme"}), T.USER, T.DEVICE, time.time(), T.KEYS)
    assert r["analytics_policy"] == {TEAM: "member_choice"} and r["analytics_orgs"] == []


def test_status_keeps_the_default_org_and_team_names_for_op_rights(tmp_path):
    srv = T.Fake()

    class Srv:
        def call(self, method, path, body=None, token=None, headers=None):
            st, o = srv.answer(method, path, body, "Bearer " + (token or ""))
            return st, o, {}
    me = {"user": {"id": T.USER, "email": "mike@example.com", "name": "Mike"}, "default_org_id": T.ORG,
          "organizations": [{"id": T.ORG, "name": "Mike", "kind": "personal", "org_role": "owner", "plan": "solo"},
                            {"id": TEAM, "name": "Acme", "kind": "team", "org_role": "member", "plan": "team"}]}
    orig = srv.answer
    srv.answer = lambda m, p, b, a: (200, me) if p == "/v1/me" else orig(m, p, b, a)
    team = T.ent_record(org=TEAM)
    team["usage_analytics"] = "on"
    srv.records = [T.ent_record(), team]
    out = A.account_and_rights(Srv(), tmp_path, T.KEYS, T.access_token(), {"user_id": T.USER, "device_id": T.DEVICE}, time.time())
    assert out["rights"]["analytics_policy"] == {TEAM: "on"} and out["rights"]["analytics_orgs"] == ["Acme"]
    c = A.read_cache(tmp_path)
    assert c["default_org"] == T.ORG and c["org_names"] == {TEAM: "Acme"}
    later = A.run({"op": "rights", "session": {"user_id": T.USER, "device_id": T.DEVICE}}, "http://127.0.0.1:9", T.KEYS, tmp_path, "0.1.0")
    assert later["rights"]["default_org"] == T.ORG and later["rights"]["analytics_policy"] == {TEAM: "on"}


def test_an_org_policy_on_sends_its_events_with_the_switch_off(data):
    an.consent(data, False, {}, None, {}, NOW)
    assert an.track(data, "risk_added", {}, policy={TEAM: "on"}, default_org=TEAM, signed_in=True, now=NOW)["queued"]
    assert not an.track(data, "risk_added", {}, policy={TEAM: "member_choice"}, default_org=TEAM, signed_in=True, now=NOW)["queued"]


def test_settings_snapshot_is_types_and_buckets_once_a_day(data):
    (data / "settings.json").write_text(json.dumps({"appearance": "dark", "uiLanguage": "uk"}), encoding="utf-8")
    (data / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Acme rollout", "slug": "acme", "serverSync": True}, {"name": "Sample", "slug": "sample", "sample": True},
        {"name": "Mike's board", "slug": "board"}]}), encoding="utf-8")
    facts = {"google": True, "notion": False, "hubspot": True, "calendars": 3}
    p = an.snapshot_props(data, facts, "uk")
    assert p["theme"] == "dark" and p["ui_lang"] == "uk" and p["server_sync"] is True
    assert p["projects"] == "2-5" and p["calendars"] == "2-5" and p["google"] is True and p["hubspot"] is True
    assert p["route_live"] in ("claude", "claude_api", "codex", "openai_api", "gemini", "local", "none")
    assert "Acme" not in json.dumps(p) and "Mike" not in json.dumps(p)
    assert an.snapshot(data, facts, "uk", True, {}, None, now=NOW)["queued"]
    assert an.snapshot(data, facts, "uk", True, {}, None, now=NOW + 60)["why"] == "not_due"
    assert an.snapshot(data, facts, "uk", True, {}, None, now=NOW + 86400)["queued"]
    assert an.snapshot(data, facts, "uk", True, {}, None, force=True, now=NOW + 86460)["queued"]
    an.seal(data, an.header_of(data, app_version="0.25.0", ui_lang="uk", line="prod", now=NOW), NOW + 86500)
    events = [e for b in an.batches(data) for e in an.read_batch(b)[1]["events"] if e["e"] == "settings_snapshot"]
    assert len(events) == 3 and events[0]["p"]["projects"] == "2-5"
