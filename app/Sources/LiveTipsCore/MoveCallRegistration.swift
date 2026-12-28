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

    /// PB-438 review: the transcripts of one project's calls on disk, oldest first, in both layouts (`live/<key>.md` and
    /// `live/<date>-<slug>/<key>.md` or `.app.md`), as the core's `move_calls.project_calls`: a call this Mac's history
    /// does not know (recorded by another computer into a shared folder, older than the history) is taken too. An app
    /// transcript and a plain one of the same call are one call (the app's). Preps and renamed folders are left out.
    public static func projectCalls(root: String, fm: FileManager = .default) -> [String] {
        let live = (root as NSString).appendingPathComponent("live")
        var found: [String: String] = [:]
        for f in CallLayout.files(live: live, fm: fm) {
            guard let p = CallLayout.parse((f as NSString).lastPathComponent), !p.prep, p.rest == ".md" || p.rest == ".app.md" else { continue }
            let dir = (f as NSString).deletingLastPathComponent
            let folder = dir == live ? "" : (dir as NSString).lastPathComponent
            if !folder.isEmpty && folder != p.folder { continue }                      // not a call folder of the layout
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: f, isDirectory: &isDir), !isDir.boolValue,
                  (try? fm.destinationOfSymbolicLink(atPath: f)) == nil else { continue }
            let key = folder + "/" + p.key
            if found[key] == nil || p.rest == ".app.md" { found[key] = f }
        }
        return found.keys.sorted {
            let a = String($0.split(separator: "/").last ?? ""), b = String($1.split(separator: "/").last ?? "")
            return a == b ? $0 < $1 : a < b
        }.compactMap { found[$0] }
    }

    /// A call the move does not send now, by its folder name, and why (the core's `move_calls` codes).
    public struct Left: Equatable {
        public var call: String
        public var why: String
        /// The sync's own words for this call (the Mac's `State.error`, as the call page shows it), when it has them.
        public var text: String
        public init(call: String, why: String, text: String = "") { self.call = call; self.why = why; self.text = text }
    }

    /// What the move does with each call: `send` in order; `kept` never sent (Don't sync, removed, deleted elsewhere,
    /// or removed from the list of calls: `hidden`, one rule with Windows, and the migration counts its files as kept);
    /// `waiting` named with its reason (a record that cannot be read).
    public struct Plan: Equatable {
        public var send: [String] = []
        public var kept: [String] = []
        public var waiting: [Left] = []
    }

    public static func plan(_ transcripts: [String], hidden: Set<String>, read: (String) -> CallSync.State.ReadResult) -> Plan {
        var out = Plan()
        for t in transcripts {
            switch choice(read(t)) {
            case .send: if hidden.contains(t) { out.kept.append(callName(t)) } else { out.send.append(t) }
            case .keptHere: out.kept.append(callName(t))
            case .waits: out.waiting.append(Left(call: callName(t), why: "state_unreadable"))
            case .synced: break
            }
        }
        return out
    }

    /// The core's list of calls removed from the list (`<support>/state/hidden-calls.json`, read by
    /// `task_flow.hidden_call` and so by the migration's `kept_here`): this Mac's hidden calls, so a hidden call the
    /// move does not send is counted as kept here by the worker too, and the move is not stuck on it.
    public static func hiddenList(_ files: [String]) -> Data {
        let calls = Array(Set(files)).sorted().map { ["file": $0] }
        return (try? JSONSerialization.data(withJSONObject: ["calls": calls], options: [.sortedKeys])) ?? Data()
    }

    /// PB-438 review: the call that is being recorded or finished now is not sent by the move (as Windows holds its
    /// `active` call and tails): it waits, named, and Continue sends it after the call. A call that runs while the file
    /// it writes is not known holds every call (fail closed).
    public static func isLive(_ transcript: String, callOn: Bool, lastFile: String?) -> Bool {
        guard callOn else { return false }
        guard let f = lastFile, !f.isEmpty else { return true }
        let a = (f as NSString).standardizingPath, b = (transcript as NSString).standardizingPath
        if a == b { return true }
        // the recorder writes `<key>.md`, the move takes the app's `<key>.app.md` of the same call: one call
        guard (a as NSString).deletingLastPathComponent == (b as NSString).deletingLastPathComponent,
              let x = CallLayout.parse((a as NSString).lastPathComponent),
              let y = CallLayout.parse((b as NSString).lastPathComponent) else { return false }
        return x.key == y.key
    }

    /// The name the window shows: the call folder (`2026-11-05-weekly-sync`), or the flat file's key.
    public static func callName(_ transcript: String) -> String {
        let n = (transcript as NSString).lastPathComponent
        return CallLayout.parse(n)?.folder ?? n
    }

    /// One line per call that waits: "2026-11-05-weekly-sync: <what to do>" (up to five, then the count).
    public static func callsLeft(_ left: [Left]) -> [MigrationText] {
        let known: Set<String> = ["offline", "not_registered", "stopped", "empty", "no_file", "not_allowed", "state_unreadable", "active"]
        var out = left.prefix(5).map { l -> MigrationText in
            if !l.text.isEmpty { return MigrationText("storage.migrate.callLeft.error", ["call": l.call, "text": l.text]) }
            return MigrationText("storage.migrate.callLeft." + (known.contains(l.why) ? l.why : "not_registered"), ["call": l.call])
        }
        if left.count > 5 { out.append(MigrationText("storage.migrate.callLeftMore", ["n": "\(left.count - 5)"])) }
        return out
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
