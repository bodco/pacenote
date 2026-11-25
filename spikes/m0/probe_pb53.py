import sys, os, tempfile
from pathlib import Path
sys.path.insert(0, "tests"); sys.path.insert(0, ".")
os.environ["LT_EVIDENCE_NO_VECTORS"] = "1"
d = tempfile.mkdtemp(); os.environ["LT_SUPPORT_DIR"] = d + "/s"
import test_evidence_related_pb53_s1 as T
from livetips_m0.evidence import store as S, search as SE
from livetips_m0 import client_scope as CS
root, path = T.world(Path(d))
st = S.Store.open(path=path)
st.set_meta("label_universe", "[]")
st.close()
st = S.Store.open(path=path, readonly=True)
req = CS.with_scope(T.G.request(root, "codex"))
print(st.meta("label_universe"), req["_client_scope"])
print(SE._scope_parts(req["_client_scope"]), SE.stale_labels(st, req["_client_scope"]))
st.close()
