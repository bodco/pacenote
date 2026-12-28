"""G8 on Windows: the first-run choice, the account default and the per-project mode the server keeps (the Mac's
StorageFirstRun, StorageSettings, StorageServerSync and StorageServerSyncService rules)."""
import json

import pytest

from livetips_m0 import call_sync as CS
from livetips_m0 import projects
from livetips_m0 import storage_prefs as SP


def uid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


ORG = uid(2)
ME = {"user": {"id": uid(9), "email": "mike@example.com", "name": "Mike"}, "default_org_id": uid(1),
      "organizations": [{"id": uid(1), "name": "Mike", "kind": "personal", "policy": {}},
                        {"id": ORG, "name": "Northwind", "kind": "team", "policy": {"allow_local_only": False}}]}


class Api:
    def __init__(self, routes=None, down=False):
        self.routes, self.down, self.sent = dict(routes or {}), down, []

    def call(self, method, path, body=None, headers=None):
        self.sent.append((method, path, json.loads(body) if body else None))
        if self.down and path != "/v1/me":
            raise CS.Offline("no network")
        r = self.routes.get((method, path))
        if r is None:
            return 404, b"{}"
        code, obj = r
        return code, json.dumps(obj).encode()


def api(extra=None, down=False):
    return Api({("GET", "/v1/me"): (200, ME), ("PUT", "/v1/me/storage"): (200, {}), **(extra or {})}, down=down)


def make(tmp_path, *names, org=None):
    reg = projects.Registry(tmp_path)
    out = []
    for n in names:
        (tmp_path / n).mkdir()
        p = reg.add(n.title(), str(tmp_path / n))
        if org and n == names[-1]:
            p["orgID"] = org
        out.append(p["slug"])
    reg.save()
    return out


def test_the_rules_as_the_mac_has_them():
    assert SP.trusted_default("server_copy", False) is None and SP.trusted_default("local", True) == "local"
    assert SP.default_to_push("local", True, False) is None and SP.default_to_push("local", True, True) == "local"
    assert SP.server_default_applies("local", "local", False) and not SP.server_default_applies(None, "local", False)
    assert SP.audience(None, 0) == "newAccount" and SP.audience(None, 2) == "existing" and SP.audience("newAccount", 5) == "newAccount"
    assert SP.suggested("existing") == "server_copy" and SP.suggested("newAccount") == "server"   # every mode offered
    assert SP.suggested("newAccount", offered=("local", "server_copy")) == "server_copy"     # were M2 hidden again
    assert SP.decide("local", "server", None, True, False) == ("adopt", "server")
    assert SP.decide("local", "server", None, False, False) == ("ask", "server")
    assert SP.decide("server_copy", "local", "local", None, False) == ("push", "server_copy")
    assert SP.decide("local", "server_copy", "local", None, False) == ("ask", "server_copy")
    assert SP.decide("local", "server", None, True, True) == ("keep",) and SP.decide("local", None, None, None, False) == ("keep",)


def test_the_first_run_is_due_until_confirmed_and_names_who_moves(tmp_path):
    a, b = make(tmp_path, "acme", "nw", org=ORG)
    st = SP.step(api(), {"op": "status"}, data=tmp_path)
    assert st["due"] and st["default"] is None and st["audience"] == "existing" and st["suggested"] == "server_copy"
    assert st["offered"] == ["local", "server", "server_copy"] and st["org_note"] is True
    assert [(p["slug"], p["mode"], p["m1_allowed"], p["org_name"]) for p in st["projects"]] == [(a, "local", True, ""), (b, "local", False, "Northwind")]
    x = api()
    r = SP.step(x, {"op": "confirm", "args": {"mode": "server_copy", "apply_all": True}}, data=tmp_path)
    assert r["saved"] and r["decision"]["moves"] == [a, b] and r["decision"]["skipped"] == []
    assert ("PUT", "/v1/me/storage", {"default_mode": "m3"}) in x.sent
    reg = projects.Registry(tmp_path)
    reg.by_slug(a)["storage_mode"] = "server_copy"
    reg.by_slug(b)["storage_mode"] = "server_copy"
    reg.save()
    r = SP.step(api(), {"op": "confirm", "args": {"mode": "local", "apply_all": True}}, data=tmp_path)
    assert r["decision"]["moves"] == [a] and r["decision"]["skipped"] == [b] and r["decision"]["skipped_orgs"] == ["Northwind"]
    r = SP.step(api(), {"op": "confirm", "args": {"mode": "local", "apply_all": False}}, data=tmp_path)
    assert r["decision"]["moves"] == []
    st = SP.step(api({("GET", "/v1/me/storage"): (200, {"default_mode": "m1"})}), {"op": "status"}, data=tmp_path)
    assert not st["due"] and st["default"] == "local"
    assert SP.step(api(), {"op": "confirm", "args": {"mode": "server"}}, data=tmp_path)["default"] == "server"
    assert SP.step(api(), {"op": "confirm", "args": {"mode": "cloud"}}, data=tmp_path)["error"] == "bad_mode"


def test_a_new_account_with_no_project_is_new_and_stays_new(tmp_path):
    assert SP.step(api(), {"op": "status"}, data=tmp_path)["audience"] == "newAccount"
    make(tmp_path, "acme")
    assert SP.step(api(), {"op": "status"}, data=tmp_path)["audience"] == "newAccount"


def test_a_default_chosen_without_network_is_sent_at_the_next_start_and_never_replaced_meanwhile(tmp_path):
    r = SP.step(api(down=True), {"op": "set_default", "args": {"mode": "server_copy"}}, data=tmp_path)
    assert r["ok"] and r["saved"] is False and SP.load(tmp_path)["dirty"] is True
    refused = api({("PUT", "/v1/me/storage"): (500, {}), ("GET", "/v1/me/storage"): (200, {"default_mode": "m1"})})
    st = SP.step(refused, {"op": "status"}, data=tmp_path)                 # a refused PUT keeps it dirty, the GET waits
    assert st["default"] == "server_copy" and SP.load(tmp_path)["dirty"] is True
    assert not any(m == "GET" and p == "/v1/me/storage" for m, p, _ in refused.sent)
    ok = api({("GET", "/v1/me/storage"): (200, {"default_mode": "m1"})})
    st = SP.step(ok, {"op": "status"}, data=tmp_path)
    assert st["default"] == "server_copy" and "dirty" not in SP.load(tmp_path)
    assert ("PUT", "/v1/me/storage", {"default_mode": "m3"}) in ok.sent


def test_an_unconfirmed_cache_is_dropped_and_the_server_default_counts_as_chosen(tmp_path):
    SP.save(tmp_path, {"default": "server_copy", "dirty": True})           # an earlier build left it, nobody chose it
    x = api({("GET", "/v1/me/storage"): (200, {"default_mode": "m3"})})
    st = SP.step(x, {"op": "status"}, data=tmp_path)
    assert not any(m == "PUT" for m, _, _ in x.sent)
    assert st["default"] == "server_copy" and not st["due"]                 # another computer's choice
    st = SP.step(api({("GET", "/v1/me/storage"): (200, {"default_mode": "cloud"})}), {"op": "status"}, data=tmp_path)
    assert st["default"] == "server_copy"                                   # an unknown word keeps the cache


def test_reconcile_adopts_an_empty_folder_pushes_a_new_mode_and_asks_for_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(SP, "OFFERED", SP.MODES)                # the Mac's rule, for when this PC offers M2
    a, b, c = make(tmp_path, "acme", "nw", "zeta")
    reg = projects.Registry(tmp_path)
    reg.by_slug(a)["serverSync"] = True                                     # empty folder, the server says M2
    reg.by_slug(b)["storage_mode"] = "server_copy"                          # made here in M3, the server still M1
    reg.by_slug(c)["serverSync"] = True                                     # holds files, the server says M3
    reg.save()
    (tmp_path / "zeta" / "notes.md").write_text("x", encoding="utf-8")
    SP.save(tmp_path, {"synced": {b: "local"}})
    ids = {a: "p-a", b: "p-b", c: "p-c"}
    x = Api({("GET", "/v1/projects/p-a/storage"): (200, {"mode": "m2"}), ("GET", "/v1/projects/p-b/storage"): (200, {"mode": "m1"}),
             ("GET", "/v1/projects/p-c/storage"): (200, {"mode": "m3"}), ("PUT", "/v1/projects/p-b/storage"): (200, {})})
    r = SP.reconcile(x, tmp_path, ids.__getitem__)
    assert r == {a: "adopt", b: "push", c: "ask"}
    reg = projects.Registry(tmp_path)
    assert reg.by_slug(a)["storage_mode"] == "server" and reg.by_slug(c).get("storage_mode") is None
    assert ("PUT", "/v1/projects/p-b/storage", {"mode": "m3"}) in x.sent
    st = SP.load(tmp_path)
    assert st["requests"] == {c: "server_copy"} and st["synced"][b] == "server_copy"
    SP.step(None, {"op": "dismiss", "args": {"slug": c}}, data=tmp_path)
    assert SP.load(tmp_path)["requests"] == {}


def test_reconcile_skips_a_refused_or_unreachable_server_and_never_runs_during_a_call(tmp_path):
    (a,) = make(tmp_path, "acme")
    reg = projects.Registry(tmp_path)
    reg.by_slug(a)["serverSync"] = True
    reg.save()
    assert SP.reconcile(Api({("GET", "/v1/projects/p-a/storage"): (403, {})}), tmp_path, lambda s: "p-a") == {}
    assert SP.reconcile(Api(down=True), tmp_path, lambda s: "p-a") == {}
    push_fail = Api({("GET", "/v1/projects/p-a/storage"): (200, {"mode": "m1"}), ("PUT", "/v1/projects/p-a/storage"): (500, {})})
    reg = projects.Registry(tmp_path)
    reg.by_slug(a)["storage_mode"] = "server_copy"
    reg.save()
    SP.save(tmp_path, {"synced": {a: "local"}})
    assert SP.reconcile(push_fail, tmp_path, lambda s: "p-a") == {a: "push_failed"}
    assert SP.load(tmp_path)["synced"][a] == "local"                        # tried again at the next start
    assert projects.Registry(tmp_path).by_slug(a)["storage_mode"] == "server_copy"
    st = tmp_path / "state"
    st.mkdir(exist_ok=True)
    (st / "call-active.json").write_text(json.dumps({"started_at": "2099-01-01T00:00:00Z", "pid": __import__("os").getpid()}), encoding="utf-8")
    assert SP.step(None, {"op": "reconcile"}, data=tmp_path) == {"ok": True, "skipped": "call"}


def test_an_empty_project_does_not_become_server_alone_while_this_pc_does_not_offer_it(tmp_path, monkeypatch):
    """Review of 53f7eb92: were M2 hidden on this PC again, the Mac's adopt of an empty folder would start it with
    nobody choosing it."""
    monkeypatch.setattr(SP, "OFFERED", ("local", "server_copy"))
    a, = make(tmp_path, "acme")
    reg = projects.Registry(tmp_path)
    reg.by_slug(a)["serverSync"] = True
    reg.save()
    x = Api({("GET", "/v1/projects/p-a/storage"): (200, {"mode": "m2"})})
    assert "server" not in SP.OFFERED
    assert SP.reconcile(x, tmp_path, lambda s: "p-a") == {a: "ask"}
    assert projects.Registry(tmp_path).by_slug(a).get("storage_mode") is None
    assert SP.load(tmp_path)["requests"] == {a: "server"}


@pytest.mark.parametrize("mode", ["server_copy", "server"])
def test_a_project_the_wizard_made_in_a_server_mode_sends_its_mode_and_is_never_asked(tmp_path, mode):
    # review of 18e09be9 (the Mac's projectCreated): it starts as agreed in M1, so reconcile pushes, never asks
    home = tmp_path / "home"
    home.mkdir()
    SP.save(tmp_path, {"default": mode, "confirmed": True})
    slug = projects.create(tmp_path, {"name": "Acme"}, str(home))["created"]
    x = Api({("GET", "/v1/projects/p-a/storage"): (200, {"mode": "m1"}), ("PUT", "/v1/projects/p-a/storage"): (200, {})})
    assert SP.reconcile(x, tmp_path, lambda s: "p-a", account="u-1") == {slug: "push"}
    assert ("PUT", "/v1/projects/p-a/storage", {"mode": SP.WIRE[mode]}) in x.sent
    st = SP.load(tmp_path)
    assert st["synced"][SP.scope_key("u-1", slug)] == mode and not st.get("requests") and "created" not in st


def test_a_new_projects_mode_offline_is_sent_at_the_next_start(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    SP.save(tmp_path, {"default": "server_copy", "confirmed": True})
    slug = projects.create(tmp_path, {"name": "Acme"}, str(home))["created"]
    assert SP.reconcile(Api(down=True), tmp_path, lambda s: "p-a", account="u-1") == {}
    x = Api({("GET", "/v1/projects/p-a/storage"): (200, {"mode": "m1"}), ("PUT", "/v1/projects/p-a/storage"): (200, {})})
    assert SP.reconcile(x, tmp_path, lambda s: "p-a", account="u-1") == {slug: "push"}


def test_a_project_made_while_the_modes_are_read_is_still_remembered(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    SP.save(tmp_path, {"default": "server_copy", "confirmed": True})
    first = projects.create(tmp_path, {"name": "Acme"}, str(home))["created"]
    made = []

    def server_id(slug):
        if not made:                                            # the wizard finishes while the server is asked
            made.append(projects.create(tmp_path, {"name": "Nova"}, str(home))["created"])
        return "p-" + slug
    paths = {("GET", f"/v1/projects/p-{s}/storage"): (200, {"mode": "m1"}) for s in ("acme", "nova")}
    x = Api({**paths, **{("PUT", k[1]): (200, {}) for k in paths}})
    assert SP.reconcile(x, tmp_path, server_id, account="u-1") == {first: "push"}
    assert SP.reconcile(x, tmp_path, server_id, account="u-1")[made[0]] == "push"
