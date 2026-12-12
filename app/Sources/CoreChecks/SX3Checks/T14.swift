import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T14 Drive fallback in the migration (spec 8.2 item 2, decision 5; breakdown 2.5,
// 3.1). Failing first: a `needs_fetch` for a call with a Drive id ends in a workspace file the engine confirms; the fetch
// path makes no Drive delete call; a person with the Drive upload on still has it on after the switch, a new account has
// it off. A fake Drive client records every request; a fake engine hand-back follows `Migration.fetched` of engine-T8
// (only a waiting ref, only a regular file) and confirms the bytes it would upload. Only TEST-ONLY values.
func sx3CheckT14() async {
    await sx3T14FetchRecording()
    await sx3T14FetchTranscript()
    await sx3T14NothingToFetch()
    await sx3T14DriveFailures()
    sx3T14NoDeleteAndNoTokenToServer()
    sx3T14Decision5()
}

private let t14Token = "TEST-ONLY-google-token"
private let t14Stem = "2026-11-05-1500-retro"
private let t14Video = "video/2026-11-05-1500-retro.recording.mp4"
private let t14Bytes = Data("TEST-ONLY recording bytes from Drive".utf8)

/// A Drive that knows some file ids. Records every request it is asked for.
private final class T14FakeDrive: SX3DriveClient {
    var files: [String: Data] = [:]
    var status: Int?                    // forced answer (404, 0, 500); nil = 200 for a known id, 404 otherwise
    var empty = false
    private(set) var requests: [URLRequest] = []
    func get(_ request: URLRequest, to file: URL) async -> Int {
        requests.append(request)
        if let s = status { return s }
        let id = request.url?.pathComponents.last ?? ""
        guard let d = files[id] else { return 404 }
        try? (empty ? Data() : d).write(to: file)
        return 200
    }
}

/// The engine side (engine-T8 `Migration.fetched` and the next run's upload), faked: a ref it waits for and a regular
/// file are taken; the upload reads the file at that path and the server confirms its bytes.
private final class T14FakeEngine {
    var waiting: Set<String>
    var expected: [String: Data]
    private(set) var handed: [(ref: String, path: String)] = []
    private(set) var confirmed: [String: String] = [:]      // ref -> path uploaded from
    init(waiting: Set<String>, expected: [String: Data]) { self.waiting = waiting; self.expected = expected }
    func fetched(_ ref: String, _ path: String) -> Bool {
        handed.append((ref, path))
        let fm = FileManager.default
        var dir: ObjCBool = false
        guard waiting.contains(ref), (try? fm.destinationOfSymbolicLink(atPath: path)) == nil,
              fm.fileExists(atPath: path, isDirectory: &dir), !dir.boolValue else { return false }
        waiting.remove(ref)
        if let d = fm.contents(atPath: path), d == expected[ref] { confirmed[ref] = path }
        return true
    }
}

private func t14Dirs() -> (root: String, fetchRoot: String, cleanup: () -> Void) {
    let base = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-t14-\(UUID().uuidString)")
    let root = base.appendingPathComponent("orbit").path, fetchRoot = base.appendingPathComponent("workspace").path
    try? FileManager.default.createDirectory(atPath: (root as NSString).appendingPathComponent("video"), withIntermediateDirectories: true)
    try? FileManager.default.createDirectory(atPath: fetchRoot, withIntermediateDirectories: true)
    return (root, fetchRoot, { try? FileManager.default.removeItem(at: base) })
}

private func t14WriteRecordingMeta(_ root: String, driveID: String, account: String = "mike@example.com") {
    var m = RecordingMeta()
    m.title = "Retro"; m.project = "orbit"
    var p = RecordingMeta.Part(file: (t14Video as NSString).lastPathComponent, kind: "video", started: Date(timeIntervalSince1970: 1_762_350_000))
    p.seconds = 60; p.bytes = Int64(t14Bytes.count); p.driveID = driveID; p.driveAccount = account
    m.parts = [p]
    m.save((root as NSString).appendingPathComponent("video/\(t14Stem).recording.json"))
}

/// The row's failing-first check: a needs_fetch for a recording with a Drive id ends in a workspace file the engine confirms.
func sx3T14FetchRecording() async {
    let (root, fetchRoot, cleanup) = t14Dirs()
    defer { cleanup() }
    t14WriteRecordingMeta(root, driveID: "drive-file-2")
    let drive = T14FakeDrive(); drive.files["drive-file-2"] = t14Bytes
    let engine = T14FakeEngine(waiting: [t14Video], expected: [t14Video: t14Bytes])
    var asked: [String] = []
    let out = await SX3DriveFetch.fetch(ref: t14Video, project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                        token: { asked.append($0); return t14Token }, handBack: { engine.fetched($0, $1) })
    let dest = SX3DriveFetch.destination(fetchRoot: fetchRoot, project: "orbit", ref: t14Video) ?? "?"
    expect(out == .handedBack(dest), "SX3 T14: a needs_fetch with a Drive id is fetched and handed back (\(out))")
    expect(engine.confirmed[t14Video] == dest, "SX3 T14: the engine confirms the fetched workspace file")
    expect(FileManager.default.contents(atPath: dest) == t14Bytes, "SX3 T14: the workspace file holds the Drive copy's bytes")
    expect(dest.hasPrefix(fetchRoot + "/drive-fetch/orbit/") && !dest.hasPrefix(root + "/"), "SX3 T14: the copy is in the fetch folder, not in the project")
    expect(!FileManager.default.fileExists(atPath: (root as NSString).appendingPathComponent(t14Video)), "SX3 T14: the project folder is not written")
    let leftovers = ((try? FileManager.default.contentsOfDirectory(atPath: (dest as NSString).deletingLastPathComponent)) ?? []).filter { $0.hasSuffix(".part") }
    expect(leftovers.isEmpty, "SX3 T14: no part file is left")
    expect(asked == ["mike@example.com"], "SX3 T14: the token of the account that uploaded the copy")
    expect(drive.requests.count == 1 && drive.requests[0].url?.path == "/drive/v3/files/drive-file-2", "SX3 T14: one read by the file id from recording.json")
    // a repeated needs_fetch: the copy the engine holds is never fetched again and never removed
    let again = await SX3DriveFetch.fetch(ref: t14Video, project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                          token: { _ in t14Token }, handBack: { engine.fetched($0, $1) })
    expect(again == .notAccepted && drive.requests.count == 1 && FileManager.default.contents(atPath: dest) == t14Bytes,
           "SX3 T14: a second fetch of a handed-back ref keeps the engine's file and asks Drive nothing")
    engine.waiting.insert(t14Video)            // the engine lost the path (a restart) and asks again
    let resumed = await SX3DriveFetch.fetch(ref: t14Video, project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                            token: { _ in t14Token }, handBack: { engine.fetched($0, $1) })
    expect(resumed == .handedBack(dest) && drive.requests.count == 1, "SX3 T14: a copy already fetched is handed back again without a download")
    // the id comes from this Mac's metadata, never from the worker: a second needs_fetch for a ref the meta does not list fetches nothing
    let other = await SX3DriveFetch.fetch(ref: "video/other.mp4", project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                          token: { _ in t14Token }, handBack: { engine.fetched($0, $1) })
    expect(other == .noDriveCopy && drive.requests.count == 1, "SX3 T14: a file the metadata does not list is not fetched")
}

func sx3T14FetchTranscript() async {
    let (root, fetchRoot, cleanup) = t14Dirs()
    defer { cleanup() }
    let callDir = (root as NSString).appendingPathComponent("live/\(t14Stem)")
    // a call folder keeps <stem>.drive.json in its .work/ (CallLayout.place), as engine-T8's drive_listed reads it
    try? FileManager.default.createDirectory(atPath: (callDir as NSString).appendingPathComponent(".work"), withIntermediateDirectories: true)
    let ref = "live/\(t14Stem)/\(t14Stem).md"
    var dm = DriveTranscriptMeta(); dm.fileID = "drive-md-7"; dm.account = "emily@example.com"
    dm.save(DriveTranscript.metaPath(transcript: (root as NSString).appendingPathComponent(ref)))
    let text = Data("# Retro\n\nTEST-ONLY transcript\n".utf8)
    let drive = T14FakeDrive(); drive.files["drive-md-7"] = text
    let engine = T14FakeEngine(waiting: [ref], expected: [ref: text])
    var asked: [String] = []
    let out = await SX3DriveFetch.fetch(ref: ref, project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                        token: { asked.append($0); return t14Token }, handBack: { engine.fetched($0, $1) })
    expect(SX3DriveFetch.source(root: root, ref: ref) == SX3DriveFetch.Source(fileID: "drive-md-7", account: "emily@example.com", kind: "transcript"),
           "SX3 T14: a transcript's Drive id comes from its .drive.json")
    if case .handedBack = out {} else { expect(false, "SX3 T14: a transcript with a Drive copy is fetched (\(out))") }
    expect(engine.confirmed[ref] != nil && asked == ["emily@example.com"], "SX3 T14: the engine confirms the fetched transcript")
}

func sx3T14NothingToFetch() async {
    let (root, fetchRoot, cleanup) = t14Dirs()
    defer { cleanup() }
    t14WriteRecordingMeta(root, driveID: "drive-file-2")
    let drive = T14FakeDrive(); drive.files["drive-file-2"] = t14Bytes
    var handed = 0
    func run(_ ref: String) async -> SX3DriveFetch.Outcome {
        await SX3DriveFetch.fetch(ref: ref, project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                  token: { _ in t14Token }, handBack: { _, _ in handed += 1; return true })
    }
    // a local copy wins (spec 8.2 item 2: download only when the local file is gone)
    let local = (root as NSString).appendingPathComponent(t14Video)
    try? Data("local".utf8).write(to: URL(fileURLWithPath: local))
    let l = await run(t14Video)
    expect(l == .localCopy, "SX3 T14: a file still on this Mac is not fetched")
    try? FileManager.default.removeItem(atPath: local)
    // refs that are not plain project paths, and files that never go raw
    for bad in ["../secret.mp4", "/etc/passwd", "video//x.mp4", "video/./x.mp4", "video\\x.mp4", "",
                "live/\(t14Stem)/.work/\(t14Stem).tips.jsonl", "people/mike.voices.json", "live/\(t14Stem)/\(t14Stem).speakers.json"] {
        let r = await run(bad)
        expect(r == .refused, "SX3 T14: ref \(bad.debugDescription) is refused")
    }
    // a Drive id that is not a plain id never goes into a URL
    t14WriteRecordingMeta(root, driveID: "abc?alt=json&x=../y")
    let weird = await run(t14Video)
    expect(weird == .noDriveCopy, "SX3 T14: a malformed Drive id is not requested")
    t14WriteRecordingMeta(root, driveID: "")
    let none = await run(t14Video)
    expect(none == .noDriveCopy, "SX3 T14: a part without a Drive id has nothing to fetch")
    expect(drive.requests.isEmpty && handed == 0, "SX3 T14: none of these asked Drive or the engine")
    expect(SX3DriveFetch.destination(fetchRoot: fetchRoot, project: "../x", ref: t14Video) == nil
           && SX3DriveFetch.destination(fetchRoot: fetchRoot, project: "a/b", ref: t14Video) == nil, "SX3 T14: a project id is one plain folder name")
}

func sx3T14DriveFailures() async {
    let (root, fetchRoot, cleanup) = t14Dirs()
    defer { cleanup() }
    t14WriteRecordingMeta(root, driveID: "drive-file-2")
    let dest = SX3DriveFetch.destination(fetchRoot: fetchRoot, project: "orbit", ref: t14Video)!
    var handed = 0
    func run(_ drive: T14FakeDrive, token: String? = t14Token, accept: Bool = true) async -> SX3DriveFetch.Outcome {
        await SX3DriveFetch.fetch(ref: t14Video, project: "orbit", root: root, fetchRoot: fetchRoot, client: drive,
                                  token: { _ in token }, handBack: { _, _ in handed += 1; return accept })
    }
    func noFiles() -> Bool {
        let dir = (dest as NSString).deletingLastPathComponent
        return ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).isEmpty
    }
    let gone = T14FakeDrive()
    let r404 = await run(gone)
    expect(r404 == .drive(404) && noFiles(), "SX3 T14: a copy gone in Drive stays pending, nothing is left behind")
    let off = T14FakeDrive(); off.status = 0
    let r0 = await run(off)
    expect(r0 == .drive(0) && noFiles(), "SX3 T14: no network: try later, nothing is left behind")
    let emptyDrive = T14FakeDrive(); emptyDrive.files["drive-file-2"] = t14Bytes; emptyDrive.empty = true
    let rEmpty = await run(emptyDrive)
    expect(rEmpty == .badFile && noFiles(), "SX3 T14: an empty answer is not handed back")
    let noTok = T14FakeDrive()
    let rTok = await run(noTok, token: nil)
    expect(rTok == .noToken && noTok.requests.isEmpty, "SX3 T14: no Google token, no request")
    expect(handed == 0, "SX3 T14: a failed fetch is never handed to the engine")
    let ok = T14FakeDrive(); ok.files["drive-file-2"] = t14Bytes
    let refused = await run(ok, accept: false)
    expect(refused == .notAccepted && !FileManager.default.fileExists(atPath: dest), "SX3 T14: a copy the engine does not take is removed again")
}

/// The fetch path makes no Drive delete call, and the server never gets the Drive token.
func sx3T14NoDeleteAndNoTokenToServer() {
    func onlyReads(_ rs: [URLRequest]) -> Bool {
        rs.allSatisfy { r in
            r.httpMethod == "GET" && r.httpBody == nil && r.url?.host == "www.googleapis.com"
                && (r.url?.query ?? "").contains("alt=media") && !(r.url?.query ?? "").contains("trashed")
        }
    }
    guard let r = SX3DriveFetch.request(fileID: "drive-file-2", token: t14Token) else { expect(false, "SX3 T14: a request for a plain id"); return }
    expect(onlyReads([r]), "SX3 T14: the only Drive request is a GET of the content")
    expect((r.url?.query ?? "").contains("supportsAllDrives=true"), "SX3 T14: a copy on a shared drive is read too")
    expect(r.value(forHTTPHeaderField: "Authorization") == "Bearer " + t14Token, "SX3 T14: the Google token goes only to Google")
    // negative controls: a delete or a trash call would be caught by the same check
    var del = r; del.httpMethod = "DELETE"
    var trash = r; trash.httpMethod = "PATCH"; trash.httpBody = Data(#"{"trashed":true}"#.utf8)
    expect(!onlyReads([r, del]) && !onlyReads([trash]), "SX3 T14: a delete or a trash request is detected")
    expect(SX3DriveFetch.request(fileID: "../x", token: t14Token) == nil && SX3DriveFetch.request(fileID: "", token: t14Token) == nil,
           "SX3 T14: no request for an id that is not plain")
    // the hand-back to the engine (and so to the server) has the ref and the local path only
    let line = String(decoding: SX3DriveFetch.fetchedLine(ref: t14Video, path: "/tmp/ws/drive-fetch/orbit/" + t14Video), as: UTF8.self)
    let o = ((try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any]) ?? [:]
    expect(line.hasSuffix("\n") && o["op"] as? String == "fetched" && o["ref"] as? String == t14Video && Set(o.keys) == ["op", "ref", "path"],
           "SX3 T14: the fetched line names the ref and the path only")
    expect(!line.contains(t14Token) && !line.lowercased().contains("bearer"), "SX3 T14: no Drive token in the hand-back")
}

/// Decision 5: "Upload recordings to Google Drive" is off for a new account and stays on for a person who had it on.
func sx3T14Decision5() {
    expect(!SX3DriveFetch.uploadsToDriveAutomatically(RecordingSettings()), "SX3 T14: a new account has the Drive upload off")
    let blank = try? JSONDecoder().decode(RecordingSettings.self, from: Data("{}".utf8))
    expect(blank.map { !SX3DriveFetch.uploadsToDriveAutomatically($0) } == true, "SX3 T14: a config without the setting has it off")
    let on = try? JSONDecoder().decode(RecordingSettings.self, from: Data(#"{"drive":"auto","auto":true}"#.utf8))
    let again = on.flatMap { try? JSONEncoder().encode($0) }.flatMap { try? JSONDecoder().decode(RecordingSettings.self, from: $0) }
    expect(on.map(SX3DriveFetch.uploadsToDriveAutomatically) == true && again.map(SX3DriveFetch.uploadsToDriveAutomatically) == true,
           "SX3 T14: a person who had the Drive upload on keeps it after the switch (read and saved again)")
}
