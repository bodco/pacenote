"""PB-162 T8 (docs/specs/PB-162-ai-routes-v1.md 5.4, 5.6, 8.3, 11.2, decisions 8 and 14): the named parameters of
/v1 asks and `apps_plan_accounts` per plan route live in rules/apps.yaml. The loader is strict: a missing or
malformed value is an error naming the key, never a silent default (so the release switch never fails open)."""
import copy
from pathlib import Path

import pytest
import yaml

from livetips_m0 import apps_rules as AR

REPO = Path(__file__).resolve().parents[3]
FILE = REPO / "rules" / "apps.yaml"

EXPECTED = {
    "rate_per_minute": 30,
    "rate_per_day": 500,
    "concurrency_per_route": 1,
    "queue": 5,
    "max_input_chars": 60000,
    "default_output_tokens": 800,
    "ask_dedup_window_s": 86400,
    "ask_result_hold_s": 600,
    "ask_clock_skew_s": 300,
    "relay_queued_s": 30,
    "relay_unread_s": 120,
    "busy_retry_after_s": 60,       # T15
}


def doc() -> dict:
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))


def write(tmp_path: Path, d: dict) -> Path:
    (tmp_path / "apps.yaml").write_text(yaml.safe_dump(d, sort_keys=False), encoding="utf-8")
    return tmp_path


def test_values_of_decisions_8_and_14():
    r = AR.load()
    assert r["limits"] == EXPECTED
    for v in r["limits"].values():
        assert type(v) is int


def test_plan_accounts_release_values_and_person_default():
    p = AR.load()["apps_plan_accounts"]
    assert set(p) == {"code", "codex"}          # 11.2: no gemini plan route
    for route in ("code", "codex"):
        assert p[route] == {"release": True, "person_default": False}


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_each_missing_limit_fails_naming_it(tmp_path, key):
    d = doc()
    del d["limits"][key]
    with pytest.raises(AR.AppsRulesInvalid, match=key):
        AR.load(write(tmp_path, d))


@pytest.mark.parametrize("route", ["code", "codex"])
@pytest.mark.parametrize("field", ["release", "person_default"])
def test_each_missing_plan_account_value_fails(tmp_path, route, field):
    d = doc()
    del d["apps_plan_accounts"][route][field]
    with pytest.raises(AR.AppsRulesInvalid, match=route):
        AR.load(write(tmp_path, d))


@pytest.mark.parametrize("route", ["code", "codex"])
def test_a_missing_plan_route_fails(tmp_path, route):
    d = doc()
    del d["apps_plan_accounts"][route]
    with pytest.raises(AR.AppsRulesInvalid, match=route):
        AR.load(write(tmp_path, d))


def test_missing_file_or_block_fails(tmp_path):
    with pytest.raises(AR.AppsRulesInvalid):
        AR.load(tmp_path)
    d = doc()
    del d["apps_plan_accounts"]
    with pytest.raises(AR.AppsRulesInvalid, match="apps_plan_accounts"):
        AR.load(write(tmp_path, d))


@pytest.mark.parametrize("bad", ["off", "on", 0, 1, None, "false"])
def test_a_switch_must_be_a_real_bool(tmp_path, bad):
    d = doc()
    d["apps_plan_accounts"]["code"]["release"] = bad
    with pytest.raises(AR.AppsRulesInvalid, match="code"):
        AR.load(write(tmp_path, d))


@pytest.mark.parametrize("bad", [True, 0, -1, "30", 1.5, None])
def test_a_limit_must_be_a_positive_int(tmp_path, bad):
    d = doc()
    d["limits"]["rate_per_minute"] = bad
    with pytest.raises(AR.AppsRulesInvalid, match="rate_per_minute"):
        AR.load(write(tmp_path, d))


def test_gemini_or_any_other_plan_route_is_refused(tmp_path):
    for extra in ("gemini", "api", "local"):
        d = doc()
        d["apps_plan_accounts"][extra] = {"release": True, "person_default": False}
        with pytest.raises(AR.AppsRulesInvalid, match=extra):
            AR.load(write(tmp_path, d))


def test_person_default_on_is_refused(tmp_path):
    """11.2: the person's switch is off by default; a release cannot ship it on."""
    d = doc()
    d["apps_plan_accounts"]["codex"]["person_default"] = True
    with pytest.raises(AR.AppsRulesInvalid, match="codex"):
        AR.load(write(tmp_path, d))


def test_unknown_limit_key_fails(tmp_path):
    d = doc()
    d["limits"]["zz_not_a_limit"] = 1
    with pytest.raises(AR.AppsRulesInvalid, match="zz_not_a_limit"):
        AR.load(write(tmp_path, d))


# 11.2: effective = release value AND the person's switch, on the person's own Mac only

def test_plan_account_off_by_default():
    r = AR.load()
    for route in ("code", "codex"):
        assert AR.plan_account_offered(r, route, {}, "macos") is False
        assert AR.plan_account_offered(r, route, None, "macos") is False


def test_person_switch_on_for_one_route_only():
    r = AR.load()
    sw = {"code": True}
    assert AR.plan_account_offered(r, "code", sw, "macos") is True
    assert AR.plan_account_offered(r, "codex", sw, "macos") is False


def test_release_off_overrides_the_person_switch(tmp_path):
    d = doc()
    d["apps_plan_accounts"]["code"]["release"] = False
    r = AR.load(write(tmp_path, d))
    assert AR.plan_account_offered(r, "code", {"code": True, "codex": True}, "macos") is False
    assert AR.plan_account_offered(r, "codex", {"code": True, "codex": True}, "macos") is True


def test_no_plan_route_for_gemini_or_key_routes():
    r = AR.load()
    on = {k: True for k in ("code", "codex", "gemini", "api", "openai", "local")}
    for route in ("gemini", "api", "openai", "local"):
        assert AR.plan_account_offered(r, route, on, "macos") is False


@pytest.mark.parametrize("platform", ["windows", "linux", "", None])
def test_never_offered_off_the_mac(platform):
    """Section 9 and 11.2: plan routes for apps on a Windows executor stay off until the owner says otherwise."""
    r = AR.load()
    assert AR.plan_account_offered(r, "code", {"code": True}, platform) is False


@pytest.mark.parametrize("bad", ["on", 1, "true", None])
def test_a_non_bool_person_switch_is_off(bad):
    r = AR.load()
    assert AR.plan_account_offered(r, "code", {"code": bad}, "macos") is False


@pytest.mark.parametrize("bad", [["code"], "code", True, 1])
def test_malformed_switches_are_off(bad):
    assert AR.plan_account_offered(AR.load(), "code", bad, "macos") is False


def test_loaded_rules_are_not_shared():
    r = AR.load()
    r["limits"]["max_input_chars"] = 1
    r["apps_plan_accounts"]["code"]["release"] = False
    assert AR.load()["limits"]["max_input_chars"] == 60000
    assert AR.load()["apps_plan_accounts"]["code"]["release"] is True


# 5.4 and 6.2: input_too_large over max_input_chars, counted in characters (code points) over all messages

def msgs(*sizes, ch="a"):
    return [{"role": "user", "content": ch * n} for n in sizes]


def test_input_at_the_limit_passes_and_one_over_fails():
    r = AR.load()
    assert AR.input_chars(msgs(60000)) == 60000
    assert AR.check_input(msgs(60000), r) is None
    p = AR.check_input(msgs(60001), r)
    assert p == {"type": "input_too_large", "title": "Input too large", "status": 413, "limit": 60000}


def test_input_is_summed_over_all_messages():
    r = AR.load()
    assert AR.check_input(msgs(30000, 30000), r) is None
    assert AR.check_input(msgs(30000, 30000, 1), r)["type"] == "input_too_large"


def test_characters_not_bytes():
    r = AR.load()
    cyr = msgs(60000, ch=chr(0x436))            # 2 bytes each in UTF-8
    assert len(cyr[0]["content"].encode("utf-8")) == 120000
    assert AR.check_input(cyr, r) is None
    emoji = msgs(60000, ch="\U0001F600")        # one code point, 4 bytes
    assert AR.check_input(emoji, r) is None


def test_limit_comes_from_the_rules_file(tmp_path):
    d = doc()
    d["limits"]["max_input_chars"] = 10
    r = AR.load(write(tmp_path, d))
    assert AR.check_input(msgs(10), r) is None
    assert AR.check_input(msgs(11), r)["limit"] == 10


def test_the_problem_carries_no_text():
    r = AR.load()
    p = AR.check_input([{"role": "user", "content": "CANARY-" + "x" * 60000}], r)
    assert "CANARY" not in repr(p)
    assert set(p) == {"type", "title", "status", "limit"}


def test_rules_file_states_the_owner_rule():
    text = FILE.read_text(encoding="utf-8")
    assert chr(0x2014) not in text            # no em dash (repo rule)
    low = text.lower()
    for words in ("official", "unmodified", "own mac", "never read", "gemini"):
        assert words in low, words
    assert copy.deepcopy(doc())["schema_version"] == 1
