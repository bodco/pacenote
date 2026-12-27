"""PB-386 (PB-162 T18): Ask your Mac end to end. Until this test the Mac's link met only fakes of the server; here the three
real parts meet:

- the REAL server (pacenote_server of the server repository at PN_SERVER_REF, default origin/team/server-next, exported
  with `git archive` into this run's temporary folder, never edited) with a throwaway Postgres made and migrated as the
  server's own tests/conftest.py does, run by uvicorn with the production logging of asgi.py (tests/pb386_server.py);
- the phone's own client, src/pacenote_server/phone/ask.js and askcrypto.js of that export, in node (tests/pb386_phone.js);
- the real link process (`python -u -m livetips_m0.apps_link serve`) answered over its pipes like the Mac's supervisor,
  with a fixture model: a fake Ollama on 127.0.0.1 behind LT_OLLAMA_URL, so the ask walks the real `local` route.

The token is made the way the Mac makes it (spec 8.1, AppsTokens.swift): a random secret, the HKDF split, the hash of the
bearer text registered over the signed-in connection, the `pnat1.` string the phone parses. Keys are made at run time.
Synthetic data only (Mike and Emily, canary words); the Dev and Prod servers are never called: every URL is 127.0.0.1.

Skips with a reason when a part is missing (no server repository or ref, no server Python, no Postgres, no node), so the
usual gate stays green where they are not installed. PN_SERVER_REPO, PN_SERVER_REF and PN_SERVER_PYTHON replace the
search (a wrong value skips, it never falls back)."""
import base64
import glob
import hashlib
import http.server
import io
import json
import os
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from livetips_m0 import apps_crypto as AC
from livetips_m0 import apps_link as L
from livetips_m0 import apps_routes as AR

HERE = Path(__file__).resolve().parent
M0 = HERE.parent
REPO = M0.parents[1]
REFS = [os.environ.get("PN_SERVER_REF") or "origin/team/server-next"]
HIDDEN = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_API", "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_API_KEY",
          "GEMINI_API_KEY", "GOOGLE_API_KEY")
CANARY_Q = "CANARY-Q-5e1c77-question"
CANARY_A = "CANARY-A-9b20d4-answer"
ANSWER = "Emily promised the pilot account by Friday [1]. " + CANARY_A
QUESTION = "What did Emily promise Mike about the pilot? " + CANARY_Q
MESSAGES = [{"role": "system", "content": "Use only the notes given."},
            {"role": "user", "content": "Notes: Mike and Emily met on Monday.\n\nQuestion: " + QUESTION}]
# the `ai` answer the Swift supervisor writes (Fixtures/pb385_link_answers.json, pinned by CoreChecks), unchanged; the
# token may use `local` only and the plan switches stay off, so no real CLI or key route can run in this test
AI = json.loads((REPO / "Fixtures" / "pb385_link_answers.json").read_text(encoding="utf-8"))["stores"]["ai"]
TOKEN_SETTINGS = {"routes": ["local"], "app_ceiling": 0, "apps_may_use_keys": False}
DB_MISSING = 77                                   # pb386_server.py prepare: Postgres or pgvector is not usable here


# --- finding the parts ----------------------------------------------------------------------------------------------

def _git(repo, *args, **kw):
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", str(repo), *args], capture_output=True, **kw)


def _server_repo():
    env = os.environ.get("PN_SERVER_REPO")
    cands = [Path(env)] if env else (
        [REPO.parent / "server", REPO.parents[2] / "server", Path.home() / "code/Bodco/Pacenote/server"]
        + [Path(p) for p in sorted(glob.glob("/mnt/c/Users/*/code/Bodco/Pacenote/server"))])
    for c in cands:
        if (c / ".git").exists() and (c / "pyproject.toml").exists():
            return c
    return None


def _export(repo, dest):
    for ref in REFS:
        sha = _git(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}", text=True).stdout.strip()
        if sha:
            tar = _git(repo, "archive", "--format=tar", sha)
            if tar.returncode == 0:
                dest.mkdir(parents=True, exist_ok=True)
                with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
                    t.extractall(dest, filter="data") if sys.version_info >= (3, 12) else t.extractall(dest)
                return sha
    return None


def _server_python():
    env = os.environ.get("PN_SERVER_PYTHON")
    cands = [env] if env else [str(Path.home() / v / "bin" / "python") for v in ("pn-venv-server", "pn-venv-srv", "pn-venv")]
    for c in cands:
        if c and os.path.exists(c) and subprocess.run(
                [c, "-c", "import fastapi, uvicorn, psycopg, alembic, pydantic_settings"],
                capture_output=True).returncode == 0:
            return c
    return None


def _pg_ok():
    if shutil.which("initdb"):
        return True
    return any(Path("/usr/lib/postgresql").glob("*/bin/initdb"))


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _b64(b):
    return base64.b64encode(b).decode("ascii")


def _b64url(b):
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


# --- the fixture model: a fake Ollama ---------------------------------------------------------------------------------

class FakeOllama:
    """Ollama's /api/tags and a streaming /api/chat that answers ANSWER. Counts the chat calls and keeps what it was
    asked in memory (the test checks the question reached the model and nothing more)."""

    def __init__(self):
        self.calls = []
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps({"models": [{"name": "gemma4:26b"}]}).encode()
                self.send_response(200 if self.path == "/api/tags" else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                me.calls.append(json.loads(self.rfile.read(n) or b"{}"))
                lines = [{"message": {"content": ANSWER[:20]}, "done": False},
                         {"message": {"content": ANSWER[20:]}, "done": False},
                         {"done": True, "done_reason": "stop", "prompt_eval_count": 40, "eval_count": 12}]
                body = b"".join(json.dumps(x).encode() + b"\n" for x in lines)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


# --- the server -------------------------------------------------------------------------------------------------------

class Server:
    def __init__(self, py, export, db, tmp, cert=None, key=None):
        self.port = _free_port()
        self.tls = cert is not None
        self.cafile = cert
        self.base = ("https" if self.tls else "http") + "://127.0.0.1:%d" % self.port
        self.log_path = tmp / ("server-tls.log" if self.tls else "server.log")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PN_") and k not in HIDDEN}
        env.update(PN_DATABASE_URL=db["api"], PN_MASTER_KEY=_b64(os.urandom(32)), PN_SESSION_SIGNING_KEY=_b64(os.urandom(32)),
                   PN_GOOGLE_CLIENT_IDS="test-client.apps.googleusercontent.com", PN_ENVIRONMENT="test",
                   PN_ENTITLEMENTS_SIGNING_KEY=_b64(os.urandom(32)), PN_ENTITLEMENTS_KID="pn-ent-test",
                   PYTHONPATH=str(export / "src"), PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
        args = [py, str(HERE / "pb386_server.py"), "serve", str(export), str(self.port)]
        if cert:
            args += [str(cert), str(key)]
        self.log = open(self.log_path, "wb")
        self.p = subprocess.Popen(args, cwd=str(export), env=env, stdout=self.log, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL)
        self.ctx = ssl.create_default_context(cafile=str(cert)) if cert else None
        t0 = time.monotonic()
        while time.monotonic() - t0 < 60:
            if self.p.poll() is not None:
                self.close()
                raise RuntimeError("the server did not start: " + self.log_path.read_text(errors="replace")[-1500:])
            try:
                if self.call("GET", "/v1/ai/consent")[0] == 401:
                    return
            except OSError:
                pass
            time.sleep(0.3)
        self.close()
        raise RuntimeError("the server did not answer")

    def call(self, method, path, body=None, bearer=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if bearer:
            req.add_header("Authorization", "Bearer " + bearer)
        try:
            with urllib.request.urlopen(req, timeout=20, context=self.ctx) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, None

    def log_text(self):
        self.log.flush()
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.p.kill()
        self.log.close()


def _make_cert(tmp):
    """A self-signed test certificate for 127.0.0.1 (IP SAN), made at run time in the test's folder, never kept."""
    import datetime as dt
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "pb386 test relay")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(hours=2))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(k, hashes.SHA256()))
    cp, kp = tmp / "relay-cert.pem", tmp / "relay-key.pem"
    cp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    kp.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()))
    return cp, kp


class Stack:
    def __init__(self, tmp):
        self.tmp = tmp
        repo = _server_repo()
        if repo is None:
            pytest.skip("PB-386: the server repository is not here (set PN_SERVER_REPO)")
        self.export = tmp / "server"
        self.sha = _export(repo, self.export)
        if not self.sha:
            pytest.skip("PB-386: the server ref %s is not in %s (set PN_SERVER_REF)" % (" or ".join(REFS), repo))
        self.py = _server_python()
        if self.py is None:
            pytest.skip("PB-386: no Python with the server's packages (fastapi, uvicorn, psycopg, alembic); set "
                        "PN_SERVER_PYTHON")
        if not _pg_ok():
            pytest.skip("PB-386: Postgres (initdb) is not installed")
        if not shutil.which("node"):
            pytest.skip("PB-386: node is not installed")
        try:
            import cryptography.hazmat.primitives.hpke  # noqa: F401
        except ImportError:
            pytest.skip("PB-386: cryptography 47 (HPKE) is not installed")
        # a short folder for the Postgres unix socket (its path has a 107 byte limit)
        import tempfile
        self.pg_dir = Path(tempfile.mkdtemp(prefix="pb386pg-", dir="/tmp" if os.path.isdir("/tmp") else None))
        env = {k: v for k, v in os.environ.items() if not k.startswith("PN_")}
        env["PYTHONPATH"] = str(self.export / "src")
        r = subprocess.run([self.py, str(HERE / "pb386_server.py"), "prepare", str(self.export), str(self.pg_dir)],
                           env=env, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            self._stop_pg()
            if r.returncode == DB_MISSING:
                pytest.skip("PB-386: no usable Postgres here (%s)" % (r.stderr.strip().splitlines() or ["?"])[-1][:200])
            raise RuntimeError("the test database was not made: " + r.stderr[-2000:])
        self.db = json.loads(r.stdout.strip().splitlines()[-1])
        self._tls = None
        self.people = 0
        try:
            self.model = FakeOllama()
            self.http = Server(self.py, self.export, self.db, tmp)
        except BaseException:
            self.close()
            raise

    def _stop_pg(self):
        data = self.pg_dir / "data"
        if (data / "postmaster.pid").exists():
            pg_ctl = shutil.which("pg_ctl") or next((str(p) for p in sorted(
                Path("/usr/lib/postgresql").glob("*/bin/pg_ctl"), reverse=True)), "pg_ctl")
            subprocess.run([pg_ctl, "-D", str(data), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(self.pg_dir, ignore_errors=True)

    def tls(self):
        if self._tls is None:
            cert, key = _make_cert(self.tmp)
            self._tls = Server(self.py, self.export, self.db, self.tmp, cert, key)
        return self._tls

    def dump(self):
        r = subprocess.run([self.db["pg_dump"], "-d", self.db["admin"], "--data-only", "--inserts"],
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr[-500:]
        return r.stdout

    def close(self):
        for s in (self._tls, getattr(self, "http", None)):
            if s is not None:
                s.close()
        if getattr(self, "model", None):
            self.model.close()
        if getattr(self, "pg_dir", None):
            self._stop_pg()


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    s = None
    try:
        s = Stack(tmp_path_factory.mktemp("pb386"))
        yield s
    finally:
        if s is not None:
            s.close()


# --- the Mac: the person, the token and the real link process -------------------------------------------------------

class Mac:
    """One person signed in on one Mac (the install's access token), the switch on, an executor with its keys, and the
    real `serve` process answered like AppsLinkSupervisor answers it."""

    def __init__(self, stack, server):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
        stack.people += 1
        self.stack, self.server = stack, server
        self.executor_id = "ex_mike_%d" % stack.people
        self.tmp = stack.tmp / ("mac%d" % stack.people)
        (self.tmp / "state").mkdir(parents=True)
        (self.tmp / "home").mkdir()
        st, pair = server.call("POST", "/v1/auth/google", {
            "id_token": "ok:pb386-mike-%d-%s" % (stack.people, os.urandom(4).hex()),
            "device": {"name": "Mike's MacBook Pro", "platform": "macos", "app_version": "0.36.1"}})
        assert st == 200, pair
        self.access = pair["access_token"]
        assert self.consent(True) == 200
        enc = X25519PrivateKey.generate()
        self.enc_sk = enc.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        self.enc_pk = enc.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.seed = os.urandom(32)
        self.sign_pk = AC.signing_public_key(self.seed)
        self.request_keys = {}
        self.settings = {}
        self.events = queue.Queue()
        self.p = None

    def consent(self, on):
        return self.server.call("PUT", "/v1/ai/consent", {"enabled": on}, self.access)[0]

    def make_token(self, name="Mike's phone"):
        """AppsTokens.create: secret, HKDF split, the hash of the bearer text registered, the request key kept here,
        the string returned once."""
        secret = os.urandom(32)
        bearer, request_key = AC.split_token_secret(secret)
        bearer_hash = hashlib.sha256(bearer.hex().encode()).hexdigest()
        st, tok = self.server.call("POST", "/v1/ai/tokens", {"name": name, "scopes": ["ai:ask", "ai:read"],
                                                              "executor_id": self.executor_id,
                                                              "bearer_hash": bearer_hash}, self.access)
        assert st == 201, tok
        tid = tok["id"]
        self.request_keys[tid] = request_key
        self.settings[tid] = dict(TOKEN_SETTINGS)
        fields = {"token_id": tid, "executor_id": self.executor_id, "secret": _b64url(secret),
                  "enc_pk": _b64url(self.enc_pk), "sign_pk": _b64url(self.sign_pk)}
        string = "pnat1." + _b64url(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode())
        return {"id": tid, "string": string, "bearer": bearer.hex(), "bearer_hash": bearer_hash}

    def answer(self, o):
        n = o.get("need")
        if n == "access":
            return {"access_token": self.access, "for": 840}
        if n == "keys":
            return {"enc_private_key": _b64(self.enc_sk), "signing_seed": _b64(self.seed)}
        if n == "request_key":
            k = self.request_keys.get(o.get("token_id"))
            return {"request_key": _b64(k) if k else None}
        if n == "token":
            return {"token": self.settings.get(o.get("token_id"))}
        if n == "plan_switches":
            return {"plan_switches": {}}
        if n == "ai":
            return {"ai": AI}
        if n == "secret":
            return {"value": ""}
        return {}

    def start_link(self):
        env = {k: v for k, v in os.environ.items() if k not in HIDDEN and not k.startswith("PN_")}
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1", PYTHONUTF8="1", HOME=str(self.tmp / "home"),
                   LT_OLLAMA_URL=self.stack.model.url)
        if self.server.cafile:
            env["SSL_CERT_FILE"] = str(self.server.cafile)
        self.stderr = open(self.tmp / "link.stderr", "wb")
        self.p = subprocess.Popen([sys.executable, "-u", "-m", L.__name__, "serve"], cwd=str(M0), env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr)
        self._write({"server_url": self.server.base, "executor_id": self.executor_id,
                     "state_dir": str(self.tmp / "state"), "platform": "macos", "app_version": "0.36.1",
                     "tz": "America/New_York"})
        threading.Thread(target=self._read, daemon=True).start()
        ev = self.event(20)
        assert ev == {"event": "up"}, ev

    def _write(self, o):
        self.p.stdin.write((json.dumps(o) + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def _read(self):
        try:
            for raw in self.p.stdout:
                o = json.loads(raw.decode("utf-8"))
                if "need" in o:
                    self._write(self.answer(o))
                else:
                    self.events.put(o)
        except (ValueError, OSError):
            pass

    def event(self, timeout=10):
        return self.events.get(timeout=timeout)

    def stop_link(self):
        if self.p is not None and self.p.poll() is None:
            try:
                self._write({"stop": True})
            except OSError:
                pass
            try:
                self.p.wait(L.STOP_WITHIN_S + 2)
            except subprocess.TimeoutExpired:
                self.p.kill()
        if self.p is not None:
            self.stderr.close()

    def link_stderr(self):
        return (self.tmp / "link.stderr").read_text(encoding="utf-8", errors="replace")

    def busy(self, on):
        p = self.tmp / "state" / "call-active.json"
        if on:
            p.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
        elif p.exists():
            p.unlink()


@pytest.fixture
def mac(stack):
    m = Mac(stack, stack.http)
    yield m
    m.stop_link()


# --- the phone ---------------------------------------------------------------------------------------------------------

def phone(server, token, op="ask", age_ms=0, messages=MESSAGES, export=None):
    env = dict(os.environ)
    if server.cafile:
        env["NODE_EXTRA_CA_CERTS"] = str(server.cafile)
    payload = {"phone_dir": str(export / "src" / "pacenote_server" / "phone"), "base": server.base,
               "token_string": token["string"], "messages": messages, "op": op, "age_ms": age_ms}
    r = subprocess.run(["node", str(HERE / "pb386_phone.js")], input=json.dumps(payload), capture_output=True,
                       text=True, timeout=180, env=env)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout)
    assert out["parsed"] is True                                   # the phone's parser takes the Mac's string
    assert out["pair_hash"] == token["bearer_hash"]                # and derives the bearer the server holds the hash of
    return out


def phone_texts(export):
    """What the phone's Ask screen shows for a result (ask.js: FAIL_TEXT and the noAnswer rule), in en and uk."""
    src = (export / "src/pacenote_server/phone/ask.js").read_text(encoding="utf-8")
    m = re.search(r"const FAIL_TEXT = \{(.*?)\};", src, re.S)
    assert m, "ask.js has no FAIL_TEXT: the screen's mapping changed, update this test"
    fail = dict(re.findall(r"(\w+): '([\w.]+)'", m.group(1)))
    assert "t(r.why ? 'pwa.ask.noAnswer' : (FAIL_TEXT[r.kind] || 'pwa.error'))" in src, \
        "ask.js changed how it picks the text: update this test"
    strings = json.loads((export / "src/pacenote_server/phone/strings.json").read_text(encoding="utf-8"))

    def text(r):
        key = "pwa.ask.noAnswer" if r.get("why") else fail.get(r["kind"], "pwa.error")
        return key, strings["en"][key], strings["uk"][key]
    return text


def _ask(mac, token, **kw):
    return phone(mac.server, token, export=mac.stack.export, **kw)


# --- AC8: where a part is missing the test skips and says why -------------------------------------------------------

def test_without_the_server_repository_it_skips_with_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "_server_repo", lambda: None)
    with pytest.raises(pytest.skip.Exception, match="server repository is not here"):
        Stack(tmp_path)


def test_without_the_server_python_it_skips_with_the_reason(tmp_path, monkeypatch):
    me = sys.modules[__name__]
    monkeypatch.setattr(me, "_server_repo", lambda: tmp_path)
    monkeypatch.setattr(me, "_export", lambda repo, dest: "0" * 40)
    monkeypatch.setattr(me, "_server_python", lambda: None)
    with pytest.raises(pytest.skip.Exception, match="no Python with the server's packages"):
        Stack(tmp_path)


# --- AC1 and AC3: one question out, its answer back, and nothing of either on the server ------------------------------

def test_one_question_reaches_the_mac_and_its_answer_opens_on_the_phone(stack, mac):
    token = mac.make_token()
    mac.start_link()
    before = len(stack.model.calls)
    out = _ask(mac, token)
    assert out["result"] == {"kind": "answer", "text": ANSWER}, out["result"]
    assert out["wiped"] is False
    assert len(stack.model.calls) == before + 1                     # one model call, on the local route
    asked = json.dumps(stack.model.calls[-1])
    assert CANARY_Q in asked                                        # the question did reach the model

    # AC3: the canary of the question and of the answer is nowhere on the server
    log = stack.http.log_text()
    assert "relay queued request=" in log and "relay result request=" in log     # the log is the relay's real log
    assert token["id"] in log
    dump = stack.dump()
    assert token["id"] in dump and token["bearer_hash"] in dump      # the dump is the real database
    for secret in (CANARY_Q, CANARY_A, "Emily promised", token["bearer"]):
        assert secret not in log, "found in the server log"
        assert secret not in dump, "found in the database dump"
    assert CANARY_Q not in mac.link_stderr() and CANARY_A not in mac.link_stderr()


# --- AC2: the same through TLS -----------------------------------------------------------------------------------------

def test_the_same_question_through_tls_with_a_test_certificate(stack):
    server = stack.tls()
    assert server.base.startswith("https://127.0.0.1:")
    m = Mac(stack, server)
    try:
        token = m.make_token()
        m.start_link()                                              # wss:// with the test certificate (SSL_CERT_FILE)
        out = _ask(m, token)                                         # https with it (NODE_EXTRA_CA_CERTS)
        assert out["result"] == {"kind": "answer", "text": ANSWER}, out["result"]
        log = server.log_text()
        assert "relay result request=" in log
        assert CANARY_Q not in log and CANARY_A not in log
    finally:
        m.stop_link()


# --- AC4: the states the spec names, and what the phone shows ----------------------------------------------------------

def test_a_revoked_token_is_consent_revoked_and_the_mac_drops_its_key(stack, mac):
    text = phone_texts(stack.export)
    token = mac.make_token()
    mac.start_link()
    st, _ = mac.server.call("DELETE", "/v1/ai/tokens/" + token["id"], bearer=mac.access)
    assert st == 204
    assert mac.event() == {"event": "revoked", "token_id": token["id"]}   # the Mac is told (it deletes the key)
    before = len(stack.model.calls)
    out = _ask(mac, token)
    r = out["result"]
    # spec 6.2: consent_revoked (403), "the switch is off or the token is revoked"; ask.js reads 403 as consentOff
    assert r == {"kind": "consentOff"}, r
    assert text(r)[0] == "pwa.ask.consentOff" and all(text(r)[1:])
    assert len(stack.model.calls) == before


def test_consent_off_is_consent_revoked_and_the_link_stops(stack, mac):
    text = phone_texts(stack.export)
    token = mac.make_token()
    mac.start_link()
    assert mac.consent(False) == 200
    assert mac.event() == {"event": "stopped", "why": "consent_revoked"}     # 4403 ends the link (8.2)
    out = _ask(mac, token)
    assert out["result"] == {"kind": "consentOff"}, out["result"]
    assert text(out["result"])[0] == "pwa.ask.consentOff"


def test_the_mac_away_is_executor_offline_with_last_seen_at(stack, mac):
    text = phone_texts(stack.export)
    token = mac.make_token()
    mac.start_link()
    mac.stop_link()
    time.sleep(0.5)
    # the server's clear problem (4.4, 6.2) as any client app reads it
    st, body = mac.server.call("POST", "/v1/ai/asks", {"token_id": token["id"], "executor_id": mac.executor_id,
                                                       "sealed": "AAAA"}, bearer=token["bearer"])
    assert st == 503 and body["type"] == "executor_offline", body
    assert body["last_seen_at"] and isinstance(body["retry_after"], int) and body["retry_after"] > 0
    out = _ask(mac, token)
    assert out["result"] == {"kind": "macOffline"}, out["result"]
    assert text(out["result"])[0] == "pwa.ask.macOffline"


def test_the_daily_number_of_asks_reaches_the_phone_as_a_sealed_rate_limited(stack, mac):
    """PB-412 (T20): with a daily number of 1 the second ask is the Mac's sealed 429 rate_limited with scope day and
    retry_after, and no model call. What the phone shows for it is recorded here as it is today (see the note)."""
    text = phone_texts(stack.export)
    token = mac.make_token()
    mac.settings[token["id"]]["daily_asks"] = 1
    mac.start_link()
    before = len(stack.model.calls)
    assert _ask(mac, token)["result"] == {"kind": "answer", "text": ANSWER}
    out = _ask(mac, token)
    r = out["result"]
    assert len(stack.model.calls) == before + 1                      # the refused ask called no model
    # ask.js reads the server's clear 429 as busy (the next test), but this refusal is sealed by the Mac, and the phone
    # has no row for a sealed rate_limited: it shows its generic "no answer" text, not a limit. A limit text for the
    # sealed one is a card for the server repository (phone/ask.js); when it lands this line changes to that kind.
    assert r == {"kind": "noAnswer", "why": None}, r
    assert text(r)[0] == "pwa.ask.noAnswer" and all(text(r)[1:])


def test_the_servers_own_429_rate_limited_is_shown_as_a_limit(stack, mac):
    """PB-412 (T20, criterion 3): the server's clear 429 rate_limited (here: the executor's queue in the hub is full,
    relay.py MAX_PENDING) reaches the phone as its busy text, a limit, not an error, and no model is called."""
    text = phone_texts(stack.export)
    relay_src = (stack.export / "src/pacenote_server/relay.py").read_text(encoding="utf-8")
    m = re.search(r"^MAX_PENDING = (\d+)", relay_src, re.M)
    if not m or "rate_limited" not in relay_src:
        pytest.skip("PB-412: the server ref %s has no queue bound with a 429 rate_limited in relay.py" % stack.sha[:12])
    token = mac.make_token()
    mac.start_link()
    before = len(stack.model.calls)
    ask = {"token_id": token["id"], "executor_id": mac.executor_id, "sealed": "AAAA"}
    for _ in range(int(m.group(1))):                                  # fill the executor's place in the hub, unread
        st, body = mac.server.call("POST", "/v1/ai/asks", ask, bearer=token["bearer"])
        if st == 429:
            break
        assert st == 202, (st, body)
    st, body = mac.server.call("POST", "/v1/ai/asks", ask, bearer=token["bearer"])
    assert st == 429 and body["type"] == "rate_limited", (st, body)
    assert isinstance(body["retry_after"], int) and body["retry_after"] > 0, body
    out = _ask(mac, token)
    r = out["result"]
    assert r == {"kind": "busy"}, r                                  # ask.js: 429 is busy, not error
    assert text(r)[0] == "pwa.ask.busy" and all(text(r)[1:])
    assert out["wiped"] is False                                     # a limit keeps the token
    assert len(stack.model.calls) == before


def test_the_mac_busy_in_a_call_is_executor_busy_sealed(stack, mac):
    text = phone_texts(stack.export)
    token = mac.make_token()
    mac.busy(True)
    mac.start_link()
    before = len(stack.model.calls)
    out = _ask(mac, token)
    r = out["result"]
    # spec 4.4 and 6.2: a local ask during a call is executor_busy (503), made by the executor after the seal, so it is
    # sealed and ask.js reads it from the opened result; the phone shows its noAnswer text (see the PB-386 server note)
    assert r == {"kind": "noAnswer", "why": "executor_busy"}, r
    assert text(r)[0] == "pwa.ask.noAnswer"
    assert len(stack.model.calls) == before                          # the model of the call was not touched
    mac.busy(False)
    out = _ask(mac, token)
    assert out["result"] == {"kind": "answer", "text": ANSWER}       # after the call it answers again


def test_a_request_six_minutes_old_is_request_expired_in_the_clear(stack, mac):
    text = phone_texts(stack.export)
    token = mac.make_token()
    mac.start_link()
    before = len(stack.model.calls)
    out = _ask(mac, token, age_ms=6 * 60 * 1000)
    # spec 8.3: issued_at outside ask_clock_skew (5 min) is request_expired, clear, with executor_time; ask.js: clock
    assert out["result"] == {"kind": "clock"}, out["result"]
    assert text(out["result"])[0] == "pwa.ask.clock"
    assert out["wiped"] is False                                     # a clock problem keeps the token
    assert len(stack.model.calls) == before


def test_a_replayed_copy_is_a_retry_of_a_known_id_with_no_new_model_call(stack, mac):
    token = mac.make_token()
    mac.start_link()
    before = len(stack.model.calls)
    out = _ask(mac, token, op="replay")
    r = out["result"]
    assert r["same_bytes"] is True                                   # the very same sealed bytes went out twice
    assert r["first"] == {"kind": "answer", "text": ANSWER}, r["first"]
    # spec 5.6 and 8.3: a byte-for-byte copy inside the skew is a retry of a known id: the held answer, 0 new calls
    assert r["second"] == {"kind": "answer", "text": ANSWER}, r["second"]
    assert len(stack.model.calls) == before + 1


# --- AC5: GET /v1/ai/routes carries what the Mac signs -----------------------------------------------------------------

def _routes(mac, token):
    out = _ask(mac, token, op="routes")
    assert out["result"]["status"] == 200, out["result"]
    return json.loads(out["result"]["text"])


def test_the_routes_the_mac_signs_pass_the_relay_unchanged(stack, mac):
    token = mac.make_token()
    mac.start_link()
    wire = _routes(mac, token)
    assert set(wire) == {"token_id", "executor_id", "body", "signature", "as_of"}
    body = AR.verify_routes(wire, mac.sign_pk, token["id"], mac.executor_id)   # the signature holds: not one byte changed
    assert body is not None
    assert body["executor"]["id"] == mac.executor_id and body["executor"]["online"] is True
    assert wire["as_of"] == body["as_of"]
    assert [r["route"] for r in body["routes"] if r["usable"]] == ["local"]
    assert CANARY_Q not in stack.http.log_text()


@pytest.mark.xfail(strict=False, raises=AssertionError, reason=(
    "PB-386 server note: openapi/v1-ai.yaml:317-336 (AiRoutes) requires executor, chain, chosen and routes at the top "
    "level next to as_of and signature, but the wire the Mac signs by spec 6.1 (PB-162-ai-routes-v1.md:442-446, and "
    "relay.py accept_routes, :448, takes it) is {token_id, executor_id, body: the signed JSON text, signature} plus an "
    "unsigned as_of copy. The schema must describe the signed envelope; the relay already passes it unchanged. When the "
    "server card lands, remove this xfail."))
def test_the_relayed_routes_answer_has_the_fields_of_the_server_schema(stack, mac):
    import yaml
    spec = yaml.safe_load((stack.export / "openapi" / "v1-ai.yaml").read_text(encoding="utf-8"))
    required = spec["components"]["schemas"]["AiRoutes"]["required"]
    token = mac.make_token()
    mac.start_link()
    wire = _routes(mac, token)
    assert [k for k in required if k not in wire] == []
