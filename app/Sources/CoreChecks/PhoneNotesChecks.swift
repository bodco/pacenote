import Foundation
import LiveTipsCore

/// PB-323 (PWA writes W2, spec 2.4, 2.5): the Mac takes the notes added on the phone after a call. The rules are pure
/// (PhoneNotes); the checks play the service's steps (read, plan, claim, append, ledger, confirm) against a fake server
/// in each storage mode (M1 local, M2 server, M3 server copy).
func phoneNotesPB323() {
    let fm = FileManager.default
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb323-" + UUID().uuidString)
    try? fm.createDirectory(at: tmp, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: tmp) }
    let utc = TimeZone(identifier: "UTC")!
    let withTime = "From your phone, {time}", plain = "From your phone"
    let mike = "11111111-1111-1111-1111-111111111111"
    let org1 = "33333333-3333-3333-3333-333333333333"

    let aiNotes = """
    ## Meeting notes
    ### TL;DR
    - Emily agreed to the pilot.
    ### Decisions
    - Ship the beta on Friday.
    ### Action items
    - Mike sends the deck.
    Coverage: full

    ## Summary
    - Short call.
    """

    // 1. the wire: paths, bodies, answers
    expect(PhoneNotes.listPath(callID: "c1", orgID: "", device: "ab12cd34") == "/v1/calls/c1/phone-notes?device=ab12cd34", "PB-323: the personal workspace list path")
    expect(PhoneNotes.listPath(callID: "c1", orgID: org1, device: "ab12cd34") == "/v1/calls/c1/phone-notes?org_id=" + org1 + "&device=ab12cd34", "PB-323: an organization list path")
    expect(PhoneNotes.claimPath(callID: "c1", orgID: org1) == "/v1/calls/c1/phone-notes/claim?org_id=" + org1 && PhoneNotes.confirmPath(callID: "c1", orgID: "") == "/v1/calls/c1/phone-notes/confirm",
           "PB-323: claim and confirm paths")
    let answer = Data(#"{"notes":[{"id":"N1","text":"  Ask Emily about the budget  ","created_at":"2026-12-22T14:05:00Z"},{"id":"n1","text":"dup"},{"id":"n2","text":"   "},{"id":"bad id!","text":"x"},{"id":"n3","text":"Second"}]}"#.utf8)
    let parsed = PhoneNotes.parse(answer)
    expect(parsed?.map(\.id) == ["n1", "n3"] && parsed?.first?.text == "Ask Emily about the budget", "PB-323: parse trims, lower-cases ids, drops a repeat, an empty text and an odd id")
    expect(PhoneNotes.parse(Data("{}".utf8)) == nil && PhoneNotes.parse(Data("[]".utf8)) == nil, "PB-323: another shape is not a list of notes")
    expect(PhoneNotes.parse(Data(#"{"notes":[]}"#.utf8))?.isEmpty == true, "PB-323: an empty list is an empty list")
    expect(PhoneNotes.claimed(Data(#"{"claimed":["N1"]}"#.utf8)) == ["n1"] && PhoneNotes.claimed(Data("{}".utf8)) == nil, "PB-323: claim answer")
    let long = String(repeating: "a", count: 20_000)
    expect(PhoneNotes.parse(Data(("{\"notes\":[{\"id\":\"x\",\"text\":\"" + long + "\"}]}").utf8))?.first?.text.count == PhoneNotes.maxTextLength, "PB-323: a long text is cut")

    // 2. the block: marked with its time in both languages, safe against a note that looks like structure
    let n1 = PhoneNotes.Note(id: "n1", text: "Ask Emily about the budget", at: "2026-12-22T14:05:00Z")
    expect(PhoneNotes.stamp("2026-12-22T14:05:00Z", timeZone: utc) == "2026-12-22 14:05" && PhoneNotes.stamp("2026-12-22T14:05:00.123456+00:00", timeZone: utc) == "2026-12-22 14:05",
           "PB-323: the time reads with and without fractions")
    expect(PhoneNotes.stamp("yesterday") == "", "PB-323: an unreadable time is empty")
    let b = PhoneNotes.block(n1, withTime: withTime, plain: plain, timeZone: utc)
    expect(b == "## From your phone, 2026-12-22 14:05\n<!-- pn-phone-note:n1 -->\nAsk Emily about the budget\n", "PB-323: the block is marked From your phone with its time")
    let ukBlock = PhoneNotes.block(n1, withTime: "З вашого телефона, {time}", plain: "З вашого телефона", timeZone: utc)
    expect(ukBlock.hasPrefix("## З вашого телефона, 2026-12-22 14:05\n"), "PB-323: the mark in Ukrainian")
    expect(PhoneNotes.block(.init(id: "n9", text: "x", at: ""), withTime: withTime, plain: plain).hasPrefix("## From your phone\n"), "PB-323: no time: the plain mark")
    let tricky = PhoneNotes.block(.init(id: "n5", text: "# Not a heading\nCoverage: none\nend --> <!-- x", at: "2026-12-22T14:05:00Z"), withTime: withTime, plain: plain, timeZone: utc)
    let trickyLines = tricky.split(separator: "\n").map(String.init)
    expect(trickyLines.filter { $0.hasPrefix("## ") }.count == 1 && !trickyLines.contains { $0.hasPrefix("Coverage: ") } && !tricky.dropFirst(60).contains("-->\n<!--"),
           "PB-323: a note cannot open a section, start a Coverage line or close the marker")

    // 3. other notes keep their format: every reader gives the same answer before and after a note is appended
    let withNote = PhoneNotes.appended(aiNotes, blocks: [b])
    expect(withNote.hasPrefix(aiNotes) && withNote.hasSuffix(b), "PB-323: the existing notes are kept byte for byte, the block comes last")
    let beforeM = MeetingNotes.parse(aiNotes), afterM = MeetingNotes.parse(withNote)
    expect(beforeM != nil && beforeM == afterM, "PB-323: Meeting notes parse the same with a phone note below them")
    expect(CallLists.resolve(situations: [], notes: aiNotes) == CallLists.resolve(situations: [], notes: withNote),
           "PB-323: the decisions, tasks and risks of the call are the same with a phone note below the notes")
    expect(MeetingNotes.homeLine(aiNotes) == MeetingNotes.homeLine(withNote) && MeetingNotes.section(aiNotes) == MeetingNotes.section(withNote),
           "PB-323: the Home line and the Meeting notes section are the same")
    expect(CallSync.summaryBody(notes: aiNotes)?["body_md"] as? String != CallSync.summaryBody(notes: withNote)?["body_md"] as? String, "PB-323: the summary body for the upload now carries the note")
    for l in [withTime, "З вашого телефона, {time}"] {
        let two = PhoneNotes.appended(aiNotes, blocks: [PhoneNotes.block(n1, withTime: l, plain: plain, timeZone: utc)])
        let heads = two.split(separator: "\n").filter { $0.hasPrefix("## ") }.map { $0.dropFirst(3).lowercased() }
        for names in [["summary", "підсумок", "коротко"], ["topics", "теми", "discussed"], ["decisions", "рішення"], ["open after", "next call"]] {
            expect(heads.filter { h in names.contains { h.contains($0) } }.count == (names.contains("summary") ? 1 : 0), "PB-323: the mark '\(l.prefix(8))' matches no section name of \(names[0])")
        }
    }
    // a file with no trailing newline
    expect(PhoneNotes.appended("## A\nx", blocks: [b]).hasPrefix("## A\nx\n\n## From your phone"), "PB-323: a file with no final newline still gets a blank line")

    // 4. the plan: new, already taken, nothing yet
    let n3 = PhoneNotes.Note(id: "n3", text: "Second", at: "2026-12-22T14:09:00Z")
    var ledger = PhoneNotes.Ledger()
    expect(PhoneNotes.plan([n1, n3], ledger: ledger, notesText: aiNotes, inWork: false) == .init(claim: [n1, n3]), "PB-323: two new notes are claimed")
    expect(PhoneNotes.plan([], ledger: ledger, notesText: aiNotes, inWork: false) == .init(), "PB-323: no notes, no plan")
    expect(PhoneNotes.plan([n1], ledger: ledger, notesText: nil, inWork: false) == .init(wait: true), "PB-323: the AI notes are not written: wait, never create the file")
    expect(PhoneNotes.plan([n1], ledger: ledger, notesText: aiNotes, inWork: true) == .init(wait: true), "PB-323: the notes are being rewritten now: wait")
    ledger = PhoneNotes.add([n1], to: ledger)
    expect(PhoneNotes.plan([n1, n3], ledger: ledger, notesText: aiNotes, inWork: false) == .init(claim: [n3], confirmOnly: ["n1"]), "PB-323: a note in the ledger is only confirmed")
    expect(PhoneNotes.plan([n1], ledger: PhoneNotes.Ledger(), notesText: withNote, inWork: false) == .init(confirmOnly: ["n1"]),
           "PB-323: a note whose marker is in the file (a crash before the ledger) is only confirmed")
    expect(PhoneNotes.plan([n1], ledger: ledger, notesText: nil, inWork: false) == .init(confirmOnly: ["n1"]), "PB-323: a taken note is confirmed even when the notes file is gone")
    expect(PhoneNotes.add([n1], to: ledger) == ledger, "PB-323: the ledger holds an id once")

    // 5. the whole flow against a fake server, in every storage mode
    final class Server {
        var rows: [String: (text: String, at: String, claimedBy: String?)] = [:]
        var order: [String] = []
        var failConfirm = false
        let deleteOnConfirm: Bool
        var confirmed = Set<String>()
        init(m1: Bool) { deleteOnConfirm = m1 }
        func add(_ id: String, _ text: String, _ at: String) { rows[id] = (text, at, nil); order.append(id) }
        func list(device: String) -> Data {
            let arr = order.filter { !confirmed.contains($0) && (rows[$0]?.claimedBy == nil || rows[$0]?.claimedBy == device) }
                .map { ["id": $0, "text": rows[$0]!.text, "created_at": rows[$0]!.at] }
            return CallSync.json(["notes": arr])
        }
        func claim(_ ids: [String], device: String) -> Data {
            var ok: [String] = []
            for i in ids where rows[i] != nil && !confirmed.contains(i) && (rows[i]!.claimedBy == nil || rows[i]!.claimedBy == device) { rows[i]!.claimedBy = device; ok.append(i) }
            return CallSync.json(["claimed": ok])
        }
        func confirm(_ ids: [String]) -> Bool {
            if failConfirm { return false }
            for i in ids { confirmed.insert(i); if deleteOnConfirm { rows[i] = nil; order.removeAll { $0 == i } } }
            return true
        }
    }
    /// One Mac: its notes file and ledger, and the service's steps in the service's order.
    final class Mac {
        let device: String, notesPath: String, ledgerPath: String
        let withTime = "From your phone, {time}", plain = "From your phone"
        var crashAfterAppend = false, crashAfterLedger = false
        init(_ device: String, dir: URL) {
            self.device = device
            notesPath = dir.appendingPathComponent("call-\(device).notes.md").path
            ledgerPath = dir.appendingPathComponent("call-\(device).phone-notes.json").path
        }
        var notes: String? { try? String(contentsOfFile: notesPath, encoding: .utf8) }
        /// Returns the notes taken now; `retry` when a step failed (the cursor would hold).
        func pull(_ s: Server, inWork: Bool = false) -> (taken: Int, wait: Bool, retry: Bool) {
            guard let list = PhoneNotes.parse(s.list(device: device)) else { return (0, false, true) }
            let ledger = PhoneNotes.readLedger(ledgerPath)
            let plan = PhoneNotes.plan(list, ledger: ledger, notesText: notes, inWork: inWork)
            if plan.wait { return (0, true, false) }
            var mine: [PhoneNotes.Note] = []
            if !plan.claim.isEmpty {
                let got = PhoneNotes.claimed(s.claim(plan.claim.map(\.id), device: device)) ?? []
                mine = plan.claim.filter { got.contains($0.id) }
            }
            if !mine.isEmpty {
                let text = PhoneNotes.appended(notes ?? "", blocks: mine.map { PhoneNotes.block($0, withTime: withTime, plain: plain, timeZone: TimeZone(identifier: "UTC")!) })
                try? text.write(toFile: notesPath, atomically: true, encoding: .utf8)
                if crashAfterAppend { crashAfterAppend = false; return (mine.count, false, true) }
                let l = PhoneNotes.add(mine, to: ledger)
                try? JSONEncoder().encode(l).write(to: URL(fileURLWithPath: ledgerPath), options: .atomic)
                if crashAfterLedger { crashAfterLedger = false; return (mine.count, false, true) }
            }
            let ids = plan.confirmOnly + mine.map(\.id)
            if !ids.isEmpty, !s.confirm(ids) { return (mine.count, false, true) }
            return (mine.count, false, false)
        }
    }
    func occurrences(_ s: String?, _ n: String) -> Int { (s ?? "").components(separatedBy: PhoneNotes.marker(n)).count - 1 }

    for mode in StorageMode.allCases {
        let tag = "[\(mode.rawValue)] "
        let dir = tmp.appendingPathComponent(mode.rawValue); try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
        let m1 = mode == .local
        // the next upload: M2 and M3 send the notes as the summary part, M1 sends nothing of its own
        func uploads(_ mac: Mac, hashBefore: [String: String]) -> Bool {
            guard mode.onServer, let body = CallSync.summaryBody(notes: mac.notes) else { return false }
            var st = CallSync.State(); st.hashes = hashBefore
            return !CallSync.changed([("summary", CallSync.json(body))], state: st).isEmpty
        }

        // AC 1 and 2: the pull appends each note once, marked; the Mac confirms; the note is the Mac's
        let srv = Server(m1: m1), mac = Mac("aa11", dir: dir)
        try? aiNotes.write(toFile: mac.notesPath, atomically: true, encoding: .utf8)
        let uploadedBefore = CallSync.hash(CallSync.json(CallSync.summaryBody(notes: aiNotes) ?? [:]))
        srv.add("n1", "Ask Emily about the budget", "2026-12-22T14:05:00Z")
        srv.add("n3", "Second", "2026-12-22T14:09:00Z")
        let r1 = mac.pull(srv)
        expect(r1.taken == 2 && !r1.retry && occurrences(mac.notes, "n1") == 1 && occurrences(mac.notes, "n3") == 1, tag + "AC1: both phone notes are appended once")
        expect((mac.notes ?? "").contains("## From your phone, ") && (mac.notes ?? "").contains("Ask Emily about the budget"), tag + "AC1: marked From your phone with its time")
        expect(srv.confirmed == ["n1", "n3"], tag + "AC2: the Mac confirmed both")
        expect(m1 ? srv.rows.isEmpty : srv.rows.count == 2, tag + "AC2: M1 deletes the server row once confirmed, M2 and M3 keep it unlisted")
        // AC 3: M1 the local file; M2 and M3 the next upload includes it
        expect((mac.notes ?? "").hasPrefix(aiNotes), tag + "AC3: the local notes file has them after the AI notes")
        expect(uploads(mac, hashBefore: ["summary": uploadedBefore]) == mode.onServer, tag + "AC3: the next notes upload \(mode.onServer ? "includes" : "is not made for") them (M1 with Sync to the server off)")
        if m1 { expect(CallSync.changed([("summary", CallSync.json(CallSync.summaryBody(notes: mac.notes) ?? [:]))], state: { var st = CallSync.State(); st.hashes = ["summary": uploadedBefore]; return st }()).count == 1,
                       tag + "AC3: M1 with Sync to the server on: the summary upload carries them too") }
        // AC 4: no duplicate after a second pull
        let r2 = mac.pull(srv)
        expect(r2.taken == 0 && !r2.retry && occurrences(mac.notes, "n1") == 1 && occurrences(mac.notes, "n3") == 1, tag + "AC4: a second pull adds nothing")
        // the Mac owns it: deleting the block by hand does not bring it back
        if let t = mac.notes { try? t.replacingOccurrences(of: PhoneNotes.block(.init(id: "n3", text: "Second", at: "2026-12-22T14:09:00Z"), withTime: withTime, plain: plain, timeZone: utc), with: "").write(toFile: mac.notesPath, atomically: true, encoding: .utf8) }
        expect(occurrences(mac.notes, "n3") == 0 && mac.pull(srv).taken == 0 && occurrences(mac.notes, "n3") == 0, tag + "AC2: a note the Mac's owner deleted does not come back")

        // AC 4: a crash between append and confirm (before the ledger, and after it), then the repeat
        for (label, atLedger) in [("after the append", false), ("after the ledger", true)] {
            let s = Server(m1: m1), c = Mac("bb22" + (atLedger ? "l" : "a"), dir: dir)
            try? aiNotes.write(toFile: c.notesPath, atomically: true, encoding: .utf8)
            s.add("n7", "Call Mike back", "2026-12-22T15:00:00Z")
            if atLedger { c.crashAfterLedger = true } else { c.crashAfterAppend = true }
            let first = c.pull(s)
            expect(first.retry && occurrences(c.notes, "n7") == 1 && s.confirmed.isEmpty, tag + "AC4: crash \(label): appended once, not confirmed")
            let again = c.pull(s)
            expect(!again.retry && again.taken == 0 && occurrences(c.notes, "n7") == 1 && s.confirmed == ["n7"], tag + "AC4: crash \(label): the repeat only confirms, no duplicate")
        }
        // a confirm that fails keeps the note in the ledger: the next pull confirms without appending
        let sf = Server(m1: m1), cf = Mac("cc33", dir: dir)
        try? aiNotes.write(toFile: cf.notesPath, atomically: true, encoding: .utf8)
        sf.add("n8", "Send the notes to Emily", "2026-12-22T15:10:00Z"); sf.failConfirm = true
        let f1 = cf.pull(sf)
        expect(f1.retry && f1.taken == 1, tag + "AC4: a failed confirm asks for a retry (the cursor holds)")
        sf.failConfirm = false
        let f2 = cf.pull(sf)
        expect(!f2.retry && f2.taken == 0 && occurrences(cf.notes, "n8") == 1 && sf.confirmed == ["n8"], tag + "AC4: the retry confirms without a second append")

        // AC 4: two Macs read the same call; the claim lets one of them take each note
        let s2 = Server(m1: m1), macA = Mac("dd44", dir: dir), macB = Mac("ee55", dir: dir)
        for x in [macA, macB] { try? aiNotes.write(toFile: x.notesPath, atomically: true, encoding: .utf8) }
        s2.add("n9", "Book the room", "2026-12-22T16:00:00Z")
        // both read the list before either claims
        let listA = PhoneNotes.parse(s2.list(device: macA.device)) ?? [], listB = PhoneNotes.parse(s2.list(device: macB.device)) ?? []
        let gotA = PhoneNotes.claimed(s2.claim(listA.map(\.id), device: macA.device)) ?? [], gotB = PhoneNotes.claimed(s2.claim(listB.map(\.id), device: macB.device)) ?? []
        expect(gotA == ["n9"] && gotB.isEmpty, tag + "AC4: two Macs: only the first claim wins")
        _ = macA.pull(s2); let b2 = macB.pull(s2)
        expect(occurrences(macA.notes, "n9") == 1 && occurrences(macB.notes, "n9") == 0 && b2.taken == 0 && !b2.retry, tag + "AC4: two Macs: the note is in one Mac's notes only")

        // AC 5: a call this Mac does not have: nothing is read, nothing is claimed; it comes once the call is here
        let s3 = Server(m1: m1)
        s3.add("n10", "For a call of another Mac", "2026-12-22T16:30:00Z")
        let page = CallSync.SyncPage(changed: [.init(id: "call-x", ownerID: mike), .init(id: "call-y", ownerID: "other")], deleted: [], cursor: "c1", more: false)
        expect(CallSync.toRead(page, me: mike, known: []).isEmpty && s3.rows["n10"]?.claimedBy == nil && s3.confirmed.isEmpty, tag + "AC5: an unknown call is not read, its note stays on the server")
        var pending = PhoneNotes.remember([:], page: page, me: mike, known: [], orgQuery: org1)
        expect(pending == ["call-x": org1], tag + "AC5: only my unknown call is remembered, with its organization")
        expect(PhoneNotes.due(pending, known: []).isEmpty, tag + "AC5: not due while the call is not here")
        let due = PhoneNotes.due(pending, known: ["call-x"])
        expect(due.count == 1 && due[0].id == "call-x" && due[0].org == org1, tag + "AC5: due once the call is on this Mac")
        pending = PhoneNotes.remember(pending, page: .init(changed: [], deleted: ["call-x"], cursor: "c2", more: false), me: mike, known: [], orgQuery: org1)
        expect(pending.isEmpty, tag + "AC5: a call deleted on the server is forgotten")
        let many = (0..<400).reduce(into: [String: String]()) { $0["id\($1)"] = "" }
        expect(PhoneNotes.trimmed(many).count == PhoneNotes.cap, tag + "AC5: the remembered set is bounded")
        // the notes of the call are not written yet: the note waits, the file is not created
        let s4 = Server(m1: m1), early = Mac("ff66", dir: dir)
        s4.add("n11", "Early note", "2026-12-22T16:40:00Z")
        let w = early.pull(s4)
        expect(w.wait && !w.retry && early.notes == nil && s4.rows["n11"]?.claimedBy == nil && s4.confirmed.isEmpty, tag + "AC5: no notes file yet: nothing is created, nothing is claimed")
        try? aiNotes.write(toFile: early.notesPath, atomically: true, encoding: .utf8)
        expect(early.pull(s4).taken == 1 && occurrences(early.notes, "n11") == 1, tag + "AC5: once the notes are written the note is taken")
        // the notes are being rewritten now
        let s5 = Server(m1: m1), busy = Mac("gg77", dir: dir)
        try? aiNotes.write(toFile: busy.notesPath, atomically: true, encoding: .utf8)
        s5.add("n12", "During a rewrite", "2026-12-22T16:50:00Z")
        expect(busy.pull(s5, inWork: true).wait && occurrences(busy.notes, "n12") == 0 && busy.pull(s5).taken == 1, tag + "AC5: a rewrite in progress: wait, then take")
        // a damaged ledger is an empty one: the note is taken once (the markers in the file guard a repeat)
        let dmg = Mac("hh88", dir: dir)
        try? aiNotes.write(toFile: dmg.notesPath, atomically: true, encoding: .utf8)
        try? "not json".write(toFile: dmg.ledgerPath, atomically: true, encoding: .utf8)
        let s6 = Server(m1: m1); s6.add("n13", "x", "")
        let dm1 = dmg.pull(s6), dm2 = dmg.pull(s6)
        expect(!dm1.retry && dm1.taken == 1 && dm2.taken == 0 && occurrences(dmg.notes, "n13") == 1 && PhoneNotes.readLedger(dmg.ledgerPath).has("n13"),
               tag + "a damaged ledger does not stop the pull: the note is taken once and the ledger is written again")
    }

    // 6. a rewrite of the notes brings the taken phone notes back
    var led = PhoneNotes.Ledger()
    led = PhoneNotes.add([n1, n3], to: led)
    let rewritten = "## Meeting notes\n### TL;DR\n- New text after a speaker change.\n"
    let back = PhoneNotes.restored(rewritten, ledger: led, only: ["n1", "n3"], withTime: withTime, plain: plain, timeZone: utc)
    expect(back?.hasPrefix(rewritten) == true && back?.contains(PhoneNotes.marker("n1")) == true && back?.contains(PhoneNotes.marker("n3")) == true, "PB-323: a rewrite of the notes: the phone notes are put back after it")
    let before = PhoneNotes.present(in: PhoneNotes.appended(aiNotes, blocks: [b]), ledger: led)
    expect(before == ["n1"], "PB-323: the snapshot at the start of a rewrite holds the notes that are in the file (n3 was deleted by hand)")
    let only1 = PhoneNotes.restored(rewritten, ledger: led, only: before, withTime: withTime, plain: plain, timeZone: utc)
    expect(only1?.contains(PhoneNotes.marker("n1")) == true && only1?.contains(PhoneNotes.marker("n3")) == false, "PB-323: a note deleted by hand before a rewrite is not put back")
    expect(PhoneNotes.restored(rewritten, ledger: led, only: [], withTime: withTime, plain: plain, timeZone: utc) == nil, "PB-323: no snapshot, nothing put back")
    expect(PhoneNotes.restored(withNote, ledger: PhoneNotes.add([n1], to: PhoneNotes.Ledger()), only: ["n1"], withTime: withTime, plain: plain, timeZone: utc) == nil, "PB-323: nothing to put back when the notes hold them")
    let ledgerBytes = try? JSONEncoder().encode(led)
    expect(ledgerBytes.flatMap { try? JSONDecoder().decode(PhoneNotes.Ledger.self, from: $0) } == led, "PB-323: the ledger round-trips")
    expect(PhoneNotes.ledgerPath(transcript: "/x/live/2026-12-22-sync.md").hasSuffix("2026-12-22-sync.phone-notes.json"), "PB-323: the ledger sits beside the call's files")

    // 7. the service wires it, texts in both languages
    let dir0 = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    func src(_ rel: String) -> String { (try? String(contentsOf: dir0.appendingPathComponent(rel), encoding: .utf8)) ?? "" }
    let svc = src("LiveTips/CallSyncService.swift")
    expect(svc.contains("PhoneNotes.plan(") && svc.contains("PhoneNotes.claimPath(") && svc.contains("PhoneNotes.confirmPath(") && svc.contains("PhoneNotes.listPath(")
           && svc.contains("PhoneNotes.due(") && svc.contains("PhoneNotes.remember("), "PB-323: the pull takes phone notes by the plan: claim, append, ledger, confirm, and reads waiting calls again")
    expect(src("LiveTips/CallSyncService.swift").contains("PhoneNotes.restored(") && src("LiveTips/CallEngine.swift").contains("restorePhoneNotes(file)"), "PB-323: a notes rewrite puts the phone notes back")
    expect(svc.contains("CallSync.confirmedBySend(changes, sent: sent)") && svc.contains("landed += split.confirmed") && svc.contains("CallSync.pullTargets(me.orgs)"),
           "PB-323: the PB-321 pull lines are intact")
    let i18n = dir0.deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for l in ["en", "uk"] {
        let j = (try? String(contentsOf: i18n.appendingPathComponent(l + ".json"), encoding: .utf8)) ?? ""
        expect(j.contains("\"call.fromPhone\"") && j.contains("\"call.fromPhoneNoTime\""), "PB-323: call.fromPhone texts in \(l)")
    }
}
