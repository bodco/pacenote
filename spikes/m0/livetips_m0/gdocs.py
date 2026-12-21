"""Google Docs for the Windows client (parity F1, C3, C12), in the core.

Export (rules/google.yaml > export): a Word file (the same .docx as Download .docx) uploaded to My Drive of the chosen
Google account with conversion to a Google Doc, drive.file only; the shell opens the doc in the browser. Nothing is
shared with anyone. The account is the one that allowed Drive (Settings > Google Drive names it, else the first).

Secrets never touch a file here: the shell passes the Google client and the refresh tokens on stdin; access tokens
live only in this process. Output is one JSON line without any token.

    python -m livetips_m0.gdocs export --data <dir> --file <docx> --title <t>    stdin {"client", "accounts"}
        -> {"ok", "link", "account"} | {"ok": false, "error": no_account|reconnect|token|offline|drive}
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

from . import gcal, gdrive, recording

DOC_MIME = "application/vnd.google-apps.document"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def multipart(name: str, convert_to: str, media: bytes, media_type: str, boundary: str) -> bytes:
    """GoogleImport.body: the metadata (name, the Google type to convert to) and the file in one request."""
    meta = json.dumps({"name": name, "mimeType": convert_to})
    return (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: {media_type}\r\n\r\n").encode() + media + f"\r\n--{boundary}--\r\n".encode()


def doc_name(title: str) -> str:
    t = (title or "").replace("/", "-").strip()
    return t[:200] or "Pacenote"


def export(data, docx: Path, title: str, client: dict, accounts: list, http=gdrive._http, post=gcal._post) -> dict:
    acc = gdrive.pick_account(recording.load(data), accounts)
    if not acc:
        return {"ok": False, "error": "no_account"}
    email = acc["email"].lower()
    d = gdrive.Drive(lambda: gcal.access_token(client, acc["refresh_token"], post=post), http=http)
    b = "pacenote-" + uuid.uuid4().hex
    body = multipart(doc_name(title), DOC_MIME, docx.read_bytes(), DOCX_MIME, b)
    try:
        st, _, raw = d.call("POST", gdrive.UPLOAD + "?uploadType=multipart&fields=id,webViewLink", body,
                            f"multipart/related; boundary={b}")
    except gcal.GoogleError as e:
        return {"ok": False, "error": "reconnect" if e.kind == "invalid_grant" else "token", "account": email}
    o = gdrive._json(raw)
    if st == 200 and o.get("id"):
        return {"ok": True, "account": email,
                "link": o.get("webViewLink") or f"https://docs.google.com/document/d/{o['id']}/edit"}
    return {"ok": False, "error": "offline" if st == 0 else "drive", "status": st, "account": email}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.gdocs")
    ap.add_argument("cmd", choices=["export"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--file")
    ap.add_argument("--title", default="")
    a = ap.parse_args(argv)
    req = json.loads(sys.stdin.read() or "{}")
    client = req.get("client") or {}
    accounts = [x for x in req.get("accounts") or [] if isinstance(x, dict)]

    def say(o):
        print(json.dumps(o, ensure_ascii=False), flush=True)
    if not client.get("client_id"):
        say({"ok": False, "error": "no_client"})
        return 2
    if not a.file or not Path(a.file).is_file():
        say({"ok": False, "error": "no_file"})
        return 2
    say(export(a.data, Path(a.file), a.title, client, accounts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
