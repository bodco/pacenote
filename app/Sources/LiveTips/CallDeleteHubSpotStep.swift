import Foundation
import LiveTipsCore

/// PB-6 T7b: the HubSpot step of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 HubSpot). The
/// executor of the sheet (T10a) calls it for `.hubspot`, on `DeleteStore.queue`, with the journal's ids. The logic is
/// `CallDeleteHubSpot.run` (LiveTipsCore, CoreChecks 7): the call's `CRMCallQueue` turn, `CRMPortal.verify`, the DELETE
/// and the external-id search on 404. This file hands it the connector of the HubSpot key and clears the Call id in the
/// call's `.crm.json` for every Call that is gone, inside the turn and only while the link names the same portal
/// (`CRMTimelineLogger.forget`); a `.crm.json` already in the Trash is left alone. The ids stay in the ledger.
///
/// The wait has a limit: this step blocks `DeleteStore.queue`, and a Call write that holds the turn ahead of it asks
/// the ledger on that same queue. After the limit the step is `failed` (Retry), and the late turn sends nothing.
enum CallDeleteHubSpotStep {
    static let wait: TimeInterval = 120

    static func run(ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        if Thread.isMainThread { return .failed("main thread") }
        let ctx = Context()
        DispatchQueue.main.sync {
            MainActor.assumeIsolated {
                ctx.hs = CRMService.shared.connector() as? HubSpotConnector
                ctx.files = CallHistory.shared.records.map(\.file).filter { CallDeleteLocal.key($0) == callKey }
            }
        }
        guard ctx.hs != nil else { return .failed(CallDeleteHubSpot.notConnected) }
        let bases = ctx.files.map { $0.hasSuffix(".md") ? String($0.dropLast(3)) : $0 }
        let portal = ids.hubspotPortalID
        let stop = Flag(), slot = Slot()
        let sem = DispatchSemaphore(value: 0)
        Task.detached(priority: .userInitiated) {
            guard let hs = ctx.hs else { slot.set(.failed(CallDeleteHubSpot.notConnected)); sem.signal(); return }
            let r = await CallDeleteHubSpot.run(ids: ids, connector: hs, abandoned: { stop.isSet },
                                                gone: { id in for b in bases { CRMTimelineLogger.forget(type: "calls", id: id, portal: portal, base: b) } })
            slot.set(r)
            sem.signal()
        }
        guard sem.wait(timeout: .now() + wait) == .success, let r = slot.get() else {
            stop.set()
            return .failed(CallDeleteHubSpot.timedOut)
        }
        return r
    }

    /// What the main hop reads: the connector of the HubSpot key and the record files of the call.
    final class Context: @unchecked Sendable {
        var hs: HubSpotConnector?
        var files: [String] = []
    }

    final class Flag: @unchecked Sendable {
        private let lock = NSLock()
        private var value = false
        func set() { lock.lock(); value = true; lock.unlock() }
        var isSet: Bool { lock.lock(); defer { lock.unlock() }; return value }
    }

    final class Slot: @unchecked Sendable {
        private let lock = NSLock()
        private var value: DeleteStepResult?
        func set(_ v: DeleteStepResult) { lock.lock(); value = v; lock.unlock() }
        func get() -> DeleteStepResult? { lock.lock(); defer { lock.unlock() }; return value }
    }
}
