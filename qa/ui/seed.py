"""Made-up people, an organization, a project, calls and calendar events on the local server. Safe to run again."""
import datetime as dt, hashlib, pathlib, re, secrets, subprocess, sys, time, uuid
from common import WORK, api, mails, save_seed, seed

HERE = pathlib.Path(__file__).resolve().parent
PEOPLE = (("mike", "Mike Johnson"), ("emily", "Emily Clark"), ("grace", "Grace Miller"))   # owner and staff, team lead, member
DEVICE = {"name": "QA seed", "platform": "macos", "app_version": "0.0.0"}


def ok(what, r):
    if r[0] >= 300:
        raise SystemExit(f"{what}: {r[0]} {r[1]}")
    return r[1]


def items(x):
    return x if isinstance(x, list) else x.get("items", [])


def cli(*a):
    subprocess.run([sys.executable, str(HERE / "server.py"), "cli", *a], check=True, stdout=subprocess.DEVNULL)


def main():
    s = seed() if (WORK / "seed.json").exists() else {}
    for who, name in PEOPLE:
        if who in s:
            continue
        mail, pw = f"{who}@example.com", "Qa-" + secrets.token_urlsafe(12)
        box = lambda: [m for m in mails() if m["to"] == mail and m["template"] == "verify"] if (WORK / "mails.jsonl").exists() else []  # noqa: E731
        before = len(box())
        r = ok("register", api("POST", "/v1/auth/email/register", {"email": mail, "password": pw, "name": name, "locale": "en"}))
        for _ in range(50):         # the server sends mail after it answers
            sent = box()
            if len(sent) > before:
                break
            time.sleep(0.2)
        text = sent[-1]["text"]
        code = "".join(re.search(r"\b([A-Z0-9]{4}) ([A-Z0-9]{4})\b", text).groups())
        ok("verify", api("POST", "/v1/auth/email/verify", {"signup_id": r["signup_id"], "code": code, "device": DEVICE}))
        s[who] = {"email": mail, "password": pw}
        save_seed(s)
    tok = {w: ok("login", api("POST", "/v1/auth/email/login", {"email": s[w]["email"], "password": s[w]["password"], "device": DEVICE}))["access_token"]
           for w, _ in PEOPLE}
    m = tok["mike"]
    if not any(o["name"] == "Northwind Studio" for o in items(api("GET", "/v1/orgs", token=m)[1])):
        cli("staff", "add", "mike@example.com", "--role", "owner", "--reason", "QA")
        cli("org", "create", "Northwind Studio", "--owner", "mike@example.com", "--plan", "enterprise", "--reason", "QA")
        team = next(o["id"] for o in items(api("GET", "/v1/orgs", token=m)[1]) if o["name"] == "Northwind Studio")
        ok("team", api("POST", f"/v1/orgs/{team}/teams", {"name": "Delivery"}, m))
        ok("org project", api("POST", f"/v1/orgs/{team}/projects", {"name": "Orbit rollout"}, m))
    team = next(o["id"] for o in items(api("GET", "/v1/orgs", token=m)[1]) if o["name"] == "Northwind Studio")
    for who in ("emily", "grace"):
        if not any(o["name"] == "Northwind Studio" for o in items(api("GET", "/v1/orgs", token=tok[who])[1])):
            ok("invite", api("POST", f"/v1/orgs/{team}/invites", {"email": s[who]["email"], "org_role": "member"}, m))
            for i in items(api("GET", "/v1/invites", token=tok[who])[1]):
                ok("accept", api("POST", f"/v1/invites/{i['id']}/accept", {}, tok[who]))
    pid = ok("project", api("POST", "/v1/projects", {"name": "Orbit SaaS Launch", "local_slug": "orbit-saas-launch"}, m))["id"]
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0, second=0)
    for title, days in (("Orbit weekly with the client", 0), ("Release checklist review", 1), ("Orbit pilot planning", 3),
                        ("A very long meeting title that goes on and on about the quarterly delivery plan and its many open questions", 5)):
        cid = str(uuid.uuid5(uuid.NAMESPACE_DNS, title))
        own = lambda n: str(uuid.uuid5(uuid.NAMESPACE_DNS, title + n))  # noqa: E731 - the same ids on every run
        call = ok("call", api("PUT", f"/v1/calls/{cid}", {"project_id": pid, "title": title, "started_at": (now - dt.timedelta(days=days, hours=2)).isoformat(),
                  "duration_s": 2520, "call_type": "weekly", "audience": "client", "language": "en", "participants": [], "app_version": "0.0.0"}, m))["id"]
        ok("summary", api("PUT", f"/v1/calls/{call}/summary", {"body_md": "## Summary\nExport goes to production on **Tuesday**.\n\n- Pilot starts Monday\n- **5 users** <script>alert(1)</script>\n"}, m))
        ok("tasks", api("PUT", f"/v1/calls/{call}/tasks", [{"id": own("t1"), "text": "Send the test account list", "assignee": "me", "due_date": now.date().isoformat()},
                                                           {"id": own("t2"), "text": "Names of the 5 pilot users", "assignee": "Emily"}], m))
        ok("decisions", api("PUT", f"/v1/calls/{call}/decisions", [{"id": own("d"), "text": "Export goes to production on Tuesday"}], m))
        ok("risks", api("PUT", f"/v1/calls/{call}/risks", [{"id": own("r"), "text": "If the API release slips, the pilot moves a week"}], m))
    ok("events", api("PUT", "/v1/me/events", {"events": [{"event_key": hashlib.sha256(t.encode()).hexdigest(), "title": t, "starts_at": (now + dt.timedelta(hours=h)).isoformat(),
        "ends_at": (now + dt.timedelta(hours=h, minutes=45)).isoformat(), "attendee_count": 3, "link": "https://meet.google.com/abc-defg-hij",
        "project_id": None if h == 1 else pid} for t, h in (("Sales intro, Lumenfield", 1), ("Orbit weekly with the client", 3), ("Sprint demo", 26))]}, m))
    s["ids"] = {"team": team, "project": pid}
    save_seed(s)
    print("ready: Mike (owner, staff) Emily (team lead after the console run) and Grace (member) in", WORK / "seed.json")


if __name__ == "__main__":
    main()
