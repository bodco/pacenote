import Foundation

// PB-372 (owner's word 24.12): "Use this for all my projects" asks ONCE about all projects. One window lists every project
// of the list (all ticked), with the total size and count from the dry runs, what is left out and the warnings of each
// project; one button moves all ticked projects one after another in the background, with no question per project.
// Closing it or Not now ends the asking for good (the choice stays in Settings > Storage). Only the question before files
// are deleted from this Mac stays, asked once for all moved projects. A list saved by an older version
// (`pn.sx3.firstRunPendingMove`, a plain array of slugs) is asked about once the same way.
// Pure, for CoreChecks: no disk, no window, nothing here moves a project.
public enum StorageMoveList {
    /// A project as the registry has it now.
    public struct Known: Equatable {
        public var slug: String
        public var name: String
        public var mode: StorageMode
        public init(slug: String, name: String, mode: StorageMode) { self.slug = slug; self.name = name; self.mode = mode }
    }

    /// One line of the window: the project and where it would go.
    public struct Row: Equatable {
        public var slug: String
        public var name: String
        public var from: StorageMode
        public var target: StorageMode
        public init(slug: String, name: String, from: StorageMode, target: StorageMode) {
            self.slug = slug; self.name = name; self.from = from; self.target = target
        }
    }

    /// The listed projects, in the saved order: only those still in the registry and not already in the target mode,
    /// each once. Without a saved default there is no target and no row.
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

    // MARK: the dry run of each project

    /// What the check of one project found (the engine's dry run for M1 > M2 or M3, the switch plan for the others).
    public struct Check: Equatable {
        public var files: Int
        public var bytes: Int64
        public var leftOutFiles: Int
        public var leftOutBytes: Int64
        /// Files Pacenote would remove from this Mac after the move (M2 in a plain local folder); asked once for all.
        public var removeFiles: Int
        public var removeBytes: Int64
        /// The lines to read before moving (a synced folder, synced folders inside, what a move to Local removes).
        public var warnings: [MigrationText]
        public init(files: Int, bytes: Int64, leftOutFiles: Int = 0, leftOutBytes: Int64 = 0, removeFiles: Int = 0,
                    removeBytes: Int64 = 0, warnings: [MigrationText] = []) {
            self.files = files; self.bytes = bytes; self.leftOutFiles = leftOutFiles; self.leftOutBytes = leftOutBytes
            self.removeFiles = removeFiles; self.removeBytes = removeBytes; self.warnings = warnings
        }

        /// From the migration screen of the dry run: its counts, the left-out rules together and its notices.
        public static func migration(_ s: StorageMigrationScreen) -> Check {
            var w: [MigrationText] = []
            if let c = s.cloudNotice { w.append(c) }
            if !s.dryRun.syncedFolders.isEmpty { w.append(MigrationText("storage.moveList.syncedInside", ["n": "\(s.dryRun.syncedFolders.count)"])) }
            let removes = s.removesLocally ? s.dryRun.removeFiles : 0
            return Check(files: s.dryRun.files, bytes: s.dryRun.bytes,
                         leftOutFiles: s.dryRun.excluded.reduce(0) { $0 + $1.files },
                         leftOutBytes: s.dryRun.excluded.reduce(Int64(0)) { $0 + $1.bytes },
                         removeFiles: removes, removeBytes: removes > 0 ? s.dryRun.removeBytes : 0, warnings: w)
        }

        /// From a confirmed switch plan (M2 <> M3, to M1): its counts, the confirmation text (what goes, what cannot come
        /// back) and the synced-folder notice, since no window asks about this project later.
        public static func switching(_ f: StorageSwitchFlow) -> Check {
            var w: [MigrationText] = []
            if let c = f.confirmation { w.append(c) }
            if let n = f.notice { w.append(n) }
            return Check(files: f.plan?.count ?? 0, bytes: f.plan?.bytes ?? 0, warnings: w)
        }
    }

    /// The state of one row while the window is open.
    public enum State: Equatable {
        case checking
        case ready(Check)
        /// It cannot move now: the reason (organization rule, offline, another Mac, nothing to move). Not ticked.
        case cannot(MigrationText)

        public var canMove: Bool { if case .ready = self { return true }; return false }
    }

    /// Every row is ticked when the window opens (owner's word).
    public static func initialTicked(_ rows: [Row]) -> Set<String> { Set(rows.map(\.slug)) }

    /// The ticked projects that will move, in list order: ticked and checked ready.
    public static func toMove(_ rows: [Row], states: [String: State], ticked: Set<String>) -> [String] {
        rows.map(\.slug).filter { ticked.contains($0) && states[$0]?.canMove == true }
    }

    public struct Totals: Equatable {
        public var projects = 0
        public var files = 0
        public var bytes: Int64 = 0
        public var leftOutFiles = 0
        public var leftOutBytes: Int64 = 0
        public var removeFiles = 0
        public var removeBytes: Int64 = 0
        public var warned = 0
        public init() {}
    }

    /// The totals of the ticked, checked projects (the top line of the window).
    public static func totals(_ rows: [Row], states: [String: State], ticked: Set<String>) -> Totals {
        var t = Totals()
        for slug in toMove(rows, states: states, ticked: ticked) {
            guard case .ready(let c) = states[slug] else { continue }
            t.projects += 1; t.files += c.files; t.bytes += c.bytes
            t.leftOutFiles += c.leftOutFiles; t.leftOutBytes += c.leftOutBytes
            t.removeFiles += c.removeFiles; t.removeBytes += c.removeBytes
            if !c.warnings.isEmpty { t.warned += 1 }
        }
        return t
    }

    /// How many rows are still being checked.
    public static func checking(_ states: [String: State], rows: [Row]) -> Int {
        rows.filter { (states[$0.slug] ?? .checking) == .checking }.count
    }

    /// The one button: only when every check is done and something ticked can move.
    public static func canMove(_ rows: [Row], states: [String: State], ticked: Set<String>) -> Bool {
        checking(states, rows: rows) == 0 && !toMove(rows, states: states, ticked: ticked).isEmpty
    }

    // MARK: asked once

    /// At a start the window opens by itself only for a list nobody was asked about yet (an older version's list, or a
    /// Confirm whose window could not open). Asked once: never again, whatever the answer.
    public static func askAtStart(pending: [String], asked: Bool) -> Bool { !pending.isEmpty && !asked }

    // MARK: the move in the background

    /// One finished project of the move.
    public enum Outcome: Equatable {
        case moved
        /// It did not move: the reason (refused when it came to its turn, or the run stopped; Try again is in Settings).
        case failed(MigrationText)
    }

    public struct Reason: Equatable, Codable {
        public var key: String
        public var args: [String: String]
        public init(_ t: MigrationText) { key = t.key; args = t.args }
        public var text: MigrationText { MigrationText(key, args) }
    }

    /// The ticked projects moved one after another in the background, with the target frozen when the person pressed the
    /// button (a default changed later, here or on another Mac, never retargets the rest).
    public struct Batch: Equatable, Codable {
        public var target: StorageMode
        public private(set) var queue: [String]
        public let total: Int
        public private(set) var moved: [String] = []
        /// slug: the reason as a text key and its arguments (Codable, so the batch survives a quit).
        public private(set) var failed: [String: Reason] = [:]
        /// The one delete answer for every moved project (nil = not asked yet).
        public var removeLocal: Bool?

        public init(target: StorageMode, slugs: [String]) {
            var seen = Set<String>()
            self.target = target
            queue = slugs.filter { seen.insert($0).inserted }
            total = queue.count
        }

        public var current: String? { queue.first }
        public var done: Int { total - queue.count }
        public var finished: Bool { queue.isEmpty }

        /// The project on screen ended; the next one is `current`.
        public mutating func finish(_ slug: String, _ o: Outcome) {
            guard queue.first == slug else { return }
            queue.removeFirst()
            switch o {
            case .moved: moved.append(slug)
            case .failed(let t): failed[slug] = Reason(t)
            }
        }

        /// The rest is dropped (a default changed, the person signed out): what already moved stays moved. A project whose
        /// run goes on stays `current` (`keepingCurrent`) and ends as usual.
        public mutating func stop(keepingCurrent: Bool = false) {
            let keep = keepingCurrent ? queue.first : nil
            for s in queue where s != keep { failed[s] = Reason(MigrationText("storage.moveList.stopped")) }
            queue = keep.map { [$0] } ?? []
        }
    }

    /// The Settings > Storage progress line of a running move: "Moving your projects: 3 of 17".
    public static func progressArgs(_ b: Batch, name: String?) -> [String: String] {
        ["done": "\(b.done)", "n": "\(b.total)", "project": name ?? ""]
    }

    /// The delete question after the move, once for all moved projects: the offers summed. Nil when nothing to remove.
    public static func deleteTotal(_ offers: [MigrationDeleteOffer]) -> (count: Int, bytes: Int64)? {
        let n = offers.reduce(0) { $0 + $1.count }
        guard n > 0 else { return nil }
        return (n, offers.reduce(Int64(0)) { $0 + $1.bytes })
    }
}
