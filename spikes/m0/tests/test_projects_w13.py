"""Parity D12 (PB-208, PB-196): the Mac's project registry rules re-homed in the core, same projects.json."""
import json
import os

import pytest

from livetips_m0 import projects as P


def test_slug_folder_name_links_glossary():
    assert P.slug("Acme  Corp_West!") == "acme-corp-west"
    assert P.slug("???") == "project"
    assert P.slug("Київ Проєкт") == "київ-проєкт"
    assert P.folder_name("  ..a/b:c\\d   e ") == "a b c d e"
    assert len(P.folder_name("x" * 200)) == 80
    assert P.links("see <https://acme.com/x>, http://localhost ftp://a.b https://acme.com/x; https://b.io") == [
        "https://acme.com/x", "https://b.io"]
    assert P.glossary("SLA, sla,\n  Kickoff ,") == ["SLA", "Kickoff"]
    assert P.fold("Acme-Corp west") == "acmecorpwest"


def test_new_folder_counts_up(tmp_path):
    (tmp_path / "Acme").mkdir()
    (tmp_path / "Acme 2").mkdir()
    assert P.new_folder(str(tmp_path), "Acme") == str(tmp_path / "Acme 3")
    assert P.new_folder("", "Acme") == ""


def test_default_folder_pb208(tmp_path):
    assert P.default_folder("D:/calls", tmp_path)["root"] == "D:/calls"
    r = P.default_folder("", tmp_path)
    assert r == {"root": str(tmp_path / "Pacenote Projects"), "created": True, "error": None}
    assert (tmp_path / "Pacenote Projects").is_dir()
    assert P.default_folder("", tmp_path)["created"] is False
    (tmp_path / "work").mkdir()
    assert P.default_folder("", tmp_path)["root"] == str(tmp_path / "work")


def test_create_use_remove_keep_the_mac_shape(tmp_path):
    support, home = tmp_path / "support", tmp_path / "home"
    home.mkdir()
    out = P.create(support, {"name": "Acme", "about": "A client", "links": "https://acme.com", "glossary": "SLA"}, str(home))
    root = home / "Pacenote Projects" / "My workspace" / "Acme"
    assert out["created"] == "acme" and root.is_dir() and out["current"] == "acme"
    assert not (root / "live").exists(), "the wizard makes only the folder, as on the Mac"
    raw = json.loads((support / "projects.json").read_text(encoding="utf-8"))
    p = raw["projects"][0]
    assert (p["name"], p["slug"], p["status"], p["links"], p["glossary"]) == ("Acme", "acme", "active", ["https://acme.com"], ["SLA"])
    assert raw["lastUsed"] == "project:acme"
    assert any(w["name"] == "My calls" for w in raw["workspaces"])
    with pytest.raises(P.Refused) as e:
        P.create(support, {"name": "Other", "folderMode": "existing", "existing": str(root)}, str(home))
    assert e.value.key == "projects.err.known" and e.value.values == {"name": "Acme"}
    two = P.create(support, {"name": "Acme"}, str(home))
    assert two["created"] == "acme-2" and two["root"].endswith("Acme 2")
    reg = P.Registry(support)
    assert reg.exclude("acme") and not reg.exclude("gone")
    reg.save()
    raw = json.loads((support / "projects.json").read_text(encoding="utf-8"))
    assert [x["slug"] for x in raw["projects"]] == ["acme-2"] and any(P.same_path(x, str(root)) for x in raw["excluded"])
    assert root.is_dir(), "removing a project never touches its folder"


def test_unknown_keys_survive_and_missing_folder_is_shown(tmp_path):
    support = tmp_path / "s"
    support.mkdir()
    (support / "projects.json").write_text(json.dumps({"projects": [{"name": "Old", "root": str(tmp_path / "gone"),
                                                                      "crmCompanyId": "42"}], "extraWorkspaces": ["x"]}))
    reg = P.Registry(support)
    assert reg.view()["projects"][0]["missing"] is True
    reg.save()
    raw = json.loads((support / "projects.json").read_text(encoding="utf-8"))
    assert raw["projects"][0]["crmCompanyId"] == "42" and raw["extraWorkspaces"] == ["x"]


def test_adopt_the_old_windows_folder_once(tmp_path):
    support, docs = tmp_path / "s", tmp_path / "Pacenote"
    docs.mkdir()
    assert P.adopt(support, str(docs))["adopted"] == "pacenote"
    assert P.adopt(support, str(docs))["adopted"] is None
    reg = P.Registry(support)
    reg.exclude("pacenote")
    reg.save()
    assert P.adopt(support, str(docs))["adopted"] is None, "a removed folder never comes back by itself"


def test_cli_answers_json(tmp_path, capsys):
    assert P.main(["list", "--support", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"projects": [], "current": ""}
    assert P.main(["use", "--support", str(tmp_path), "--slug", "x"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "projects.err.gone"


def test_the_call_languages_of_a_project(tmp_path, capsys):
    """PB-266 on Windows: any Whisper languages for the project and the client; what the old wizard wrote by itself
    (the window's language) is not a choice."""
    support, home = tmp_path / "s", tmp_path / "home"
    home.mkdir()
    out = P.create(support, {"name": "Acme", "language": "uk+en+pl+de+yue+fr", "clientLanguage": "en-US"}, str(home))
    row = out["projects"][0]
    assert (row["callLanguages"], row["clientLanguage"]) == ("uk+en+pl+de+yue", "en")
    raw = json.loads((support / "projects.json").read_text(encoding="utf-8"))
    raw["projects"].append({"name": "Old", "root": str(tmp_path), "defaultLanguage": "en"})
    (support / "projects.json").write_text(json.dumps(raw), encoding="utf-8")
    old = next(x for x in P.Registry(support).view()["projects"] if x["name"] == "Old")
    assert (old["language"], old["callLanguages"]) == ("en", "")
    req = tmp_path / "r.json"
    req.write_text(json.dumps({"slug": "old", "language": "es+en", "clientLanguage": ""}), encoding="utf-8")
    assert P.main(["language", "--support", str(support), "--request", str(req)]) == 0
    view = json.loads(capsys.readouterr().out)
    assert next(x for x in view["projects"] if x["slug"] == "old")["callLanguages"] == "es+en"
    req.write_text(json.dumps({"slug": "gone", "language": "es"}), encoding="utf-8")
    assert P.main(["language", "--support", str(support), "--request", str(req)]) == 1


@pytest.mark.parametrize("prefs, want", [
    ({"default": "server_copy", "confirmed": True}, "server_copy"),
    ({"default": "server", "confirmed": True}, "server"),
    ({"default": "server_copy"}, None),                                 # not confirmed here nor sent by the server
    ({}, None),
])
def test_a_new_project_starts_in_the_default_storage_mode(tmp_path, prefs, want):
    # QA live (0.36.1): Settings says "New projects start in ..."; the Mac's wizard sets it for a folder it made
    support, home = tmp_path / "support", tmp_path / "home"
    home.mkdir()
    (support / "state").mkdir(parents=True)
    (support / "state" / "storage-prefs.json").write_text(json.dumps(prefs), encoding="utf-8")
    P.create(support, {"name": "Acme"}, str(home))
    (home / "old").mkdir()
    P.create(support, {"name": "Old", "folderMode": "existing", "existing": str(home / "old")}, str(home))
    raw = {p["slug"]: p for p in json.loads((support / "projects.json").read_text(encoding="utf-8"))["projects"]}
    assert raw["acme"].get("storage_mode") == want
    assert raw["old"].get("storage_mode") is None                       # an existing folder needs the move first
