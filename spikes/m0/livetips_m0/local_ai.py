"""W12 (parity B16, F5): what runs locally on this computer, for the Local AI rows of the Windows Settings.

The Mac's Settings > Local AI (`LiveTips/LocalAI.swift`) shows the built-in embedding engine (bge-m3 int8 on ONNX
Runtime, `embed_server.py`) and the person's Ollama. Windows gets the same rows from here, and the backend is picked by
the hardware the way the speech model is (asr_choice): what ONNX Runtime can use on this computer decides it, and the
pick is pure so the tests run anywhere.

    python -m livetips_m0.local_ai status [--root <data>]

prints one JSON object: {"hardware": {...}, "rows": [...]}. Each row: {"id", "state", "backend"?, "detail"...}.
Nothing is installed or started here, and no text leaves the computer: Ollama is asked only for its model list on
127.0.0.1. Local AI never writes live tips (rules/ai.yaml > chain: the model on this computer is last, never for tips).
"""
import argparse
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import List, Optional

EMBED_DIR = Path("models") / "bge-m3-int8"
EMBED_FILES = ("model_quantized.onnx", "tokenizer.json")
OLLAMA_URL = "http://127.0.0.1:11434"
# ONNX Runtime providers in the order they would be worth it for bge-m3, and what the page calls them. Only "cpu"
# runs today: the core's locked onnxruntime (win/component/core.lock) is the CPU build, and the int8 model is a CPU
# model. A GPU provider is named in the row so the person sees what the computer has, not used.
PROVIDERS = (("CUDAExecutionProvider", "cuda"), ("DmlExecutionProvider", "directml"),
             ("OpenVINOExecutionProvider", "openvino"), ("CPUExecutionProvider", "cpu"))
RUNS_TODAY = {"cpu"}


def pick_embed_backend(providers: List[str], platform: str) -> dict:
    """The backend the built-in engine uses here, and the best one the computer has (for the row)."""
    have = [name for prov, name in PROVIDERS if prov in providers]
    if platform == "darwin":
        # the Mac picks CoreML itself (embed_server.pick_backend); this module is for Windows
        return {"backend": "cpu", "best": "coreml", "available": have}
    best = have[0] if have else "cpu"
    use = next((b for b in have if b in RUNS_TODAY), "cpu")
    return {"backend": use, "best": best, "available": have or ["cpu"]}


def embed_threads(cores: int, rule: int = 2) -> int:
    """rules/index.yaml > gentle > embed_server > threads (2), never more than half the cores, at least one."""
    return max(1, min(int(rule or 2), max(1, cores // 2)))


def ram_gb() -> Optional[float]:
    if sys.platform == "win32":
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return round(m.ullTotalPhys / 2 ** 30, 1)
        return None
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30, 1)
    except (ValueError, OSError, AttributeError):
        return None


def ort_providers() -> List[str]:
    try:
        import onnxruntime as ort  # type: ignore
        return list(ort.get_available_providers())
    except Exception:  # noqa: BLE001  no ONNX Runtime: the engine cannot run here
        return []


def ollama_models(url: str = OLLAMA_URL, timeout: float = 1.0) -> Optional[List[str]]:
    """The models of a running Ollama, or None when it does not answer."""
    try:
        with urllib.request.urlopen(url + "/api/tags", timeout=timeout) as r:
            o = json.loads(r.read() or b"{}")
    except (OSError, ValueError):
        return None
    return sorted(m.get("name", "") for m in (o.get("models") or []) if isinstance(m, dict) and m.get("name"))


def ollama_installed() -> bool:
    if shutil.which("ollama"):
        return True
    local = os.environ.get("LOCALAPPDATA")
    return bool(local) and (Path(local) / "Programs" / "Ollama" / "ollama.exe").is_file()


def rows(root: Path, providers: List[str], platform: str, cores: int, models: Optional[List[str]],
         installed: bool) -> List[dict]:
    pick = pick_embed_backend(providers, platform)
    model_dir = root / EMBED_DIR
    have_model = all((model_dir / f).is_file() for f in EMBED_FILES)
    embed = {"id": "embed", "engine": "bge-m3 int8", "backend": pick["backend"], "best": pick["best"],
             "available": pick["available"], "threads": embed_threads(cores),
             "state": "no_runtime" if not providers else "ready" if have_model else "model_missing",
             "model_dir": str(model_dir)}
    if models is not None:
        llm = {"id": "llm", "engine": "ollama", "state": "running", "models": models}
    else:
        llm = {"id": "llm", "engine": "ollama", "state": "installed" if installed else "missing", "models": []}
    # live tips always go to the cloud AI (the chain never ends on this computer for tips)
    tips = {"id": "tips", "state": "cloud_only"}
    return [embed, llm, tips]


def status(root: Path) -> dict:
    cores = os.cpu_count() or 1
    providers = ort_providers()
    return {"hardware": {"cores": cores, "ram_gb": ram_gb(), "providers": providers, "platform": sys.platform},
            "rows": rows(root, providers, sys.platform, cores, ollama_models(), ollama_installed())}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pacenote Local AI rows: what runs on this computer")
    ap.add_argument("cmd", choices=["status"])
    ap.add_argument("--root", default=os.environ.get("LT_SUPPORT_DIR") or ".")
    a = ap.parse_args(argv)
    sys.stdout.write(json.dumps(status(Path(a.root)), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
