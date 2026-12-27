"""The entitlements cache when two `pn_account` processes write it at once (Windows).

Found by the shell's session test `steps_at_once_spend_the_refresh_token_once`: status and steps side by side each
write `state/entitlements.json` through one fixed `entitlements.tmp`, and one of them failed with PermissionError
(`account: the core did not answer`). A cache write never fails an op: each write has its own temp file, a refused
replace is tried again briefly, and then the old cache stays (the next op writes it again)."""
import json
import os
import threading

import pytest

from livetips_m0 import pn_account as A


def test_each_write_has_its_own_temp_file(tmp_path, monkeypatch):
    seen = []
    real = os.replace
    monkeypatch.setattr(A.os, "replace", lambda s, d: (seen.append(str(s)), real(s, d))[1])
    A.write_cache(tmp_path, {"n": 1})
    A.write_cache(tmp_path, {"n": 2})
    assert len(set(seen)) == 2 and A.read_cache(tmp_path) == {"n": 2}


def test_a_refused_replace_keeps_the_old_cache_and_raises_nothing(tmp_path, monkeypatch):
    A.write_cache(tmp_path, {"n": 1})
    monkeypatch.setattr(A.os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError(13, "in use")))
    monkeypatch.setattr(A, "CACHE_RETRY_S", 0.0)
    A.write_cache(tmp_path, {"n": 2})
    assert A.read_cache(tmp_path) == {"n": 1}
    assert [p.name for p in (tmp_path / "state").iterdir()] == ["entitlements.json"]     # no temp file left


def test_writers_at_once_never_fail(tmp_path):
    errors = []

    def write(i):
        try:
            for k in range(30):
                A.write_cache(tmp_path, {"n": i, "k": k})
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=write, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == [] and isinstance(A.read_cache(tmp_path).get("n"), int)
