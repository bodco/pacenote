#!/usr/bin/env python3
"""PB-178 (spec section 9): the build check of the help cards behind Help > Ask about Pacenote.

    python3 tools/check_help_cards.py            # prints the problems, exit code 1 when there is any

Checks docs/help/cards.yaml against the settings catalog (SettingsSearch.swift), the headings of docs/<lang>/<file>.md
and the interface strings: known setting ids, live docs anchors, the card shape in both languages, the help.ask.* strings
in both languages and that the generated app/Sources/LiveTipsCore/HelpCatalog.swift is current. tools/gen_help_cards.py
calls it before it writes anything; tools/tests/test_help_cards.py runs it in the gate. CoreChecks (HelpCardsChecks.swift)
repeats the setting id and freshness checks against the compiled app.

The docs anchor rule (slugify, headings) lives here once. The engine's docs chunker (docs_ask.py) must give the same slugs:
the vectors in tools/tests/test_help_cards.py pin them.
"""
import difflib
import json
import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
LANGS = ("en", "uk")
CARDS_REL = "docs/help/cards.yaml"
SEARCH_REL = "app/Sources/LiveTipsCore/SettingsSearch.swift"
CATALOG_REL = "app/Sources/LiveTipsCore/HelpCatalog.swift"
I18N_REL = "app/Resources/i18n"

TOPICS = ("tips", "prep", "recording", "transcription", "notion", "hubspot", "ai", "privacy", "account", "calendar",
          "general", "other")
NEEDS = ("ai", "mac", "windows", "account", "notion", "hubspot", "google")
STATUSES = ("stub", "reviewed")
TEXT_FIELDS = ("what", "toggle", "where", "limits")
LANG_FIELDS = ("title", "words") + TEXT_FIELDS
MAX_LEN = 320
MAX_REFS = 3
MAX_CHIPS = 6
ID_RE = re.compile(r"^[a-z0-9_]{1,40}$")
EM_DASH = chr(0x2014)
# Ukrainian first names never appear in examples (CLAUDE.md, rule 5). rules/help.yaml (the engine task) may add more
# under `names:`; this list is the floor.
UA_NAMES = ("Oleksandr", "Oleksii", "Olena", "Andrii", "Dmytro", "Iryna", "Mykola", "Taras", "Bohdan", "Yulia", "Oksana",
            "Serhii", "Volodymyr", "Nataliia", "Kateryna", "Maksym", "Vasyl", "Yaroslav", "Viktoriia", "Halyna",
            "Олександр", "Олексій", "Олена", "Андрій", "Дмитро", "Ірина", "Микола", "Тарас", "Богдан", "Юлія", "Оксана",
            "Сергій", "Володимир", "Наталія", "Катерина", "Максим", "Василь", "Ярослав", "Вікторія", "Галина")
# No code, file names, YAML keys or markdown in the four shown lines (spec 3.1, 5).
RAW_RE = re.compile(r"`|\*\*|\]\(|^#|\.(?:ya?ml|json|md|py|swift)\b|~/|/Users/|\b[a-z]+_[a-z_]+\b")
FENCE = "```"
SETTINGS_WORD = {"en": "Settings", "uk": "Налаштування"}   # the window title, as the where lines start
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


# ---- docs anchors (spec 3.3) ----

def slugify(heading: str) -> str:
    """GitHub's heading anchor without the duplicate counter: lower case, drop everything but letters, digits, spaces,
    hyphens and underscores, spaces to hyphens. Cyrillic letters stay."""
    s = heading.strip().lower().replace("`", "")
    s = re.sub(r"[^\w\- ]", "", s, flags=re.UNICODE)
    return s.replace(" ", "-")


def headings(markdown: str) -> list:
    """Every heading outside code fences, in order: {level, text, slug}, with GitHub's -1, -2 counter for repeats."""
    seen, out, fence = {}, [], False
    for line in markdown.replace("\r\n", "\n").split("\n"):
        if line.lstrip(" ").startswith(FENCE):
            fence = not fence
            continue
        m = None if fence else HEADING_RE.match(line)
        if not m:
            continue
        text = m.group(2)
        base = slugify(text)
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append({"level": len(m.group(1)), "text": text.replace("`", ""), "slug": base if n == 0 else f"{base}-{n}"})
    return out


# ---- inputs ----

def read(root: pathlib.Path, rel: str) -> str:
    p = root / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def load_cards(root: pathlib.Path) -> list:
    data = yaml.safe_load(read(root, CARDS_REL)) or []
    if not isinstance(data, list):
        raise ValueError(f"{CARDS_REL} must be a list of cards")
    return data


def setting_entries(root: pathlib.Path) -> list:
    """The SettingsSearch entries by regex over the .init("id", "pane", ... lines (the Swift file stays the master):
    {id, pane, advanced, integration, title_key}."""
    out = []
    for line in read(root, SEARCH_REL).splitlines():
        m = re.search(r'\.init\("([^"]+)",\s*"([^"]+)"(.*)$', line)
        if not m:
            continue
        rest = m.group(3)
        integ = re.search(r'integration:\s*"([^"]+)"', rest)
        title = re.search(r'title:\s*"([^"]+)"', rest)
        words = re.search(r'words:\s*"([^"]*)"', rest)
        out.append({"id": m.group(1), "pane": m.group(2), "advanced": "adv(" in rest,
                    "integration": integ.group(1) if integ else None, "title_key": title.group(1) if title else "",
                    "words": words.group(1) if words else ""})
    return out


def strings(root: pathlib.Path, lang: str) -> dict:
    raw = read(root, f"{I18N_REL}/{lang}.json")
    return json.loads(raw) if raw else {}


def docs_headings(root: pathlib.Path, file: str) -> dict:
    return {lang: headings(read(root, f"docs/{lang}/{file}.md")) for lang in LANGS}


def card_files(cards: list) -> set:
    files = {"live-tips"}
    for c in cards:
        for d in c.get("docs") or []:
            if isinstance(d, dict) and isinstance(d.get("file"), str):
                files.add(d["file"])
    return files


# ---- checks ----

def check_docs_pair(file: str, hs: dict) -> list:
    """The EN and UK files keep the same headings in the same order (levels 1 to 6 outside fences), so a card's English
    slug finds its Ukrainian heading by position."""
    en, uk = hs["en"], hs["uk"]
    if not en:
        return [f"docs/en/{file}.md: no headings (missing file?)"]
    for i, (a, b) in enumerate(zip(en, uk)):
        if a["level"] != b["level"]:
            return [f"docs/{file}.md: heading {i + 1} is level {a['level']} in EN ({a['text']}) and level {b['level']} "
                    f"in UK ({b['text']})"]
    if len(en) != len(uk):
        n = min(len(en), len(uk))
        extra = (en if len(en) > n else uk)[n]
        return [f"docs/{file}.md: EN has {len(en)} headings, UK has {len(uk)}; first unmatched: {extra['text']}"]
    return []


def check_card_shape(c, i: int, names: tuple) -> list:
    errs = []
    if not isinstance(c, dict):
        return [f"card #{i + 1}: not a mapping"]
    cid = c.get("id")
    label = f"card {cid}" if isinstance(cid, str) else f"card #{i + 1}"
    if not isinstance(cid, str) or not ID_RE.match(cid):
        errs.append(f"{label}: id must match ^[a-z0-9_]{{1,40}}$")
    if c.get("topic") not in TOPICS:
        errs.append(f"{label}: topic {c.get('topic')!r} is not one of {', '.join(TOPICS)}")
    status = c.get("status")
    if status not in STATUSES:
        errs.append(f"{label}: status must be stub or reviewed")
    for key in ("settings", "docs"):
        v = c.get(key)
        if not isinstance(v, list):
            errs.append(f"{label}: {key} must be a list")
        elif len(v) > MAX_REFS:
            errs.append(f"{label}: {key} has {len(v)} entries, at most {MAX_REFS}")
    for d in c.get("docs") or []:
        if not (isinstance(d, dict) and isinstance(d.get("slug"), str) and isinstance(d.get("file"), str)):
            errs.append(f"{label}: a docs entry needs slug and file")
    needs = c.get("needs", [])
    if not isinstance(needs, list) or any(n not in NEEDS for n in needs):
        errs.append(f"{label}: needs values must come from {', '.join(NEEDS)}")
    chip = c.get("chip")
    if chip is not None and (not isinstance(chip, int) or isinstance(chip, bool) or not 1 <= chip <= MAX_CHIPS):
        errs.append(f"{label}: chip must be a number from 1 to {MAX_CHIPS}")
    if status == "stub":
        if chip is not None:
            errs.append(f"{label}: a stub is never shown, so it cannot be a first-view chip")
        return errs
    for f in LANG_FIELDS:
        v = c.get(f)
        for lang in LANGS:
            t = v.get(lang) if isinstance(v, dict) else None
            if not isinstance(t, str) or not t.strip():
                errs.append(f"{label}: {f}.{lang} is empty")
                continue
            if len(t) > MAX_LEN:
                errs.append(f"{label}: {f}.{lang} has {len(t)} characters, at most {MAX_LEN}")
            if EM_DASH in t:
                errs.append(f"{label}: {f}.{lang} has an em dash")
            for name in names:
                if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", t, flags=re.IGNORECASE):
                    errs.append(f"{label}: {f}.{lang} uses the name {name} (example names are American: Mike, Emily)")
            if f in TEXT_FIELDS:
                if RAW_RE.search(t):
                    errs.append(f"{label}: {f}.{lang} has code, a file name or markdown")
                title = (c.get("title") or {}).get(lang) if isinstance(c.get("title"), dict) else None
                if isinstance(title, str) and title.strip() and t.lower().startswith(title.strip().lower()):
                    errs.append(f"{label}: {f}.{lang} starts with the card title")
    return errs


def check(root: pathlib.Path = ROOT, freshness: bool = True) -> list:
    """All problems of spec section 9, as lines. Empty = green."""
    root = pathlib.Path(root)
    try:
        cards = load_cards(root)
    except (ValueError, yaml.YAMLError) as e:
        return [f"{CARDS_REL}: {e}"]
    if not cards:
        return [f"{CARDS_REL}: no cards"]
    errs = []
    names = UA_NAMES + tuple(n for n in ((yaml.safe_load(read(root, "rules/help.yaml")) or {}).get("names") or [])
                             if isinstance(n, str))

    # 3. shape, ids unique, chips
    ids = []
    for i, c in enumerate(cards):
        errs += check_card_shape(c, i, names)
        if isinstance(c, dict):
            ids.append(c.get("id"))
    for dup in sorted({x for x in ids if isinstance(x, str) and ids.count(x) > 1}):
        errs.append(f"card {dup}: id is used twice")
    chips = [c.get("chip") for c in cards if isinstance(c, dict) and c.get("chip") is not None]
    if len(chips) != len(set(chips)):
        errs.append("chips: two cards share a chip number")

    # 1. setting ids
    known = {e["id"] for e in setting_entries(root)}
    if not known:
        errs.append(f"{SEARCH_REL}: no entries found")
    for c in cards:
        if not isinstance(c, dict):
            continue
        for sid in c.get("settings") or []:
            if sid not in known:
                errs.append(f"card {c.get('id')}: unknown setting id {sid}")

    # 2. docs anchors, and the EN/UK heading pairs of every docs file a card names
    for file in sorted(card_files(cards)):
        hs = docs_headings(root, file)
        errs += check_docs_pair(file, hs)
        slugs = [h["slug"] for h in hs["en"]]
        for c in cards:
            if not isinstance(c, dict):
                continue
            for d in c.get("docs") or []:
                if isinstance(d, dict) and d.get("file") == file and d.get("slug") not in slugs:
                    near = difflib.get_close_matches(str(d.get("slug")), slugs, n=1)
                    errs.append(f"card {c.get('id')}: dead docs anchor {d.get('slug')} "
                                f"(nearest: {near[0] if near else 'none'})")

    # where: a card with settings points at Settings > <a real pane>
    for lang in LANGS:
        s = strings(root, lang)
        prefix = SETTINGS_WORD[lang] + " > "
        panes = [v for k, v in s.items() if k.startswith("settings.tab.")]
        for c in cards:
            if not isinstance(c, dict) or c.get("status") != "reviewed" or not c.get("settings"):
                continue
            w = (c.get("where") or {}).get(lang, "") if isinstance(c.get("where"), dict) else ""
            if not (w.startswith(prefix) and any(w[len(prefix):].startswith(p) for p in panes)):
                errs.append(f"card {c.get('id')}: where.{lang} does not start with {SETTINGS_WORD[lang]} and a pane: {w}")

    # 4. strings: every help.ask.* key in both languages
    keys = {lang: {k for k in strings(root, lang) if k.startswith("help.ask.")} for lang in LANGS}
    for k in sorted(keys["en"] ^ keys["uk"]):
        errs.append(f"strings: {k} exists in one language only")

    # 5. the generated catalog is current
    if freshness and not errs:
        here = str(pathlib.Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import gen_help_cards  # noqa: PLC0415 (gen_help_cards imports this module)
        want = gen_help_cards.render(root)
        if read(root, CATALOG_REL) != want:
            errs.append(f"{CATALOG_REL} is older than its inputs: run python3 tools/gen_help_cards.py")
    return errs


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    errs = check(pathlib.Path(a.root))
    for e in errs:
        print(e)
    print("help cards: OK" if not errs else f"help cards: {len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    sys.exit(main())
