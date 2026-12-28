"""W15 (parity H2): one settings schema (rules/settings.schema.json) for every client, read and written by app_settings."""
import json
import re
from pathlib import Path

from livetips_m0 import app_settings as s

ROOT = Path(__file__).resolve().parents[3]


def test_a_missing_file_reads_as_the_defaults(tmp_path):
    st = s.load(tmp_path / "settings.json")
    assert st["tipFrequency"] == "normal" and st["agreementCheck"] is True and st["stealthDefault"] is True
    assert st["callAgent"]["enabled"] is False and st["callAgent"]["maxUSDPerCall"] == 1.0
    assert st["hotkeys"] == {"help": "Ctrl+Alt+H", "pause": "Ctrl+Alt+P", "mute": "Ctrl+Alt+M"}
    assert st["startAtLogin"] is False


def test_wrong_values_read_as_default_and_unknown_keys_stay(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"tipFrequency": "loud", "budget": {"callHardUSD": -3}, "nameAliases": ["Mike", 4],
                             "futureKey": {"x": 1}}), encoding="utf-8")
    st = s.load(p)
    assert st["tipFrequency"] == "normal" and st["budget"]["callHardUSD"] == 5.0 and st["nameAliases"] == []
    assert st["futureKey"] == {"x": 1}


def test_set_keeps_the_old_value_for_a_refused_one_and_merges_objects(tmp_path):
    p = tmp_path / "settings.json"
    s.set_values({"tipFrequency": "fewer", "callAgent": {"enabled": True}}, p)
    st, rejected = s.set_values({"tipFrequency": "never", "callAgent": {"maxUSDPerCall": 2.5},
                                 "hotkeys": {"help": "Ctrl+Alt+J", "pause": "Ctrl+Alt+PP"}}, p)
    assert rejected == ["tipFrequency", "hotkeys.pause"]
    assert st["tipFrequency"] == "fewer"
    assert st["callAgent"] == dict(st["callAgent"], enabled=True, maxUSDPerCall=2.5)
    assert st["hotkeys"]["help"] == "Ctrl+Alt+J" and st["hotkeys"]["pause"] == "Ctrl+Alt+P"
    assert json.loads(p.read_text(encoding="utf-8"))["tipFrequency"] == "fewer"


def test_the_tips_engine_gets_the_mac_names(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    s.set_values({"tipFrequency": "more", "hedgeEnabled": False, "callAgent": {"enabled": True, "model": "claude-opus-5-5"}})
    sc = s.sidecar()
    assert sc["tip_frequency"] == "more" and sc["hedge"] == {"enabled": False} and sc["agreement_check"] is True
    assert sc["agent"]["enabled"] is True and sc["agent"]["model"] == "claude-opus-5-5"
    assert sc["budget_usd"] == {"call_soft_usd": 2.0, "call_hard_usd": 5.0, "monthly_hard_usd": 100.0}
    assert sc["edits_log"].endswith("edits.jsonl")


def test_the_schema_names_are_the_mac_appconfig_names():
    """Every Mac-side key of the schema is a `public var` of AppConfig (Settings.swift); the Windows-only ones say so."""
    swift = (ROOT / "app/Sources/LiveTipsCore/Settings.swift").read_text(encoding="utf-8")
    names = set(re.findall(r"public var (\w+)", swift))
    sch = s.schema()
    for k, p in sch["properties"].items():
        if "Windows" in p.get("description", "") or "hidden defaults key" in p.get("description", ""):
            continue
        assert k in names, k
        for sub in p.get("properties", {}):
            assert sub in names, f"{k}.{sub}"


def test_the_schema_defaults_match_the_mac_defaults():
    swift = (ROOT / "app/Sources/LiveTipsCore/Settings.swift").read_text(encoding="utf-8")
    d = s.defaults()
    for k in ("tipFrequency", "agreementCheck", "hedgeEnabled", "answerAny", "stealthDefault", "consentSay", "threadWeb"):
        m = re.search(rf"public var {k}(?:: \w+)? = (.+)", swift)
        assert m, k
        want = m.group(1).split("//")[0].strip().strip('"')
        assert str(d[k]).lower() == want.lower(), k


def test_the_recorders_config_follows_speakers_local_ai_and_names(tmp_path):
    core = tmp_path / "config.json"
    core.write_text(json.dumps({"model": "small", "speakers_enabled": True}), encoding="utf-8")
    s.set_values({"speakersEnabled": False, "nameAliases": ["Mike"], "localAI": {"enabled": False}}, tmp_path / "settings.json")
    c = json.loads(core.read_text(encoding="utf-8"))
    assert c == {"model": "small", "speakers_enabled": False, "semantic_enabled": False, "name_aliases": ["Mike"]}
    s.set_values({"nameAliases": []}, tmp_path / "settings.json")
    assert "name_aliases" not in json.loads(core.read_text(encoding="utf-8"))
    (tmp_path / "other").mkdir()
    s.set_values({"speakersEnabled": False}, tmp_path / "other" / "settings.json")
    assert not (tmp_path / "other" / "config.json").exists()


def test_live_tips_show_as_the_window_or_the_card(tmp_path):
    p = tmp_path / "settings.json"
    assert s.load(p)["tipsWindowMode"] == "window"
    s.set_values({"tipsWindowMode": "card"}, p)
    assert s.load(p)["tipsWindowMode"] == "card"
    p.write_text(json.dumps({"tipsWindowMode": "floating"}), encoding="utf-8")
    assert s.load(p)["tipsWindowMode"] == "window"


def test_the_style_is_broadsheet_by_default_and_only_a_known_one_is_kept(tmp_path):
    p = tmp_path / "settings.json"
    assert s.load(p)["appearanceStyle"] == "broadsheet"
    s.set_values({"appearanceStyle": "roadbook"}, p)
    assert s.load(p)["appearanceStyle"] == "roadbook"
    p.write_text(json.dumps({"appearanceStyle": "neon"}), encoding="utf-8")
    assert s.load(p)["appearanceStyle"] == "broadsheet"


# PB-449: Daybook on Windows, and the Dev line opens in it once (the Mac's 0.36.2 rule, AppConfig.resolvedStyle)

def test_daybook_is_a_style_and_the_line_default_comes_from_the_shell(tmp_path, monkeypatch):
    p = tmp_path / "settings.json"
    s.set_values({"appearanceStyle": "daybook"}, p)
    assert s.load(p)["appearanceStyle"] == "daybook"
    monkeypatch.setenv("PN_DEFAULT_STYLE", "daybook")
    assert s.build_default() == "daybook"
    monkeypatch.setenv("PN_DEFAULT_STYLE", "neon")
    assert s.build_default() == "broadsheet"
    monkeypatch.delenv("PN_DEFAULT_STYLE")
    assert s.build_default() == "broadsheet"


def test_the_style_rule_is_the_macs_with_its_vectors():
    """The vectors of CoreChecks (main.swift, PB-152, 0.32.0 and the Daybook default), the same function."""
    r = s.resolved_style
    for st, done, d, want in [("roadbook", False, "roadbook", "roadbook"), ("roadbook", False, "volya", "volya"),
                              ("roadbook", True, "volya", "roadbook"), ("broadsheet", False, "roadbook", "broadsheet"),
                              ("volya", False, "broadsheet", "volya"), (None, False, "roadbook", "roadbook"),
                              (None, True, "volya", "volya"), ("classic", True, "roadbook", "roadbook")]:
        assert r(st, done, d) == want, (st, done, d)
    for st, done, d, want in [("roadbook", False, "volya", "volya"), ("broadsheet", False, "volya", "volya"),
                              ("broadsheet", True, "volya", "broadsheet"), ("roadbook", True, "volya", "roadbook"),
                              ("broadsheet", False, "broadsheet", "broadsheet"), ("roadbook", False, "roadbook", "roadbook"),
                              (None, False, "volya", "volya")]:
        assert r(st, True, d, volya_pass_done=done) == want, (st, done, d)
    for st, v, dd, d, want in [("volya", True, False, "daybook", "daybook"), ("volya", True, True, "daybook", "volya"),
                               ("roadbook", True, False, "daybook", "roadbook"), ("broadsheet", True, False, "daybook", "broadsheet"),
                               ("roadbook", False, False, "daybook", "daybook"), ("broadsheet", False, False, "daybook", "daybook"),
                               ("daybook", True, False, "daybook", "daybook"), (None, True, True, "daybook", "daybook"),
                               ("volya", True, False, "broadsheet", "volya"), ("volya", True, False, "volya", "volya"),
                               ("daybook", True, False, "broadsheet", "daybook")]:
        assert r(st, True, d, volya_pass_done=v, daybook_pass_done=dd) == want, (st, v, dd, d)


def run_get(monkeypatch, tmp_path, default):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    if default:
        monkeypatch.setenv("PN_DEFAULT_STYLE", default)
    else:
        monkeypatch.delenv("PN_DEFAULT_STYLE", raising=False)
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert s.main(["get"]) == 0
    return json.loads(out.getvalue())["settings"]


def test_a_fresh_dev_install_opens_in_daybook_and_the_file_says_so(tmp_path, monkeypatch):
    assert run_get(monkeypatch, tmp_path, "daybook")["appearanceStyle"] == "daybook"
    on_disk = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert on_disk["appearanceStyle"] == "daybook" and on_disk["appearanceStyleDaybookPass"] is True  # the tips window reads it


def test_the_dev_line_moves_its_old_default_once_and_keeps_a_later_pick(tmp_path, monkeypatch):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"appearanceStyle": "broadsheet", "appearance": "dark"}), encoding="utf-8")
    st = run_get(monkeypatch, tmp_path, "daybook")
    assert st["appearanceStyle"] == "daybook" and st["appearance"] == "dark"   # the mode never changes
    s.set_values({"appearanceStyle": "broadsheet"}, p)
    assert run_get(monkeypatch, tmp_path, "daybook")["appearanceStyle"] == "broadsheet"
    s.set_values({"appearanceStyle": "volya"}, p)
    assert run_get(monkeypatch, tmp_path, "daybook")["appearanceStyle"] == "volya"


def test_the_standard_line_keeps_broadsheet_and_moves_nothing(tmp_path, monkeypatch):
    assert run_get(monkeypatch, tmp_path, None)["appearanceStyle"] == "broadsheet"
    p = tmp_path / "settings.json"
    for st in ("roadbook", "volya", "classic", "daybook"):
        p.write_text(json.dumps({"appearanceStyle": st}), encoding="utf-8")
        assert run_get(monkeypatch, tmp_path, "broadsheet")["appearanceStyle"] == st


def test_a_pick_before_the_first_read_is_not_moved_later(tmp_path, monkeypatch):
    """set_values runs the pass on what it reads, so the file it writes has the pass done."""
    monkeypatch.setenv("PN_DEFAULT_STYLE", "daybook")
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"appearanceStyle": "broadsheet"}), encoding="utf-8")
    s.set_values({"appearanceStyle": "roadbook"}, p)
    assert json.loads(p.read_text(encoding="utf-8"))["appearanceStyleDaybookPass"] is True
    assert run_get(monkeypatch, tmp_path, "daybook")["appearanceStyle"] == "roadbook"
