"""PB-192 re-homed (parity D3): the cases of the Mac's CoreChecks/PrepFailureChecks.swift, one to one."""
from livetips_m0 import prepfail as F


def test_setup_names_the_missing_piece():
    assert F.setup("api", True, False) is None
    assert F.setup("api", False, True) == "no_key"
    assert F.setup("openai", False, False) == "no_openai_key"
    assert F.setup("gemini", False, False) == "no_gemini_key"
    assert F.setup("codex", False, False) == "no_codex"
    assert F.setup("codex", False, True) is None
    assert F.setup("local", False, False) is None
    assert F.setup("code", True, False) == "no_claude_code"
    assert F.setup("code", False, True, False) == "not_signed_in"
    assert F.setup("code", False, True, None) is None
    assert F.setup("code", False, True, True) is None


def test_runtime_cases_of_the_mac():
    assert F.runtime("api", "HTTP 401 invalid x-api-key") == "bad_key"
    assert F.runtime("api", "Your credit balance is too low") == "quota"
    assert F.runtime("api", "rate limit reached, 429") == "quota"
    assert F.runtime("code", "Claude usage limit reached") == "quota"
    assert F.runtime("code", "The Internet connection appears to be offline") == "network"
    assert F.runtime("api", "request timed out") == "network"
    assert F.runtime("code", "Please run /login") == "not_signed_in"
    assert F.runtime("api", "Please run /login") == "bad_key"
    assert F.runtime("code", "the brief covers the network plan and a quota for the team") == "other"
    assert F.runtime("openai", "insufficient_quota") == "quota"
    assert F.runtime("gemini", "HTTP 403 forbidden") == "bad_key"


def test_every_cause_has_a_line():
    for c in F.CAUSES:
        assert F.key(c).startswith(("prep.err.", "ai.codex."))
    assert F.key(None) == "prep.err.other"
