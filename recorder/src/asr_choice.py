"""PB-263 (rules/asr.yaml): which speech model a call uses, measured on this Mac, and the engine's answer to a backlog.

The state lives in <app folder>/asr_model.json, written by the first-run benchmark (`asr_choice.py bench`, run by
setup.sh install:whisper), by every call (its measured speed) and by Settings > Components (the person's choice):
  {"choice": "auto" | <repo>, "measured": {<repo>: {"power": x, "battery": x, "at": iso, "how": "bench"|"call"}}}
The pick and the resolve are pure, so the tests run without MLX; `bench` imports MLX only when it runs.
Never logs or stores transcript text: the benchmark speaks fixed sentences, a call stores only seconds.
PB-271: the bars are real-time factors (RTF = seconds of decoding per second of speech; speed_x = 1 / RTF), a lighter
model is picked only when its WER on our reference calls passed (rules offer), and `Behind` is the flag that pauses
secondary work while the queue is long."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

# Mirror of rules/asr.yaml (a test keeps the two in step). PB-342: the WER of each model as measured on a Mac
# (tools/asr_model_wer.py, 24.12); q8 does not exist on Hugging Face, so it is not listed.
RULES: dict = {
    "models": [
        {"repo": "mlx-community/whisper-large-v3-turbo", "label": "Large v3 Turbo", "size_bytes": 1620000000,
         "family": "large-v3-turbo", "verified": True, "wer": {"uk": 12.0, "en": 4.1, "mixed": 0.6}},
        {"repo": "mlx-community/whisper-large-v3-turbo-q4", "label": "Large v3 Turbo q4", "size_bytes": 470000000,
         "family": "large-v3-turbo", "verified": True, "wer": {"uk": 12.0, "en": 4.1, "mixed": 0.0}},
        {"repo": "mlx-community/whisper-small-mlx", "label": "Small", "size_bytes": 490000000,
         "family": "small", "verified": True, "wer": {"uk": 20.9, "en": 5.2, "mixed": 3.9}},
    ],
    "first_run": {"mode": "pick", "clip_s": 6, "runs": 3, "bench_audio_s": 30, "max_rtf": 0.6, "battery_max_rtf": 0.4,
                  "call_min_audio_s": 60},
    "offer": {"max_wer_loss": 1.0, "langs": ["uk", "en", "mixed"], "slower_than_speech_rtf": 1.0},
    "backlog": {"degrade_at": 2, "recover_at": 0, "recover_after": 5, "merge_max_s": 24.0, "merge_gap_s": 1.5, "max_segment": 20.0,
                "soft_segment": 14.0, "warn_at": 5, "pause_secondary_over": 20, "resume_secondary_at": 2},
}

# Mirror of rules/asr.yaml > windows (W3). first_run and backlog are the same objects as on the Mac: one set of
# thresholds for both platforms (a test checks the identity, so a PB-271 change moves both).
RULES_WIN: dict = {
    "backend": "faster-whisper",
    "compute": "int8",
    "models": [
        {"repo": "Systran/faster-whisper-small", "label": "Small", "size_bytes": 484000000,
         "ref_wer": {"en": 0.7, "uk": 5.7}},
    ],
    "file_model": {"repo": "Systran/faster-whisper-medium", "label": "Medium", "size_bytes": 1530000000,
                   "ref_wer": {"en": 0.9, "uk": 0.9}},
    "max_wer": {"en": 3.0, "uk": 8.0},
    "first_run": RULES["first_run"],
    "backlog": RULES["backlog"],
    "offer": RULES["offer"],
}

STATE_NAME = "asr_model.json"


def rules_for(platform: str | None = None) -> dict:
    """The model list of this platform: MLX on the Mac, faster-whisper on Windows. The pick, resolve and backlog
    functions take it as `rules`, so the decision logic is one."""
    return RULES_WIN if (platform or sys.platform) == "win32" else RULES


def keeps_up(measured: dict, repo: str, on_battery: bool, rules: dict | None = None) -> bool | None:
    """Has `repo` the headroom of first_run on this computer? None when it was never measured. False on the picked
    model means the transcript will lag (owner rule 05.12): the client says so instead of a lighter model."""
    s = _speed(measured or {}, repo, on_battery)
    if s is None:
        return None
    return s >= need_speed(on_battery, rules or RULES) - 1e-9


def repos(rules: dict | None = None) -> list[str]:
    return [m["repo"] for m in (rules or RULES)["models"]]


def default_repo(rules: dict | None = None) -> str:
    return repos(rules)[0]


def label_of(repo: str, rules: dict | None = None) -> str:
    return next((m["label"] for m in (rules or RULES)["models"] if m["repo"] == repo), repo)


def _model(repo: str, rules: dict | None = None) -> dict:
    return next((m for m in (rules or RULES)["models"] if m["repo"] == repo), {})


def need_speed(on_battery: bool, rules: dict | None = None) -> float:
    """PB-271: the speed_x a model needs, from the RTF bar of this power state (rules first_run max_rtf)."""
    fr = (rules or RULES)["first_run"]
    return 1.0 / float(fr["battery_max_rtf" if on_battery else "max_rtf"])


def offerable(repo: str, rules: dict | None = None) -> bool:
    """PB-271 (AC 3): the default always; a lighter model only once a Mac downloaded it (verified) and measured its WER
    on every reference set (rules offer langs) no more than max_wer_loss points worse than the default's. A model
    without numbers is never picked by itself; a person can still choose it in Settings > Components (owner W3)."""
    r = rules or RULES
    if repo == default_repo(r):
        return True
    m = _model(repo, r)
    if not m.get("verified"):
        return False
    base, own = _model(default_repo(r), r).get("wer") or {}, m.get("wer") or {}
    loss = float(r["offer"]["max_wer_loss"])
    for lang in r["offer"]["langs"]:
        b, w = base.get(lang), own.get(lang)
        if not isinstance(b, (int, float)) or not isinstance(w, (int, float)) or w - b > loss + 1e-9:
            return False
    return True


def bench_models(rules: dict | None = None) -> list[str]:
    """What the benchmark measures (and may download): the models a call may pick by itself."""
    r = rules or RULES
    return [x for x in repos(r) if offerable(x, r)]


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
        # .safetensors/.npz: MLX; model.bin: CTranslate2 (faster-whisper on Windows)
        return any(f.suffix in (".safetensors", ".npz") or f.name == "model.bin"
                   for s in snaps.iterdir() if s.is_dir() for f in s.iterdir())
    except OSError:
        return False


def parse_pmset(text: str) -> bool | None:
    """`pmset -g batt`: True on battery, False on power, None when it says neither."""
    if "'Battery Power'" in text:
        return True
    if "'AC Power'" in text or "'UPS Power'" in text:
        return False
    return None


def parse_power_status(ac_line_status: int) -> bool | None:
    """Windows GetSystemPowerStatus ACLineStatus: 0 battery, 1 power, 255 (or anything else) unknown."""
    return {0: True, 1: False}.get(int(ac_line_status))


def _win_on_battery() -> bool:
    import ctypes

    class _PowerStatus(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    st = _PowerStatus()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return False
    except (OSError, AttributeError):
        return False
    return bool(parse_power_status(st.ACLineStatus))


def on_battery() -> bool:
    if sys.platform == "win32":
        return _win_on_battery()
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


def record_measure(state: dict, repo: str, speed_x: float, on_battery: bool, how: str,
                   rules: dict | None = None) -> dict:
    st = dict(state)
    measured = dict(st.get("measured") or {})
    m = dict(measured.get(repo) or {})
    m["battery" if on_battery else "power"] = round(float(speed_x), 2)
    m["at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    m["how"] = how
    m["how_" + ("battery" if on_battery else "power")] = how     # which measure each power state holds
    m["rtf_" + ("battery" if on_battery else "power")] = round(1.0 / max(float(speed_x), 1e-6), 3)   # PB-271
    measured[repo] = m
    st["measured"] = measured
    # what Settings > Components shows (the app never repeats the pick): the model for each power state, and why
    st["pick"] = {"power": pick(measured, False, rules), "battery": pick(measured, True, rules)}
    st["why"] = {"power": why(measured, False, rules), "battery": why(measured, True, rules)}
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
    only after a heavier one failed, so the benchmark (or the call) measures it next (a smaller model is not assumed to
    be faster: PB-342, q4 measured no faster than the default on a Mac). Nothing measured: the default."""
    r = rules or RULES
    order = repos(r)
    if on_battery:
        # AC 4: never heavier than on power, also when the battery was measured faster than power (two calls)
        return order[max(order.index(_pick(measured, True, r)), order.index(_pick(measured, False, r)))]
    return _pick(measured, False, r)


def _pick(measured: dict, on_battery: bool, r: dict) -> str:
    return _too_slow(measured or {}, on_battery, r, _pick_offered(measured, on_battery, r))


def _pick_offered(measured: dict, on_battery: bool, r: dict) -> str:
    """The pick among the models that passed the accuracy check (PB-271)."""
    need = need_speed(on_battery, r)
    order = bench_models(r)           # PB-271: only models that passed the accuracy check
    failed = False
    best, best_s = order[0], -1.0     # PB-342: the fastest measured one, the more accurate on a tie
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
        if s > best_s + 1e-9:
            best, best_s = repo, s
    # PB-342: nothing has the headroom: a lighter model only when it was measured faster here, never by its place in
    # the list (q4 measured no faster than the default on a Mac; it would cost accuracy for nothing)
    return best


def slower_than_speech(measured: dict, on_battery: bool, rules: dict | None = None, repo: str | None = None) -> bool:
    """PB-342 (owner decision 1): `repo` (the default when None) was measured slower than speech (RTF over offer
    slower_than_speech_rtf): a transcript that falls minutes behind is worse than a slightly less accurate one."""
    r = rules or RULES
    bar = r["offer"].get("slower_than_speech_rtf")
    s = _speed(measured or {}, repo or default_repo(r), on_battery)
    return bar is not None and s is not None and 1.0 / max(s, 1e-6) > float(bar) + 1e-9


def _too_slow(measured: dict, on_battery: bool, r: dict, p: str) -> str:
    """PB-342 (owner decision 1): `p`, the pick among the models that passed the accuracy check, is slower than speech
    (nothing within the bar): the fastest verified model is taken. Measured ones by their speed; a lighter verified
    model not measured yet (the benchmark measures it next) is taken when nothing measured is faster than `p`."""
    d = default_repo(r)
    verified = [m["repo"] for m in r["models"] if m.get("verified") and m["repo"] != d]
    if p != d and _speed(measured, p, on_battery) is None:
        # `p` (q4) is not measured yet, the benchmark measures it next. Until then a default slower than speech is
        # never what a call falls back to: a verified model this Mac measured faster than the default is used
        # (PB-342 review: Turbo 1.23 and Small measured, q4 not downloaded, sent calls back to Turbo)
        if not slower_than_speech(measured, on_battery, r, d):
            return p
        sd = _speed(measured, d, on_battery) or 0.0
        fast = [(x, s) for x in verified if x != p and (s := _speed(measured, x, on_battery)) is not None and s > sd]
        return max(fast, key=lambda xs: xs[1])[0] if fast else p
    if not slower_than_speech(measured, on_battery, r, p):
        return p
    if not verified:
        return p                                   # Windows: one live model, it stays (owner rule 05.12)
    speeds = {x: _speed(measured, x, on_battery) for x in verified + [p]}
    best = max((x for x in speeds if speeds[x] is not None), key=lambda x: speeds[x], default=p)
    if best != p and speeds[best] > (speeds[p] or 0.0):
        return best
    fresh = [m["repo"] for m in r["models"] if m["repo"] in verified and speeds[m["repo"]] is None]
    if fresh:
        return fresh[-1]      # the list is most accurate first, lightest last; size_bytes of q4 is an estimate
    return p


def why(measured: dict, on_battery: bool, rules: dict | None = None) -> dict:
    """PB-271 (AC 2): what Settings > Components says about this power state. reason: not_measured, keeps_up (the
    default is within max_rtf), faster (a lighter model passed the accuracy check and is the pick), no_offer (the
    default is over the bar and nothing lighter passed: it stays, the transcript may lag, owner W3), too_slow (PB-342:
    the default is slower than speech and nothing that passed keeps up: the fastest verified model, which may be less
    accurate)."""
    r = rules or RULES
    d = default_repo(r)
    s = _speed(measured or {}, d, on_battery)
    mx = float(r["first_run"]["battery_max_rtf" if on_battery else "max_rtf"])
    p = pick(measured or {}, on_battery, r)
    rtf = round(1.0 / s, 2) if s else None
    if p != d:
        reason = "faster" if offerable(p, r) else "too_slow"
    elif rtf is None:
        reason = "not_measured"
    elif s >= need_speed(on_battery, r):
        reason = "keeps_up"
    else:
        reason = "no_offer"
    return {"reason": reason, "rtf": rtf, "max_rtf": mx, "model": p}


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
    fm = (r.get("file_model") or {}).get("repo")           # W3: Windows transcribes files with a heavier model
    if fm and have(fm):
        return {"model": fm, "source": "default", "wanted": None}
    return {"model": dflt, "source": "default", "wanted": fm}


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
    b = st.get("bench")
    if isinstance(b, dict) and b.get("models") != bench_models(r):
        # PB-271: an update changed which models may be picked (new ones, new WER numbers): measure them once
        return "the speech models changed since the last measure"
    if fallback_unmeasured(st, r) and not (isinstance(b, dict) and b.get("result") == "no speech synthesis"):
        # PB-342: a slow Mac that already has the fallback model still measures it once, and setup.log says why
        return f"the speed of the {label_of(t, r)} speech model for this slow Mac was never measured"
    o = offer_unmeasured(st, r)
    if o and o != t and not (isinstance(b, dict) and b.get("result") == "no speech synthesis"):
        # PB-342 review: the battery pick fell back to a measured Small while the as accurate q4 was never measured
        # here (a benchmark on power, a battery call): q4 is measured once, the pick may then move to it
        return f"the speed of the {label_of(o, r)} speech model was never measured"
    if untold(st, have, r):
        # PB-342 (AC 3): a call (or an update) moved this Mac to or from the slow-Mac fallback since setup.log last
        # named the model: the benchmark runs once more and writes the line, so the switch is never silent
        return "the speech model for this slow Mac changed since setup.log named it"
    return None


def _calls_use(state: dict, on_battery: bool, have, r: dict) -> dict:
    return resolve(None, state, on_battery, have, r)


def told_now(state: dict, is_installed=None, rules: dict | None = None) -> dict:
    """PB-342: the model Automatic gives a call of each power state, as setup.log names it after the benchmark
    (bench["told"]). None for a person's or pinned model: setup.log gave no reason for it, so a later switch back to
    Automatic still asks for the line."""
    r = rules or RULES
    have = is_installed or installed
    out = {}
    for k in ("power", "battery"):
        use = _calls_use(state or {}, k == "battery", have, r)
        out[k] = use["model"] if use["source"] in ("measured", "default") and not use.get("wanted") else None
    return out


def untold(state: dict, is_installed=None, rules: dict | None = None) -> bool:
    """PB-342 (AC 3): setup.log has not named the model a call uses now, and that model, or the one setup.log named,
    is the slow-Mac fallback (Automatic took it without the accuracy check). Other picks never ask again, so a Mac that
    keeps up and an older asr_model.json without `told` are not measured again."""
    r = rules or RULES
    have = is_installed or installed
    st = state or {}
    if st.get("choice") not in (None, "auto") or r["first_run"].get("mode") != "pick":
        return False                                   # the person's model: Automatic switches nothing
    b = st.get("bench")
    told = (b.get("told") if isinstance(b, dict) else None) or {}
    for k in ("power", "battery"):
        use = _calls_use(st, k == "battery", have, r)
        now = use["model"] if use["source"] == "measured" else None
        was = told.get(k)
        fallback = (now is not None and not offerable(now, r)) or (was is not None and not offerable(was, r))
        if fallback and was != use["model"]:
            return True
    return False


def fallback_unmeasured(state: dict, rules: dict | None = None) -> bool:
    """PB-342: Automatic would take a model that never passed the accuracy check (the slower-than-speech fallback) and
    this Mac never measured its speed."""
    r = rules or RULES
    st = state or {}
    if st.get("choice") not in (None, "auto") or r["first_run"].get("mode") != "pick":
        return False
    t = pick(st.get("measured") or {}, True, r)
    return not offerable(t, r) and _speed(st.get("measured") or {}, t, True) is None


def offer_unmeasured(state: dict, rules: dict | None = None) -> str | None:
    """PB-342: the lighter model that passed the accuracy check and that Automatic would try on battery (the default
    lacks the headroom) but this Mac never measured; None when there is none."""
    r = rules or RULES
    st = state or {}
    if st.get("choice") not in (None, "auto") or r["first_run"].get("mode") != "pick":
        return None
    measured = st.get("measured") or {}
    o = _pick_offered(measured, True, r)
    if o == default_repo(r) or not offerable(o, r) or _speed(measured, o, True) is not None:
        return None
    return o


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


def light_missing(state: dict, is_installed=None, rules: dict | None = None) -> str | None:
    """PB-354: the lightest verified model, when Light is chosen by hand, no model is and no lighter one is here (a fast
    Mac has only the default): Settings > Components > Load mode offers it and install:whisper downloads it."""
    r = rules or RULES
    st = state or {}
    if st.get("load_mode") != "light" or (st.get("choice") or "auto") != "auto":
        return None
    have = is_installed or installed
    light = [m["repo"] for m in r["models"] if m.get("verified", True) and m["repo"] != default_repo(r)]
    return light[-1] if light and not any(have(x) for x in light) else None


def fetch_light(state: dict, hub: Path, r: dict, out=print) -> None:
    repo = light_missing(state, lambda x: installed(x, hub), r)
    if repo:
        out(f"Downloading the {label_of(repo, r)} speech model for Light...")
        from huggingface_hub import snapshot_download  # type: ignore
        snapshot_download(repo, cache_dir=str(hub))


# ---------------------------------------------------------------- behind: secondary work waits (PB-271)

# Set while transcription is far behind (rules backlog pause_secondary_over): secondary work (live translation, the
# line embedding of PB-272) reads it and waits until the queue is back at resume_secondary_at. One recorder per call.
BEHIND = threading.Event()


class Behind:
    """The worker calls observe(waiting) before each decode; the caller logs on and off. peak is the call's longest
    queue (telemetry queue_peak)."""

    def __init__(self, rules: dict | None = None, flag: "threading.Event | None" = None):
        r = (rules or RULES)["backlog"]
        self.over, self.until = int(r["pause_secondary_over"]), int(r["resume_secondary_at"])
        self.flag = BEHIND if flag is None else flag
        self.flag.clear()
        self.peak = 0
        self.times = 0

    def observe(self, waiting: int) -> str | None:
        self.peak = max(self.peak, int(waiting))
        if not self.flag.is_set() and waiting > self.over:
            self.flag.set()
            self.times += 1
            return "on"
        if self.flag.is_set() and waiting <= self.until:
            self.flag.clear()
            return "off"
        return None


def call_numbers(meter: dict, behind: Behind) -> dict:
    """status.json fields for the app (call_ended asr_rtf, queue_peak): numbers only, never text."""
    audio, dec = float(meter.get("audio_s") or 0), float(meter.get("decode_s") or 0)
    return {"asr_rtf": round(dec / audio, 2) if audio > 0 else None, "queue_peak": behind.peak,
            "asr_behind": behind.flag.is_set()}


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


def fill_clips(clips: list, seconds: float) -> list:
    """PB-271 (AC 1): the clips repeated until they hold `seconds` of speech (the benchmark times about 30 s)."""
    if not clips:
        return []
    out, total, i = [], 0.0, 0
    while total < seconds:
        c = clips[i % len(clips)]
        out.append(c)
        total += len(c) / 16000
        i += 1
    return out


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


def mark_bench(state: dict, result: str, rules: dict | None = None, told: dict | None = None) -> dict:
    """The benchmark ran on this Mac (bench_due() stops asking for it); no text, a time and a word. `told`: the model
    of each power state that setup.log named (PB-342, told_now())."""
    st = dict(state or {})
    st["bench"] = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "result": result,
                   "models": bench_models(rules)}      # PB-271: bench_due() asks again when this list changes
    if told:
        st["bench"]["told"] = dict(told)
    # PB-271: the pick and its reason follow these rules also when no measure was written now (a call's measure won,
    # or a file from PB-263 still says Small), so Settings and the logs show what a call will use
    measured = st.get("measured") or {}
    st["pick"] = {"power": pick(measured, False, rules), "battery": pick(measured, True, rules)}
    st["why"] = {"power": why(measured, False, rules), "battery": why(measured, True, rules)}
    return st


def bench(root: Path, hub: Path, rules: dict | None = None, out=print) -> int:
    """Measure the default model on this Mac; when it lacks the headroom and mode is pick, download the next lighter
    one and measure it too. Never fails the install: a Mac without `say` keeps the default unmeasured."""
    import tempfile
    r = rules or RULES
    batt = on_battery()
    path = Path(root) / STATE_NAME
    state = load_state(path)
    fetch_light(state, hub, r, out)
    with tempfile.TemporaryDirectory() as td:
        clips = [c for c in (_say_clip(t, Path(td) / f"c{i}.wav") for i, t in enumerate(BENCH_TEXT)) if c is not None]
    if not clips:
        out("Speech model speed: not measured (no speech synthesis on this Mac)")
        state = mark_bench(load_state(path), "no speech synthesis", r)   # tried: not again at every update
        # PB-342: a call's measure may still have moved this Mac to the fallback: setup.log names it all the same
        save_state(path, mark_bench(state, "no speech synthesis", r, announce(state, batt, hub, r, out)))
        return 0
    clips = fill_clips(clips, float(r["first_run"]["bench_audio_s"]))   # PB-271: about 30 s of speech per pass
    import mlx_whisper  # type: ignore
    need = need_speed(batt, r)

    def one(m) -> "float | None":
        """Download (mode pick) and measure one model; its speed (a call's measure wins), None when not measured."""
        repo = m["repo"]
        if not installed(repo, hub):
            if r["first_run"].get("mode") != "pick":
                return None
            out(f"Downloading the {m['label']} speech model (about {m['size_bytes'] // 1_000_000} MB)...")
            from huggingface_hub import snapshot_download  # type: ignore
            snapshot_download(repo, cache_dir=str(hub))

        def tr(a, repo=repo):
            mlx_whisper.transcribe(a, path_or_hf_repo=repo, language="en", condition_on_previous_text=False,
                                   temperature=(0.0, 0.2, 0.4), verbose=None)
        s = measure(tr, clips, int(r["first_run"]["runs"]))
        if s is None:
            return None
        out(f"Speech model {m['label']}: real-time factor {1 / s:.2f} ({'battery' if batt else 'power'})")
        state = load_state(path)          # the person may have chosen a model in Settings meanwhile
        if not call_measured(state, repo, batt):
            save_state(path, record_measure(state, repo, s, batt, "bench", r))
            return s
        return _speed(state.get("measured") or {}, repo, batt) or s   # a real call's measure wins over three clips

    for m in r["models"]:
        if not offerable(m["repo"], r):   # PB-271: a model that never passed the accuracy check is not measured here
            continue
        s = one(m)
        if s is None or s >= need:
            break
    # PB-342 (owner decision 1): slower than speech and nothing that passed keeps up: measure the verified lighter
    # models too, so the pick takes the fastest of them (and the person is told below)
    st = load_state(path)
    measured = st.get("measured") or {}
    if r["first_run"].get("mode") == "pick" and (slower_than_speech(measured, batt, r, _pick_offered(measured, batt, r))
                                                  or fallback_unmeasured(st, r)):
        for m in r["models"]:
            if m.get("verified") and not offerable(m["repo"], r):
                if one(m) is None:
                    break
    state = load_state(path)
    t = target(state, r)              # the person's choice or the battery pick: on this Mac before a call wants it
    o = offer_unmeasured(state, r)    # the battery pick, or the q4 it waits for while a measured Small stands in
    if o is not None and _speed(state.get("measured") or {}, o, batt) is None:
        # PB-342: a lighter model is never used before this Mac measured it faster (the battery pick of a benchmark
        # on power: q4 measured no faster than the default on a Mac), so it is measured here and the pick follows
        one(_model(o, r))
        state = load_state(path)
        t = target(state, r)
    if not installed(t, hub):
        out(f"Downloading the {label_of(t, r)} speech model...")
        from huggingface_hub import snapshot_download  # type: ignore
        snapshot_download(t, cache_dir=str(hub))
    state = mark_bench(load_state(path), "measured", r)
    save_state(path, mark_bench(state, "measured", r, announce(state, batt, hub, r, out)))
    return 0


def announce(state: dict, batt: bool, hub: Path, r: dict, out=print) -> dict:
    """setup.log's "Speech model for calls" line (and the other power state's when it differs); -> told_now(), what
    mark_bench keeps so bench_due() asks again only when a call later uses a fallback setup.log never named."""
    have = lambda x: installed(x, hub)  # noqa: E731
    p = resolve(None, state, batt, have, r)
    auto = p["source"] in ("measured", "default") and not p.get("wanted")
    # PB-342: the other power state picks another model (a call measured this Mac on battery, the benchmark ran on
    # power): setup.log names it too, before the main line, so a slow battery's Small is never a silent switch
    o = resolve(None, state, not batt, have, r)
    if auto and o["model"] != p["model"] and o["source"] in ("measured", "default") and not o.get("wanted"):
        out(f"Speech model on {'power' if batt else 'battery'}: {o['model']} ({o['source']})"
            + why_line(state, not batt, r))
    out(f"Speech model for calls: {p['model']} ({p['source']})" + (why_line(state, batt, r) if auto else ""))
    return told_now(state, have, r)


def why_line(state: dict, on_battery: bool, rules: dict | None = None) -> str:
    """PB-342 (AC 3): the tail of setup.log's "Speech model for calls" line: why this model, in numbers and words, from
    asr_model.json's why of this power state. Empty when nothing was measured. Never text of speech."""
    r = rules or RULES
    w = ((state or {}).get("why") or {}).get("battery" if on_battery else "power") or {}
    if not w.get("rtf"):
        return ""
    d, name = label_of(default_repo(r), r), label_of(w.get("model") or default_repo(r), r)
    at = f"real-time factor {w['rtf']:.2f}, the limit is {float(w['max_rtf']):.1f} on {'battery' if on_battery else 'power'}"
    reason = w.get("reason")
    if reason == "faster":
        return f": {d} is too slow here ({at}), {name} is as accurate on our test calls (within 1 point)"
    if reason == "no_offer":
        return f": {d} is slow here ({at}) and no faster model is as accurate yet, so it stays and the transcript may lag"
    if reason == "too_slow":
        return (f": {d} is slower than speech here ({at}) and no faster model passed the accuracy check, so the fastest"
                f" verified one, {name}, is used; it may be less accurate (Settings > Components can choose another)")
    return f": {d} keeps up here ({at})"


# The same fixed sentences on Windows, spoken by the built-in speech synthesis (System.Speech, offline, as `say` on
# the Mac). The text goes in through a file and both paths through the environment, never through the command line.
_SAPI_PS = (
    "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
    "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
    "$s.SetOutputToWaveFile($env:PN_SAPI_OUT, $f); $s.Speak([IO.File]::ReadAllText($env:PN_SAPI_IN)); $s.Dispose()"
)


def _sapi_clip(text: str, path: Path) -> "object | None":
    import numpy as np
    import wave
    src = path.with_suffix(".txt")
    try:
        src.write_text(text, encoding="utf-8")
        env = dict(os.environ, PN_SAPI_IN=str(src), PN_SAPI_OUT=str(path))
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SAPI_PS],
                       check=True, capture_output=True, timeout=60, env=env)
        with wave.open(str(path), "rb") as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        return a if len(a) else None
    except (OSError, subprocess.SubprocessError, wave.Error, EOFError):
        return None


def bench_win(root: Path, hub: Path, rules: dict | None = None, out=print) -> int:
    """W3: the first-run benchmark on Windows, the same rules as bench() on the Mac. Measures the live model(s) of
    rules windows; the result is stored like on the Mac. A default without headroom is kept and the transcript lags
    (owner rule 05.12), it is never swapped for a lighter model by itself."""
    import tempfile
    r = rules or RULES_WIN
    batt = on_battery()
    path = Path(root) / STATE_NAME
    with tempfile.TemporaryDirectory() as td:
        clips = [c for c in (_sapi_clip(t, Path(td) / f"c{i}.wav") for i, t in enumerate(BENCH_TEXT)) if c is not None]
    if not clips:
        out("Speech model speed: not measured (no speech synthesis on this computer)")
        save_state(path, mark_bench(load_state(path), "no speech synthesis"))
        return 0
    clips = fill_clips(clips, float(r["first_run"]["bench_audio_s"]))   # PB-271: about 30 s of speech per pass
    from faster_whisper import WhisperModel  # type: ignore
    need = need_speed(batt, r)
    for m in r["models"]:
        repo = m["repo"]
        if not offerable(repo, r):    # PB-271: as on the Mac, only a model that passed the accuracy check
            continue
        if not installed(repo, hub):
            if r["first_run"].get("mode") != "pick":
                break
            out(f"Downloading the {m['label']} speech model (about {m['size_bytes'] // 1_000_000} MB)...")
        model = WhisperModel(repo, device="cpu", compute_type=r.get("compute", "int8"), download_root=str(hub))

        def tr(a, model=model):
            segs, _ = model.transcribe(a, language="en", condition_on_previous_text=False, beam_size=1,
                                       temperature=[0.0, 0.2, 0.4], vad_filter=False, without_timestamps=True)
            list(segs)                    # the generator decodes here
        s = measure(tr, clips, int(r["first_run"]["runs"]))
        if s is None:
            break
        out(f"Speech model {m['label']}: real-time factor {1 / s:.2f} ({'battery' if batt else 'power'})")
        state = load_state(path)
        if not call_measured(state, repo, batt):
            save_state(path, record_measure(state, repo, s, batt, "bench", r))
        else:
            s = _speed(state.get("measured") or {}, repo, batt) or s
        if s >= need:
            break
    state = mark_bench(load_state(path), "measured", r)
    save_state(path, state)
    p = resolve(None, state, batt, lambda x: installed(x, hub), r)
    lag = keeps_up(state.get("measured") or {}, p["model"], batt, r) is False
    out(f"Speech model for calls: {p['model']} ({p['source']})" + (", the transcript will lag behind" if lag else ""))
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
    r = rules_for()                       # W3: Windows has its own model list, the same thresholds
    if a.cmd == "target":
        print(target(state, r))
        return 0
    if a.cmd == "check":                  # setup.sh check:whisper: prints why the benchmark is due, nothing when not
        why = bench_due(state, lambda x: installed(x, hub), r)
        if why:
            print(why)
        return 0
    if a.cmd == "show":
        print(json.dumps(resolve(None, state, on_battery(), lambda x: installed(x, hub), r)))
        return 0
    if sys.platform == "win32":
        return bench_win(Path(a.root), hub, r)
    return bench(Path(a.root), hub)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
