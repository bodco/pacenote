"""PB-130 T22 (AC15): a normal call (no resume_file) is unchanged. main() with FakeWhisper and a fixed clock, driven up to
the audio capture (the live loop needs the Mac's audio): the transcript file name, its bytes (the header) and the first
status are byte-identical to the golden recorded on the recorder before PB-130 (commit 284d600). No resume marker, no
`resumed` event, no resume keys in the status."""
import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).absolute().parents[3] / "recorder" / "src" / "transcriber.py"
GOLDEN = Path(__file__).absolute().parent / "golden" / "continue_normal_call_pb130.json"
sys.path.insert(0, str(SRC.parent))
VOLATILE = ("pid", "timezone")          # the process id and the Mac's time zone name differ per run
# Fields added to status.json after the golden was recorded, with the value a normal start must give them. They are
# checked here and left out of the byte comparison, which stays about what PB-130 could have changed.
ADDED_AFTER = {"queue_s": 0.0, "asr_behind": False}   # W4 step 3: the transcript lag for the Windows panel
AT = dt.datetime(2026, 11, 26, 14, 30, 0).timestamp()


def load(src: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, src)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_normal_start(T, tmp_path: Path, monkeypatch, ui_lang: str) -> dict:
    """main() for a normal Start request; the snapshot taken when the capture is about to start."""
    root, proj = tmp_path / "app", tmp_path / "northwind"
    for sub in ("control", "state", "logs"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "config.json").write_text(json.dumps({"speakers_enabled": False, "semantic_enabled": False,
                                                  "index_enabled": False, "translate": False}), encoding="utf-8")
    (root / "control" / "start.json").write_text(json.dumps({
        "project_dir": str(proj), "title": "Weekly sync with Northwind", "slug": "northwind", "stem_suffix": ".app",
        "ui_lang": ui_lang, "prompter": False, "people": ["Emily Carter", "David Miller"]}), encoding="utf-8")
    for k, v in (("ROOT", root), ("CONTROL", root / "control"), ("STATE", root / "state"), ("LOGS", root / "logs")):
        monkeypatch.setattr(T, k, v)
    monkeypatch.setattr(T, "now", lambda: AT)
    if hasattr(T, "ASR") and hasattr(T.ASR, "rules_for"):   # W4: the golden is a Mac start (the Mac's model list)
        monkeypatch.setattr(T.ASR, "rules_for", lambda platform=None: T.ASR.RULES)
    if hasattr(T, "_os_key"):       # PB-292: and the Mac's microphone words in the header (Windows names its own inputs)
        monkeypatch.setattr(T, "_os_key", lambda platform=None: "mac")
    monkeypatch.setattr(sys, "argv", ["transcriber.py", "--from-control", "--fake-whisper"])
    statuses = []
    real = T.write_json_atomic

    def spy(path, data):
        if Path(path).name == "status.json":
            statuses.append(json.loads(json.dumps(data)))
        return real(path, data)
    monkeypatch.setattr(T, "write_json_atomic", spy)

    class Stop(Exception):
        pass

    def no_capture(*a, **k):
        raise Stop()
    monkeypatch.setattr(T, "Capture", no_capture)
    with pytest.raises(Stop):
        T.main()
    out = Path(statuses[0]["file"])
    work = out.parent / ".work"
    statuses[0]["started_at"] = statuses[0]["started_at"][:19]     # the UTC offset is the machine's time zone
    return {"file": out.relative_to(proj).as_posix(), "text": out.read_text(encoding="utf-8"),
            "status": {k: (Path(v).relative_to(proj).as_posix() if k in ("file", "tips_file", "inbox_file") else v)
                       for k, v in statuses[0].items() if k not in VOLATILE},
            "sidecars": sorted(p.name for p in work.iterdir()) if work.is_dir() else []}


@pytest.fixture(scope="module")
def T():
    return load(SRC, "lt_transcriber_pb130_golden")


@pytest.mark.parametrize("ui_lang", ["en", "uk"])
def test_normal_call_byte_identical(T, tmp_path, monkeypatch, ui_lang):
    got = run_normal_start(T, tmp_path, monkeypatch, ui_lang)
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))[ui_lang]
    for k, v in ADDED_AFTER.items():
        assert got["status"].pop(k) == v, k
    assert got == want
    assert "call continued" not in got["text"] and "дзвінок продовжено" not in got["text"]
    assert not {"resumed", "resumed_n", "resumed_at"} & set(got["status"])


def record(old_src: str) -> None:
    """Writes the golden from a transcriber.py of the code before PB-130:
    git show 284d600:recorder/src/transcriber.py > <scratch>/transcriber.py, then from spikes/m0:
    python3 -c "import tests.test_continue_normal_golden_pb130 as t; t.record('<scratch>/transcriber.py')"."""
    import tempfile
    old = load(Path(old_src), "lt_transcriber_before_pb130")
    res = {}
    for lang in ("en", "uk"):
        mp = pytest.MonkeyPatch()
        try:
            res[lang] = run_normal_start(old, Path(tempfile.mkdtemp()), mp, lang)
        finally:
            mp.undo()
    GOLDEN.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
