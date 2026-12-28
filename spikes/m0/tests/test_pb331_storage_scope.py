"""PB-331 on Windows (the Mac's StorageServerSyncScope.swift and CoreChecks/SX3Checks/PB331.swift): the mode this PC
agreed with the server and the waiting mode requests are kept per account and project, an old key goes to the account
signed in, and the organization's org_mode wins over the member's mode. Files on this PC still move only after a choice."""
from livetips_m0 import projects
from livetips_m0 import storage_prefs as SP

import test_storage_prefs_win as T

A, B = "u-a", "u-b"


def test_keys_per_account_and_old_keys_go_to_the_account_signed_in():
    assert SP.scope_key(A, "orbit") == "u-a|orbit" and SP.scope_key("", "orbit") == "orbit"
    old = {"orbit": "server_copy", "u-b|orbit": "local"}
    m = SP.migrate(old, A)
    assert m == {"u-a|orbit": "server_copy", "u-b|orbit": "local"}
    assert SP.migrate({"orbit": "local", "u-a|orbit": "server"}, A) == {"u-a|orbit": "server"}   # this account's own wins
    assert SP.for_account(m, A) == {"orbit": "server_copy"} and SP.for_account(m, B) == {"orbit": "local"}
    assert SP.migrate(old, "") == old and SP.for_account(old, "") == {"orbit": "server_copy"}


def test_decide_lets_the_organizations_mode_win_and_never_pushes_over_it():
    d = SP.decide
    assert d("local", "local", "local", False, False, org="server_copy") == ("ask", "server_copy")   # nothing moves alone
    assert d("local", "local", "local", False, False, org="server") == ("ask", "server")
    assert d("local", "local", None, True, False, org="server") == ("adopt", "server")             # an empty folder follows
    assert d("server", "server", "server", True, False, org="local") == ("ask", "local")           # an emptied M2 never flips
    assert d("server", "local", "local", False, False, org="server_copy") == ("ask", "server_copy")
    assert d("server_copy", "local", None, False, False, org="server_copy") == ("keep",)
    assert d("local", "server_copy", None, False, True, org="server_copy") == ("keep",)            # a running switch holds
    assert d("server", "local", "local", False, False) == ("push", "server")                       # no org_mode: as before


def two_accounts(tmp_path, answers):
    slug, = T.make(tmp_path, "orbit")
    reg = projects.Registry(tmp_path)
    reg.by_slug(slug).update(storage_mode="server_copy", serverSync=True)
    reg.save()
    (tmp_path / "orbit" / "notes.md").write_text("x", encoding="utf-8")
    SP.save(tmp_path, {"synced": {slug: "server_copy"}})                 # an old key from before PB-331
    return slug, {a: T.Api({("GET", "/v1/projects/p-1/storage"): (200, ans)}) for a, ans in answers.items()}


def test_the_organizations_mode_holds_for_both_accounts_over_three_switches(tmp_path):
    slug, apis = two_accounts(tmp_path, {A: {"mode": "m3", "org_mode": "m3"}, B: {"mode": "m1", "org_mode": "m3"}})
    for acct in [A, B, A, B, A, B]:
        assert SP.reconcile(apis[acct], tmp_path, lambda s: "p-1", account=acct) == {slug: "keep"}
    st = SP.load(tmp_path)
    assert st["synced"] == {"u-a|orbit": "server_copy", "u-b|orbit": "server_copy"} and st["requests"] == {}
    assert projects.Registry(tmp_path).by_slug(slug)["storage_mode"] == "server_copy"


def test_without_org_mode_the_second_accounts_m1_waits_for_that_account_only(tmp_path):
    slug, apis = two_accounts(tmp_path, {A: {"mode": "m3"}, B: {"mode": "m1"}})
    for acct in [A, B, A, B]:
        r = SP.reconcile(apis[acct], tmp_path, lambda s: "p-1", account=acct)
        assert r == {slug: "keep" if acct == A else "ask"}
        assert SP.for_account(SP.load(tmp_path)["requests"], A) == {}     # the first account never sees it
    assert SP.for_account(SP.load(tmp_path)["requests"], B) == {"orbit": "local"}
    assert all(m != "PUT" for x in apis.values() for m, _, _ in x.sent)  # nothing pushed over the other account


def test_status_and_dismiss_read_this_accounts_requests_only(tmp_path):
    slug, = T.make(tmp_path, "orbit")
    me = SP.me_of(T.api())
    acct = SP.account_of(me)
    SP.save(tmp_path, {"confirmed": True, "default": "server_copy", "audience": "existing",
                       "requests": {SP.scope_key(acct, slug): "server_copy", "u-other|" + slug: "local"}})
    out = SP.step(T.api(), {"op": "status"}, data=tmp_path)
    assert [(r["slug"], r["mode"]) for r in out["requests"]] == [(slug, "server_copy")]
    SP.step(T.api(), {"op": "dismiss", "slug": slug}, data=tmp_path)
    assert SP.load(tmp_path)["requests"] == {"u-other|" + slug: "local"}


# ---------------------------------------------------------------- the move never goes against the organization's mode

import json  # noqa: E402
import sys  # noqa: E402

import test_sx3_drive_win as W  # noqa: E402
from livetips_m0 import server_step as SS  # noqa: E402
from livetips_m0 import sx3_drive as D  # noqa: E402


class OrgHttp(W.Http):
    def __init__(self, storage):
        super().__init__()
        self.storage = storage

    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        if path.endswith("/storage") and path.startswith("/v1/projects/"):
            self.seen.append((method, path))
            return 200, json.dumps(self.storage).encode(), {}
        return super().__call__(method, url, body, headers)


def drive(tmp, req, storage):
    W.FakeWorker.seen = []
    h = OrgHttp(storage)
    out = SS.run_step(dict(req, session=W.SESSION, dedup_key=W.KEY), "https://api.example.test", "test",
                      lambda a, r: D.step(a, r, "https://api.example.test", tmp, lambda e: None,
                                          lambda host, d: W.FakeWorker(host, d)), http=h)
    return out, h


def test_a_move_against_the_organizations_mode_is_refused_before_the_worker(tmp_path):
    slug = W.setup(tmp_path, storage_mode="server_copy", orgProjectID="op-1", orgProjectOrg=W.U2)
    for op, extra in (("plan", {}), ("switch", {"plan_id": "p1"})):
        out, _ = drive(tmp_path, {"op": op, "slug": slug, "args": {"to": "local", **extra}}, {"mode": "m3", "org_mode": "m3"})
        assert out.get("refused") == "org_mode" or out.get("error") == "org_mode", (op, out)
        assert out["org_mode"] == "server_copy" and W.FakeWorker.seen == []
    assert projects.Registry(tmp_path).by_slug(slug)["storage_mode"] == "server_copy"


def test_a_person_who_may_set_it_moves_against_it_and_the_move_sets_it_for_everyone(tmp_path):
    # PB-455: Windows sets the organization's mode as the Mac does (it held such a person to the mode before)
    slug = W.setup(tmp_path)
    out, h = drive(tmp_path, {"op": "start", "slug": slug, "args": {"to": "server_copy"}},
                   {"mode": "m1", "org_mode": "m1", "may_set_org_mode": True})
    assert out.get("error") != "org_mode" and W.FakeWorker.seen != [], out        # the move ran against the org's m1
    assert out["ok"] is True and out["org_set"] is True, out
    assert any(m == "PUT" and p.endswith("/storage") for m, p in h.seen), h.seen


def test_a_move_to_the_organizations_mode_runs_and_no_org_mode_changes_nothing(tmp_path):
    slug = W.setup(tmp_path, evidence_uid="ev-1")
    out, _ = drive(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "server_copy"}}, {"mode": "m1", "org_mode": "m3"})
    assert out["ok"] and out["kind"] == "m1_to_m3" and "refused" not in out
    out, _ = drive(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "server_copy"}}, {"mode": "m1"})
    assert out["ok"] and "refused" not in out


def test_the_card_reads_the_organizations_mode(tmp_path):
    slug = W.setup(tmp_path, orgProjectID="op-1", orgProjectOrg=W.U2, orgID=W.U2)
    out, h = drive(tmp_path, {"op": "org_mode", "slug": slug, "args": {}}, {"mode": "m1", "org_mode": "m3"})
    assert out["ok"] and out["org_mode"] is None                       # not on the server yet: nothing to read
    assert ("POST", "/v1/projects") not in h.seen                       # and reading it never registers the project
    drive(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "server_copy"}}, {"mode": "m1"})   # now it is known
    out, h = drive(tmp_path, {"op": "org_mode", "slug": slug, "args": {}}, {"mode": "m1", "org_mode": "m3"})
    assert out["ok"] and out["org_mode"] == "server_copy" and out["may_set"] is False and out["org_name"] == "Northwind"


class DownStorage(OrgHttp):
    """The server cannot answer the project's storage (review of 53f7eb92: a 503 counted as no organization mode)."""
    def __call__(self, method, url, body, headers):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        if path.endswith("/storage") and path.startswith("/v1/projects/"):
            self.seen.append((method, path))
            return 503, b"{}", {}
        return super().__call__(method, url, body, headers)


def test_an_organization_project_never_moves_while_its_mode_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "OrgHttp", DownStorage)
    slug = W.setup(tmp_path, orgProjectID="op-1", orgProjectOrg=W.U2, orgID=W.U2)
    out, _ = drive(tmp_path, {"op": "start", "slug": slug, "args": {"to": "server_copy"}}, {})
    assert (out["ok"], out["error"]) == (False, "org_mode_unknown") and W.FakeWorker.seen == []
    out, _ = drive(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "server_copy"}}, {})
    assert out["refused"] == "org_mode_unknown" and W.FakeWorker.seen == []
    assert projects.Registry(tmp_path).by_slug(slug).get("storage_mode") is None


def test_a_personal_project_moves_when_the_storage_answer_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "OrgHttp", DownStorage)
    slug = W.setup(tmp_path, evidence_uid="ev-1")
    out, _ = drive(tmp_path, {"op": "plan", "slug": slug, "args": {"to": "server_copy"}}, {})
    assert out["ok"] and "refused" not in out
