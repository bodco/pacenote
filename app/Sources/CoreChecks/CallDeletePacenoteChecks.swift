import Foundation
import LiveTipsCore

/// PB-6 T6: the record step of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Pacenote): the
/// list project memory forgets, the evidence command that carries it, the register cleanup, and the step on the
/// main-thread guard. The purge itself is pytest 14 (spikes/m0/tests/test_evidence_forget_pb6.py).
func callDeletePacenotePB6() {
    let fm = FileManager.default
    let now = Date(timeIntervalSince1970: 1_796_000_000)

    // the forget list: only calls whose files are deleted (local deleted), never a pending or hide-only row
    func mark(_ s: DeleteLedgerMark.State, full: Bool = false) -> DeleteLedgerMark { DeleteLedgerMark(state: s, at: now, full: full) }
    var l = DeletedCallLedger()
    l.rows = [
        DeletedCallRow(key: "2026-12-01-1000-weekly", places: ["local": mark(.deleted), "pacenote": mark(.pending)]),
        DeletedCallRow(key: "2026-12-02-1000-review", places: ["local": mark(.pending), "pacenote": mark(.pending)]),
        DeletedCallRow(key: "2026-12-03-1000-hide-only", places: ["pacenote": mark(.deleted)]),     // "Pacenote" alone: a hide
        DeletedCallRow(key: "2026-12-04-1000-notion-only", places: ["notion": mark(.deleted)]),
        DeletedCallRow(key: "2026-11-30-1000-intro", places: ["local": mark(.deleted), "pacenote": mark(.deleted, full: true)]),
    ]
    expect(l.forgottenKeys == ["2026-11-30-1000-intro", "2026-12-01-1000-weekly"],
           "PB-6 T6: the forget list is the calls with local deleted, sorted, never a pending local or a hide (\(l.forgottenKeys))")
    // the record step after local: full delete, wait for a failed local (Retry runs it again), or a plain hide
    expect(l.recordStep("2026-12-01-1000-weekly") == .full, "PB-6 T6: files deleted: the full record step")
    expect(l.recordStep("2026-12-02-1000-review") == .waitForLocal, "PB-6 T6: local failed: the record step waits (a failed row)")
    expect(l.recordStep("2026-12-03-1000-hide-only") == .hide && l.recordStep("2026-12-09-1000-unknown") == .hide,
           "PB-6 T6: no local chosen: today's hide")
    // the runner with that rule: local fails, the record step fails too and Retry runs both; after local succeeds the
    // record step is full and the ledger marks it full
    let rdir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t6-run-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: rdir) }
    try? fm.createDirectory(at: rdir, withIntermediateDirectories: true)
    final class RecordExec: DeleteStepExecutor {
        let dir: URL; var localOK = false; var steps: [DeletedCallLedger.RecordStep] = []
        init(dir: URL) { self.dir = dir }
        func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
            if place == .local { return localOK ? .deleted : .failed("cannot move to the Trash") }
            guard let s = DeleteStore.readLedger(dir: dir)?.recordStep(callKey) else { return .failed("ledger") }
            steps.append(s)
            return s == .waitForLocal ? .failed("files") : .deleted
        }
    }
    let ex = RecordExec(dir: rdir)
    let entry = DeleteJournalEntry(callKey: "2026-12-06-1000-weekly", project: "acme", title: "Weekly", plan: [.local, .pacenote], ids: DeleteIDs())
    var ran: DeleteJournalEntry?
    let sem = DispatchSemaphore(value: 0)
    CallDeleteRunner.start(entry, dir: rdir, executor: ex) { if case let .ran(e) = $0 { ran = e }; sem.signal() }
    sem.wait()
    expect(ex.steps == [.waitForLocal] && ran?.toRun == [.local, .pacenote], "PB-6 T6: a failed local leaves the record step to Retry")
    ex.localOK = true
    CallDeleteRunner.retry(entryID: entry.id, dir: rdir, executor: ex) { if case let .ran(e) = $0 { ran = e }; sem.signal() }
    sem.wait()
    let led = DeleteStore.readLedger(dir: rdir)
    expect(ex.steps == [.waitForLocal, .full] && ran?.toRun == [] && led?.row(entry.callKey)?.mark(.pacenote)?.full == true
           && led?.forgottenKeys == [entry.callKey], "PB-6 T6: Retry deletes the files, then the full record step")

    // the command: the full list as one JSON array, a request id (re-sent until applied), and the vacuum after it
    let t = EvidenceCommand.Target(uid: "u-1", root: "/tmp/acme", slug: "acme", config: "/tmp/config.json")
    let a = EvidenceCommand.forget(t, calls: l.forgottenKeys, requestID: "r-1") ?? []
    expect(Array(a.prefix(3)) == ["-m", "livetips_m0.evidence", "forget"], "PB-6 T6: evidence forget")
    if let i = a.firstIndex(of: "--calls"), i + 1 < a.count {
        expect(a[i + 1] == "[\"2026-11-30-1000-intro\",\"2026-12-01-1000-weekly\"]", "PB-6 T6: --calls is one JSON array (\(a[i + 1]))")
    } else {
        expect(false, "PB-6 T6: forget carries --calls")
    }
    expect(a.suffix(2) == ["--request-id", "r-1"] && a.contains("u-1"), "PB-6 T6: forget has the project uid and a request id")
    expect(!EvidenceRequests.isExclude(.init(id: "r-1", args: a, sentAt: now)), "PB-6 T6: a forget is re-sent as is, not replaced like exclude")
    expect(EvidenceCommand.forget(t, calls: [], requestID: "r-2") == nil, "PB-6 T6: nothing to forget sends nothing")
    expect(Array(EvidenceCommand.vacuum(t).prefix(3)) == ["-m", "livetips_m0.evidence", "vacuum"], "PB-6 T6: the vacuum after it")

    // fix round 2: the forget goes again from the ledger to a store that does not list every forgotten call (memory
    // was off at the delete, a quit before it ran, no history row); a store listing them all gets nothing
    let keys = l.forgottenKeys
    expect(EvidenceLists.forgetMissing(ledger: keys, status: [:]) == keys,
           "PB-6 T6: no store (or an older engine) lists none: the full forget goes")
    expect(EvidenceLists.forgetMissing(ledger: keys, status: ["forgotten_calls": ["2026-11-30-1000-intro"]]) == ["2026-12-01-1000-weekly"],
           "PB-6 T6: a call deleted while memory was off is missing from the store")
    expect(EvidenceLists.forgetMissing(ledger: keys, status: ["forgotten_calls": keys + ["2026-10-01-1000-older"]]).isEmpty,
           "PB-6 T6: a store that lists every ledger key gets no forget")
    var reqs = EvidenceRequests()
    reqs.add(.init(id: "r-old", args: a, sentAt: now))
    reqs.add(.init(id: "x-1", args: EvidenceCommand.exclude(t, hidden: [], revoked: nil, requestID: "x-1") ?? [], sentAt: now))
    reqs.dropForgets()
    expect(reqs.pending.map(\.id) == ["x-1"], "PB-6 T6: a fresh forget with the full list replaces an unapplied older one only")
    // the path: every worker start (launch, the flag turned on, also with the timer already running) resends from the
    // ledger, and a full record step with no history row does too
    let appDir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    let svc = (try? String(contentsOf: appDir.appendingPathComponent("EvidenceService.swift"), encoding: .utf8)) ?? ""
    let rec = (try? String(contentsOf: appDir.appendingPathComponent("CallDeletePacenote.swift"), encoding: .utf8)) ?? ""
    if let s = svc.range(of: "func startWorker() {"), let r = svc.range(of: "Self.resendForgotten()", range: s.upperBound..<svc.endIndex),
       let g = svc.range(of: "guard timer == nil", range: s.upperBound..<svc.endIndex) {
        expect(r.lowerBound < g.lowerBound, "PB-6 T6: startWorker resends the forget before the timer guard")
    } else {
        expect(false, "PB-6 T6: startWorker resends the forgotten calls")
    }
    if let s = svc.range(of: "static func resendForgotten()"), let q = svc.range(of: "DeleteStore.queue.async", range: s.upperBound..<svc.endIndex),
       let r = svc.range(of: "DeleteStore.readLedger(dir: AppPaths.support)?.forgottenKeys", range: s.upperBound..<svc.endIndex) {
        expect(q.lowerBound < r.lowerBound, "PB-6 T6: the resend reads the ledger on DeleteStore.queue")
    } else {
        expect(false, "PB-6 T6: resendForgotten reads the ledger's forgotten calls")
    }
    expect(rec.contains("if step == .full { EvidenceService.resendForgotten() }"),
           "PB-6 T6: a full record step with no history row still sends the forget")

    // the register: the deleted call's items leave it (op move, empty to, reason deleted), others stay, append-only
    let root = NSTemporaryDirectory() + "pb6-t6-\(UUID().uuidString)"
    defer { try? fm.removeItem(atPath: root) }
    let live = root + "/acme/live"
    let key = "2026-12-01-1000-weekly"
    let file = live + "/2026-12-01-weekly/" + key + ".app.md"
    let c1 = CommitmentRegister.makeID(call: file, owner: "me", text: "Send the deck to Mike")
    let c2 = CommitmentRegister.makeID(call: file, owner: "Emily", text: "Check the budget")
    let c3 = CommitmentRegister.makeID(call: live + "/2026-11-30-1000-intro.app.md", owner: "me", text: "Other call item")
    CommitmentRegister.append(folder: live, [
        ["op": "add", "id": c1, "text": "Send the deck to Mike", "owner": "me", "project": "acme", "call": file, "created": "2026-12-01T10:05:00+02:00"],
        ["op": "add", "id": c2, "text": "Check the budget", "owner": "Emily", "project": "acme", "call": key + ".md", "created": "2026-12-01T10:06:00+02:00"],
        ["op": "add", "id": c3, "text": "Other call item", "owner": "me", "project": "acme", "call": "2026-11-30-1000-intro.app.md", "created": "2026-11-30T10:05:00+02:00"],
        ["op": "done", "id": c1, "at": "2026-12-01T11:00:00+02:00", "source": "manual"]])
    let before = (try? String(contentsOfFile: live + "/commitments.jsonl", encoding: .utf8)) ?? ""
    let n = CommitmentRegister.removeCall(file, folder: live)
    expect(n == 2, "PB-6 T6: both items of the call (the app's and the skill's transcript name) leave the register (\(n))")
    let after = (try? String(contentsOfFile: live + "/commitments.jsonl", encoding: .utf8)) ?? ""
    expect(after.hasPrefix(before), "PB-6 T6: the register only grew")
    expect(CommitmentRegister.load(folder: live).map(\.id) == [c3], "PB-6 T6: only the other call's item stays")
    let moves = CommitmentRegister.readEvents(folder: live).filter { ($0["op"] as? String) == "move" }
    expect(moves.count == 2 && moves.allSatisfy { ($0["to"] as? String) == "" && ($0["reason"] as? String) == "deleted" },
           "PB-6 T6: an op move with an empty to and reason deleted per item")
    expect(CommitmentRegister.removeCall(file, folder: live) == 0, "PB-6 T6: removing again writes nothing")
    expect(CommitmentRegister.removeCall(live + "/2026-12-05-1000-none.app.md", folder: root + "/missing/live") == 0
           && !fm.fileExists(atPath: root + "/missing/live/commitments.jsonl"), "PB-6 T6: a call with no register writes none")

    // the step on the PB-164 guard: it refuses on the main thread before any file access, and the guard indexes it
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    let entries: Set<String> = ["CallDeletePacenote.run", "CommitmentRegister.removeCall"]
    for name in entries { expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T6: the guard indexes \(name)") }
    for h in MainThreadCallGraph.hits(sources: tree, roots: ["CallDeletePacenote.run"]) {
        expect(false, "PB-6 T6: \(h.root) touches the file system on the main thread: \(h.path)")
    }
}
