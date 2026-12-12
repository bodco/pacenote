import json
from test_sheet_sameday_pb249 import prepared, _run, _fact, DAY  # noqa: F401


def test_zz_truncated_answer(prepared):
    root, sheet_path = prepared
    cut = '{"changed": [{"id": "f-x", "text": "Open with the plan", "call": "k"}, {"id": "f-y", "text": "Mention the out'
    res, _ = _run(root, sheet_path, lambda s, u: cut)
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    upd = _fact(sheet, "header", "Updated")
    print("RES", res.get("done"), res.get("changed"), res.get("new"), "UPDATED_LINE", bool(upd),
          "APPLIED", [c["key"] for c in sheet["same_day"]["calls"]])
    calls = []
    res2, _ = _run(root, sheet_path, lambda s, u: calls.append(1) or "{}", now=f"{DAY}T17:25:00")
    print("SECOND", res2, "model_calls", len(calls))
