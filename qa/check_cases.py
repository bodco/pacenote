"""Checks the case lists in qa/cases: unique ids, known levels and suites, and that every named test file exists."""
import pathlib, re, sys

QA = pathlib.Path(__file__).resolve().parent
ROOT = QA.parent


def rows(f):
    head = None
    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        if not line.startswith("|"):
            head = None
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
        if head is None:
            head = cells
        elif not set("".join(cells)) <= set("-: "):
            yield n, head, cells


def check(folder=QA / "cases"):
    bad, seen = [], {}
    for f in sorted(folder.glob("*.md")):
        for n, head, cells in rows(f):
            at = f"{f.name}:{n}"
            if len(cells) != len(head):
                bad.append(f"{at}: {len(cells)} cells, the header has {len(head)}"); continue
            c = dict(zip(head, cells))
            cid = c.get("ID", "")
            if not re.fullmatch(r"(APP|PWA|CON)-[A-Z0-9]+-\d\d", cid):
                bad.append(f"{at}: bad id '{cid}'"); continue
            if cid in seen:
                bad.append(f"{at}: {cid} is already in {seen[cid]}")
            seen[cid] = at
            if c["Level"] not in ("auto", "run", "hand", "retired"):
                bad.append(f"{at}: {cid} level '{c['Level']}'")
            if c["Suite"] not in ("S", "R", "L"):
                bad.append(f"{at}: {cid} suite '{c['Suite']}'")
            if not c["Case"] or not c["Expected"]:
                bad.append(f"{at}: {cid} has an empty case or expected result")
            if "Where" in c and c["Where"] not in ("M", "W", "M W"):
                bad.append(f"{at}: {cid} where '{c['Where']}'")
            files = [x.strip().split("::")[0] for x in c.get("Check", "").split(",") if x.strip()]
            if c["Level"] == "auto" and not files:
                bad.append(f"{at}: {cid} is auto and names no test")
            for x in files:
                p = QA / x if x.startswith("ui/") else ROOT / x
                if not p.exists():
                    bad.append(f"{at}: {cid} names {x}, which does not exist")
    for s in sorted((QA / "ui").glob("*.py")):
        for cid in re.findall(r'R\.case\("([A-Z0-9-]+)"', s.read_text(encoding="utf-8")):
            if cid not in seen:
                bad.append(f"ui/{s.name}: runs {cid}, which is in no case list")
    return bad, len(seen)


if __name__ == "__main__":
    bad, n = check()
    print("\n".join(bad) or f"{n} cases, all in order")
    sys.exit(bool(bad))
