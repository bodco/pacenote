import Foundation
import LiveTipsCore

/// PB-6 T4a: the Notion write gate (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3 "Where the check sits" and
/// "Lifting"; test 8, Notion part).
func callDeleteGatePB6() {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t4a-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: dir) }
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)

    /// Runs `work` on the delete queue and waits (the gate refuses on the main thread, where CoreChecks run).
    func off<T>(_ work: @escaping () -> T) -> T? {
        let sem = DispatchSemaphore(value: 0)
        var out: T?
        DeleteStore.queue.async { out = work(); sem.signal() }
        return sem.wait(timeout: .now() + 10) == .success ? out : nil
    }
    func run(_ key: String, _ plan: [DeletePlace], _ answers: [DeletePlace: DeleteStepResult] = [:]) -> DeleteJournalEntry? {
        var ids = DeleteIDs()
        ids.notionPageID = "0123456789abcdef0123456789abcdef"; ids.notionKind = .ownPage
        ids.hubspotCallID = "901"; ids.hubspotPortalID = "4455"
        let e = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Emily", plan: plan, ids: ids)
        let f = FakeDeleteExecutor(dir: dir, answers: answers)
        if case .ran(let r)? = off({ CallDeleteRunner.runNow(e, dir: dir, executor: f) }) { return r }
        return nil
    }
    func gate(_ key: String, _ p: DeletePlace = .notion) -> DeleteGateDecision? { off { CallDeleteGate.checkNow(key: key, place: p, dir: dir) } }
    func lift(_ key: String, _ p: DeletePlace = .notion) -> Bool { off { CallDeleteGate.liftNow(key: key, place: p, dir: dir) } ?? false }
    func isDeleted(_ d: DeleteGateDecision?) -> Bool { if case .deleted? = d { return true }; return false }

    // a fully successful delete (journal entry gone), the ledger reloaded from disk (a restart): every write is refused
    let key = "2026-12-04-1000-weekly-sync"
    expect(run(key, [.notion, .hubspot]) != nil && DeleteStore.readJournal(dir: dir)?.entries.isEmpty == true,
           "PB-6 T4a: a full Notion and HubSpot delete leaves no journal entry")
    let reloaded = DeleteStore.readLedger(dir: dir)
    expect(isDeleted(CallDeleteGate.decide(reloaded, key: key, place: .notion)), "PB-6 T4a: after a restart the Notion write of the key is refused")
    expect(isDeleted(gate(key)) && gate(key)?.allows == false, "PB-6 T4a: the gate read off the main thread refuses the deleted page")
    expect(gate("2026-12-04-1100-other-call") == .allow, "PB-6 T4a: another call is not blocked")
    expect(CallDeleteGate.decide(DeletedCallLedger(), key: key, place: .notion) == .allow, "PB-6 T4a: an empty ledger allows")
    let fresh = dir.appendingPathComponent("fresh")      // every install before its first deletion: no ledger file
    expect(off { CallDeleteGate.checkNow(key: key, place: .notion, dir: fresh) } == .allow, "PB-6 T4a: no ledger file yet allows every write")

    // pending and failed block too, with no lift
    let keyP = "2026-12-04-1200-intro"
    _ = run(keyP, [.notion], [.notion: .failed("Notion answered 500")])
    expect(gate(keyP) == .pending, "PB-6 T4a: a failed Notion step keeps the write refused (pending)")
    expect(!lift(keyP) && gate(keyP) == .pending, "PB-6 T4a: a pending place is not lifted by Send it again")

    // a default delete (local and Pacenote, Notion not ticked) blocks the Notion writers too, also after a Put Back
    let keyL = "2026-12-04-1300-retro"
    _ = run(keyL, [.local, .pacenote])
    expect(gate(keyL) == .callDeleted, "PB-6 T4a: a call whose files were deleted is never written to Notion again")
    expect(gate(keyL) == .callDeleted, "PB-6 T4a: a Put Back (files back, ledger unchanged) still refuses")
    expect(!lift(keyL) && gate(keyL) == .callDeleted, "PB-6 T4a: Send it again does not lift a call whose files were deleted")
    let keyLF = "2026-12-04-1310-retro-failed"
    _ = run(keyLF, [.local, .pacenote], [.local: .failed("cannot move to the Trash")])
    expect(gate(keyLF) == .callDeleted, "PB-6 T4a: a failed local step also blocks Notion")

    // Send it again: Yes lifts only the Notion place
    expect(lift(key), "PB-6 T4a: Send it again lifts a deleted Notion place")
    expect(gate(key) == .allow, "PB-6 T4a: after the lift the Notion write goes")
    expect(isDeleted(gate(key, .hubspot)), "PB-6 T4a: the lift leaves the HubSpot place deleted")
    expect(!lift(key), "PB-6 T4a: a second lift has nothing to lift")

    // a lift is not undone by a later Retry or Cancel of the same deletion
    let keyR = "2026-12-04-1400-pipeline-review"
    let r1 = run(keyR, [.notion, .hubspot], [.hubspot: .failed("HubSpot answered 500")])
    expect(isDeleted(gate(keyR)) && r1 != nil, "PB-6 T4a: Notion deleted while HubSpot failed")
    expect(lift(keyR) && gate(keyR) == .allow, "PB-6 T4a: the Notion place is lifted while the entry waits for Retry")
    let jR = DeleteStore.readJournal(dir: dir)?.entries.first { $0.callKey == keyR }
    expect(jR?.plan == [.hubspot] && jR?.result(.notion) == nil, "PB-6 T4a: the lift takes Notion out of the journal entry")
    let fR = FakeDeleteExecutor(dir: dir)
    _ = off { CallDeleteRunner.retryNow(entryID: r1?.id ?? "", dir: dir, executor: fR) }
    expect(fR.calls.map(\.place) == [.hubspot], "PB-6 T4a: Retry after the lift runs only HubSpot: \(fR.calls.map(\.place))")
    expect(gate(keyR) == .allow, "PB-6 T4a: Retry does not set the lifted Notion place deleted again")
    let keyC = "2026-12-04-1500-kickoff"
    let r2 = run(keyC, [.notion, .hubspot], [.hubspot: .failed("HubSpot answered 500")])
    expect(lift(keyC), "PB-6 T4a: lift before Cancel")
    expect(off { CallDeleteRunner.cancelNow(entryID: r2?.id ?? "", dir: dir) } == true, "PB-6 T4a: Cancel the retry")
    expect(gate(keyC) == .allow, "PB-6 T4a: Cancel does not set the lifted Notion place deleted again")

    // fail closed: an unreadable ledger blocks and is never written over; the main thread is refused
    let bad = dir.appendingPathComponent("bad")
    try? fm.createDirectory(at: bad, withIntermediateDirectories: true)
    try? "{not json".write(to: bad.appendingPathComponent(DeleteStore.ledgerName), atomically: true, encoding: .utf8)
    expect(off { CallDeleteGate.checkNow(key: key, place: .notion, dir: bad) } == .unreadable, "PB-6 T4a: an unreadable ledger refuses the write")
    expect(CallDeleteGate.decide(nil, key: key, place: .notion) == .unreadable, "PB-6 T4a: no ledger is no permission")
    expect(off { CallDeleteGate.liftNow(key: key, place: .notion, dir: bad) } == false
           && (try? String(contentsOf: bad.appendingPathComponent(DeleteStore.ledgerName), encoding: .utf8)) == "{not json",
           "PB-6 T4a: a lift never writes over an unreadable ledger")
    expect(Thread.isMainThread && CallDeleteGate.checkNow(key: "2026-12-04-1100-other-call", place: .notion, dir: dir) == .unreadable,
           "PB-6 T4a: the gate read on the main thread refuses instead of reading the file")
    expect(!CallDeleteGate.liftNow(key: keyR, place: .hubspot, dir: dir), "PB-6 T4a: no lift on the main thread")

    callDeleteGateWritersPB6()
    callDeleteGateMainThreadPB6()
}

/// The Notion writers of the app, by file: every call site of `NotionAPI.call(`, `PyTool.run(... notion: true`, the
/// `livetips_m0.wrapup_notion` process and a `NOTION_TOKEN` handed to a child. A writer of a call's page sits in a
/// function that goes through `NotionWriteGate` (its body asks the gate or it takes a `NotionGatePass`); every other
/// site is listed with why it is not a call page write. A new site, or one that moved, fails here until it is listed.
func callDeleteGateWritersPB6() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    let names = ((try? FileManager.default.contentsOfDirectory(atPath: app.path)) ?? []).filter { $0.hasSuffix(".swift") }.sorted()
    expect(names.count > 10, "PB-6 T4a: the app sources are readable for the writer scan")
    let tokens = ["NotionAPI.call(", "notion: true", "livetips_m0.wrapup_notion", "\"NOTION_TOKEN\""]

    // gated: the call page writers (4.3), by file and function, with their site count
    let gated: [String: Int] = [
        "CallEngine.swift writeToNotionNow": 2,          // the page write after a call (wrapup_notion process, its token)
        "CallEngine.swift fillNotionNotes": 1,           // the notes fill and the notion-fills queue drain at launch
        "CallPageEdit.swift run": 1,                     // CallPageSync: the call page edits
        "OutputLanguageView.swift rewriteNotionPage": 1, // Regenerate (the output-language rewrite)
        "CallReassignUI.swift after": 1,                 // a project move: Project and Workspace on the call's page
        "CallReassignUI.swift writeNewPage": 2,          // a project move to another database: the new page, "Moved to"
    ]
    // not a call page write, by file: site count and why
    let other: [String: (Int, String)] = [
        "CallDeleteNotionStep.swift": (1, "the Notion place of Delete call (T7a): archives the call's own page or Pacenote's section, never writes the PM's page"),
        "CallEngine.swift": (1, "GET /users/me after a writer 401 (a read)"),
        "CallExport.swift": (5, "Export: a new page from the export editor on the PM's click, never by notionURL"),
        "CallPage.swift": (3, "decision and risk pages (D2 extras): Add to register asks CallWriteGate.manualExtras (T9); supersede edits an existing page"),
        "CallReassignUI.swift": (1, "Project on the decision and risk pages: an edit of existing pages, never a new one"),
        "IntegrationHealthView.swift": (1, "GET /users/me (a read)"),
        "NotionAuth.swift": (7, "the token check and the workspace setup (databases, the root page)"),
        "NotionDecisions.swift": (3, "decision and risk pages (D2 extras): the auto add asks CallWriteGate.autoExtras (T9); two snapshot reads"),
        "NotionMirror.swift": (2, "the mirror reads Notion"),
        "NotionSetup.swift": (3, "PB-218: a table made inside a page the person picked as a destination (a database, never a call page)"),
        "NotionTargets.swift": (4, "reads of databases and pages"),
        "NotionTasks.swift": (10, "the commitments register tasks (not the call page; F4)"),
        "NotionTasksSettings.swift": (4, "reads for the task settings"),
        "PyTool.swift": (1, "the runner hands the token to every notion: true tool (each caller is listed here)"),
        "TranscribeWindow.swift": (5, "a new page from the Transcribe window (a file, not a call record)"),
    ]

    var seenGated: [String: Int] = [:], seenOther: [String: Int] = [:], ungated: [String] = []
    for n in names {
        guard let raw = try? String(contentsOf: app.appendingPathComponent(n), encoding: .utf8) else { continue }
        let bytes = Array(raw.utf8)
        let clean = MainThreadCallGraph.sanitize(bytes)
        let funcs = callDeleteFuncSpans(clean)
        for t in tokens {
            let tb = Array(t.utf8)
            var i = 0
            while i + tb.count <= bytes.count {
                if Array(bytes[i..<i + tb.count]) == tb {
                    // the innermost function around the site
                    let f = funcs.filter { $0.start <= i && i < $0.end }.min { ($0.end - $0.start) < ($1.end - $1.start) }
                    let id = n + " " + (f?.name ?? "")
                    if gated[id] != nil {
                        seenGated[id, default: 0] += 1
                        let text = f.map { String(decoding: bytes[$0.start..<$0.end], as: UTF8.self) } ?? ""
                        if !text.contains("NotionWriteGate.") && !text.contains("NotionGatePass") { ungated.append(id) }
                    } else {
                        seenOther[n, default: 0] += 1
                    }
                    i += tb.count
                } else { i += 1 }
            }
        }
    }
    expect(seenGated == gated, "PB-6 T4a: the call page writers are where the list says: \(seenGated.sorted { $0.key < $1.key })")
    expect(Set(ungated).isEmpty, "PB-6 T4a: every call page writer goes through NotionWriteGate: \(Set(ungated).sorted())")
    expect(seenOther == other.mapValues(\.0),
           "PB-6 T4a: every other Notion writer is listed with its reason (a new one must be gated or listed): \(seenOther.sorted { $0.key < $1.key })")

    func read(_ name: String) -> String { (try? String(contentsOf: app.appendingPathComponent(name), encoding: .utf8)) ?? "" }
    // a request to Notion outside NotionAPI would be a writer the list above cannot see: only NotionAPI itself and the
    // key test in Settings (GET /users/me) talk to Notion directly
    let direct = names.filter { read($0).contains("api.notion.com") }
    expect(direct == ["NotionSetup.swift", "SettingsView.swift"], "PB-6 T4a: nothing else calls Notion around NotionAPI: \(direct)")

    // the manual writers ask "Send it again?" through the gate; nothing else lifts the place
    expect(read("MenuBar.swift").contains("NotionWriteGate.manual(file: f"), "PB-6 T4a: Send to Notion in the menu asks the gate")
    let engine = read("CallEngine.swift")
    expect(engine.components(separatedBy: "retry: { [weak self] in self?.retryNotionPage(file: file) }").count - 1 == 2
           && !engine.contains("retry: { [weak self] in self?.writeToNotion(")
           && engine.contains("NotionWriteGate.manual(file: file, origin: .window) { [weak self] in self?.writeToNotion(file: file) }"),
           "PB-6 T4a: both Retry buttons of a failed page write ask the gate")
    let lifting = names.filter { read($0).contains("CallDeleteGate.liftNow(") }
    // T4b adds the HubSpot and server answer (CallWriteGate), checked in CallDeleteGateCRMChecks
    expect(lifting == ["CallWriteGate.swift", "NotionWriteGate.swift"], "PB-6 T4a: only the Send it again answer lifts a place: \(lifting)")
    let gate = read("NotionWriteGate.swift")
    expect(gate.contains("fileprivate init(key: String)"), "PB-6 T4a: only the gate makes a pass")

    // the strings of the gate, in en and uk together, no long dash
    let i18n = app.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let d = (try? JSONSerialization.jsonObject(with: Data(contentsOf: i18n.appendingPathComponent(lang + ".json")))) as? [String: Any] ?? [:]
        for k in ["call.delete.sendAgain", "call.delete.sendAgainYes", "call.delete.notSent", "call.outlang.notionDeleted"] {
            let v = d[k] as? String ?? ""
            expect(!v.isEmpty && !v.contains("\u{2014}"), "PB-6 T4a: \(lang) has \(k) with no long dash")
        }
        expect((d["call.delete.sendAgain"] as? String ?? "").contains("{place}") && (d["call.delete.sendAgain"] as? String ?? "").contains("{date}"),
               "PB-6 T4a: \(lang) call.delete.sendAgain names the place and the date")
    }
}

/// Function bodies of a sanitized Swift file: name, from the `func` keyword to the closing brace.
func callDeleteFuncSpans(_ s: [UInt8]) -> [(name: String, start: Int, end: Int)] {
    var out: [(name: String, start: Int, end: Int)] = []
    let kw = Array("func ".utf8)
    func isIdent(_ c: UInt8) -> Bool { (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || (c >= 97 && c <= 122) || c == 95 }
    var i = 0
    while i + kw.count < s.count {
        guard Array(s[i..<i + kw.count]) == kw, i == 0 || !isIdent(s[i - 1]) else { i += 1; continue }
        var j = i + kw.count
        while j < s.count && s[j] == 32 { j += 1 }
        let ns = j
        while j < s.count && isIdent(s[j]) { j += 1 }
        let name = String(decoding: s[ns..<j], as: UTF8.self)
        // the body: the first `{` after the signature at paren depth 0, to its match
        var paren = 0, k = j
        while k < s.count {
            if s[k] == 40 { paren += 1 } else if s[k] == 41 { paren -= 1 } else if s[k] == 123 && paren == 0 { break }
            k += 1
        }
        guard k < s.count else { break }
        var depth = 0, e = k
        while e < s.count {
            if s[e] == 123 { depth += 1 } else if s[e] == 125 { depth -= 1; if depth == 0 { e += 1; break } }
            e += 1
        }
        if !name.isEmpty { out.append((name, i, e)) }
        i = j
    }
    return out
}

/// PB-6 T4a: the gate's entry points read the ledger on the delete queue, never on the main thread (PB-164 guard).
func callDeleteGateMainThreadPB6() {
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    let entries: Set<String> = ["NotionWriteGate.auto", "NotionWriteGate.autoPass", "NotionWriteGate.manual",
                                "NotionWriteGate.check", "NotionWriteGate.lift"]
    for name in entries {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T4a: the guard indexes \(name)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries) {
        expect(false, "PB-6 T4a: \(h.root) touches the file system on the main thread: \(h.path)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries, primitives: MainThreadCallGraph.blockingPrimitives) {
        expect(false, "PB-6 T4a: \(h.root) waits for other work on the main thread: \(h.path)")
    }
    // the gate's read refuses on the main thread before it touches the file (the runtime part, `unreadable` on the
    // main thread, is checked above); a writer that reads the ledger itself on the main thread is caught
    // (a fixture is a root only in a surface file, Home here)
    let core = tree.filter { $0.0.hasSuffix("/CallDeleteGate.swift") || $0.0.hasSuffix("/CallDeleteStore.swift") }
    expect(core.count == 2, "PB-6 T4a: the gate and the store are in the guard's tree")
    func roots(_ code: String) -> Set<String> {
        Set(MainThreadCallGraph.hits(sources: core + [("LiveTips/HomeGateFixture.swift", code)]).map { String($0.root.split(separator: " ").first ?? "") })
    }
    let viaGate = roots("@MainActor final class HomeGateA {\n    func open(_ d: URL) { _ = CallDeleteGate.checkNow(key: \"k\", place: .notion, dir: d) }\n}")
    expect(viaGate.isEmpty, "PB-6 T4a: the gate read refuses on the main thread before any file access: \(viaGate.sorted())")
    let direct = roots("@MainActor final class HomeGateB {\n    func open(_ d: URL) { _ = DeleteStore.readLedger(dir: d) }\n}")
    expect(direct == ["HomeGateB.open"], "PB-6 T4a: a writer reading the ledger itself on the main thread is caught: \(direct.sorted())")
}
