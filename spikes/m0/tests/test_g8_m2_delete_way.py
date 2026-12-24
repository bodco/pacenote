"""G8 (M2): the way to delete a call of a project kept on the Pacenote server alone on Windows.

Such a call's page is read only on Windows and Delete is refused (calls.rs KEPT_ON_SERVER). The way out the sentence
names: keep the project on the Pacenote server and a copy on this PC (the engine's M2 > M3 switch brings the call
into the project folder and lists it in the copy manifest, `<data>/sx3/<project>/switch.json`), then Delete
everywhere (`sx3_drive.delete_call`). This proves the path ends with nothing of the call on the server, older
revisions and the `.work` archive without a call id included, and the person's own files and other calls left.
A call still in the folder of a project just moved to M2 (not wiped yet) takes the same step. Example people: Mike, Emily.
"""
import pytest

from livetips_m0 import sx3_drive as D
from livetips_m0.sx3 import migrate as M

import test_sx3_switch as SW
from test_g8_m3_delete import Api, trash_into
from test_sx3_migrate import CALL

SID = "p1"


def switched(tmp_path):
    w = SW.world(tmp_path)
    data = tmp_path / "support"
    state = M.MigrationManifest(data / "sx3" / SID / "switch.json", project_root=w.root)
    args = dict(mode=w.host.mode, server=w.store, hmac_file=SW.hmac_file, set_mode=w.host.set_mode,
                status=w.h.status, inventory=SW.own_inventory(tuple(SW.OWN_FILES)), is_cloud_synced=lambda p: False,
                voice_store_has=lambda r: True, unpack=SW.unpack, pending_here=lambda: [],
                restore_graph=lambda pid: True, aside_dir=tmp_path / "aside")
    r = SW.S.Switcher(SID, w.root, state, **args).to_copy()
    assert r.status == "done" and w.host.mode == "M3"
    return w, data


def listing(w, older=()):
    out = [{"object_id": o["object_id"], "rel_path": o["rel"], "kind": o["kind"]} for o in w.store.objs.values()]
    return out + [dict(x) for x in older]


def test_m2_to_a_copy_then_delete_everywhere_leaves_nothing_of_the_call_on_the_server(tmp_path):
    w, data = switched(tmp_path)
    from livetips_m0 import call_files as F
    md = w.root / CALL / "2026-11-05-1430-weekly-sync.md"
    key = F.key(md)
    assert md.exists() and key
    older = [{"object_id": "o-arch-r1", "rel_path": f"{CALL}/{key}.work.zip", "kind": "work_archive"},
             {"object_id": "o-t-r1", "rel_path": f"{CALL}/{key}.md", "kind": "transcript"}]
    api = Api(listing=listing(w, older), pages=2)
    before = M.MigrationManifest(data / "sx3" / SID / "switch.json").entries()
    arch = {before[r]["object_id"] for r in D._call_rels(before, w.root, key)}  # the archive, through its members
    mine = arch | {x["object_id"] for x in api.listing if D._call_rels({x["rel_path"]: {}}, w.root, key)}
    assert {"o-arch-r1", "o-t-r1"} <= mine and any(w.store.objs[o]["kind"] == "work_archive" for o in arch)
    p = {"name": "Orbit", "slug": "orbit", "root": str(w.root), "storage_mode": "server_copy"}
    bin_ = []
    out = D.delete_call(api, data, p, SID, md, trash=trash_into(bin_))
    assert out["ok"], out
    left = {x["object_id"] for x in api.listing}
    assert not (left & mine)                                                      # nothing of the call stays
    assert left == {x["object_id"] for x in listing(w)} - mine                    # the own files and the rest stay
    assert md.name in bin_
    entries = M.MigrationManifest(data / "sx3" / SID / "switch.json").entries()
    assert not D._call_rels(entries, w.root, key)                                 # the copy cannot bring it back


def test_a_call_still_here_in_a_project_on_the_server_alone_takes_the_server_delete(tmp_path, monkeypatch):
    from test_g8_m3_delete import world
    data, root, p, man, md = world(tmp_path)
    p["storage_mode"] = "server"
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", "proj-orbit"))
    seen = []
    monkeypatch.setattr(D, "delete_call", lambda *a, **k: seen.append(a) or {"ok": True})
    assert D.step(None, {"op": "delete_call", "slug": "orbit", "args": {"file": str(md)}}, "https://x", data)["ok"]
    assert seen and str(seen[0][4]) == str(md)
