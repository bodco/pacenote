"""PB-455 (parity G8, the rest of PB-331 on Windows): a person with `may_set_org_mode` sets the organization's storage
mode for everyone, and a move that stopped is kept with its step code so Settings > Storage can say why and offer
Try again. The Mac's ProjectModeChoice.offered / orgLine, StorageServerSyncService.setOrgMode / switchDone,
StorageSwitchFailure.step(for:) and StorageWaitRow.rows. Synthetic data: the names Mike and Emily, no server, no key."""
import base64
import json

import pytest

from livetips_m0 import call_sync as CS
from livetips_m0 import projects, sx3_drive as D
from livetips_m0 import storage_prefs as SP

KEY = base64.b64encode(bytes(range(32))).decode()


class Api:
    def __init__(self, put=200):
        self.sent, self.put = [], put

    def call(self, method, path, body=None, headers=None):
        self.sent.append((method, path, json.loads(body) if body else None))
        if method == "PUT":
            return self.put, b"{}"
        return 200, b"{}"

    def puts(self):
        return [s for s in self.sent if s[0] == "PUT"]


def rig(tmp_path, monkeypatch, org, mode="server_copy", drive=None):
    data = tmp_path / "support"
    data.mkdir(parents=True)
    (tmp_path / "orbit").mkdir()
    reg = projects.Registry(data)
    reg.add("Orbit", str(tmp_path / "orbit"))
    reg.save()
    reg.by_slug("orbit").update(storage_mode=mode, serverSync=True)
    reg.save()
    p = projects.Registry(data).by_slug("orbit")
    monkeypatch.setattr(D, "context", lambda api, d, slug, register=True: (p, {}, "org-1", "p-1"))
    monkeypatch.setattr(D, "org_storage", lambda api, sid: {"unknown": False, **org})
    monkeypatch.setattr(D, "drive", drive or (lambda *a, **k: [{"state": "done"}]))
    return data


def step(api, data, op, to, **extra):
    return D.step(api, {"op": op, "slug": "orbit", "dedup_key": KEY, "args": {"to": to, **extra}}, "https://api.invalid", data)


# --- who may choose what ------------------------------------------------------------------------------------------------

def test_a_person_who_may_set_the_organizations_mode_is_offered_every_mode():
    org = {"org_mode": "server_copy", "may_set": True}
    assert D.org_allows(org, "server_copy", "server") and D.org_allows(org, "server_copy", "local")
    held = {"org_mode": "server_copy", "may_set": False}
    assert D.org_allows(held, "server", "server_copy") and D.org_allows(held, "server", "server")
    assert not D.org_allows(held, "server_copy", "server")                  # the organization's mode wins for a member
    assert D.org_allows({"org_mode": None, "may_set": False}, "local", "server")


# --- setting it for everyone ----------------------------------------------------------------------------------------------

def test_choosing_the_current_mode_sets_the_organizations_mode_for_everyone(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": "server", "may_set": True})
    api = Api()
    out = step(api, data, "set_org_mode", "server_copy")
    assert out == {"ok": True, "org_mode": "server_copy", "mode": "server_copy"}, out
    assert api.puts() == [("PUT", "/v1/projects/p-1/storage", {"mode": "m3", "org_mode": "m3"})]


def test_every_step_the_shell_sends_is_one_the_core_runs():
    # review of PB-455 r0: set_org_mode was in the shell's list but not in the core's OPS, so main() said "unknown op"
    from pathlib import Path
    rs = (Path(__file__).resolve().parents[3] / "win" / "app" / "src-tauri" / "src" / "sx3.rs").read_text(encoding="utf-8")
    block = rs.split("pub const OPS: &[&str] = &[", 1)[1].split("];", 1)[0]
    shell = [line.split("//")[0] for line in block.splitlines()]
    ops = [s for part in shell for s in part.split('"')[1::2]]
    assert "set_org_mode" in ops and len(ops) > 10, ops
    assert [o for o in ops if o not in D.OPS] == []
    assert "set_org_mode" not in D.LOCAL_OPS and "set_org_mode" not in D.NO_SESSION_OPS      # it asks the server


def test_it_is_never_sent_without_the_right_for_another_mode_or_when_it_already_is_the_mode(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": "server", "may_set": False})
    api = Api()
    assert step(api, data, "set_org_mode", "server_copy") == {"ok": False, "error": "not_allowed", "mode": "server_copy"}
    data2 = rig(tmp_path / "b", monkeypatch, {"org_mode": None, "may_set": True})
    assert step(api, data2, "set_org_mode", "server") == {"ok": False, "error": "not_current", "mode": "server_copy"}
    data3 = rig(tmp_path / "c", monkeypatch, {"org_mode": "server_copy", "may_set": True})
    assert step(api, data3, "set_org_mode", "server_copy") == {"ok": True, "org_mode": "server_copy", "mode": "server_copy", "unchanged": True}
    assert api.puts() == []


def test_a_refused_write_says_so_and_changes_nothing_here(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": None, "may_set": True})
    out = step(Api(put=403), data, "set_org_mode", "server_copy")
    assert out["ok"] is False and out["error"] == "org_mode_not_saved"
    assert projects.Registry(data).by_slug("orbit")["storage_mode"] == "server_copy"


def test_a_switch_that_ended_done_sets_it_for_everyone_only_for_a_person_who_may(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": "server_copy", "may_set": True})
    api = Api()
    out = step(api, data, "switch", "server", plan_id="pl-1")
    assert out["ok"] is True and out["org_set"] is True
    assert api.puts() == [("PUT", "/v1/projects/p-1/storage", {"mode": "m2", "org_mode": "m2"})]
    # a member: the organization's mode holds, the switch is refused before anything runs, nothing is written
    data2 = rig(tmp_path / "m", monkeypatch, {"org_mode": "server_copy", "may_set": False})
    api2 = Api()
    out2 = step(api2, data2, "switch", "server", plan_id="pl-1")
    assert out2["ok"] is False and out2["error"] == "org_mode" and api2.puts() == []


def test_a_done_switch_whose_org_write_failed_stays_done_and_says_it(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": None, "may_set": True})
    out = step(Api(put=500), data, "switch", "server", plan_id="pl-1")
    assert out["ok"] is True and out["org_set"] is False


def test_a_stopped_move_sets_nothing_for_everyone(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": None, "may_set": True},
               drive=lambda *a, **k: [{"state": "failed", "reason": "incomplete"}])
    api = Api()
    out = step(api, data, "switch", "server", plan_id="pl-1")
    assert out["ok"] is False and api.puts() == []


# --- a stopped move keeps its step code (StorageSwitchFailure) ------------------------------------------------------------

def test_the_step_of_a_reason_as_the_mac_names_it():
    s = SP.step_for
    assert [s(r) for r in ("calls_not_synced", "folder_missing", "incomplete", "needs_fetch", "checksum_mismatch", "download_failed",
                           "conflict", "plan_changed", "graph_not_restored", "unauthorized", "timeout", "whatever", None, "")] == \
        ["calls", "folder", "upload", "fetch", "verify", "download", "files", "mode", "memory", "offline", "worker", "other", "other", "other"]
    assert set(SP.STEPS) >= {s(r) for r in ("incomplete", "exited", "nope")}


def test_a_stopped_move_is_kept_with_its_step_and_a_done_one_clears_it(tmp_path, monkeypatch):
    answers = [[{"state": "failed", "reason": "download_failed"}], [{"state": "done"}]]
    data = rig(tmp_path, monkeypatch, {"org_mode": None, "may_set": False}, drive=lambda *a, **k: answers.pop(0))
    out = step(Api(), data, "switch", "server", plan_id="pl-1")
    assert out["ok"] is False
    f = SP.load(data)["failures"]["orbit"]
    assert f["target"] == "server" and f["reason"] == "download_failed" and f["step"] == "download" and f["kind"] == "m3_to_m2"
    assert "path" not in json.dumps(f) and "Orbit" not in json.dumps(f)                      # a code, never a file or a name
    assert step(Api(), data, "switch", "server", plan_id="pl-1")["ok"] is True
    assert "orbit" not in (SP.load(data).get("failures") or {})


def test_a_refused_check_is_no_failure(tmp_path, monkeypatch):
    data = rig(tmp_path, monkeypatch, {"org_mode": None, "may_set": False},
               drive=lambda *a, **k: [{"state": "refused", "reason": "pending_here"}])
    assert step(Api(), data, "switch", "server", plan_id="pl-1")["ok"] is False
    assert not (SP.load(data).get("failures") or {})


def test_waiting_rows_follow_the_macs_rule_a_request_or_a_failure_not_yet_met():
    projs = [{"slug": "orbit", "name": "Orbit", "mode": "local"}, {"slug": "zeta", "name": "Zeta", "mode": "server"},
             {"slug": "calm", "name": "Calm", "mode": "server_copy"}, {"slug": "idle", "name": "Idle", "mode": "local"}]
    fail = {"orbit": {"target": "server_copy", "kind": "m1_to_m3", "reason": "incomplete", "step": "upload"},
            "zeta": {"target": "server", "kind": "m3_to_m2", "reason": "incomplete", "step": "upload"},        # met already
            "calm": {"target": "server", "kind": "m3_to_m2", "reason": "exited", "step": "worker"}}
    rows = SP.wait_rows(projs, {"zeta": "local", "calm": "server"}, fail)
    assert [(r["slug"], r["mode"], (r.get("failure") or {}).get("step")) for r in rows] == [
        ("calm", "server", "worker"), ("orbit", "server_copy", "upload"), ("zeta", "local", None)]
    # a failure of another target is not the row's own failure
    other = SP.wait_rows(projs[:1], {"orbit": "server"}, fail)
    assert other == [{"slug": "orbit", "name": "Orbit", "mode": "server"}]
