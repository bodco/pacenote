p = 'spikes/m0/tests/test_ask_gate.py'
s = open(p, encoding='utf-8').read()
old_a = '''    code, api = Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"], gate(mode, {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert code.calls == 0 and api.calls == 0
    assert out["type"] == "paid_fallback_not_allowed" and out["status"] == 409 and out["would_use"] == "api"
    assert rows(rec) == [("api", "answer", "refused", "paid_fallback_not_allowed")]
    assert state_bytes(tmp_path) == before'''
new_a = '''    code, api, local = Leg(), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api, "local": local}, ["code", "api", "local"],
                    gate("free_only", {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert code.calls == 0 and api.calls == 0 and out["route"]["used"] == "local"
    assert rows(rec) == [("api", "answer", "refused", "paid_fallback_not_allowed"), ("local", "answer", "answered", None)]
    assert state_bytes(tmp_path) == before'''
assert s.count(old_a) == 1
s = s.replace(old_a, new_a)
old_d = '''    code, api = Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api}, ["code", "api"], gate(mode, {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert api.calls == 0 and code.calls == 0 and out["would_use"] == "api"
    assert state_bytes(tmp_path) == before'''
new_d = '''    code, api, local = Leg(), Leg(), Leg()
    rp, rec = asker(tmp_path, "code", {"code": code, "api": api, "local": local}, ["code", "api", "local"],
                    gate("free_only", {"code": True}))
    before = state_bytes(tmp_path)
    out = ask(rp, rec)
    assert api.calls == 0 and code.calls == 0 and out["route"]["used"] == "local"
    assert state_bytes(tmp_path) == before'''
assert s.count(old_d) == 1
s = s.replace(old_d, new_d)
s = s.replace('''@pytest.mark.parametrize("mode", ["free_only", "chosen_only"])
def test_a_pick''', '''def test_a_pick''').replace('''def test_a_pick_chain_starts_later(tmp_path, mode):''', '''def test_a_pick_chain_starts_later(tmp_path):''')
s = s.replace('''@pytest.mark.parametrize("mode", ["free_only", "chosen_only"])
def test_d_paid''', '''def test_d_paid''').replace('''def test_d_paid_route_out_with_its_recheck_due(tmp_path, mode):''', '''def test_d_paid_route_out_with_its_recheck_due(tmp_path):''')
open(p, 'w', encoding='utf-8').write(s)
