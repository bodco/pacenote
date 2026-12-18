"""PB-118 (SX9): the Company playbook, an organization's knowledge for HELP NOW, typed questions and auto tips.

One test group per acceptance line:
1. an org-level source (the server playbook's text copy on this Mac: cases, services, standard answers, site links)
   added once and used in every call of the org;
2. HELP NOW, asks and auto tips look there before "no data", never the internet;
3. no evidence: the event and the fallback card say so plainly;
4. org-wide, never mixed with another client's evidence (PB-70/PB-73 client scope stays on the project).
"""
import json
import socket
import time

import pytest

from livetips_m0 import company
from livetips_m0.engine import no_ready_answer
from livetips_m0.transcript import Line
from test_engine import _meeting_engine

RATE = "Our senior engineer rate is 95 USD per hour, billed monthly."
CASE = "Globex case study: we moved their billing to Kafka in 6 weeks and cut failed payments by 40 percent."


def _playbook(tmp_path):
    """The copy the app keeps of the server playbook (PB-133): one .md per item, "<name>-<id8>.md", a title first."""
    d = tmp_path / "company" / "o1"
    d.mkdir(parents=True)
    (d / "Rates-aaaaaaaa.md").write_text("# Rates.docx\n\n" + RATE + "\n", encoding="utf-8")
    (d / "Kafka migration-bbbbbbbb.md").write_text("# Kafka migration.pdf\n\n" + CASE + "\n", encoding="utf-8")
    (d / "Services-cccccccc.md").write_text(
        "# Services.md\n\nWe build data platforms on Kafka and Postgres for fintech teams.\n", encoding="utf-8")
    return d


def _engine(tmp_path, pb, seen, **extra):
    def resp(model, user):
        seen.append(user)
        if "ROLE classify" in user:
            return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
        return json.dumps({"skip": True})
    cfg = dict(extra)
    if pb is not None:
        cfg["company_playbook"] = {"dir": str(pb), "org": "o1"}
    eng, clock = _meeting_engine(tmp_path, resp, **cfg)
    return eng


def _wait(eng):
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)


def _line(text, speaker="them"):
    return Line(1, "10:00:10", speaker, "Other", None, "en", text)


# ---------------------------------------------------------------- 1. an org-level source, added once

def test_the_synced_copy_is_searched_file_by_file(tmp_path):
    d = _playbook(tmp_path)
    assert sorted(company.files(str(d))) == ["Kafka migration-bbbbbbbb.md", "Rates-aaaaaaaa.md", "Services-cccccccc.md"]
    (d / "Pricing page-dddddddd.md").write_text("# Pricing page\n\nLink: https://example.com/pricing\n", encoding="utf-8")
    hits = company.search(str(d), "pricing page link")          # a link is kept as its name and address, not opened
    assert hits and "example.com/pricing" in hits[0]["text"]


def test_case_studies_services_and_standard_answers_are_all_searched(tmp_path):
    d = _playbook(tmp_path)
    (d / "answers-eeeeeeee.md").write_text("# answers.md\n\n## How fast can you start?\nWe start within two weeks of a signed scope.\n",
                                           encoding="utf-8")
    assert "two weeks" in " ".join(h["text"] for h in company.search(str(d), "how fast can you start"))
    assert "95 USD" in " ".join(h["text"] for h in company.search(str(d), "what is your hourly rate"))
    assert any("Kafka" in h["text"] and "Kafka migration-bbbbbbbb" in h["src"] for h in company.search(str(d), "kafka migration case"))
    web = company.search(str(d), "data platforms fintech")
    assert web and web[0]["src"].startswith("Company playbook › Services-cccccccc")


def test_the_same_playbook_serves_every_call_of_the_org(tmp_path):
    pb = _playbook(tmp_path)
    for name in ("project-a", "project-b"):
        root = tmp_path / name
        root.mkdir()
        seen = []
        eng = _engine(tmp_path / ("o-" + name), pb, seen, project_root=str(root))
        ev = eng._ask_event("What is your hourly rate?")
        assert company.HEADER.split("(")[0] in ev and RATE in ev, name


# ---------------------------------------------------------------- 2. HELP NOW, asks and auto tips; never the internet

def test_help_now_gets_the_playbook_without_a_project_folder(tmp_path):
    pb = _playbook(tmp_path)
    seen = []
    eng = _engine(tmp_path, pb, seen)
    assert eng._search_roots() == [] and not eng._lookup_ok()        # no project folder, no sheet
    eng.history.append(_line("What is your hourly rate for a senior engineer?"))
    eng.on_request("sos")
    _wait(eng)
    tip_users = [u for u in seen if "HELP NOW pressed" in u]
    assert tip_users and RATE in tip_users[-1] and "COMPANY PLAYBOOK (" in tip_users[-1]


def test_auto_tip_on_a_question_gets_the_playbook(tmp_path):
    pb = _playbook(tmp_path)
    eng = _engine(tmp_path, pb, [])
    ln = _line("Have you done a Kafka migration before?")
    eng.history.append(ln)
    span = {"line_id": 1, "src": "10:00:10"}
    assert eng._codriver_gate(ln, span, {"trigger": "question_any"}) is None
    assert "COMPANY PLAYBOOK (" in span["event"] and "Kafka" in span["event"]
    # the project's PROJECT PASSAGES heading never holds the playbook (own block)
    assert "Kafka migration-bbbbbbbb" not in span["event"].split("COMPANY PLAYBOOK (")[0]


def test_the_playbook_search_makes_no_network_request(tmp_path, monkeypatch):
    pb = _playbook(tmp_path)

    def refuse(*a, **k):
        raise AssertionError("network during the playbook search")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    assert company.search(str(pb), "hourly rate")


def test_no_playbook_changes_nothing(tmp_path):
    eng = _engine(tmp_path, None, [])
    assert "COMPANY PLAYBOOK" not in eng._ask_event("What is your hourly rate?")
    assert company.block([], False) == ""
    assert no_ready_answer("sos", False, searching=False) == no_ready_answer("sos", False, searching=False, playbook=False)


# ---------------------------------------------------------------- 3. no evidence: say so plainly

def test_no_match_gives_the_plain_no_evidence_rule(tmp_path):
    pb = _playbook(tmp_path)
    eng = _engine(tmp_path, pb, [])
    ev = eng._ask_event("Do you support quantum zebra telepathy?")
    assert company.NO_EVIDENCE in ev and "COMPANY PLAYBOOK (" not in ev
    assert "Never state a company fact" in company.NO_EVIDENCE


def test_fallback_card_says_there_is_no_evidence(tmp_path):
    pb = _playbook(tmp_path)
    seen = []
    eng = _engine(tmp_path, pb, seen)                 # the model skips: no project folder, so no deeper search
    eng.history.append(_line("Do you support quantum zebra telepathy?"))
    eng.on_request("sos")
    _wait(eng)
    tips = [json.loads(l) for l in (tmp_path / "o" / "demo-call.app.tips.jsonl").read_text(encoding="utf-8").splitlines()]
    assert tips[-1]["gist"] == "🆘 No evidence in the brief or the company playbook"
    uk = no_ready_answer("ask", True, searching=False, playbook=True)["gist"]
    assert uk == "Немає підтвердження ні в брифі, ні в плейбуці компанії"


def test_fallback_card_with_a_project_folder_names_the_playbook():
    # review round 1: with a project folder the card said only "searching the project folder"
    en = no_ready_answer("sos", False, searching=True, playbook=True)["gist"]
    assert en == "🆘 No evidence in the company playbook, searching the project folder"
    uk = no_ready_answer("ask", True, searching=True, playbook=True)["gist"]
    assert uk == "Немає підтвердження в плейбуці компанії, шукаю в папці проєкту"
    assert no_ready_answer("ask", False, searching=True)["gist"] == "No ready answer, searching the project folder"


def test_weak_matches_still_carry_the_no_invention_rule(tmp_path):
    pb = _playbook(tmp_path)
    eng = _engine(tmp_path, pb, [])
    ev = eng._ask_event("Does your senior engineer hold a SOC 2 audit certificate?")   # shares words, does not answer
    assert "COMPANY PLAYBOOK (" in ev and company.NO_INVENT in ev and "may not answer the question" in ev


def test_an_empty_playbook_holds_no_company_claim(tmp_path):
    d = tmp_path / "company" / "o1"
    d.mkdir(parents=True)                                   # the server playbook is empty: the copy has no file
    assert company.files(str(d)) == []
    assert company.search(str(d), "how fast can you start within two weeks") == []


@pytest.mark.parametrize("readme", [False, True])
def test_an_empty_playbook_changes_nothing(tmp_path, readme):
    # review round 2: an empty copy (a team organization without a playbook) counted as a playbook, so every call got
    # the no-evidence rule and the "no evidence in the company playbook" card
    d = tmp_path / "company" / "o1"
    d.mkdir(parents=True)
    if readme:
        (d / "README.md").write_text("# not a playbook item\n", encoding="utf-8")
    seen = []
    eng = _engine(tmp_path, d, seen)
    assert company.playbook_dir(eng.cfg) == ""
    assert "COMPANY PLAYBOOK" not in eng._ask_event("What is your hourly rate?")
    eng.history.append(_line("Do you support quantum zebra telepathy?"))
    eng.on_request("sos")
    _wait(eng)
    tips = [json.loads(l) for l in (tmp_path / "o" / "demo-call.app.tips.jsonl").read_text(encoding="utf-8").splitlines()]
    assert tips[-1]["gist"] == no_ready_answer("sos", False, searching=False)["gist"]
    assert "playbook" not in tips[-1]["gist"]


def test_a_question_to_the_pm_gets_the_playbook(tmp_path):
    pb = _playbook(tmp_path)
    seen = []
    eng = _engine(tmp_path, pb, seen)
    ln = _line("Mike, what is your hourly rate for a senior engineer?")
    eng.history.append(ln)
    eng._run_tip(ln, "direct_question", {"line_id": 1, "src": "10:00:10"})
    tip = [u for u in seen if "ROLE classify" not in u]
    assert tip and RATE in tip[-1] and "COMPANY PLAYBOOK (" in tip[-1]


def test_a_failed_model_call_is_not_reported_as_no_evidence(tmp_path):
    pb = _playbook(tmp_path)
    eng = _engine(tmp_path, pb, [])

    class Failed:
        error, text = "timeout", ""
    obj = eng._request_answer(Failed(), "sos", "", _line("Do you support quantum zebra telepathy?"))
    assert "No evidence" not in obj["gist"]


def test_primer_gets_the_playbook_only_when_it_holds_the_topic(tmp_path):
    pb = _playbook(tmp_path)
    eng = _engine(tmp_path, pb, [])
    assert eng._company_block("zebra telepathy", only_found=True) == ""
    assert RATE in eng._company_block("senior engineer rate", only_found=True)


# ---------------------------------------------------------------- 4. org-wide, never another client's evidence

def _two_clients(tmp_path):
    root = tmp_path / "proj"
    (root / "docs" / "acme").mkdir(parents=True)
    (root / "docs" / "globex").mkdir(parents=True)
    (root / "docs" / "acme" / "kafka.md").write_text("# Acme Kafka\n\nAcme wants Kafka topics for orders.\n", encoding="utf-8")
    (root / "docs" / "globex" / "kafka.md").write_text("# Globex Kafka\n\nGlobex private budget for Kafka is 80k.\n",
                                                       encoding="utf-8")
    scope = {"client": "acme", "others": ["globex"], "folders": {"acme": ["docs/acme"], "globex": ["docs/globex"]},
             "root": str(root.resolve()), "why": "test"}
    return root, scope


def test_client_scope_stays_on_the_project_and_the_playbook_stays_org_wide(tmp_path):
    pb = _playbook(tmp_path)
    root, scope = _two_clients(tmp_path)
    eng = _engine(tmp_path, pb, [], project_root=str(root), lookup_index=False)
    eng._client_scope = lambda sheet=None: scope
    eng._find_queries = lambda text: [text]
    proj = eng._project_snippets("Kafka budget", max_s=2.0)
    assert proj and all("globex" not in s["src"] for s in proj)      # PB-70: the other client's file stays out
    cb = eng._company_block("Kafka migration case")
    assert CASE in cb                                                  # the company's own case study is org-wide
    assert "80k" not in cb and str(root) not in cb                    # never a project passage in the company block


def test_a_playbook_given_as_an_added_folder_is_not_searched_as_a_project_folder(tmp_path):
    pb = _playbook(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    eng = _engine(tmp_path, pb, [], project_root=str(proj), extra_dirs=[str(pb), str(pb / "cases")])
    assert eng._search_roots() == [str(proj)]


def test_cli_list_search(tmp_path, capsys):
    d = _playbook(tmp_path)
    company.main(["list", "--dir", str(d)])
    assert "Rates-aaaaaaaa.md" in json.loads(capsys.readouterr().out)["files"]
    company.main(["search", "--dir", str(d), "--q", "hourly rate"])
    assert RATE in json.loads(capsys.readouterr().out)["passages"][0]["text"]
