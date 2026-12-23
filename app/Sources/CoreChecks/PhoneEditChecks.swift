import Foundation
import LiveTipsCore

/// PB-325 (PWA writes W3, spec 2.1, 2.2, 3.3): the Mac takes a task or decision edited on the phone. CallPullCore reads the
/// newer text as well as status, owner and due date, keeps the server's rev, and the Mac's next push is current. A Mac edit
/// with a current rev wins; a Mac edit with an old rev loses on the server and the Mac takes the newer text on its next pull.
func phoneEditPB325() {
    let mike = "11111111-1111-1111-1111-111111111111"
    let at = "2026-12-22T12:00:00+02:00"
    let add: [[String: Any]] = [
        ["op": "add", "id": "c-1", "text": "Send the deck", "owner": "me", "call": "x.app.md", "created": "2026-12-20T10:00:00+02:00", "due": ""],
        ["op": "add", "id": "c-2", "text": "Book a room", "owner": "Emily", "call": "x.app.md", "created": "2026-12-20T10:00:00+02:00", "due": ""]]
    var st = CallSync.State()
    st.items["tasks"] = ["send the deck": .init(id: "t1", rev: 1), "book a room": .init(id: "t2", rev: 1)]
    func rows(_ reg: [[String: Any]], _ s: CallSync.State) -> [[String: Any]] {
        CallSync.withIDs(CallSync.tasks(register: CommitmentRegister.fold(reg), lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: s)
    }
    func push(_ reg: [[String: Any]], _ s: CallSync.State) -> [[String: Any]] { CallSync.withRevs(rows(reg, s), part: "tasks", state: s) }

    // 1. the server's text is read
    let call: [String: Any] = ["tasks": [["id": "T1", "rev": 2, "status": "open", "text": "  Send the Q4 deck ", "assignee": "Mike"]],
                               "decisions": [["id": "d1", "rev": 3, "status": "decided", "text": "Ship the beta on Friday"]]]
    let remote = CallSync.remoteItems(call, part: "tasks")
    expect(remote.count == 1 && remote[0].text == "  Send the Q4 deck " && remote[0].id == "t1", "PB-325: the item's text is read")
    expect(CallSync.remoteItems(call, part: "decisions")[0].text == "Ship the beta on Friday", "PB-325: a decision's text is read")
    expect(CallSync.RemoteItem(id: "x", rev: 1, status: "open").text.isEmpty, "PB-325: an older server gives no text")

    // 2. which changes carry a new text: by the item's key, not by the rev alone
    let phoneText = CallSync.RemoteItem(id: "t1", rev: 2, status: "open", assignee: "Mike", text: "Send the Q4 deck")
    let ch = CallSync.newer([phoneText], part: "tasks", state: st)
    expect(ch.count == 1 && CallSync.newText(ch[0]) == "Send the Q4 deck", "PB-325: a newer text is found")
    let sameText = CallSync.ItemChange(part: "tasks", key: "send the deck", item: .init(id: "t1", rev: 2, status: "done", text: "  send  the DECK "))
    expect(CallSync.newText(sameText) == nil, "PB-325: the same text (case, spacing) is no text change")
    let noText = CallSync.ItemChange(part: "tasks", key: "send the deck", item: .init(id: "t1", rev: 2, status: "done"))
    expect(CallSync.newText(noText) == nil, "PB-325: a server with no text changes none")
    let dupKey = CallSync.ItemChange(part: "tasks", key: "send the deck#2", item: .init(id: "t1", rev: 2, status: "done", text: "Send the deck"))
    expect(CallSync.newText(dupKey) == nil, "PB-325: the #2 suffix of a repeated text is not a text change")

    // 3. a task's text lands in the register (op edit with text), the rest of the group still comes with it
    let item0 = CommitmentRegister.fold(add)[0]
    let ev = CallSync.taskEvents(item0, server: phoneText, me: mike, myNames: ["Mike"], at: at)
    expect(ev.count == 1 && ev[0]["op"] as? String == "edit" && ev[0]["text"] as? String == "Send the Q4 deck" && ev[0]["id"] as? String == "c-1",
           "PB-325: the register gets one edit with the new text")
    let both = CallSync.RemoteItem(id: "t1", rev: 2, status: "done", assignee: "Mike", due: "2026-12-30", text: "Send the Q4 deck")
    let ev2 = CallSync.taskEvents(item0, server: both, me: mike, myNames: ["Mike"], at: at)
    expect(ev2.contains { $0["op"] as? String == "done" } && ev2.contains { $0["text"] as? String == "Send the Q4 deck" && $0["due"] as? String == "2026-12-30" },
           "PB-325: a tick, a due day and a text from one phone write all land")
    expect(CallSync.taskEvents(item0, server: .init(id: "t1", rev: 2, status: "open", assignee: "Mike", text: "send the deck"), me: mike, myNames: ["Mike"], at: at).isEmpty,
           "PB-325: the same text makes no register event")
    let after = CommitmentRegister.fold(add + ev)
    expect(after[0].text == "Send the Q4 deck", "PB-325: the register shows the edited text (the Registers, the call's items)")

    // 4. adopt keeps the rev and moves the item's key, so the next push is the same item with the new text
    var s2 = st
    let keys0 = CallSync.taskKeys(CallSync.tasks(register: CommitmentRegister.fold(add), lists: CallLists.Lists(), me: "Mike"))
    CallSync.adopt(ch, me: mike, myNames: ["Mike"], cids: keys0, state: &s2)
    expect(s2.items["tasks"]?["send the deck"] == nil && s2.items["tasks"]?["send the q4 deck"]?.id == "t1"
           && s2.items["tasks"]?["send the q4 deck"]?.rev == 2 && s2.items["tasks"]?["book a room"]?.rev == 1,
           "PB-325: the rev is stored under the new text's key")
    let next = push(add + ev, s2)
    expect(next[0]["id"] as? String == "t1" && next[0]["rev"] as? Int == 2 && next[0]["text"] as? String == "Send the Q4 deck",
           "PB-325: the next push is the same item, the current rev, the new text")
    expect(next[1]["id"] as? String == "t2" && next[1]["rev"] as? Int == 1, "PB-325: an untouched task keeps its id and rev")
    // the echo ends: the server answers the rev sent, so no reread follows
    var s3 = s2
    let echo = CallSync.rememberItems(rows(add + ev, s2), part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 2], ["id": "t2", "rev": 1]]]), state: &s3)
    expect(!echo && s3.items["tasks"]?["send the q4 deck"]?.rev == 2, "PB-325: the push after the pull needs no reread")
    // a repeated text: the new key is made unique and the other item keeps its own
    var dup = CallSync.State()
    dup.items["tasks"] = ["call mike": .init(id: "a", rev: 1), "call mike#2": .init(id: "b", rev: 1)]
    let dch = CallSync.ItemChange(part: "tasks", key: "call mike#2", item: .init(id: "b", rev: 2, status: "open", text: "Call Emily"))
    CallSync.adopt([dch], me: mike, state: &dup)
    expect(dup.items["tasks"]?["call mike"]?.id == "a" && dup.items["tasks"]?["call emily"]?.id == "b" && dup.items["tasks"]?["call mike#2"] == nil,
           "PB-325: the second of two equal texts moves on its own")
    var clash = CallSync.State()
    clash.items["tasks"] = ["call mike": .init(id: "a", rev: 1), "call emily": .init(id: "b", rev: 1)]
    CallSync.adopt([.init(part: "tasks", key: "call mike", item: .init(id: "a", rev: 2, status: "open", text: "Call Emily"))], me: mike, state: &clash)
    expect(clash.items["tasks"]?.count == 2 && clash.items["tasks"]?["call emily"]?.id == "b" && clash.items["tasks"]?["call emily#2"]?.id == "a",
           "PB-325: a text equal to another item's keeps both ids")

    // 5. a stale push is never "confirmed" when the server's text differs from what was sent
    let sentOpen = CallSync.sentTasks(push(add, st))
    let staleText = CallSync.RemoteItem(id: "t1", rev: 2, status: "open", assignee: "Mike", text: "Send the Q4 deck")
    let sp = CallSync.confirmedBySend(CallSync.newer([staleText], part: "tasks", state: st), sent: sentOpen)
    expect(sp.foreign.count == 1 && sp.confirmed.isEmpty, "PB-325: same status, owner, due but a new text: it lands, it is not confirmed")
    let own = CallSync.RemoteItem(id: "t1", rev: 2, status: "open", assignee: "Mike", text: "send the deck")
    expect(CallSync.confirmedBySend(CallSync.newer([own], part: "tasks", state: st), sent: sentOpen).confirmed.count == 1,
           "PB-325: the Mac's own values and text are still confirmed")
    let noTextServer = CallSync.RemoteItem(id: "t1", rev: 2, status: "open", assignee: "Mike")
    expect(CallSync.confirmedBySend(CallSync.newer([noTextServer], part: "tasks", state: st), sent: sentOpen).confirmed.count == 1,
           "PB-325: a server with no text is confirmed as before")

    // 6. criterion 3: the Mac edits the text with the current rev -> same item, the current rev; wins on the server
    let macEdit = add + [["op": "edit", "id": "c-1", "at": at, "text": "Send the final deck"]]
    let current = push(macEdit, s2)
    expect(current[0]["id"] as? String == "t1" && current[0]["rev"] as? Int == 2 && current[0]["text"] as? String == "Send the final deck",
           "PB-325: a Mac text edit keeps the item's id and sends the current rev")
    // a Mac edit while the phone wrote after the Mac's last pull: the old rev (1) is sent, the server keeps the phone's text
    var stc = st      // the same state after a push that remembered the register ids
    stc.items["tasks"] = ["send the deck": .init(id: "t1", rev: 1, cid: "c-1"), "book a room": .init(id: "t2", rev: 1, cid: "c-2")]
    let old = push(macEdit, stc)
    expect(old[0]["id"] as? String == "t1" && old[0]["rev"] as? Int == 1 && old[0]["text"] as? String == "Send the final deck",
           "PB-325: a Mac text edit with the old rev goes with the old rev and the same id")
    var s4 = stc
    let ahead = CallSync.rememberItems(rows(macEdit, stc), part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 2], ["id": "t2", "rev": 1]]]), state: &s4)
    expect(ahead && s4.items["tasks"]?["send the final deck"]?.id == "t1" && s4.items["tasks"]?["send the final deck"]?.rev == 1 && s4.items["tasks"]?["send the deck"] == nil,
           "PB-325: the answer ahead keeps the rev sent under the Mac's new key and asks for a reread")
    // the reread brings the phone's text (rev 2); the Mac takes it on that pull
    let reread = CallSync.newer([staleText], part: "tasks", state: s4)
    let regNow = CommitmentRegister.fold(macEdit)
    let keysNow = CallSync.taskKeys(CallSync.tasks(register: regNow, lists: CallLists.Lists(), me: "Mike"))
    expect(reread.count == 1 && CallSync.landed(reread, taskKeys: keysNow, knownItems: ["c-1", "c-2"]) == reread,
           "PB-325: the older Mac edit's item is found again by the reread")
    let evNow = CallSync.taskEvents(regNow[0], server: staleText, me: mike, myNames: ["Mike"], at: at)
    expect(evNow.count == 1 && evNow[0]["text"] as? String == "Send the Q4 deck", "PB-325: the Mac takes the newer text on the next pull")
    var s5 = s4
    CallSync.adopt(reread, me: mike, myNames: ["Mike"], state: &s5)
    expect(s5.items["tasks"]?["send the q4 deck"]?.rev == 2 && s5.items["tasks"]?["send the final deck"] == nil, "PB-325: the rev follows the text")

    // 7. a task is found again by its register id after a Mac text edit (8c: the state with no register id yet)
    var withCid = CallSync.State()
    let first = rows(add, withCid)
    CallSync.rememberItems(first, part: "tasks", response: CallSync.json(["count": 2, "items": [["id": first[0]["id"] as? String ?? "", "rev": 1], ["id": first[1]["id"] as? String ?? "", "rev": 1]]]), state: &withCid)
    expect(withCid.items["tasks"]?["send the deck"]?.cid == "c-1", "PB-325: the register id is remembered with the item")
    let again = rows(macEdit, withCid)
    expect(again[0]["id"] as? String == first[0]["id"] as? String, "PB-325: after a Mac text edit the same item id goes to the server")
    let oldFile = try? JSONDecoder().decode(CallSync.ItemRef.self, from: Data(#"{"id":"x","rev":2}"#.utf8))
    expect(oldFile?.cid == nil && oldFile?.rev == 2, "PB-325: a state file with no cid still reads")
    expect(rows(add, st)[0]["id"] as? String == "t1", "PB-325: with no cid the id still comes by the text")
    var twoEdits = CallSync.State()
    twoEdits.items["tasks"] = ["a": .init(id: "ia", rev: 1, cid: "c-1"), "b": .init(id: "ib", rev: 1, cid: "c-2")]
    let swapped = CallSync.withIDs([["text": "b", "_cid": "c-1"], ["text": "a", "_cid": "c-2"]], part: "tasks", state: twoEdits)
    expect(swapped[0]["id"] as? String == "ib" && swapped[1]["id"] as? String == "ia", "PB-325: an item found by its text is never taken over by its cid")

    // 8. decisions and risks: the list gets the text at the same position, owners stay with their position
    let lines = ["Ship the beta on Friday", "Use plan B", "Use plan B"]
    let dc = CallSync.ItemChange(part: "decisions", key: "use plan b#2", item: .init(id: "d3", rev: 3, status: "decided", text: "Use plan C"))
    let dc2 = CallSync.ItemChange(part: "decisions", key: "ship the beta on friday", item: .init(id: "d1", rev: 2, status: "decided", text: "Ship the beta on Monday"))
    let miss = CallSync.ItemChange(part: "decisions", key: "dropped on the mac", item: .init(id: "d9", rev: 2, status: "decided", text: "Back from the phone"))
    let res = CallSync.applyListText(lines, changes: [dc, dc2, miss])
    expect(res.texts == ["Ship the beta on Monday", "Use plan B", "Use plan C"], "PB-325: decisions take the phone's text by key, the repeat by its #2")
    expect(res.applied == ["decisions|use plan b#2", "decisions|ship the beta on friday"], "PB-325: only the items found in the list are applied")
    expect(CallSync.applyListText(lines, changes: [.init(part: "decisions", key: "use plan b", item: .init(id: "d2", rev: 2, status: "decided", text: "use plan b"))]).applied.isEmpty,
           "PB-325: an unchanged text writes nothing")
    let kept = CallSync.landing([dc, dc2, miss, sameText], applied: res.applied)
    expect(kept == [dc, dc2, sameText], "PB-325: a text change that did not land keeps its old rev, other changes pass")
    var ds = CallSync.State()
    ds.items["decisions"] = ["ship the beta on friday": .init(id: "d1", rev: 1), "use plan b": .init(id: "d2", rev: 1), "use plan b#2": .init(id: "d3", rev: 1)]
    CallSync.adopt([dc, dc2], me: mike, state: &ds)
    expect(ds.items["decisions"]?["ship the beta on monday"]?.rev == 2 && ds.items["decisions"]?["use plan c"]?.id == "d3" && ds.items["decisions"]?["use plan b"]?.id == "d2",
           "PB-325: decisions are moved to their new keys and keep the rev")
    let drows = CallSync.withRevs(CallSync.withIDs([["text": "Ship the beta on Monday"], ["text": "Use plan B"], ["text": "Use plan C"]], part: "decisions", state: ds), part: "decisions", state: ds)
    expect(drows.map { $0["id"] as? String ?? "" } == ["d1", "d2", "d3"] && drows[0]["rev"] as? Int == 2, "PB-325: the next decisions push keeps every id")

    // 8b. the text is cleaned the way the lists clean it, so the key the Mac makes is the key its next push finds
    let dashed = CallSync.ItemChange(part: "decisions", key: "ship it", item: .init(id: "d1", rev: 2, status: "decided", text: "**Ship it** \u{2014} now "))
    expect(CallSync.newText(dashed) == "Ship it - now", "PB-325: a long dash and ** are cleaned before the text is kept")
    expect(CallSync.applyListText(["Ship it"], changes: [dashed]).texts == ["Ship it - now"], "PB-325: the list gets the cleaned text")
    var dsh = CallSync.State()
    dsh.items["decisions"] = ["ship it": .init(id: "d1", rev: 1)]
    CallSync.adopt([dashed], me: mike, state: &dsh)
    expect(dsh.items["decisions"]?["ship it - now"]?.id == "d1", "PB-325: the item is held under the cleaned text's key")
    let echoed = CallSync.ItemChange(part: "decisions", key: "ship it - now", item: .init(id: "d1", rev: 2, status: "decided", text: "Ship it \u{2014} now"))
    expect(CallSync.newText(echoed) == nil, "PB-325: the server's dashed text is no new change once the Mac holds the cleaned one")
    expect(CallSync.newText(.init(part: "tasks", key: "fix#12 bug", item: .init(id: "x", rev: 2, status: "open", text: "Fix"))) == "Fix",
           "PB-325: only # and digits after the text is a repeat suffix")
    expect(CallSync.newText(.init(part: "tasks", key: "fix#2", item: .init(id: "x", rev: 2, status: "open", text: "Fix"))) == nil, "PB-325: fix#2 is the second fix")

    // 8c. an item with no register id keeps its id through a Mac text edit when exactly one is new and one is gone
    var dstate = CallSync.State()
    dstate.items["decisions"] = ["ship the beta": .init(id: "d1", rev: 3), "use plan b": .init(id: "d2", rev: 1)]
    let edited = CallSync.withRevs(CallSync.withIDs([["text": "Ship the beta on Friday"], ["text": "Use plan B"]], part: "decisions", state: dstate), part: "decisions", state: dstate)
    expect(edited[0]["id"] as? String == "d1" && edited[0]["rev"] as? Int == 3 && edited[1]["id"] as? String == "d2",
           "PB-325: a decision edited here keeps its id and the rev last seen")
    var dgone = CallSync.State()
    let kept1 = CallSync.rememberItems(CallSync.withIDs([["text": "Ship the beta on Friday"], ["text": "Use plan B"]], part: "decisions", state: dstate), part: "decisions",
                                       response: CallSync.json(["count": 2, "items": [["id": "d1", "rev": 4], ["id": "d2", "rev": 1]]]), state: &dstate)
    expect(kept1 && dstate.items["decisions"]?["ship the beta on friday"]?.rev == 3 && dstate.items["decisions"]?["ship the beta"] == nil,
           "PB-325: the answer ahead keeps the rev sent under the key of the Mac's new text")
    dgone.items["decisions"] = ["a": .init(id: "ia", rev: 1), "b": .init(id: "ib", rev: 1)]
    let addOnly = CallSync.withIDs([["text": "a"], ["text": "b"], ["text": "c"]], part: "decisions", state: dgone)
    expect(addOnly[0]["id"] as? String == "ia" && addOnly[1]["id"] as? String == "ib" && addOnly[2]["id"] as? String != "ia" && addOnly[2]["id"] as? String != "ib",
           "PB-325: a new item alone is new")
    let delOnly = CallSync.withIDs([["text": "a"]], part: "decisions", state: dgone)
    expect(delOnly.count == 1 && delOnly[0]["id"] as? String == "ia" && delOnly[0]["_ref"] as? String == "a", "PB-325: a delete alone pairs nothing")
    let twoNew = CallSync.withIDs([["text": "x"], ["text": "y"]], part: "decisions", state: dgone)
    expect(twoNew[0]["id"] as? String != "ia" && twoNew[0]["id"] as? String != "ib" && twoNew[1]["id"] as? String != "ia",
           "PB-325: two new and two gone is not read as two edits")
    var oldTasks = CallSync.State()      // a state file from before this build: no register ids yet
    oldTasks.items["tasks"] = ["send the deck": .init(id: "t1", rev: 2), "book a room": .init(id: "t2", rev: 1)]
    let oldPush = push(macEdit, oldTasks)
    expect(oldPush[0]["id"] as? String == "t1" && oldPush[0]["rev"] as? Int == 2 && oldPush[0]["text"] as? String == "Send the final deck",
           "PB-325: a task of an older state file edited here keeps its id and rev")
    var otherCid = CallSync.State()
    otherCid.items["tasks"] = ["send the deck": .init(id: "t1", rev: 2, cid: "c-9"), "book a room": .init(id: "t2", rev: 1, cid: "c-2")]
    expect(push(macEdit, otherCid)[0]["id"] as? String != "t1", "PB-325: a held item with another register id is never taken over")

    // 9. the service wires it
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let svc = (try? String(contentsOf: dir.appendingPathComponent("LiveTips/CallSyncService.swift"), encoding: .utf8)) ?? ""
    expect(svc.contains("CallSync.applyListText(") && svc.contains("CallSync.landing(") && svc.contains("CallPageEdit.save(")
           && svc.contains("NotificationCenter.default.post(name: Self.listsChanged, object: t)"),
           "PB-325: the service writes the phone's decision and risk text through the call picture and tells the call page")
    let page = (try? String(contentsOf: dir.appendingPathComponent("LiveTips/CallPage.swift"), encoding: .utf8)) ?? ""
    expect(page.contains("publisher(for: CallSyncService.listsChanged)") && page.contains("page.reload()"),
           "PB-325: the call page reads its lists again when the pull changed them (the register redraws it for tasks)")
}
