p = 'spikes/m0/livetips_m0/commitments.py'
s = open(p).read()


def rep(a, b):
    global s
    assert a in s, a[:70]
    s = s.replace(a, b)


rep('''    elif op == "drop":
        it["status"] = "dropped"''', '''    elif op == "drop":
        it["status"] = "dropped"
    elif op == "terms":         # PB-153: the after-call notes' terms of the agreement (the latest wins)
        it["terms"] = {k: str(e.get(k) or "") for k in TERM_KEYS}''')
rep('''NOT_DONE = dict(''', '''TERM_KEYS = ("kind", "condition", "due_date", "quote")    # PB-153: op terms, written by the after-call notes only
NOT_DONE = dict(''')
rep('''                      modality=modality, notion_page=""''', '''                      modality=modality, terms={}, notion_page=""''')
rep('''                (replaces or {}).get(str(a.get("from") or "")) or "", a.get("kind") or "", a.get("condition") or "")''',
    '''                (replaces or {}).get(str(a.get("from") or "")) or "")''')
rep('''            rec.add(a.get("what"), promiser(a), a.get("due"), a.get("t"), False, "", a.get("kind") or "",
                    a.get("condition") or "")''', '''            rec.add(a.get("what"), promiser(a), a.get("due"), a.get("t"), False)''')
rep('''    def add(self, text, owner: str, due, t, done: bool, replaces: str = "", kind: str = "", condition: str = "") -> None:''',
    '''    def add(self, text, owner: str, due, t, done: bool, replaces: str = "") -> None:''')
i = s.index("        # PB-149: the call picture's kind and (grounded) condition")
j = s.index("        if replaces:                    # 0.8.6")
s = s[:i] + s[j:]
rep('''from . import agreement as AG
''', '')
rep('''                 client: str = "", people: Optional[Dict[str, str]] = None) -> List[dict]:
    """0.12.2 (L4''', '''                 client: str = "", people: Optional[Dict[str, str]] = None,
                 terms: Optional[Dict[int, dict]] = None) -> List[dict]:
    """0.12.2 (L4''')
rep('''    joins it (link_events). Returns the events written."""
    from .callnotes import parse_meeting
    acts''', '''    joins it (link_events). PB-153: `terms` = {action number from 1: kind, condition, due_date, quote} from the same
    notes request (callnotes.take_terms, Agreement check on); each goes onto its item as op terms, only when it
    changed. Returns the events written."""
    from .callnotes import parse_meeting
    acts''')
rep('''    out: List[dict] = []
    for a in acts:
        tk = notes_task(a.get("text", ""))''', '''    out: List[dict] = []
    terms = terms or {}
    for n_act, a in enumerate(acts, 1):
        tk = notes_task(a.get("text", ""))''')
rep('''                twin["due"] = tk["due"][:40]
            continue
        n = len(rec.events)
        rec.add(what, owner, tk["due"], a.get("t"), False)
        for e in rec.events[n:]:
            if e.get("op") == "add":
                e["source"] = "notes"''', '''                twin["due"] = tk["due"][:40]
            out += _terms_event(twin, terms.get(n_act), rec.created)
            continue
        n = len(rec.events)
        rec.add(what, owner, tk["due"], a.get("t"), False)
        for e in rec.events[n:]:
            if e.get("op") == "add":
                e["source"] = "notes"
                out += _terms_event(dict(e), terms.get(n_act), rec.created)''')
rep('''def migrate_owners(''', '''def _terms_event(item: dict, t: Optional[dict], at: str) -> List[dict]:
    """PB-153: the op terms of one item, [] when there are none or the item already holds the same."""
    if not t:
        return []
    new = {k: str(t.get(k) or "") for k in TERM_KEYS}
    if not any(new[k] for k in ("kind", "condition", "due_date")) or (item.get("terms") or {}) == new:
        return []
    item["terms"] = new
    return [dict({"op": "terms", "id": item["id"], "at": at, "source": "notes"}, **new)]


def migrate_owners(''')
open(p, 'w').write(s)
print("ok")
