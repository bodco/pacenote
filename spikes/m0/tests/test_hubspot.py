"""F4: HubSpot in the core, against a fake HubSpot (no network). Cases come from the Mac's CoreChecks (crm087, the
Call engagement checks, CRMPicker) and rules/crm.yaml."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import hubspot  # noqa: E402
from livetips_m0.hubspot import CRMError, HubSpot  # noqa: E402

KEY = "test-hubspot-key"


class FakeHubSpot:
    """A small HubSpot: companies, contacts, deals, pipelines, notes, tasks and calls kept in memory."""

    def __init__(self, portal="4242"):
        self.portal = portal
        self.log, self.bodies, self.headers = [], [], []
        self.replies = []            # queued (code, obj, headers) that win over the model
        self.calls, self.assoc, self.objects = {}, {}, {}
        self.deals = {"D1": {"dealname": "Orbit renewal", "dealstage": "s2", "amount": "12000", "closedate": "2027-01-31T00:00:00Z",
                             "hubspot_owner_id": "9", "hs_next_step": "Send the offer", "hs_lastmodifieddate": "2026-12-01",
                             "hs_is_closed": "false", "pipeline": "default"},
                      "D0": {"dealname": "Old pilot", "dealstage": "won", "hs_lastmodifieddate": "2026-12-10", "hs_is_closed": "true"}}
        self.n = 100

    def _id(self):
        self.n += 1
        return str(self.n)

    def __call__(self, method, url, headers, body):
        path = url.replace(hubspot.BASE, "")
        self.log.append(f"{method} {path}")
        self.headers.append(headers)
        b = json.loads(body) if body else None
        if b is not None:
            self.bodies.append(b)
        if self.replies:
            code, obj, h = self.replies.pop(0)
            return code, h, json.dumps(obj).encode()
        code, obj = self.route(method, path.split("?")[0], b, path)
        return code, {}, json.dumps(obj).encode()

    def route(self, method, p, b, full):
        if p == "/account-info/v3/details":
            return 200, {"portalId": int(self.portal), "dataHostingLocation": "eu1"}
        if p == "/crm/v3/owners":
            return 200, {"results": [{"id": "9", "firstName": "Mike", "lastName": "Brown", "email": "mike@pacenote.example"}]}
        if p == "/crm/v3/objects/contacts/search":
            if "query" in b:
                return 200, {"results": [{"id": "P1", "properties": {"firstname": "Emily", "lastname": "Clark",
                                                                     "email": "emily@northwind.example", "company": "Northwind"}}]}
            emails = [g["filters"][0]["value"] for g in b["filterGroups"]]
            out = [{"id": "P1", "properties": {"firstname": "Emily", "lastname": "Clark", "email": "emily@northwind.example",
                                               "jobtitle": "CTO"}}] if "emily@northwind.example" in emails else []
            return 200, {"results": out}
        if p == "/crm/v3/objects/companies/search":
            v = b["filterGroups"][0]["filters"][0]["value"]
            ok = v in ("northwind.example", "Northwind")
            return 200, {"results": [{"id": "C1", "properties": {"name": "Northwind", "domain": "northwind.example"}}] if ok else []}
        if p == "/crm/v4/objects/companies/C1/associations/deals":
            return 200, {"results": [{"toObjectId": "D0"}, {"toObjectId": "D1"}]}
        if p == "/crm/v3/objects/deals/batch/read":
            return 200, {"results": [{"id": i["id"], "properties": self.deals[i["id"]]} for i in b["inputs"]]}
        if p == "/crm/v3/pipelines/deals":
            return 200, {"results": [{"stages": [{"id": "s2", "label": "Proposal"}, {"id": "won", "label": "Closed won"}]}]}
        m = re.fullmatch(r"/crm/v4/objects/(\w+)/(\w+)/associations/(\w+)", p)
        if m and method == "GET":
            if m.group(3) == "notes" and m.group(1) == "deals":
                return 200, {"results": [{"toObjectId": "N1"}]}
            if m.group(3) == "tasks" and m.group(1) == "deals":
                return 200, {"results": [{"toObjectId": "T1"}]}
            return 200, {"results": []}
        if p == "/crm/v3/objects/notes/batch/read":
            return 200, {"results": [{"id": "N1", "properties": {"hs_note_body": "<p>Intro <b>call</b></p>", "hs_timestamp": "2026-11-20T10:00:00Z"}}]}
        if p == "/crm/v3/objects/tasks/batch/read":
            return 200, {"results": [{"id": "T1", "properties": {"hs_task_subject": "Send the contract", "hs_timestamp": "2026-12-24",
                                                                 "hs_task_status": "NOT_STARTED"}}]}
        m = re.fullmatch(r"/crm/v3/objects/deals/(\w+)", p)
        if m:
            d = self.deals.get(m.group(1))
            if not d:
                return 404, {"message": "not found"}
            if method == "PATCH":
                d.update(b["properties"])
            return 200, {"id": m.group(1), "properties": d}
        if p == "/crm/v3/objects/calls/search":
            ext = b["filterGroups"][0]["filters"][0]["value"]
            found = [cid for cid, c in self.calls.items() if c.get("hs_call_external_id") == ext]
            return 200, {"results": [{"id": found[0]}] if found else []}
        if p == "/crm/v3/objects/calls" and method == "POST":
            cid = self._id()
            self.calls[cid] = dict(b["properties"])
            self.assoc[cid] = [f"{a['to']['id']}#{a['types'][0]['associationTypeId']}" for a in b.get("associations") or []]
            return 201, {"id": cid}
        m = re.fullmatch(r"/crm/v3/objects/calls/(\w+)", p)
        if m:
            cid = m.group(1)
            if cid not in self.calls:
                return 404, {"message": "not found"}
            if method == "PATCH":
                self.calls[cid].update(b["properties"])
            if method == "DELETE":
                del self.calls[cid]
                return 204, {}
            return 200, {"id": cid, "properties": self.calls.get(cid, {})}
        if re.fullmatch(r"/crm/v4/objects/calls/\w+/associations/default/\w+/\w+", p):
            return 200, {}
        if p in ("/crm/v3/objects/notes", "/crm/v3/objects/tasks") and method == "POST":
            oid = self._id()
            self.objects[oid] = {"type": p.rsplit("/", 1)[1], **b}
            return 201, {"id": oid}
        m = re.fullmatch(r"/crm/v3/objects/(notes|tasks)/(\w+)", p)
        if m and method == "DELETE":
            self.objects.pop(m.group(2), None)
            return 204, {}
        if re.fullmatch(r"/crm/v3/objects/contacts/\w+", p):
            return 200, {"id": "P1", "properties": {"firstname": "Emily", "lastname": "Clark", "email": "emily@northwind.example"}}
        if re.fullmatch(r"/crm/v3/objects/companies/\w+", p):
            return 200, {"id": "C1", "properties": {"name": "Northwind", "domain": "northwind.example"}}
        return 404, {"message": "no route " + p}


def hs(fake, **kw):
    return HubSpot(KEY, http=fake, sleep=lambda s: fake.log.append(f"sleep {s}"), **kw)


def call_files(tmp: Path):
    md = tmp / "2026-12-18-1400-orbit-renewal.md"
    md.write_text("# Live transcript: Orbit renewal\n\n- Start: 2026-12-18 14:00:00\n\n"
                  "[00:00:05] Mike (en): Hello Emily\n[00:30:00] Emily (en): SECRET WORDS from the call\n", encoding="utf-8")
    (tmp / "2026-12-18-1400-orbit-renewal.notes.md").write_text(
        "# Orbit renewal\n\n## Meeting notes\n### TL;DR\nThe renewal is **agreed** in principle.\n### Recap\n"
        "1. **Budget.** Emily approved the budget.\n### Decisions\n- [00:10:00] **Emily Clark**: renew for a year\n"
        "### Action items\n- [00:20:00] **Mike**: send the offer by Friday\n", encoding="utf-8")
    return md


def test_retry_after_then_success():
    f = FakeHubSpot()
    f.replies = [(429, {}, {"retry-after": "2"})]
    c = hs(f).find_company(domain="northwind.example")
    assert c["name"] == "Northwind" and "sleep 2.0" in f.log and len([x for x in f.log if not x.startswith("sleep")]) == 2


def test_429_three_times_then_busy_with_backoff():
    f = FakeHubSpot()
    f.replies = [(429, {}, {})] * 4
    try:
        hs(f).portal_id()
        assert False
    except CRMError as e:
        assert e.code == 429
    assert [x for x in f.log if x.startswith("sleep")] == ["sleep 1.0", "sleep 2.0", "sleep 4.0"]


def test_401_is_one_error_no_retry():
    f = FakeHubSpot()
    f.replies = [(401, {"message": "bad"}, {})]
    try:
        hs(f).test_connection()
        assert False
    except CRMError as e:
        assert e.code == 401 and "service key" in e.message
    assert len(f.log) == 1


def test_403_names_the_scope():
    f = FakeHubSpot()
    f.replies = [(403, {"message": "This app hasn't been granted all required scopes: crm.objects.deals.read"}, {})]
    try:
        hs(f).deal("1")
        assert False
    except CRMError as e:
        assert e.scope == "crm.objects.deals.read"


def test_key_goes_as_bearer_only():
    f = FakeHubSpot()
    a = hs(f).test_connection()
    assert a["portal_id"] == "4242" and a["portal"] == "HubSpot 4242 (eu1)" and a["user"] == "Mike Brown"
    assert all(h["Authorization"] == "Bearer " + KEY for h in f.headers)
    assert KEY not in json.dumps(f.bodies) and not any(KEY in x for x in f.log)


def test_snapshot_and_client_domains():
    md = hubspot.snapshot("HubSpot", {"id": "1", "name": "Northwind", "domain": "northwind.example"}, None,
                          [{"id": "2", "name": "Emily Clark", "email": "emily@northwind.example", "role": "CTO"}],
                          [{"kind": "note", "when": "2026-10-01", "text": "Intro call", "done": True}], 1_800_000_000)
    assert "Company: Northwind (northwind.example)" in md and "Emily Clark, CTO" in md and "Deal: none linked" in md
    assert "- Taken: " in md and chr(0x2014) not in md
    assert hubspot.client_domains(["ann@orbit.example", "me@volya.example", "x@gmail.com"], {"volya.example"}) == ["orbit.example"]


def test_deals_pick_open_and_stage_names():
    ds = hs(FakeHubSpot()).deals("C1")
    assert [d["id"] for d in ds] == ["D0", "D1"]           # newest change first
    open_ = next(d for d in ds if d["open"])
    assert open_["id"] == "D1" and open_["stage_name"] == "Proposal" and open_["close_date"] == "2027-01-31"


def test_activity_strips_html_and_splits_tasks():
    acts = hs(FakeHubSpot()).recent_activity([("deals", "D1")])
    note = next(a for a in acts if a["kind"] == "note")
    task = next(a for a in acts if a["kind"] == "task")
    assert note["text"] == "Intro call" and note["done"] and not task["done"]


def test_picker_search_needs_two_letters():
    f = FakeHubSpot()
    assert hs(f).search_contacts("e") == [] and f.log == []
    r = hs(f).search_contacts("Emily")
    assert r[0]["id"] == "P1" and r[0]["company"] == "Northwind"


def test_call_upsert_create_update_dedupe_and_stale_id():
    f = FakeHubSpot()
    h = hs(f, owner_id="9")
    refs = [("deals", "D1"), ("companies", "C1"), ("contacts", "P1"), ("tickets", "X")]
    body = hubspot.call_body(["Budget approved"], [], ["Emily Clark"], "", "k1")
    props = hubspot.call_props("k1", "Orbit renewal", 1_800_000_000, 1_800_000, body)
    r1 = h.upsert_call(props, "k1", "", refs)
    c = f.calls[r1["id"]]
    assert r1["created"] and len(f.calls) == 1
    assert c["hs_call_duration"] == "1800000" and c["hs_call_direction"] == "OUTBOUND" and c["hs_call_status"] == "COMPLETED"
    assert c["hs_call_disposition"] == hubspot.CONNECTED and c["hs_call_external_id"] == "pacenote:k1" and c["hubspot_owner_id"] == "9"
    assert set(f.assoc[r1["id"]]) == {"D1#206", "C1#182", "P1#194"}
    props2 = hubspot.call_props("k1", "Orbit renewal", 1_800_000_000, 1_800_000,
                                hubspot.call_body(["Budget approved", "Legal review next"], [], [], "", "k1"))
    r2 = h.upsert_call(props2, "k1", r1["id"], refs)
    assert r2["id"] == r1["id"] and not r2["created"] and len(f.calls) == 1
    assert "Legal" in f.calls[r1["id"]]["hs_call_body"] and "Legal" not in r2["old"]["hs_call_body"]
    assert any(x.startswith("PUT /crm/v4/objects/calls/") and x.endswith("/contacts/P1") for x in f.log)
    r3 = h.upsert_call(props2, "k1", "", refs)            # the stored id is lost: found by the Pacenote call id
    assert r3["id"] == r1["id"] and not r3["created"] and len(f.calls) == 1
    f2 = FakeHubSpot()
    r4 = hs(f2).upsert_call(props, "k2", "999", [])        # a stored id deleted in HubSpot makes a new Call
    assert r4["created"] and len(f2.calls) == 1


def test_call_create_5xx_then_found_by_search():
    f = FakeHubSpot()
    f.calls["77"] = {"hs_call_external_id": "pacenote:k9"}
    f.replies = [(200, {"results": []}, {}), (502, {"message": "bad gateway"}, {})]   # search: none, then POST fails
    r = hs(f).upsert_call(hubspot.call_props("k9", "t", 0, 0, ""), "k9", "", [])
    assert r == {"id": "77", "created": True, "old": {}}


def test_call_body_escapes_and_has_no_transcript():
    b = hubspot.call_body(["a <b> & c"], [], [], "", "k")
    assert "a &lt;b&gt; &amp; c" in b and "Pacenote call id: k" in b


def test_notes_parts():
    n = hubspot.notes_parts("### TL;DR\nIt is **agreed**.\n### Recap\n1. **Budget.** ok\n### Decisions\n- [00:01:00] **Emily**: yes\n"
                            "### Action items\n- [00:02:00] **Mike**: send it\n")
    assert n["tldr"] == "It is agreed." and n["recap"] == ["Budget. ok"]
    assert n["decisions"] == ["Emily: yes"] and n["actions"] == ["Mike: send it"]


def test_link_plan_apply_undo_end_to_end(tmp_path):
    md = call_files(tmp_path)
    f = FakeHubSpot()
    r = hubspot.link(md, hs(f), ["emily@northwind.example", "mike@pacenote.example"], {"pacenote.example"}, now=1_800_000_000)
    rec = r["link"]
    assert rec["portalId"] == "4242" and rec["companyId"] == "C1" and rec["dealId"] == "D1" and rec["contactIds"] == ["P1"]
    snap = hubspot.snap_path(md).read_text(encoding="utf-8")
    assert "## Deal: Orbit renewal" in snap and "- Stage: Proposal" in snap and "## Open tasks" in snap
    assert KEY not in hubspot.link_path(md).read_text(encoding="utf-8")
    p = hubspot.plan(md)
    assert [x["id"] for x in p["rows"]] == ["note", "call", "deal", "task", "transcript"]
    assert p["summary"][0] == "The renewal is agreed in principle." and p["next_steps"] == ["Mike: send the offer by Friday"]
    out = hubspot.apply(md, hs(f), ["note", "call", "deal", "task"], due="2026-12-24", now=1_800_000_100)
    assert out["ok"] and out["done"] == ["note", "call", "deal", "task"]
    assert "SECRET WORDS" not in json.dumps(f.bodies)       # no transcript without the tick
    assert f.deals["D1"]["hs_next_step"] == "Mike: send the offer by Friday"
    log = json.loads(hubspot.log_path(md).read_text(encoding="utf-8"))
    assert [x["object"] for x in log] == ["notes", "calls", "deals", "tasks"] and all(x["portal"] == "4242" for x in log)
    assert log[2]["old"] == {"hs_next_step": "Send the offer"}
    cid = json.loads(hubspot.link_path(md).read_text(encoding="utf-8"))["callId"]
    assert cid in f.calls
    assert f.calls[cid]["hs_call_duration"] == "1800000"
    assert hubspot.view(md, now=1_800_000_200)["can_undo"]
    u = hubspot.undo(md, hs(f), now=1_800_000_200)
    assert u["ok"] and not f.calls and not f.objects and f.deals["D1"]["hs_next_step"] == "Send the offer"
    assert not hubspot.view(md, now=1_800_000_300)["can_undo"]


def test_transcript_only_when_ticked(tmp_path):
    md = call_files(tmp_path)
    f = FakeHubSpot()
    hubspot.link(md, hs(f), ["emily@northwind.example"])
    hubspot.apply(md, hs(f), ["note"], with_transcript=True)
    assert "SECRET WORDS" in json.dumps(f.bodies[-1])
    hubspot.apply(md, hs(f), ["call"], with_transcript=True)
    assert "SECRET WORDS" not in json.dumps(f.bodies[-1])   # the Call never carries transcript text


def test_other_portal_writes_nothing(tmp_path):
    md = call_files(tmp_path)
    hubspot.link(md, hs(FakeHubSpot()), ["emily@northwind.example"])
    f = FakeHubSpot(portal="5555")
    out = hubspot.apply(md, hs(f), ["note", "call"])
    assert out == {"ok": False, "error": "other_portal"} and all(x.startswith("GET /account-info") for x in f.log)


def test_undo_window_is_24_hours(tmp_path):
    md = call_files(tmp_path)
    f = FakeHubSpot()
    hubspot.link(md, hs(f), ["emily@northwind.example"])
    hubspot.apply(md, hs(f), ["note"], now=1_800_000_000)
    assert hubspot.undo(md, hs(f), now=1_800_000_000 + 25 * 3600) == {"ok": False, "error": "too_late"}


def test_cli_without_key_and_view(tmp_path, capsys, monkeypatch):
    md = call_files(tmp_path)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("{}"))
    hubspot.main(["test"])
    assert json.loads(capsys.readouterr().out) == {"ok": False, "error": "no_key"}
    hubspot.main(["view", "--md", str(md)])
    v = json.loads(capsys.readouterr().out)
    assert v["ok"] and not v["linked"]


def test_for_prepare_pops_the_key_and_writes_the_snapshot(tmp_path, monkeypatch):
    f = FakeHubSpot()
    monkeypatch.setattr(hubspot, "HubSpot", lambda key: HubSpot(key, http=f, sleep=lambda s: None))
    env = {"PN_HUBSPOT": json.dumps({"key": KEY})}
    base = tmp_path / "prep-2026-12-18-1400-orbit"
    p = hubspot.for_prepare({"base": str(base), "context": "Call with emily@northwind.example"}, env)
    assert "PN_HUBSPOT" not in env and p and Path(p).read_text(encoding="utf-8").startswith("# From CRM (HubSpot)")
    assert hubspot.for_prepare({"base": str(base)}, {"PN_HUBSPOT": json.dumps({"key": KEY})}) is None


def test_prepare_drops_the_key_before_any_child(monkeypatch):
    from livetips_m0 import sheetcall
    seen = {}
    monkeypatch.setenv("PN_HUBSPOT", json.dumps({"key": KEY}))
    monkeypatch.setattr(sheetcall, "claude_signed_in", lambda cli: seen.setdefault("env", "PN_HUBSPOT" in __import__("os").environ))
    sheetcall.prepare({"route": "code", "claude": "claude", "project": {}})
    assert seen.get("env") is False and "PN_HUBSPOT" not in __import__("os").environ


def test_link_from_the_calls_own_files(tmp_path, capsys, monkeypatch):
    md = call_files(tmp_path)
    (tmp_path / "2026-12-18-1400-orbit-renewal.notes.md").write_text("Attendees: Emily <emily@northwind.example>\n", encoding="utf-8")
    assert hubspot.emails_of(md) == ["emily@northwind.example"]
    f = FakeHubSpot()
    monkeypatch.setattr(hubspot, "HubSpot", lambda key: HubSpot(key, http=f, sleep=lambda s: None))
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps({"key": KEY})))
    hubspot.main(["link", "--md", str(md)])
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["link"]["companyId"] == "C1" and KEY not in json.dumps(out)
