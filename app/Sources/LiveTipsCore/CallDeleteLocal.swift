import Foundation

// PB-6 "Delete a call everywhere", T5: the call's files on this Mac, selected by the call's key, and the local step that
// moves them to the Trash (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Local).
// - A call folder (live/<date>-<slug>/) has no time in its name, so another call of the same day and title, or a
//   preparation, can share it. Only names that start with the call's key and a dot are this call's
//   (`CallReassign.belongs`), in the folder, its .work/, the flat live/ of the older layout and video/ (recordings).
// - The folder goes to the Trash as one item only when, at the moment the step runs, it holds nothing but this call.
//   Otherwise each file goes on its own and the folder stays.
// - `trashItem` only. A volume without a Trash fails the step with `noTrash`; nothing is ever erased.
// Both entry points refuse on the main thread (4.6); the runner calls them on `DeleteStore.queue`.

/// The files of one call, read when the sheet opens. `files` goes into the journal (`DeleteIDs.files`).
public struct CallLocalFiles: Equatable, Sendable {
    /// The call's key (`CallReassign.key` of the transcript, `.named` dropped).
    public var key: String
    /// Every file of the call (a `.judge/` folder is one entry), sorted.
    public var files: [String]
    /// The call folder when it holds only this call: the sheet says the folder goes. The step decides again when it runs.
    public var folder: String?
    /// The size of `files` on disk, folders included.
    public var bytes: Int64
    public var count: Int { files.count }
    public init(key: String, files: [String] = [], folder: String? = nil, bytes: Int64 = 0) {
        self.key = key; self.files = files; self.folder = folder; self.bytes = bytes
    }
}

public enum CallDeleteLocal {
    /// The step's failure reasons (the result sheet maps them to `call.delete.noTrash` and a generic text, T10a).
    public static let noTrash = "cannot move to the Trash"
    public static let notOfCall = "not a file of this call"
    /// The call's project folder cannot be listed (an unmounted disk): a missing file is not proof that it is gone.
    public static let unreachable = "cannot reach the call's folder"

    /// Finder's own files: they never make a folder shared.
    static let ignored: Set<String> = [".DS_Store"]

    /// "<dir>/2026-12-04-1000-weekly-sync.app.md" and its ".named.md" form -> "2026-12-04-1000-weekly-sync".
    public static func key(_ transcript: String) -> String { plainKey(CallReassign.key(transcript)) }

    static func plainKey(_ k: String) -> String { k.hasSuffix(".named") ? String(k.dropLast(6)) : k }

    static func j(_ a: String, _ b: String) -> String { (a as NSString).appendingPathComponent(b) }
    static func parent(_ p: String) -> String { (p as NSString).deletingLastPathComponent }
    static func name(_ p: String) -> String { (p as NSString).lastPathComponent }

    /// The places a call's files can be in: its call folder and .work/ (when the folder exists), the flat live/, and
    /// video/ for the recordings.
    /// A transcript outside a project's live/ (no call layout around it) has only itself: its folder may hold
    /// unrelated files with the same base name, so nothing else there is taken.
    static func callPlaces(transcript: String, key k: String, fm: FileManager) -> (folder: String?, dirs: [(String, Bool)]) {
        let live = CallLayout.liveFolder(of: transcript)
        guard name(live) == "live" else { return (nil, []) }
        let root = parent(live)
        var dirs: [(String, Bool)] = []
        let folderName = CallReassign.callFolder(of: transcript) ?? CallLayout.parse(k + ".md")?.folder
        var folder: String?
        if let f = folderName {
            let p = j(live, f)
            var isDir: ObjCBool = false
            if fm.fileExists(atPath: p, isDirectory: &isDir), isDir.boolValue {
                folder = p
                dirs.append((p, false))
                dirs.append((j(p, CallLayout.workDir), false))
            }
        }
        dirs.append((live, false))
        dirs.append((j(root, "video"), true))
        return (folder, dirs)
    }

    /// The call folder holds nothing but this call's files (top and .work/). An unreadable folder counts as shared.
    static func onlyThisCall(_ folder: String, key k: String, fm: FileManager) -> Bool {
        guard let top = try? fm.contentsOfDirectory(atPath: folder) else { return false }
        for n in top where !ignored.contains(n) {
            if n == CallLayout.workDir {
                guard let inner = try? fm.contentsOfDirectory(atPath: j(folder, n)) else { return false }
                if inner.contains(where: { !ignored.contains($0) && !CallReassign.belongs($0, key: k) }) { return false }
            } else if !CallReassign.belongs(n, key: k) {
                return false
            }
        }
        return true
    }

    /// The files of the call. Nil on the main thread (the sheet gathers it on the delete queue).
    public static func select(transcript: String, fm: FileManager = .default) -> CallLocalFiles? {
        if Thread.isMainThread { return nil }
        let k = key(transcript)
        guard !k.isEmpty else { return CallLocalFiles(key: k) }
        let (folder, dirs) = callPlaces(transcript: transcript, key: k, fm: fm)
        var files = Set<String>()
        if dirs.isEmpty, fm.fileExists(atPath: transcript) { files.insert(transcript) }
        for (dir, video) in dirs {
            for n in (try? fm.contentsOfDirectory(atPath: dir)) ?? [] where CallReassign.belongs(n, key: k, video: video) {
                files.insert(j(dir, n))
            }
        }
        var out = CallLocalFiles(key: k, files: files.sorted())
        if let f = folder, files.contains(where: { parent($0) == f || parent(parent($0)) == f }), onlyThisCall(f, key: k, fm: fm) {
            out.folder = f
        }
        out.bytes = out.files.reduce(Int64(0)) { $0 + diskBytes($1, fm: fm) }
        return out
    }

    static func diskBytes(_ p: String, fm: FileManager) -> Int64 {
        func one(_ q: String) -> Int64 {
            let a = try? fm.attributesOfItem(atPath: q)
            return (a?[.size] as? NSNumber)?.int64Value ?? 0
        }
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: p, isDirectory: &isDir) else { return 0 }
        if !isDir.boolValue { return one(p) }
        return (fm.subpaths(atPath: p) ?? []).reduce(Int64(0)) { $0 + one(j(p, $1)) }
    }

    /// The call folder a file of the call sits in (top or .work/), nil for live/ and video/.
    static func folderOfFile(_ file: String) -> String? {
        var d = parent(file)
        if name(d) == CallLayout.workDir { d = parent(d) }
        return CallLayout.isCallFolder(d) && name(d) != CallLayout.workDir ? d : nil
    }

    /// The local step: moves `files` (from the journal) to the Trash. A call folder that holds only this call when the
    /// step runs goes as one item; otherwise each file goes on its own. A file already gone is skipped; a path whose
    /// name is not this call's is never moved. One failure does not stop the rest.
    /// - deleted: something was moved and nothing failed; alreadyGone: nothing was left; failed: see the reasons above.
    public static func trash(files: [String], callKey: String, fm: FileManager = .default) -> DeleteStepResult {
        if Thread.isMainThread { return .failed("main thread") }
        let k = plainKey(callKey)
        guard !k.isEmpty else { return .failed(notOfCall) }
        var moved = 0
        var failure: String?
        var done = Set<String>()     // call folders already moved whole
        for p in files {
            let n = name(p)
            // the same rule as the selection: in video/ only the call's recordings
            guard CallReassign.belongs(n, key: k, video: name(parent(p)) == "video") else {
                failure = failure ?? notOfCall
                continue
            }
            let folder = folderOfFile(p)
            if let f = folder, done.contains(f) { continue }
            guard fm.fileExists(atPath: p) else {
                // gone only when the place it was in can still be read (an unmounted disk looks empty too)
                if !projectListable(p, fm: fm) { failure = failure ?? unreachable }
                continue
            }
            if let f = folder, onlyThisCall(f, key: k, fm: fm) {
                done.insert(f)      // tried once: a failed folder is not retried file by file in the same run
                do { try moveToTrash(f, fm: fm); moved += 1 } catch { failure = noTrash }
                continue
            }
            do { try moveToTrash(p, fm: fm); moved += 1 } catch { failure = noTrash }
        }
        if let failure { return .failed(failure) }
        return moved > 0 ? .deleted : .alreadyGone
    }

    /// The project folder above a file of the call (the parent of its live/ or video/; the file's own folder for a
    /// transcript outside live/) can be listed.
    public static func projectListable(_ file: String, fm: FileManager) -> Bool {
        var d = parent(file)
        while d.count > 1, name(d) != "live", name(d) != "video" { d = parent(d) }
        let base = d.count > 1 ? parent(d) : parent(file)
        return (try? fm.contentsOfDirectory(atPath: base)) != nil
    }

    /// The one place the step touches the Trash.
    static func moveToTrash(_ path: String, fm: FileManager) throws {
        try fm.trashItem(at: URL(fileURLWithPath: path), resultingItemURL: nil)
    }
}
