import Foundation
import LiveTipsCore

/// PB-6 T6: the record step of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Pacenote). The
/// executor of the sheet (T10a) calls it for `.pacenote`, on `DeleteStore.queue`, after the local step, so the ledger
/// already says whether the call's files are deleted (`DeletedCallLedger.recordStep`):
/// - the record is hidden (the hide's state-only pass), and with the files deleted it is marked `deleted` for good;
/// - the call's items leave its register (`CommitmentRegister.removeCall`);
/// - Up next and the continue offer end by themselves for a hidden call (`CallEngineContinue`);
/// - with the files deleted, project memory forgets the call and purges its text (`evidence forget` with the
///   ledger's full list, then `vacuum`). Without local it is today's hide: nothing is purged.
/// - local chosen but failed: the hide now and a failed row, so Retry runs this step again once the files are gone.
/// A forget that did not reach a store (memory off, a quit before it ran, no history row) goes again from the ledger at
/// launch and when memory is turned on (`EvidenceService.resendForgotten`).
enum CallDeletePacenote {
    static let localNotDone = "the call's files are not in the Trash yet"

    static func run(callKey: String, dir: URL) -> DeleteStepResult {
        if Thread.isMainThread { return .failed("main thread") }
        guard let ledger = DeleteStore.readLedger(dir: dir) else { return .failed("the deleted-call list cannot be read") }
        let step = ledger.recordStep(callKey)
        let files: [String] = DispatchQueue.main.sync {
            MainActor.assumeIsolated {
                let fs = CallHistory.shared.markDeleted(key: callKey, full: step == .full)
                for f in fs { EvidenceService.shared.hiddenChanged(file: f) }   // the hide's state-only pass, as "Hide here"
                return fs
            }
        }
        guard let file = files.first else {
            // no history row (already removed): the files are still gone, so project memory forgets the call all the same
            if step == .full { EvidenceService.resendForgotten() }
            return step == .waitForLocal ? .failed(localNotDone) : .alreadyGone
        }
        CommitmentRegister.removeCall(file, folder: (CallReassign.root(of: file) as NSString).appendingPathComponent("live"))
        switch step {
        case .full:
            let keys = ledger.forgottenKeys
            DispatchQueue.main.async { MainActor.assumeIsolated { EvidenceService.shared.forget(file: file, calls: keys) } }
            return .deleted
        case .waitForLocal:
            return .failed(localNotDone)
        case .hide:
            return .deleted
        }
    }
}
