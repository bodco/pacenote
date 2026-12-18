import Foundation

// PB-122 app-T8 (SX3, spec 1A.4 and 4.6): the host side of the M3 copy. The engine (engine-T11, `sx3/mirror.py`,
// `Mirror.check()`) does the work of one pass: it restores a Pacenote file changed, deleted or renamed outside Pacenote,
// saves a changed version aside, uploads new or changed own files and lists the recorded own files that are gone from
// the folder. This file decides when a pass runs (a watcher event, the app start, before a preparation), what the person
// is told (`storage.m3.restored`, `storage.m3.syncedFolder`) and what happens to an own file removed from the folder.
//
// The rule of spec 4.6, and the failing-first check of the row: a file the person removed from the folder is NEVER
// deleted on the server by itself. It is only listed ("Removed from your folder, still on the server") until the person
// presses Delete from server (one call of the `deleteOnServer` port for that one file) or Keep (no call at all). No pass,
// no watcher event and no app start ever calls that port.
//
// Everything that talks to the engine or the server is an injected port, so CoreChecks runs it with fakes. PB-122-int-M
// (D9): `M3Copy.workerPorts` binds the pass to the worker ops `mirror_check` and `mirror_sweep`, and `M3Registry` keeps one
// service per M3 project (the app's `M3Host` feeds it the registry, the flag and the worker's `mode` events).

public enum M3Copy {
    /// The engine's reserved folder for temporary files of data writes (`sx3/workspace.py` TMP_DIR): never a change.
    public static let tmpDir = ".sx3-tmp"
    /// The engine's default keep time of saved-aside versions (`overwritten_keep_days`, spec 1A.4).
    public static let keepDaysDefault = 30
    /// The engine's reason for a done pass that skipped the own files (a switch to M1 is unfinished).
    public static let ownUploadHeld = "own_upload_held"

    /// What started a pass (spec 1A.4: a file system watcher, a check at app start, a check before each preparation).
    public enum Trigger: String, CaseIterable {
        case watcher
        case appStart = "app_start"
        case beforePreparation = "before_preparation"
    }

    /// One pass of the engine's mirror (`MirrorResult` as JSON). Only `done` passes change anything on the host.
    public struct PassResult: Equatable {
        public var status: String
        public var reason: String?
        /// rel -> changed | deleted | renamed
        public var restored: [String: String]
        /// rel -> where the changed version was saved
        public var aside: [String: String]
        public var failed: [String: String]
        public var uploaded: [String]
        public var ownFailed: [String: String]
        /// recorded own files that are gone from the folder (still on the server)
        public var ownStillOnServer: [String]

        public init(status: String = "done", reason: String? = nil, restored: [String: String] = [:], aside: [String: String] = [:],
                    failed: [String: String] = [:], uploaded: [String] = [], ownFailed: [String: String] = [:],
                    ownStillOnServer: [String] = []) {
            self.status = status; self.reason = reason; self.restored = restored; self.aside = aside; self.failed = failed
            self.uploaded = uploaded; self.ownFailed = ownFailed; self.ownStillOnServer = ownStillOnServer
        }

        public var done: Bool { status == "done" }

        /// The engine's JSON. A missing status is no result; an odd field reads empty; a path that is not a plain path
        /// inside the project (absolute, `..`, empty) is dropped, so it can never reach a button.
        public static func decode(_ data: Data) -> PassResult? {
            guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let status = o["status"] as? String, !status.isEmpty else { return nil }
            func map(_ k: String) -> [String: String] {
                ((o[k] as? [String: Any]) ?? [:]).reduce(into: [:]) { r, kv in
                    if M3Copy.safeRel(kv.key), let v = kv.value as? String { r[kv.key] = v }
                }
            }
            func list(_ k: String) -> [String] { ((o[k] as? [Any]) ?? []).compactMap { $0 as? String }.filter(M3Copy.safeRel) }
            return PassResult(status: status, reason: o["reason"] as? String, restored: map("restored"), aside: map("aside"),
                              failed: map("failed"), uploaded: list("uploaded"), ownFailed: map("own_failed"),
                              ownStillOnServer: list("own_still_on_server"))
        }
    }

    /// A relative path inside the project folder.
    public static func safeRel(_ rel: String) -> Bool {
        guard !rel.isEmpty, !rel.hasPrefix("/"), !rel.contains("\\"), !rel.contains("\0") else { return false }
        return !rel.split(separator: "/", omittingEmptySubsequences: false).contains { $0 == ".." || $0 == "." || $0.isEmpty }
    }

    /// What the person is told.
    public enum Notice: Equatable {
        /// A copy file changed outside Pacenote was restored; the changed version is kept aside (`storage.m3.restored`).
        case restored(file: String, folder: String, days: Int)
        /// M3 was chosen for a folder that Google Drive or iCloud syncs (`storage.m3.syncedFolder`), said once.
        case syncedFolder

        public var textKey: String {
            switch self {
            case .restored: return "storage.m3.restored"
            case .syncedFolder: return "storage.m3.syncedFolder"
            }
        }

        public var args: [String: String] {
            switch self {
            case .restored(let f, let d, let n): return ["file": f, "folder": d, "days": String(n)]
            case .syncedFolder: return [:]
            }
        }
    }

    /// The notices of one pass. Only a changed file whose edited version was saved aside gets `storage.m3.restored`:
    /// the text says "your changed version is in {folder}", which is not true for a deleted or renamed copy file (nothing
    /// of the person's was replaced there, and a renamed file stays where it was as their own file).
    public static func notices(_ r: PassResult, folder: String, days: Int) -> [Notice] {
        guard r.done else { return [] }
        return r.restored.keys.sorted().compactMap { rel in
            r.restored[rel] == "changed" && r.aside[rel] != nil ? .restored(file: rel, folder: folder, days: days) : nil
        }
    }

    /// Spec 1A.4: the app says once that the copy is shared when M3 is chosen for a cloud-synced folder. Whether the
    /// folder is synced comes from the cloud-folder detection (app-T7, `CloudFolder.swift`), passed in by the host.
    public static func syncedFolderNotice(mode: StorageMode, folderSynced: Bool, alreadyShown: Bool) -> Notice? {
        mode == .serverCopy && folderSynced && !alreadyShown ? .syncedFolder : nil
    }

    // MARK: read-only copy files

    /// Takes the write permission away from user, group and others (the engine does the same, `_make_read_only`).
    @discardableResult
    public static func makeReadOnly(_ path: String) -> Bool {
        let fm = FileManager.default
        guard let mode = (try? fm.attributesOfItem(atPath: path))?[.posixPermissions] as? NSNumber else { return false }
        let ro = mode.uint16Value & ~UInt16(0o222)
        return (try? fm.setAttributes([.posixPermissions: NSNumber(value: ro)], ofItemAtPath: path)) != nil
    }

    /// No write bit for anyone. A file that does not exist is not read-only.
    public static func isReadOnly(_ path: String) -> Bool {
        guard let mode = (try? FileManager.default.attributesOfItem(atPath: path))?[.posixPermissions] as? NSNumber else { return false }
        return mode.uint16Value & 0o222 == 0
    }

    // MARK: PB-122-int-M (D9): the worker's `mirror` event

    /// The restore notice of section 5 (`storage.m3.restored.notice`, {file} and {days}): the user notification and the
    /// line on the project's copy page. `Notice.textKey` stays the app-T1 text with the folder.
    public static let restoredNoticeKey = "storage.m3.restored.notice"

    public static func restoredNoticeArgs(_ n: Notice) -> [String: String]? {
        guard case let .restored(file, _, days) = n else { return nil }
        let name = (file as NSString).lastPathComponent
        return ["file": name.isEmpty ? file : name, "days": String(days)]
    }

    /// PB-122-int-I (BUG O): the text for several restored files at once (`{n}`, `{days}`).
    public static let restoredSeveralKey = "storage.m3.restored.several"

    /// One in-app notice for the restores of one batch (a pass, or the passes of a few seconds): what to say and what the
    /// Open action opens. One file: its own name and its kept version; several: the count and the Replaced versions folder.
    public struct RestoreSummary: Equatable {
        public var key: String
        public var args: [String: String]
        public var openPath: String
        public init(key: String, args: [String: String], openPath: String) { self.key = key; self.args = args; self.openPath = openPath }
    }

    /// The kept version of `rel` the engine saved aside: `<overwritten>/<project>/<rel>.<hash>`, the newest one. The engine
    /// names the folder by the server's project id, which the app does not hold here, so every project folder is looked at.
    /// Reads the disk: off the main thread.
    public static func asideFile(rel: String, in overwritten: String, fm: FileManager = .default) -> String? {
        guard safeRel(rel) else { return nil }
        let name = (rel as NSString).lastPathComponent, dir = (rel as NSString).deletingLastPathComponent
        var best: (String, Date)?
        for project in (try? fm.contentsOfDirectory(atPath: overwritten)) ?? [] {
            let base = (overwritten as NSString).appendingPathComponent(project)
            let d = dir.isEmpty ? base : (base as NSString).appendingPathComponent(dir)
            for f in (try? fm.contentsOfDirectory(atPath: d)) ?? [] where f.hasPrefix(name + ".") && !f.hasSuffix(".part") {
                let p = (d as NSString).appendingPathComponent(f)
                var isDir: ObjCBool = false
                guard fm.fileExists(atPath: p, isDirectory: &isDir), !isDir.boolValue else { continue }
                let at = ((try? fm.attributesOfItem(atPath: p))?[.modificationDate] as? Date) ?? .distantPast
                if best == nil || at > best!.1 { best = (p, at) }
            }
        }
        return best?.0
    }

    /// The summary of the restore notices of one batch; nil when there is none. Each file counts once.
    public static func restoredSummary(_ notices: [Notice], overwritten: String, fm: FileManager = .default) -> RestoreSummary? {
        var files: [String] = []
        var days = keepDaysDefault
        for case let .restored(file, _, d) in notices where !files.contains(file) { files.append(file); days = d }
        guard let first = files.first else { return nil }
        if files.count == 1, let args = restoredNoticeArgs(.restored(file: first, folder: overwritten, days: days)) {
            return RestoreSummary(key: restoredNoticeKey, args: args, openPath: asideFile(rel: first, in: overwritten, fm: fm) ?? overwritten)
        }
        return RestoreSummary(key: restoredSeveralKey, args: ["n": String(files.count), "days": String(days)], openPath: overwritten)
    }

    /// The `mirror` event (section 3) as one done pass: an overwritten file was changed and saved aside, any other
    /// restored file was deleted or renamed (no aside, so no notice), `own_new` went up, `own_removed` is still on the
    /// server. The event carries no status, so an engine that skipped the own files (`own_upload_held`) cannot be told
    /// apart here (a request to the worker's owner).
    public static func passResult(_ m: SX3Engine.MirrorReport) -> PassResult {
        var r = PassResult()
        for rel in m.restored where safeRel(rel) { r.restored[rel] = "deleted" }
        for o in m.overwritten where safeRel(o.rel) {
            r.restored[o.rel] = "changed"
            if !o.aside.isEmpty { r.aside[o.rel] = o.aside }
        }
        r.uploaded = m.ownNew.filter(safeRel)
        r.ownStillOnServer = m.ownRemoved.filter(safeRel)
        return r
    }

    /// The ports of one project's copy over the worker. `projectID` is the server id (D5, resolved per pass so an app
    /// start offline still builds the service); a pass is `mirror_check`, at app start followed by `mirror_sweep`
    /// (old saved-aside versions). Any failure is "no result" (nothing changes). Delete from server has no worker op yet:
    /// it answers false and the file stays listed.
    public static func workerPorts(projectID: @escaping () async throws -> String, root: String,
                                   request: @escaping (SX3Engine.Command) async throws -> SX3Engine.Event,
                                   newID: @escaping () -> String,
                                   notify: @escaping (Notice) -> Void, removedChanged: @escaping ([String]) -> Void) -> M3CopyService.Ports {
        M3CopyService.Ports(runPass: { trigger in
            guard let pid = try? await projectID(), !pid.isEmpty,
                  case .mirror(let m)? = try? await request(.mirrorCheck(id: newID(), project: pid, root: root)) else { return nil }
            if trigger == .appStart { _ = try? await request(.mirrorSweep(id: newID(), project: pid, root: root)) }
            return passResult(m)
        }, deleteOnServer: { _ in false }, notify: notify, removedChanged: removedChanged)
    }
}

/// PB-122-int-M (D9): one `M3CopyService` per project kept as a copy (M3) while the flag `sx3` is on. `reconcile` builds
/// a service for a new M3 project (or one whose folder moved) and drops the service of a project that left M3, after
/// stopping its watcher. Building reads the choices file: call `reconcile` off the main thread.
public final class M3Registry: @unchecked Sendable {
    private let lock = NSLock()
    private var bySlug: [String: M3CopyService] = [:]
    public init() {}

    public struct Change {
        public var added: [M3CopyService] = []
        public var dropped: [String] = []
    }

    public var slugs: [String] { lock.withLock { bySlug.keys.sorted() } }
    public func service(slug: String) -> M3CopyService? { lock.withLock { bySlug[slug] } }

    /// D4: the projects one `reconcile` may see. They come from the registry the app read back (projects.json), never
    /// from a wire word; `leaving` (a `mode` event out of M3) only drops early. Without `build` (a registry change in
    /// the middle of a switch) only projects that already have a service are passed, so nothing new is built.
    public func candidates(_ registryProjects: [Project], leaving: Set<String>, build: Bool) -> [Project] {
        let have = Set(slugs)
        return registryProjects.filter { !leaving.contains($0.slug) && (build || have.contains($0.slug)) }
    }

    /// D4: a project is M3 for the copy only when projects.json read back says so too (the in-memory registry may hold
    /// a mode whose save failed, the `mode_ack ok:false` case). Other projects pass as they are.
    public static func readBack(_ projects: [Project], disk: ProjectRegistry) -> [Project] {
        projects.filter { $0.storageMode != .serverCopy || disk.project(slug: $0.slug)?.storageMode == .serverCopy }
    }

    @discardableResult
    public func reconcile(_ projects: [Project], flagOn: Bool, make: (Project) -> M3CopyService) -> Change {
        let want = flagOn ? projects.filter { $0.storageMode == .serverCopy && !$0.slug.isEmpty && !$0.root.isEmpty } : []
        var ch = Change()
        let wanted = Dictionary(want.map { ($0.slug, $0) }, uniquingKeysWith: { a, _ in a })
        var stop: [M3CopyService] = []
        // one lock for the whole pass: two overlapping calls never build two services for one project (`make` must not
        // call back into the registry)
        lock.lock()
        var next: [String: M3CopyService] = [:]
        for (slug, s) in bySlug {
            if let p = wanted[slug], p.root == s.root { next[slug] = s } else { stop.append(s); ch.dropped.append(slug) }
        }
        for (slug, p) in wanted.sorted(by: { $0.key < $1.key }) where next[slug] == nil {
            let s = make(p)
            next[slug] = s
            ch.added.append(s)
        }
        bySlug = next
        lock.unlock()
        for s in stop { s.update(mode: .server, flagOn: false) }     // stops the watcher; nothing is deleted
        ch.dropped.sort()
        return ch
    }
}

/// The M3 copy of one project on this Mac: runs the engine's pass on the three triggers, tells the person, and keeps the
/// list of own files removed from the folder that are still on the server.
public final class M3CopyService: @unchecked Sendable {
    public struct Ports {
        /// One engine pass (`Mirror.check()`); nil = it could not run.
        public var runPass: (M3Copy.Trigger) async -> M3Copy.PassResult?
        /// Removes the server object of ONE own file. Called only from `deleteFromServer`, after the person pressed it.
        public var deleteOnServer: (String) async -> Bool
        public var notify: (M3Copy.Notice) -> Void
        /// The removed list changed (for the view).
        public var removedChanged: ([String]) -> Void

        public init(runPass: @escaping (M3Copy.Trigger) async -> M3Copy.PassResult?, deleteOnServer: @escaping (String) async -> Bool,
                    notify: @escaping (M3Copy.Notice) -> Void = { _ in }, removedChanged: @escaping ([String]) -> Void = { _ in }) {
            self.runPass = runPass; self.deleteOnServer = deleteOnServer; self.notify = notify; self.removedChanged = removedChanged
        }
    }

    /// What the person decided for a removed own file, kept across passes and app starts (the engine lists the file
    /// again on every pass while its record says uploaded).
    struct Choices: Codable, Equatable {
        var kept: [String] = []
        var deleted: [String] = []
    }

    public enum Outcome: Equatable {
        /// Nothing runs: the flag `sx3` is off or the project is not in M3.
        case inert(String)
        /// A pass is running; it runs once more when it ends.
        case coalesced
        case ran(M3Copy.PassResult?)
    }

    public let projectID: String
    public let root: String
    public let overwrittenFolder: String
    public let keepDays: Int
    private let ports: Ports
    private let choicesFile: URL?
    private let lock = NSLock()
    private var flag: Bool
    private var storageMode: StorageMode
    private var running = false
    private var again = false
    private var choices = Choices()
    private var still: [String] = []
    private var deleting = Set<String>()
    private var watcher: ProjectFolderWatcher?

    public init(projectID: String, root: String, mode: StorageMode, flagOn: Bool, overwrittenFolder: String,
                keepDays: Int = M3Copy.keepDaysDefault, choicesFile: URL?, ports: Ports) {
        self.projectID = projectID; self.root = root; self.storageMode = mode; self.flag = flagOn
        self.overwrittenFolder = overwrittenFolder; self.keepDays = keepDays; self.choicesFile = choicesFile; self.ports = ports
        if let f = choicesFile, let d = try? Data(contentsOf: f), let c = try? JSONDecoder().decode(Choices.self, from: d) {
            choices = Choices(kept: c.kept.filter(M3Copy.safeRel), deleted: c.deleted.filter(M3Copy.safeRel))
        }
    }

    deinit { watcher?.stop() }

    public var mode: StorageMode { lock.withLock { storageMode } }
    public var flagOn: Bool { lock.withLock { flag } }

    /// The mode or the flag changed. Leaving M3 stops the watcher; the removed list stays as it is.
    public func update(mode: StorageMode, flagOn: Bool) {
        lock.withLock { storageMode = mode; flag = flagOn }
        if mode != .serverCopy || !flagOn { stopWatching() }
    }

    /// "Removed from your folder, still on the server": the own files the last done pass listed, minus Keep and Delete.
    public var removed: [String] {
        lock.withLock { Self.visible(still, choices) }
    }

    private static func visible(_ still: [String], _ c: Choices) -> [String] {
        let hidden = Set(c.kept).union(c.deleted)
        return Array(Set(still).subtracting(hidden)).sorted()
    }

    // MARK: passes

    public func appStarted() async -> Outcome { await pass(.appStart) }
    public func beforePreparation() async -> Outcome { await pass(.beforePreparation) }

    /// One engine pass. Passes never overlap: a trigger during a pass makes it run once more when it ends.
    public func pass(_ trigger: M3Copy.Trigger) async -> Outcome {
        let state: Outcome? = lock.withLock {
            if !flag { return .inert("flag_off") }
            if storageMode != .serverCopy { return .inert("not_m3") }
            if running { again = true; return .coalesced }
            running = true
            return nil
        }
        if let state { return state }
        var t = trigger
        var last: M3Copy.PassResult?
        while true {
            last = await ports.runPass(t)
            apply(last)
            let more = lock.withLock { () -> Bool in
                if again && flag && storageMode == .serverCopy { again = false; return true }
                again = false; running = false
                return false
            }
            if !more { break }
            t = .watcher
        }
        return .ran(last)
    }

    private func apply(_ r: M3Copy.PassResult?) {
        guard let r, r.done else { return }          // busy, refused or no answer: nothing changes
        for n in M3Copy.notices(r, folder: overwrittenFolder, days: keepDays) { ports.notify(n) }
        // a switch to M1 is unfinished: the engine skipped the own files, so its empty list says nothing. Keep the list
        // and the person's choices as they are (else a kept or deleted file would come back after the switch)
        if r.reason == M3Copy.ownUploadHeld { return }
        let (before, after, changed) = lock.withLock { () -> ([String], [String], Bool) in
            let b = Self.visible(still, choices)
            still = r.ownStillOnServer.filter(M3Copy.safeRel)
            // a file that is back in the folder (or no longer recorded) drops its old choice: removed again later, it is
            // listed again
            let s = Set(still)
            let c = Choices(kept: choices.kept.filter(s.contains), deleted: choices.deleted.filter(s.contains))
            let changed = c != choices
            choices = c
            return (b, Self.visible(still, choices), changed)
        }
        if changed { save() }
        if before != after { ports.removedChanged(after) }
    }

    // MARK: the person's choice

    /// Keep: the file stays on the server and leaves the list. Nothing is called on the server.
    public func keep(_ rel: String) {
        let list: [String]? = lock.withLock {
            guard Self.visible(still, choices).contains(rel) else { return nil }
            choices.kept.append(rel)
            return Self.visible(still, choices)
        }
        guard let list else { return }
        save()
        ports.removedChanged(list)
    }

    /// Delete from server, pressed by the person for this one listed file. The only caller of `deleteOnServer`.
    @discardableResult
    public func deleteFromServer(_ rel: String) async -> Bool {
        let go = lock.withLock { () -> Bool in
            guard Self.visible(still, choices).contains(rel), !deleting.contains(rel) else { return false }
            deleting.insert(rel)
            return true
        }
        guard go else { return false }
        let ok = await ports.deleteOnServer(rel)
        let list: [String]? = lock.withLock {
            deleting.remove(rel)
            guard ok else { return nil }
            choices.deleted.append(rel)
            return Self.visible(still, choices)
        }
        if let list { save(); ports.removedChanged(list) }
        return ok
    }

    private func save() {
        guard let f = choicesFile else { return }
        let c = lock.withLock { choices }
        let e = JSONEncoder(); e.outputFormatting = [.sortedKeys]
        guard let d = try? e.encode(c) else { return }
        try? FileManager.default.createDirectory(at: f.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? d.write(to: f, options: .atomic)
    }

    // MARK: the watcher

    /// Starts the file system watcher on the project folder (M3 and the flag on only). A relevant change runs a pass.
    @discardableResult
    public func startWatching(latency: Double = 2) -> Bool {
        guard lock.withLock({ flag && storageMode == .serverCopy && watcher == nil }) else { return false }
        let w = ProjectFolderWatcher(root: root, latency: latency) { [weak self] _ in
            guard let self else { return }
            Task { _ = await self.pass(.watcher) }
        }
        guard w.start() else { return false }
        lock.withLock { watcher = w }
        return true
    }

    public func stopWatching() {
        let w = lock.withLock { () -> ProjectFolderWatcher? in let w = watcher; watcher = nil; return w }
        w?.stop()
    }

    public var watching: Bool { lock.withLock { watcher != nil } }
}
