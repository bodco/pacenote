import SwiftUI
import LiveTipsCore

/// 0.12.1 (B8): the call page's line about the call's copy on the Pacenote server. Shown only when the call's project
/// has "Sync to Pacenote server" on and the PM is signed in; says synced (when), syncing, waiting, the error with Retry,
/// skipped for this call, or deleted on another device (never sent again by itself).
struct ServerSyncRow: View {
    let file: String
    @ObservedObject private var sync = CallSyncService.shared
    @ObservedObject private var pending = WorkspacePending.shared
    @ObservedObject private var uploads = SX3Service.shared

    /// PB-122-int-C: the files of this call (M2, M3, in the workspace) that wait for the server; 0 for any other call.
    private var waitingHere: Int {
        guard let call = WorkspaceService.callKey(transcript: file, root: WorkspaceService.root(support: AppPaths.support.path)) else { return 0 }
        return WorkspaceService.pendingFiles(of: call, pending.entries)
    }

    var body: some View {
        // PB-122 app-T6 (spec 1A.6): where the call is, once the flag sx3 is on (M1, M2 or M3)
        if let key = sync.whereKey(file) {
            PageStatusLine(key: L("sync.line.key"), kind: .neutral, value: L(key)) { EmptyView() }
            if waitingHere > 0 {
                PageStatusLine(key: L("sync.line.key"), kind: .neutral, value: L("storage.pending.now", ["n": "\(waitingHere)"])) { EmptyView() }
                // 0.34.2: the upload worker did not start: said here, not only in the log
                if let why = uploads.startError {
                    PageStatusLine(key: L("sync.line.key"), kind: .notReady, value: L("storage.worker.failed", ["err": why])) { EmptyView() }
                }
            }
        }
        if let s = sync.status(file) {
            // 0.25 (R2, board SL): a status line; "Pacenote server: " is the key now, the value says the rest
            PageStatusLine(key: L("sync.line.key"), kind: warn(s) ? .notReady : ok(s) ? .ready : .neutral, value: text(s)) {
                switch s {
                case .failed, .waiting:
                    // PB-6 T4b: a call deleted from the server asks "Send it again?" first; only Yes lifts it
                    Button(L("sync.page.retry")) { CallWriteGate.manual(file: file, place: .server, origin: .window) { sync.syncNow(file) } }.buttonStyle(.pnRow)
                case .skipped:
                    PageLineLink(L("sync.call.allow")) { CallWriteGate.manual(file: file, place: .server, origin: .window) { sync.setSkip(false, transcript: file) } }
                case .synced:
                    // PB-122 app-T6: "Don't sync this call" is M1 only
                    if sync.offersSkip(file) { PageLineLink(L("sync.call.skip")) { sync.setSkip(true, transcript: file) } }
                default:
                    EmptyView()
                }
            }
        }
    }

    private func ok(_ s: CallSync.Status) -> Bool { if case .synced = s { return true }; return false }

    private func warn(_ s: CallSync.Status) -> Bool { if case .failed = s { return true }; return false }

    private func icon(_ s: CallSync.Status) -> String {
        switch s {
        case .synced: return "checkmark.icloud"
        case .syncing: return "arrow.triangle.2.circlepath.icloud"
        case .waiting: return "icloud"
        case .failed: return "exclamationmark.icloud"
        case .skipped: return "icloud.slash"
        case .deletedElsewhere: return "trash.slash"
        case .removed: return "trash"
        }
    }

    private func text(_ s: CallSync.Status) -> String {
        switch s {
        case .synced(let d):
            if d == .distantPast { return L("sync.line.syncedNoTime") }     // PB-122-int-G: files wiped, the time was never kept
            let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
            f.setLocalizedDateFormatFromTemplate(ShotDemo.isToday(d) ? "HHmm" : "dMMMHHmm")
            return L("sync.line.synced", ["when": f.string(from: d)])
        case .syncing: return L("sync.line.syncing")
        case .waiting: return L("sync.line.waiting")
        case .failed(let e): return L("sync.line.failed", ["err": e])
        case .skipped: return L("sync.line.skipped")
        case .deletedElsewhere: return L("sync.line.deleted")
        case .removed: return L("sync.line.removed")
        }
    }
}
