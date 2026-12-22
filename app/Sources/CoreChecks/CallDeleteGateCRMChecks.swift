import Foundation
import LiveTipsCore

/// PB-6 T4b: the HubSpot, server and Drive gates (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3 "Where the check
/// sits" and "Lifting"; test 8, HubSpot, server and default-delete part). The Call write is checked inside its
/// `CRMCallQueue` turn with a fake connector; the server sync and the Drive upload live in the app target, so their
/// wiring is checked by reading the sources, as the Notion writers are (T4a).
func callDeleteGateCRMPB6() async {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t4b-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: dir) }
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)

    /// Work on the delete queue (the gate refuses on the main thread, where CoreChecks run).
    func off<T>(_ work: @escaping () -> T) async -> T {
        await withCheckedContinuation { k in DeleteStore.queue.async { k.resume(returning: work()) } }
    }
    func run(_ key: String, _ plan: [DeletePlace], _ answers: [DeletePlace: DeleteStepResult] = [:]) async -> DeleteJournalEntry? {
        var ids = DeleteIDs()
        ids.hubspotCallID = "901"; ids.hubspotPortalID = "500"; ids.serverCallID = "c-77"
        let e = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Mike", plan: plan, ids: ids)
        let f = FakeDeleteExecutor(dir: dir, answers: answers)
        if case .ran(let r) = await off({ CallDeleteRunner.runNow(e, dir: dir, executor: f) }) { return r }
        return nil
    }
    func gate(_ key: String, _ p: DeletePlace?) async -> DeleteGateDecision { await off { CallDeleteGate.checkNow(key: key, place: p, dir: dir) } }
    func lift(_ key: String, _ p: DeletePlace) async -> Bool { await off { CallDeleteGate.liftNow(key: key, place: p, dir: dir) } }

    // the pure part: a copy with no place of its own (Drive, D3) is blocked only by `local`; the manual step
    let at = Date(timeIntervalSince1970: 1_780_000_000)
    _ = await run("k-local", [.local, .pacenote])
    _ = await run("k-hub", [.hubspot])
    let led = DeleteStore.readLedger(dir: dir)
    expect(CallDeleteGate.decide(led, key: "k-local", place: nil) == .callDeleted, "PB-6 T4b: a call whose files were deleted is never uploaded to Drive again")
    expect(CallDeleteGate.decide(led, key: "k-hub", place: nil) == .allow, "PB-6 T4b: a HubSpot delete does not stop the Drive copy")
    expect(CallDeleteGate.decide(led, key: "k-none", place: nil) == .allow, "PB-6 T4b: a call not in the ledger goes to Drive")
    expect(CallDeleteGate.decide(nil, key: "k-none", place: nil) == .unreadable, "PB-6 T4b: an unreadable ledger stops the Drive copy too")
    // fix round 1: a refused Drive upload leaves the queue only when the call was deleted; an unreadable ledger keeps
    // (or puts) it in the queue, so the next launch tries again instead of dropping it for good
    expect(!CallDeleteGate.retriesLater(.callDeleted), "PB-6 T4b r1: a deleted call leaves the Drive queue")
    expect(CallDeleteGate.retriesLater(.unreadable), "PB-6 T4b r1: an unreadable ledger keeps the call in the Drive queue")
    expect(CallDeleteGate.retriesLater(CallDeleteGate.decide(nil, key: "k-none", place: nil)), "PB-6 T4b r1: a damaged ledger is retried later")
    expect(!CallDeleteGate.retriesLater(CallDeleteGate.decide(led, key: "k-local", place: nil)), "PB-6 T4b r1: the default delete drops the Drive retry")
    typealias S = DeleteManualStep
    expect(CallDeleteGate.manualStep(.allow, writesPlace: true) == S.go, "PB-6 T4b: manual, allowed: go")
    expect(CallDeleteGate.manualStep(.deleted(at), writesPlace: true) == S.ask(at), "PB-6 T4b: manual, place deleted: ask Send it again")
    expect(CallDeleteGate.manualStep(.deleted(at), writesPlace: false) == S.go, "PB-6 T4b: Apply without the Call row does not ask about the Call")
    expect(CallDeleteGate.manualStep(.pending, writesPlace: true) == S.refuse, "PB-6 T4b: manual, deletion running or failed: refused")
    expect(CallDeleteGate.manualStep(.pending, writesPlace: false) == S.go, "PB-6 T4b: a pending Call delete does not stop the other rows of Apply")
    expect(CallDeleteGate.manualStep(.callDeleted, writesPlace: false) == S.refuse && CallDeleteGate.manualStep(.callDeleted, writesPlace: true) == S.refuse,
           "PB-6 T4b: a call whose files were deleted is refused for every manual write")
    expect(CallDeleteGate.manualStep(.unreadable, writesPlace: false) == S.refuse, "PB-6 T4b: an unreadable ledger refuses manual writes")

    // HubSpot: the Call write is checked when its turn comes. The queue key is the HubSpot call key, never the ledger's:
    // the gate gets the call's own stem from the app.
    let hsKey = "22222222-2222-2222-2222-222222222222"
    let entry = CRMCallLog(key: hsKey, title: "Orbit renewal", start: at, durationMs: 1_800_000, direction: "OUTBOUND",
                           body: CRMCallLog.body(summary: ["Budget approved"], nextSteps: [], participants: ["Emily Clark"], link: "", key: hsKey))
    final class Stored { var id = "" }
    func posts(_ t: FakeHubSpotCalls) -> Int { t.lock.withLock { t.log.filter { $0 == "POST /crm/v3/objects/calls" }.count } }
    func refused(_ e: Error?) -> Bool { (e as? CRMError).map { $0.code == CRMCallSync.deletedCode && $0.scope == CRMCallSync.deletedScope } ?? false }
    /// One Auto or Update write of the Call, both paths (the plain write and the write with the deal move).
    func write(stem: String, deal: Bool, queue: CRMCallQueue = CRMCallQueue()) async -> (sent: Int, error: Error?) {
        let t = FakeHubSpotCalls(), c = HubSpotConnector(transport: t, sleep: { _ in }), s = Stored()
        let tg = CRMCallTarget(portalId: "500", callKey: hsKey)
        do {
            if deal {
                _ = try await CRMCallDeal.write(entry, connector: c, queue: queue, fallback: (tg, ""),
                                                gate: { await gate(stem, .hubspot) },
                                                load: { (tg, "") }, save: { id, _ in s.id = id })
            } else {
                _ = try await CRMCallSync.log(entry, connector: c, queue: queue, fallback: tg,
                                              gate: { await gate(stem, .hubspot) },
                                              load: { CRMCallTarget(callId: s.id, portalId: "500", callKey: hsKey) }, save: { s.id = $0 })
            }
            return (posts(t), nil)
        } catch { return (t.lock.withLock { t.log.count }, error) }     // a refusal sends nothing at all, not even the portal read
    }

    let stem = "2026-12-04-1000-weekly-sync"
    let ran = await run(stem, [.hubspot])
    expect(ran != nil, "PB-6 T4b: a HubSpot-only delete runs")
    expect(DeleteStore.readJournal(dir: dir)?.entries.isEmpty == true, "PB-6 T4b: the full delete leaves no journal entry")
    for deal in [false, true] {
        let w = await write(stem: stem, deal: deal)
        expect(refused(w.error) && w.sent == 0, "PB-6 T4b: after the delete (ledger read from disk) \(deal ? "the write with the deal" : "Auto") sends nothing to HubSpot: \(w)")
    }
    let other = await write(stem: "2026-12-04-1100-other-call", deal: false)
    expect(other.error == nil && other.sent == 1, "PB-6 T4b: another call's Call is written")

    let stemP = "2026-12-04-1200-intro"
    _ = await run(stemP, [.hubspot], [.hubspot: .failed("HubSpot answered 500")])
    let wp = await write(stem: stemP, deal: true)
    expect(refused(wp.error) && wp.sent == 0, "PB-6 T4b: a failed HubSpot delete (pending) keeps the Call write refused")
    let liftedP = await lift(stemP, .hubspot)
    expect(!liftedP, "PB-6 T4b: a pending HubSpot place is not lifted")

    // a default delete (local and Pacenote, HubSpot not ticked) blocks the HubSpot write and the server sync, also after
    // a Put Back (the files come back, the ledger stays)
    let stemL = "2026-12-04-1300-retro"
    _ = await run(stemL, [.local, .pacenote])
    let wl = await write(stem: stemL, deal: false)
    expect(refused(wl.error) && wl.sent == 0, "PB-6 T4b: a call whose files were deleted is never written to HubSpot again")
    let gLS = await gate(stemL, .server), gLD = await gate(stemL, nil)
    expect(gLS == .callDeleted && gLD == .callDeleted, "PB-6 T4b: the default delete blocks the server sync and the Drive upload")
    let lLH = await lift(stemL, .hubspot), lLS = await lift(stemL, .server)
    expect(!lLH && !lLS, "PB-6 T4b: Send it again does not lift a call whose files were deleted")

    // the server place: deleted blocks the sync; Send it again lifts only the server
    let stemS = "2026-12-04-1400-pipeline-review"
    _ = await run(stemS, [.server, .hubspot])
    if case .deleted = await gate(stemS, .server) {} else { expect(false, "PB-6 T4b: a server delete blocks the sync of the call") }
    let lSS = await lift(stemS, .server), gSS = await gate(stemS, .server)
    expect(lSS && gSS == .allow, "PB-6 T4b: Send it again lifts the server place")
    let ws = await write(stem: stemS, deal: false)
    expect(refused(ws.error) && ws.sent == 0, "PB-6 T4b: lifting the server leaves the HubSpot place deleted")
    let lSH = await lift(stemS, .hubspot)
    expect(lSH, "PB-6 T4b: Send it again lifts the HubSpot place")
    let wsl = await write(stem: stemS, deal: true)
    expect(wsl.error == nil && wsl.sent == 1, "PB-6 T4b: after the lift the Call is written again: \(wsl)")

    // the gate is asked when the turn comes: a delete that starts while a write waits for its turn stops that write
    let stemQ = "2026-12-04-1500-kickoff"
    let q = CRMCallQueue(), held = FakeHubSpotCalls(); held.hold = true
    let first = Task { try? await CRMCallSync.log(entry, connector: HubSpotConnector(transport: held, sleep: { _ in }), queue: q,
                                                  fallback: CRMCallTarget(portalId: "500", callKey: hsKey),
                                                  gate: { .allow }, load: { nil }, save: { _ in }) }
    for _ in 0..<5000 where !held.lock.withLock({ held.holding }) { try? await Task.sleep(nanoseconds: 1_000_000) }
    let second = Task { await write(stem: stemQ, deal: false, queue: q) }
    try? await Task.sleep(nanoseconds: 20_000_000)
    _ = await run(stemQ, [.hubspot], [.hubspot: .failed("HubSpot answered 500")])
    held.lock.withLock { held.hold = false }
    _ = await first.value
    let wq = await second.value
    expect(refused(wq.error) && wq.sent == 0, "PB-6 T4b: a write queued before the delete is refused when its turn comes")

    callDeleteGateCRMWritersPB6()
    callDeleteGateCRMMainThreadPB6()
}

/// The wiring in the app: every Call write passes the gate, the automatic writers ask it, the manual ones ask "Send it
/// again?" through it, and nothing writes the Call around `CRMCallQueue`.
func callDeleteGateCRMWritersPB6() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let app = src.appendingPathComponent("LiveTips"), core = src.appendingPathComponent("LiveTipsCore")
    func names(_ d: URL) -> [String] { ((try? FileManager.default.contentsOfDirectory(atPath: d.path)) ?? []).filter { $0.hasSuffix(".swift") }.sorted() }
    func read(_ d: URL, _ n: String) -> String { (try? String(contentsOf: d.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    /// The function that starts with `marker`, to its closing brace (the body opens at the first `{` outside the
    /// parameter list, so a default closure such as `= { true }` is not taken for it).
    func body(_ text: String, _ marker: String) -> String {
        guard let r = text.range(of: marker) else { return "" }
        let s = Array(text[r.lowerBound...].utf8)
        var paren = 0, depth = 0, i = 0, opened = false
        while i < s.count {
            let c = s[i]
            if !opened { if c == 40 { paren += 1 } else if c == 41 { paren -= 1 } }
            if c == 123 && (opened || paren == 0) { depth += 1; opened = true }
            else if c == 125 && opened { depth -= 1; if depth == 0 { break } }
            i += 1
        }
        return String(decoding: s[0..<min(i + 1, s.count)], as: UTF8.self)
    }
    func before(_ text: String, _ a: String, _ b: String) -> Bool {
        guard let x = text.range(of: a), let y = text.range(of: b) else { return false }
        return x.lowerBound < y.lowerBound
    }
    func count(_ text: String, _ token: String) -> Int { text.components(separatedBy: token).count - 1 }

    // the Call is written only inside the two queued writes
    var upserts: [String: Int] = [:]
    for n in names(core) { let c = count(read(core, n), ".upsertCall("); if c > 0 { upserts[n] = c } }
    for n in names(app) { let c = count(read(app, n), ".upsertCall("); if c > 0 { upserts["app/" + n] = c } }
    expect(upserts == ["CRM.swift": 1, "CRMDeals.swift": 2], "PB-6 T4b: the Call is written only by CRMCallSync.log and CRMCallDeal.write: \(upserts)")
    let crm = read(core, "CRM.swift"), deals = read(core, "CRMDeals.swift")
    let logBody = body(crm, "public static func log(_ entry: CRMCallLog"), dealBody = body(deals, "public static func write(_ entry: CRMCallLog")
    expect(before(logBody, "queue.run(", "checkGate(gate)") && before(logBody, "checkGate(gate)", "CRMPortal.verify(")
           && before(logBody, "checkGate(gate)", ".upsertCall("),
           "PB-6 T4b: CRMCallSync.log asks the gate inside its turn, before the Call is written")
    expect(before(dealBody, "queue.run(", "checkGate(gate)") && before(dealBody, "checkGate(gate)", "CRMPortal.verify(")
           && before(dealBody, "checkGate(gate)", ".upsertCall("),
           "PB-6 T4b: CRMCallDeal.write asks the gate inside its turn, before the Call is written")

    // every app caller of the two writes hands in the gate of the call's own stem
    var callers: [String: Int] = [:], ungated: [String] = []
    for n in names(app) {
        let t = read(app, n)
        for token in ["CRMCallSync.log(", "CRMCallDeal.write("] {
            var rest = Substring(t)
            while let r = rest.range(of: token) {
                callers[n + " " + token, default: 0] += 1
                let call = String(rest[r.lowerBound...].prefix(600))
                if !call.contains("gate: { await CallWriteGate.decision(file: base, place: .hubspot) }") { ungated.append(n + " " + token) }
                rest = rest[r.upperBound...]
            }
        }
    }
    expect(callers == ["CRMFlow.swift CRMCallSync.log(": 1, "CRMDealsFlow.swift CRMCallDeal.write(": 1], "PB-6 T4b: the app's Call writers: \(callers)")
    expect(ungated.isEmpty, "PB-6 T4b: every Call write passes the gate of the call's stem: \(ungated)")

    // the automatic HubSpot writers: Auto's people before the Call, the tasks after the call (their extras mark: T9 checks)
    let flow = read(app, "CRMFlow.swift")
    let send = body(flow, "@MainActor private static func send(_ file: String, source: String, bound: String?)")
    expect(before(send, "CallWriteGate.auto(file: file, place: nil", "CRMPeopleFlow.auto("),
           "PB-6 T4b: Auto creates no people for a call whose files were deleted")
    expect(send.contains("CRMCallSync.deletedScope"), "PB-6 T4b: a refused Call write is told apart from a failed one")
    let tasks = body(read(app, "HubSpotTasks.swift"), "func afterCall(file: String)")
    expect(before(tasks, "CallWriteGate.auto(file: file, place: nil", "flow.afterCall("), "PB-6 T4b: the tasks after the call ask the gate first")
    // the manual HubSpot writers ask Send it again? (Retry of the Call in the sync log, Apply in Update HubSpot)
    let retry = body(read(app, "HubSpotSync.swift"), "func retry(_ e: CRMSyncEntry)")
    expect(before(retry, "CallWriteGate.manual(file: file, place: .hubspot", "CRMCallLogger.run(file, source: \"retry\""),
           "PB-6 T4b: Retry of the Call asks the gate first")
    let apply = body(flow, "    func apply() {")
    expect(apply.contains("CallWriteGate.manual(file: file, place: .hubspot, writesPlace: callOn") && apply.contains("applyNow()"),
           "PB-6 T4b: Apply in Update HubSpot asks the gate first")

    // the server sync: `sync` and `run` both ask the gate before anything is sent; Retry and Allow are manual
    let svc = read(app, "CallSyncService.swift")
    let sync = body(svc, "func sync(_ t: String) {"), runB = body(svc, "private func run(_ t: String, project p: Project) async -> Bool")
    expect(before(sync, "CallWriteGate.auto(file: t, place: .server", "await run(t, project: p)"), "PB-6 T4b: sync asks the gate before it runs")
    expect(before(runB, "CallWriteGate.auto(file: t, place: .server", "await push("), "PB-6 T4b: run asks the gate before the push")
    let row = read(app, "ServerSyncRow.swift")
    expect(row.contains("CallWriteGate.manual(file: file, place: .server, origin: .window) { sync.syncNow(file) }")
           && row.contains("CallWriteGate.manual(file: file, place: .server, origin: .window) { sync.setSkip(false, transcript: file) }"),
           "PB-6 T4b: Retry and Allow on the call page ask Send it again?")

    // the Drive upload: the recording parts and the transcript copy, automatic or the call page's button
    let drive = read(app, "DriveRecordings.swift")
    let up = body(drive, "func upload(transcript t: String, auto: Bool = false)")
    expect(before(up, "CallWriteGate.autoDecision(file: t, place: nil", "uploadParts("), "PB-6 T4b: the recording upload asks the gate first")
    expect(up.contains("if CallDeleteGate.retriesLater(d) { enqueue(t) } else { dequeue(t) }") && up.contains("call.delete.notSent"),
           "PB-6 T4b r1: a refused upload leaves the queue only for a deleted call (an unreadable ledger keeps it) and the button says why")
    let tr = body(drive, "func syncTranscript(_ t: String, create: Bool)")
    expect(before(tr, "CallWriteGate.auto(file: t, place: nil", "sendTranscript("), "PB-6 T4b: the transcript copy asks the gate first")
    let ren = body(drive, "func renamed(file t: String, title: String)")
    expect(before(ren, "CallWriteGate.auto(file: t, place: nil", "renameParts("), "PB-6 T4b: the rename of the Drive copies asks the gate first")
    expect(body(read(app, "CRMFlow.swift"), "    func applyNow() {").contains("guard !busy else { return }"), "PB-6 T4b: a second Apply while the gate answers starts nothing")
    expect(!flow.contains("(cause as? CRMError)?.code == CRMCallSync.deletedCode ") && flow.contains("CRMCallSync.isRefusal(cause)"),
           "PB-6 T4b r1: Update HubSpot tells a refusal by code and scope, not by a 423 HubSpot could send")
    expect(CRMCallSync.isRefusal(CRMError(code: CRMCallSync.deletedCode, message: "x", scope: CRMCallSync.deletedScope))
           && !CRMCallSync.isRefusal(CRMError(code: 423, message: "Locked", scope: "")), "PB-6 T4b r1: a HubSpot 423 is not a refusal")

    // only the Send it again answers lift a place
    let lifting = names(app).filter { read(app, $0).contains("CallDeleteGate.liftNow(") }
    expect(lifting == ["CallWriteGate.swift", "NotionWriteGate.swift"], "PB-6 T4b: only the Send it again answers lift a place: \(lifting)")

    // the strings, en and uk together, no long dash
    let i18n = src.deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let d = (try? JSONSerialization.jsonObject(with: Data(contentsOf: i18n.appendingPathComponent(lang + ".json")))) as? [String: Any] ?? [:]
        for k in ["call.delete.place.serverFrom", "call.delete.place.serverTo"] {
            let v = d[k] as? String ?? ""
            expect(!v.isEmpty && !v.contains("\u{2014}"), "PB-6 T4b: \(lang) has \(k) with no long dash")
        }
    }
}

/// PB-6 T4b: the gate's entry points read the ledger on the delete queue, never on the main thread (PB-164 guard).
func callDeleteGateCRMMainThreadPB6() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    let entries: Set<String> = ["CallWriteGate.decision", "CallWriteGate.auto", "CallWriteGate.autoDecision", "CallWriteGate.manual", "CallWriteGate.lift"]
    for name in entries {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T4b: the guard indexes \(name)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries) {
        expect(false, "PB-6 T4b: \(h.root) touches the file system on the main thread: \(h.path)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries, primitives: MainThreadCallGraph.blockingPrimitives) {
        expect(false, "PB-6 T4b: \(h.root) waits for other work on the main thread: \(h.path)")
    }
}
