"""HubSpot for the Windows client (parity F4), in the core, so Windows and later the server share one copy.

A port of the Mac's LiveTipsCore/CRM.swift (HubSpotConnector, CRMSnapshot, CRMUpdatePlan, CRMCallLog), CRMPicker and
the parts of CRMSync the call page needs, by rules/crm.yaml: nothing is written to HubSpot without the PM's click and a
review of the rows; one line where the action was, never a modal.

- Connection: a HubSpot Service key ("Authorization: Bearer <key>"), checked with account-info (the portal id).
- Link of a call (<stem>.crm.json, no secret): the participants' emails find contacts, their domains the company
  (never a free-mail or the PM's own domain), the company's open deal updated last is the deal; or the PM picks a
  contact (search by name, email or company) when none matched (PB-175). The portal id is kept: no write when the
  key now belongs to another portal.
- Snapshot <stem>.crm.md: company, deal (stage by name, amount, close date, owner, next step), contacts, the last 10
  activities, open tasks, the time it was taken; read by the brief and kept for offline use.
- Update HubSpot: the rows (a note on the deal, the company and the contacts; the Call engagement keyed by
  hs_call_external_id = pacenote:<call id>; the deal's next step; a follow-up task), from the call's notes as written
  (TL;DR, Recap, Decisions, Action items), never transcript text unless "Attach the transcript" is ticked for the
  note. Each write is a line of <stem>.crm-log.json (time, object, action, HubSpot id, portal, old values); Undo takes
  back the latest apply within 24 hours (the note and task deleted, the deal's fields and an updated Call put back).

The key comes on stdin ({"key": ...}) from the shell (Credential Manager <credentialTarget>/hubspot) and is never
written, printed or logged; sheetcall.prepare gets it in PN_HUBSPOT for that child only.

    python -m livetips_m0.hubspot test   stdin {"key"}                                -> {"ok", "portal", "portal_id", "user"}
    python -m livetips_m0.hubspot search --q <text>   stdin {"key"}                   -> {"ok", "contacts": [...]}
    python -m livetips_m0.hubspot link   --md <transcript> [--emails a,b] [--contact <id>] [--deal <id>|--no-deal]
    python -m livetips_m0.hubspot view   --md <transcript>                            (no key needed)
    python -m livetips_m0.hubspot plan   --md <transcript> [--follow-up <text>] [--due YYYY-MM-DD]
    python -m livetips_m0.hubspot apply  --md <transcript> --rows note,call,deal,task [--transcript] [--follow-up ...]
    python -m livetips_m0.hubspot undo   --md <transcript>
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import call_layout, callinfo
from .gdrive import _http, _json

BASE = "https://api.hubapi.com"
FREE_MAIL = {"gmail.com", "outlook.com", "icloud.com", "yahoo.com", "hotmail.com"}
CONNECTED = "f240bbac-87c9-4f6e" + "-bf70-924b57d47db7"     # HubSpot's built-in outcome Connected, same in every portal
NOTE_ASSOC = {"deals": 214, "companies": 190, "contacts": 202}
TASK_ASSOC = {"deals": 216, "companies": 192, "contacts": 204}
CALL_ASSOC = {"deals": 206, "companies": 182, "contacts": 194}
DEAL_PROPS = ["dealname", "dealstage", "amount", "closedate", "hubspot_owner_id", "hs_next_step",
              "hs_lastmodifieddate", "hs_is_closed", "pipeline"]
UNDO_S = 24 * 3600
SCOPES = ["crm.objects.companies.read", "crm.objects.companies.write", "crm.objects.contacts.read",
          "crm.objects.contacts.write", "crm.objects.deals.read", "crm.objects.deals.write", "crm.objects.owners.read",
          "crm.schemas.companies.read", "crm.schemas.contacts.read", "crm.schemas.deals.read"]

Http = Callable[[str, str, Dict[str, str], Optional[bytes]], Tuple[int, Dict[str, str], bytes]]


class CRMError(Exception):
    def __init__(self, code: int, message: str, scope: str = ""):
        super().__init__(message)
        self.code, self.message, self.scope = code, message, scope


def _p(o: dict, k: str) -> str:
    v = (o.get("properties") or {}).get(k)
    return "" if v is None else str(v)


def _now_iso(t: Optional[float] = None) -> str:
    return dt.datetime.fromtimestamp(t if t is not None else time.time(), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class HubSpot:
    """HubSpotConnector: v3 objects and search, associations v4; 429 waits (Retry-After or 1, 2, 4 s), three times."""

    def __init__(self, key: str, http: Http = _http, sleep: Callable[[float], None] = time.sleep, owner_id: str = ""):
        self.key, self.http, self.sleep, self.owner_id = key, http, sleep, owner_id

    def call(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        wait = 1.0
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": "Bearer " + self.key, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(4):
            code, h, raw = self.http(method, BASE + path, headers, data)
            if code == 429 and attempt < 3:
                try:
                    self.sleep(float(h.get("retry-after") or wait))
                except ValueError:
                    self.sleep(wait)
                wait *= 2
                continue
            obj = _json(raw)
            if 200 <= code < 300:
                return obj
            if code == 0:
                raise CRMError(0, "HubSpot could not be reached. Check the internet connection.")
            msg = str(obj.get("message") or f"HTTP {code}")
            if code == 401:
                raise CRMError(401, "HubSpot did not accept the key (401). Check the service key.")
            m = re.search(r"crm\.[a-z._]+", msg) if code == 403 else None
            if m:
                raise CRMError(403, f"HubSpot needs the scope {m.group(0)} on the key (403).", m.group(0))
            raise CRMError(code, msg[:300])
        raise CRMError(429, "HubSpot is busy (429); try again in a minute.")

    def owned(self, props: dict) -> dict:
        return {**props, "hubspot_owner_id": self.owner_id} if self.owner_id else props

    # ---- read

    def test_connection(self) -> dict:
        info = self.call("GET", "/account-info/v3/details")
        pid = str(info.get("portalId") or "")
        region = f" ({info['dataHostingLocation']})" if info.get("dataHostingLocation") else ""
        portal = info.get("companyName") or f"HubSpot {pid}{region}"
        try:
            o = (self.call("GET", "/crm/v3/owners?limit=1").get("results") or [{}])[0]
        except CRMError:
            o = {}
        user = " ".join(x for x in (o.get("firstName"), o.get("lastName")) if x)
        return {"portal": portal, "portal_id": pid, "user": user, "user_email": o.get("email") or ""}

    def portal_id(self) -> str:
        return str(self.call("GET", "/account-info/v3/details").get("portalId") or "")

    def find_company(self, domain: str = "", name: str = "") -> Optional[dict]:
        def search(prop, v):
            r = self.call("POST", "/crm/v3/objects/companies/search", {
                "filterGroups": [{"filters": [{"propertyName": prop, "operator": "EQ", "value": v}]}],
                "properties": ["name", "domain"], "limit": 1})
            c = (r.get("results") or [None])[0]
            return {"id": str(c["id"]), "name": _p(c, "name"), "domain": _p(c, "domain")} if c and c.get("id") else None
        if domain:
            c = search("domain", domain)
            if c:
                return c
        return search("name", name) if name else None

    @staticmethod
    def _contact(c: dict) -> dict:
        return {"id": str(c["id"]), "name": " ".join(x for x in (_p(c, "firstname"), _p(c, "lastname")) if x),
                "email": _p(c, "email"), "role": _p(c, "jobtitle"), "company": _p(c, "company")}

    def find_contacts(self, emails: List[str]) -> List[dict]:
        if not emails:
            return []
        r = self.call("POST", "/crm/v3/objects/contacts/search", {
            "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": e}]} for e in emails[:5]],
            "properties": ["firstname", "lastname", "email", "jobtitle", "company"], "limit": 20})
        return [self._contact(c) for c in r.get("results") or [] if c.get("id")]

    def search_contacts(self, q: str, limit: int = 10) -> List[dict]:
        """CRMPicker: HubSpot's own contact search (name, email, company) for a call no contact matched."""
        q = (q or "").strip()[:100]
        if len(q) < 2:
            return []
        r = self.call("POST", "/crm/v3/objects/contacts/search", {
            "query": q, "properties": ["firstname", "lastname", "email", "jobtitle", "company"], "limit": limit})
        return [self._contact(c) for c in r.get("results") or [] if c.get("id")]

    def pipelines(self) -> Dict[str, str]:
        m = {}
        for p in self.call("GET", "/crm/v3/pipelines/deals").get("results") or []:
            for s in p.get("stages") or []:
                if s.get("id"):
                    m[s["id"]] = s.get("label") or s["id"]
        return m

    @staticmethod
    def _deal(d: dict, stages: Dict[str, str]) -> Optional[dict]:
        if not d.get("id"):
            return None
        st = _p(d, "dealstage")
        return {"id": str(d["id"]), "name": _p(d, "dealname"), "stage": st, "stage_name": stages.get(st, st),
                "amount": _p(d, "amount"), "close_date": _p(d, "closedate")[:10], "owner": _p(d, "hubspot_owner_id"),
                "next_step": _p(d, "hs_next_step"), "updated": _p(d, "hs_lastmodifieddate"),
                "open": _p(d, "hs_is_closed") != "true", "pipeline": _p(d, "pipeline")}

    def _assoc(self, kind: str, oid: str, to: str, limit: int = 50) -> List[str]:
        a = self.call("GET", f"/crm/v4/objects/{kind}/{oid}/associations/{to}?limit={limit}")
        return [str(r["toObjectId"]) for r in a.get("results") or [] if r.get("toObjectId") is not None]

    def deals(self, company_id: str) -> List[dict]:
        ids = self._assoc("companies", company_id, "deals")
        if not ids:
            return []
        r = self.call("POST", "/crm/v3/objects/deals/batch/read", {"properties": DEAL_PROPS, "inputs": [{"id": i} for i in ids]})
        try:
            stages = self.pipelines()
        except CRMError:
            stages = {}
        out = [x for x in (self._deal(d, stages) for d in r.get("results") or []) if x]
        return sorted(out, key=lambda d: d["updated"], reverse=True)

    def deal(self, deal_id: str) -> Optional[dict]:
        d = self.call("GET", f"/crm/v3/objects/deals/{deal_id}?properties=" + ",".join(DEAL_PROPS))
        try:
            stages = self.pipelines()
        except CRMError:
            stages = {}
        return self._deal(d, stages)

    def company_of(self, contact_id: str) -> Optional[dict]:
        ids = self._assoc("contacts", contact_id, "companies", 1)
        if not ids:
            return None
        c = self.call("GET", f"/crm/v3/objects/companies/{ids[0]}?properties=name,domain")
        return {"id": str(c.get("id") or ids[0]), "name": _p(c, "name"), "domain": _p(c, "domain")}

    def recent_activity(self, refs: List[Tuple[str, str]], limit: int = 10) -> List[dict]:
        out = []
        kinds = [("notes", ["hs_note_body", "hs_timestamp"]), ("meetings", ["hs_meeting_title", "hs_timestamp"]),
                 ("emails", ["hs_email_subject", "hs_timestamp"]), ("tasks", ["hs_task_subject", "hs_timestamp", "hs_task_status"])]
        for typ, oid in refs[:3]:
            for kind, props in kinds:
                try:
                    ids = self._assoc(typ, oid, kind, 10)
                    if not ids:
                        continue
                    r = self.call("POST", f"/crm/v3/objects/{kind}/batch/read", {"properties": props, "inputs": [{"id": i} for i in ids]})
                except CRMError:
                    continue
                for o in r.get("results") or []:
                    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _p(o, props[0]))).strip()
                    out.append({"kind": kind[:-1], "when": _p(o, "hs_timestamp")[:10], "text": text[:160],
                                "done": kind != "tasks" or _p(o, "hs_task_status") == "COMPLETED"})
        seen, res = set(), []
        for a in sorted(out, key=lambda a: a["when"], reverse=True):
            k = a["kind"] + a["text"]
            if k not in seen:
                seen.add(k)
                res.append(a)
        return res[:limit]

    # ---- write (only after the PM's click)

    def create_note(self, text: str, refs: List[Tuple[str, str]]) -> dict:
        return self.call("POST", "/crm/v3/objects/notes", {
            "properties": self.owned({"hs_note_body": text, "hs_timestamp": _now_iso()}),
            "associations": [{"to": {"id": i}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": NOTE_ASSOC[t]}]}
                             for t, i in refs if t in NOTE_ASSOC]})

    def create_task(self, subject: str, due: Optional[str], refs: List[Tuple[str, str]]) -> dict:
        when = (due + "T09:00:00Z") if due else _now_iso(time.time() + 86400)
        return self.call("POST", "/crm/v3/objects/tasks", {
            "properties": self.owned({"hs_task_subject": subject[:250], "hs_task_status": "NOT_STARTED", "hs_timestamp": when}),
            "associations": [{"to": {"id": i}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": TASK_ASSOC[t]}]}
                             for t, i in refs if t in TASK_ASSOC]})

    def update_deal(self, deal_id: str, fields: Dict[str, str]) -> Dict[str, str]:
        if not fields:
            return {}
        before = self.call("GET", f"/crm/v3/objects/deals/{deal_id}?properties=" + ",".join(sorted(fields)))
        old = {k: _p(before, k) for k in fields}
        self.call("PATCH", f"/crm/v3/objects/deals/{deal_id}", {"properties": fields})
        return old

    def delete(self, typ: str, oid: str) -> None:
        self.call("DELETE", f"/crm/v3/objects/{typ}/{oid}")

    def find_call(self, key: str) -> Optional[str]:
        r = self.call("POST", "/crm/v3/objects/calls/search", {
            "filterGroups": [{"filters": [{"propertyName": "hs_call_external_id", "operator": "EQ", "value": "pacenote:" + key}]}],
            "properties": ["hs_call_external_id"], "limit": 1})
        c = (r.get("results") or [None])[0]
        return str(c["id"]) if c and c.get("id") else None

    def read_call(self, cid: str, keys: List[str]) -> Dict[str, str]:
        r = self.call("GET", f"/crm/v3/objects/calls/{cid}?properties=" + ",".join(sorted(keys)))
        return {k: _p(r, k) for k in keys}

    def upsert_call(self, props: dict, key: str, known: str, refs: List[Tuple[str, str]]) -> dict:
        """The known id first, then the Pacenote call id in HubSpot, else a new Call; old values for Undo."""
        cid, old = known, {}
        if cid:
            try:
                old = self.read_call(cid, list(props))
            except CRMError as e:
                if e.code != 404:
                    raise
                cid = ""
        if not cid:
            found = self.find_call(key)
            if found:
                cid, old = found, self.read_call(found, list(props))
        refs = [(t, i) for t, i in refs if t in CALL_ASSOC]
        if not cid:
            try:
                r = self.call("POST", "/crm/v3/objects/calls", {"properties": self.owned(props), "associations": [
                    {"to": {"id": i}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": CALL_ASSOC[t]}]}
                    for t, i in refs]})
                return {"id": str(r.get("id") or ""), "created": True, "old": {}}
            except CRMError as e:
                if 400 <= e.code < 500:
                    raise
                for i, wait in enumerate((0, 2, 4)):          # HubSpot may have made it anyway; search lags a little
                    if i:
                        self.sleep(wait)
                    try:
                        found = self.find_call(key)
                    except CRMError:
                        found = None
                    if found:
                        return {"id": found, "created": True, "old": {}}
                raise
        for t, i in refs:
            self.call("PUT", f"/crm/v4/objects/calls/{cid}/associations/default/{t}/{i}")
        self.call("PATCH", f"/crm/v3/objects/calls/{cid}", {"properties": self.owned(props)})
        return {"id": cid, "created": False, "old": old}


# ---------------------------------------------------------------- pure parts

def client_domains(emails: List[str], own: set) -> List[str]:
    """CRMSnapshot.clientDomains: the participants' domains outside the PM's own and the free-mail ones."""
    out = []
    for e in emails:
        if "@" not in e:
            continue
        d = e.rsplit("@", 1)[1].lower().strip()
        if d in own or d in FREE_MAIL or d in out:
            continue
        out.append(d)
    return out


def snapshot(provider: str, company: Optional[dict], deal: Optional[dict], contacts: List[dict], activity: List[dict],
             taken: float, owner_name: Callable[[str], str] = lambda x: x) -> str:
    """CRMSnapshot.render: <stem>.crm.md."""
    s = f"# From CRM ({provider})\n\n- Taken: {dt.datetime.fromtimestamp(taken).astimezone().isoformat(timespec='seconds')}\n"
    if company:
        s += f"- Company: {company['name']}" + (f" ({company['domain']})" if company.get("domain") else "") + "\n"
    if deal:
        s += f"\n## Deal: {deal['name']}\n\n- Stage: {deal.get('stage_name') or deal.get('stage')}\n"
        for k, label in (("amount", "Amount"), ("close_date", "Close date"), ("owner", "Owner"), ("next_step", "Next step")):
            if deal.get(k):
                s += f"- {label}: {owner_name(deal[k]) if k == 'owner' else deal[k]}\n"
    else:
        s += "\n## Deal: none linked\n"
    if contacts:
        s += "\n## Contacts\n\n" + "\n".join(
            f"- {c.get('name') or c.get('email')}" + (f", {c['role']}" if c.get("role") else "") + f" <{c.get('email', '')}>"
            for c in contacts) + "\n"
    acts = [a for a in activity if a.get("done")][:10]
    tasks = [a for a in activity if not a.get("done")]
    if acts:
        s += "\n## Recent activity\n\n" + "\n".join(f"- {a['when']} {a['kind']}: {a['text']}" for a in acts) + "\n"
    if tasks:
        s += "\n## Open tasks\n\n" + "\n".join(f"- {a['when']} {a['text']}" for a in tasks) + "\n"
    return s


def _plain(s: str) -> str:
    return re.sub(r"\*\*|__", "", s or "").strip()


def notes_parts(notes: str) -> dict:
    """The call's notes as written (### TL;DR, Recap, Decisions, Action items), times and owners' bold kept as text."""
    parts, cur = {}, None
    for line in (notes or "").splitlines():
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            cur = m.group(1).strip().lower()
            parts.setdefault(cur, [])
            continue
        if cur is not None and line.strip():
            parts[cur].append(line.strip())

    def items(k):
        out = []
        for x in parts.get(k, []):
            x = re.sub(r"^(\d+\.|[-*])\s+", "", x)
            x = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", x)
            if x:
                out.append(_plain(x))
        return out
    tldr = " ".join(parts.get("tl;dr", []))
    return {"tldr": _plain(tldr), "recap": items("recap"), "decisions": items("decisions"), "actions": items("action items")}


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def call_body(summary: List[str], next_steps: List[str], participants: List[str], link: str, key: str) -> str:
    """CRMCallLog.body: summary and next steps as edited; never transcript text."""
    b = ""
    if participants:
        b += "<p><b>Participants</b>: " + ", ".join(esc(p) for p in participants) + "</p>"
    for h, xs in (("Summary", summary), ("Next steps", next_steps)):
        if xs:
            b += f"<p><b>{h}</b></p><ul>" + "".join(f"<li>{esc(x)}</li>" for x in xs) + "</ul>"
    if link:
        b += f'<p>Call page: <a href="{esc(link)}">{esc(link)}</a></p>'
    return b + f"<p>Pacenote call id: {esc(key)}</p>"


def call_props(key: str, title: str, start: float, duration_ms: int, body: str) -> dict:
    return {"hs_timestamp": _now_iso(start), "hs_call_title": title, "hs_call_body": body,
            "hs_call_duration": str(max(0, int(duration_ms))), "hs_call_direction": "OUTBOUND", "hs_call_status": "COMPLETED",
            "hs_call_disposition": CONNECTED, "hs_call_external_id": "pacenote:" + key}


def note_html(title: str, date: str, summary: List[str], decisions: List[str], next_steps: List[str],
              transcript: Optional[str] = None) -> str:
    """CRMUpdatePlan.build's note: the call page's parts; the transcript only when ticked."""
    n = f"<p><b>{esc(title)}</b> · {esc(date)}</p>"
    for h, xs in (("Summary", summary), ("Decisions", decisions), ("Next steps", next_steps)):
        if xs:
            n += f"<p><b>{h}</b></p><ul>" + "".join(f"<li>{esc(x)}</li>" for x in xs) + "</ul>"
    if transcript:
        n += "<p><b>Transcript</b></p><pre>" + esc(transcript[:60000]) + "</pre>"
    return n


# ---------------------------------------------------------------- the call's files

def link_path(md) -> Path:
    return call_layout.sidecar_of(md, ".crm.json")


def snap_path(md) -> Path:
    return call_layout.sidecar_of(md, ".crm.md")


def log_path(md) -> Path:
    return call_layout.sidecar_of(md, ".crm-log.json")


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, o) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def call_key(md) -> str:
    """The Pacenote call id kept with the call (CRMCallKey.ensure): the transcript's name without .md."""
    return Path(md).name[:-3] if Path(md).name.endswith(".md") else Path(md).name


def notes_of(md) -> str:
    p = call_layout.sidecar_of(md, ".notes.md")
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def _start_ts(md) -> float:
    s = (callinfo.header(Path(md)).get("start") or "").strip()
    try:
        return dt.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        try:
            return Path(md).stat().st_mtime
        except OSError:
            return time.time()


def _duration_ms(md) -> int:
    """The time of the last transcript line ("HH:MM:SS" from the call's start)."""
    best = 0
    for x in callinfo.lines(Path(md), max_chars=10 ** 9):
        m = re.fullmatch(r"(\d+):(\d{2}):(\d{2})", str(x.get("t") or ""))
        if m:
            best = max(best, int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)))
    return best * 1000


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def emails_of(md) -> List[str]:
    """The participants' emails a call keeps: its transcript head, notes, adopted Meeting Sheet and snapshot."""
    out: List[str] = []
    files = [Path(md)] + [call_layout.sidecar_of(md, s) for s in (".notes.md", ".sheet.json", ".crm.md")]
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")[:400_000]
        except OSError:
            continue
        for e in EMAIL_RE.findall(text):
            e = e.lower().rstrip(".")
            if e not in out:
                out.append(e)
    return out[:30]


def link(md, hs: HubSpot, emails: List[str] = (), own: set = frozenset(), contact: str = "", deal: str = "",
         no_deal: bool = False, now: Optional[float] = None) -> dict:
    """The call's link and snapshot: picked contact, or the participants' emails; the company's open deal updated last."""
    old = _read(link_path(md), {})
    pid = hs.portal_id()
    contacts: List[dict] = []
    if contact:
        r = hs.call("GET", f"/crm/v3/objects/contacts/{contact}?properties=firstname,lastname,email,jobtitle,company")
        contacts = [HubSpot._contact({**r, "id": r.get("id") or contact})]
    elif emails:
        contacts = hs.find_contacts([e.lower() for e in emails if "@" in e])
    company = None
    for d in client_domains([c["email"] for c in contacts] + list(emails), set(own)):
        company = hs.find_company(domain=d)
        if company:
            break
    if not company and contacts:
        company = hs.company_of(contacts[0]["id"])
    the_deal = None
    if deal:
        the_deal = hs.deal(deal)
    elif not no_deal and company:
        the_deal = next((d for d in hs.deals(company["id"]) if d["open"]), None)
    refs = [("companies", company["id"])] if company else []
    refs += [("contacts", c["id"]) for c in contacts]
    if the_deal:
        refs.insert(0, ("deals", the_deal["id"]))
    acts = hs.recent_activity(refs, 10) if refs else []
    taken = now or time.time()
    snap_path(md).parent.mkdir(parents=True, exist_ok=True)
    with open(snap_path(md), "w", encoding="utf-8", newline="") as f:
        f.write(snapshot("HubSpot", company, the_deal, contacts, acts, taken))
    rec = {"provider": "hubspot", "portalId": pid, "companyId": (company or {}).get("id", ""),
           "companyName": (company or {}).get("name", ""), "dealId": (the_deal or {}).get("id", ""),
           "dealName": (the_deal or {}).get("name", ""), "contactIds": [c["id"] for c in contacts],
           "contacts": [{"id": c["id"], "name": c["name"], "email": c["email"]} for c in contacts],
           "callId": old.get("callId", "") if old.get("portalId") == pid else "", "linkedAt": taken}
    _write(link_path(md), rec)
    return {"ok": True, "link": rec, "matched": bool(contacts)}


def view(md, now: Optional[float] = None) -> dict:
    rec = _read(link_path(md), None)
    log = _read(log_path(md), [])
    last = log[-1] if log else None
    can_undo = bool(last and not last.get("undone") and (now or time.time()) - last.get("at", 0) < UNDO_S)
    return {"ok": True, "linked": bool(rec), "link": rec, "snapshot": snap_path(md).is_file(), "log": log[-20:],
            "can_undo": can_undo}


def plan(md, follow_up: str = "", due: str = "") -> dict:
    """The review rows of Update HubSpot (CRMUpdatePlan.build) from the call's notes as written."""
    rec = _read(link_path(md), None)
    if not rec:
        return {"ok": False, "error": "not_linked"}
    n = notes_parts(notes_of(md))
    summary = ([n["tldr"]] if n["tldr"] else []) + n["recap"]
    steps = n["actions"]
    head = callinfo.header(Path(md))
    rows = [{"id": "note", "on": True, "detail": ", ".join(x for x in (rec.get("dealName"), rec.get("companyName")) if x)
             or ", ".join(c["name"] or c["email"] for c in rec.get("contacts") or [])},
            {"id": "call", "on": True, "detail": head["title"]}]
    if rec.get("dealId") and steps:
        rows.append({"id": "deal", "on": True, "detail": "hs_next_step"})
    task = follow_up.strip() or (steps[0] if steps else "")
    if task:
        rows.append({"id": "task", "on": False, "detail": task[:250], "due": due})
    rows.append({"id": "transcript", "on": False, "detail": ""})
    return {"ok": True, "rows": rows, "summary": summary, "decisions": n["decisions"], "next_steps": steps,
            "link": rec, "has_notes": bool(summary or steps)}


def apply(md, hs: HubSpot, rows: List[str], with_transcript: bool = False, follow_up: str = "", due: str = "",
          now: Optional[float] = None) -> dict:
    """Writes the ticked rows; one log line per object. Nothing when the key belongs to another portal now."""
    rec = _read(link_path(md), None)
    if not rec:
        return {"ok": False, "error": "not_linked"}
    pid = hs.portal_id()
    if not rec.get("portalId") or rec["portalId"] != pid:
        return {"ok": False, "error": "other_portal"}
    p = plan(md, follow_up, due)
    head = callinfo.header(Path(md))
    key = call_key(md)
    refs = ([("deals", rec["dealId"])] if rec.get("dealId") else []) + \
        ([("companies", rec["companyId"])] if rec.get("companyId") else []) + [("contacts", c) for c in rec.get("contactIds") or []]
    at = now or time.time()
    lines, done, errors = [], [], []

    def line(obj, action, hid, old=None, revision="", label=""):
        # W15 (C11): `revision` is HubSpot's updatedAt of a created note or task, for Delete call's changed check
        lines.append({"at": at, "object": obj, "action": action, "id": hid, "portal": pid, "old": old or {}, "result": "ok",
                      **({"revision": revision} if revision else {}), **({"label": label[:120]} if label else {})})
    for r in rows:
        try:
            if r == "note":
                tr = None
                if with_transcript:
                    tr = callinfo.transcript_text(Path(md), 60000)
                o = hs.create_note(note_html(head["title"], head.get("start") or "", p["summary"], p["decisions"],
                                             p["next_steps"], tr), refs)
                line("notes", "create", str(o.get("id") or ""), revision=str(o.get("updatedAt") or ""))
            elif r == "call":
                body = call_body(p["summary"], p["next_steps"], [c["name"] or c["email"] for c in rec.get("contacts") or []], "", key)
                res = hs.upsert_call(call_props(key, head["title"], _start_ts(md), _duration_ms(md), body), key,
                                     rec.get("callId") or "", refs)
                rec["callId"] = res["id"]
                line("calls", "create" if res["created"] else "update", res["id"], res["old"])
            elif r == "deal" and rec.get("dealId") and p["next_steps"]:
                old = hs.update_deal(rec["dealId"], {"hs_next_step": p["next_steps"][0][:250]})
                line("deals", "update", rec["dealId"], old)
            elif r == "task":
                subject = follow_up.strip() or (p["next_steps"][0] if p["next_steps"] else "")
                if subject:
                    o = hs.create_task(subject, due or None, refs)
                    line("tasks", "create", str(o.get("id") or ""), revision=str(o.get("updatedAt") or ""), label=subject)
            else:
                continue
            done.append(r)
        except CRMError as e:
            errors.append({"row": r, "message": e.message})
            lines.append({"at": at, "object": r, "action": "failed", "id": "", "portal": pid, "old": {}, "result": e.message})
    _write(link_path(md), rec)
    log = _read(log_path(md), [])
    batch = int(max([x.get("batch", 0) for x in log] or [0])) + 1
    for x in lines:
        x["batch"] = batch
    _write(log_path(md), log + lines)
    return {"ok": not errors, "done": done, "errors": errors}


def undo(md, hs: HubSpot, now: Optional[float] = None) -> dict:
    """Takes back the latest apply within 24 hours, to its own portal only: deletes what it created, puts old values back."""
    log = _read(log_path(md), [])
    if not log:
        return {"ok": False, "error": "nothing"}
    batch = log[-1].get("batch")
    items = [x for x in log if x.get("batch") == batch and x.get("result") == "ok" and not x.get("undone")]
    if not items or (now or time.time()) - items[-1]["at"] > UNDO_S:
        return {"ok": False, "error": "too_late"}
    if hs.portal_id() != items[-1]["portal"]:
        return {"ok": False, "error": "other_portal"}
    errors = []
    rec = _read(link_path(md), {})
    for x in reversed(items):
        try:
            if x["action"] == "create":
                hs.delete(x["object"], x["id"])
                if x["object"] == "calls" and rec.get("callId") == x["id"]:
                    rec["callId"] = ""
            elif x["action"] == "update" and x.get("old"):
                hs.call("PATCH", f"/crm/v3/objects/{x['object']}/{x['id']}", {"properties": x["old"]})
            x["undone"] = True
        except CRMError as e:
            errors.append({"object": x["object"], "message": e.message})
    _write(log_path(md), log)
    if rec:
        _write(link_path(md), rec)
    return {"ok": not errors, "errors": errors}


def own_domains() -> set:
    """The PM's own domains: the Google accounts connected on this PC (PN_OWN_DOMAINS from the shell)."""
    return {d.strip().lower() for d in os.environ.get("PN_OWN_DOMAINS", "").split(",") if d.strip()}


def for_prepare(req: dict, env=None) -> Optional[str]:
    """sheetcall.prepare's hook: PN_HUBSPOT ({"key"}) is read and removed at once; with the participants' emails of
    the request and of its context the snapshot is written next to the brief and its path returned as a source."""
    env = os.environ if env is None else env
    raw = env.pop("PN_HUBSPOT", "")
    if not raw:
        return None
    try:
        key = (json.loads(raw) or {}).get("key") or ""
    except ValueError:
        return None
    emails = [str(e).lower() for e in req.get("emails") or [] if "@" in str(e)]
    for e in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", str(req.get("context") or "")):
        if e.lower() not in emails:
            emails.append(e.lower())
    base = str(req.get("base") or "")
    if not key or not emails or not base:
        return None
    hs = HubSpot(key)
    try:
        contacts = hs.find_contacts(emails)
        company = None
        for d in client_domains([c["email"] for c in contacts] + emails, set(req.get("own_domains") or []) | own_domains()):
            company = hs.find_company(domain=d)
            if company:
                break
        deal = next((d for d in hs.deals(company["id"]) if d["open"]), None) if company else None
        refs = ([("deals", deal["id"])] if deal else []) + ([("companies", company["id"])] if company else []) + \
            [("contacts", c["id"]) for c in contacts]
        acts = hs.recent_activity(refs, 10) if refs else []
    except CRMError:
        return None
    if not (contacts or company):
        return None
    p = call_layout.sidecar_mk(base, ".crm.md")
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(snapshot("HubSpot", company, deal, contacts, acts, time.time()))
    return str(p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.hubspot")
    ap.add_argument("cmd", choices=["test", "search", "link", "view", "plan", "apply", "undo"])
    ap.add_argument("--md")
    ap.add_argument("--q", default="")
    ap.add_argument("--emails", default="")
    ap.add_argument("--own", default="")
    ap.add_argument("--contact", default="")
    ap.add_argument("--deal", default="")
    ap.add_argument("--no-deal", action="store_true")
    ap.add_argument("--rows", default="")
    ap.add_argument("--transcript", action="store_true")
    ap.add_argument("--follow-up", default="")
    ap.add_argument("--due", default="")
    a = ap.parse_args(argv)

    def say(o):
        print(json.dumps(o, ensure_ascii=False), flush=True)
    if a.cmd in ("link", "view", "plan", "apply", "undo") and not (a.md and Path(a.md).is_file()):
        say({"ok": False, "error": "no_call"})
        return 2
    if a.cmd == "view":
        say(view(a.md))
        return 0
    if a.cmd == "plan":
        say(plan(a.md, a.follow_up, a.due))
        return 0
    req = json.loads(sys.stdin.read() or "{}")
    key = str(req.get("key") or "")
    if not key:
        say({"ok": False, "error": "no_key"})
        return 0
    hs = HubSpot(key)
    try:
        if a.cmd == "test":
            say({"ok": True, **hs.test_connection()})
        elif a.cmd == "search":
            say({"ok": True, "contacts": hs.search_contacts(a.q)})
        elif a.cmd == "link":
            emails = [e for e in a.emails.split(",") if e] or ([] if a.contact else emails_of(a.md))
            say(link(a.md, hs, emails, {d for d in a.own.split(",") if d} or own_domains(),
                     a.contact, a.deal, a.no_deal))
        elif a.cmd == "apply":
            if a.due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.due):
                say({"ok": False, "error": "bad_date"})
                return 0
            say(apply(a.md, hs, [r for r in a.rows.split(",") if r], a.transcript, a.follow_up, a.due))
        else:
            say(undo(a.md, hs))
    except CRMError as e:
        say({"ok": False, "error": "auth" if e.code == 401 else ("offline" if e.code == 0 else "hubspot"),
             "code": e.code, "message": e.message, "scope": e.scope})
    return 0


if __name__ == "__main__":
    sys.exit(main())
