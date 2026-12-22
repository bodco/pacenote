import Foundation
import LiveTipsCore

/// PB-321 (PWA writes W1, spec 2.1, 2.2): the Mac takes a task ticked on the phone. Every organization is pulled (the
/// personal workspace too), the server rev of a merged item is kept so the next push is current, a tick made on the phone
/// is not reopened by the next push, and an untick made on the Mac afterwards wins.
func phonePullPB321() {
    let mike = "11111111-1111-1111-1111-111111111111"
    let team = "33333333-3333-3333-3333-333333333333", home = "44444444-4444-4444-4444-444444444444"

    // 1. which organizations are pulled: all of them, the personal one asked as "" (as every push does)
    var personal = PacenoteServer.Org(id: home, name: "Mike", kind: "personal", role: "owner", plan: "solo")
    personal.orgProjects = false
    let acme = PacenoteServer.Org(id: team, name: "Acme", kind: "team", role: "member", plan: "team")   // no organization projects
    let targets = CallSync.pullTargets([personal, acme])
    expect(targets == [.init(id: home, queryOrgID: ""), .init(id: team, queryOrgID: team)], "PB-321: personal workspace and a team without org projects are pulled")
    expect(CallSync.pullTargets([acme]) == [.init(id: team, queryOrgID: team), .init(id: "", queryOrgID: "")], "PB-321: no personal org listed: the personal read is still there")
    expect(CallSync.pullTargets([]) == [.init(id: "", queryOrgID: "")], "PB-321: no organizations: the personal read")
    expect(CallSync.syncPath(orgID: targets[0].queryOrgID, cursor: "") == "/v1/sync", "PB-321: one GET /v1/sync for the personal workspace")
    expect(CallSync.syncPath(orgID: targets[1].queryOrgID, cursor: "") == "/v1/sync?org_id=" + team, "PB-321: one GET /v1/sync per organization")

    // 2. when the pull runs
    typealias P = CallSync.PullPolicy
    expect(P.interval(inFront: true) == 120 && P.interval(inFront: false) == 600, "PB-321: 120 s in front, 600 s in the background")
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    expect(P.mayStart(lastStart: nil, now: t0, manual: false), "PB-321: the first pull runs")
    expect(!P.mayStart(lastStart: t0, now: t0.addingTimeInterval(2), manual: false), "PB-321: activation and a window opening together pull once")
    expect(P.mayStart(lastStart: t0, now: t0.addingTimeInterval(P.minGap), manual: false), "PB-321: a later trigger pulls")
    expect(P.mayStart(lastStart: t0, now: t0.addingTimeInterval(1), manual: true), "PB-321: Refresh pulls at once")

    // 3. the cursor holds when a call could not be read, merged, or a page failed
    expect(P.cursorMoves(pagesRead: true, allMerged: true, unreadable: false), "PB-321: cursor moves when all was read")
    expect(!P.cursorMoves(pagesRead: true, allMerged: true, unreadable: true), "PB-321: an unreadable call holds the cursor")
    expect(!P.cursorMoves(pagesRead: true, allMerged: false, unreadable: false), "PB-321: a call not merged holds the cursor")
    expect(!P.cursorMoves(pagesRead: false, allMerged: true, unreadable: false), "PB-321: a failed page holds the cursor")

    // 4. a task ticked on the phone: the Mac takes it and keeps the server rev; its next push does not reopen it
    let at = "2026-12-22T12:00:00+02:00"
    let add: [[String: Any]] = [
        ["op": "add", "id": "c-1", "text": "Send the deck", "owner": "me", "call": "x.app.md", "created": "2026-12-20T10:00:00+02:00", "due": ""],
        ["op": "add", "id": "c-2", "text": "Book a room", "owner": "Emily", "call": "x.app.md", "created": "2026-12-20T10:00:00+02:00", "due": ""]]
    var st = CallSync.State()
    st.items["tasks"] = ["send the deck": .init(id: "t1", rev: 1), "book a room": .init(id: "t2", rev: 1)]
    let rows0 = CallSync.tasks(register: CommitmentRegister.fold(add), lists: CallLists.Lists(), me: "Mike")
    let keys = CallSync.taskKeys(rows0)
    let phone = CallSync.RemoteItem(id: "t1", rev: 2, status: "done", assignee: "Mike")
    let changes = CallSync.newer([phone], part: "tasks", state: st)
    expect(changes.count == 1 && changes[0].key == "send the deck", "PB-321: the phone's tick is newer")
    let landed = CallSync.landed(changes, taskKeys: keys, knownItems: ["c-1", "c-2"])
    expect(landed == changes, "PB-321: a task with a register item lands")
    let events = CallSync.taskEvents(CommitmentRegister.fold(add)[0], server: phone, me: mike, myNames: ["Mike"], at: at)
    expect(events.count == 1 && events[0]["op"] as? String == "done" && events[0]["source"] as? String == "server", "PB-321: the register gets done, source server")
    var after = st
    CallSync.adopt(landed, me: mike, myNames: ["Mike"], state: &after)
    expect(after.items["tasks"]?["send the deck"]?.rev == 2 && after.items["tasks"]?["book a room"]?.rev == 1, "PB-321: the server rev of the merged item is kept, others untouched")

    let doneReg = CommitmentRegister.fold(add + events)
    let pushDone = CallSync.withRevs(CallSync.withIDs(CallSync.tasks(register: doneReg, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: after),
                                     part: "tasks", state: after)
    expect(pushDone[0]["status"] as? String == "done" && pushDone[0]["rev"] as? Int == 2 && pushDone[0]["id"] as? String == "t1",
           "PB-321: tick then push: the push says done with the current rev")
    expect(pushDone[1]["status"] as? String == "open" && pushDone[1]["rev"] as? Int == 1, "PB-321: tick then push: an untouched task keeps its own rev")

    // 5. an untick on the Mac after the pull wins: reopen, pushed with the current rev (2), so the server takes it
    let reopened = CommitmentRegister.fold(add + events + [["op": "reopen", "id": "c-1", "at": "2026-12-22T12:05:00+02:00"]])
    let pushOpen = CallSync.withRevs(CallSync.withIDs(CallSync.tasks(register: reopened, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: after),
                                     part: "tasks", state: after)
    expect(pushOpen[0]["status"] as? String == "open" && pushOpen[0]["rev"] as? Int == 2, "PB-321: untick after the pull: open with the current rev")
    // the server's answer to that push carries rev 3; the Mac remembers it
    var sent = after
    CallSync.rememberItems(CallSync.withIDs(CallSync.tasks(register: reopened, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: after),
                           part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 3], ["id": "t2", "rev": 1]]]), state: &sent)
    expect(sent.items["tasks"]?["send the deck"]?.rev == 3, "PB-321: the next rev is kept after the push")

    // 5b. push BEFORE the pull: the phone ticked (server rev 2), the Mac pushes the call's tasks at rev 1 and open. The
    // server keeps the tick and answers rev 2. The Mac must not take rev 2 (nothing of the task changed here), so the
    // pull still sees the tick as newer and the next push cannot reopen it.
    var early = CallSync.State()
    early.items["tasks"] = ["send the deck": .init(id: "t1", rev: 1), "book a room": .init(id: "t2", rev: 1)]
    let openRows = CallSync.withIDs(rows0, part: "tasks", state: early)
    CallSync.rememberItems(openRows, part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 1], ["id": "t2", "rev": 1]]]), state: &early)
    expect(early.items["tasks"]?["send the deck"]?.rev == 1, "PB-321: an answer at the rev sent changes nothing")
    CallSync.rememberItems(openRows, part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 2], ["id": "t2", "rev": 1]]]), state: &early)
    expect(early.items["tasks"]?["send the deck"]?.rev == 1, "PB-321: push before pull: the server's own newer rev is not taken")
    expect(CallSync.newer([phone], part: "tasks", state: early).count == 1, "PB-321: push before pull: the pull still sees the phone's tick")
    // a change made on the Mac itself (untick/tick here) is taken from the answer as before (rev + 1)
    let tickedHere = CommitmentRegister.fold(add + [["op": "done", "id": "c-2", "at": at]])
    let rowsHere = CallSync.withIDs(CallSync.tasks(register: tickedHere, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: early)
    CallSync.rememberItems(rowsHere, part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 2], ["id": "t2", "rev": 2]]]), state: &early)
    expect(early.items["tasks"]?["book a room"]?.rev == 2, "PB-321: a change made on this Mac takes the rev the server answers")
    let oldFile = try? JSONDecoder().decode(CallSync.ItemRef.self, from: Data(#"{"id":"x","rev":2}"#.utf8))
    expect(oldFile?.sent == nil, "PB-321: an older state file reads without the sent marker")

    // 6. a change with no register item (its text was edited on this Mac) keeps the old rev: the server keeps its newer status
    let edited = CallSync.ItemChange(part: "tasks", key: "send the new deck", item: phone)
    expect(CallSync.landed([edited], taskKeys: keys, knownItems: ["c-1"]).isEmpty, "PB-321: no register item for the key: not landed")
    expect(CallSync.landed([CallSync.ItemChange(part: "tasks", key: "send the deck", item: phone)], taskKeys: keys, knownItems: []).isEmpty,
           "PB-321: register item missing: not landed")
    let dec = CallSync.ItemChange(part: "decisions", key: "ship the beta", item: .init(id: "d1", rev: 2, status: "reverted"))
    expect(CallSync.landed([dec], taskKeys: [:], knownItems: []) == [dec], "PB-321: a decision needs no register item")

    // 7. the service wires it: every trigger, the named tick, one Refresh in both layouts, texts in both languages
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    func src(_ rel: String) -> String { (try? String(contentsOf: dir.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let svc = src("LiveTips/CallSyncService.swift")
    expect(svc.contains("ActionTrail.span(UITimerPolicy.tickName(\"call_sync_pull\"))") && svc.contains("CallSync.PullPolicy.interval(inFront:")
           && svc.contains("NSApplication.didBecomeActiveNotification") && svc.contains("NSApplication.didResignActiveNotification")
           && svc.contains("CallSync.pullTargets(me.orgs)") && !svc.contains("me.orgs.filter { $0.orgProjects }"),
           "PB-321: the service pulls every organization on a policy timer and on activation")
    expect(svc.contains("CallSyncService.shared.pull(manual: manual)") && svc.contains("static let pullRequested"),
           "PB-321: window triggers reach the pull through one notification")
    expect(src("LiveTips/Tracker.swift").contains("CallSyncService.requestPull(manual: true)") && src("LiveTips/Tracker.swift").contains("CallSyncService.requestPull() }")
           && src("LiveTips/Volya/VolyaTracker.swift").contains("refreshFromServer()"), "PB-321: the Registers window pulls on open and has Refresh")
    expect(src("LiveTips/MeetingSheetView.swift").contains("CallSyncService.requestPull()") && src("LiveTips/UpcomingCallPage.swift").contains("CallSyncService.requestPull()"),
           "PB-321: a Meeting Sheet window pulls on open")
    let i18n = dir.deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for l in ["en", "uk"] {
        let j = (try? String(contentsOf: i18n.appendingPathComponent(l + ".json"), encoding: .utf8)) ?? ""
        expect(j.contains("\"tracker.refresh\""), "PB-321: tracker.refresh in \(l)")
    }
}
