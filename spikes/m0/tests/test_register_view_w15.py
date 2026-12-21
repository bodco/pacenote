"""W15 (parity B14, E4): Home's On you from the commitments register, ticked through the same fold."""
from livetips_m0 import commitments, register_view


def add(folder, cid, text, owner="me", created="2026-12-20T10:00:00Z", call="2026-12-20-1000-weekly.app.md", **kw):
    commitments.append(folder, [dict({"op": "add", "id": cid, "text": text, "owner": owner, "project": "Pacenote",
                                      "series": "Pacenote|weekly", "call": call, "t": "10:01:00", "created": created,
                                      "due": "", "by": "app"}, **kw)])


def test_on_you_and_their_promises_newest_first(tmp_path):
    add(tmp_path, "c-1", "send the deck", created="2026-12-19T10:00:00Z")
    add(tmp_path, "c-2", "book the room", created="2026-12-20T10:00:00Z", due="Friday")
    add(tmp_path, "c-3", "review the plan", owner="Emily")
    add(tmp_path, "c-4", "we will try the new flow", owner="Mike", modality="tentative")
    add(tmp_path, "c-5", "rehearse it", call="2026-12-20-1100-rehearsal-talk.app.md")
    v = register_view.view(tmp_path)
    assert [i["text"] for i in v["mine"]] == ["book the room", "send the deck"] and v["mine"][0]["due"] == "Friday"
    assert [(i["owner"], i["proposal"]) for i in v["theirs"]] in ([("Emily", False), ("Mike", True)], [("Mike", True), ("Emily", False)])
    assert v["done"] == []


def test_a_tick_moves_an_item_to_done_and_back(tmp_path):
    add(tmp_path, "c-1", "send the deck")
    v = register_view.act(tmp_path, "done", "c-1")
    assert v["mine"] == [] and [i["id"] for i in v["done"]] == ["c-1"]
    v = register_view.act(tmp_path, "reopen", "c-1")
    assert [i["id"] for i in v["mine"]] == ["c-1"] and v["done"] == []
    assert register_view.act(tmp_path, "drop", "c-1")["mine"] == []
    for op, cid in (("delete", "c-1"), ("done", "c-9")):
        try:
            register_view.act(tmp_path, op, cid)
            raise AssertionError("refused")
        except ValueError:
            pass


def test_items_written_in_call_folders_show_and_a_tick_lands_where_the_item_is(tmp_path):
    """A call writes its register in its call folder (as on main); On you reads every register of the project."""
    from livetips_m0 import commitments as C, register_view as V
    live = tmp_path / "live"
    folder = live / "2026-12-21-weekly"
    folder.mkdir(parents=True)
    C.record_call(folder, call="2026-12-21-1000-weekly.app.md", project="Acme", title="Weekly", people={}, theirs=[],
                  actions=[{"what": "send the plan to Emily", "due": "Friday"}])
    C.record_call(live, call="2026-12-14-1000-weekly.app.md", project="Acme", title="Weekly", people={}, theirs=[],
                  actions=[{"what": "book the demo room", "due": ""}])
    v = V.view(live)
    texts = sorted(i["text"] for i in v["mine"])
    assert texts == ["book the demo room", "send the plan to Emily"]
    cid = next(i["id"] for i in v["mine"] if i["text"] == "send the plan to Emily")
    v = V.act(live, "done", cid)
    assert [i["text"] for i in v["done"]] == ["send the plan to Emily"]
    assert [i["status"] for i in C.load(folder)] == ["done"] and C.load(live)[0]["status"] != "done"
