import Foundation

/// PB-377: the durable mark that a call's notes are owed. Written when a call ends and its notes are due (the
/// saved moment, before the transcript's tail is finished), removed only when the notes file is written after that
/// end, the call is gone (deleted) or the notes are no longer due (the project's AI is off now, no After the call way,
/// nothing was recorded). A quit or a crash anywhere between End call and the notes leaves the mark, and the next start
/// writes the notes once, one call at a time, never during a live call. A failure is tried again at the next start, at
/// most `maxTries` times; then the call page says so and offers Make.
///
/// The file is `<app root>/state/notes-owed.json`:
/// `{"v": 1, "calls": {"<transcript path>": {"at": <end, seconds since 1970>, "tries": <n>, "continued": <bool>}}}`.
/// Calls ended before this change have no mark and are never touched (the launch writer reads marks only).
public struct NotesOwed: Equatable {
    public static let maxTries = 3
    public static let version = 1

    public struct Mark: Equatable {
        /// When the call (or its last continued part) ended. Notes count as written only when their file is this new.
        public var at: Double
        /// Launch attempts so far (counted before each attempt starts, so a crash during one counts too).
        public var tries: Int
        /// A continued call: its part 1 notes are on disk already and the whole call's notes are a rewrite.
        public var continued: Bool
        public init(at: Double, tries: Int = 0, continued: Bool = false) {
            self.at = at; self.tries = tries; self.continued = continued
        }
    }

    public var calls: [String: Mark] = [:]
    public init(calls: [String: Mark] = [:]) { self.calls = calls }

    public static func path(appRoot: String) -> String {
        ((appRoot as NSString).appendingPathComponent("state") as NSString).appendingPathComponent("notes-owed.json")
    }

    // MARK: the file

    /// A missing or unreadable file is no mark (nothing is ever written from a guess).
    public static func load(path: String) -> NotesOwed {
        guard let d = FileManager.default.contents(atPath: path),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let calls = o["calls"] as? [String: Any] else { return NotesOwed() }
        var out = NotesOwed()
        for (f, v) in calls {
            guard !f.isEmpty, let m = v as? [String: Any], let at = (m["at"] as? NSNumber)?.doubleValue else { continue }
            out.calls[f] = Mark(at: at, tries: max(0, (m["tries"] as? NSNumber)?.intValue ?? 0),
                                continued: (m["continued"] as? Bool) ?? false)
        }
        return out
    }

    @discardableResult public func saveMarks(path: String) -> Bool {
        let fm = FileManager.default
        if calls.isEmpty {
            if fm.fileExists(atPath: path) { return (try? fm.removeItem(atPath: path)) != nil }
            return true
        }
        let o: [String: Any] = ["v": Self.version, "calls": calls.mapValues { ["at": $0.at, "tries": $0.tries, "continued": $0.continued] as [String: Any] }]
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return false }
        try? fm.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        return (try? d.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil
    }

    private static let lock = NSLock()

    /// One read, change and write of the file at a time in this process (the end of a call, the notes' end and the
    /// launch writer run on different threads). Returns the state after the change.
    @discardableResult public static func update(path: String, _ change: (inout NotesOwed) -> Void) -> NotesOwed {
        lock.lock(); defer { lock.unlock() }
        var s = load(path: path)
        let before = s
        change(&s)
        if s != before { s.saveMarks(path: path) }
        return s
    }

    /// The call ended and owes its notes: the mark is written, or an existing one takes the later end (its tries stay,
    /// so a call that keeps failing is never tried without end).
    public mutating func owe(_ file: String, at: Double, continued: Bool) {
        guard !file.isEmpty else { return }
        if var m = calls[file] {
            m.at = max(m.at, at); m.continued = m.continued || continued
            calls[file] = m
        } else {
            calls[file] = Mark(at: at, continued: continued)
        }
    }

    /// The call's files moved to another project: the mark follows them.
    public mutating func moved(from old: String, to new: String) {
        guard old != new, let m = calls.removeValue(forKey: old) else { return }
        calls[new] = m
    }

    // MARK: the notes run of a call (one at a time, across app restarts)

    /// The exit status of a notes run that found another one writing the same call's notes (callnotes.BUSY_EXIT): it
    /// asked no AI and wrote nothing. Not a failure and not a try.
    public static let busyExit: Int32 = 75

    /// The lock a notes run holds from its start to its end (callnotes.run_lock_path): one file per call, named by the
    /// call's tag. The run outlives an app that quit, and the lock goes with its process.
    public static func runLockPath(appRoot: String, file: String) -> String {
        let dir = ((appRoot as NSString).appendingPathComponent("state") as NSString).appendingPathComponent("notes-running")
        return (dir as NSString).appendingPathComponent(CallTag.of(file) + ".lock")
    }

    /// A notes run of this call is alive now, also one started before the app was restarted. Never on the main thread.
    public static func writerRunning(appRoot: String, file: String) -> Bool {
        let fd = open(runLockPath(appRoot: appRoot, file: file), O_RDWR | O_CLOEXEC)
        guard fd >= 0 else { return false }                 // no run ever took it
        defer { close(fd) }
        guard flock(fd, LOCK_EX | LOCK_NB) != 0 else { flock(fd, LOCK_UN); return false }
        return errno == EWOULDBLOCK
    }

    /// The transcript lines ("[10:00:01] Mike (en): ...") of a call; nil when the file cannot be read.
    public static func transcriptLines(_ path: String) -> Int? {
        guard let d = FileManager.default.contents(atPath: path) else { return nil }
        return String(decoding: d, as: UTF8.self).split(whereSeparator: \.isNewline).filter {
            $0.range(of: #"^\[\d\d:\d\d:\d\d\] "#, options: .regularExpression) != nil
        }.count
    }

    // MARK: the rules

    /// The notes on disk were written at or after the call's end (a continued call's part 1 notes are older).
    public static func settled(_ m: Mark, notesWritten: Date?) -> Bool {
        guard let t = notesWritten else { return false }
        return t.timeIntervalSince1970 >= m.at
    }

    /// A call that ends owes its notes when its project allows the AI, an After the call way can run and the
    /// recorder saved a transcript with lines or still writes its tail (the tail may bring the lines).
    public static func due(saved: Bool, aiAllowed: Bool, routeOK: Bool, lines: Int, tailRunning: Bool) -> Bool {
        saved && aiAllowed && routeOK && (lines > 0 || tailRunning)
    }

    /// The facts of one marked call at launch, read off the main thread.
    public struct Facts: Equatable {
        public var exists: Bool
        /// The project folder can be listed: a missing transcript is a deleted call only then (a cloud folder or an
        /// external disk may not be mounted yet at launch).
        public var reachable: Bool
        public var notesWritten: Date?
        /// Its tail is still being finished, a pending continued-call rebuild owns its notes, or notes run for it now.
        public var busy: Bool
        public var aiAllowed: Bool
        public var routeOK: Bool
        /// The transcript's lines (nil: not read). A mark written while a tail ran may belong to a call with none.
        public var lines: Int?
        public init(exists: Bool, notesWritten: Date? = nil, busy: Bool = false, aiAllowed: Bool = true, routeOK: Bool = true, reachable: Bool = true,
                    lines: Int? = nil) {
            self.lines = lines
            self.exists = exists; self.reachable = reachable; self.notesWritten = notesWritten; self.busy = busy; self.aiAllowed = aiAllowed; self.routeOK = routeOK
        }
    }

    public enum Why: String, Equatable { case written, gone, notDue }

    public enum Next: Equatable {
        /// Nothing left for this start.
        case none
        /// Something is owed but has to wait (a live call, a tail or a rebuild): ask again later.
        case wait
        /// The mark goes (the notes are there, the call was deleted, or the notes are not due any more).
        case drop(String, Why)
        /// Write the notes of this call now (a rewrite when an older notes file is on disk).
        case write(String, rewrite: Bool)
    }

    /// The next step of the launch writer: oldest call first; `tried` are the calls this start already attempted
    /// (each is attempted once per start). A call past `maxTries` waits for the person's Make on the call page.
    public static func next(_ owed: NotesOwed, live: Bool, tried: Set<String>, facts: (String) -> Facts) -> Next {
        var waits = false
        for (f, m) in owed.calls.sorted(by: { ($0.value.at, $0.key) < ($1.value.at, $1.key) }) {
            let x = facts(f)
            if !x.exists {
                if x.reachable { return .drop(f, .gone) }
                continue                                   // the folder is not there now: the mark stays for the next start
            }
            if settled(m, notesWritten: x.notesWritten) {
                // the run that wrote them still checks them and registers the tasks: the mark (and the workspace hold)
                // goes when it ends, as after a run of this app
                if x.busy { waits = true; continue }
                return .drop(f, .written)
            }
            if !x.aiAllowed { return .drop(f, .notDue) }
            // the finished transcript has no line: nothing for the notes (DeadCall.skipsNotes). Not while a tail or a call
            // may still bring lines.
            if let n = x.lines, DeadCall.skipsNotes(lines: n), !x.busy, !live { return .drop(f, .notDue) }
            if !x.routeOK { continue }                     // no After the call way right now: the mark stays
            if tried.contains(f) || m.tries >= maxTries { continue }
            if x.busy || live { waits = true; continue }
            return .write(f, rewrite: x.notesWritten != nil)
        }
        return waits ? .wait : .none
    }

    /// The call page: the notes were tried `maxTries` times after the app closed and are still not there.
    public static func failed(_ owed: NotesOwed, file: String, notesWritten: Date?) -> Bool {
        guard let m = owed.calls[file] else { return false }
        return m.tries >= maxTries && !settled(m, notesWritten: notesWritten)
    }

    /// The workspace call keys (M2, M3) that stay on this Mac while their notes are owed.
    public static func heldCalls(_ owed: NotesOwed, root: String) -> Set<String> {
        Set(owed.calls.keys.compactMap { WorkspaceService.callKey(transcript: $0, root: root) })
    }

    /// The workspace entry that holds an owed call (a path that is never written: the core keeps every call with a
    /// pending entry, notes it `missing` and never counts or sends it). Beside the transcript.
    public static func holdPath(transcript: String) -> String {
        CallLayout.sidecar(of: transcript, ".notes-owed")
    }
}
