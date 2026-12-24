"""PB-356 (P-22): before and after numbers for the speech model's thread cap and the recorder's priority on Windows.

Not a pytest test (no test_ prefix): a one-command measurement the gate or a person runs with the line's venv Python,
which has faster-whisper. It plays a WAV (16 kHz mono, any length) in real time: a feeder puts one segment on the queue
every seg_s seconds of wall time, as the call's segmenter does, and the decode loop takes them like the recorder does.

    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --wav <call.wav> --hub <data>/models --threads 0 --priority normal
    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --wav <call.wav> --hub <data>/models --threads cap --priority below
    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --wav <call.wav> --hub <data>/models --threads 2 --priority below

(<data> is the line's folder, for example C:/Users/<you>/AppData/Roaming/LiveTips-dev; --hub is its models folder, as sidecar.rs sets PACENOTE_WHISPER_HUB.) --langs uk,en (the default of a call)
runs the language detector on every segment before the decode, as the recorder does with two languages.
--deadline-s N stops after N seconds of wall time and still prints the numbers (stopped_early, segments_done,
behind_at_end_s), so a run that falls far behind is measured instead of killed by a time limit.

--threads 0 is main's behaviour (the library default, 4 threads in CTranslate2), cap is the call rule of this branch
(physical cores minus 2, at least 2), 2 is what a 4-core PC gets. One JSON line goes to stdout with numbers only, never
text of the call. It starts no audiocap and no window: capture gaps and webview CPU need a live call.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import whisper_fw as FW  # noqa: E402

BELOW_NORMAL = 0x0000_4000
NORMAL = 0x0000_0020


def set_priority(which: str) -> str:
    """The recorder's priority class as call.rs gives it (below) or main's (normal). Windows only."""
    if sys.platform != "win32":
        return "n/a"
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.GetPriorityClass.argtypes = [ctypes.c_void_p]
    h = k32.GetCurrentProcess()
    k32.SetPriorityClass(h, BELOW_NORMAL if which == "below" else NORMAL)
    return hex(k32.GetPriorityClass(h))


def thread_count() -> int:
    """Threads of this process (Toolhelp32 on Windows, /proc elsewhere); -1 when unknown."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class TE32(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
                        ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", wintypes.LONG),
                        ("tpDeltaPri", wintypes.LONG), ("dwFlags", wintypes.DWORD)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k32.Thread32First.argtypes = [ctypes.c_void_p, ctypes.POINTER(TE32)]
        k32.Thread32Next.argtypes = [ctypes.c_void_p, ctypes.POINTER(TE32)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        snap = k32.CreateToolhelp32Snapshot(0x4, 0)   # TH32CS_SNAPTHREAD
        if not snap or snap == ctypes.c_void_p(-1).value:
            return -1
        e = TE32()
        e.dwSize = ctypes.sizeof(TE32)
        pid, n = os.getpid(), 0
        ok = k32.Thread32First(snap, ctypes.byref(e))
        while ok:
            n += 1 if e.th32OwnerProcessID == pid else 0
            ok = k32.Thread32Next(snap, ctypes.byref(e))
        k32.CloseHandle(snap)
        return n
    try:
        return len(os.listdir(f"/proc/{os.getpid()}/task"))
    except OSError:
        return -1


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != FW.SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit("the WAV must be 16 kHz mono 16-bit (ffmpeg -i in -ar 16000 -ac 1 out.wav)")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", required=True)
    ap.add_argument("--threads", default="cap", help="0 (library default, main), cap (this branch) or a number")
    ap.add_argument("--priority", choices=["normal", "below"], default="below")
    ap.add_argument("--repo", default="Systran/faster-whisper-small")
    ap.add_argument("--hub", default="", help="the model cache (default: asr_choice.hub_dir())")
    ap.add_argument("--langs", default="uk,en", help="the call's languages; more than one runs the detector too")
    ap.add_argument("--seg-s", type=float, default=6.0, help="segment length (the segmenter's normal soft cut)")
    ap.add_argument("--max-s", type=float, default=0.0, help="play only this many seconds (0 = the whole file)")
    ap.add_argument("--deadline-s", type=float, default=0.0,
                    help="stop after this many seconds of wall time and report what was done (0 = no limit); a run "
                         "that falls far behind then still gives its numbers instead of being killed")
    a = ap.parse_args(argv)

    prio = set_priority(a.priority)
    threads = FW.call_threads() if a.threads == "cap" else int(a.threads)
    hub = a.hub
    if not hub:
        import asr_choice as ASR
        hub = str(ASR.hub_dir())
    from faster_whisper import WhisperModel  # type: ignore
    model = WhisperModel(a.repo, device="cpu", compute_type="int8", cpu_threads=threads, download_root=hub,
                         local_files_only=True)   # threads passed raw: 0 here is main's behaviour
    shim = FW.Shim(model)
    langs = [x.strip() for x in a.langs.split(",") if x.strip()] or ["en"]
    FW.warm(shim, langs[0])

    audio = read_wav(Path(a.wav))
    if a.max_s > 0:
        audio = audio[: int(a.max_s * FW.SR)]
    step = int(a.seg_s * FW.SR)
    segs = [audio[i:i + step] for i in range(0, len(audio), step)]
    q: "queue.Queue[np.ndarray | None]" = queue.Queue()
    peak = {"n": 0, "s": 0.0}
    decode_s = [0.0]
    threads_seen = [0]
    done = {"n": 0, "audio_s": 0.0}
    stopped = False

    def feeder():
        t0 = time.perf_counter()
        for i, sg in enumerate(segs):
            due = t0 + (i + 1) * a.seg_s           # a segment exists only once its audio has been spoken
            time.sleep(max(0.0, due - time.perf_counter()))
            q.put(sg)
            n = q.qsize()
            if n > peak["n"]:
                peak["n"], peak["s"] = n, n * a.seg_s
        q.put(None)

    cpu0, wall0 = os.times(), time.perf_counter()
    th = threading.Thread(target=feeder, daemon=True)
    th.start()
    last_arrival_wall = wall0 + len(segs) * a.seg_s
    while True:
        sg = q.get()
        if sg is None:
            break
        t = time.perf_counter()
        lang = langs[0]
        if len(langs) > 1:          # the restricted detector: the most likely of the call's languages
            probs = shim.language_probs(sg)
            lang = max(langs, key=lambda x: probs.get(x, 0.0))
        shim.transcribe(sg, language=lang)
        decode_s[0] += time.perf_counter() - t
        threads_seen[0] = max(threads_seen[0], thread_count())
        done["n"] += 1
        done["audio_s"] += len(sg) / FW.SR
        if a.deadline_s > 0 and done["n"] < len(segs) and time.perf_counter() - wall0 >= a.deadline_s:
            stopped = True
            break
    wall1, cpu1 = time.perf_counter(), os.times()
    spoken_s = min(len(audio) / FW.SR, (wall1 - wall0))    # audio that had been spoken by the time the loop stopped
    audio_s = len(audio) / FW.SR
    cpu_s = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
    logical = os.cpu_count() or 1
    print(json.dumps({
        "threads_arg": a.threads, "langs": langs, "cpu_threads": threads, "physical_cores": FW.physical_cores(), "logical": logical,
        "priority": a.priority, "priority_class": prio, "process_threads_peak": threads_seen[0],
        "audio_s": round(audio_s, 1), "wall_s": round(wall1 - wall0, 1),
        "decode_per_audio_s": round(decode_s[0] / max(audio_s, 1e-9), 3),
        "queue_peak_segments": peak["n"], "queue_peak_s": round(peak["s"], 1),
        "lag_after_end_s": round(max(0.0, wall1 - last_arrival_wall), 1),
        "cpu_pct_of_machine": round(100.0 * cpu_s / max(wall1 - wall0, 1e-9) / logical, 1),
        "cpu_pct_of_one_core": round(100.0 * cpu_s / max(wall1 - wall0, 1e-9), 1),
        "fell_behind": peak["n"] > 1 or stopped,
        "stopped_early": stopped, "segments_done": done["n"], "segments_total": len(segs),
        "behind_at_end_s": round(max(0.0, spoken_s - done["audio_s"]), 1),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
