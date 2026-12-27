"""Local Pacenote server for UI tests: its own Postgres cluster, every phone switch on, mail written to mails.jsonl.

PN_SERVER_REPO is a checkout of pacenote-server with its environment made (uv sync --frozen). Run it with that Python:
  PN_SERVER_REPO=~/code/.../pacenote-server $PN_SERVER_REPO/.venv/bin/python qa/ui/server.py
"""
import base64, json, os, subprocess, sys, pathlib
from common import WORK as Q
S = pathlib.Path(os.environ["PN_SERVER_REPO"]).expanduser(); PG = Q/"pg"; (Q/"logs").mkdir(parents=True, exist_ok=True)
BIN = os.environ.get("PN_PG_BIN", "/opt/homebrew/opt/postgresql@17/bin").rstrip("/") + "/"
PORT = int(os.environ.get("QA_PORT", "8791")); PGPORT = os.environ.get("QA_PGPORT", "54791")
keys = Q/"local-keys.json"
if not keys.exists():
    keys.write_text(json.dumps({k: base64.b64encode(os.urandom(32)).decode() for k in ("master", "session", "ent")})); keys.chmod(0o600)
K = json.loads(keys.read_text())
os.environ.setdefault("LC_ALL", "en_US.UTF-8")
def sh(*a, **k): return subprocess.run(a, check=True, stdout=subprocess.DEVNULL, **k)
if not (PG/"PG_VERSION").exists():
    sh(BIN+"initdb", "-D", str(PG), "-U", "postgres", "-A", "trust", "--locale=C", "--encoding=UTF8")
if subprocess.run([BIN+"pg_ctl", "-D", str(PG), "status"], stdout=subprocess.DEVNULL).returncode:
    sh(BIN+"pg_ctl", "-D", str(PG), "-l", str(Q/"logs/pg.log"), "-o", f"-p {PGPORT} " + ("" if os.name == "nt" else "-k '' ") + "-c listen_addresses=127.0.0.1", "-w", "start")
import psycopg
adm = f"postgresql://postgres@127.0.0.1:{PGPORT}/"
with psycopg.connect(adm+"postgres", autocommit=True) as c:
    if not c.execute("SELECT 1 FROM pg_database WHERE datname='pn_qa'").fetchone():
        for r, b in (("pn_owner", "BYPASSRLS"), ("pn_api", "NOBYPASSRLS")):
            c.execute(f"CREATE ROLE {r} LOGIN PASSWORD 'local-qa' NOSUPERUSER {b}")
        c.execute("CREATE DATABASE pn_qa OWNER pn_owner"); c.execute("ALTER DATABASE pn_qa SET timezone TO 'UTC'")
        with psycopg.connect(adm+"pn_qa", autocommit=True) as d:
            d.execute("ALTER SCHEMA public OWNER TO pn_owner"); d.execute("CREATE EXTENSION IF NOT EXISTS vector"); d.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
owner = f"postgresql://pn_owner:local-qa@127.0.0.1:{PGPORT}/pn_qa"
subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=S, env=dict(os.environ, PN_MIGRATE_DATABASE_URL=owner), check=True)
os.environ.update({"PN_DATABASE_URL": owner.replace("pn_owner", "pn_api"), "PN_MIGRATE_DATABASE_URL": owner, "PN_MASTER_KEY": K["master"],
  "PN_SESSION_SIGNING_KEY": K["session"], "PN_ENTITLEMENTS_SIGNING_KEY": K["ent"], "PN_ENTITLEMENTS_KID": "pn-ent-qa-1",
  "PN_ENVIRONMENT": "test", "PN_MAIL_MODE": "capture", "PN_CONSOLE_URL": f"http://localhost:{PORT}", "PN_CALL_SHARING_ENABLED": "true",
  **{f"PN_PWA_{x}": "true" for x in ("ENABLED", "ASK_ENABLED", "WRITE_TASKS_ENABLED", "WRITE_NOTES_ENABLED", "WRITE_EDIT_ENABLED", "PREP_ENABLED")}})
if len(sys.argv) > 1:      # server.py cli <args>: the server's own command line on this database
    from pacenote_server import cli; cli.main(sys.argv[2:]); raise SystemExit
from pacenote_server import mail
class Box(list):
    def append(self, m):
        with open(Q/"mails.jsonl", "a") as f: f.write(json.dumps({"template": m.template, "to": m.to, "subject": m.subject, "text": m.text})+"\n")
mail.outbox = Box()
import uvicorn
uvicorn.run("pacenote_server.asgi:app", host="127.0.0.1", port=PORT, log_level="info")
