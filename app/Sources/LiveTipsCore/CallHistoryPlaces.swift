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

    // MARK: PB-328: a member's own call of an organization project stays listed after the worker wiped its files

    /// Does the history keep a record whose file is not on disk? A path under `<support>/workspace/` is a call that was
    /// recorded for the server: once its files are wiped the server copy is the call, so it stays whatever mode the
    /// registry says now (the registry is one per Mac, the server keeps the mode per member, and a mode read after an
    /// account switch or a move back to M1 must not drop it; `moves` brings a record whose files are back in the project
    /// folder there). Any other path stays only while a project of that name is on the server.
    public static func keepsWithoutFile(_ file: String, project: String, places: [(name: String, mode: StorageMode)],
                                        workspaceRoot: String) -> Bool {
        if WorkspaceService.relative(file, root: workspaceRoot) != nil { return true }
        return places.contains { $0.name == project && $0.mode.onServer }
    }

    /// The project of a call at a workspace path (`<workspace>/<folder>/...`): the one on the server first (the upload
    /// and the restore pick that one), else any project with that folder. Nil for a path outside the workspace.
    public static func workspaceProject(_ file: String, projects: [Project], workspaceRoot: String, flagOn: Bool) -> Project? {
        guard let rel = WorkspaceService.relative(file, root: workspaceRoot),
              let folder = rel.split(separator: "/").first.map(String.init) else { return nil }
        let mine = projects.filter { WorkspaceService.projectID($0) == folder }
        return mine.first { CallSync.mode(of: $0, flagOn: flagOn).onServer } ?? mine.first
    }

    /// The project folder a history record belongs to, for the project filter of Home and All past calls (the filter
    /// keeps a project root). A call of M2 or M3 lies in `<workspace>/<folder>/live/...`, so its live folder's parent is
    /// the workspace folder: it maps to the project's root. Any other call: its live folder's parent, as before.
    public static func projectRoot(of file: String, projects: [Project], support: String) -> String {
        let dir = (CallLayout.liveFolder(of: file) as NSString).deletingLastPathComponent
        if let p = WorkspaceService.project(ofDir: dir, projects: projects, support: support), !p.root.isEmpty { return p.root }
        return dir
    }

    /// The organization a history record is listed under. `stored`: the call's sync state (`<stem>.sync.json`, wiped
    /// with the call's files, so it is "" for a wiped call); then the organization project the call's project is linked
    /// to (`Project.homeOrg`) when this account is in it; else the personal space (a call that never went to the server).
    public static func listOrg(stored: String, linkedOrg: String, personal: String, known: (String) -> Bool) -> String {
        if !stored.isEmpty { return stored }
        if !linkedOrg.isEmpty && known(linkedOrg) { return linkedOrg }
        return personal
    }
}
