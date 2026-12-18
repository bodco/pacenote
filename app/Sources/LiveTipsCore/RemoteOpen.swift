import Foundation

// PB-122 (SX3) app-T16, spec 3.2, 4.2 item 6, 7 ("lead opens a rep's recording"): opening another person's material
// and reopening one's own old call. A file is downloaded through `POST /v1/objects/{id}/download` (server-T5b) into
// the workspace as `downloaded` and wiped when the page closes. Nothing opened is ever kept in the team list.
//
// How it is kept apart from everything else in the workspace: every file a page opens gets the manifest call key
// `open/<session>/<path>`, one key per file. Closing the page wipes the keys of that session through the core's
// `wipe_call` (engine-T7), so a file the person changed while it was open turns `pending` and stays, and it does not
// hold back the other files of the page. A `pending` or `confirmed` file already at the path is never replaced: it is
// the person's own newer copy. Opened files are recorded with a `prepared_at` older than `workspace_max_days`, so the
// app-start wipe never keeps them for an upcoming call: a crash with a page open leaves nothing after the next start.
// Each open also wipes the files of sessions that are no longer open.
//
// PB-122-int-H (BUG K), decision: a reopened call of a project on the server is a RESTORED COPY inside the workspace, not
// a cache outside it (the page reads the call at its own path, so a second place would touch every reader). The copy is
// `downloaded`, never `pending`: the upload pass sends only `pending` files, so a restored copy is never uploaded again.
// It lives as long as its page (session): the page's close wipes it, and the upload pass (`CallEngine.workspaceUploadPass`)
// and the next open wipe the copies of a session that is no longer open (`sweepSync`). Only a file the person changed while
// it was open turns `pending` (the person's own newer data) and goes to the server like any edit.
//
// The bytes are fetched and opened by the core (`livetips_m0.sx3.transfer`, engine-T5) into a staging folder next to
// the workspace (`workspace-open/<session>/`), then moved in by `Workspace.add_downloaded`. The access token goes to
// that Python run on stdin only; the answer never carries a key, a token or a URL.

public enum RemoteOpen {
    public static let prefix = "open/"
    /// The folder next to `workspace/` that holds a session's downloads before they move in.
    public static let stagingFolder = "workspace-open"
    /// The folder inside the workspace for another person's files (a project folder name never starts with a dot).
    public static let othersFolder = ".open"
    public static let maxPages = 5

    // MARK: what the server lists

    public struct Item: Equatable {
        public var objectID: String
        public var kind: String
        public var relPath: String?
        public var callID: String?
        public init(objectID: String, kind: String, relPath: String? = nil, callID: String? = nil) {
            self.objectID = objectID; self.kind = kind; self.relPath = relPath; self.callID = callID
        }
        /// The name a person sees: the file name of `rel_path`, else the kind.
        public var name: String {
            let last = (relPath ?? "").split(separator: "/").last.map(String.init) ?? ""
            return last.isEmpty ? kind : last
        }
    }

    public enum Target: Equatable {
        /// A colleague's call opened from the team list or team search (purpose `open`, an audit row on the server).
        case colleague(projectID: String, callID: String)
        /// The person's own old call in M2 or M3: `folder` is the project's folder in the workspace, `prefixes` the
        /// call's paths inside the project (purpose `own`, no audit row).
        case own(projectID: String, folder: String, prefixes: [String])
    }

    public static func purpose(_ t: Target) -> String {
        if case .own = t { return "own" }
        return "open"
    }

    /// An id that goes into a request path or a folder name: letters, digits and dashes only.
    public static func safeID(_ s: String) -> Bool {
        !s.isEmpty && s.count <= 64 && s.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }
    }

    /// `GET /v1/objects` for the call (a colleague's) or the project (one's own, filtered by path). nil = bad ids.
    public static func listPath(_ t: Target, cursor: String? = nil) -> String? {
        var q: [URLQueryItem]
        switch t {
        case .colleague(let p, let c):
            guard safeID(p), safeID(c) else { return nil }
            q = [URLQueryItem(name: "project_id", value: p), URLQueryItem(name: "call_id", value: c)]
        case .own(let p, _, let prefixes):
            guard safeID(p), !prefixes.isEmpty else { return nil }
            q = [URLQueryItem(name: "project_id", value: p)]
        }
        q.append(URLQueryItem(name: "current_only", value: "true"))
        if let c = cursor, !c.isEmpty { q.append(URLQueryItem(name: "cursor", value: c)) }
        var u = URLComponents(); u.path = "/v1/objects"; u.queryItems = q
        return u.percentEncodedQuery.map { "/v1/objects?" + $0.replacingOccurrences(of: "+", with: "%2B") }
    }

    /// One `ObjectList` page; nil for a body that is not one.
    public static func page(_ d: Data) -> (items: [Item], next: String?)? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let list = o["items"] as? [Any] else { return nil }
        let items: [Item] = list.compactMap { v in
            guard let e = v as? [String: Any], let id = e["object_id"] as? String, safeID(id) else { return nil }
            if (e["current"] as? Bool) == false { return nil }
            return Item(objectID: id, kind: (e["kind"] as? String) ?? "", relPath: e["rel_path"] as? String, callID: e["call_id"] as? String)
        }
        let next = (o["next_cursor"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return (items, next)
    }

    /// PB-122-int-M: `GET /v1/objects/{id}` (one object's metadata, `ObjectMeta`); nil = not a safe id.
    public static func metaPath(_ objectID: String) -> String? {
        safeID(objectID) ? "/v1/objects/" + objectID : nil
    }

    /// One `ObjectMeta` body; nil for a body that is not one. `rel_path` may be null (the server could not open it).
    public static func meta(_ d: Data) -> Item? {
        guard let e = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let id = e["object_id"] as? String, safeID(id) else { return nil }
        return Item(objectID: id, kind: (e["kind"] as? String) ?? "", relPath: e["rel_path"] as? String, callID: e["call_id"] as? String)
    }

    /// A server path never trusted as it is: relative, POSIX, no `.` or `..`, no `:` or backslash.
    public static func safeRel(_ s: String?) -> String? {
        guard let s = s, !s.isEmpty, !s.hasPrefix("/"), !s.contains("\\"), !s.contains(":"), !s.contains("\u{0}") else { return nil }
        let parts = s.split(separator: "/", omittingEmptySubsequences: false)
        guard !parts.contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }) else { return nil }
        return s
    }

    /// The call's paths inside its project folder (as `rel_path` names them): the files of `live/` (or of the call folder
    /// `live/<date>-<title>/`) that start with the call's stem, and its recordings in `video/`. Empty when the transcript
    /// is not in `projectDir`.
    /// PB-122-int-H (BUG K): the folder `live/<date>-<title>/` is shared by every call of one series on one day (the calls
    /// of 20:08 and 20:13 are one folder), so the folder is not the call: only the files that start with this call's stem
    /// are its own. A neighbouring call of the series is never brought back with it.
    public static func ownPrefixes(transcript: String, projectDir: String) -> [String] {
        let dir = (transcript as NSString).deletingLastPathComponent
        let callDir = (dir as NSString).lastPathComponent == CallLayout.workDir ? (dir as NSString).deletingLastPathComponent : dir
        let stem = RecordingFiles.stem(transcript: transcript)
        guard !stem.isEmpty, let video = WorkspaceService.relative(RecordingFiles.folder(transcript: transcript), root: projectDir) else { return [] }
        guard let c = WorkspaceService.relative((callDir as NSString).appendingPathComponent(stem), root: projectDir).map({ $0 + "." }) else { return [] }
        return [c, video + "/" + stem + ".recording"]      // the `.work/` files are in the call's archive `<stem>.app.work.zip`, which starts with the stem
    }

    /// One file to open: the object, its staging file name and its workspace path.
    public struct Pick: Equatable, Identifiable {
        public var item: Item
        public var name: String
        public var rel: String
        public var id: String { item.objectID }
    }

    /// What a page can open. A colleague's files go to `.open/<call>/<name>`; one's own go back to their own path,
    /// so the call page reads them where it always does. An item with an unsafe path is left out.
    public static func picks(_ items: [Item], target: Target) -> [Pick] {
        var out: [Pick] = [], used = Set<String>()
        for (i, it) in items.enumerated() {
            let rel: String
            switch target {
            case .colleague(_, let c):
                guard safeID(c), it.callID == nil || it.callID == c else { continue }
                var n = String(it.name.map { ($0.isLetter || $0.isNumber || "-_. ".contains($0)) ? $0 : "-" }).trimmingCharacters(in: .whitespaces)
                if n.isEmpty || n.hasPrefix(".") { n = "\(it.kind.isEmpty ? "file" : it.kind)-\(it.objectID.prefix(8))" }
                var r = othersFolder + "/" + c + "/" + n
                if used.contains(r.lowercased()) { r = othersFolder + "/" + c + "/\(i)-" + n }
                rel = r
            case .own(_, let folder, let prefixes):
                guard let p = safeRel(it.relPath), prefixes.contains(where: { p.hasPrefix($0) }), safeRel(folder) != nil else { continue }
                rel = folder + "/" + p
            }
            guard used.insert(rel.lowercased()).inserted else { continue }    // a case twin is one file on this disk
            out.append(Pick(item: it, name: "f\(i)", rel: rel))
        }
        return out
    }

    // MARK: outcome

    public enum ListAnswer: Equatable {
        case items([Item])
        case offline
        case refused(String)
    }

    public struct Opened: Equatable {
        /// object id -> the file to show (opened now, or the person's own newer copy at that path).
        public var files: [String: String] = [:]
        /// Workspace paths left as they were because they are `pending` or `confirmed`.
        public var kept: [String] = []
        /// object id -> why it did not open (`forbidden`, `gone`, `hash_mismatch`, ...).
        public var failed: [String: String] = [:]
        public init() {}
    }

    public enum Outcome: Equatable {
        case opened(Opened)
        case nothing
        case serverDown
        case refused(String)
        case failed(String)
    }

    /// The line a page shows. Server down: "Pacenote server unreachable", and nothing else.
    public static func noteKey(_ o: Outcome?) -> String? {
        if case .serverDown? = o { return "storage.serverDown" }
        return nil
    }

    // MARK: sessions (one per open page)

    private static let lock = NSLock()
    private static var active = Set<String>()
    /// Every core run of this file goes through one queue, so a close always runs after the open it follows.
    public static let queue = DispatchQueue(label: "pm.bodco.pacenote.remote-open", qos: .userInitiated)
    private static var projects: [String: String] = [:]

    public static func newSession() -> String { UUID().uuidString.lowercased() }
    public static func activate(_ s: String) { lock.lock(); active.insert(s); lock.unlock() }
    public static func deactivate(_ s: String) { lock.lock(); active.remove(s); lock.unlock() }
    public static func isActive(_ s: String) -> Bool { lock.lock(); defer { lock.unlock() }; return active.contains(s) }
    public static func activeSessions() -> [String] { lock.lock(); defer { lock.unlock() }; return active.sorted() }

    /// The team list's open action remembers the call's project (the call page itself is opened by id only).
    public static func remember(call: String, project: String) {
        guard safeID(call), safeID(project) else { return }
        lock.lock(); projects[call] = project; lock.unlock()
    }
    public static func project(ofCall c: String) -> String? { lock.lock(); defer { lock.unlock() }; return projects[c] }

    public static func staging(root: String, session: String) -> String {
        (((root as NSString).deletingLastPathComponent as NSString).appendingPathComponent(stagingFolder) as NSString)
            .appendingPathComponent(session)
    }

    // MARK: the core runs

    /// One fetched object, as the core answered (`reason` is the engine-T5 download reason).
    public struct Fetched: Equatable {
        public var objectID: String
        public var name: String
        public var ok: Bool
        public var reason: String?
        public init(objectID: String, name: String, ok: Bool, reason: String? = nil) {
            self.objectID = objectID; self.name = name; self.ok = ok; self.reason = reason
        }
    }
    /// Fetch the picks into the staging folder (each as `<staging>/<pick.name>`). nil = the fetch could not run.
    public typealias Fetch = (_ picks: [Pick], _ staging: String) -> [Fetched]?

    public static let script = #"""
import json, os, sys, time
try:
    from livetips_m0.sx3.workspace import Workspace, ManifestError, DAY
except Exception as e:
    print(json.dumps({"error": "core: " + e.__class__.__name__})); sys.exit(0)
PREFIX = "open/"
def session_of(call):
    if not isinstance(call, str) or not call.startswith(PREFIX):
        return None
    return call[len(PREFIX):].split("/", 1)[0]
def wipe_sessions(ws, want):
    total = {}
    calls = sorted({e.get("call") for e in ws.entries().values()
                    if isinstance(e, dict) and session_of(e.get("call")) is not None and want(session_of(e.get("call")))})
    for c in calls:
        for k, v in ws.wipe_call(c).items():
            if isinstance(v, list):
                total.setdefault(k, []).extend(v)
    return total
try:
    req = json.loads(sys.stdin.readline())
    op = req.get("op")
    if op == "fetch":
        from livetips_m0.sx3 import api as A
        from livetips_m0.sx3.transfer import Transfer, RetryPolicy
        token = str(req.get("token") or "")
        class Mem:
            def __init__(self):
                self.d = {}
            def get(self, k):
                return self.d.get(k)
            def update(self, k, **f):
                self.d.setdefault(k, {}).update(f)
        api = A.SX3Api(str(req["api"]), A.UrllibTransport(), lambda: token, user_agent=str(req.get("ua") or "Pacenote"))
        tr = Transfer(api, Mem(), retry=RetryPolicy(attempts=2, base_delay=0.5, max_delay=2.0))
        staging = req["staging"]
        os.makedirs(staging, exist_ok=True)
        got = []
        for it in req.get("items", []):
            o = tr.download(it["object_id"], staging, it["name"], purpose=req.get("purpose", "open"))
            got.append({"object_id": it["object_id"], "name": it["name"], "ok": o.state == "downloaded", "reason": o.reason})
        out = {"fetched": got}
    else:
        ws = Workspace(req["root"], workspace_max_days=float(req.get("max_days", 7.0)))
        if op == "adopt":
            keep = set(req.get("keep", []))
            out = wipe_sessions(ws, lambda s: s not in keep)
            ents = ws.entries()
            old = time.time() - (ws.workspace_max_days + 1) * DAY
            opened, kept, failed = [], [], []
            for f in req.get("files", []):
                rel = f["rel"]
                cur = ents.get(rel)
                if isinstance(cur, dict) and cur.get("state") in ("pending", "confirmed"):
                    kept.append(rel)
                    continue
                try:
                    ok = ws.add_downloaded(rel, f["path"], "", f["object_id"], call=PREFIX + req["session"] + "/" + rel, now=old)
                except (ValueError, OSError):
                    ok = False
                (opened if ok else failed).append(rel)
            out.update(opened=opened, kept=kept, not_opened=failed)
        elif op == "close":
            s = req["session"]
            out = wipe_sessions(ws, lambda x: x == s)
        elif op == "sweep":
            keep = set(req.get("keep", []))
            out = wipe_sessions(ws, lambda s: s not in keep)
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

    /// One run of `script`: `python -c` in the core's folder. A failure is `["error": ...]`, never a throw.
    public struct Runner {
        public var python: String
        public var coreDir: String
        public var timeout: TimeInterval
        public init(python: String, coreDir: String, timeout: TimeInterval = 300) {
            self.python = python; self.coreDir = coreDir; self.timeout = timeout
        }

        public func run(_ req: [String: Any]) -> [String: Any] {
            guard FileManager.default.isExecutableFile(atPath: python) else { return ["error": "no python"] }
            guard var line = try? JSONSerialization.data(withJSONObject: req, options: [.sortedKeys]) else { return ["error": "bad request"] }
            line.append(10)
            let p = Process()
            p.executableURL = URL(fileURLWithPath: python)
            p.arguments = ["-c", RemoteOpen.script]
            p.currentDirectoryURL = URL(fileURLWithPath: coreDir)
            var env = ProcessInfo.processInfo.environment
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = coreDir
            p.environment = env
            let inp = Pipe(), out = Pipe()
            p.standardInput = inp; p.standardOutput = out; p.standardError = FileHandle.nullDevice
            _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
            do { try p.run() } catch { return ["error": "launch"] }
            try? inp.fileHandleForWriting.write(contentsOf: line)           // the token, when there is one, only here
            try? inp.fileHandleForWriting.close()
            let done = DispatchSemaphore(value: 0)
            var data = Data()
            DispatchQueue.global(qos: .utility).async { data = out.fileHandleForReading.readDataToEndOfFile(); done.signal() }
            if done.wait(timeout: .now() + timeout) == .timedOut { p.terminate(); return ["error": "timeout"] }
            p.waitUntilExit()
            let last = String(decoding: data, as: UTF8.self).split(separator: "\n").last.map(String.init) ?? ""
            return ((try? JSONSerialization.jsonObject(with: Data(last.utf8))) as? [String: Any]) ?? ["error": "no answer"]
        }
    }

    /// The real fetch: the core downloads and opens each object (engine-T5), the token over stdin only.
    public static func coreFetch(runner: Runner, api: String, token: String, purpose: String, userAgent: String = "Pacenote") -> Fetch {
        { picks, staging in
            let o = runner.run(["op": "fetch", "api": api, "token": token, "purpose": purpose, "ua": userAgent, "staging": staging,
                                "items": picks.map { ["object_id": $0.item.objectID, "name": $0.name] }])
            guard o["error"] == nil, let list = o["fetched"] as? [[String: Any]] else { return nil }
            return list.map { Fetched(objectID: ($0["object_id"] as? String) ?? "", name: ($0["name"] as? String) ?? "",
                                      ok: ($0["ok"] as? Bool) == true, reason: $0["reason"] as? String) }
        }
    }

    private static func report(_ o: [String: Any]) -> WorkspaceService.Report { WorkspaceService.Report(o) }

    /// Wipe what sessions that are no longer open left behind (a crash, a page that never closed).
    @discardableResult
    public static func sweepSync(root: String, runner: Runner, keep: [String]) -> WorkspaceService.Report {
        removeStaging(root: root, keep: keep)
        guard FileManager.default.fileExists(atPath: (root as NSString).appendingPathComponent("manifest.json")) else { return WorkspaceService.Report() }
        return report(runner.run(["op": "sweep", "root": root, "keep": keep, "max_days": WorkspaceService.maxDays]))
    }

    private static func removeStaging(root: String, keep: [String]) {
        let dir = ((root as NSString).deletingLastPathComponent as NSString).appendingPathComponent(stagingFolder)
        for n in (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [] where !keep.contains(n) {
            try? FileManager.default.removeItem(atPath: (dir as NSString).appendingPathComponent(n))
        }
    }

    /// The page closed: wipe every file this session opened. A file changed meanwhile turns `pending` and stays.
    @discardableResult
    public static func closeSync(session: String, root: String, runner: Runner) -> WorkspaceService.Report {
        try? FileManager.default.removeItem(atPath: staging(root: root, session: session))
        guard FileManager.default.fileExists(atPath: (root as NSString).appendingPathComponent("manifest.json")) else { return WorkspaceService.Report() }
        return report(runner.run(["op": "close", "root": root, "session": session, "max_days": WorkspaceService.maxDays]))
    }

    /// The engine-T5 download reasons that mean the server is not there (no answer, or 5xx after the retries).
    public static let downReasons: Set<String> = ["offline", "server_error"]

    /// Open the picks for one session. Blocking (a Python run per step): call it on `queue`.
    public static func openSync(session: String, picks: [Pick], root: String, runner: Runner, fetch: Fetch) -> Outcome {
        guard isActive(session) else { return .nothing }
        let others = activeSessions()
        removeStaging(root: root, keep: others)             // a download killed mid-way (a quit) leaves nothing behind
        guard !picks.isEmpty else { sweepSync(root: root, runner: runner, keep: others); return .nothing }
        let st = staging(root: root, session: session)
        let fm = FileManager.default
        try? fm.removeItem(atPath: st)
        try? fm.createDirectory(atPath: st, withIntermediateDirectories: true)
        defer { try? fm.removeItem(atPath: st) }
        guard let got = fetch(picks, st) else { sweepSync(root: root, runner: runner, keep: others); return .failed("fetch") }
        if got.contains(where: { downReasons.contains($0.reason ?? "") }) {
            // nothing half opened and nothing stale: this session's earlier files go too
            closeSync(session: session, root: root, runner: runner)
            sweepSync(root: root, runner: runner, keep: others.filter { $0 != session })
            return .serverDown
        }
        let ok = Dictionary(got.filter(\.ok).map { ($0.objectID, $0) }, uniquingKeysWith: { a, _ in a })
        var opened = Opened()
        for f in got where !f.ok { opened.failed[f.objectID] = f.reason ?? "failed" }
        let files: [[String: Any]] = picks.compactMap { p in
            guard ok[p.item.objectID] != nil else { return nil }
            return ["rel": p.rel, "path": (st as NSString).appendingPathComponent(p.name), "object_id": p.item.objectID]
        }
        try? fm.createDirectory(atPath: root, withIntermediateDirectories: true)
        let r = runner.run(["op": "adopt", "root": root, "session": session, "keep": others, "files": files, "max_days": WorkspaceService.maxDays])
        if let e = r["error"] as? String { return .failed(e) }
        guard isActive(session) else {                                   // closed while it downloaded
            closeSync(session: session, root: root, runner: runner)
            return .nothing
        }
        func list(_ k: String) -> Set<String> { Set((r[k] as? [Any] ?? []).compactMap { $0 as? String }) }
        let shown = list("opened").union(list("kept"))
        opened.kept = list("kept").sorted()
        for p in picks {
            if shown.contains(p.rel) { opened.files[p.item.objectID] = (root as NSString).appendingPathComponent(p.rel) }
            else if opened.failed[p.item.objectID] == nil { opened.failed[p.item.objectID] = "not_opened" }
        }
        if opened.files.isEmpty, let first = got.compactMap(\.reason).first { return .refused(first) }
        return .opened(opened)
    }

    // MARK: the glue the pages use

    public struct Env {
        public var root: String
        public var runner: Runner
        public var api: String
        /// One API GET; nil when the server could not be reached.
        public var get: (String) async -> (Data, Int)?
        /// A fresh access token; nil when signed out.
        public var token: () async -> String?
        public init(root: String, runner: Runner, api: String, get: @escaping (String) async -> (Data, Int)?, token: @escaping () async -> String?) {
            self.root = root; self.runner = runner; self.api = api; self.get = get; self.token = token
        }
    }

    /// What the server lists for the target (metadata only: listing writes no "who viewed" row).
    /// A server that answers 5xx is down for the page as much as one that does not answer.
    public static func list(_ t: Target, env: Env) async -> ListAnswer {
        var all: [Item] = [], cursor: String? = nil
        let pages: Int
        if case .own = t { pages = maxPages * 10 } else { pages = maxPages }   // one's own call is found in the whole project
        for _ in 0..<pages {
            guard let path = listPath(t, cursor: cursor) else { return .refused("bad_id") }
            guard let r = await env.get(path), r.1 < 500 else { return .offline }
            guard (200..<300).contains(r.1), let p = page(r.0) else { return .refused("http_\(r.1)") }
            all += p.items
            guard let n = p.next else { break }
            cursor = n
        }
        return .items(all)
    }

    /// Open `picks` for the page's session (the session must be active). Server down: `.serverDown`, nothing shown.
    public static func open(session: String, target: Target, picks: [Pick], env: Env) async -> Outcome {
        guard let token = await env.token() else { return .refused("unauthorized") }
        let fetch = coreFetch(runner: env.runner, api: env.api, token: token, purpose: purpose(target))
        return await withCheckedContinuation { c in
            queue.async { c.resume(returning: openSync(session: session, picks: picks, root: env.root, runner: env.runner, fetch: fetch)) }
        }
    }

    /// The server could not list: wipe what an earlier session left so nothing stale is shown.
    public static func serverDown(session: String, env: Env) {
        let keep = activeSessions().filter { $0 != session }
        queue.async { closeSync(session: session, root: env.root, runner: env.runner); sweepSync(root: env.root, runner: env.runner, keep: keep) }
    }

    /// The page closed (or shows another call now): end the session and wipe its files after any open still running.
    public static func close(session: String, env: Env) {
        deactivate(session)
        queue.async { closeSync(session: session, root: env.root, runner: env.runner) }
    }
}
