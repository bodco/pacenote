import Foundation
import LiveTipsCore

/// PB-6 T7c: the server step of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Server). The
/// executor of the sheet (T10a) calls it for `.server`, on `DeleteStore.queue`, with the journal's ids: the call id, the
/// org, the user snapshotted when the PM confirmed and the state file path. It never reads the state file for the ids,
/// so Retry works after Local trashed it. The logic is `CallDeleteServer.run` (LiveTipsCore, CoreChecks 5) through
/// `CallSyncService.deleteServerCopy`, the same operation as "Delete from server…".
///
/// The wait has a limit: this step blocks `DeleteStore.queue`. After the limit the step is `failed` (Retry), and a run
/// that has not sent its DELETE yet sends nothing.
enum CallDeleteServerStep {
    static let wait: TimeInterval = 120

    static func run(ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        if Thread.isMainThread { return .failed("main thread") }
        let stop = Flag(), slot = Slot()
        let sem = DispatchSemaphore(value: 0)
        Task.detached(priority: .userInitiated) {
            let out = await CallSyncService.shared.deleteServerCopy(callID: ids.serverCallID, orgID: ids.serverOrgID, statePath: ids.serverStatePath,
                                                                     userID: ids.serverUserID, abandoned: { stop.isSet })
            slot.set(out.result.step)
            sem.signal()
        }
        guard sem.wait(timeout: .now() + wait) == .success, let r = slot.get() else {
            stop.set()
            return .failed(CallDeleteServer.timedOut)
        }
        return r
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
