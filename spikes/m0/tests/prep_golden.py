"""PB-53 G3 S1 (spec 4.4): the golden prompts of the Meeting Sheet build, captured from main before any G3 change.

Two invented fixture projects (the main one, and one whose folder fills the local pass up to its room, "near"), one
meeting, a fixed `today`, the six routes. Packed routes record every model call (system and user) through the
build's responder; the Claude routes (`code`, `api`) record the agent prompt through a stubbed `run_claude`. Two
switched builds record the packed passes after a `code` build fails over before any pass: `code-to-codex` and
`code-to-local` (and `code-to-local.near`), through a stubbed provider. Paths of the fixture are replaced by <ROOT>.

A golden file is regenerated only by a change that is meant to alter today's prompt, in its own commit that says so:
    python tests/prep_golden.py --write
"""
import json
import os
import sys
import tempfile
import types
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).absolute()
sys.path.insert(0, str(HERE.parents[1]))
GOLD = HERE.parent / "golden" / "prep_prompts"

import livetips_m0.codex_provider as CP             # noqa: E402
from livetips_m0.sheet import build as B             # noqa: E402

ROUTES = ("api", "code", "codex", "openai", "gemini", "local")
SWITCHES = (("codex", False), ("local", False), ("local", True))
EMPTY = json.dumps({"goal": "", "blocks": {}})
TODAY = "2026-11-16"
START = "2026-11-17T10:00:00Z"
T_OLD = 1761955200.0          # 2025-11-01, outside every window
T_NOW = 1763200800.0          # 2025-11-15 10:00 UTC; files are dated by their name or this mtime


def _day_ts(day: str) -> float:
    import datetime as dt
    return dt.datetime.fromisoformat(day + "T09:00:00+00:00").timestamp()


def put(root: Path, rel: str, text: str, day: str = "") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    t = _day_ts(day) if day else T_OLD
    os.utime(p, (t, t))
    return p


def call(root: Path, day: str, hhmm: str, slug: str, lines: list, notes: str = "") -> None:
    stem = "live/{d}-{s}/{d}-{h}-{s}".format(d=day, s=slug, h=hhmm)
    body = "# Live transcript\n\n- Start: {} {}:{}:00\n\n".format(day, hhmm[:2], hhmm[2:]) + "\n".join(
        "[{}:{}:{:02d}] {}".format(hhmm[:2], hhmm[2:], 10 + i, ln) for i, ln in enumerate(lines)) + "\n"
    put(root, stem + ".md", body, day)
    if notes:
        put(root, stem + ".notes.md", notes, day)


def make_project(root: Path, near: bool = False) -> Path:
    """Invented data only: Acme and Globex are clients of Northpoint; US names."""
    root.mkdir(parents=True, exist_ok=True)
    put(root, "docs/acme/plan.md", "# Acme rollout plan\n\nThe Acme pilot starts with the reporting team.\n"
        "Emily owns the rollout checklist.\n", "2026-11-14")
    put(root, "docs/acme/contract-terms.md", "# Acme contract terms\n\nPayment terms are net 45.\n")
    put(root, "docs/globex/plan.md", "# Globex plan\n\nGlobex wants the invoice export by Friday.\n", "2026-11-13")
    call(root, "2026-10-20", "1000", "acme-weekly-status", ["Mike (en): The change freeze starts on December 15."],
         "# Notes\n\n- Change freeze from December 15.\n")
    call(root, "2026-10-27", "1000", "acme-weekly-status", ["Mike (en): Item 12 is done."],
         "# Notes\n\n- Item 12 is done.\n")
    call(root, "2026-11-03", "1000", "acme-weekly-status", ["Emily (en): Acme needs SSO first."],
         "# Notes\n\n- Acme needs SSO first.\n- Item 13: SSO user mapping, open on Mike.\n")
    call(root, "2026-11-10", "1000", "acme-weekly-status", ["Emily (en): The rollout checklist is ready."],
         "# Notes\n\n- Rollout checklist ready.\n")
    call(root, "2026-11-12", "1400", "acme-technical-sync", ["David (en): Item 13 is blocking the SSO integration."],
         "# Notes\n\n- Item 13 blocks the SSO integration.\n- Waiting for client confirmation on the IdP.\n")
    call(root, "2026-11-04", "1100", "globex-weekly", ["Sarah (en): Globex budget is 120 hours."])
    ev = [{"op": "add", "id": "c-acme-13", "text": "SSO user mapping", "owner": "Mike", "project": "Northpoint",
           "series": "acme-weekly-status", "call": "2026-11-03-1000-acme-weekly-status", "created": "2026-11-03",
           "due": "2026-11-20", "by": "me"},
          {"op": "add", "id": "c-acme-14", "text": "Send the rollout checklist", "owner": "me", "project": "Northpoint",
           "series": "acme-weekly-status", "call": "2026-11-10-1000-acme-weekly-status", "created": "2026-11-10",
           "due": "", "by": "me"},
          {"op": "add", "id": "c-globex-3", "text": "Invoice export", "owner": "Sarah", "project": "Northpoint",
           "series": "globex-weekly", "call": "2026-11-04-1100-globex-weekly", "created": "2026-11-04",
           "due": "", "by": "me"}]
    put(root, "live/commitments.jsonl", "".join(json.dumps(e) + "\n" for e in ev), "2026-11-10")
    put(root, "pacenote/decisions.md", "# Decisions\n\n- d-1: Acme goes live on December 1.\n", "2026-11-12")
    if near:
        # recent files enough to fill the local pass's folder room (about 35,000 tokens), not the cloud cap
        para = ("Acme reporting workstream status line {n}: the weekly export is checked by Emily and the numbers "
                "are copied into the shared tracker before the review.\n")
        for i in range(56):
            put(root, "docs/acme/log-{:02d}.md".format(i), "# Log {}\n\n".format(i)
                + "".join(para.format(n=k) for k in range(22)), "2026-11-15")
    return root


def request(root: Path, route: str, **kw) -> dict:
    r = {"preset": "blank", "route": route, "language": "en", "today": TODAY,
         "blocks": ["header", "overview", "agenda", "questions", "standup_waiting", "gaps"],
         "meeting": {"title": "Acme weekly status", "start": START},
         "participants": {"ours": [{"name": "Mike Carter"}], "theirs": [{"name": "Emily Parker", "company": "Acme"}]},
         "project": {"slug": "northpoint", "root": str(root)},
         "sources": [{"id": "s1", "type": "folder", "path": str(root / "docs" / "acme"), "title": "acme"}]}
    r.update(kw)
    return r


class _Prov:
    def __init__(self, log):
        self.log = log

    def complete(self, model, system, user, max_tokens, cache_ttl=None):
        self.log.append(("SYSTEM", "".join(s.get("text", "") for s in system)))
        self.log.append(("USER", user))
        return types.SimpleNamespace(text=EMPTY, input_tokens=0, output_tokens=0, cache_read=0, cache_write_5m=0,
                                     cache_write_1h=0, model="stub", error=None, account_usage=None)


def norm(text: str, root: Path) -> str:
    real = os.path.realpath(str(root))
    for p in sorted({str(root), real, Path(root).as_posix(), Path(real).as_posix()}, key=len, reverse=True):
        text = text.replace(p, "<ROOT>")
    return text


def _render(log) -> str:
    return "".join("##### {} {}\n{}\n".format(k, i + 1, v) for i, (k, v) in enumerate(log))


def capture(root: Path, route: str, switch_to: str = "", req_extra=None, emit=None) -> dict:
    """One build; returns {"prompt": normalised text of every model call, "res": the build's result}."""
    log = []
    req = request(root, route, **(req_extra or {}))
    with ExitStack() as es:
        for k in ("LT_EVIDENCE", "LT_AI_STATE"):
            es.enter_context(patch.dict(os.environ, {}, clear=False))
            os.environ.pop(k, None)
        if not os.environ.get("LT_SUPPORT_DIR", "").startswith(tempfile.gettempdir()) and \
                not os.environ.get("LT_SUPPORT_DIR", "").startswith(os.path.realpath(tempfile.gettempdir())):
            es.enter_context(patch.dict(os.environ, {"LT_SUPPORT_DIR": str(root.parent / "support")}))
        responder = None
        if route in ("code", "api"):
            es.enter_context(patch.object(B, "find_claude", lambda *a, **k: "/stub/claude"))

            def fake_claude(req_, prompt, files, hosts, emit_, usable):
                if switch_to:
                    raise RuntimeError("Your credit balance is too low to access the Claude API")
                log.append(("AGENT", prompt))
                return EMPTY, {"read": list(files.values()), "model": "stub"}
            es.enter_context(patch.object(B, "run_claude", fake_claude))
            if switch_to:
                req["chain"] = [route, switch_to]
                es.enter_context(patch.object(CP, "find_codex_cli", lambda *a, **k: "/stub/codex"))
                es.enter_context(patch.object(B.Asker, "_provider", lambda self: _Prov(log)))
        else:
            def responder(system, user):
                log.append(("SYSTEM", system))
                log.append(("USER", user))
                return EMPTY
        res = B.build(req, emit=emit or (lambda **k: None), responder=responder)
    return {"prompt": norm(_render(log), root), "res": res}


def name_of(route: str, near: bool, switch_to: str = "") -> str:
    return ("code-to-" + switch_to if switch_to else route) + (".near" if near else "") + ".txt"


def all_captures(base: Path) -> dict:
    out = {}
    for near in (False, True):
        for route in ROUTES:
            root = make_project(base / ("near-" if near else "main-") / route / "Northpoint", near)
            out[name_of(route, near)] = capture(root, route)["prompt"]
    for to, near in SWITCHES:
        root = make_project(base / ("sw-near-" if near else "sw-") / to / "Northpoint", near)
        out[name_of("code", near, to)] = capture(root, "code", switch_to=to)["prompt"]
    return out


if __name__ == "__main__":
    if "--write" in sys.argv:
        with tempfile.TemporaryDirectory() as d:
            got = all_captures(Path(d))
        GOLD.mkdir(parents=True, exist_ok=True)
        for k, v in got.items():
            (GOLD / k).write_text(v, encoding="utf-8")
        print("wrote", len(got), "golden prompts to", GOLD)
