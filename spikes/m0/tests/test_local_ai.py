"""W12 (parity B16, F5): the Local AI rows of the Windows client (livetips_m0.local_ai)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from livetips_m0 import embed_server
from livetips_m0 import local_ai as L


def test_the_backend_follows_the_hardware_but_only_cpu_runs_today():
    assert L.pick_embed_backend(["CPUExecutionProvider"], "win32") == {"backend": "cpu", "best": "cpu", "available": ["cpu"]}
    p = L.pick_embed_backend(["DmlExecutionProvider", "CPUExecutionProvider"], "win32")
    assert p["backend"] == "cpu" and p["best"] == "directml" and p["available"] == ["directml", "cpu"]
    assert L.pick_embed_backend(["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"], "win32")["best"] == "cuda"
    assert L.pick_embed_backend([], "win32")["backend"] == "cpu"
    # the same answer as the engine itself on Windows
    assert embed_server.pick_backend("auto", ".", platform="win32", machine="AMD64") == "cpu"


def test_threads_follow_the_rule_and_the_cores():
    assert L.embed_threads(16) == 2 and L.embed_threads(2) == 1 and L.embed_threads(1) == 1
    assert L.embed_threads(16, rule=4) == 4


def test_rows_say_what_is_there(tmp_path):
    r = L.rows(tmp_path, ["CPUExecutionProvider"], "win32", 8, None, False)
    assert [x["id"] for x in r] == ["embed", "llm", "tips"]
    assert r[0]["state"] == "model_missing" and r[1]["state"] == "missing" and r[2]["state"] == "cloud_only"
    d = tmp_path / "models" / "bge-m3-int8"
    d.mkdir(parents=True)
    for f in L.EMBED_FILES:
        (d / f).write_bytes(b"x")
    r = L.rows(tmp_path, ["CPUExecutionProvider"], "win32", 8, ["llama3.2:3b"], True)
    assert r[0]["state"] == "ready" and r[1] == {"id": "llm", "engine": "ollama", "state": "running", "models": ["llama3.2:3b"]}
    assert L.rows(tmp_path, [], "win32", 8, None, True)[0]["state"] == "no_runtime"
    assert L.rows(tmp_path, [], "win32", 8, None, True)[1]["state"] == "installed"


def test_ollama_is_asked_for_its_models_on_localhost_only():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            raw = json.dumps({"models": [{"name": "qwen3:8b"}, {"name": "gemma3:4b"}, {}]}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert L.ollama_models("http://127.0.0.1:{}".format(srv.server_address[1])) == ["gemma3:4b", "qwen3:8b"]
    finally:
        srv.shutdown()
    assert L.ollama_models("http://127.0.0.1:9", timeout=0.3) is None


def test_status_prints_one_json(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(L, "ollama_models", lambda *a, **k: None)
    assert L.main(["status", "--root", str(tmp_path)]) == 0
    o = json.loads(capsys.readouterr().out)
    assert o["hardware"]["cores"] >= 1 and [r["id"] for r in o["rows"]] == ["embed", "llm", "tips"]
