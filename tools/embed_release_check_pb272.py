#!/usr/bin/env python3
"""PB-272 (Mac step): how long the built-in embedding server lives after a call releases it.

Run on the Mac right after a call ended (the recorder has sent the release), or with any running server (the script
sends the release itself with --release). Nothing else must use the server meanwhile (no `lt index`, no project
memory pass), or it stays up by design.

  python3 tools/embed_release_check_pb272.py [--port 11435] [--release 40] [--max-s 120]

Expected on a server of this version: "version livetips-embedded-4, released 40 s", the memory it held, then
"exited after N s" with N <= 45 (40 s release + a check every 5 s). An older server (livetips-embedded-3) has no
release: "release not supported", and it lives its full idle limit (600 s)."""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request


def get(port: int, path: str):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open("http://127.0.0.1:%d%s" % (port, path), timeout=1.0) as r:
            return json.loads(r.read())
    except Exception:  # noqa: BLE001
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=11435)
    ap.add_argument("--release", type=float, default=None, help="send the release now (seconds)")
    ap.add_argument("--max-s", type=float, default=120.0)
    a = ap.parse_args(argv)
    v = get(a.port, "/api/version")
    if v is None:
        print("no server on port %d (already gone, or not started)" % a.port)
        return 2
    if a.release is not None:
        r = get(a.port, "/api/release?after=%g" % a.release)
        if r is None:
            print("release not supported (version %s)" % v.get("version"))
        v = get(a.port, "/api/version") or v
    ps = get(a.port, "/api/ps") or {}
    mb = next((round(int(m.get("size") or 0) / 2**20) for m in ps.get("models") or []), None)
    print("version %s, pid %s, idle limit %s s, released %s s, peak memory %s MB"
          % (v.get("version"), v.get("pid"), v.get("idle_exit_s"), v.get("released_s"), mb))
    t0 = time.monotonic()
    while time.monotonic() - t0 < a.max_s:
        if get(a.port, "/api/version") is None:
            print("exited after %d s" % round(time.monotonic() - t0))
            return 0
        time.sleep(1.0)
    print("still running after %d s" % a.max_s)
    return 1


if __name__ == "__main__":
    sys.exit(main())
