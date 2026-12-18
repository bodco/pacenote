import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T16 opening another person's material and reopening one's own old call
// (breakdown 2.5, 3.1; spec 3.2, 4.2 item 6, 7). Failing first: after the call page closes no file of that call is
// left in the workspace; a `pending` file (the person's own unsaved edit) is never wiped; with the server down the page
// says so and shows nothing stale. The manifest steps run the real core (`livetips_m0.sx3.workspace`, engine-T7);
// only the network fetch is a fake that writes the bytes a download would.
func sx3CheckT16() async {
    sx3T16Paths()
    sx3T16Picks()
    sx3T16Hooks()
    await sx3T16List()
    let module = t16Repo.appendingPathComponent("spikes/m0/livetips_m0/sx3/workspace.py").path
    guard FileManager.default.fileExists(atPath: module) else {
        expect(false, "SX3 T16: spikes/m0/livetips_m0/sx3/workspace.py (engine-T7) is not in this tree; the open and close checks did not run")
        return
    }
    guard let (runner, bridge) = sx3T16Runner() else {
        expect(false, "SX3 T16: no candidate Python could import livetips_m0.sx3.workspace; the open and close checks did not run")
        return
    }
    sx3T16CloseWipesAll(runner)
    sx3T16PendingNeverWiped(runner, bridge)
    sx3T16EditedWhileOpen(runner)
    sx3T16ServerDown(runner)
    sx3T16CrashThenAppStart(runner, bridge)
    sx3T16ClosedWhileDownloading(runner)
    sx3T16FailClosed(runner, bridge)
}

private let t16Repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()

private func t16Temp(_ tag: String) -> URL {
    let d = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t16-\(tag)-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
    return d.resolvingSymlinksInPath()
}

/// A Python that runs the open script against the core (3.10 or newer): the first candidate that answers.
private func sx3T16Runner() -> (RemoteOpen.Runner, WorkspaceService.Bridge)? {
    let core = t16Repo.appendingPathComponent("spikes/m0").path
    var cands: [String] = []
    if let p = ProcessInfo.processInfo.environment["SX3_TEST_PYTHON"] { cands.append(p) }
    cands += [t16Repo.appendingPathComponent(".venv/bin/python").path,
              t16Repo.appendingPathComponent("spikes/m0/.venv/bin/python").path,
              NSHomeDirectory() + "/Library/Application Support/Pacenote/.venv/bin/python",
              NSHomeDirectory() + "/Library/Application Support/Pacenote/python/bin/python3",
              "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
    let probe = t16Temp("probe")
    defer { try? FileManager.default.removeItem(at: probe) }
    for py in cands where FileManager.default.isExecutableFile(atPath: py) {
        let r = RemoteOpen.Runner(python: py, coreDir: core, timeout: 60)
        if r.run(["op": "sweep", "root": probe.path, "keep": [String]()])["error"] == nil {
            return (r, WorkspaceService.Bridge(python: py, coreDir: core, timeout: 60))
        }
    }
    return nil
}

/// A fake download: writes each pick into the staging folder, or answers the given reason for every pick.
private func t16Fetch(_ reason: String? = nil, body: String = "opened\n", during: (() -> Void)? = nil) -> RemoteOpen.Fetch {
    { picks, staging in
        during?()
        return picks.map { p in
            if let r = reason { return RemoteOpen.Fetched(objectID: p.item.objectID, name: p.name, ok: false, reason: r) }
            FileManager.default.createFile(atPath: (staging as NSString).appendingPathComponent(p.name), contents: Data(body.utf8))
            return RemoteOpen.Fetched(objectID: p.item.objectID, name: p.name, ok: true)
        }
    }
}

private let t16Call = "dddddddd-dddd-dddd-dddd-dddddddddddd"
private let t16Project = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

private func t16ColleaguePicks() -> [RemoteOpen.Pick] {
    RemoteOpen.picks([
        .init(objectID: "11111111-1111-1111-1111-111111111111", kind: "transcript", relPath: "live/2026-12-01-weekly-sync/weekly-sync.app.md", callID: t16Call),
        .init(objectID: "22222222-2222-2222-2222-222222222222", kind: "recording", relPath: "video/weekly-sync.recording.m4a", callID: t16Call),
    ], target: .colleague(projectID: t16Project, callID: t16Call))
}

private func t16Exists(_ p: String) -> Bool { FileManager.default.fileExists(atPath: p) }

/// The routes, the list answer and the note texts.
func sx3T16Paths() {
    let col = RemoteOpen.Target.colleague(projectID: t16Project, callID: t16Call)
    expect(RemoteOpen.listPath(col) == "/v1/objects?project_id=\(t16Project)&call_id=\(t16Call)&current_only=true",
           "SX3 T16: a colleague's call lists the objects of that call")
    expect(RemoteOpen.listPath(.colleague(projectID: "../x", callID: t16Call)) == nil
           && RemoteOpen.listPath(.colleague(projectID: t16Project, callID: "a/b")) == nil, "SX3 T16: an id that could change the path is refused")
    expect(RemoteOpen.listPath(col, cursor: "n+2")?.hasSuffix("&cursor=n%2B2") == true, "SX3 T16: the cursor is sent encoded")
    expect(RemoteOpen.purpose(col) == "open" && RemoteOpen.purpose(.own(projectID: t16Project, folder: "orbit", prefixes: ["live/a/"])) == "own",
           "SX3 T16: another person's file opens with purpose open (a who-viewed row), one's own with purpose own")
    let body = #"{"items":[{"object_id":"11111111-1111-1111-1111-111111111111","kind":"transcript","rel_path":"live/a/a.app.md","call_id":"c1","current":true},{"object_id":"33333333-3333-3333-3333-333333333333","kind":"notes","current":false},{"object_id":"../../x","kind":"notes"}],"next_cursor":"p2"}"#
    let p = RemoteOpen.page(Data(body.utf8))
    expect(p?.items.map(\.objectID) == ["11111111-1111-1111-1111-111111111111"] && p?.next == "p2",
           "SX3 T16: the list keeps current objects with a safe id and the next cursor")
    expect(RemoteOpen.page(Data(#"{"detail":"x"}"#.utf8)) == nil, "SX3 T16: a body that is not a list is not read as an empty one")
    expect(RemoteOpen.noteKey(.serverDown) == "storage.serverDown" && RemoteOpen.noteKey(.nothing) == nil && RemoteOpen.noteKey(nil) == nil,
           "SX3 T16: with the server down the page says so")
    let ws = "/Users/example/Library/Application Support/Pacenote/workspace/orbit"
    expect(RemoteOpen.ownPrefixes(transcript: ws + "/live/2026-12-01-weekly-sync/weekly-sync.app.md", projectDir: ws)
           == ["live/2026-12-01-weekly-sync/weekly-sync.", "video/weekly-sync.recording"],
           "SX3 T16: one's own call is its files in its folder (PB-122-int-H: not the folder's other calls) and its recordings")
    expect(RemoteOpen.ownPrefixes(transcript: ws + "/live/weekly-sync.md", projectDir: ws) == ["live/weekly-sync.", "video/weekly-sync.recording"],
           "SX3 T16: a flat legacy call is its stem in live/ and its recordings")
    expect(RemoteOpen.ownPrefixes(transcript: "/Users/example/Projects/Orbit/live/a/a.md", projectDir: ws).isEmpty,
           "SX3 T16: a call outside the workspace project has nothing to reopen")
}

/// Where each file lands: a colleague's under `.open/<call>/`, one's own at its own path; unsafe paths are dropped.
func sx3T16Picks() {
    let ps = t16ColleaguePicks()
    expect(ps.map(\.rel) == [".open/\(t16Call)/weekly-sync.app.md", ".open/\(t16Call)/weekly-sync.recording.m4a"],
           "SX3 T16: a colleague's files open under .open/<call>/, never next to the person's own calls")
    let other = RemoteOpen.picks([.init(objectID: "99999999-9999-9999-9999-999999999999", kind: "notes", relPath: "x.md", callID: "another")],
                                 target: .colleague(projectID: t16Project, callID: t16Call))
    expect(other.isEmpty, "SX3 T16: an object of another call is not opened on this page")
    let hidden = RemoteOpen.picks([.init(objectID: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", kind: "file", relPath: "../.ssh", callID: nil)],
                                  target: .colleague(projectID: t16Project, callID: t16Call))
    expect(hidden.map(\.rel) == [".open/\(t16Call)/file-aaaaaaaa"], "SX3 T16: a hidden or odd file name gets a plain one")
    let own = RemoteOpen.Target.own(projectID: t16Project, folder: "orbit", prefixes: ["live/2026-12-01-weekly-sync/", "video/weekly-sync.recording"])
    let mine = RemoteOpen.picks([
        .init(objectID: "44444444-4444-4444-4444-444444444444", kind: "transcript", relPath: "live/2026-12-01-weekly-sync/weekly-sync.app.md"),
        .init(objectID: "55555555-5555-5555-5555-555555555555", kind: "recording", relPath: "video/weekly-sync.recording.m4a"),
        .init(objectID: "66666666-6666-6666-6666-666666666666", kind: "transcript", relPath: "live/2026-12-02-intro/intro.app.md"),
        .init(objectID: "77777777-7777-7777-7777-777777777777", kind: "notes", relPath: "live/2026-12-01-weekly-sync/../../../x"),
        .init(objectID: "88888888-8888-8888-8888-888888888888", kind: "notes", relPath: "/etc/x"),
    ], target: own)
    expect(mine.map(\.rel) == ["orbit/live/2026-12-01-weekly-sync/weekly-sync.app.md", "orbit/video/weekly-sync.recording.m4a"],
           "SX3 T16: one's own call goes back to its own path; another call and a path that leaves the folder are not opened")
}

/// The list: every page followed, no answer or a 5xx is the server down, a 4xx refused (metadata only, no download).
func sx3T16List() async {
    let col = RemoteOpen.Target.colleague(projectID: t16Project, callID: t16Call)
    func env(_ answer: @escaping (String) -> (Data, Int)?) -> RemoteOpen.Env {
        RemoteOpen.Env(root: "/nonexistent", runner: RemoteOpen.Runner(python: "/nonexistent", coreDir: "/nonexistent"), api: "https://api.example.invalid",
                       get: { answer($0) }, token: { nil })
    }
    let one = #"{"items":[{"object_id":"11111111-1111-1111-1111-111111111111","kind":"transcript","call_id":"\#(t16Call)"}],"next_cursor":"p2"}"#
    let two = #"{"items":[{"object_id":"22222222-2222-2222-2222-222222222222","kind":"recording","call_id":"\#(t16Call)"}]}"#
    let paged = await RemoteOpen.list(col, env: env { $0.contains("cursor=p2") ? (Data(two.utf8), 200) : (Data(one.utf8), 200) })
    expect(paged == .items([.init(objectID: "11111111-1111-1111-1111-111111111111", kind: "transcript", callID: t16Call),
                            .init(objectID: "22222222-2222-2222-2222-222222222222", kind: "recording", callID: t16Call)]),
           "SX3 T16: the list follows the next cursor")
    let none = await RemoteOpen.list(col, env: env { _ in nil })
    expect(none == .offline, "SX3 T16: no answer from the server is the server down")
    let bad = await RemoteOpen.list(col, env: env { _ in (Data(), 502) })
    expect(bad == .offline, "SX3 T16: a 5xx is the server down too")
    let closed = await RemoteOpen.list(col, env: env { _ in (Data(#"{"code":"forbidden"}"#.utf8), 403) })
    expect(closed == .refused("http_403"), "SX3 T16: a policy that is closed refuses, it is not the server down")
    let out = await RemoteOpen.open(session: "s", target: col, picks: [], env: env { _ in nil })
    expect(out == .refused("unauthorized"), "SX3 T16: signed out, nothing is fetched")
}

/// The page hooks are where the row says: the team list's open action, and the call pages' open and close.
func sx3T16Hooks() {
    let src = t16Repo.appendingPathComponent("app/Sources/LiveTips")
    let tab = (try? String(contentsOf: src.appendingPathComponent("TeamTab.swift"), encoding: .utf8)) ?? ""
    let page = (try? String(contentsOf: src.appendingPathComponent("CallPage.swift"), encoding: .utf8)) ?? ""
    expect(tab.contains("RemoteOpen.remember(call: i.id, project: i.projectID)"), "SX3 T16: the team list's open action remembers the call's project")
    expect(tab.contains(".onDisappear { remoteClose() }") && page.contains(".onDisappear { remoteClose() }"),
           "SX3 T16: both call pages wipe what they opened when they close")
    expect(page.contains("remoteClose(); remoteOpenOwn()"), "SX3 T16: a call page reused for another call closes the old session first")
    expect(tab.contains("Button(pick.item.name) { remoteOpen(pick) }"), "SX3 T16: a colleague's file downloads only when the person opens it")
}

/// Failing first 1: after the page closes no file of that call is left in the workspace (and no staging file).
func sx3T16CloseWipesAll(_ runner: RemoteOpen.Runner) {
    let support = t16Temp("close")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    let ps = t16ColleaguePicks()
    let out = RemoteOpen.openSync(session: s, picks: ps, root: root, runner: runner, fetch: t16Fetch())
    guard case .opened(let o) = out else { expect(false, "SX3 T16: the colleague's files open (\(out))"); RemoteOpen.deactivate(s); return }
    expect(o.files.count == 2 && o.files.values.allSatisfy(t16Exists), "SX3 T16: the opened files are in the workspace")
    let ents = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: root + "/manifest.json")))) as? [String: Any]
    let e = (ents?["entries"] as? [String: [String: Any]])?[ps[0].rel]
    expect(e?["state"] as? String == "downloaded" && (e?["call"] as? String)?.hasPrefix("open/" + s + "/") == true,
           "SX3 T16: an opened file is downloaded and belongs to the page's session")
    expect(!t16Exists(RemoteOpen.staging(root: root, session: s)), "SX3 T16: nothing is left in the staging folder after the open")
    RemoteOpen.deactivate(s)
    let r = RemoteOpen.closeSync(session: s, root: root, runner: runner)
    expect(r.error == nil && Set(r.wiped) == Set(ps.map(\.rel)), "SX3 T16: closing the page wipes every file it opened")
    expect(!o.files.values.contains(where: t16Exists) && !t16Exists(root + "/.open/" + t16Call), "SX3 T16: after close no file of that call is left")
    expect(r.entries.isEmpty, "SX3 T16: the manifest no longer lists the call's files")
}

/// Failing first 2: a `pending` file (one's own unsaved edit) is never replaced and never wiped.
func sx3T16PendingNeverWiped(_ runner: RemoteOpen.Runner, _ bridge: WorkspaceService.Bridge) {
    let support = t16Temp("pending")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let notes = root + "/orbit/live/2026-12-01-weekly-sync/weekly-sync.app.notes.md"
    try? FileManager.default.createDirectory(atPath: (notes as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    FileManager.default.createFile(atPath: notes, contents: Data("my unsaved edit\n".utf8))
    let reg = WorkspaceService.register(files: [notes], call: "orbit/live/2026-12-01-weekly-sync/weekly-sync.app.md", root: root, bridge: bridge)
    expect(reg.entries["orbit/live/2026-12-01-weekly-sync/weekly-sync.app.notes.md"]?.state == "pending", "SX3 T16: the own edit is pending")
    let own = RemoteOpen.Target.own(projectID: t16Project, folder: "orbit", prefixes: ["live/2026-12-01-weekly-sync/"])
    let ps = RemoteOpen.picks([
        .init(objectID: "44444444-4444-4444-4444-444444444444", kind: "transcript", relPath: "live/2026-12-01-weekly-sync/weekly-sync.app.md"),
        .init(objectID: "55555555-5555-5555-5555-555555555555", kind: "notes", relPath: "live/2026-12-01-weekly-sync/weekly-sync.app.notes.md"),
    ], target: own)
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    let out = RemoteOpen.openSync(session: s, picks: ps, root: root, runner: runner, fetch: t16Fetch(body: "server copy\n"))
    RemoteOpen.deactivate(s)
    guard case .opened(let o) = out else { expect(false, "SX3 T16: the own old call opens (\(out))"); return }
    expect(o.kept == ["orbit/live/2026-12-01-weekly-sync/weekly-sync.app.notes.md"], "SX3 T16: the pending file is kept, not downloaded over")
    expect((try? String(contentsOfFile: notes, encoding: .utf8)) == "my unsaved edit\n", "SX3 T16: the pending file still holds the own edit")
    let r = RemoteOpen.closeSync(session: s, root: root, runner: runner)
    expect(t16Exists(notes) && r.entries["orbit/live/2026-12-01-weekly-sync/weekly-sync.app.notes.md"]?.state == "pending",
           "SX3 T16: closing the page never wipes a pending file")
    expect(!t16Exists(root + "/orbit/live/2026-12-01-weekly-sync/weekly-sync.app.md"), "SX3 T16: the downloaded transcript of the same call is wiped")
}

/// A file the person changed while it was open turns pending and stays; the page's other files still go.
func sx3T16EditedWhileOpen(_ runner: RemoteOpen.Runner) {
    let support = t16Temp("edited")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    guard case .opened(let o) = RemoteOpen.openSync(session: s, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch()),
          let edited = o.files["11111111-1111-1111-1111-111111111111"], let other = o.files["22222222-2222-2222-2222-222222222222"] else {
        expect(false, "SX3 T16: the files open before the edit"); RemoteOpen.deactivate(s); return
    }
    Thread.sleep(forTimeInterval: 0.05)
    try? Data("opened\nand changed by hand\n".utf8).write(to: URL(fileURLWithPath: edited))
    RemoteOpen.deactivate(s)
    let r = RemoteOpen.closeSync(session: s, root: root, runner: runner)
    expect(t16Exists(edited) && r.reclaimed.contains(".open/\(t16Call)/weekly-sync.app.md"), "SX3 T16: a file changed while open becomes pending and stays")
    expect(!t16Exists(other), "SX3 T16: the changed file does not hold back the page's other files")
}

/// Failing first 3: with the server down the page says so and shows nothing stale (an earlier session's copy goes).
func sx3T16ServerDown(_ runner: RemoteOpen.Runner) {
    let support = t16Temp("down")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let old = RemoteOpen.newSession()
    RemoteOpen.activate(old)
    guard case .opened(let first) = RemoteOpen.openSync(session: old, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch()) else {
        expect(false, "SX3 T16: an earlier page opened the files"); RemoteOpen.deactivate(old); return
    }
    RemoteOpen.deactivate(old)                     // that page went away without its close (a crash)
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    let out = RemoteOpen.openSync(session: s, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch("offline"))
    RemoteOpen.deactivate(s)
    expect(out == .serverDown && RemoteOpen.noteKey(out) == "storage.serverDown", "SX3 T16: the server down: the page says Pacenote server unreachable")
    expect(!first.files.values.contains(where: t16Exists), "SX3 T16: the server down: no earlier copy is left to show as if it were current")
    expect(!t16Exists(RemoteOpen.staging(root: root, session: s)), "SX3 T16: the server down: no half download is left")
    // a 5xx after the retries is the server down as well
    let s2 = RemoteOpen.newSession()
    RemoteOpen.activate(s2)
    expect(RemoteOpen.openSync(session: s2, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch("server_error")) == .serverDown,
           "SX3 T16: a server answering 5xx: the page says it is unreachable")
    RemoteOpen.deactivate(s2)
    // a download killed by a quit left decrypted bytes in a staging folder: the next open removes them
    let dead = RemoteOpen.staging(root: root, session: "dead-session")
    try? FileManager.default.createDirectory(atPath: dead, withIntermediateDirectories: true)
    FileManager.default.createFile(atPath: dead + "/f0", contents: Data("half\n".utf8))
    let s3 = RemoteOpen.newSession()
    RemoteOpen.activate(s3)
    _ = RemoteOpen.openSync(session: s3, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch("offline"))
    RemoteOpen.deactivate(s3)
    expect(!t16Exists(dead), "SX3 T16: a staging folder of a session that is gone is removed by the next open")
}

/// A crash with a page open: the app-start wipe (app-T3) removes the opened files, they are never kept as prepared.
func sx3T16CrashThenAppStart(_ runner: RemoteOpen.Runner, _ bridge: WorkspaceService.Bridge) {
    let support = t16Temp("crash")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    guard case .opened(let o) = RemoteOpen.openSync(session: s, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch()) else {
        expect(false, "SX3 T16: the files open before the crash"); RemoteOpen.deactivate(s); return
    }
    RemoteOpen.deactivate(s)
    let r = WorkspaceService.appStart(root: root, bridge: bridge)
    expect(r.error == nil && !o.files.values.contains(where: t16Exists), "SX3 T16: after a crash the next app start wipes what a page opened")
}

/// The page closed while the download ran: nothing it fetched stays.
func sx3T16ClosedWhileDownloading(_ runner: RemoteOpen.Runner) {
    let support = t16Temp("race")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    let out = RemoteOpen.openSync(session: s, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch(during: { RemoteOpen.deactivate(s) }))
    expect(out == .nothing, "SX3 T16: a page closed during the download shows nothing")
    let left = t16ColleaguePicks().map { root + "/" + $0.rel }.filter(t16Exists)
    expect(left.isEmpty && !t16Exists(RemoteOpen.staging(root: root, session: s)), "SX3 T16: a page closed during the download leaves no file (\(left))")
    let never = RemoteOpen.newSession()
    expect(RemoteOpen.openSync(session: never, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch()) == .nothing,
           "SX3 T16: a session that is not open downloads nothing")
}

/// No Python, no core: nothing is opened and nothing is wiped.
func sx3T16FailClosed(_ runner: RemoteOpen.Runner, _ bridge: WorkspaceService.Bridge) {
    let support = t16Temp("closed")
    defer { try? FileManager.default.removeItem(at: support) }
    let root = support.appendingPathComponent("workspace").path
    let none = RemoteOpen.Runner(python: support.appendingPathComponent("no-python").path, coreDir: support.path)
    let s = RemoteOpen.newSession()
    RemoteOpen.activate(s)
    guard case .opened(let o) = RemoteOpen.openSync(session: s, picks: t16ColleaguePicks(), root: root, runner: runner, fetch: t16Fetch()) else {
        expect(false, "SX3 T16: the files open before the core goes away"); RemoteOpen.deactivate(s); return
    }
    if case .failed = RemoteOpen.openSync(session: s, picks: t16ColleaguePicks(), root: root, runner: none, fetch: t16Fetch()) {} else {
        expect(false, "SX3 T16: without the core an open fails")
    }
    RemoteOpen.deactivate(s)
    let r = RemoteOpen.closeSync(session: s, root: root, runner: none)
    expect(r.error != nil && o.files.values.allSatisfy(t16Exists), "SX3 T16: without the core a close wipes nothing (and says so)")
    _ = RemoteOpen.closeSync(session: s, root: root, runner: runner)
}
