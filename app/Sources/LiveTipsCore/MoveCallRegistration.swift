import Foundation

/// PB-438: before a move to the server the project's calls that have no server row are registered first (the Mac's side
/// of `livetips_m0.sx3.move_calls`). The migration sends a call's files only with the server id of its call; with Sync to
/// Pacenote server off (the default) no call of the project had one, and the launch sweep takes 30 days only, so the
/// move stopped with every call file pending. Pure rules here; the pass itself is `CallSyncService.registerForMove`.
public enum MoveCallRegistration {
    public enum Choice: Equatable {
        /// No server id yet: the move sends it.
        case send
        /// Don't sync, removed from the server or deleted on another device: never sent by the move.
        case keptHere
        /// The sync record is there but cannot be read: never sent, never written over, the move names it (fail closed).
        case waits
        /// It has its server id.
        case synced
    }

    public static func choice(_ r: CallSync.State.ReadResult) -> Choice {
        switch r {
        case .missing: return .send
        case .failed: return .waits
        case .state(let s):
            if s.skip || s.removed || s.deletedElsewhere { return .keptHere }
            return s.callID.isEmpty ? .send : .synced
        }
    }

    /// The transcripts of one project's calls, oldest first by the call's file name (`<date>-<time>-<slug>`), whatever
    /// their age. `root` is the project folder; a call of another project is never taken.
    public static func ordered(_ transcripts: [String], root: String) -> [String] {
        let base = (root as NSString).standardizingPath
        let mine = transcripts.filter { t in
            let live = (t as NSString).deletingLastPathComponent
            let up = (live as NSString).lastPathComponent == "live" ? live : (live as NSString).deletingLastPathComponent
            return (up as NSString).lastPathComponent == "live" && ((up as NSString).deletingLastPathComponent as NSString).standardizingPath == base
        }
        return Array(Set(mine)).sorted {
            let a = ($0 as NSString).lastPathComponent, b = ($1 as NSString).lastPathComponent
            return a == b ? $0 < $1 : a < b
        }
    }

    /// The window's line while the calls go: "Sending calls to the server: done of n".
    public static func progress(done: Int, total: Int) -> MigrationText {
        MigrationText("storage.migrate.registering", ["done": "\(done)", "n": "\(total)"])
    }

    /// The calls the person keeps off the server, named once (up to five), or nil when there are none.
    public static func keptCalls(_ names: [String]) -> MigrationText? {
        guard !names.isEmpty else { return nil }
        let list = names.prefix(5).joined(separator: ", ") + (names.count > 5 ? ", ..." : "")
        return MigrationText("storage.migrate.keptCalls", ["n": "\(names.count)", "calls": " (\(list))"])
    }
}
