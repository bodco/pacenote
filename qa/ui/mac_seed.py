"""Made-up projects, past calls and one prepared call for the Mac app's isolated home. Run it while the app is closed:
  python qa/ui/mac_seed.py <home folder> <support folder name, for example LiveTips-qa>
The folder must be one made for the test: the script refuses the home of the signed-in user."""
import datetime as dt, json, pathlib, sys, uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "spikes/m0"))
from livetips_m0.sheet import derive as D, focus as FO  # noqa: E402

home = pathlib.Path(sys.argv[1]).resolve()
if home == pathlib.Path.home().resolve() or home in pathlib.Path.home().resolve().parents:
    raise SystemExit("this is a real home folder")
sup, work = home / "Library/Application Support" / sys.argv[2], home / "work"
now = dt.datetime.now().astimezone().replace(microsecond=0)


def put(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, indent=1), encoding="utf-8")


def person(n, r, s): return {"name": n, "role": r, "side": s}


def project(name, people):
    root = work / "Northwind Studio" / name
    (root / "live").mkdir(parents=True, exist_ok=True)
    return {"name": name, "slug": name.lower().replace(" ", "-"), "root": str(root), "workspace": "Northwind Studio", "people": people}


team = person("Mike Johnson", "PM", "team")
P = [project("Orbit SaaS Launch", [team, person("Emily Clark", "Product owner", "client")]),
     project("Internal Playbook", [team]), project("Northwind Sales", [team, person("Emily Parker", "VP Operations", "client")])]
put(sup / "projects.json", {"projects": P, "workspaces": [{"name": "Northwind Studio", "root": str(work / "Northwind Studio"), "projects": [p["slug"] for p in P]}],
                            "lastUsed": "project:orbit-saas-launch"})
cfg = json.loads((sup / "config.json").read_text()) if (sup / "config.json").exists() else {}
put(sup / "config.json", {**cfg, "workRoot": str(work), "uiLanguage": "en"})

LINES = [("Mike", "Good morning. Today we agree the export date and the pilot."), ("Emily", "The export can go to production on Tuesday."),
         ("Mike", "The pilot starts Monday with five users."), ("Emily", "I will send the names of the pilot users by Friday."),
         ("Mike", "If the API release slips, the pilot moves a week."), ("Emily", "Agreed, thank you, bye.")]
for days, hm, title, p in ((0, "0900", "Orbit weekly with the client", 0), (1, "1530", "Release checklist review", 1), (2, "1100", "Orbit pilot planning", 0),
                           (9, "1000", "Orbit weekly with the client", 0)):
    d, slug = (now - dt.timedelta(days=days)).strftime("%Y-%m-%d"), title.lower().replace(" ", "-")
    base = pathlib.Path(P[p]["root"]) / "live" / f"{d}-{hm}-{slug}.app"
    h = int(hm[:2])
    t = "".join(f"[{h:02d}:{4 + i * 6:02d}:10] {who} (en): {x}\n" for i, (who, x) in enumerate(LINES))
    put(base.with_name(base.name + ".md"), f"# Live Transcript: {title}\n\n- Project: {P[p]['name']}\n\n{t}")
    put(base.with_name(base.name + ".notes.md"), "## Meeting notes\n\n### TL;DR\nThe export goes to production on Tuesday. The pilot starts Monday.\n\n### Recap\n1. **Export date.** Tuesday, to production.\n2. **Pilot.** Five users, starts Monday.\n\n"
        f"### Topics\n\n#### Export [{h:02d}:06:10]\n\n- Emily confirmed Tuesday.\n\n#### Pilot [{h:02d}:12:10]\n\n- Five users, the names come by Friday.\n\n"
        f"### Decisions\n\n- [{h:02d}:10:10] **Emily**: export goes to production on Tuesday\n\n### Action items\n\n- [{h:02d}:22:10] **Emily**: send the names of the pilot users (due: {(now + dt.timedelta(days=2)).date()})\n"
        f"- [{h:02d}:16:10] **Mike**: prepare the pilot accounts\n\n### Risks\n\n- [{h:02d}:28:10] if the API release slips, the pilot moves a week\n")
    put(base.with_name(base.name + ".brief.md"), f"# Live Brief: {title}\n\n**Goal:** agree the export date.\n")
    sit = {"kind": "situation", "t": f"{h:02d}:30:00", "decisions": ["Export goes to production on Tuesday"], "actions": [{"what": "Prepare the pilot accounts", "due": "today", "from": "Emily"}],
           "asks": [], "theirs": [{"who": "Emily Clark", "what": "Names of the pilot users", "due": "Friday"}], "risks": [{"what": "If the API release slips, the pilot moves a week", "who": "Emily"}]}
    put(base.with_name(base.name + ".tips.jsonl"), json.dumps(sit) + "\n")

# a prepared call in two hours: My focus is filled from the other blocks, as a build does it
start = now + dt.timedelta(hours=2)
end = start + dt.timedelta(minutes=45)
sheet = json.loads((ROOT / "spikes/m0/tests/fixtures/sheet/sales-intro-lumenfield.sheet.json").read_text(encoding="utf-8"))
sheet["project"] = {"slug": P[2]["slug"], "root": P[2]["root"]}
sheet["meeting_ref"].update(start=start.isoformat(), end=end.isoformat())
for b in sheet["blocks"]:
    if b["type"] == "my_focus":
        b["facts"] = [{"id": f"f-focus-{i}", "label": x, "text": "Not found", "source_ids": [], "status": "not_found", "origin": "model"}
                      for i, x in enumerate(("Budget", "Decision maker", "Next step"))]
FO.fill(sheet["blocks"], ["Budget", "Decision maker", "Next step"], now.isoformat())
slug = "sales-intro-lumenfield"
stem = f"prep-{start:%Y-%m-%d-%H%M}-{slug}"
folder = pathlib.Path(P[2]["root"]) / "live" / f"{start:%Y-%m-%d}-{slug}"
put(folder / ".work" / (stem + ".sheet.json"), sheet)
put(folder / (stem + ".sheet.md"), D.render_md(sheet))
D.derive(sheet, str(folder / stem))
z = lambda x: x.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
put(sup / "upnext.json", [{"id": str(uuid.uuid4()).upper(), "target": "project:" + P[2]["slug"], "title": "Sales intro, Lumenfield", "audience": "external", "callType": "regular",
                           "publicCall": False, "hiringRole": "", "tipModel": "", "language": "en", "context": "", "folders": [], "useProjectFolder": True, "callDate": z(start), "callEnd": z(end),
                           "prepBase": str(folder / stem), "chosenPrep": str(folder / stem), "prepFailed": False}])
print("ready:", len(P), "projects, 4 past calls, 1 prepared call at", f"{start:%H:%M}")
