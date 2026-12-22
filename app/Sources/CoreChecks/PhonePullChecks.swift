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
    // the server's answer to that push carries rev 3: it took the untick (rev 2 + 1), or kept a newer change of its own;
    // the answer cannot tell, so the rev sent stays and the call is read again, which brings rev 3 with its values
    var sent = after
    let ahead5 = CallSync.rememberItems(CallSync.withIDs(CallSync.tasks(register: reopened, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: after),
                                        part: "tasks", response: CallSync.json(["count": 2, "items": [["id": "t1", "rev": 3], ["id": "t2", "rev": 1]]]), state: &sent)
    expect(ahead5 && sent.items["tasks"]?["send the deck"]?.rev == 2 && sent.items["tasks"]?["book a room"]?.rev == 1,
           "PB-321 r1: an answer ahead of the rev sent keeps the rev sent and asks for a reread")
    let untickOnServer = CallSync.RemoteItem(id: "t1", rev: 3, status: "open", assignee: "Mike")
    let reread5 = CallSync.newer([untickOnServer], part: "tasks", state: sent)
    expect(reread5.count == 1 && CallSync.taskEvents(CommitmentRegister.fold(add + events + [["op": "reopen", "id": "c-1", "at": at]])[0],
                                                     server: untickOnServer, me: mike, myNames: ["Mike"], at: at).isEmpty,
           "PB-321 r1: the reread finds the Mac's own untick on the server: no register event, only the rev")
    CallSync.adopt(reread5, me: mike, myNames: ["Mike"], state: &sent)
    expect(sent.items["tasks"]?["send the deck"]?.rev == 3, "PB-321 r1: the reread takes rev 3")

    // fix round 1: the PUT answer is the server's current rev in both of its branches (calls.py write_items), so an answer
    // ahead of the rev sent never proves the Mac's values are there. Each path below kept the phone's tick lost before.
    let rowsOpen: (CallSync.State) -> [[String: Any]] = { CallSync.withIDs(rows0, part: "tasks", state: $0) }
    func afterPut(_ st0: CallSync.State, rows: [[String: Any]], answer: [[String: Any]]) -> (CallSync.State, Bool) {
        var s = st0
        let ahead = CallSync.rememberItems(rows, part: "tasks", response: CallSync.json(["count": answer.count, "items": answer]), state: &s)
        return (s, ahead)
    }
    // the next push after the reread merged the server's tick: done, with the server's rev
    func pushAfterReread(_ s0: CallSync.State, server: CallSync.RemoteItem, register: [[String: Any]]) -> [[String: Any]] {
        var s = s0
        let ch = CallSync.newer([server], part: "tasks", state: s)
        let ev = ch.isEmpty ? [] : CallSync.taskEvents(CommitmentRegister.fold(register)[0], server: server, me: mike, myNames: ["Mike"], at: at)
        CallSync.adopt(ch, me: mike, myNames: ["Mike"], state: &s)
        let reg = CommitmentRegister.fold(register + ev)
        return CallSync.withRevs(CallSync.withIDs(CallSync.tasks(register: reg, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: s), part: "tasks", state: s)
    }
    var base = CallSync.State()
    base.items["tasks"] = ["send the deck": .init(id: "t1", rev: 1), "book a room": .init(id: "t2", rev: 1)]

    // path 1: push before pull at launch (sweep syncs every call, then pulls). The Mac sends t1 open at rev 1; the phone's
    // tick is rev 2 on the server, which keeps it and answers 2.
    let (p1, a1) = afterPut(base, rows: rowsOpen(base), answer: [["id": "t1", "rev": 2], ["id": "t2", "rev": 1]])
    expect(a1 && p1.items["tasks"]?["send the deck"]?.rev == 1, "PB-321 r1 path 1: push before pull keeps rev 1 and asks for a reread")
    expect(CallSync.newer([phone], part: "tasks", state: p1).count == 1, "PB-321 r1 path 1: the reread sees the phone's tick")
    let next1 = pushAfterReread(p1, server: phone, register: add)
    expect(next1[0]["status"] as? String == "done" && next1[0]["rev"] as? Int == 2, "PB-321 r1 path 1: the next push does not reopen the task")

    // path 2: an older state file (from before this build) and another task of the call changed here: t2 ticked on the Mac
    let oldState = (try? JSONDecoder().decode(CallSync.State.self, from: Data(
        #"{"callID":"x","hashes":{},"items":{"tasks":{"send the deck":{"id":"t1","rev":1},"book a room":{"id":"t2","rev":1}}}}"#.utf8))) ?? base
    let reg2 = add + [["op": "done", "id": "c-2", "at": at]]
    let rows2 = CallSync.withIDs(CallSync.tasks(register: CommitmentRegister.fold(reg2), lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: oldState)
    let (p2, a2) = afterPut(oldState, rows: rows2, answer: [["id": "t1", "rev": 2], ["id": "t2", "rev": 2]])
    expect(a2 && p2.items["tasks"]?["send the deck"]?.rev == 1 && p2.items["tasks"]?["book a room"]?.rev == 1,
           "PB-321 r1 path 2: an older state file: neither answer ahead is taken")
    expect(CallSync.newer([phone], part: "tasks", state: p2).count == 1, "PB-321 r1 path 2: the reread sees the phone's tick")
    let next2 = pushAfterReread(p2, server: phone, register: reg2)
    expect(next2[0]["status"] as? String == "done", "PB-321 r1 path 2: the next push does not reopen the task")

    // path 3: the Mac changes the same task (its due day) while the phone ticked it: the server keeps the phone's values
    let reg3 = add + [["op": "edit", "id": "c-1", "at": at, "due": "2026-12-30"]]
    let rows3 = CallSync.withIDs(CallSync.tasks(register: CommitmentRegister.fold(reg3), lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: base)
    let (p3, a3) = afterPut(base, rows: rows3, answer: [["id": "t1", "rev": 2], ["id": "t2", "rev": 1]])
    expect(a3 && p3.items["tasks"]?["send the deck"]?.rev == 1, "PB-321 r1 path 3: the same task changed here: rev 2 is not taken")
    expect(CallSync.newer([phone], part: "tasks", state: p3).count == 1, "PB-321 r1 path 3: the reread sees the phone's tick")
    expect(pushAfterReread(p3, server: phone, register: reg3)[0]["status"] as? String == "done", "PB-321 r1 path 3: the next push does not reopen the task")

    // path 4: pulled (rev 2, done), then unticked on the phone (rev 3) before the Mac's next push of done at rev 2
    let phoneUntick = CallSync.RemoteItem(id: "t1", rev: 3, status: "open", assignee: "Mike")
    let rows4 = CallSync.withIDs(CallSync.tasks(register: doneReg, lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: after)
    let (p4, a4) = afterPut(after, rows: rows4, answer: [["id": "t1", "rev": 3], ["id": "t2", "rev": 1]])
    expect(a4 && p4.items["tasks"]?["send the deck"]?.rev == 2, "PB-321 r1 path 4: the phone's untick (rev 3) is not taken as the Mac's")
    expect(CallSync.newer([phoneUntick], part: "tasks", state: p4).count == 1, "PB-321 r1 path 4: the reread sees the untick")
    let next4 = pushAfterReread(p4, server: phoneUntick, register: add + events)
    expect(next4[0]["status"] as? String == "open" && next4[0]["rev"] as? Int == 3, "PB-321 r1 path 4: the next push keeps the phone's untick")

    // the reread splits by what the PUT sent: the phone's values (paths 1, 3, 4) are foreign and land in the register
    let sentOpen = CallSync.sentTasks(CallSync.withRevs(rowsOpen(base), part: "tasks", state: base))
    expect(CallSync.confirmedBySend(CallSync.newer([phone], part: "tasks", state: p1), sent: sentOpen).foreign.count == 1,
           "PB-321 r1 path 1: the phone's tick differs from what was sent: it lands")
    expect(CallSync.confirmedBySend(CallSync.newer([phone], part: "tasks", state: p3), sent: CallSync.sentTasks(CallSync.withRevs(rows3, part: "tasks", state: base))).foreign.count == 1,
           "PB-321 r1 path 3: the phone's values differ from the Mac's due day: they land")
    expect(CallSync.confirmedBySend(CallSync.newer([phoneUntick], part: "tasks", state: p4), sent: CallSync.sentTasks(CallSync.withRevs(rows4, part: "tasks", state: after))).foreign.count == 1,
           "PB-321 r1 path 4: the phone's untick differs from the Mac's done: it lands")
    // an edit made while the push was on the way: the Mac ticks t2 (sent done at rev 1, answer 2), then unticks it before
    // the reread. The server holds t2 as sent: confirmed, only the rev is taken, no register event, the untick stays.
    let regTick = add + [["op": "done", "id": "c-2", "at": at]]
    let rowsTick = CallSync.withIDs(CallSync.tasks(register: CommitmentRegister.fold(regTick), lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: base)
    let sentTick = CallSync.sentTasks(CallSync.withRevs(rowsTick, part: "tasks", state: base))
    let putT = afterPut(base, rows: rowsTick, answer: [["id": "t1", "rev": 1], ["id": "t2", "rev": 2]])
    var pT = putT.0
    let aT = putT.1
    let t2Server = CallSync.RemoteItem(id: "t2", rev: 2, status: "done", assignee: "Emily")
    let splitT = CallSync.confirmedBySend(CallSync.newer([t2Server], part: "tasks", state: pT), sent: sentTick)
    expect(aT && splitT.confirmed.count == 1 && splitT.foreign.isEmpty, "PB-321 r1: the server holds the Mac's own tick: confirmed, no register event")
    CallSync.adopt(splitT.confirmed, me: mike, myNames: ["Mike"], state: &pT)
    let regUntick = regTick + [["op": "reopen", "id": "c-2", "at": "2026-12-22T12:01:00+02:00"]]
    let nextT = CallSync.withRevs(CallSync.withIDs(CallSync.tasks(register: CommitmentRegister.fold(regUntick), lists: CallLists.Lists(), me: "Mike"), part: "tasks", state: pT),
                                  part: "tasks", state: pT)
    expect(pT.items["tasks"]?["book a room"]?.rev == 2 && nextT[1]["status"] as? String == "open" && nextT[1]["rev"] as? Int == 2,
           "PB-321 r1: an untick made while the push was on the way survives the reread and goes with the current rev")

    // an answer at the rev sent (the server took the Mac's values, nothing moved) and a new item's first rev are taken
    let (same, aSame) = afterPut(base, rows: rowsOpen(base), answer: [["id": "t1", "rev": 1], ["id": "t2", "rev": 1]])
    expect(!aSame && same.items["tasks"]?["send the deck"]?.rev == 1, "PB-321 r1: an answer at the rev sent needs no reread")
    let (fresh, aFresh) = afterPut(CallSync.State(), rows: rowsOpen(CallSync.State()), answer: [])
    expect(!aFresh && fresh.items["tasks"]?.count == 2, "PB-321 r1: a first PUT with no answer items needs no reread")
    let newRows = rowsOpen(CallSync.State())
    let (fresh2, aFresh2) = afterPut(CallSync.State(), rows: newRows,
                                     answer: newRows.map { ["id": $0["id"] as? String ?? "", "rev": 1] })
    expect(!aFresh2 && fresh2.items["tasks"]?["send the deck"]?.rev == 1, "PB-321 r1: a new item takes its first rev")
    let olderFile = try? JSONDecoder().decode(CallSync.ItemRef.self, from: Data(#"{"id":"x","rev":2,"sent":"open"}"#.utf8))
    expect(olderFile?.rev == 2, "PB-321 r1: a state file of the first round (with its sent marker) still reads")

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
    expect(svc.contains("if let rows, CallSync.rememberItems(rows, part: name, response: d, state: &st) {")
           && svc.contains("sentTasks = CallSync.sentTasks(out)") && svc.contains("defer { if revAhead { rereadAfterPush[t] = (bodyOrg, sentTasks) } }")
           && svc.contains("if let r = rereadAfterPush.removeValue(forKey: t)") && svc.contains("await merge(t, orgID: r.org, me: m, sent: r.sent)")
           && svc.contains("CallSync.confirmedBySend(changes, sent: sent)") && svc.contains("landed += split.confirmed"),
           "PB-321 r1: a PUT answer ahead of the rev sent reads the call again right after the sync, with what was sent")
    expect(svc.contains("AnalyticsTracker.shared.perf(\"sync_pull\""), "PB-321: perf sync_pull is still reported")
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
