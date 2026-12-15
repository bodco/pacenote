import Foundation
import LiveTipsCore

/// PB-6 T7b: the HubSpot place of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 HubSpot; test 7):
/// the portal is checked before anything else and a link of another portal sends no DELETE; a 404 is already gone only
/// after the search by the Pacenote call id finds nothing, and a Call found under another id is deleted too; the step
/// takes the call's `CRMCallQueue` turn; the Call id is cleared only for what is gone. Real `HubSpotConnector` over the
/// fake HubSpot of the Call checks (`FakeHubSpotCalls`).
func callDeleteHubSpotPlacePB6() async {
    let hsKey = "33333333-3333-3333-3333-333333333333"
    let ext = CRMCallLog.externalId(hsKey)
    var ids = DeleteIDs(); ids.hubspotCallID = "901"; ids.hubspotPortalID = "500"; ids.hubspotCallKey = hsKey

    /// The fake HubSpot with answers that replace its own for one "METHOD path" (a failing search, a 403).
    final class Hub: CRMTransport {
        let fake = FakeHubSpotCalls()
        var over: [String: (Int, [String: Any])] = [:]
        func send(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> (Int, [String: Any], [String: String]) {
            if let o = fake.lock.withLock({ over[method + " " + path] }) {
                fake.lock.withLock { fake.log.append(method + " " + path) }
                return (o.0, o.1, [:])
            }
            return try await fake.send(method, path, body)
        }
        var log: [String] { fake.lock.withLock { fake.log } }
        var deletes: [String] { log.filter { $0.hasPrefix("DELETE ") } }
        func put(_ id: String, external: String) { fake.lock.withLock { fake.calls[id] = ["hs_call_external_id": external] } }
        func has(_ id: String) -> Bool { fake.lock.withLock { fake.calls[id] != nil } }
    }
    final class Gone { var ids: [String] = [] }
    func step(_ h: Hub, _ i: DeleteIDs, queue: CRMCallQueue = CRMCallQueue(), abandoned: @escaping @Sendable () -> Bool = { false }) async -> (DeleteStepResult, [String]) {
        let g = Gone()
        let r = await CallDeleteHubSpot.run(ids: i, connector: HubSpotConnector(transport: h, sleep: { _ in }), queue: queue,
                                            abandoned: abandoned, gone: { g.ids.append($0) })
        return (r, g.ids)
    }
    let account = "GET /account-info/v3/details", search = "POST /crm/v3/objects/calls/search"

    // the stored Call is live: the portal is read, then the Call is deleted; nothing is searched
    var h = Hub(); h.put("901", external: ext)
    var (r, gone) = await step(h, ids)
    expect(r == .deleted && h.log == [account, "DELETE /crm/v3/objects/calls/901"] && !h.has("901") && gone == ["901"],
           "PB-6 T7b: a live Call is deleted after the portal check: \(r) \(h.log) \(gone)")

    // a 404 with the search finding nothing: already gone, after exactly one search
    h = Hub()
    (r, gone) = await step(h, ids)
    expect(r == .alreadyGone && h.log == [account, "DELETE /crm/v3/objects/calls/901", search] && gone == ["901"],
           "PB-6 T7b: a 404 whose search finds nothing is already gone: \(r) \(h.log)")
    let sent = (h.fake.lock.withLock { h.fake.bodies.last })?["filterGroups"] as? [[String: Any]]
    let filter = ((sent?.first?["filters"]) as? [[String: Any]])?.first
    expect(filter?["propertyName"] as? String == "hs_call_external_id" && filter?["value"] as? String == ext,
           "PB-6 T7b: the search is by hs_call_external_id = pacenote:<HubSpot call key>")

    // a 404 whose search finds the Call under another id: that Call is deleted too
    h = Hub(); h.put("777", external: ext); h.put("555", external: "pacenote:another-call")
    (r, gone) = await step(h, ids)
    expect(r == .deleted && h.deletes == ["DELETE /crm/v3/objects/calls/901", "DELETE /crm/v3/objects/calls/777"]
           && !h.has("777") && h.has("555") && gone == ["901", "777"],
           "PB-6 T7b: a 404 whose search finds the Call under another id deletes that Call, and only it: \(r) \(h.deletes) \(gone)")
    // the found Call is gone by the time of its DELETE: already gone
    h = Hub(); h.put("777", external: ext); h.over = ["DELETE /crm/v3/objects/calls/777": (404, ["message": "not found"])]
    (r, gone) = await step(h, ids)
    expect(r == .alreadyGone && gone == ["901", "777"], "PB-6 T7b: a found Call that answers 404 is already gone: \(r)")
    // the search still lists the id that just answered 404 (HubSpot's index lags a delete): already gone, no second DELETE
    h = Hub(); h.over = [search: (200, ["results": [["id": "901"]]])]
    (r, gone) = await step(h, ids)
    expect(r == .alreadyGone && h.deletes == ["DELETE /crm/v3/objects/calls/901"], "PB-6 T7b: a lagging search hit of the same id is not deleted twice: \(r) \(h.deletes)")
    // an answer that is not a HubSpot id is never put in a path and never read as gone
    h = Hub(); h.over = [search: (200, ["results": [["id": "../owners"]]])]
    (r, _) = await step(h, ids)
    expect(r == .failed(CallDeleteHubSpot.badAnswer) && h.deletes == ["DELETE /crm/v3/objects/calls/901"],
           "PB-6 T7b: a search hit that is not an id is failed: \(r) \(h.deletes)")

    // a failed search after a 404 is failed, never already gone; the id is not cleared
    h = Hub(); h.over = [search: (500, ["message": "Internal error"])]
    (r, gone) = await step(h, ids)
    expect(r == .failed("Internal error") && gone.isEmpty, "PB-6 T7b: a failed search is failed, not gone: \(r) \(gone)")
    // a 404 without the HubSpot call key cannot be searched: failed, never gone
    var noKey = ids; noKey.hubspotCallKey = ""
    h = Hub()
    (r, gone) = await step(h, noKey)
    expect(r == .failed(CallDeleteHubSpot.noKey) && !h.log.contains(search) && gone.isEmpty, "PB-6 T7b: a 404 with no call key is failed: \(r) \(h.log)")

    // a link from another portal: the mismatch error, no search, no DELETE
    h = Hub(); h.fake.portal = 600; h.put("901", external: ext)
    (r, gone) = await step(h, ids)
    expect(r == .failed("This call is linked to another HubSpot portal, or to an unknown one. Relink it first.") && h.log == [account]
           && h.has("901") && gone.isEmpty, "PB-6 T7b: another portal fails with the mismatch error and sends no DELETE: \(r) \(h.log)")
    // no portal in the journal, or no id and no key: nothing is sent at all
    var noPortal = ids; noPortal.hubspotPortalID = ""
    var noIDs = ids; noIDs.hubspotCallID = ""; noIDs.hubspotCallKey = ""
    for (i, why, label) in [(noPortal, CallDeleteHubSpot.noPortal, "no portal"), (noIDs, CallDeleteHubSpot.noIDs, "no id and no key")] {
        h = Hub(); h.put("901", external: ext)
        (r, _) = await step(h, i)
        expect(r == .failed(why) && h.log.isEmpty, "PB-6 T7b: \(label) sends nothing: \(r) \(h.log)")
    }
    // the key cannot be read: failed with HubSpot's text, nothing deleted
    h = Hub(); h.over = [account: (401, [:])]; h.put("901", external: ext)
    (r, _) = await step(h, ids)
    expect(r == .failed("HubSpot did not accept the key (401). Check the service key.") && h.deletes.isEmpty, "PB-6 T7b: a 401 is failed, no DELETE: \(r)")

    // the DELETE refused: 403 with the scope, other errors with HubSpot's text; the id stays
    h = Hub(); h.put("901", external: ext)
    h.over = ["DELETE /crm/v3/objects/calls/901": (403, ["message": "This app hasn't been granted all required scopes; required: crm.objects.calls.write"])]
    (r, gone) = await step(h, ids)
    expect(r == .failed("HubSpot needs the scope crm.objects.calls.write on the key (403).") && !h.log.contains(search) && gone.isEmpty,
           "PB-6 T7b: a 403 is failed with the scope HubSpot names: \(r)")
    h = Hub(); h.over = ["DELETE /crm/v3/objects/calls/901": (502, ["message": "Bad gateway"])]
    (r, gone) = await step(h, ids)
    expect(r == .failed("Bad gateway") && !h.log.contains(search) && gone.isEmpty, "PB-6 T7b: a 5xx is failed, never searched as gone: \(r)")

    // no stored id but the call was logged: the search finds the Call and it is deleted; nothing found is already gone
    var keyOnly = ids; keyOnly.hubspotCallID = ""
    h = Hub(); h.put("777", external: ext)
    (r, gone) = await step(h, keyOnly)
    expect(r == .deleted && h.log == [account, search, "DELETE /crm/v3/objects/calls/777"] && gone == ["777"],
           "PB-6 T7b: with no stored id the search finds the Call: \(r) \(h.log)")
    h = Hub()
    (r, gone) = await step(h, keyOnly)
    expect(r == .alreadyGone && h.deletes.isEmpty && gone.isEmpty, "PB-6 T7b: with no stored id and nothing found it is already gone: \(r)")
    // a stored id that is not a HubSpot id is never put in a path: the search decides
    var bad = ids; bad.hubspotCallID = "../owners"
    h = Hub(); h.put("777", external: ext)
    (r, _) = await step(h, bad)
    expect(r == .deleted && h.deletes == ["DELETE /crm/v3/objects/calls/777"], "PB-6 T7b: a stored id with a path in it is not sent: \(h.log)")

    // a step whose adapter stopped waiting sends nothing when its turn comes
    h = Hub(); h.put("901", external: ext)
    (r, _) = await step(h, ids, abandoned: { true })
    expect(r == .failed(CallDeleteHubSpot.timedOut) && h.log.isEmpty && h.has("901"), "PB-6 T7b: an abandoned turn sends nothing: \(r) \(h.log)")

    // the turn: a Call write of the same call that holds the turn finishes first; the delete then finds the Call it made
    let q = CRMCallQueue()
    h = Hub(); h.fake.lock.withLock { h.fake.hold = true }
    let at = Date(timeIntervalSince1970: 1_780_000_000)
    let entry = CRMCallLog(key: hsKey, title: "Orbit renewal", start: at, durationMs: 1_800_000, direction: "OUTBOUND",
                           body: CRMCallLog.body(summary: ["Budget approved"], nextSteps: [], participants: ["Emily Clark"], link: "", key: hsKey))
    let hc = HubSpotConnector(transport: h, sleep: { _ in })
    let write = Task { try? await CRMCallSync.log(entry, connector: hc, queue: q, fallback: CRMCallTarget(portalId: "500", callKey: hsKey),
                                                  load: { nil }, save: { _ in }) }
    for _ in 0..<5000 where !h.fake.lock.withLock({ h.fake.holding }) { try? await Task.sleep(nanoseconds: 1_000_000) }
    let seen = h.log.count     // the write's own portal read and search are in already
    let hq = h, kq = keyOnly
    let del = Task { await step(hq, kq, queue: q) }
    try? await Task.sleep(nanoseconds: 30_000_000)
    expect(h.deletes.isEmpty && h.log.count == seen, "PB-6 T7b: the delete waits for the call's turn, sending nothing: \(h.log)")
    h.fake.lock.withLock { h.fake.hold = false }
    let made = await write.value
    (r, gone) = await del.value
    expect(made != nil && r == .deleted && h.deletes == ["DELETE /crm/v3/objects/calls/\(made?.id ?? "?")"] && gone == [made?.id ?? "?"],
           "PB-6 T7b: after the write's turn the delete finds and deletes the Call it made: \(r) \(h.log)")

    // journal ids, copied from .crm.json when the PM confirms: a Call id is digits only; the other places' ids stay
    var keep = DeleteIDs(); keep.notionPageID = "0123456789abcdef0123456789abcdef"; keep.files = ["/Users/example/Calls/acme/live/a.md"]
    let j = CallDeleteHubSpot.journalIDs(keep, callId: "901", portalId: "500", callKey: hsKey)
    expect(j.hubspotCallID == "901" && j.hubspotPortalID == "500" && j.hubspotCallKey == hsKey && j.notionPageID == keep.notionPageID
           && j.files == keep.files, "PB-6 T7b: the journal gets the Call id, the portal and the call key: \(j)")
    expect(CallDeleteHubSpot.journalIDs(DeleteIDs(), callId: "9/../1", portalId: "500", callKey: hsKey).hubspotCallID.isEmpty,
           "PB-6 T7b: a Call id that is not digits is not copied")
    expect(j.remote(.hubspot) == ["hubspotCallID": "901", "hubspotPortalID": "500", "hubspotCallKey": hsKey],
           "PB-6 T7b: the ledger keeps the call key with the HubSpot ids: \(j.remote(.hubspot))")
    let enc = JSONEncoder(), dec = JSONDecoder()
    let back = (try? enc.encode(j)).flatMap { try? dec.decode(DeleteIDs.self, from: $0) }
    expect(back?.hubspotCallKey == hsKey, "PB-6 T7b: the call key survives the journal")
    let old = try? dec.decode(DeleteIDs.self, from: Data(#"{"hubspotCallID":"901","hubspotPortalID":"500"}"#.utf8))
    expect(old?.hubspotCallID == "901" && old?.hubspotCallKey == "", "PB-6 T7b: a journal written before T7b still reads")

    // through the runner: a failed DELETE leaves the place pending with Retry; Retry with the journal's ids deletes it
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t7b-\(UUID().uuidString)")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    final class HubExec: DeleteStepExecutor {
        let hub: Hub
        init(_ h: Hub) { hub = h }
        func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
            guard place == .hubspot else { return .skipped }
            final class Box: @unchecked Sendable { var r: DeleteStepResult = .skipped }
            let b = Box(), sem = DispatchSemaphore(value: 0), hub = hub
            Task.detached {
                b.r = await CallDeleteHubSpot.run(ids: ids, connector: HubSpotConnector(transport: hub, sleep: { _ in }), queue: CRMCallQueue())
                sem.signal()
            }
            sem.wait()
            return b.r
        }
    }
    h = Hub(); h.put("901", external: ext); h.over = ["DELETE /crm/v3/objects/calls/901": (502, ["message": "Bad gateway"])]
    let ex = HubExec(h)
    let key = "2026-12-04-1000-weekly-sync"
    let e = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Mike", plan: [.hubspot], ids: j)
    func off<T>(_ work: @escaping () -> T) async -> T {
        await withCheckedContinuation { k in DeleteStore.queue.async { k.resume(returning: work()) } }
    }
    var ran: DeleteJournalEntry?
    if case let .ran(x) = await off({ CallDeleteRunner.runNow(e, dir: dir, executor: ex) }) { ran = x }
    var led = DeleteStore.readLedger(dir: dir)
    expect(ran?.result(.hubspot) == .failed("Bad gateway") && ran?.toRun == [.hubspot] && led?.row(key)?.mark(.hubspot)?.state == .pending,
           "PB-6 T7b: a failed DELETE is a failed row with Retry, the place stays pending")
    h.fake.lock.withLock { h.over = [:] }
    if case let .ran(x) = await off({ CallDeleteRunner.retryNow(entryID: e.id, dir: dir, executor: ex) }) { ran = x }
    led = DeleteStore.readLedger(dir: dir)
    expect(ran?.result(.hubspot) == .deleted && !h.has("901") && led?.isDeleted(key, .hubspot) == true
           && led?.row(key)?.mark(.hubspot)?.ids["hubspotCallKey"] == hsKey, "PB-6 T7b: Retry deletes the Call with the journal's ids")

    callDeleteHubSpotPlaceAppPB6()
}

/// The app side, read as source (CoreChecks does not link the app): the adapter refuses on the main thread, uses the
/// connector of the HubSpot key, clears the Call id through the portal-guarded forget, and stops a late turn after its
/// wait; the guard indexes it.
func callDeleteHubSpotPlaceAppPB6() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    let step = (try? String(contentsOf: app.appendingPathComponent("CallDeleteHubSpotStep.swift"), encoding: .utf8)) ?? ""
    expect(step.contains("if Thread.isMainThread { return .failed(\"main thread\") }"), "PB-6 T7b: the HubSpot step refuses on the main thread")
    expect(step.contains("CRMService.shared.connector()") && step.contains("return .failed(CallDeleteHubSpot.notConnected)"),
           "PB-6 T7b: the step uses the HubSpot key's connector and fails before any request without one")
    expect(step.contains("CallDeleteHubSpot.run(ids: ids, connector: hs, abandoned: { stop.isSet }")
           && step.contains("stop.set()") && step.contains("return .failed(CallDeleteHubSpot.timedOut)"),
           "PB-6 T7b: a step that stops waiting marks the turn abandoned, so the late turn sends nothing")
    expect(step.contains("CRMTimelineLogger.forget(type: \"calls\", id: id, portal: portal, base: b)"),
           "PB-6 T7b: the Call id is cleared through the portal-guarded forget, for what is gone only")

    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    for name in ["CallDeleteHubSpotStep.run", "CallDeleteHubSpot.run"] {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T7b: the guard indexes \(name)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: ["CallDeleteHubSpotStep.run", "CallDeleteHubSpot.run"]) {
        expect(false, "PB-6 T7b: \(h.root) touches the file system on the main thread: \(h.path)")
    }
}
