import Foundation

// PB-372: the list of projects that "Use this for all my projects" asked to move (the defaults key
// `pn.sx3.firstRunPendingMove`, a plain array of slugs, unchanged, so a list saved by an older version reads the same).
// It is never opened by itself at start: Settings > Storage shows one quiet line with its count, and the list screen
// lets the person tick the projects to go on with. Pure, for CoreChecks: no disk, no window. Nothing here moves a
// project; each project still gets its own window with the dry run, and moves only after the person confirms there.
public enum StorageMoveList {
    /// A project as the registry has it now.
    public struct Known: Equatable {
        public var slug: String
        public var name: String
        public var mode: StorageMode
        public init(slug: String, name: String, mode: StorageMode) { self.slug = slug; self.name = name; self.mode = mode }
    }

    /// One line of the list: the project and where it would go.
    public struct Row: Equatable {
        public var slug: String
        public var name: String
        public var from: StorageMode
        public var target: StorageMode
    }

    /// The waiting projects, in the saved order: only those still in the registry and not already in the target mode
    /// (such a slug is not shown and not counted), each once. Without a saved default there is no target and no row.
    public static func rows(pending: [String], projects: [Known], target: StorageMode?) -> [Row] {
        guard let target else { return [] }
        var seen = Set<String>()
        var out: [Row] = []
        for slug in pending where seen.insert(slug).inserted {
            guard let p = projects.first(where: { $0.slug == slug }), StorageSwitchKind.of(from: p.mode, to: target) != nil else { continue }
            out.append(Row(slug: slug, name: p.name, from: p.mode, target: target))
        }
        return out
    }

    /// The projects ticked on the list, in the list's order (a slug that is not on the list is never taken).
    public static func selected(_ rows: [Row], ticked: Set<String>) -> [String] {
        rows.map(\.slug).filter { ticked.contains($0) }
    }

    /// The saved list after one project was answered: a project that really moved (or cannot move for good) leaves it,
    /// any other close keeps it listed.
    public static func pending(_ saved: [String], afterClosing slug: String, moved: Bool) -> [String] {
        moved ? saved.filter { $0 != slug } : saved
    }

    /// The ticked projects the person goes on with, one window at a time. `position` is the "3 of 17" of the open window.
    public struct Run: Equatable {
        public private(set) var queue: [String]
        public let total: Int

        public init(selected: [String]) {
            var seen = Set<String>()
            queue = selected.filter { seen.insert($0).inserted }
            total = queue.count
        }

        public var current: String? { queue.first }

        /// The place of the open window in the run (1 based), nil when `slug` is not the one on screen.
        public func position(of slug: String) -> Int? {
            guard queue.first == slug else { return nil }
            return total - queue.count + 1
        }

        public mutating func finish(_ slug: String) { if queue.first == slug { queue.removeFirst() } }
        public mutating func abort() { queue = [] }
    }

    public enum Step: Equatable {
        /// Open the window of the next ticked project.
        case next(String)
        /// Back to the list (nothing more ticked, or the window was closed without a move).
        case list
    }

    /// What happens after the window of `slug` was closed by the person. A move that happened goes on to the next ticked
    /// project; closing with the title bar, Cancel or a refusal that may pass ends the run and returns to the list.
    public static func afterClose(_ run: inout Run, slug: String, moved: Bool) -> Step {
        guard moved else { run.abort(); return .list }
        run.finish(slug)
        if let next = run.current { return .next(next) }
        return .list
    }

    /// The "Opened from your list" line of a project window: place and total of the run.
    public static func placeArgs(_ run: Run?, slug: String) -> [String: String]? {
        guard let run, let n = run.position(of: slug) else { return nil }
        return ["n": "\(n)", "total": "\(run.total)"]
    }
}
