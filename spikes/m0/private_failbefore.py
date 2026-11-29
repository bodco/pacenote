import pathlib
import sys
import tempfile

sys.path.insert(0, sys.argv[1])
from livetips_m0 import agreement as A, commitments as R  # noqa: E402

C = "2026-11-20-1000-weekly-sync.md"
t = pathlib.Path(tempfile.mkdtemp()) / "live"
R.record_call(t, call=C, project="orbit", title="Weekly sync", people={},
              actions=[{"what": "send the pricing page if Mike approves the budget", "due": ""}], theirs=[])
h = A.Index(A.project_items(t)).check("You promised the pricing page by Friday, we need it.")
print("old record:", h and h["reason"])
t2 = pathlib.Path(tempfile.mkdtemp()) / "live"
R.append(t2, [{"op": "add", "id": "c1", "text": "send the API docs", "owner": "me", "call": C,
               "created": "2026-11-20T10:00:00", "due": "Friday", "kind": "target",
               "condition": "if we get the API credentials"}])
i = A.Index(A.project_items(t2))
print("pb149 add:", [(x or {}).get("reason") for x in (i.check("We agreed the API docs would be ready by Friday."),
                                                       i.check("You promised the API docs by Monday, we need them."))])
