"""W15 (parity D11): open the meeting in the right place, in the core (meeting_launch.py; MeetingLaunch.swift)."""
import json

from livetips_m0 import meeting_launch as ml

LS = json.dumps({"profile": {"info_cache": {
    "Default": {"name": "Person 1", "user_name": "mike@orbit.com"},
    "Profile 2": {"name": "Work", "user_name": "mike@acme.com"},
    "Profile 3": {"name": "Guest", "user_name": ""}}}})
ENV = {"chrome": r"C:\Chrome\chrome.exe", "profiles": ml.parse_local_state(LS), "meet_dirs": ["Profile 2"], "teams_app": True, "zoom_app": True}


def test_platform_and_the_apps_own_links():
    assert [ml.platform_of(x) for x in ("https://meet.google.com/abc-defg-hij", "https://teams.microsoft.com/l/meetup-join/x",
                                        "https://orbit.zoom.us/j/123?pwd=p", "https://example.com")] == ["meet", "teams", "zoom", "other"]
    assert ml.zoom_app("https://orbit.zoom.us/j/123456789?pwd=abc") == "zoommtg://zoom.us/join?action=join&confno=123456789&pwd=abc"
    assert ml.teams_app("https://teams.microsoft.com/l/meetup-join/x") == "msteams:/l/meetup-join/x"
    w = ml.Way("chrome", "mike@acme.com")
    assert ml.url_for("https://meet.google.com/abc?authuser=0", w) == "https://meet.google.com/abc?authuser=mike%40acme.com"
    assert "msLaunch=false" in ml.url_for("https://teams.microsoft.com/l/x", ml.Way("browser"))


def test_profiles_are_named_by_email_and_ways_follow_the_mac_order():
    assert [ml.key_of(p) for p in ENV["profiles"]] == ["mike@orbit.com", "mike@acme.com", "guest"]
    ids = [w.id for w in ml.ways("meet", ENV["profiles"], ENV["meet_dirs"])]
    assert ids == ["meetApp:mike@acme.com", "chrome:mike@orbit.com", "chrome:mike@acme.com", "chrome:guest", "browser"]
    ids = [w.id for w in ml.ways("zoom", ENV["profiles"], zoom_app=True)]
    assert ids[0] == "zoomApp" and ids[-1] == "browser"
    assert ml.Way.from_id("meetApp:mike@acme.com|emily@acme.com").account == "emily@acme.com"


def test_what_worked_for_the_series_opens_at_once_and_wrong_place_turns_it_around(tmp_path):
    h = tmp_path / "meeting-launches.json"
    link = "https://orbit.zoom.us/j/1"
    p = ml.plan(link, series="s1", env=ENV, history=[])
    assert p["auto"] is False and p["ways"][0]["id"] == "zoomApp" and p["ways"][0]["url"].startswith("zoommtg://")
    ml.record(link, "chrome:mike@orbit.com", series="s1", p=h)
    p = ml.plan(link, series="s1", env=ENV, history=ml.load_history(h))
    assert p["auto"] is True and p["ways"][0]["id"] == "chrome:mike@orbit.com"
    assert p["ways"][0]["argv"] == [r"C:\Chrome\chrome.exe", "--profile-directory=Default", link]
    ml.record(link, "chrome:mike@orbit.com", series="s1", ok=False, p=h)
    p = ml.plan(link, series="s1", env=ENV, history=ml.load_history(h))
    assert p["auto"] is False and p["ways"][-1]["id"] != "zoomApp" and p["ways"][0]["id"] == "zoomApp"


def test_without_chrome_only_the_apps_and_the_browser_are_offered():
    env = {"chrome": None, "profiles": [], "meet_dirs": [], "teams_app": False, "zoom_app": False}
    p = ml.plan("https://meet.google.com/x", env=env, history=[])
    assert [w["id"] for w in p["ways"]] == ["browser"] and p["ways"][0]["url"] == "https://meet.google.com/x"


def test_the_one_shot_refuses_anything_but_a_meeting_link():
    assert ml.main(["plan", "--link", "file:///C:/Windows/system32/calc.exe"]) == 1
