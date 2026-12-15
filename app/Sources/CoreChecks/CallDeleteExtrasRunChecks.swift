import Foundation
import LiveTipsCore

/// PB-6 T9: the pages and activities made from a call are deleted (owner decision D2; spec
/// docs/specs/PB-6-delete-call-everywhere.md, 4.3, 4.4 Extras; tests 16 and 17).
/// - 16: with the box off nothing touches an extra; a Notion extra is read, then moved to trash, a 404 is failed and its
///   `.notion.json` entry goes after success; a HubSpot item of another portal gets no DELETE, a task, note or contact
///   whose revision moved (or with none logged) is failed and kept, a created Meeting goes on the portal check, a 404
///   after the portal check is already gone, a deleted item is marked undone; Retry uses the journal's ids only.
/// - 17: after the extras of a key are deleted and the ledger is read again, the automatic writers of that system are
///   refused, and "Send it again?" lifts only that system's extras.

/// A made-up HubSpot for the extras: the portal, objects by "type/id" with their updatedAt, and answers that replace its
/// own for one "METHOD path".
final class ExtrasHub: CRMTransport, @unchecked Sendable {
    let lock = NSLock()
    var portal = 500
    var objects: [String: String] = [:]
    var over: [String: (Int, [String: Any])] = [:]
    var log: [String] = []
    var deletes: [String] { lock.withLock { log.filter { $0.hasPrefix("DELETE ") } } }
    func has(_ k: String) -> Bool { lock.withLock { objects[k] != nil } }
    func send(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> (Int, [String: Any], [String: String]) {
        lock.withLock { log.append(method + " " + path) }
        if let o = lock.withLock({ over[method + " " + path] }) { return (o.0, o.1, [:]) }
        if path == "/account-info/v3/details" { return (200, ["portalId": lock.withLock { portal }], [:]) }
        let parts = path.split(separator: "/").map(String.init)     // crm v3 objects <type> <id>
        guard parts.count == 5 else { return (400, ["message": "bad path"], [:]) }
        let k = parts[3] + "/" + parts[4]
        switch method {
        case "GET":
            guard let at = lock.withLock({ objects[k] }) else { return (404, ["message": "resource not found"], [:]) }
            return (200, ["id": parts[4], "updatedAt": at], [:])
        case "DELETE":
            return lock.withLock({ objects.removeValue(forKey: k) }) != nil ? (204, [:], [:]) : (404, ["message": "resource not found"], [:])
        default:
            return (400, ["message": "unexpected"], [:])
        }
    }
}

/// A made-up Notion for the extras: pages by id (`in_trash`), every request logged.
final class ExtrasNotion: NotionDeleteTransport {
    var pages: [String: Bool] = [:]
    var over: [String: NotionReply] = [:]
    var log: [String] = []
    func send(_ method: String, _ path: String, _ body: [String: Any]?) -> NotionReply {
        log.append(method + " " + path)
        if let o = over[method + " " + path] { return o }
        let id = String(path.split(separator: "/").last ?? "")
        guard let trashed = pages[id] else { return .http(404, "Could not find page") }
        if method == "PATCH" { pages[id] = (body?["in_trash"] as? Bool) ?? trashed; return .ok(["id": id, "in_trash": pages[id] ?? false]) }
        return .ok(["id": id, "in_trash": trashed, "parent": ["database_id": "ffffffffffffffffffffffffffffffff"]])
    }
}

/// An executor that records the places and the extras it is asked for, and answers the extras from a script.
final class FakeExtrasExecutor: DeleteStepExecutor {
    var steps: [String] = []
    var items: [String] = []
    var answer: (DeleteExtra) -> DeleteStepResult = { _ in .deleted }
    func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        steps.append(place.rawValue)
        return .deleted
    }
    func runExtras(_ system: ExtraSystem, items: [DeleteExtra], callKey: String) -> [DeleteStepResult] {
        steps.append("x:" + system.rawValue)
        self.items += items.map { $0.type + "/" + $0.id }
        return items.map(answer)
    }
}

func callDeleteExtrasRunPB6() async {
    let pageA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", pageB = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    let rev = "2026-12-04T10:00:00.000Z", moved = "2026-12-04T11:30:00.000Z"
    let decision = DeleteExtra(system: .notion, type: "decisions", id: pageA, name: "ship the pilot in march")
    let risk = DeleteExtra(system: .notion, type: "risks", id: pageB, name: "budget may slip")
    let task = DeleteExtra(system: .hubspot, type: "tasks", id: "301", name: "Send the proposal to Emily", portal: "500", revision: rev)
    let note = DeleteExtra(system: .hubspot, type: "notes", id: "302", name: "", portal: "500", revision: rev)
    let meeting = DeleteExtra(system: .hubspot, type: "meetings", id: "303", name: "Weekly sync", portal: "500", revision: "")
    let contact = DeleteExtra(system: .hubspot, type: "contacts", id: "304", name: "Mike Turner", portal: "500", revision: rev)

    // MARK: test 16, Notion items: GET then PATCH in_trash; in trash is already gone; 404 is failed; a bad id sends nothing
    var n = ExtrasNotion(); n.pages = [pageA: false]
    var r = CallDeleteExtrasRun.notion(decision, transport: n)
    expect(r == .deleted && n.log == ["GET /pages/\(pageA)", "PATCH /pages/\(pageA)"] && n.pages[pageA] == true,
           "PB-6 T9: a Notion extra is read, then moved to trash: \(r) \(n.log)")
    r = CallDeleteExtrasRun.notion(decision, transport: n)
    expect(r == .alreadyGone && n.log.count == 3, "PB-6 T9: a Notion extra in trash is already gone, no second PATCH: \(r) \(n.log)")
    n = ExtrasNotion()
    r = CallDeleteExtrasRun.notion(risk, transport: n)
    expect(r == .failed(CallDeleteNotion.noAccess) && n.log == ["GET /pages/\(pageB)"], "PB-6 T9: a Notion 404 is failed, never gone: \(r)")
    for bad in [DeleteExtra(system: .notion, type: "decisions", id: "", name: "x"),
                DeleteExtra(system: .notion, type: "decisions", id: "../users/me", name: "x"),
                DeleteExtra(system: .notion, type: "tasks", id: pageA, name: "x"),
                DeleteExtra(system: .hubspot, type: "decisions", id: pageA, name: "x")] {
        n = ExtrasNotion(); n.pages = [pageA: false]
        r = CallDeleteExtrasRun.notion(bad, transport: n)
        expect(r.isFailed && n.log.isEmpty, "PB-6 T9: a Notion extra with a bad id or type sends nothing: \(bad.type) \(bad.id) \(r)")
    }

    // the .notion.json entry of a deleted page goes; the others stay
    let links = #"{"decisions":{"ship the pilot in march":{"id":"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa","url":"https://www.notion.so/example"},"keep the scope":{"id":"cccccccccccccccccccccccccccccccc","url":""}},"risks":{"budget may slip":{"id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","url":""}}}"#
    let left = CallDeleteExtrasRun.removingNotionLink(Data(links.utf8), type: "decisions", id: pageA)
    let listed = CallDelete.notionExtras(left).map(\.name)
    expect(listed == ["keep the scope", "budget may slip"], "PB-6 T9: only the deleted page leaves .notion.json: \(listed)")
    expect(CallDeleteExtrasRun.removingNotionLink(Data(links.utf8), type: "risks", id: pageA) == nil
           && CallDeleteExtrasRun.removingNotionLink(Data("{not json".utf8), type: "decisions", id: pageA) == nil,
           "PB-6 T9: nothing is rewritten when the page is not listed or the file cannot be read")
    let fm = FileManager.default
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t9-\(UUID().uuidString)")
    try? fm.createDirectory(at: tmp, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: tmp) }
    let linksPath = tmp.appendingPathComponent("2026-12-04-1000-weekly-sync.notion.json").path
    expect(!CallDeleteExtrasRun.dropNotionLink(path: linksPath, type: "decisions", id: pageA) && !fm.fileExists(atPath: linksPath),
           "PB-6 T9: a .notion.json already in the Trash is not made again")
    fm.createFile(atPath: linksPath, contents: Data(links.utf8))
    expect(CallDeleteExtrasRun.dropNotionLink(path: linksPath, type: "decisions", id: pageA)
           && CallDelete.notionExtras(fm.contents(atPath: linksPath)).map(\.id) == ["cccccccccccccccccccccccccccccccc", pageB],
           "PB-6 T9: the file on disk loses the deleted page's entry")

    // MARK: test 16, HubSpot items
    func hub(_ objs: [String: String], portal: Int = 500) -> ExtrasHub { let h = ExtrasHub(); h.objects = objs; h.portal = portal; return h }
    func run(_ h: ExtrasHub, _ items: [DeleteExtra], abandoned: @escaping @Sendable () -> Bool = { false }) async -> [DeleteStepResult] {
        await CallDeleteExtrasRun.hubspot(items, connector: HubSpotConnector(transport: h, sleep: { _ in }), abandoned: abandoned)
    }
    let account = "GET /account-info/v3/details"
    // unchanged task, note and contact, and a created Meeting: all deleted; the Meeting is not read for a revision
    var h = hub(["tasks/301": rev, "notes/302": rev, "meetings/303": moved, "contacts/304": rev])
    var rs = await run(h, [task, note, meeting, contact])
    expect(rs == [.deleted, .deleted, .deleted, .deleted] && h.lock.withLock({ h.objects.isEmpty })
           && !h.lock.withLock({ h.log.contains("GET /crm/v3/objects/meetings/303") }),
           "PB-6 T9: unchanged items and a created Meeting are deleted after the portal check: \(rs) \(h.lock.withLock { h.log })")
    expect(h.lock.withLock({ h.log.prefix(3) }) == [account, "GET /crm/v3/objects/tasks/301", "DELETE /crm/v3/objects/tasks/301"],
           "PB-6 T9: the portal first, then the revision, then the DELETE: \(h.lock.withLock { h.log })")
    // another portal: no DELETE, nothing read
    h = hub(["tasks/301": rev, "meetings/303": rev], portal: 600)
    rs = await run(h, [task, meeting])
    expect(rs.allSatisfy(\.isFailed) && h.deletes.isEmpty && h.has("tasks/301") && h.has("meetings/303"),
           "PB-6 T9: items of another portal get no DELETE: \(rs) \(h.lock.withLock { h.log })")
    // an item with no portal or no id sends nothing at all
    var noPortal = task; noPortal.portal = ""
    var badID = task; badID.id = "301/../owners"
    h = hub(["tasks/301": rev])
    rs = await run(h, [noPortal, badID])
    expect(rs.allSatisfy(\.isFailed) && h.lock.withLock({ h.log.isEmpty }), "PB-6 T9: no portal or a bad id sends nothing: \(rs)")
    // a revision that moved, or none logged: failed with the changed reason and kept
    var noRev = contact; noRev.revision = ""
    h = hub(["tasks/301": moved, "contacts/304": rev])
    rs = await run(h, [task, noRev])
    expect(rs == [.failed(CallDeleteExtrasRun.changed), .failed(CallDeleteExtrasRun.changed)] && h.deletes.isEmpty
           && h.has("tasks/301") && h.has("contacts/304"),
           "PB-6 T9: an item changed in HubSpot since Pacenote wrote it, or with no revision, is failed and kept: \(rs)")
    expect(!h.lock.withLock({ h.log.contains("GET /crm/v3/objects/contacts/304") }), "PB-6 T9: an item with no revision is refused before any read")
    // a 404 after the portal check (on the read or on the DELETE): already gone
    h = hub(["meetings/303": rev])
    rs = await run(h, [task, meeting])
    expect(rs == [.alreadyGone, .deleted], "PB-6 T9: a task HubSpot no longer has is already gone: \(rs)")
    h = hub(["notes/302": rev]); h.over = ["DELETE /crm/v3/objects/notes/302": (404, ["message": "resource not found"])]
    rs = await run(h, [note])
    expect(rs == [.alreadyGone], "PB-6 T9: a 404 on the DELETE after the checks is already gone: \(rs)")
    // a refused DELETE is failed with HubSpot's text; the portal read failing is failed too
    h = hub(["tasks/301": rev]); h.over = ["DELETE /crm/v3/objects/tasks/301": (502, ["message": "Bad gateway"])]
    rs = await run(h, [task])
    expect(rs == [.failed("Bad gateway")] && h.has("tasks/301"), "PB-6 T9: a 5xx on the DELETE is failed: \(rs)")
    h = hub(["tasks/301": rev]); h.over = [account: (401, [:])]
    rs = await run(h, [task])
    expect(rs.allSatisfy(\.isFailed) && h.deletes.isEmpty, "PB-6 T9: a key HubSpot refuses deletes nothing: \(rs)")
    // a stopped wait sends nothing more
    h = hub(["tasks/301": rev])
    rs = await run(h, [task], abandoned: { true })
    expect(rs == [.failed(CallDeleteHubSpot.timedOut)] && h.lock.withLock({ h.log.isEmpty }), "PB-6 T9: an abandoned run sends nothing: \(rs)")

    // a deleted item is marked undone in the log, so it is not listed again; its updates are not undone twice
    let t0 = Date(timeIntervalSince1970: 1_780_000_000)
    let log = [CRMSyncEntry(at: t0, object: "tasks", action: "create", source: "auto", hubspotId: "301", revision: rev, portal: "500", label: "Send the proposal"),
               CRMSyncEntry(at: t0.addingTimeInterval(60), object: "tasks", action: "update", source: "click", hubspotId: "301", old: ["hs_task_status": "NOT_STARTED"], revision: moved, portal: "500"),
               CRMSyncEntry(at: t0, object: "notes", action: "create", source: "click", hubspotId: "302", revision: rev, portal: "500")]
    let marked = CRMSyncLog.markGone(log, object: "tasks", hubspotId: "301")
    expect(marked.filter { $0.hubspotId == "301" }.allSatisfy(\.undone) && !marked[2].undone && marked.count == log.count,
           "PB-6 T9: every good line of the deleted object is marked undone, other objects stay, no line added")
    expect(CallDelete.hubspotExtras(marked).map(\.id) == ["302"], "PB-6 T9: a deleted item is no longer listed as an extra")
    let stem = tmp.appendingPathComponent("2026-12-04-1000-weekly-sync").path
    let logPath = CRMSyncLog.path(stem: stem)
    expect(!CRMSyncLog.recordGone(object: "tasks", hubspotId: "301", stem: stem) && !fm.fileExists(atPath: logPath),
           "PB-6 T9: a sync log already in the Trash is not made again")
    fm.createFile(atPath: logPath, contents: Data("{not json".utf8))
    expect(!CRMSyncLog.recordGone(object: "tasks", hubspotId: "301", stem: stem)
           && fm.contents(atPath: logPath) == Data("{not json".utf8), "PB-6 T9: an unreadable sync log is left as it is")
    try? fm.removeItem(atPath: logPath)
    CRMSyncLog.save(log, path: logPath)
    expect(CRMSyncLog.recordGone(object: "notes", hubspotId: "302", stem: stem)
           && CallDelete.hubspotExtras(CRMSyncLog.load(path: logPath)).map(\.id) == ["301"], "PB-6 T9: the log on disk marks the deleted note")

    // MARK: test 16, through the runner
    let dir = tmp.appendingPathComponent("support")
    func off<T>(_ work: @escaping () -> T) async -> T {
        await withCheckedContinuation { k in DeleteStore.queue.async { k.resume(returning: work()) } }
    }
    func ran(_ o: DeleteRunOutcome) -> DeleteJournalEntry? { if case .ran(let e) = o { return e }; return nil }
    let key = "2026-12-04-1000-weekly-sync"
    var ids = DeleteIDs(); ids.hubspotCallID = "901"; ids.hubspotPortalID = "500"; ids.notionPageID = pageA; ids.notionKind = .ownPage
    ids.files = ["/Users/example/Calls/acme/live/2026-12-04-weekly-sync/2026-12-04-1000-weekly-sync.md"]
    ids.extras = [task, meeting, decision, risk]

    // the boxes off: the journal holds no system, nothing touches an extra
    var x = FakeExtrasExecutor()
    var e = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Mike", plan: [.hubspot, .notion, .local, .pacenote], ids: ids)
    var out = ran(await off { CallDeleteRunner.runNow(e, dir: dir, executor: x) })
    expect(out != nil && x.items.isEmpty && x.steps == ["hubspot", "notion", "local", "pacenote"],
           "PB-6 T9: with the boxes off no extra is touched: \(x.steps)")

    // both boxes on: each system's extras just before its parent place, then the rest; the ledger marks both deleted
    // (the local files stay here, so the Send it again checks below can lift: a call whose files went is never lifted)
    let key2 = "2026-12-04-1100-design-review"
    x = FakeExtrasExecutor()
    e = DeleteJournalEntry(callKey: key2, project: "acme", title: "Design review", plan: [.server, .notion, .hubspot],
                           ids: ids, extras: [.notion, .hubspot])
    expect(e.extras == [.hubspot, .notion], "PB-6 T9: the journal keeps the extras in the run order")
    out = ran(await off { CallDeleteRunner.runNow(e, dir: dir, executor: x) })
    expect(x.steps == ["x:hubspot", "hubspot", "x:notion", "notion", "server"],
           "PB-6 T9: extras go before their parent place: \(x.steps)")
    let key5 = "2026-12-04-1400-retro"
    x = FakeExtrasExecutor()
    _ = await off { CallDeleteRunner.runNow(DeleteJournalEntry(callKey: key5, project: "acme", title: "Retro", plan: [.pacenote, .local],
                                                               ids: ids, extras: [.notion]), dir: dir, executor: x) }
    expect(x.steps == ["x:notion", "local", "pacenote"], "PB-6 T9: extras go before the local files and the record: \(x.steps)")
    var led = DeleteStore.readLedger(dir: dir)
    expect(out?.hasWork == false && led?.row(key2)?.extrasMark(.hubspot)?.state == .deleted
           && led?.row(key2)?.extrasMark(.notion)?.state == .deleted && DeleteStore.readJournal(dir: dir)?.entries.isEmpty == true,
           "PB-6 T9: a full run sets both extras marks deleted and leaves no journal entry")

    // an extras-only delete (no place ticked) runs; a failed item stays pending with Retry; Retry runs only that item
    let key3 = "2026-12-04-1200-pricing-call"
    x = FakeExtrasExecutor()
    x.answer = { $0.id == "303" ? .failed("Bad gateway") : .deleted }
    e = DeleteJournalEntry(callKey: key3, project: "acme", title: "Pricing call", plan: [], ids: ids, extras: [.hubspot])
    out = ran(await off { CallDeleteRunner.runNow(e, dir: dir, executor: x) })
    led = DeleteStore.readLedger(dir: dir)
    expect(out?.result(task) == .deleted && out?.result(meeting) == .failed("Bad gateway") && x.steps == ["x:hubspot"]
           && out?.toRunExtras.map(\.id) == ["303"] && led?.row(key3)?.extrasMark(.hubspot)?.state == .pending
           && led?.row(key3)?.extrasMark(.notion) == nil,
           "PB-6 T9: an extras-only delete runs; a failed item keeps the system pending: \(x.steps) \(String(describing: out?.extraResults))")
    // Retry after the sidecars went to the Trash: the journal's copy is all it reads
    x = FakeExtrasExecutor()
    out = ran(await off { CallDeleteRunner.retryNow(entryID: e.id, dir: dir, executor: x) })
    led = DeleteStore.readLedger(dir: dir)
    expect(x.items == ["meetings/303"] && out?.hasWork == false && led?.row(key3)?.extrasMark(.hubspot)?.state == .deleted,
           "PB-6 T9: Retry runs only the failed item, with the journal's ids: \(x.items)")

    // Cancel: a system with one item gone stays marked deleted (the next run would make it again); one with none is dropped
    let key4 = "2026-12-04-1300-kickoff"
    x = FakeExtrasExecutor()
    x.answer = { $0.id == "303" || $0.system == .notion ? .failed("offline") : .deleted }
    e = DeleteJournalEntry(callKey: key4, project: "acme", title: "Kickoff", plan: [], ids: ids, extras: [.hubspot, .notion])
    _ = await off { CallDeleteRunner.runNow(e, dir: dir, executor: x) }
    let cancelled = await off { CallDeleteRunner.cancelNow(entryID: e.id, dir: dir) }
    led = DeleteStore.readLedger(dir: dir)
    expect(cancelled && led?.row(key4)?.extrasMark(.hubspot)?.state == .deleted && led?.row(key4)?.extrasMark(.notion) == nil,
           "PB-6 T9: Cancel keeps a system with a deleted item and drops one with none: \(String(describing: led?.row(key4)))")

    // an older journal with no extras fields still reads; a damaged result is failed (Retry)
    let old = try? JSONDecoder().decode(DeleteJournalEntry.self, from: Data(#"{"id":"e1","callKey":"k","plan":["notion"]}"#.utf8))
    expect(old?.extras == [] && old?.extraResults == [:] && old?.hasWork == true, "PB-6 T9: a journal written before T9 still reads")

    // MARK: test 17, the re-creation block
    // the ledger read again from disk (a restart): the deleted system refuses; the other system is not touched
    let reread = DeleteStore.readLedger(dir: dir)
    expect(CallDeleteGate.decide(reread, key: key3, extras: .hubspot) == .deleted(reread?.row(key3)?.extrasMark(.hubspot)?.at ?? .distantPast)
           && CallDeleteGate.decide(reread, key: key3, extras: .notion) == .allow,
           "PB-6 T9: after a restart the HubSpot extras of the key are refused, Notion's are not")
    expect(CallDeleteGate.decide(reread, key: key2, extras: .notion) != .allow && CallDeleteGate.decide(reread, key: "2026-12-05-0900-other", extras: .notion) == .allow,
           "PB-6 T9: only the deleted call's key is blocked")
    var pend = DeletedCallLedger(); pend.rows = [DeletedCallRow(key: key, places: [ExtraSystem.notion.ledgerKey: DeleteLedgerMark(state: .pending, at: t0)])]
    expect(CallDeleteGate.decide(pend, key: key, extras: .notion) == .pending, "PB-6 T9: a pending extras delete blocks every writer")
    pend.rows[0].places[DeletePlace.local.rawValue] = DeleteLedgerMark(state: .deleted, at: t0)
    expect(CallDeleteGate.decide(pend, key: key, extras: .hubspot) == .callDeleted, "PB-6 T9: a call whose files were deleted makes no extras")
    expect(CallDeleteGate.decide(nil, key: key, extras: .hubspot) == .unreadable, "PB-6 T9: an unreadable ledger blocks the extras")
    // Send it again? Yes lifts only that system's extras of that call; the places stay
    let lifted = await off { CallDeleteGate.liftExtrasNow(key: key2, extras: .notion, dir: dir) }
    led = DeleteStore.readLedger(dir: dir)
    expect(lifted && led?.row(key2)?.extrasMark(.notion) == nil && led?.row(key2)?.extrasMark(.hubspot)?.state == .deleted
           && led?.isDeleted(key2, .notion) == true, "PB-6 T9: Send it again lifts only that system's extras: \(String(describing: led?.row(key2)))")
    let pendingLift = await off { CallDeleteGate.liftExtrasNow(key: key4, extras: .notion, dir: dir) }
    expect(!pendingLift, "PB-6 T9: nothing to lift is not a lift")
    let onMain = await MainActor.run { CallDeleteGate.liftExtrasNow(key: key2, extras: .hubspot, dir: dir) }
    expect(!onMain, "PB-6 T9: no lift on the main thread")
    // a place lift leaves the extras mark (and the other way round)
    let placeLift = await off { CallDeleteGate.liftNow(key: key2, place: .hubspot, dir: dir) }
    led = DeleteStore.readLedger(dir: dir)
    expect(placeLift && led?.row(key2)?.extrasMark(.hubspot)?.state == .deleted, "PB-6 T9: lifting the Call place keeps the HubSpot extras mark")

    callDeleteExtrasRunAppPB6()
}

/// The app side, read as source (CoreChecks does not link the app): the extras step and the writers that ask the
/// extras gate before they make a decision, risk, task, note, Meeting or contact for a call.
func callDeleteExtrasRunAppPB6() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let app = src.appendingPathComponent("LiveTips")
    func read(_ n: String) -> String { (try? String(contentsOf: app.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    func body(_ t: String, _ sig: String) -> String {
        guard let r = t.range(of: sig) else { return "" }
        return String(t[r.lowerBound...].prefix(2400))
    }
    func before(_ t: String, _ a: String, _ b: String) -> Bool {
        guard let ra = t.range(of: a), let rb = t.range(of: b) else { return false }
        return ra.lowerBound < rb.lowerBound
    }
    let step = read("CallDeleteExtrasStep.swift")
    expect(step.contains("if Thread.isMainThread { return items.map { _ in .failed(\"main thread\") } }"), "PB-6 T9: the extras step refuses on the main thread")
    expect(step.contains("CallDeleteExtrasRun.notion(") && step.contains("CallDeleteExtrasRun.hubspot(") && step.contains("abandoned: { stop.isSet }"),
           "PB-6 T9: the step runs the core logic and stops a late run after its wait")
    expect(step.contains("CallDeleteExtrasRun.dropNotionLink(") && step.contains("CRMSyncLog.recordGone(")
           && step.contains("NotionAutoAdd.snapshotOffMain(") && step.contains("NotionLinksVersion.shared.bump()"),
           "PB-6 T9: after a delete the .notion.json entry goes, the log line is marked, the decision snapshot is refreshed")
    expect(step.contains("CRMTimelineLogger.forget(type: \"meetings\"") && step.contains("CRMPeopleFlow.forget(type: \"contacts\""),
           "PB-6 T9: a deleted Meeting or contact leaves the call's link, as Undo does")

    let auto = body(read("NotionDecisions.swift"), "private static func add(file: String, kinds: Set<String>)")
    expect(before(auto, "CallWriteGate.autoExtras(file: file, system: .notion", "addNow("), "PB-6 T9: the automatic decision and risk add asks the extras gate first")
    let page = read("CallPage.swift")
    expect(page.components(separatedBy: "CallWriteGate.manualExtras(file: file, system: .notion, origin: .window) { addDecisions(").count - 1 == 2
           && page.contains("CallWriteGate.manualExtras(file: file, system: .notion, origin: .window) { addRiskNow("),
           "PB-6 T9: Add to register on the call page asks Send it again? for deleted extras")
    let tasks = body(read("HubSpotTasks.swift"), "func afterCall(file: String)")
    expect(before(tasks, "CallWriteGate.autoExtras(file: file, system: .hubspot", "flow.afterCall("), "PB-6 T9: the HubSpot tasks after a call ask the extras gate")
    let flow = read("CRMFlow.swift")
    let send = body(flow, "@MainActor private static func send(_ file: String, source: String, bound: String?)")
    expect(before(send, "CallWriteGate.autoExtras(file: file, system: .hubspot", "CRMPeopleFlow.auto("), "PB-6 T9: Auto makes no contacts for deleted extras")
    // fix round 1: only contacts are extras (spec D2); companies and leads still go
    expect(send.contains("callWritten: cfg.autoWrites(.calls), contacts: contacts)")
           && body(read("CRMPeopleFlow.swift"), "static func auto(file: String").contains("contacts: cfg.autoCreateContacts && contacts,"),
           "PB-6 T9: the extras gate stops Auto's contacts only, not companies or leads")
    expect(body(flow, "    func apply() {").contains("CallWriteGate.manualExtras(file: file, system: .hubspot, makes: makes, origin: .window) { applyNow() }"),
           "PB-6 T9: Apply asks Send it again? when a row would make an object again")
    let lifting = ((try? FileManager.default.contentsOfDirectory(atPath: app.path)) ?? []).filter { read($0).contains("CallDeleteGate.liftExtrasNow(") }
    expect(lifting == ["CallWriteGate.swift"], "PB-6 T9: only the Send it again answer lifts the extras: \(lifting)")

    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    let roots: Set<String> = ["CallDeleteExtrasStep.run", "CallWriteGate.extrasDecision", "CallWriteGate.autoExtras",
                              "CallWriteGate.manualExtras", "CallWriteGate.liftExtras"]
    for name in roots { expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T9: the guard indexes \(name)") }
    for h in MainThreadCallGraph.hits(sources: tree, roots: roots) {
        expect(false, "PB-6 T9: \(h.root) touches the file system on the main thread: \(h.path)")
    }
}
