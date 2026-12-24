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
/// PB-361: in a project kept on the server (M2, M3) the step also deletes the call's files there (`files`); the limit is
/// longer, since that lists the whole project.
enum CallDeleteServerStep {
    static let wait: TimeInterval = 300

    static func run(ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        if Thread.isMainThread { return .failed("main thread") }
        let stop = Flag(), slot = Slot()
        let sem = DispatchSemaphore(value: 0)
        Task.detached(priority: .userInitiated) {
            let files = await filesToDelete(ids)
            let out = await CallSyncService.shared.deleteServerCopy(callID: ids.serverCallID, orgID: ids.serverOrgID, statePath: ids.serverStatePath,
                                                                     files: files, userID: ids.serverUserID, abandoned: { stop.isSet })
            slot.set(out.result.step)
            sem.signal()
        }
        guard sem.wait(timeout: .now() + wait) == .success, let r = slot.get() else {
            stop.set()
            return .failed(CallDeleteServer.timedOut)
        }
        return r
    }

    /// PB-361: the call's files to delete on the server, nil in M1 (no request but the call's DELETE). The journal says
    /// the mode and the project as they were when the PM confirmed; a journal from before PB-361 has neither, so the
    /// project is found by the state path and its mode is the one it has now.
    @MainActor static func filesToDelete(_ ids: DeleteIDs) -> CallSyncService.ServerFiles? {
        var slug = ids.serverProject
        if CallDeleteServer.journalBeforeFiles(ids) {
            guard let p = PyTool.project(of: ids.serverStatePath).project, CallSyncService.shared.mode(of: p).onServer else { return nil }
            slug = p.slug
        } else if !ids.serverFilesOn {
            return nil
        }
        return CallSyncService.ServerFiles(project: slug, files: CallDeleteServer.serverFiles(ids))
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

/// PB-361: holds the workspace upload pass (`CallEngine.workspaceUploadPass`) while a call of a project kept on the
/// server is deleted. The pass runs one at a time behind `WorkspaceUploads.running`: while it is held a pass that is
/// asked for only notes `again` and runs when the last hold is given back. A pass already running is never cut: the
/// hold is not given and the step fails with Retry. Main actor only, like `WorkspaceUploads`.
@MainActor
enum CallDeleteUploadHold {
    private static var count = 0
    /// A hold never outlives this, whatever happens to the run that took it.
    static let longest: TimeInterval = 900
    private static var generation = 0

    /// Takes a hold; false while a pass is running.
    static func holdNow() -> Bool {
        let u = WorkspaceUploads.shared
        if count == 0 {
            guard !u.running else { return false }
            u.running = true
            generation += 1
            let g = generation
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: UInt64(longest * 1_000_000_000))
                if generation == g && count > 0 { AppLog.app("delete: upload pass hold ran out"); count = 1; unhold() }
            }
        }
        count += 1
        return true
    }

    /// Waits up to `seconds` for a running pass to end, then takes a hold. False: still running (or abandoned).
    static func holdWaiting(seconds: Double, abandoned: () -> Bool) async -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while !holdNow() {
            if abandoned() || Date() >= end { return false }
            try? await Task.sleep(nanoseconds: 500_000_000)
        }
        return true
    }

    /// Gives one hold back; the last one lets the passes run again (one now if any was asked for meanwhile).
    static func unhold() {
        guard count > 0 else { return }
        count -= 1
        guard count == 0 else { return }
        let u = WorkspaceUploads.shared
        u.running = false
        if u.again { u.again = false; CallEngine.shared.workspaceKick("after a delete", after: 5) }
    }

    /// `holdNow()` from the delete queue, without waiting for a running pass (false then, or when the main actor does
    /// not answer within 5 seconds; a hold taken after that is given back at once).
    nonisolated static func holdFromQueue() -> Bool {
        if Thread.isMainThread { return false }
        final class Box: @unchecked Sendable { let lock = NSLock(); var got = false, late = false }
        let b = Box(), sem = DispatchSemaphore(value: 0)
        Task { @MainActor in
            let ok = holdNow()
            let late = b.lock.withLock { () -> Bool in b.got = ok; return b.late }
            if ok && late { unhold() }
            sem.signal()
        }
        if sem.wait(timeout: .now() + 5) == .success { return b.lock.withLock { b.got } }
        // too late: exactly one side gives a hold taken now back (here when it was taken first, else the task)
        let gotLate = b.lock.withLock { () -> Bool in b.late = true; return b.got }
        if gotLate { Task { @MainActor in unhold() } }
        return false
    }
}
