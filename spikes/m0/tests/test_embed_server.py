"""The built-in embedding server's HTTP side with a fake engine (no model files needed)."""
import json
import threading
import urllib.error
import urllib.request

import pytest

np = pytest.importorskip("numpy")
from livetips_m0 import embed_server as E  # noqa: E402


class FakeEngine:
    def __init__(self):
        self.seen = []

    def embed(self, texts):
        self.seen.append(texts)
        return np.array([[float(len(t)), 1.0] for t in texts], dtype=np.float32)


@pytest.fixture
def server():
    eng = FakeEngine()
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(eng))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]

    def call(path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    yield call, eng
    srv.shutdown()


def test_get_routes(server):
    call, _ = server
    code, v = call("/api/version")
    assert code == 200 and v["version"] == E.VERSION and v["pid"] > 0 and v["idle_exit_s"] == 0
    assert call("/api/tags")[1]["models"][0]["name"] == "bge-m3:latest"
    code, ps = call("/api/ps")
    assert code == 200 and ps["models"][0]["size"] > 0
    assert call("/nope")[0] == 404


def test_post_routes(server):
    call, eng = server
    code, r = call("/api/embed", {"model": "bge-m3:latest", "input": ["ab", "c"]})
    assert code == 200 and r["embeddings"] == [[2.0, 1.0], [1.0, 1.0]] and r["model"] == "bge-m3"
    assert call("/api/embed", {"input": "abc"})[1]["embeddings"] == [[3.0, 1.0]]
    assert call("/api/embed", {"input": None})[1]["embeddings"] == []
    assert call("/api/embeddings", {"prompt": "abcd"}) == (200, {"embedding": [4.0, 1.0]})
    assert call("/api/embeddings", {}) == (200, {"embedding": [0.0, 1.0]})
    assert call("/api/embed", {"model": "other", "input": "x"})[0] == 404
    assert call("/api/other", {"input": "x"})[0] == 404
    assert call("/api/embed", raw=b"{bad")[0] == 400


def test_embed_orders_short_texts_first_in_batches():
    eng = E.Engine.__new__(E.Engine)
    eng.lock = threading.Lock()
    batches = []

    def run(texts):
        batches.append(texts)
        return np.array([[float(len(t))] for t in texts], dtype=np.float32)
    eng._run = run
    texts = ["x" * n for n in range(20, 0, -1)] + [""]
    out = E.Engine.embed(eng, texts)
    assert [b[0] for b in batches] == [" ", "x" * 16] and len(batches[0]) == E.BATCH
    assert out[:, 0].tolist() == [float(n) for n in range(20, 0, -1)] + [1.0]
    assert E.Engine.embed(eng, []).shape == (0, 1024)


def test_engine_with_fake_runtime(tmp_path, monkeypatch):
    import sys
    import types
    calls = {}

    class Sess:
        def __init__(self, path, so, providers):
            calls["init"] = (path, so.intra_op_num_threads, providers)

        def get_inputs(self):
            return [types.SimpleNamespace(name=n) for n in ("input_ids", "attention_mask", "token_type_ids")]

        def run(self, _, feed):
            calls["feed"] = sorted(feed)
            n = feed["input_ids"].shape[0]
            return [np.ones((n, 3, 4), dtype=np.float32) * 2]

    class Tok:
        @staticmethod
        def from_file(p):
            calls["tok"] = p
            return Tok()

        def enable_truncation(self, max_length):
            pass

        def enable_padding(self):
            pass

        def encode_batch(self, texts):
            return [types.SimpleNamespace(ids=[1, 2], attention_mask=[1, 1]) for _ in texts]
    class SO:                       # PB-166: inter-op threads and the spinning switch
        def __init__(self):
            self.intra_op_num_threads, self.inter_op_num_threads, self.graph_optimization_level = 0, 0, None
            calls["entries"] = {}
            calls["so"] = self

        def add_session_config_entry(self, k, v):
            calls["entries"][k] = v
    ort = types.SimpleNamespace(SessionOptions=SO,
                                GraphOptimizationLevel=types.SimpleNamespace(ORT_ENABLE_ALL=99), InferenceSession=Sess)
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "tokenizers", types.SimpleNamespace(Tokenizer=Tok))
    with pytest.raises(SystemExit):
        E.Engine(tmp_path)
    (tmp_path / "model_quantized.onnx").write_text("", encoding="utf-8")
    eng = E.Engine(tmp_path, threads=2)
    assert calls["init"][1] == 2 and calls["init"][2] == ["CPUExecutionProvider"]
    assert calls["so"].inter_op_num_threads == 1                      # PB-166: idle threads sleep, one inter-op thread
    assert calls["entries"] == {"session.intra_op.allow_spinning": "0", "session.inter_op.allow_spinning": "0"}
    v = eng.embed(["a", "bb"])
    assert calls["feed"] == ["attention_mask", "input_ids", "token_type_ids"]
    assert v.shape == (2, 4) and abs(float(np.linalg.norm(v[0])) - 1.0) < 1e-6


# -- 0.26.3: idle exit ---------------------------------------------------------------------------------------------

def _serve(activity):
    import os  # noqa: F401
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(FakeEngine(), activity))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]

    def get(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    return srv, get


def test_activity_expires_only_with_a_limit():
    a = E.Activity(0)
    a.last -= 10_000
    assert not a.expired()                      # 0 = never
    b = E.Activity(60)
    assert not b.expired()
    b.last -= 61
    assert b.expired() and b.idle_for() >= 61
    b.touch()
    assert not b.expired()


def test_use_resets_idle_but_status_calls_do_not():
    act = E.Activity(600)
    srv, get = _serve(act)
    try:
        act.last -= 500
        get("/api/version"); get("/api/tags"); get("/api/ps")
        assert act.idle_for() >= 500            # status calls (the app's ping, health probes) keep nothing alive
        get("/api/keepalive")
        assert act.idle_for() < 5
        act.last -= 500
        get("/api/embed", {"input": ["x"]})
        assert act.idle_for() < 5
        v = get("/api/version")
        assert v["idle_exit_s"] == 600
    finally:
        srv.shutdown()


def test_watch_idle_stops_the_server():
    act = E.Activity(1)
    srv, get = _serve(act)
    act.last -= 5
    t = E.watch_idle(srv, act, check_s=0.05)
    t.join(timeout=3)
    assert not t.is_alive()                     # serve_forever returned


def test_second_copy_exits_when_the_port_is_taken(tmp_path, capsys):
    taken = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(FakeEngine()))
    try:
        port = taken.server_address[1]
        # the model dir does not exist: the port check comes first, so no model is loaded
        assert E.main(["--model-dir", str(tmp_path / "none"), "--port", str(port)]) == 0
        out = capsys.readouterr().out
        assert '"ready": false' in out and "port in use" in out
    finally:
        taken.server_close()


# ---- PB-350: a client that left (timeout) gets no traceback, and the model does not run for it

def _raw(port, payload, wait_reply=True):
    import socket
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(payload)
    if not wait_reply:
        s.close()
        return None
    data = b""
    while part := s.recv(65536):                         # to the end: the headers and the body may come apart
        data += part
    s.close()
    return data


def _post_bytes(body):
    b = json.dumps(body).encode()
    return (b"POST /api/embed HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: "
            + str(len(b)).encode() + b"\r\n\r\n" + b)


def _served(gone, first):
    """A server that begins to answer only after `first(port)`: what it did waits in the listen queue."""
    eng = FakeEngine()
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(eng, gone=gone))
    first(srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, eng


def _wait(cond, secs=3.0):
    import time
    t = time.time()
    while time.time() - t < secs and not cond():
        time.sleep(0.02)
    return cond()


def test_closed_client_is_dropped_before_the_model_and_counted(capsys):
    gone = E.Gone()
    # asked and closed before the server reads it: otherwise a fast server answers before the close is there
    srv, eng = _served(gone, lambda port: _raw(port, _post_bytes({"input": "abc"}), wait_reply=False))
    try:
        assert _wait(lambda: gone.summary() is not None)
        assert eng.seen == [] and gone.n["dropped"] == 1
        assert capsys.readouterr().err == ""             # no traceback
        assert b"embeddings" in _raw(srv.server_address[1], _post_bytes({"input": "abc"}))   # a live client is answered
    finally:
        srv.shutdown()


def test_answer_to_a_client_that_left_is_silent(capsys):
    gone = E.Gone()
    base = E.make_handler(FakeEngine(), gone=gone)

    class Boom(base):
        def _write(self, code, obj):
            raise BrokenPipeError()
    h = Boom.__new__(Boom)
    h._send(200, {})                                     # must not raise
    assert gone.n["late"] == 1 and h.close_connection
    assert gone.summary() == {"client_gone": 1, "dropped": 0, "late": 1}
    assert capsys.readouterr().err == ""


def test_client_gone_on_a_socket_pair():
    import socket
    a, b = socket.socketpair()
    try:
        assert E.client_gone(a) is False             # open, nothing sent
        b.sendall(b"x")
        assert E.client_gone(a) is False             # pending data is not "gone" and stays readable
        assert a.recv(1) == b"x"
        b.close()
        assert E.client_gone(a) is True
    finally:
        a.close()


def test_model_stops_between_batches_when_the_client_leaves():
    runs = []

    class Sess:
        def run(self, _, feed):
            runs.append(1)
            return [np.ones((feed["input_ids"].shape[0], 4), dtype=np.float32)]
    eng = E.Engine.__new__(E.Engine)
    eng.sess, eng.inputs, eng.lock = Sess(), ["input_ids"], threading.Lock()
    import types
    eng.tok = types.SimpleNamespace(encode_batch=lambda ts: [types.SimpleNamespace(ids=[1], attention_mask=[1]) for _ in ts])
    E._probe.fn = lambda: len(runs) >= 1             # the client leaves after the first batch of 16
    try:
        with pytest.raises(E.ClientLeft):
            eng.embed(["t%d" % i for i in range(40)])
    finally:
        E._probe.fn = None
    assert len(runs) == 1                            # 40 texts are 3 batches; the other two never ran
    assert eng.embed(["a"]).shape == (1, 4)          # no probe: never raises


def test_client_left_does_not_drop_the_accelerated_engine():
    class Accel:
        def embed(self, texts):
            raise E.ClientLeft()
    sw = E.SwitchEngine(lambda: FakeEngine())
    a = Accel()
    sw.accel, sw.backend, sw.cpu = a, "coreml", None
    with pytest.raises(E.ClientLeft):
        sw.embed(["x"])
    assert sw.accel is a and sw.backend == "coreml" and sw.fell_back is None


def test_summary_is_one_line_and_silent_when_empty(capsys, monkeypatch):
    monkeypatch.setattr(E, "GONE", E.Gone())
    E.print_gone_summary()
    assert capsys.readouterr().out == ""
    E.GONE.count("dropped")
    E.GONE.count("late")
    E.print_gone_summary()
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and json.loads(out[0]) == {"client_gone": 2, "dropped": 1, "late": 1}


def test_handle_error_hides_a_broken_pipe(capsys, monkeypatch):
    monkeypatch.setattr(E, "GONE", E.Gone())
    srv = E.ThreadingHTTPServer(("127.0.0.1", 0), E.make_handler(FakeEngine()))
    try:
        try:
            raise BrokenPipeError()
        except BrokenPipeError:
            srv.handle_error(None, ("127.0.0.1", 1))
        assert capsys.readouterr().err == "" and E.GONE.n["late"] == 1
    finally:
        srv.server_close()
