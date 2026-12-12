import pytest

pytest.skip("review repro of PB-237, delete me", allow_module_level=True)

from test_sx3_switch import world, switcher  # noqa: E402


def test_unmodified_fixture_leaves_archive_on_server(tmp_path):
    w = world(tmp_path, voice_store=False)
    oid = next(i for i, o in w.store.objs.items() if o["kind"] == "work_archive")
    r = switcher(w).to_local()
    print("status", r.status, "archive deleted", oid in w.store.deleted)
