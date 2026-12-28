import sys
import tempfile
from pathlib import Path
sys.path.insert(0, "recorder/src")
sys.path.insert(0, "spikes/m0/tests")
import transcriber as T
import test_echo_glued_pb442 as G

tmp = Path(tempfile.mkdtemp())
cut = whole = 0
for c in G.CASES:
    if c["kind"] != "echo" or c.get("doubled") or c["me"].rstrip()[-1:] not in ".?!":
        continue
    for path in ("add", "held"):
        them, me = G._case(T, c, c["me"])
        own = G.OWN[c["lang"]]
        me.text, me.end = f"{c['me']} {own}", me.end + G.PAUSE + G._secs(own)
        got = G._mine(T, tmp, them, me, path)
        if got == [own]:
            cut += 1
        else:
            whole += 1
            print("whole", c["id"], path, got)
print("cut", cut, "whole", whole)
