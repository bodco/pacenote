"""PB-263 (rules/asr.yaml): which speech model a call uses, measured on this Mac, and the engine's answer to a backlog.

The state lives in <app folder>/asr_model.json, written by the first-run benchmark (`asr_choice.py bench`, run by
setup.sh install:whisper), by every call (its measured speed) and by Settings > Components (the person's choice):
  {"choice": "auto" | <repo>, "measured": {<repo>: {"power": x, "battery": x, "at": iso, "how": "bench"|"call"}}}
The pick and the resolve are pure, so the tests run without MLX; `bench` imports MLX only when it runs.
Never logs or stores transcript text: the benchmark speaks fixed sentences, a call stores only seconds."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# Mirror of rules/asr.yaml (a test keeps the two in step).
RULES: dict = {
    "models": [
        {"repo": "mlx-community/whisper-large-v3-turbo", "label": "Large v3 Turbo", "size_bytes": 1620000000},
        {"repo": "mlx-community/whisper-small-mlx", "label": "Small", "size_bytes": 490000000},
    ],
    "first_run": {"mode": "pick", "clip_s": 6, "runs": 3, "min_speed_x": 2.0, "battery_min_speed_x": 2.5,
                  "call_min_audio_s": 60},
    "backlog": {"degrade_at": 2, "recover_at": 0, "recover_after": 5, "merge_max_s": 24.0, "merge_gap_s": 1.5, "max_segment": 20.0,
                "soft_segment": 14.0, "warn_at": 5},
}

STATE_NAME = "asr_model.json"


def repos(rules: dict | None = None) -> list[str]:
    return [m["repo"] for m in (rules or RULES)["models"]]


def default_repo(rules: dict | None = None) -> str:
    return repos(rules)[0]


def label_of(repo: str, rules: dict | None = None) -> str:
    return next((m["label"] for m in (rules or RULES)["models"] if m["repo"] == repo), repo)


# ---------------------------------------------------------------- this Mac

def hub_dir(env=None) -> Path:
    """The Hugging Face cache setup.sh downloads into (same order of variables as setup.sh HUB)."""
    e = os.environ if env is None else env
    for k in ("PACENOTE_WHISPER_HUB", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        if e.get(k):
            return Path(e[k])
    if e.get("HF_HOME"):
        return Path(e["HF_HOME"]) / "hub"
    base = Path(e["XDG_CACHE_HOME"]) if e.get("XDG_CACHE_HOME") else Path.home() / ".cache"
    return base / "huggingface" / "hub"


def installed(repo: str, hub: Path | None = None) -> bool:
    """A snapshot with weights (PB-190: a folder of a download that stopped is not a model)."""
    snaps = Path(hub or hub_dir()) / ("models--" + repo.replace("/", "--")) / "snapshots"
    try:
        return any(f.suffix in (".safetensors", ".npz") for s in snaps.iterdir() if s.is_dir() for f in s.iterdir())
    except OSError:
        return False


def parse_pmset(text: str) -> bool | None:
    """`pmset -g batt`: True on battery, False on power, None when it says neither."""
    if "'Battery Power'" in text:
        return True
    if "'AC Power'" in text or "'UPS Power'" in text:
        return False
    return None


def on_battery() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(parse_pmset(out))


# ---------------------------------------------------------------- state

def load_state(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: Path, data: dict) -> None:
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


def call_measured(state: dict, repo: str, on_battery: bool) -> bool:
    """A call measured this model in this power state: the benchmark's clips never replace it (a clean three-clip
    decode can look faster than a live call with two channels and a language check)."""
    m = ((state or {}).get("measured") or {}).get(repo) or {}
    key = "battery" if on_battery else "power"
    return m.get("how_" + key) == "call" and isinstance(m.get(key), (int, float))


def record_measure(state: dict, repo: str, speed_x: float, on_battery: bool, how: str) -> dict:
    st = dict(state)
    measured = dict(st.get("measured") or {})
    m = dict(measured.get(repo) or {})
    m["battery" if on_battery else "power"] = round(float(speed_x), 2)
    m["at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    m["how"] = how
    m["how_" + ("battery" if on_battery else "power")] = how     # which measure each power state holds
    measured[repo] = m
    st["measured"] = measured
    # what Settings > Components shows (the app never repeats the pick): the model for each power state
    st["pick"] = {"power": pick(measured, False), "battery": pick(measured, True)}
    return st


# ---------------------------------------------------------------- the pick

def _speed(measured: dict, repo: str, on_batt: bool) -> float | None:
    m = measured.get(repo) or {}
    # the measure of this power state, else the other one (the battery bar is higher, so a power-only measure
    # still never picks a heavier model on battery)
    for v in (m.get("battery" if on_batt else "power"), m.get("power" if on_batt else "battery")):
        if isinstance(v, (int, float)):
            return float(v)
    return None


def pick(measured: dict, on_battery: bool, rules: dict | None = None) -> str:
    """The heaviest model whose measured speed has the headroom of rules first_run; a model not measured yet is taken
    only after a heavier one failed (lighter is faster). Nothing measured: the default."""
    r = rules or RULES
    order = repos(r)
    if on_battery:
        # AC 4: never heavier than on power, also when the battery was measured faster than power (two calls)
        return order[max(order.index(_pick(measured, True, r)), order.index(_pick(measured, False, r)))]
    return _pick(measured, False, r)


def _pick(measured: dict, on_battery: bool, r: dict) -> str:
    need = float(r["first_run"]["battery_min_speed_x" if on_battery else "min_speed_x"])
    order = repos(r)
    failed = False
    for repo in order:
        s = _speed(measured or {}, repo, on_battery)
        if s is None:
            if failed:
                return repo
            if repo == order[0]:
                return repo               # the default not measured yet
            continue
        if s >= need:
            return repo
        failed = True
    return order[-1]


def resolve(pinned: str | None, state: dict, on_battery: bool, is_installed=None, rules: dict | None = None) -> dict:
    """-> {"model", "source", "wanted"}. source: pinned (a start request or a config.json model other than the
    default), person (Settings > Components), measured (the pick), default. `wanted` is the model that would be used
    but is not on this Mac (or only recommended): the call never downloads it."""
    r = rules or RULES
    have = is_installed or installed
    dflt = default_repo(r)
    if pinned and pinned != dflt:
        return {"model": pinned, "source": "pinned", "wanted": None}
    choice = (state or {}).get("choice")
    if choice and choice != "auto":
        if choice in repos(r) and have(choice):
            return {"model": choice, "source": "person", "wanted": None}
        return {"model": dflt, "source": "default", "wanted": choice}
    p = pick((state or {}).get("measured") or {}, on_battery, r)
    if p == dflt:
        return {"model": dflt, "source": "measured" if (state or {}).get("measured") else "default", "wanted": None}
    if r["first_run"].get("mode") != "pick" or not have(p):
        return {"model": dflt, "source": "default", "wanted": p}
    return {"model": p, "source": "measured", "wanted": None}


def resolve_file(pinned: str | None, state: dict, is_installed=None, rules: dict | None = None) -> dict:
    """A recording transcribed from a file has no real time to keep up with, so it never takes the measured pick
    (owner rule W3: quality wins): a pinned model, else the person's choice in Settings > Components (on this Mac),
    else the default. -> {"model", "source", "wanted"} like resolve()."""
    r = rules or RULES
    have = is_installed or installed
    dflt = default_repo(r)
    if pinned and pinned != dflt:
        return {"model": pinned, "source": "pinned", "wanted": None}
    choice = (state or {}).get("choice")
    if choice and choice != "auto" and choice in repos(r) and have(choice):
        return {"model": choice, "source": "person", "wanted": None}
    return {"model": dflt, "source": "default", "wanted": None}


# setup.sh check:whisper appends this to its OK line when bench_due() says why; the app's refresh after an update
# (ComponentRefresh.action, SpeechModel.measureMark) then runs install:whisper once, which measures and downloads.
MEASURE_MARK = "(speed to measure)"


def bench_due(state: dict, is_installed=None, rules: dict | None = None) -> str | None:
    """Why the benchmark should run on a Mac that already has the default model (an update from a version without
    PB-263, or a call measured it slower since): the model this Mac may want is not here, or the speed was never
    measured nor tried. None when nothing is due."""
    r = rules or RULES
    have = is_installed or installed
    st = state or {}
    t = target(st, r)
    if not have(t):
        return f"the {label_of(t, r)} speech model for this Mac is not downloaded"
    if not st.get("bench") and not ((st.get("measured") or {}).get(default_repo(r))):
        return "the speech model speed was never measured"
    return None


def target(state: dict, rules: dict | None = None) -> str:
    """The model setup.sh downloads besides the default: the person's choice, else the pick on battery (the lightest
    a call of this Mac may want). The default when nothing else is wanted."""
    r = rules or RULES
    choice = (state or {}).get("choice")
    if choice and choice != "auto" and choice in repos(r):
        return choice
    if r["first_run"].get("mode") != "pick":
        return default_repo(r)
    return pick((state or {}).get("measured") or {}, True, r)


# ---------------------------------------------------------------- the backlog

class Backlog:
    """Longer chunks while segments wait (rules backlog): on at degrade_at, off at recover_at (hysteresis). The
    segmenter reads cfg on every frame, so its longer cuts apply at once; the worker merges the waiting run."""

    KEYS = ("max_segment", "soft_segment")

    def __init__(self, cfg: dict, rules: dict | None = None):
        self.cfg = cfg
        self.r = (rules or RULES)["backlog"]
        self.on = False
        self.saved: dict = {}
        self.times = 0
        self.calm = 0
        # what was decoded lately (channel, t_start, t_end): the other side's speech is not a pause of this side
        self.heard: list = []
        # where each side's last merged run ended: the other side's run stops there, so an echo of the call on the mic
        # is merged over the same span and the transcript's echo check still finds it
        self.run_end: dict = {}

    def note(self, channel: str, t_start: float, t_end: float, merged: bool) -> None:
        self.heard.append((channel, t_start, t_end))
        self.heard = [h for h in self.heard if t_end - h[2] <= 120]
        if merged:
            self.run_end[channel] = t_end

    def observe(self, waiting: int) -> str | None:
        if not self.on and waiting >= int(self.r["degrade_at"]):
            self.on = True
            self.times += 1
            self.calm = 0
            self.saved = {k: self.cfg.get(k) for k in self.KEYS}
            for k in self.KEYS:
                self.cfg[k] = max(float(self.cfg.get(k) or 0), float(self.r[k]))
            return "on"
        if self.on:
            self.calm = self.calm + 1 if waiting <= int(self.r["recover_at"]) else 0
        if self.on and self.calm >= int(self.r.get("recover_after", 1)):
            self.on = False
            for k, v in self.saved.items():
                self.cfg[k] = v
            return "off"
        return None


# ---------------------------------------------------------------- the benchmark (on the Mac only)

BENCH_TEXT = [
    "Good morning everyone, let's start with a quick status of the sprint and the release.",
    "The payment module release moves to next Tuesday because the tests have not passed yet.",
    "How many hours do we need to fix the dashboard bug before the client demo on Friday?",
]


def _say_clip(text: str, path: Path) -> "object | None":
    import numpy as np
    import wave
    try:
        subprocess.run(["say", "-o", str(path), "--file-format=WAVE", "--data-format=LEI16@16000", text],
                       check=True, capture_output=True, timeout=60)
        with wave.open(str(path), "rb") as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        return a
    except (OSError, subprocess.SubprocessError, wave.Error, EOFError):
        return None


def measure(transcribe, clips: list, runs: int) -> float | None:
    """speed_x of `transcribe(audio)` over the clips: a warm-up decode, then the median of `runs` timed passes."""
    import statistics
    if not clips:
        return None
    transcribe(clips[0])
    total_audio = sum(len(c) for c in clips) / 16000
    times = []
    for _ in range(max(1, runs)):
        t0 = time.perf_counter()
        for c in clips:
            transcribe(c)
        times.append(time.perf_counter() - t0)
    return total_audio / max(statistics.median(times), 1e-6)


def mark_bench(state: dict, result: str) -> dict:
    """The benchmark ran on this Mac (bench_due() stops asking for it); no text, a time and a word."""
    st = dict(state or {})
    st["bench"] = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "result": result}
    return st


def bench(root: Path, hub: Path, rules: dict | None = None, out=print) -> int:
    """Measure the default model on this Mac; when it lacks the headroom and mode is pick, download the next lighter
    one and measure it too. Never fails the install: a Mac without `say` keeps the default unmeasured."""
    import tempfile
    r = rules or RULES
    batt = on_battery()
    path = Path(root) / STATE_NAME
    state = load_state(path)
    with tempfile.TemporaryDirectory() as td:
        clips = [c for c in (_say_clip(t, Path(td) / f"c{i}.wav") for i, t in enumerate(BENCH_TEXT)) if c is not None]
    if not clips:
        out("Speech model speed: not measured (no speech synthesis on this Mac)")
        save_state(path, mark_bench(load_state(path), "no speech synthesis"))   # tried: not again at every update
        return 0
    import mlx_whisper  # type: ignore
    need = float(r["first_run"]["battery_min_speed_x" if batt else "min_speed_x"])
    for m in r["models"]:
        repo = m["repo"]
        if not installed(repo, hub):
            if r["first_run"].get("mode") != "pick":
                break
            out(f"Downloading the {m['label']} speech model (about {m['size_bytes'] // 1_000_000} MB)...")
            from huggingface_hub import snapshot_download  # type: ignore
            snapshot_download(repo, cache_dir=str(hub))

        def tr(a, repo=repo):
            mlx_whisper.transcribe(a, path_or_hf_repo=repo, language="en", condition_on_previous_text=False,
                                   temperature=(0.0, 0.2, 0.4), verbose=None)
        s = measure(tr, clips, int(r["first_run"]["runs"]))
        if s is None:
            break
        out(f"Speech model {m['label']}: {s:.1f}x real time ({'battery' if batt else 'power'})")
        state = load_state(path)          # the person may have chosen a model in Settings meanwhile
        if not call_measured(state, repo, batt):
            state = record_measure(state, repo, s, batt, "bench")
            save_state(path, state)
        else:
            s = _speed(state.get("measured") or {}, repo, batt) or s   # a real call's measure wins over three clips
        if s >= need:
            break
    state = load_state(path)
    t = target(state, r)              # the person's choice or the battery pick: on this Mac before a call wants it
    if not installed(t, hub):
        out(f"Downloading the {label_of(t, r)} speech model...")
        from huggingface_hub import snapshot_download  # type: ignore
        snapshot_download(t, cache_dir=str(hub))
    state = mark_bench(load_state(path), "measured")
    save_state(path, state)
    p = resolve(None, state, batt, lambda x: installed(x, hub), r)
    out(f"Speech model for calls: {p['model']} ({p['source']})")
    return 0


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="PB-263: speech model benchmark and choice")
    ap.add_argument("cmd", choices=["bench", "target", "show", "check"])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--hub", default=None)
    a = ap.parse_args(argv)
    hub = Path(a.hub) if a.hub else hub_dir()
    state = load_state(Path(a.root) / STATE_NAME)
    if a.cmd == "target":
        print(target(state))
        return 0
    if a.cmd == "check":                  # setup.sh check:whisper: prints why the benchmark is due, nothing when not
        why = bench_due(state, lambda x: installed(x, hub))
        if why:
            print(why)
        return 0
    if a.cmd == "show":
        print(json.dumps(resolve(None, state, on_battery(), lambda x: installed(x, hub))))
        return 0
    return bench(Path(a.root), hub)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
