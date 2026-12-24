import Foundation
import LiveTipsCore

/// PB-377: the app quit (or crashed) after a call ended and before its notes were written, and nothing wrote them
/// later: the launch cleanup finished the transcript only. Failing first: on the base there is no NotesOwed mark,
/// no launch writer, and an M2 call whose transcript is confirmed is wiped at the next start without its notes.
func notesOwedPB377() {
    let fm = FileManager.default
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb377-\(UUID().uuidString)")
    try? fm.createDirectory(at: tmp, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: tmp) }
    let path = NotesOwed.path(appRoot: tmp.path)
    let call = "/tmp/example-work/orbit/live/2026-12-20-sync-with-mike/2026-12-20-sync-with-mike.app.md"
    let end = 1_800_000_000.0
    let before = Date(timeIntervalSince1970: end - 600), after = Date(timeIntervalSince1970: end + 60)

    // the file: state/notes-owed.json, a round trip, one update at a time; an empty state leaves no file
    expect(path.hasSuffix("/state/notes-owed.json"), "PB-377: the mark lives in state/notes-owed.json (\(path))")
    expect(NotesOwed.load(path: path) == NotesOwed(), "PB-377: no file is no mark")
    NotesOwed.update(path: path) { $0.owe(call, at: end, continued: false) }
    let loaded = NotesOwed.load(path: path)
    expect(loaded.calls[call] == NotesOwed.Mark(at: end, tries: 0, continued: false), "PB-377: the mark is written at the end of the call (\(loaded))")
    NotesOwed.update(path: path) { s in s.calls[call]?.tries = 2; s.owe(call, at: end + 5, continued: false) }
    expect(NotesOwed.load(path: path).calls[call] == NotesOwed.Mark(at: end + 5, tries: 2, continued: false),
           "PB-377: a second end of the same call keeps its tries and takes the later end")
    NotesOwed.update(path: path) { $0.calls[call] = nil }
    expect(!fm.fileExists(atPath: path), "PB-377: the last mark removed removes the file")
    try? Data("not json".utf8).write(to: URL(fileURLWithPath: path))
    expect(NotesOwed.load(path: path) == NotesOwed(), "PB-377: an unreadable file is no mark (nothing is written from a guess)")
    try? fm.removeItem(atPath: path)

    // when a call owes its notes: AI allowed for the project, an After the call way, lines (or a tail still running)
    expect(NotesOwed.due(saved: true, aiAllowed: true, routeOK: true, lines: 12, tailRunning: false), "PB-377: a normal call owes its notes")
    expect(NotesOwed.due(saved: true, aiAllowed: true, routeOK: true, lines: 0, tailRunning: true),
           "PB-377: a call saved while its tail runs owes its notes (a quit during the tail keeps the mark)")
    expect(!NotesOwed.due(saved: true, aiAllowed: false, routeOK: true, lines: 12, tailRunning: false), "PB-377: AI off for the project: no notes, no mark")
    expect(!NotesOwed.due(saved: true, aiAllowed: true, routeOK: false, lines: 12, tailRunning: false), "PB-377: no After the call way: no notes, no mark")
    expect(!NotesOwed.due(saved: true, aiAllowed: true, routeOK: true, lines: 0, tailRunning: false), "PB-377: nothing recorded: no mark")
    expect(!NotesOwed.due(saved: false, aiAllowed: true, routeOK: true, lines: 12, tailRunning: false), "PB-377: no transcript: no mark")

    // a quit at each moment between End call and the notes, then the next start
    let owed = NotesOwed(calls: [call: .init(at: end)])
    func next(_ x: NotesOwed.Facts, _ o: NotesOwed = owed, live: Bool = false, tried: Set<String> = []) -> NotesOwed.Next {
        NotesOwed.next(o, live: live, tried: tried) { _ in x }
    }
    // 1) during the tail: the launch finisher still writes the transcript, so the notes wait for it
    expect(next(.init(exists: true, busy: true)) == .wait, "PB-377: a quit during the tail: the notes wait for the finished transcript")
    // 2) after the tail, before the notes started (the Notion check, the after-call chain)
    expect(next(.init(exists: true)) == .write(call, rewrite: false), "PB-377: a quit before the notes started: the next start writes them")
    // 3) while the notes ran: the child wrote the file after the app was gone, so the mark only goes
    expect(next(.init(exists: true, notesWritten: after)) == .drop(call, .written), "PB-377: notes the child wrote after the quit are not written again")
    // 4) a crash in the notes: no file, tried again
    expect(next(.init(exists: true), NotesOwed(calls: [call: .init(at: end, tries: 1)])) == .write(call, rewrite: false),
           "PB-377: a failed try is tried again at the next start")
    // never during a live call; never twice in one start
    expect(next(.init(exists: true), live: true) == .wait, "PB-377: never during a live call")
    expect(next(.init(exists: true), tried: [call]) == .none, "PB-377: one try per call per start")
    // two starts write the notes once: the first writes, the second finds them and only removes the mark
    expect(next(.init(exists: true)) == .write(call, rewrite: false) && next(.init(exists: true, notesWritten: after)) == .drop(call, .written),
           "PB-377: two starts write the notes once")
    // at most maxTries; then the call page says so (with Make)
    let spent = NotesOwed(calls: [call: .init(at: end, tries: NotesOwed.maxTries)])
    expect(NotesOwed.maxTries == 3 && next(.init(exists: true), spent) == .none, "PB-377: at most 3 tries")
    expect(NotesOwed.failed(spent, file: call, notesWritten: nil) && !NotesOwed.failed(owed, file: call, notesWritten: nil)
           && !NotesOwed.failed(spent, file: call, notesWritten: after), "PB-377: the call page says so only after 3 failed tries and while the notes are missing")
    // the person deleted the call; the project's AI is off now; no way now: the mark goes, nothing is written
    expect(next(.init(exists: false)) == .drop(call, .gone), "PB-377: a deleted call loses its mark")
    expect(next(.init(exists: true, aiAllowed: false)) == .drop(call, .notDue), "PB-377: no notes when the project's AI is off now")
    expect(next(.init(exists: true, routeOK: false)) == .none, "PB-377: no After the call way now: nothing is written and the mark stays")
    expect(next(.init(exists: false, reachable: false)) == .none, "PB-377: a project folder that is not mounted yet keeps the mark")
    // the first run outlived the app: wait while it runs (no try, no second run), then its notes clear the mark
    expect(next(.init(exists: true, busy: true)) == .wait && next(.init(exists: true, notesWritten: after, busy: true)) == .wait
           && next(.init(exists: true, notesWritten: after)) == .drop(call, .written), "PB-377: the mark goes when the surviving run ends with notes")
    // a mark written while a tail ran, and the tail brought no line: dropped at the start, no AI is asked
    expect(next(.init(exists: true, lines: 0)) == .drop(call, .notDue), "PB-377: a call that stayed empty loses its mark, nothing is written")
    expect(next(.init(exists: true, lines: 0), spent) == .drop(call, .notDue), "PB-377: an empty call never says its notes failed")
    expect(next(.init(exists: true, busy: true, lines: 0)) == .wait && next(.init(exists: true, lines: 0), live: true) == .wait,
           "PB-377: a tail or a live call may still bring lines: the empty call waits")
    expect(next(.init(exists: true, lines: 3)) == .write(call, rewrite: false), "PB-377: a tail that brought lines: the notes are written")
    let empty = tmp.appendingPathComponent("empty.app.md").path, spoken = tmp.appendingPathComponent("spoken.app.md").path
    try? Data("# Live transcript: Sync\n- Languages: en\n\n--- call continued 10:05:00 ---\n".utf8).write(to: URL(fileURLWithPath: empty))
    try? Data("# Live transcript: Sync\n\n[10:00:01] Mike (en): hello\n[10:00:04] Emily (en): hi\n".utf8).write(to: URL(fileURLWithPath: spoken))
    expect(NotesOwed.transcriptLines(empty) == 0 && NotesOwed.transcriptLines(spoken) == 2 && NotesOwed.transcriptLines(tmp.path + "/none.md") == nil,
           "PB-377: the lines are counted in the transcript itself; an unreadable one is not an empty one")
    // a notes run that outlived the app holds the call's lock until its process ends; nothing else starts meanwhile
    let named = "/elsewhere/" + ((call as NSString).lastPathComponent as NSString).deletingPathExtension + ".named.md"
    let lockPath = NotesOwed.runLockPath(appRoot: tmp.path, file: call)
    expect(lockPath.hasSuffix("/state/notes-running/" + CallTag.of(call) + ".lock") && NotesOwed.runLockPath(appRoot: tmp.path, file: named) == lockPath,
           "PB-377: one lock per call, the same for its named copy and after a move (\(lockPath))")
    expect(!NotesOwed.writerRunning(appRoot: tmp.path, file: call) && !fm.fileExists(atPath: lockPath), "PB-377: no lock file: no run, and the look makes none")
    try? fm.createDirectory(atPath: (lockPath as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    let fd = open(lockPath, O_CREAT | O_RDWR, 0o644)
    expect(fd >= 0 && !NotesOwed.writerRunning(appRoot: tmp.path, file: call), "PB-377: a lock file nobody holds is no run")
    expect(flock(fd, LOCK_EX | LOCK_NB) == 0 && NotesOwed.writerRunning(appRoot: tmp.path, file: call), "PB-377: a held lock is a live run")
    close(fd)
    expect(!NotesOwed.writerRunning(appRoot: tmp.path, file: call), "PB-377: the lock goes with its holder")
    // calls ended before this change have no mark: nothing is written for them
    expect(NotesOwed.next(NotesOwed(), live: false, tried: []) { _ in .init(exists: true) } == .none,
           "PB-377: a call with no mark (ended before this change) is not touched")
    // one call at a time, the oldest first
    let two = "/tmp/example-work/orbit/live/2026-12-21-review-with-emily/2026-12-21-review-with-emily.app.md"
    let both = NotesOwed(calls: [two: .init(at: end + 86400), call: .init(at: end)])
    expect(NotesOwed.next(both, live: false, tried: []) { _ in .init(exists: true) } == .write(call, rewrite: false)
           && NotesOwed.next(both, live: false, tried: [call]) { _ in .init(exists: true) } == .write(two, rewrite: false),
           "PB-377: one call at a time, the oldest first")

    // a continued call: part 1 notes are on disk and older than the whole call's end, so they are rewritten
    let cont = NotesOwed(calls: [call: .init(at: end, continued: true)])
    expect(!NotesOwed.settled(cont.calls[call]!, notesWritten: before) && NotesOwed.settled(cont.calls[call]!, notesWritten: after),
           "PB-377: a continued call's part 1 notes do not count, notes newer than its end do")
    expect(next(.init(exists: true, notesWritten: before), cont) == .write(call, rewrite: true),
           "PB-377: a continued call's owed notes are a rewrite")
    expect(next(.init(exists: true, notesWritten: before, busy: true), cont) == .wait, "PB-377: a pending continued-call rebuild owns its notes first")
    // the call moved to another project: the mark follows it
    var mv = owed; mv.moved(from: call, to: two)
    expect(mv.calls[two] != nil && mv.calls[call] == nil, "PB-377: the mark follows a moved call")

    // M2 (kept on the server only): the call stays on this Mac while its notes are owed
    let support = tmp.appendingPathComponent("support").path
    let root = WorkspaceService.root(support: support)
    let md = (root as NSString).appendingPathComponent("orbit/live/2026-12-20-sync/sync.app.md")
    let key = WorkspaceService.callKey(transcript: md, root: root) ?? ""
    let held = NotesOwed.heldCalls(NotesOwed(calls: [md: .init(at: end), call: .init(at: end)]), root: root)
    expect(held == [key], "PB-377: only workspace calls are held (\(held))")
    let t0 = end
    let ents: [String: WorkspaceService.Entry] = [
        key: .init(state: "confirmed", call: key, preparedAt: t0, updatedAt: t0),
        "orbit/live/2026-12-20-sync/sync.app.notes-owed": .init(state: "pending", call: key, preparedAt: t0, updatedAt: t0),
    ]
    expect(WorkspaceService.confirmedCalls(ents).isEmpty, "PB-377: a call with its notes hold is not a finished (wipeable) call")
    expect(WorkspaceService.waiting(ents).files == 0 && WorkspaceService.pendingFiles(of: key, ents) == 0,
           "PB-377: the hold entry is never counted as waiting for the server")
    expect(WorkspaceService.appStartNeeded([:], held: [key], now: Date(timeIntervalSince1970: t0)) == [key],
           "PB-377: the app-start wipe keeps a call whose notes are owed")
    expect(NotesOwed.holdPath(transcript: md).hasSuffix("sync.app.notes-owed") && WorkspaceService.isNotesHold("a/b/sync.app.notes-owed"),
           "PB-377: the hold entry sits beside the transcript")
    notesOwedHoldThroughCore()
    notesOwedWiring()
}

/// PB-377, through the real core: a held call survives wipe_call and the app-start wipe with every file confirmed;
/// once released it is wiped as before.
func notesOwedHoldThroughCore() {
    guard let bridge = intcBridge() else { expect(false, "PB-377: no Python imports livetips_m0.sx3.workspace; the core check did not run"); return }
    let fm = FileManager.default
    let support = intcTemp("pb377")
    defer { try? fm.removeItem(at: support) }
    let root = WorkspaceService.root(support: support.path)
    let md = (root as NSString).appendingPathComponent("orbit/live/2026-12-20-sync/sync.app.md")
    try? fm.createDirectory(atPath: (md as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: md, contents: Data("[10:00:01] Mike: hello Emily\n".utf8))
    let key = WorkspaceService.callKey(transcript: md, root: root) ?? ""
    let r = WorkspaceService.afterCall(transcript: md, root: root, bridge: bridge, notesOwed: true)
    expect(r?.registered.error == nil && r?.wipe.error == nil, "PB-377: the after-call register holds the call (\(r?.wipe.error ?? ""))")
    // the worker confirms the transcript (as an upload pass would)
    let url = URL(fileURLWithPath: (root as NSString).appendingPathComponent("manifest.json"))
    guard var doc = (try? JSONSerialization.jsonObject(with: Data(contentsOf: url))) as? [String: Any],
          var ents = doc["entries"] as? [String: Any], var e = ents[key] as? [String: Any] else {
        expect(false, "PB-377: the manifest has the call"); return
    }
    let size = ((try? fm.attributesOfItem(atPath: md))?[.size] as? NSNumber)?.intValue ?? 0
    e["state"] = "confirmed"; e["hmac_plain"] = "h"; e["object_id"] = "o-1"; e["size"] = size; e["mtime_ns"] = NSNull()
    ents[key] = e
    // PB-367: the call's quality file, written and confirmed (a recorded call is wiped only after it)
    let quality = (md as NSString).deletingLastPathComponent + "/.work/sync.app.quality.json"
    try? fm.createDirectory(atPath: (quality as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: quality, contents: Data("{\"local\": {}, \"judge\": {\"state\": \"done\"}}\n".utf8))   // the judge is done
    if let qrel = WorkspaceService.relative(quality, root: root) {
        var q = e
        q["size"] = ((try? fm.attributesOfItem(atPath: quality))?[.size] as? NSNumber)?.intValue ?? 0
        q["object_id"] = "o-2"
        ents[qrel] = q
    }
    doc["entries"] = ents
    try? JSONSerialization.data(withJSONObject: doc).write(to: url)
    let hold = WorkspaceService.relative(NotesOwed.holdPath(transcript: md), root: root) ?? ""
    expect(WorkspaceService.entries(root: root, bridge: bridge).entries[hold]?.state == "pending", "PB-377: the hold entry is pending")
    _ = WorkspaceService.wipeCall(key, root: root, bridge: bridge)
    _ = WorkspaceService.appStart(root: root, bridge: bridge, held: [key])
    expect(fm.fileExists(atPath: md), "PB-377: M2 keeps the call on this Mac while its notes are owed (wipe_call and the app-start wipe)")
    expect(!fm.fileExists(atPath: NotesOwed.holdPath(transcript: md)), "PB-377: the hold writes no file")
    let rel = WorkspaceService.releaseNotesHold(transcript: md, root: root, bridge: bridge)
    expect(rel.error == nil && rel.entries[hold] == nil, "PB-377: the release removes the hold entry (\(rel.error ?? ""))")
    _ = WorkspaceService.wipeCall(key, root: root, bridge: bridge)
    expect(!fm.fileExists(atPath: md), "PB-377: once released the confirmed call is wiped as before")
    // a real file at the hold path is never made a hold
    try? fm.createDirectory(atPath: (md as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: md, contents: Data("x\n".utf8))
    let real = NotesOwed.holdPath(transcript: md)           // in the call's .work folder, which the wipe removed
    try? fm.createDirectory(atPath: (real as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
    fm.createFile(atPath: real, contents: Data("x\n".utf8))
    expect(WorkspaceService.holdForNotes(transcript: md, root: root, bridge: bridge).error == "hold path exists",
           "PB-377: a hold path that is a real file is refused")
}

/// PB-377: the wiring sits where the plan says (the engine is in the app target, read as source).
func notesOwedWiring() {
    let src = intcRepo.appendingPathComponent("app/Sources/LiveTips")
    func read(_ n: String) -> String { (try? String(contentsOf: src.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let eng = read("CallEngine.swift"), owed = read("CallEngineNotesOwed.swift"), page = read("CallPage.swift")
    let ended = eng.range(of: "func pollEnded(").map { String(eng[$0.lowerBound...].prefix(6000)) } ?? ""
    expect((ended.range(of: "self.oweNotes(file: f")?.lowerBound ?? ended.endIndex) < (ended.range(of: "guard let tail else")?.lowerBound ?? ended.startIndex),
           "PB-377: the mark is written at the saved moment, before the tail")
    let notes = eng.range(of: "func writeCallNotes(").map { String(eng[$0.lowerBound...].prefix(4000)) } ?? ""
    expect(notes.contains("if ok { CallEngine.shared.settleOwedNotes(file: file) }"), "PB-377: the mark goes only when the notes file is written")
    expect(eng.contains("self.writeOwedNotesAtLaunch()") && owed.contains("Self.owedLaunch.contains(\"started\")"),
           "PB-377: the launch writer runs once per app run, after the dead call and the left tails")
    expect(eng.contains("notesOwed: owed") && eng.contains("held: NotesOwed.heldCalls(owed, root: root)") && eng.contains("where !held.contains(call)"),
           "PB-377: M2 holds the call in afterCall, the app-start wipe and the upload pass")
    expect(eng.contains("owedNotesMoved(from: old, to: new)") && eng.contains("self.oweNotesOfDeadStatus(dead)"),
           "PB-377: a moved call and a call that lost its recorder keep their mark")
    expect(eng.components(separatedBy: "BackgroundIO.flushSaves()").count >= 3 && owed.contains("BackgroundIO.flushSaves()"),
           "PB-377: the workspace reads the marks after the save queue wrote them, so a call is never wiped in between")
    let menu = read("MenuBar.swift"), stop = eng.range(of: "func stop(quitting:").map { String(eng[$0.lowerBound...].prefix(2600)) } ?? ""
    expect(menu.contains("CallEngine.shared.stop(quitting: true)")
           && (stop.range(of: "if quitting { self.oweNotesAtQuit(")?.lowerBound ?? stop.endIndex) < (stop.range(of: "CallTail.secondStopIgnored")?.lowerBound ?? stop.startIndex),
           "PB-377: a quit during a call leaves the mark before the app ends (no poll sees the recorder save it)")
    // one notes writer per call: the core's lock, the app's own set (Make too), and a busy answer that is no failure
    func body(_ s: String, _ f: String, _ n: Int) -> String { s.range(of: f).map { String(s[$0.lowerBound...].prefix(n)) } ?? "" }
    let core = (try? String(contentsOf: intcRepo.appendingPathComponent("spikes/m0/livetips_m0/callnotes.py"), encoding: .utf8)) ?? ""
    expect(core.contains("BUSY_EXIT = \(NotesOwed.busyExit) ") && core.contains("\"notes-running\""), "PB-377: the core and the app name the same busy exit and lock folder")
    let write = body(eng, "func writeCallNotes(", 5400)
    expect((write.range(of: "NotesOwed.busyExit")?.lowerBound ?? write.endIndex) < (write.range(of: "preflight.notesFailed")?.lowerBound ?? write.startIndex)
           && write.contains("owedAfterOtherRun(file: file)"), "PB-377: a run that found another writer is never shown as failed notes")
    let make = body(eng, "func makeMeetingNotes(", 4200), rewrite = body(eng, "func rewriteCallNotes(", 4800)
    expect(make.contains("guard !Self.notesInWork.contains(notes)") && make.contains("Self.notesInWork.insert(notes)")
           && make.contains("Self.notesInWork.remove(notes)") && make.contains("NotesOwed.busyExit"), "PB-377: Make never runs beside another notes run")
    expect(rewrite.contains("NotesOwed.busyExit"), "PB-377: a rewrite that found another writer is not a failure")
    let pump = body(owed, "func owedPump(", 2600)
    expect((pump.range(of: "NotesOwed.writerRunning(")?.lowerBound ?? pump.endIndex) < (pump.range(of: "notesWritten:")?.lowerBound ?? pump.startIndex)
           && pump.contains("lines: busy ? nil : NotesOwed.transcriptLines(f)"), "PB-377: the launch writer looks for a live run before it looks for its notes")
    expect(owed.components(separatedBy: "self?.owedPutBack(f)").count == 3, "PB-377: a busy answer is not counted as a try")
    expect(body(owed, "func oweNotesAtQuit(", 700).contains("lines: st.lines, tailRunning: true)"),
           "PB-377: a quit before the first line leaves the mark, the recorder's tail may bring lines")
    expect(page.contains("NotesOwed.failed(") && page.contains("page.mn.owedFailed"), "PB-377: the call page says when the tries failed")
    let i18n = intcRepo.appendingPathComponent("app/Resources/i18n")
    for l in ["en", "uk"] {
        let s = (try? String(contentsOf: i18n.appendingPathComponent(l + ".json"), encoding: .utf8)) ?? ""
        expect(s.contains("\"page.mn.owedFailed\""), "PB-377: i18n \(l) has page.mn.owedFailed")
    }
}
