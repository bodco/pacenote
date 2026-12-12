import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T3 workspace and call lifecycle (breakdown 2.5, 3.1; spec 4, 4.2, 4.3).
// Failing first: a call with the server down leaves every file pending and wipes nothing. The checks run the real core
// (`livetips_m0.sx3.workspace`, engine-T7) through the same bridge the app uses, never a Swift copy of its rules.
func sx3CheckT3() async {
    sx3T3Paths()
    sx3T3Waiting()
    sx3T3CallFiles()
    sx3T3FailClosedNoCore()
    let module = t3Repo.appendingPathComponent("spikes/m0/livetips_m0/sx3/workspace.py").path
    guard FileManager.default.fileExists(atPath: module) else {
        expect(false, "SX3 T3: spikes/m0/livetips_m0/sx3/workspace.py (engine-T7) is not in this tree; the core workspace checks did not run")
        return
    }
    guard let bridge = sx3T3Bridge() else {
        expect(false, "SX3 T3: no candidate Python could import livetips_m0.sx3.workspace; the core workspace checks did not run")
        return
    }
    sx3T3ServerDownCall(bridge)
    sx3T3AppStart(bridge)
    sx3T3FailClosed(bridge)
}

/// A call's files on disk, without the service files nothing ever confirms; an M1 call has no workspace step.
func sx3T3CallFiles() {
    let fm = FileManager.default
    let support = t3Temp("files")
    defer { try? fm.removeItem(at: support) }
    let dir = support.appendingPathComponent("workspace/orbit").path
    let call = (dir as NSString).appendingPathComponent("live/2026-12-12-weekly-sync")
    let md = (call as NSString).appendingPathComponent("weekly-sync.app.md")
    let keep = [md, (call as NSString).appendingPathComponent(".work/weekly-sync.app.tips.jsonl"),
                (call as NSString).appendingPathComponent("weekly-sync.app.notes.md"),
                (dir as NSString).appendingPathComponent("video/weekly-sync.recording.m4a"),
                (dir as NSString).appendingPathComponent("video/weekly-sync.recording.json")]
    let skip = [(call as NSString).appendingPathComponent(".DS_Store"), (dir as NSString).appendingPathComponent("video/weekly-sync.recording.json.lock"),
                (dir as NSString).appendingPathComponent("video/other-call.recording.m4a"),
                (dir as NSString).appendingPathComponent("live/2026-12-11-intro/intro.app.md")]
    for f in keep + skip {
        try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: f, contents: Data("x\n".utf8))
    }
    expect(Set(WorkspaceService.callFiles(transcript: md)) == Set(keep),
           "SX3 T3: the call's files are its folder, its .work and its recordings, without lock files, .DS_Store or another call")
    let none = WorkspaceService.Bridge(python: support.appendingPathComponent("no-python").path, coreDir: support.path)
    let root = support.appendingPathComponent("workspace").path
    expect(WorkspaceService.afterCall(transcript: support.appendingPathComponent("Orbit/live/a.md").path, root: root, bridge: none) == nil,
           "SX3 T3: an M1 call (outside the workspace) has no workspace step")
}

private let t3Repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()

private func t3Temp(_ tag: String) -> URL {
    let d = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t3-\(tag)-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
    return d.resolvingSymlinksInPath()
}

/// A Python that can import the core's workspace module (3.10 or newer): the first candidate that answers.
private func sx3T3Bridge() -> WorkspaceService.Bridge? {
    let core = t3Repo.appendingPathComponent("spikes/m0").path
    var cands: [String] = []
    if let p = ProcessInfo.processInfo.environment["SX3_TEST_PYTHON"] { cands.append(p) }
    cands += [t3Repo.appendingPathComponent(".venv/bin/python").path,
              t3Repo.appendingPathComponent("spikes/m0/.venv/bin/python").path,
              NSHomeDirectory() + "/Library/Application Support/Pacenote/.venv/bin/python",
              NSHomeDirectory() + "/Library/Application Support/Pacenote/python/bin/python3",
              "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
    let probe = t3Temp("probe")
    defer { try? FileManager.default.removeItem(at: probe) }
    for py in cands where FileManager.default.isExecutableFile(atPath: py) {
        let b = WorkspaceService.Bridge(python: py, coreDir: core, timeout: 30)
        if b.run(["op": "entries", "root": probe.path]).error == nil { return b }
    }
    return nil
}

/// The recorder's project directory: the workspace for M2 and M3 with the flag on, unchanged otherwise.
func sx3T3Paths() {
    let support = "/Users/example/Library/Application Support/Pacenote"
    var m2 = Project(name: "Orbit", slug: "orbit", root: "/Users/example/Projects/Orbit"); m2.storageMode = .server
    var m3 = m2; m3.storageMode = .serverCopy
    let m1 = Project(name: "Orbit", slug: "orbit", root: "/Users/example/Projects/Orbit")
    let req: [String: Any] = ["project_dir": "/Users/example/Projects/Orbit", "slug": "orbit", "title": "Weekly sync"]
    expect(WorkspaceService.root(support: support) == support + "/workspace", "SX3 T3: the workspace lives in Application Support/Pacenote/workspace")
    let r2 = WorkspaceService.startRequest(req, project: m2, flagOn: true, support: support)
    expect(r2["project_dir"] as? String == support + "/workspace/orbit", "SX3 T3: an M2 call records into the workspace")
    expect(r2["slug"] as? String == "orbit" && r2["title"] as? String == "Weekly sync", "SX3 T3: the rest of the start request is kept")
    expect(WorkspaceService.startRequest(req, project: m3, flagOn: true, support: support)["project_dir"] as? String == support + "/workspace/orbit",
           "SX3 T3: an M3 call records into the workspace")
    expect(WorkspaceService.startRequest(req, project: m1, flagOn: true, support: support)["project_dir"] as? String == "/Users/example/Projects/Orbit",
           "SX3 T3: an M1 call keeps the project folder")
    expect(WorkspaceService.startRequest(req, project: m2, flagOn: false, support: support)["project_dir"] as? String == "/Users/example/Projects/Orbit",
           "SX3 T3: with the flag sx3 off nothing changes")
    expect(WorkspaceService.startRequest(req, project: nil, flagOn: true, support: support)["project_dir"] as? String == "/Users/example/Projects/Orbit",
           "SX3 T3: a call with no known project keeps its folder")
    var uid = m2; uid.evidenceUid = "a1b2-c3"
    expect(WorkspaceService.projectID(uid) == "a1b2-c3", "SX3 T3: the store id names the project's workspace folder")
    var odd = m2; odd.slug = "../x"; odd.evidenceUid = nil
    expect(WorkspaceService.projectID(odd) == "x", "SX3 T3: a project id is one safe path part")
    odd.slug = "../"
    expect(WorkspaceService.projectID(odd) == "project", "SX3 T3: an empty id falls back to a fixed name")
    let root = support + "/workspace"
    expect(WorkspaceService.relative(root + "/orbit/live/a.md", root: root) == "orbit/live/a.md"
           && WorkspaceService.relative("/Users/example/Projects/Orbit/live/a.md", root: root) == nil
           && WorkspaceService.relative(root + "-other/a.md", root: root) == nil
           && WorkspaceService.relative(root + "/../x.md", root: root) == nil, "SX3 T3: only a path inside the workspace is a workspace path")
    // spec 4.3: the texts are the app-T1 keys
    expect(WorkspaceService.healthLineKey(serverReachable: false, anyOnServer: true) == "storage.serverDown"
           && WorkspaceService.healthLineKey(serverReachable: true, anyOnServer: true) == nil
           && WorkspaceService.healthLineKey(serverReachable: false, anyOnServer: false) == nil, "SX3 T3: the health line says the server is unreachable")
    expect(WorkspaceService.callNoteKey(inWorkspace: true, serverReachable: false, prepared: false) == "workspace.call.noServer"
           && WorkspaceService.callNoteKey(inWorkspace: true, serverReachable: false, prepared: true) == nil
           && WorkspaceService.callNoteKey(inWorkspace: false, serverReachable: false, prepared: false) == nil, "SX3 T3: the call page says a call runs without the server")
}

/// Spec 4.3: the banner after 24 hours of waiting files.
func sx3T3Waiting() {
    let t0 = 1_800_000_000.0
    let e: [String: WorkspaceService.Entry] = [
        "orbit/live/a/a.md": .init(state: "pending", call: "orbit/live/a/a.md", preparedAt: t0),
        "orbit/video/a.recording.m4a": .init(state: "pending", call: "orbit/live/a/a.md", preparedAt: t0 + 60),
        "orbit/live/b/b.md": .init(state: "pending", call: "orbit/live/b/b.md", preparedAt: t0 + 3600),
        "orbit/live/c/c.md": .init(state: "confirmed", call: "orbit/live/c/c.md", preparedAt: t0 - 9e5),
    ]
    let w = WorkspaceService.waiting(e)
    expect(w == .init(files: 3, calls: 2, oldest: t0), "SX3 T3: three files of two calls wait, counted from the oldest")
    expect(WorkspaceService.banner(w, now: Date(timeIntervalSince1970: t0 + 23 * 3600)) == nil, "SX3 T3: no banner before 24 hours")
    let b = WorkspaceService.banner(w, now: Date(timeIntervalSince1970: t0 + 24 * 3600))
    expect(b?.key == "storage.pending.banner" && b?.args == ["n": "3", "m": "2"], "SX3 T3: after 24 hours the banner names N files of M calls")
    expect(WorkspaceService.banner(WorkspaceService.waiting([:]), now: Date()) == nil, "SX3 T3: nothing waits, no banner")
    let needed = WorkspaceService.neededCalls([
        "orbit/prep/x.md": .init(state: "downloaded", call: "next", preparedAt: t0),
        "orbit/prep/y.md": .init(state: "downloaded", call: "old", preparedAt: t0 - 8 * 86400),
        "orbit/live/a/a.md": .init(state: "pending", call: "live", preparedAt: t0),
    ], now: Date(timeIntervalSince1970: t0 + 86400))
    expect(needed == ["next"], "SX3 T3: only material prepared within the window is kept for an upcoming call")
}

/// The row's failing-first check: a call in the workspace with the server down. Nothing confirms a file, so the call's
/// files are all pending after it, the after-call wipe is refused, and every byte is still on disk.
func sx3T3ServerDownCall(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = t3Temp("down")
    defer { try? fm.removeItem(at: support) }
    var p = Project(name: "Orbit", slug: "orbit", root: support.appendingPathComponent("Orbit").path); p.storageMode = .server
    let req = WorkspaceService.startRequest(["project_dir": p.root], project: p, flagOn: true, support: support.path)
    let dir = req["project_dir"] as? String ?? ""
    let root = WorkspaceService.root(support: support.path)
    expect(dir.hasPrefix(root + "/"), "SX3 T3: the call records into the workspace")
    // what the recorder and the tips engine write during the call (no server anywhere)
    let call = (dir as NSString).appendingPathComponent("live/2026-12-12-weekly-sync")
    let md = (call as NSString).appendingPathComponent("weekly-sync.app.md")
    let files = [md, (call as NSString).appendingPathComponent(".work/weekly-sync.app.tips.jsonl"),
                 (dir as NSString).appendingPathComponent("video/weekly-sync.recording.m4a"),
                 (dir as NSString).appendingPathComponent("video/weekly-sync.recording.json")]
    for (i, f) in files.enumerated() {
        try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: f, contents: Data("Mike and Emily, line \(i)\n".utf8))
    }
    expect(Set(WorkspaceService.callFiles(transcript: md)) == Set(files), "SX3 T3: the server-down call's files are found")
    // the first file seen during the call
    let key = WorkspaceService.callKey(transcript: md, root: root) ?? ""
    let early = WorkspaceService.register(files: [md], call: key, root: root, bridge: bridge)
    expect(early.error == nil && early.added == [WorkspaceService.relative(md, root: root)!], "SX3 T3: the transcript is pending as soon as it is seen")
    // the end of the call
    guard let r = WorkspaceService.afterCall(transcript: md, root: root, bridge: bridge) else {
        expect(false, "SX3 T3: the call is in the workspace"); return
    }
    let rels = files.map { WorkspaceService.relative($0, root: root)! }
    expect(r.registered.error == nil && Set(r.registered.added) == Set(rels.dropFirst()) && !r.registered.added.contains(rels[0]),
           "SX3 T3: every other file of the call is registered once; the transcript is not marked again")
    expect(r.wipe.error == nil, "SX3 T3: the core answered the wipe (\(r.wipe.error ?? ""))")
    let pendingCount = rels.filter { r.wipe.entries[$0]?.state == "pending" }.count
    expect(pendingCount == rels.count, "SX3 T3: with the server down every file of the call is pending (\(pendingCount) of \(rels.count))")
    expect(r.wipe.wiped.isEmpty && Set(r.wipe.blocked) == Set(rels), "SX3 T3: the after-call wipe wipes nothing while a file waits")
    expect(files.allSatisfy { fm.fileExists(atPath: $0) }, "SX3 T3: every file of the call is still on disk")
    let again = WorkspaceService.afterCall(transcript: md, root: root, bridge: bridge)
    expect(again?.registered.added.isEmpty == true && again?.wipe.wiped.isEmpty == true, "SX3 T3: a second end registers nothing new and wipes nothing")
    // an app start right after: pending files are never touched
    let start = WorkspaceService.appStart(root: root, bridge: bridge)
    expect(start.error == nil && start.wiped.isEmpty && files.allSatisfy { fm.fileExists(atPath: $0) },
           "SX3 T3: the app-start wipe leaves every pending file")
    let w = WorkspaceService.waiting(start.entries)
    expect(w.files == rels.count, "SX3 T3: the waiting count is every file of the call")
}

/// Spec 4.2 item 5 through the core, with a control that the wipe does run: prepared material older than the window
/// goes, material for a call inside the window stays, a pending file stays.
func sx3T3AppStart(_ bridge: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = t3Temp("start")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let now = Date().timeIntervalSince1970
    let old = "orbit/prep/old-brief.md", next = "orbit/prep/next-brief.md", mine = "orbit/live/2026-12-01-intro/intro.app.md"
    for rel in [old, next, mine] {
        let f = (root as NSString).appendingPathComponent(rel)
        try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        fm.createFile(atPath: f, contents: Data("text\n".utf8))
    }
    func entry(_ state: String, _ call: String, _ at: Double) -> [String: Any] {
        ["state": state, "hmac_plain": NSNull(), "object_id": NSNull(), "call": call, "prepared_at": at, "updated_at": at,
         "rev": 1, "size": NSNull(), "mtime_ns": NSNull()]
    }
    let doc: [String: Any] = ["version": 1, "entries": [old: entry("downloaded", "old-call", now - 9 * 86400),
                                                        next: entry("downloaded", "next-call", now - 86400),
                                                        mine: entry("pending", "intro", now - 3 * 86400)]]
    try? JSONSerialization.data(withJSONObject: doc).write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent("manifest.json")))
    let r = WorkspaceService.appStart(root: root, bridge: bridge)
    expect(r.error == nil && r.wiped == [old], "SX3 T3: the app start wipes material no upcoming call needs (\(r.wiped))")
    expect(!fm.fileExists(atPath: (root as NSString).appendingPathComponent(old)), "SX3 T3: the old material is gone")
    expect(fm.fileExists(atPath: (root as NSString).appendingPathComponent(next)), "SX3 T3: material for a call inside the window stays")
    expect(fm.fileExists(atPath: (root as NSString).appendingPathComponent(mine)) && r.entries[mine]?.state == "pending",
           "SX3 T3: a pending file stays at app start")
    let w = WorkspaceService.waiting(r.entries)
    expect(WorkspaceService.banner(w, now: Date())?.args == ["n": "1", "m": "1"], "SX3 T3: a file three days old shows the banner")
}

/// Failures that need no core: no Python wipes nothing; no workspace yet does nothing.
func sx3T3FailClosedNoCore() {
    let fm = FileManager.default
    let support = t3Temp("nocore")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let f = (root as NSString).appendingPathComponent("orbit/prep/brief.md")
    try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: f, contents: Data("x\n".utf8))
    let none = WorkspaceService.Bridge(python: support.appendingPathComponent("no-python").path, coreDir: support.path)
    expect(WorkspaceService.appStart(root: root, bridge: none).error == "no python" && fm.fileExists(atPath: f), "SX3 T3: no Python, nothing wiped")
    let reg = WorkspaceService.afterCall(transcript: (root as NSString).appendingPathComponent("orbit/live/2026-12-12-a/a.app.md"), root: root, bridge: none)
    expect(reg?.registered.error == "no python" && reg?.wipe.error == "not registered", "SX3 T3: a failed register asks for no wipe")
    expect(WorkspaceService.appStart(root: support.appendingPathComponent("absent").path, bridge: none) == .init(),
           "SX3 T3: no workspace yet, nothing to do")
}

/// Failures through the core: a broken manifest and a core folder without the module wipe nothing.
func sx3T3FailClosed(_ b: WorkspaceService.Bridge) {
    let fm = FileManager.default
    let support = t3Temp("closed")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let f = (root as NSString).appendingPathComponent("orbit/prep/brief.md")
    try? fm.createDirectory(atPath: (f as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: f, contents: Data("x\n".utf8))
    try? Data("{not json".utf8).write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent("manifest.json")))
    let r = WorkspaceService.appStart(root: root, bridge: b)
    expect((r.error ?? "").hasPrefix("manifest") && fm.fileExists(atPath: f), "SX3 T3: an unreadable manifest wipes nothing")
    let wrongCore = WorkspaceService.Bridge(python: b.python, coreDir: support.path)
    expect((wrongCore.run(["op": "entries", "root": root]).error ?? "").hasPrefix("core") && fm.fileExists(atPath: f),
           "SX3 T3: a core without the module wipes nothing")
}
