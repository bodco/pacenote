"""W13: on Windows the Meeting Sheet's prompt reaches `claude -p` on stdin, never on the command line (32767 chars)."""
import json
import os
import sys
from pathlib import Path

from livetips_m0.sheet import build as B


def _fake_claude(tmp_path: Path) -> str:
    """A stand-in for claude: it records its argv and stdin, then answers like stream-json."""
    script = tmp_path / "fake_claude.py"
    script.write_text(
        "import json, sys\n"
        "data = sys.stdin.read() if '--stdin-ok' not in sys.argv else ''\n"
        f"open(r'{tmp_path / 'seen.json'}', 'w', encoding='utf-8').write(json.dumps({{'argv': sys.argv[1:], 'stdin': data}}))\n"
        "print(json.dumps({'type': 'result', 'num_turns': 1, 'total_cost_usd': 0.0, 'result': 'OK'}))\n",
        encoding="utf-8")
    if os.name == "nt":
        exe = tmp_path / "claude.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        exe = tmp_path / "claude"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    return str(exe)


def test_a_long_prompt_goes_through_stdin_on_windows(tmp_path, monkeypatch):
    claude = _fake_claude(tmp_path)
    monkeypatch.setattr(B, "find_claude", lambda _: claude)
    monkeypatch.setattr(B, "claude_too_old", lambda *a: None)
    monkeypatch.setattr(B, "prompt_via_stdin", lambda: True)
    prompt = "Write the Meeting Sheet for Mike. " * 2000        # about 68 000 characters, over any Windows limit
    text, meta = B.run_claude({"route": "code", "timeout": 60}, prompt, {}, [], lambda **k: None, [])
    seen = json.loads((tmp_path / "seen.json").read_text(encoding="utf-8"))
    assert text == "OK"
    assert prompt not in seen["argv"] and seen["argv"][0] == "-p"
    assert seen["stdin"] == prompt


def test_only_windows_uses_stdin():
    assert B.prompt_via_stdin() is (os.name == "nt")
