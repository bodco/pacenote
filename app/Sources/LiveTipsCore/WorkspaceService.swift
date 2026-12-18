import Foundation

// PB-122 (SX3) app-T3, spec 4, 4.2, 4.3: the workspace of a project kept on the server (M2, M3) and the call's place in
// it. Breakdown decision 1: the manifest (`workspace/manifest.json`) and every wipe rule belong to the Python core
// (`livetips_m0.sx3.workspace`, engine-T7). Swift owns the recorder's project directory and the mode gate, and calls
// the core's `Workspace` API through one short Python run (`Bridge`); no wipe rule is written again here.
//
// The rule that outranks the rest: a `pending` file is the only copy of the person's data and is never wiped. Every
// failure on this side (no Python, an unreadable manifest, a broken answer) wipes nothing.
//
// Nothing here waits on the network: a call starts and ends with the server down (spec 4.3), and everything it writes
// stays `pending` until the server confirms it.

public enum WorkspaceService {
    /// `Application Support/Pacenote/workspace/` (spec 4). Never inside a cloud-synced folder.
    public static let folderName = "workspace"
    /// `workspace_max_days` (spec 4.2 item 4), a named parameter.
    public static let maxDays = 7.0
    /// Spec 4.3: the banner shows once a file has waited this long for the server.
    public static let bannerAfter: TimeInterval = 24 * 3600

    public static func root(support: String) -> String {
        (support as NSString).appendingPathComponent(folderName)
    }

    /// The project's folder name inside the workspace: the project's store id (`evidence_uid`) when it has one, else
    /// its slug. Only letters, digits, `-` and `_` are kept, so the name is always one safe path part.
    public static func projectID(_ p: Project) -> String {
        let raw = (p.evidenceUid?.isEmpty == false ? p.evidenceUid! : p.slug)
        let ok = Set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
        let id = String(raw.filter { ok.contains($0) }.prefix(80))
        return id.isEmpty || id.allSatisfy({ $0 == "-" || $0 == "_" }) ? "project" : id
    }

    public static func projectDir(_ p: Project, support: String) -> String {
        (root(support: support) as NSString).appendingPathComponent(projectID(p))
    }

    /// PB-122-int-C: the project whose folder is `dir` (the folder that holds `live/`): its own root first, then its
    /// folder in the workspace (`<support>/workspace/<projectID>`, an M2 or M3 call). String compares only (`URL.standardized`
    /// removes `.` and `..` without reading the disk, unlike `standardizingPath`), so the call page can ask from its body.
    public static func project(ofDir dir: String, projects: [Project], support: String) -> Project? {
        guard !dir.isEmpty else { return nil }
        let d = URL(fileURLWithPath: dir, isDirectory: true).standardized.path       // isDirectory given: no stat
        if let p = projects.first(where: { !$0.root.isEmpty && $0.root == dir }) { return p }
        let ws = URL(fileURLWithPath: root(support: support), isDirectory: true).standardized.path
        guard (d as NSString).deletingLastPathComponent == ws else { return nil }
        let name = (d as NSString).lastPathComponent
        return projects.first { projectID($0) == name }
    }

    /// Only a project kept on the server, and only while the flag `sx3` is on. M1 and the flag off change nothing.
    public static func applies(_ p: Project?, flagOn: Bool) -> Bool {
        flagOn && (p?.storageMode.onServer ?? false)
    }

    /// The recorder's start request with `project_dir` pointed at the workspace (M2 and M3, flag on). Any other
    /// project gets the request back unchanged. Local only: no server call, so a call starts with the server down.
    public static func startRequest(_ req: [String: Any], project: Project?, flagOn: Bool, support: String) -> [String: Any] {
        guard applies(project, flagOn: flagOn), let p = project else { return req }
        var out = req
        out["project_dir"] = projectDir(p, support: support)
        return out
    }

    /// `path` as a workspace path (POSIX, relative to `root`), nil when it is not inside the workspace.
    public static func relative(_ path: String, root: String) -> String? {
        let r = (root as NSString).standardizingPath, p = (path as NSString).standardizingPath
        guard p.hasPrefix(r + "/") else { return nil }
        let rel = String(p.dropFirst(r.count + 1))
        guard !rel.isEmpty, !rel.split(separator: "/").contains(where: { $0 == ".." || $0 == "." }) else { return nil }
        return rel
    }

    /// Every file of one call on disk: the call folder (`live/<date>-<title>/`, its `.work/` included) or, in the flat
    /// layout, the files of `live/` that start with the call's stem; and its recordings in `video/`. Absolute paths.
    public static func callFiles(transcript: String, fm: FileManager = .default) -> [String] {
        callFilesAll(transcript: transcript, fm: fm).filter {
            let n = ($0 as NSString).lastPathComponent
            return !n.hasSuffix(".lock") && n != ".DS_Store" && !n.hasPrefix("._")    // service files nothing ever confirms
        }.filter { !isVoicePrint($0) }     // PB-122-int-C: a voice print never leaves the Mac, so it is never pending
    }

    /// A voice print by name (`.voices.json`, `.app.voices.json`), as the core's `is_voice_print`: it never goes to the
    /// server, is never confirmed and never counts as waiting.
    public static func isVoicePrint(_ path: String) -> Bool {
        (path as NSString).lastPathComponent.lowercased().hasSuffix(".voices.json")
    }

    private static func callFilesAll(transcript: String, fm: FileManager) -> [String] {
        var out: [String] = []
        let dir = (transcript as NSString).deletingLastPathComponent
        let callDir = (dir as NSString).lastPathComponent == CallLayout.workDir ? (dir as NSString).deletingLastPathComponent : dir
        if CallLayout.isCallFolder(callDir) {
            if let e = fm.enumerator(atPath: callDir) {
                for case let rel as String in e {
                    let p = (callDir as NSString).appendingPathComponent(rel)
                    var isDir: ObjCBool = false
                    if fm.fileExists(atPath: p, isDirectory: &isDir), !isDir.boolValue { out.append(p) }
                }
            }
        } else {
            let stem = RecordingFiles.stem(transcript: transcript)
            for n in (try? fm.contentsOfDirectory(atPath: callDir)) ?? [] where n.hasPrefix(stem + ".") {
                let p = (callDir as NSString).appendingPathComponent(n)
                var isDir: ObjCBool = false
                if fm.fileExists(atPath: p, isDirectory: &isDir), !isDir.boolValue { out.append(p) }
            }
        }
        let video = RecordingFiles.folder(transcript: transcript)
        let stem = RecordingFiles.stem(transcript: transcript)
        for n in (try? fm.contentsOfDirectory(atPath: video)) ?? [] where n.hasPrefix(stem + ".recording") {
            out.append((video as NSString).appendingPathComponent(n))
        }
        return out.sorted()
    }

    // MARK: the manifest, as the core reports it

    public struct Entry: Equatable {
        public var state: String
        public var call: String?
        public var preparedAt: Double?
        /// PB-122-int-C: when the entry last changed state (a file pending again after a rewrite is new from then).
        public var updatedAt: Double?
        public init(state: String, call: String? = nil, preparedAt: Double? = nil, updatedAt: Double? = nil) {
            self.state = state; self.call = call; self.preparedAt = preparedAt; self.updatedAt = updatedAt
        }
    }

    /// What one core run answered. `error` set = the core did nothing it could not undo (a refused wipe wipes nothing).
    public struct Report: Equatable {
        public var added: [String] = []
        public var wiped: [String] = []
        public var blocked: [String] = []
        public var failed: [String] = []
        public var reclaimed: [String] = []
        public var dropped: [String] = []
        public var missingPending: [String] = []
        public var entries: [String: Entry] = [:]
        public var error: String?
        public init(error: String? = nil) { self.error = error }

        init(_ o: [String: Any]) {
            func list(_ k: String) -> [String] { (o[k] as? [Any] ?? []).compactMap { $0 as? String } }
            added = list("added"); wiped = list("wiped"); blocked = list("blocked"); failed = list("failed")
            reclaimed = list("reclaimed"); dropped = list("dropped"); missingPending = list("missing_pending")
            error = o["error"] as? String
            for (k, v) in (o["entries"] as? [String: Any]) ?? [:] {
                guard let e = v as? [String: Any] else { continue }
                entries[k] = Entry(state: (e["state"] as? String) ?? "", call: e["call"] as? String,
                                   preparedAt: (e["prepared_at"] as? NSNumber)?.doubleValue,
                                   updatedAt: (e["updated_at"] as? NSNumber)?.doubleValue)
            }
        }
    }

    /// The core side of every operation. Reads one JSON request on stdin, answers one JSON line. `register` marks only
    /// paths the manifest does not know yet (mark_pending resets the hash, so a pending path is never marked again).
    /// PB-122-int-C: a known path that is `confirmed` or `downloaded` but was rewritten since (other size or mtime than
    /// the manifest recorded) is pending again (`reclaimed`), in `register` for the call's paths and in `refresh` for
    /// every confirmed file, so a rewritten file goes to the server again and is never wiped as confirmed.
    /// No secret is ever in the request.
    public static let script = #"""
import json, os, sys
try:
    from livetips_m0.sx3.workspace import Workspace, ManifestError
except Exception as e:
    print(json.dumps({"error": "core: " + e.__class__.__name__})); sys.exit(0)
def changed(ws, rel, e):
    try:
        st = os.stat(ws._abs(rel))
    except (OSError, ValueError):
        return False
    return (e.get("size") is not None and e["size"] != st.st_size) or \
        (e.get("mtime_ns") is not None and e["mtime_ns"] != st.st_mtime_ns)
try:
    req = json.loads(sys.stdin.readline())
    ws = Workspace(req["root"], workspace_max_days=float(req.get("max_days", 7.0)))
    op = req.get("op")
    if op == "register":
        have = ws.entries()
        added, reclaimed = [], []
        for rel in req.get("paths", []):
            e = have.get(rel)
            if rel not in have:
                ws.mark_pending(rel, call=req.get("call"))
                added.append(rel)
            elif isinstance(e, dict) and e.get("state") in ("confirmed", "downloaded") and changed(ws, rel, e):
                ws.mark_pending(rel, call=req.get("call"))
                reclaimed.append(rel)
        out = {"added": added, "reclaimed": reclaimed}
    elif op == "refresh":
        reclaimed = []
        for rel, e in sorted(ws.entries().items()):
            if isinstance(e, dict) and e.get("state") == "confirmed" and changed(ws, rel, e):
                ws.mark_pending(rel)
                reclaimed.append(rel)
        out = {"reclaimed": reclaimed}
    elif op == "wipe_call":
        out = ws.wipe_call(req["call"])
    elif op == "wipe_app_start":
        out = ws.wipe_app_start(needed_calls=req.get("needed", []))
    elif op == "entries":
        out = {}
    else:
        out = {"error": "unknown op"}
    if "error" not in out:
        out["entries"] = ws.entries()
except ManifestError as e:
    out = {"error": "manifest: " + str(e)}
except Exception as e:
    out = {"error": e.__class__.__name__}
print(json.dumps(out))
"""#

    /// One run of the core: `python -c <script>` in the core's folder (the one that holds `livetips_m0/`).
    public struct Bridge {
        public var python: String
        public var coreDir: String
        public var timeout: TimeInterval
        public init(python: String, coreDir: String, timeout: TimeInterval = 60) {
            self.python = python; self.coreDir = coreDir; self.timeout = timeout
        }

        public func run(_ req: [String: Any]) -> Report {
            guard FileManager.default.isExecutableFile(atPath: python) else { return Report(error: "no python") }
            guard var line = try? JSONSerialization.data(withJSONObject: req, options: [.sortedKeys]) else { return Report(error: "bad request") }
            line.append(10)
            let p = Process()
            p.executableURL = URL(fileURLWithPath: python)
            p.arguments = ["-c", WorkspaceService.script]
            p.currentDirectoryURL = URL(fileURLWithPath: coreDir)
            var env = ProcessInfo.processInfo.environment
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = coreDir
            p.environment = env
            let inp = Pipe(), out = Pipe()
            p.standardInput = inp; p.standardOutput = out; p.standardError = FileHandle.nullDevice
            _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
            do { try p.run() } catch { return Report(error: "launch") }
            try? inp.fileHandleForWriting.write(contentsOf: line)
            try? inp.fileHandleForWriting.close()
            let done = DispatchSemaphore(value: 0)
            var data = Data()
            DispatchQueue.global(qos: .utility).async { data = out.fileHandleForReading.readDataToEndOfFile(); done.signal() }
            if done.wait(timeout: .now() + timeout) == .timedOut { p.terminate(); return Report(error: "timeout") }
            p.waitUntilExit()
            let last = String(decoding: data, as: UTF8.self).split(separator: "\n").last.map(String.init) ?? ""
            guard let o = (try? JSONSerialization.jsonObject(with: Data(last.utf8))) as? [String: Any] else { return Report(error: "no answer") }
            return Report(o)
        }
    }

    // MARK: operations (never on the main thread: each one is a short Python run)

    /// Spec 4.2 item 2: the call's files are `pending` (registered once, the core never wipes an unknown file either).
    public static func register(files: [String], call: String, root: String, bridge: Bridge) -> Report {
        let rels = files.compactMap { relative($0, root: root) }
        return bridge.run(["op": "register", "root": root, "paths": rels, "call": call, "max_days": maxDays])
    }

    /// Spec 4.2 item 3: the call's files go only when every one of them is confirmed (the core's `wipe_call`).
    public static func wipeCall(_ call: String, root: String, bridge: Bridge) -> Report {
        bridge.run(["op": "wipe_call", "root": root, "call": call, "max_days": maxDays])
    }

    /// Spec 4.2 item 5: at app start every wipeable file no upcoming call needs goes; `pending` files never do.
    public static func wipeAppStart(needed: [String], root: String, bridge: Bridge) -> Report {
        bridge.run(["op": "wipe_app_start", "root": root, "needed": needed, "max_days": maxDays])
    }

    public static func entries(root: String, bridge: Bridge) -> Report {
        bridge.run(["op": "entries", "root": root, "max_days": maxDays])
    }

    /// PB-122-int-C: before an upload pass, every confirmed file rewritten since its confirm is pending again.
    public static func refresh(root: String, bridge: Bridge) -> Report {
        guard FileManager.default.fileExists(atPath: root) else { return Report() }
        return bridge.run(["op": "refresh", "root": root, "max_days": maxDays])
    }

    /// PB-122-int-F: the calls a pass registers again: keys that are a call's transcript path in the workspace
    /// (`<projectID>/live/.../<stem>.md`), with at least one file that is not `downloaded` (a call of prepared material
    /// only is never one), and not a call that still records or finishes (`active`).
    public static func knownCalls(_ entries: [String: Entry], active: Set<String> = []) -> [String] {
        var group: [String: [Entry]] = [:]
        for e in entries.values { if let c = e.call, !c.isEmpty { group[c, default: []].append(e) } }
        return group.compactMap { c, es in
            let parts = c.split(separator: "/", omittingEmptySubsequences: false)
            guard !active.contains(c), es.contains(where: { $0.state != "downloaded" }), c.hasSuffix(".md"), !c.hasPrefix("/"),
                  parts.count >= 3, parts[1] == "live", !parts.contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }) else { return nil }
            return c
        }.sorted()
    }

    /// PB-122-int-F (BUG C): before a pass, every file of a known call that the manifest does not list yet is registered
    /// pending (the notes, the Notion links, the `.work` files the after-call work wrote after the call's last register),
    /// so a pass sees every file of the call and the call is never confirmed on a partial list. Reads the
    /// disk: never on the main thread. The last report (with the entries) and every added path; an error stops at once.
    public static func registerKnownCalls(root: String, bridge: Bridge, active: Set<String> = [], fm: FileManager = .default) -> Report {
        guard fm.fileExists(atPath: root) else { return Report() }
        let known = entries(root: root, bridge: bridge)
        guard known.error == nil else { return known }
        var last = known, added: [String] = []
        for call in knownCalls(known.entries, active: active) {
            let transcript = (root as NSString).appendingPathComponent(call)
            let fresh = callFiles(transcript: transcript, fm: fm).filter { f in relative(f, root: root).map { known.entries[$0] == nil } ?? false }
            guard !fresh.isEmpty else { continue }
            let r = register(files: fresh, call: call, root: root, bridge: bridge)
            guard r.error == nil else { return r }
            added += r.added
            last = r
        }
        last.added = added
        return last
    }

    // MARK: PB-122-int-C: the per-call upload (D6) and the banner (D7)

    /// D7: the banner shows once anything has waited this long after its call ended.
    public static let pendingBannerAfter: TimeInterval = 120
    /// D6: a pass every this many seconds while anything waits.
    public static let uploadEvery: TimeInterval = 300

    /// The workspace folders (`projectID`) that hold a pending file: the projects an upload pass asks for.
    public static func pendingFolders(_ entries: [String: Entry]) -> [String] {
        Array(Set(waitingEntries(entries).compactMap { k, _ in k.split(separator: "/").first.map(String.init) })).sorted()
    }

    /// The entries that wait for the server: pending, and not a voice print (one registered by an earlier build stays
    /// pending forever, as the worker's `pending_summary` it is never counted). Every count of D6 and D7 uses this.
    public static func waitingEntries(_ entries: [String: Entry]) -> [String: Entry] {
        entries.filter { $0.value.state == "pending" && !isVoicePrint($0.key) }
    }

    /// The calls whose every file is confirmed (none pending, none in an unknown state, at least one confirmed): the
    /// only ones the app asks `wipe_call` for. A call of only `downloaded` files (prepared material, a reopened call)
    /// is never one; the core refuses a partial call again on its own.
    public static func confirmedCalls(_ entries: [String: Entry]) -> [String] {
        var group: [String: [Entry]] = [:]
        for e in entries.values { if let c = e.call, !c.isEmpty { group[c, default: []].append(e) } }
        return group.compactMap { c, es in
            es.allSatisfy { $0.state == "confirmed" || $0.state == "downloaded" } && es.contains { $0.state == "confirmed" } ? c : nil
        }.sorted()
    }

    /// D7: "Files waiting for the server: N" at once when the server cannot be reached and something waits, or when a
    /// file of a call that ended waited `pendingBannerAfter`. A call still recording or finishing (`active`) counts only
    /// for the unreachable case. `endedAt` is when each call ended in this app run; a call ended before (or a file
    /// pending again after a rewrite) waits from when the entry last changed. Key and arguments; nil = no banner.
    public static func pendingBanner(_ entries: [String: Entry], endedAt: [String: Double], active: Set<String>,
                                     serverReachable: Bool, now: Date) -> (key: String, args: [String: String])? {
        let pending = waitingEntries(entries)
        guard !pending.isEmpty else { return nil }
        let args = ["n": String(pending.count)]
        if !serverReachable { return ("storage.pending.now", args) }
        let t = now.timeIntervalSince1970
        let late = pending.contains { _, e in
            if let c = e.call, active.contains(c) { return false }
            let ended = e.call.flatMap { endedAt[$0] }
            let since = [ended, e.updatedAt ?? e.preparedAt].compactMap { $0 }.max()
            guard let since else { return true }
            return t - since >= pendingBannerAfter
        }
        return late ? ("storage.pending.now", args) : nil
    }

    /// When the banner rule can turn true next without a new event (a call's 2 minutes run out); nil = never by itself.
    public static func nextBannerCheck(_ entries: [String: Entry], endedAt: [String: Double], active: Set<String>, now: Date) -> Date? {
        let t = now.timeIntervalSince1970
        let due = waitingEntries(entries).values.compactMap { e -> Double? in
            if let c = e.call, active.contains(c) { return nil }
            let since = [e.call.flatMap { endedAt[$0] }, e.updatedAt ?? e.preparedAt].compactMap { $0 }.max() ?? t
            let at = since + pendingBannerAfter
            return at > t ? at : nil
        }.min()
        return due.map { Date(timeIntervalSince1970: $0 + 1) }
    }

    /// Settings > Storage: always a line, "Waiting for the server: 0" included.
    public static func pendingLine(_ w: Waiting) -> (key: String, args: [String: String]) {
        w.files == 0 ? ("storage.pending.zero", [:]) : ("storage.pending.now", ["n": String(w.files)])
    }

    /// The pending files of one call (the call page's line in M2 and M3).
    public static func pendingFiles(of call: String, _ entries: [String: Entry]) -> Int {
        waitingEntries(entries).values.filter { $0.call == call }.count
    }

    /// The call key the manifest stores: the transcript's workspace path. nil = the call is not in the workspace (M1).
    public static func callKey(transcript: String, root: String) -> String? { relative(transcript, root: root) }

    /// After the recorder ended: register every file of the call as pending, then ask the core to wipe the call. The
    /// core wipes nothing while any file is not confirmed, so with the server down (nothing confirmed) every file stays.
    /// nil when the call is not in the workspace.
    public static func afterCall(transcript: String, root: String, bridge: Bridge, fm: FileManager = .default) -> (registered: Report, wipe: Report)? {
        guard let call = callKey(transcript: transcript, root: root) else { return nil }
        let reg = register(files: callFiles(transcript: transcript, fm: fm), call: call, root: root, bridge: bridge)
        guard reg.error == nil else { return (reg, Report(error: "not registered")) }     // fail closed: no wipe after a failed register
        return (reg, wipeCall(call, root: root, bridge: bridge))
    }

    /// The calls whose prepared material is still inside the window (`downloaded` within `maxDays`): the app-start wipe
    /// keeps them for the upcoming call. app-T12 (preparation) is the one that downloads them.
    public static func neededCalls(_ entries: [String: Entry], now: Date, maxDays: Double = maxDays) -> [String] {
        let limit = maxDays * 86400
        return Array(Set(entries.values.compactMap { e -> String? in
            guard e.state == "downloaded", let c = e.call, let t = e.preparedAt, now.timeIntervalSince1970 - t <= limit else { return nil }
            return c
        })).sorted()
    }

    /// App start: wipe what no upcoming call needs, then report what waits.
    public static func appStart(root: String, bridge: Bridge, now: Date = Date()) -> Report {
        guard FileManager.default.fileExists(atPath: root) else { return Report() }     // nothing to wipe yet
        let known = entries(root: root, bridge: bridge)
        guard known.error == nil else { return known }                                    // fail closed: no wipe
        return wipeAppStart(needed: neededCalls(known.entries, now: now), root: root, bridge: bridge)
    }

    // MARK: what the person sees (the views that show it mount these; texts are the app-T1 keys)

    public struct Waiting: Equatable {
        public var files = 0
        public var calls = 0
        /// When the oldest waiting file was first marked (seconds since 1970); nil when none waits.
        public var oldest: Double?
        public init(files: Int = 0, calls: Int = 0, oldest: Double? = nil) { self.files = files; self.calls = calls; self.oldest = oldest }
    }

    public static func waiting(_ entries: [String: Entry]) -> Waiting {
        let pending = waitingEntries(entries).map(\.value)
        let calls = Set(pending.compactMap(\.call))
        return Waiting(files: pending.count, calls: calls.count, oldest: pending.compactMap(\.preparedAt).min())
    }

    /// Spec 4.3: "N files of M calls are waiting for the server", once a file has waited 24 hours. Key and arguments.
    public static func banner(_ w: Waiting, now: Date) -> (key: String, args: [String: String])? {
        guard w.files > 0, let t = w.oldest, now.timeIntervalSince1970 - t >= bannerAfter else { return nil }
        return ("storage.pending.banner", ["n": String(w.files), "m": String(max(1, w.calls))])
    }

    /// Spec 4.3: the health line (D53) for a person with a project on the server.
    public static func healthLineKey(serverReachable: Bool, anyOnServer: Bool) -> String? {
        anyOnServer && !serverReachable ? "storage.serverDown" : nil
    }

    /// Spec 4.3: a call in the workspace that started with no server and no prepared material says so on the call page.
    public static func callNoteKey(inWorkspace: Bool, serverReachable: Bool, prepared: Bool) -> String? {
        inWorkspace && !serverReachable && !prepared ? "workspace.call.noServer" : nil
    }
}
