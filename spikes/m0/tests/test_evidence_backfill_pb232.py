"""PB-122 graph-T13 (SX3 spec 5.5, owner's answer 5): backfill of the owner's own calls.

Failing first: `evidence/backfill.py` does not exist on the base, and a pass on the base has no setting that puts a
non-on-demand run under the fixed daily allowance. After it: the allowance stops the run with the existing
"daily_allowance" stop before any request, a colleague's call (or one with no known owner) is never queued and never
reaches the provider, calls of the last 90 days go newest first, and older calls wait for a confirmed estimate.
Invented data and a fake provider only (Mike, Emily; Acme)."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from test_evidence_extract_pb52_s3 import (  # noqa: E402,F401  (env is a fixture)
    FakeTransport, env, ingest, open_store, put)

from livetips_m0.evidence import extract as X  # noqa: E402
from livetips_m0.evidence import worker as W  # noqa: E402

RULES = X.load_rules()
NOW = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.timezone.utc)
ME = "mike-id"
EMILY = "emily-id"

# stem -> (day, word, owner)
CALLS = {
    "2026-12-01-1000-acme-weekly": ("2026-12-01", "Bluebird", ME),
    "2026-12-08-1000-acme-weekly": ("2026-12-08", "Kestrel", ME),
    "2026-12-09-1000-acme-sync": ("2026-12-09", "Falcon", EMILY),      # a colleague's call
    "2026-12-10-1000-acme-intro": ("2026-12-10", "Heron", None),        # nobody can say who owns it
    "2026-09-01-1000-acme-kickoff": ("2026-09-01", "Osprey", ME),       # 102 days old: on request only
}


def bf():
    from livetips_m0.evidence import backfill as BF
    return BF


def project(root):
    for stem, (day, word, _o) in CALLS.items():
        put(root, "live/{}/{}.md".format(stem[:10] + "-acme", stem),
            "# Live transcript\n\n- Start: {} 10:00:00\n\n[10:00:10] Mike (en): the codename is {}.\n"
            "[10:00:20] Emily (en): we adopt the {} plan.\n".format(day, word, word))


def owners():
    return {"live/{}/{}.md".format(s[:10] + "-acme", s): o for s, (_d, _w, o) in CALLS.items() if o}


@pytest.fixture
def store(env):
    project(env)
    st = open_store(env)
    ingest(st, env)
    return st


def settings(**kw):
    return dict({"route": "api", "poll_s": 0.05, "backoff0_s": 0}, **kw)


def stems_of(req_user):
    return [w for _s, (_d, w, _o) in CALLS.items() if w in req_user]


def words_sent(tr):
    return {w for r in tr.requests for w in stems_of(r["user"])}


def ledger(rows):
    p = W.ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    day = W.today_local()
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(dict({"at": day + "T10:00:00+0000", "job": "evidence"}, **r)) + "\n")


# ---------------------------------------------------------------- the ceiling

def test_the_daily_allowance_stops_the_backfill_before_any_request(store, env):
    a = W.allowance(RULES)
    ledger([{"route": "api", "usd": a["usd"], "project": "other"}])     # today's allowance is spent elsewhere
    tr = FakeTransport()
    out = bf().run_auto(store, str(env), owners(), ME, settings(), tr, now=NOW, sleep=lambda s: None)
    assert out["status"] == "ceiling" and out["error"] == "daily_allowance"
    assert tr.requests == []


def test_a_saved_ceiling_does_not_replace_the_allowance(store, env):
    a = W.allowance(RULES)
    ledger([{"route": "api", "usd": a["usd"], "project": "other"}])
    tr = FakeTransport()
    big = {"ceilings": {"usd": {"pass": 100.0, "day": 100.0, "all_projects_day": 100.0}}}
    out = bf().run_auto(store, str(env), owners(), ME, settings(**big), tr, now=NOW, sleep=lambda s: None)
    assert out["status"] == "ceiling" and out["error"] == "daily_allowance" and tr.requests == []


def test_under_the_allowance_the_own_recent_calls_are_read(store, env):
    tr = FakeTransport()
    out = bf().run_auto(store, str(env), owners(), ME, settings(), tr, now=NOW, sleep=lambda s: None)
    assert out["status"] == "done" and out["queued"] == 2
    assert words_sent(tr) == {"Bluebird", "Kestrel"}


# ---------------------------------------------------------------- whose calls

def test_a_colleagues_call_and_an_unknown_one_are_never_queued(store, env):
    p = bf().plan(store, owners(), ME, NOW)
    uris = [r["uri"] for r in p["auto"] + p["older"]]
    assert not any("acme-sync" in u or "acme-intro" in u for u in uris)
    assert p["foreign"] == 2
    tr = FakeTransport()
    bf().run_auto(store, str(env), owners(), ME, settings(), tr, now=NOW, sleep=lambda s: None)
    sent = words_sent(tr)
    assert "Falcon" not in sent and "Heron" not in sent and sent == {"Bluebird", "Kestrel"}
    # and the colleague's revision is still pending, untouched
    n = store.one("SELECT count(*) FROM revision rv JOIN source s ON s.id=rv.source_id"
                  " WHERE rv.extract_state='pending' AND s.uri LIKE '%acme-sync%'")[0]
    assert n == 1


def test_without_an_uploader_id_nothing_is_queued(store, env):
    tr = FakeTransport()
    out = bf().run_auto(store, str(env), owners(), "", settings(), tr, now=NOW, sleep=lambda s: None)
    assert out["status"] == "nothing" and tr.requests == []


SAME_NAME = "live/emily/2026-12-08-1000-acme-weekly.md"   # Emily recorded the same meeting: the same file name


def _emily_same_name(store, env):
    put(env, SAME_NAME, "# Live transcript\n\n- Start: 2026-12-08 10:00:00\n\n[10:00:10] Emily (en): the codename is "
        "Pelican.\n[10:00:20] Mike (en): we adopt the Pelican plan.\n")
    ingest(store, env)
    assert store.one("SELECT 1 FROM source WHERE uri=?", (SAME_NAME,))


@pytest.mark.parametrize("key", ["2026-12-08-1000-acme-weekly", "2026-12-08-1000-acme-weekly.md"])
def test_a_file_name_or_stem_key_never_makes_a_call_own(store, env, key):
    # review r1: the owner is found by the exact source uri only; a name match is no proof of who recorded the call
    _emily_same_name(store, env)
    p = bf().plan(store, {key: ME}, ME, NOW)
    assert p["auto"] == [] and p["older"] == []
    tr = FakeTransport()
    out = bf().run_auto(store, str(env), {key: ME}, ME, settings(), tr, now=NOW, sleep=lambda s: None)
    assert out["status"] == "nothing" and tr.requests == []


def test_a_colleagues_call_with_the_same_name_is_never_queued(store, env):
    _emily_same_name(store, env)
    p = bf().plan(store, owners(), ME, NOW)
    uris = [r["uri"] for r in p["auto"] + p["older"]]
    assert SAME_NAME not in uris and "live/2026-12-08-acme/2026-12-08-1000-acme-weekly.md" in uris
    tr = FakeTransport()
    bf().run_auto(store, str(env), owners(), ME, settings(), tr, now=NOW, sleep=lambda s: None)
    assert "Kestrel" in words_sent(tr) and not any("Pelican" in r["user"] for r in tr.requests)


def test_only_calls_are_backfilled_never_files(store, env):
    put(env, "docs/plan.md", "# Plan\nThe Halberd rollout starts in March for Acme.\n")
    ingest(store, env)
    tr = FakeTransport()
    bf().run_auto(store, str(env), dict(owners(), **{"docs/plan.md": ME}), ME, settings(), tr, now=NOW,
                  sleep=lambda s: None)
    assert not any("Halberd" in r["user"] for r in tr.requests)


# ---------------------------------------------------------------- age and order

def test_last_90_days_newest_first_and_older_on_request(store, env):
    p = bf().plan(store, owners(), ME, NOW)
    assert [r["uri"].rsplit("/", 1)[-1][:10] for r in p["auto"]] == ["2026-12-08", "2026-12-01"]
    assert [r["uri"].rsplit("/", 1)[-1][:10] for r in p["older"]] == ["2026-09-01"]
    tr = FakeTransport()
    bf().run_auto(store, str(env), owners(), ME, settings(), tr, now=NOW, sleep=lambda s: None)
    firsts = [w for r in tr.requests for w in stems_of(r["user"])]
    assert firsts.index("Kestrel") < firsts.index("Bluebird")           # newest first
    assert "Osprey" not in firsts                                       # the 102-day-old call was not sent


def test_older_calls_show_the_estimate_first_and_send_nothing_until_confirmed(store, env):
    tr = FakeTransport()
    out = bf().run_older(store, str(env), owners(), ME, settings(), tr, now=NOW, sleep=lambda s: None)
    assert out["status"] == "needs_confirm" and tr.requests == []
    est = out["estimate"]
    assert est["calls"] == 1 and est["segments"] >= 1 and est["usd_cap"] is not None
    # the estimate counts only that one older call, not the recent ones
    assert est["segments"] < W.estimate(store, str(env), "api")["segments"]
    out = bf().run_older(store, str(env), owners(), ME, settings(), tr, now=NOW, confirmed=True, sleep=lambda s: None)
    assert out["status"] == "done" and words_sent(tr) == {"Osprey"}


def test_older_confirmed_run_is_still_under_the_allowance(store, env):
    a = W.allowance(RULES)
    ledger([{"route": "api", "usd": a["usd"], "project": "other"}])
    tr = FakeTransport()
    out = bf().run_older(store, str(env), owners(), ME, settings(), tr, now=NOW, confirmed=True, sleep=lambda s: None)
    assert out["status"] == "ceiling" and out["error"] == "daily_allowance" and tr.requests == []


def test_an_older_colleague_call_is_never_in_the_estimate(store, env):
    put(env, "live/2026-08-01-acme/2026-08-01-1000-acme-old.md",
        "# Live transcript\n\n- Start: 2026-08-01 10:00:00\n\n[10:00:10] Emily (en): the codename is Plover.\n")
    ingest(store, env)
    est = bf().older_estimate(store, str(env), owners(), ME, "api", now=NOW)
    assert est["calls"] == 1


def test_the_command_line_with_nothing_owned_sends_nothing(store, env, capsys, monkeypatch):
    tr = FakeTransport()
    monkeypatch.setattr(W, "ChildTransport", lambda: tr)
    monkeypatch.setattr("livetips_m0.evidence.store.store_path", lambda uid: store.path)
    code = bf().main(["--project-uid", "p-1", "--root", str(env), "--route", "api",
                      "--owners-json", json.dumps({"uploader_id": ME, "calls": {}})])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and out["status"] == "nothing" and tr.requests == []


def test_the_command_line_reads_the_own_calls(store, env, capsys, monkeypatch):
    tr = FakeTransport()
    monkeypatch.setattr("livetips_m0.evidence.store.store_path", lambda uid: store.path)
    code = bf().main(["--project-uid", "p-1", "--root", str(env), "--route", "api",
                      "--settings-json", json.dumps({"poll_s": 0.05}),
                      "--owners-json", json.dumps({"uploader_id": ME, "calls": owners()})], transport=tr)
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and out["status"] == "done" and out["queued"] == 2
    assert words_sent(tr) == {"Bluebird", "Kestrel"}


def test_an_old_call_edited_later_stays_older(store, env):
    """A re-saved transcript gets a new revision dated by the file's mtime; the call's age is still its first date."""
    import os
    f = Path(env) / "live" / "2026-09-01-acme" / "2026-09-01-1000-acme-kickoff.md"
    f.write_text(f.read_text(encoding="utf-8").replace("Mike (en)", "Mike R. (en)"), encoding="utf-8")
    t = NOW.timestamp() - 86400                 # saved yesterday
    os.utime(f, (t, t))
    ingest(store, env)
    assert store.one("SELECT count(*) FROM revision rv JOIN source s ON s.id=rv.source_id"
                     " WHERE s.uri LIKE '%kickoff%'")[0] >= 2
    p = bf().plan(store, owners(), ME, NOW)
    assert not any("kickoff" in r["uri"] for r in p["auto"])
    assert any("kickoff" in r["uri"] for r in p["older"])


def test_a_call_read_by_an_older_rules_version_is_not_this_paths_job(store, env):
    with store.conn:
        store.conn.execute("UPDATE revision SET extract_state='done', extractor='0:old:10'")
    assert bf().plan(store, owners(), ME, NOW) == {"auto": [], "older": [], "foreign": 0}
