"""PB-386 (PB-162 T18): the real Pacenote server for the Ask your Mac end to end test, run by the SERVER's Python (the one
with fastapi, psycopg, alembic and uvicorn), never by the engine's. tests/test_ask_mac_e2e_pb386.py starts it.

    python pb386_server.py prepare <export> <pg_dir>      a throwaway Postgres cluster in pg_dir (unix socket only), the
                                                          roles and the migrations exactly as the server's tests/conftest.py,
                                                          then one JSON line {"api", "admin", "pg_ctl", "data"}
    python pb386_server.py serve <export> <port> [<cert> <key>]
                                                          uvicorn on 127.0.0.1 (TLS with the test certificate when given)
                                                          over pacenote_server of <export>; Google sign-in is the test fake
                                                          of conftest.py (token "ok:<sub>"); first line {"ready": port}

Synthetic data only: the database is made here and dropped with the cluster; the Dev and Prod servers are never called.
The settings come from the environment the test gives (PN_DATABASE_URL and the test keys, made at run time)."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import secrets

# throwaway local cluster only (unix socket, no TCP); made per run
OWNER_PW = "pw" + secrets.token_hex(12)
API_PW = "pw" + secrets.token_hex(12)
DB_MISSING = 77        # Postgres or pgvector is not usable here: the test skips (a failed migration stays red)


def _use_export(export: Path) -> None:
    """pacenote_server must come from the export under test, never from an editable install of another checkout."""
    sys.meta_path[:] = [f for f in sys.meta_path
                        if "editable" not in (repr(f) + str(getattr(f, "__module__", ""))).lower()]
    sys.path.insert(0, str(export / "src"))
    for name in [m for m in sys.modules if m == "pacenote_server" or m.startswith("pacenote_server.")]:
        del sys.modules[name]
    import pacenote_server
    where = Path(pacenote_server.__file__).resolve()
    if export.resolve() not in where.parents:
        raise SystemExit("pacenote_server is not the export under test")


def _pg_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for base in sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True):
        if (base / name).exists():
            return str(base / name)
    _missing("%s not found" % name)


def _missing(why: str) -> None:
    sys.stderr.write(why + "\n")
    raise SystemExit(DB_MISSING)


def prepare(export: Path, pg_dir: Path) -> None:
    import psycopg
    data, sock = pg_dir / "data", str(pg_dir)
    if os.name != "posix" or getattr(os, "geteuid", lambda: 1)() == 0:
        _missing("initdb needs a non-root POSIX user")
    for args in ([_pg_bin("initdb"), "-D", str(data), "-U", "postgres", "-A", "trust"],
                 [_pg_bin("pg_ctl"), "-D", str(data), "-l", str(pg_dir / "pg.log"),
                  "-o", "-k %s -c listen_addresses=''" % sock, "-w", "start"]):
        if subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
            _missing("%s failed" % os.path.basename(args[0]))
    admin = "postgresql://postgres@/postgres?host=%s" % sock
    name = "pn_e2e"
    with psycopg.connect(admin, autocommit=True) as c:
        for role, pw, bypass in (("pn_owner", OWNER_PW, "BYPASSRLS"), ("pn_api", API_PW, "NOBYPASSRLS")):
            c.execute("CREATE ROLE %s LOGIN PASSWORD '%s' NOSUPERUSER %s" % (role, pw, bypass))
        c.execute("CREATE DATABASE %s OWNER pn_owner" % name)
        c.execute("ALTER DATABASE %s SET timezone TO 'UTC'" % name)
    db_admin = "postgresql://postgres@/%s?host=%s" % (name, sock)
    with psycopg.connect(db_admin, autocommit=True) as c:
        c.execute("ALTER SCHEMA public OWNER TO pn_owner")
        try:
            c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        except psycopg.Error:
            _missing("the Postgres extension pgvector is not installed")
        c.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    owner = "postgresql://pn_owner:%s@/%s?host=%s" % (OWNER_PW, name, sock)
    env = dict(os.environ, PN_MIGRATE_DATABASE_URL=owner, PYTHONPATH=str(export / "src"))
    r = subprocess.run([sys.executable, __file__, "migrate", str(export)], cwd=str(export), env=env,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("migrations failed: " + r.stderr[-1500:])
    print(json.dumps({"api": "postgresql://pn_api:%s@/%s?host=%s" % (API_PW, name, sock), "admin": db_admin,
                      "pg_ctl": _pg_bin("pg_ctl"), "pg_dump": _pg_bin("pg_dump"), "data": str(data)}), flush=True)


def migrate(export: Path) -> None:
    _use_export(export)
    from alembic.config import main
    os.chdir(str(export))
    main(argv=["upgrade", "head"])


def serve(export: Path, port: int, cert: str = "", key: str = "") -> None:
    _use_export(export)
    import uvicorn
    from pacenote_server import google_auth
    from pacenote_server.google_auth import GoogleIdentity

    def fake_verify(token, audiences):               # tests/conftest.py of the server: "ok:<sub>" signs in Mike
        if not token.startswith("ok:"):
            raise google_auth.GoogleAuthError("bad")
        sub = token.split(":", 1)[1]
        return GoogleIdentity(sub, "%s@example.com" % sub, "Mike", None)
    google_auth.verify = fake_verify
    import logging
    # the production logging of pacenote_server/asgi.py (the log the canary test reads), then its app
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("uvicorn.access").disabled = True
    from pacenote_server import main
    app = main.create_app()
    kw = {"ssl_certfile": cert, "ssl_keyfile": key} if cert else {}
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", log_config=None, **kw)
    server = uvicorn.Server(config)
    print(json.dumps({"ready": port}), flush=True)
    server.run()


if __name__ == "__main__":
    mode, export = sys.argv[1], Path(sys.argv[2])
    if mode == "prepare":
        prepare(export, Path(sys.argv[3]))
    elif mode == "migrate":
        migrate(export)
    elif mode == "serve":
        serve(export, int(sys.argv[3]), *(sys.argv[4:6]))
    else:
        raise SystemExit("unknown mode")
