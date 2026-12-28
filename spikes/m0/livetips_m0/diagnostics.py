"""System check, Copy diagnostics and the support bundle for the Windows client (W15; parity F10, H11).

The Mac does the same in Swift (SystemCheck.swift, Diagnostics.swift, LogFile.redact); the rules are the same here:
every text that leaves goes through `redact` (the home folder as "~", anything that looks like a key cut after its
first characters), nothing is sent anywhere: the text goes to the clipboard, the bundle to a folder the person sees.

  python -m livetips_m0.diagnostics check  --root <data>            (stdin: facts from the shell)
  python -m livetips_m0.diagnostics text   --root <data>
  python -m livetips_m0.diagnostics bundle --root <data> --out <dir>
Facts: {"app_version", "key": bool, "claude_code": bool, "core_root", "line", "webview2"}.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

KEY_RE = re.compile(r"(sk-ant-[A-Za-z0-9_-]{8})[A-Za-z0-9_-]+|(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]{14,}|"
                    r"(ntn_[A-Za-z0-9]{4})[A-Za-z0-9]{16,}|(secret_[A-Za-z0-9]{4})[A-Za-z0-9]{16,}|"
                    r"(AIza[0-9A-Za-z_-]{4})[0-9A-Za-z_-]{26,}")
# Windows: a session or a bearer token in a log line is cut too (the Mac logs never carry one).
TOKEN_RE = re.compile(r"(?i)(bearer\s+|\"(?:access|refresh)_token\"\s*:\s*\")([A-Za-z0-9._-]{6})[A-Za-z0-9._-]+")
TEXT_EXT = {".log", ".json", ".jsonl", ".txt", ".md", ".yaml", ".yml", ".csv"}
MIN_FREE_GB = 2.0
MIN_BUILD = 19041  # Windows 10 2004: capture exclusion of the tips window (WDA_EXCLUDEFROMCAPTURE)


def redact(s: str, home: str | None = None) -> str:
    home = home if home is not None else str(Path.home())
    t = s
    if len(home) > 1:
        for h in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
            t = t.replace(h, "~")
    t = KEY_RE.sub(lambda m: next(g for g in m.groups() if g) + "…", t)
    return TOKEN_RE.sub(lambda m: m.group(1) + m.group(2) + "…", t)


def tail(path: Path, n: int = 20) -> list:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


def windows_build() -> int:
    m = re.search(r"\.(\d{5})", platform.version() or "")
    return int(m.group(1)) if m else 0


def mic_privacy() -> str:
    """Windows privacy: may desktop apps use the microphone? allowed, denied or unknown (not Windows, no value)."""
    if os.name != "nt":
        return "unknown"
    try:
        import winreg  # noqa: PLC0415 (Windows only)
        base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as k:
            v, _ = winreg.QueryValueEx(k, "Value")
        if str(v).lower() == "deny":
            return "denied"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + r"\NonPackaged") as k:
                v2, _ = winreg.QueryValueEx(k, "Value")
            if str(v2).lower() == "deny":
                return "denied"
        except OSError:
            pass
        return "allowed"
    except OSError:
        return "unknown"


def helper_probe(root: Path, timeout: float = 6.0) -> dict:
    """The audio helper: missing, failed (with its exit code and stderr tail), hung (PB-216: a helper that hangs at
    start counts as failed, not working) or ok."""
    exe = root / "bin" / ("audiocap.exe" if os.name == "nt" else "audiocap")
    if not exe.exists():
        return {"state": "missing", "detail": str(exe)}
    try:
        p = subprocess.run([str(exe), "--output-running"], capture_output=True, text=True, timeout=timeout,
                           creationflags=0x08000000 if os.name == "nt" else 0)
    except subprocess.TimeoutExpired:
        return {"state": "hung", "detail": f"no answer in {timeout:.0f} s"}
    except OSError as e:
        return {"state": "failed", "detail": str(e)}
    if p.returncode != 0:
        return {"state": "failed", "detail": f"exit {p.returncode}: {(p.stderr or '').strip()[-300:]}"}
    return {"state": "ok", "detail": (p.stdout or "").strip()[:20]}


def free_gb(path: Path) -> float:
    try:
        return shutil.disk_usage(path).free / 1e9
    except OSError:
        return -1.0


def check(root: Path, facts: dict | None = None) -> list:
    """Rows {id, state: ok|warn|fail, detail, fix?}. A fix names what the shell can open (privacy, settings)."""
    facts = facts or {}
    root = Path(root)
    rows = []

    def row(i, state, detail="", fix=None):
        r = {"id": i, "state": state, "detail": redact(str(detail))}
        if fix:
            r["fix"] = fix
        rows.append(r)

    b = windows_build()
    if os.name == "nt":
        row("windows", "ok" if b >= MIN_BUILD else "warn", f"build {b}" if b else platform.version())
    row("python", "ok" if sys.version_info >= (3, 11) else "warn", platform.python_version())
    core = Path(facts.get("core_root") or root)
    have = (root / "src" / "transcriber.py").exists() or (core / "recorder" / "src" / "transcriber.py").exists()
    row("recorder", "ok" if have else "fail", "transcriber.py" if have else "the recorder is not in the data folder yet")
    models = root / "models"
    has_model = models.exists() and any(models.iterdir())
    row("speech_model", "ok" if has_model else "warn", "models" if has_model else "no speech model yet (first call downloads it)")
    h = helper_probe(root)
    row("audio_helper", {"ok": "ok", "missing": "fail", "hung": "fail", "failed": "fail"}[h["state"]], h["state"] + (": " + h["detail"] if h["detail"] else ""))
    mic = mic_privacy()
    row("microphone", "ok" if mic == "allowed" else "fail" if mic == "denied" else "warn", mic, "privacy" if mic == "denied" else None)
    ai = "key" if facts.get("key") else "claude_code" if facts.get("claude_code") else "none"
    row("ai", "ok" if ai != "none" else "warn", ai, "settings" if ai == "none" else None)
    gb = free_gb(root if root.exists() else Path.home())
    row("disk", "ok" if gb >= MIN_FREE_GB else "warn", f"{gb:.1f} GB free")
    if facts.get("webview2"):
        row("webview2", "ok", facts["webview2"])
    return rows


def header(facts: dict) -> str:
    now = _dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    osname = f"Windows {platform.release()} ({platform.version()})" if os.name == "nt" else platform.platform()
    parts = ["=== diagnostics", now, f"Pacenote {facts.get('app_version', '?')}", osname]
    if facts.get("line"):
        parts.append(f"line={facts['line']}")
    return " | ".join(parts)


def text(root: Path, facts: dict | None = None) -> str:
    """One short text for the clipboard: the header, the check rows, the last call's state and the log tails."""
    facts = facts or {}
    root = Path(root)
    lines = [header(facts), "check:"]
    for r in check(root, facts):
        lines.append(f"  {r['id']}: {r['state']} {r['detail']}".rstrip())
    try:
        st = json.loads((root / "state" / "status.json").read_text(encoding="utf-8"))
        echo = st.get("echo_dropped") if isinstance(st.get("echo_dropped"), dict) else {}
        lines.append(f"last call: state={st.get('state')} lines={st.get('lines')} errors={st.get('errors')}"
                     + (" echo_dropped=" + ",".join(f"{k}:{v}" for k, v in sorted(echo.items())) if echo else ""))
    except (OSError, ValueError):
        lines.append("last call: none")
    for name in ("recorder.log", "tips-engine.log", "window.log", "notes.log"):
        t = tail(root / "logs" / name, 15)
        if t:
            lines.append(f"--- logs/{name}")
            lines += t
    return "\n".join(redact(l) for l in lines) + "\n"


def bundle(root: Path, out_dir: Path, facts: dict | None = None) -> Path:
    """Pacenote-diagnostics-<date>.zip in out_dir: versions.txt and every text file of logs/ and state/, redacted.
    Calls, transcripts and keys are never in it (they live in Documents and Credential Manager, not here)."""
    root, out_dir = Path(root), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = "Pacenote-diagnostics-" + _dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    z = out_dir / (name + ".zip")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp) / name
        t.mkdir()
        (t / "versions.txt").write_text(text(root, facts), encoding="utf-8")
        for sub in ("logs", "state"):
            src = root / sub
            if not src.exists():
                continue
            for f in src.rglob("*"):
                if not f.is_file():
                    continue
                textual = f.suffix.lower() in TEXT_EXT or re.search(r"\.(log|jsonl)\.\d+$", f.name)
                if not textual or f.stat().st_size > 20_000_000:
                    continue
                dst = t / sub / f.relative_to(src)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(redact(f.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(t.rglob("*")):
                if f.is_file():
                    zf.write(f, f.relative_to(Path(tmp)))
    return z


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["check", "text", "bundle", "mic"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        facts = json.loads(raw) if raw.strip() else {}
        if a.op == "mic":  # H6 (PB-207): the onboarding's live microphone state, read again every few seconds
            out = {"ok": True, "mic": mic_privacy()}
        elif a.op == "check":
            out = {"ok": True, "rows": check(Path(a.root), facts)}
        elif a.op == "text":
            out = {"ok": True, "text": text(Path(a.root), facts)}
        else:
            if not a.out:
                raise ValueError("--out is needed")
            out = {"ok": True, "path": str(bundle(Path(a.root), Path(a.out), facts))}
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({"ok": False, "error": redact(str(e))}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
