import Foundation

// PB-122-int-I (BUG M): where a call's files lie follows the project's storage mode, and the call history (history.json)
// stores the call's file path. A switch moves the files (M2 > M1 and M2 > M3 bring them from the server into the project
// folder, M3 > M2 and M1 > M2 take them off the Mac) but the history kept the old paths, so Home said "Transcript only"
// and the call page "No notes yet" for a call whose notes lie on disk.
//
// This is the pure part: which history paths must move to which. The caller runs it off the main thread (it asks the
// disk through `exists`) and applies the moves to the records (`CallHistory.relocate`). It reads the project's mode as
// it is now, so it also repairs a history a switch left behind (a kill, an earlier build) and runs after any switch.
//
//   M1, M3: the call is in the project folder: `<project>/<rel>`. A record at `<support>/workspace/<project>/<rel>` whose
//           workspace file is gone and whose project-folder file is there moves to the project folder.
//   M2:     the Mac holds no call file; the record sits at the workspace path (`OwnCallRestore` and the remote open read
//           only that form), so a record at `<project>/<rel>` with no file there moves to `<workspace>/<project>/<rel>`.
//
// A record whose file is still where it says, or whose new place is not there (an expired recording, a copy that was not
// downloaded), is never moved: a path is changed only when that cannot make it point at nothing in M1 and M3.

public enum CallHistoryPlaces {
    /// What the mapping needs of a project.
    public struct Place: Equatable {
        public var root: String        // the project folder ("" for a project without one)
        public var folder: String      // its folder name in the workspace (`WorkspaceService.projectID`)
        public var mode: StorageMode
        public init(root: String, folder: String, mode: StorageMode) { self.root = root; self.folder = folder; self.mode = mode }
    }

    /// The moves for `files` (history record paths). `exists` answers for a regular file on disk. Each path appears once.
    public static func moves(files: [String], places: [Place], workspaceRoot: String, exists: (String) -> Bool) -> [CallLayout.Move] {
        var out: [CallLayout.Move] = []
        var seen = Set<String>()
        for f in files where seen.insert(f).inserted {
            if let to = target(f, places: places, workspaceRoot: workspaceRoot, exists: exists), to != f {
                out.append(CallLayout.Move(from: f, to: to))
            }
        }
        return out
    }

    /// Where one record's path should point, nil when it stays.
    public static func target(_ file: String, places: [Place], workspaceRoot: String, exists: (String) -> Bool) -> String? {
        if let rel = WorkspaceService.relative(file, root: workspaceRoot) {
            let parts = rel.split(separator: "/", maxSplits: 1).map(String.init)
            guard parts.count == 2, let p = places.first(where: { $0.folder == parts[0] }), p.mode != .server, !p.root.isEmpty,
                  exists(file) == false else { return nil }
            let dest = (p.root as NSString).appendingPathComponent(parts[1])
            return exists(dest) ? dest : nil
        }
        for p in places where p.mode == .server && !p.root.isEmpty {
            guard let rel = WorkspaceService.relative(file, root: p.root), exists(file) == false else { continue }
            return ((workspaceRoot as NSString).appendingPathComponent(p.folder) as NSString).appendingPathComponent(rel)
        }
        return nil
    }

    /// The places of the registry's projects (an archived one included: its calls are still in the history).
    public static func places(_ projects: [Project], flagOn: Bool) -> [Place] {
        projects.map { Place(root: $0.root, folder: WorkspaceService.projectID($0), mode: CallSync.mode(of: $0, flagOn: flagOn)) }
    }
}
