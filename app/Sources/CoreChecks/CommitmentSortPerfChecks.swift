import Foundation
import LiveTipsCore

/// PB-183 (P0, owner's sample of 0.29.0): the meeting page and Get ready (Expert) kept the main thread busy until Force
/// Quit. UpcomingCallPage.body > series > Register.open > CommitmentRegister.sorted parsed two dates with new formatters
/// on both sides of every comparison, on every redraw, over a register of 230+ lines. The tips window's On me push
/// (PrompterController.tick > pushOnYou > NotionTasks.callPayload) ran the same sort every 10 s.
func commitmentSortPB183() {
    let iso = ISO8601DateFormatter()
    let now = iso.date(from: "2026-10-22T12:00:00Z")!

    // 1000 made-up items: every kind of due the register holds (ISO day, "31.10", "10/31", a weekday, today and
    // tomorrow, free text, none), created at noon UTC so no time zone moves an item to another day
    func generated(_ n: Int) -> [Commitment] {
        let dues = ["", "2026-10-20", "2026-11-03", "31.10", "10/25", "Friday", "by Monday", "tomorrow", "today", "soon",
                    "до п'ятниці", "3.10", "2026-10-22", "", "next week", "1.11.2026"]
        let owners = ["me", "Mike", "Emily", "me"]
        // through the register's fold (the public way in); every text differs, so no item folds into another
        let events: [[String: Any]] = (0..<n).map { i in
            let day = 1 + (i * 7) % 28
            let created = i % 13 == 0 ? "" : String(format: "2026-10-%02dT12:00:00Z", day)
            return ["op": "add", "id": String(format: "c-%04d", i), "text": "Item \(i) for \(owners[i % owners.count])",
                    "owner": owners[i % owners.count], "project": "orbit", "series": "orbit|weeklysync", "call": "call-\(i).md",
                    "t": "", "created": created, "due": dues[i % dues.count], "by": "app"]
        }
        return CommitmentRegister.fold(events)
    }

    // (b) the order is the old one: a copy of the 0.29.0 sort (decorated nothing, keys on both sides) is the golden
    func legacySorted(_ items: [Commitment], now: Date) -> [Commitment] {
        let today = Calendar.current.startOfDay(for: now)
        func created(_ s: String) -> Date? {
            let f = ISO8601DateFormatter()
            if let d = f.date(from: s) { return d }
            f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            return f.date(from: s)
        }
        func key(_ c: Commitment) -> (Int, Double) {
            let base = created(c.created) ?? now
            if let d = CommitmentRegister.dueDate(c.due, from: base) { return (d < today ? 0 : 1, d.timeIntervalSince1970) }
            return (2, -(created(c.created)?.timeIntervalSince1970 ?? 0))
        }
        return items.sorted { let a = key($0), b = key($1); return a.0 != b.0 ? a.0 < b.0 : a.1 < b.1 }
    }
    // the existing register fixture (commitmentsRegister() in main.swift, a copy): the order, and that overdue comes first
    let fixture = CommitmentRegister.fold([
        ["op": "add", "id": "c-a", "text": "Send the test account list", "owner": "me", "call": "call-1.app.md", "created": "2026-10-20T10:00:00+03:00", "due": "Friday"],
        ["op": "add", "id": "c-them", "text": "Share the export spec", "owner": "Mike", "call": "call-1.md", "created": "2026-10-20T10:00:00+03:00"],
        ["op": "add", "id": "c-old", "text": "Book the room", "owner": "me", "call": "call-0.md", "created": "2026-10-01T10:00:00+03:00", "due": "3.10"],
        ["op": "add", "id": "c-new", "text": "Draft the agenda", "owner": "Emily", "call": "call-2.md", "created": "2026-10-21T10:00:00.250+03:00", "due": "2026-11-03"],
    ])
    let fixtureNow = iso.date(from: "2026-10-22T12:00:00+03:00")!
    expect(CommitmentRegister.sorted(fixture, now: fixtureNow).map(\.id) == legacySorted(fixture, now: fixtureNow).map(\.id)
           && CommitmentRegister.sorted(fixture, now: fixtureNow).map(\.id) == ["c-old", "c-a", "c-new", "c-them"],
           "PB-183 (b): the register fixture keeps its 0.29.0 order: \(CommitmentRegister.sorted(fixture, now: fixtureNow).map(\.id))")
    let small = generated(120)
    expect(CommitmentRegister.sorted(small, now: now).map(\.id) == legacySorted(small, now: now).map(\.id),
           "PB-183 (b): the sort keeps the 0.29.0 order on 120 items of every due kind")
    let big = generated(1000)
    expect(big.count == 1000, "PB-183: 1000 made-up items fold into 1000 commitments")
    let sortedBig = CommitmentRegister.sorted(big, now: now)
    expect(sortedBig.map(\.id) == legacySorted(big, now: now).map(\.id), "PB-183 (b): the sort keeps the 0.29.0 order on 1000 items")
    // a golden captured from the 0.29.0 build (`swift run CoreChecks`, 2026-12-07) on the first 16 made-up items
    let golden = ["c-0008", "c-0011", "c-0005", "c-0010", "c-0006", "c-0001", "c-0012", "c-0007", "c-0004", "c-0003",
                  "c-0015", "c-0002", "c-0014", "c-0009", "c-0000", "c-0013"]
    let got = CommitmentRegister.sorted(generated(16), now: now).map(\.id)
    if ProcessInfo.processInfo.environment["PB183_GOLDEN"] == "1" { print("PB183 GOLDEN " + got.joined(separator: " ")) }
    expect(got == golden, "PB-183 (b): the golden order of the 0.29.0 sort: \(got.joined(separator: " "))")
    // the order itself, by the rules (rules/commitments.yaml > order): overdue, then dated soonest first, then newest
    let ranks = sortedBig.map { c -> Int in
        CommitmentRegister.isOverdue(c, now: now) ? 0 : CommitmentRegister.dueDate(c.due, from: c.createdDate ?? now) != nil ? 1 : 2
    }
    expect(ranks == ranks.sorted(), "PB-183 (b): overdue first, then dated, then the rest")

    // (a) the time: best of three runs on 1000 items, measured with DispatchTime around the call. The budget is for a
    // release build (`swift run -c release CoreChecks`, as the gate runs it), a debug build (no optimizer) gets four
    // times as much. Measured on the team's Mac, 2026-12-07: the 0.29.0 sort 9.2 to 9.6 s (two formatters and a regex
    // per side of every comparison), this one 72 to 74 ms (one ISO parse and one due parse per item; in the app that runs
    // with the register's load, off the main thread). The budget leaves room for a Mac under load (load average 35 was
    // logged) and still fails the 0.29.0 sort 18 times over.
    #if DEBUG
    let budgetMs = 2000.0
    #else
    let budgetMs = 500.0
    #endif
    var best = Double.infinity
    for _ in 0..<3 {
        let t0 = DispatchTime.now().uptimeNanoseconds
        _ = CommitmentRegister.sorted(big, now: now)
        best = min(best, Double(DispatchTime.now().uptimeNanoseconds - t0) / 1_000_000)
    }
    print("PB-183: 1000 commitments sorted in \(String(format: "%.1f", best)) ms (best of 3, budget \(Int(budgetMs)) ms)")
    expect(best <= budgetMs,"PB-183 (a): 1000 commitments sort in \(Int(budgetMs)) ms or less (best of 3: \(Int(best)) ms)")

    // the parse helpers give the same answers from several threads at once (cached formatters are per thread)
    let dates = generated(64)
    let expected = dates.map { CommitmentRegister.dueDate($0.due, from: $0.createdDate ?? now) }
    var mismatches = 0
    let lock = NSLock()
    DispatchQueue.concurrentPerform(iterations: 8) { _ in
        for (i, c) in dates.enumerated() where CommitmentRegister.dueDate(c.due, from: c.createdDate ?? now) != expected[i] {
            lock.lock(); mismatches += 1; lock.unlock()
        }
    }
    expect(mismatches == 0, "PB-183: dates parse the same on eight threads at once")
    expect(CommitmentRegister.iso("2026-10-20T10:00:00.250+03:00") != nil && CommitmentRegister.iso("2026-10-20T10:00:00+03:00") != nil
           && CommitmentRegister.iso("soon") == nil, "PB-183: ISO times with and without fractions parse")

    commitmentSortGuardPB183()
}

/// PB-183 (c): the PB-164 call graph guard, with the sort and date parsing of the register as the primitives. Roots: the
/// meeting page's body and its other computed properties (body getters), and the tips window's tick.
enum CommitmentSortGuard {
    /// What must not run in a body getter or on the tips window's tick: the 0.29.0 sort, its date parsing, overdue.
    /// Not every date formatter: the body also holds click actions (Start, Talk) that stamp a time once per click.
    static let primitives: [String] = [
        "CommitmentRegister.sorted(", "CommitmentRegister.dueDate(", "CommitmentRegister.isOverdue(",
        "CommitmentRegister.iso(", ".createdDate",
    ]

    /// `var register = Register.shared` and `let reg = Register.shared`: names that stand for a shared object, so a call
    /// `register.open(` resolves to Register.open (the PB-164 guard drops `open` on an unknown receiver). A name bound to
    /// two different types is left out.
    static func aliases(_ src: [(String, String)]) -> [String: String] {
        let rx = try! NSRegularExpression(pattern: "(?:var|let)\\s+(\\w+)\\s*(?::\\s*\\w+\\s*)?=\\s*([A-Z]\\w*)\\.shared\\s*$", options: [.anchorsMatchLines])
        var found: [String: Set<String>] = [:]
        for (_, text) in src {
            for m in rx.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
                guard let n = Range(m.range(at: 1), in: text), let t = Range(m.range(at: 2), in: text) else { continue }
                found[String(text[n]), default: []].insert(String(text[t]))
            }
        }
        return found.compactMapValues { $0.count == 1 ? $0.first! + ".shared" : nil }
    }

    static func roots(_ decls: [MainThreadCallGraph.Decl]) -> Set<String> {
        var r = Set(decls.filter { $0.owner == "UpcomingCallPage" && $0.file == "UpcomingCallPage.swift" && $0.isProperty && !$0.nested }
            .map { $0.owner + "." + $0.name })
        r.insert("PrompterController.tick")
        return r
    }

    /// Actions behind a click inside the page's views: Start, and a preparation's start (Get ready, Refresh, Remove from
    /// the list starts the next one). They run once per click, not on a redraw; a preparation sorts only its series' items
    /// (PrepRunner.seriesPrep), with the quick sort.
    static let clicks: Set<String> = ["UpcomingCallPage.start", "PrepRunner.start"]

    static func hits(_ src: [(String, String)], roots: Set<String>) -> [MainThreadCallGraph.Hit] {
        MainThreadCallGraph.hits(sources: src, cut: MainThreadIOBaseline.coldReads.union(clicks), roots: roots, primitives: primitives,
                                 aliases: aliases(src))
    }
}

func commitmentSortGuardPB183() {
    // fixtures: the 0.29.0 shape is caught (through an @ObservedObject alias and one helper), the fixed shape passes
    let core = """
    public enum CommitmentRegister {
        public static func sorted(_ items: [Int]) -> [Int] { items.sorted { a, b in a.createdDate < b.createdDate } }
        public static func ordered(_ rows: [(Int, Double)]) -> [Int] { rows.sorted { $0.1 < $1.1 }.map(\\.0) }
    }
    """
    func caught(_ register: String, _ page: String, aliases on: Bool = true) -> Set<String> {
        let src = [("LiveTipsCore/Commitments.swift", core), ("LiveTips/Register.swift", register), ("LiveTips/UpcomingCallPage.swift", page)]
        let hits = MainThreadCallGraph.hits(sources: src, roots: ["UpcomingCallPage.body", "UpcomingCallPage.series"],
                                            primitives: CommitmentSortGuard.primitives, aliases: on ? CommitmentSortGuard.aliases(src) : [:])
        return Set(hits.map { String($0.root.split(separator: " ").first ?? "") })
    }
    let oldRegister = "@MainActor\nfinal class Register: ObservableObject {\n    static let shared = Register()\n    func open(mine: Bool? = true) -> [Int] {\n        return CommitmentRegister.sorted([1, 2])\n    }\n}\n"
    let newRegister = "@MainActor\nfinal class Register: ObservableObject {\n    static let shared = Register()\n    func open(mine: Bool? = true) -> [Int] {\n        return CommitmentRegister.ordered([(1, 2)])\n    }\n}\n"
    let page = "struct UpcomingCallPage: View {\n    @ObservedObject var register = Register.shared\n    var body: some View {\n        List(series, id: \\.self) { n in Text(String(n)) }\n    }\n    private var series: [Int] {\n        register.open(mine: nil)\n    }\n}\n"
    expect(caught(oldRegister, page) == ["UpcomingCallPage.body", "UpcomingCallPage.series"],
           "PB-183 (c) guard: the 0.29.0 shape (body > series > register.open > CommitmentRegister.sorted) is caught")
    expect(caught(oldRegister, page, aliases: false).isEmpty,
           "PB-183 (c) guard: without the shared-object names the PB-164 guard cannot see register.open (why aliases exist)")
    expect(caught(newRegister, page).isEmpty, "PB-183 (c) guard: ordering by keys made off the main thread passes")

    // the app: no body getter of the meeting page and not the tips window's tick reaches the sort or date parsing
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    let roots = CommitmentSortGuard.roots(decls)
    for name in ["UpcomingCallPage.body", "UpcomingCallPage.series", "UpcomingCallPage.tasksTab", "PrompterController.tick"]
        + CommitmentSortGuard.clicks.sorted() {
        expect(roots.contains(name) || decls.contains { $0.owner + "." + $0.name == name && !$0.nested },
               "PB-183 (c): the guard indexes \(name)")
    }
    expect(CommitmentSortGuard.aliases(tree)["register"] == "Register.shared", "PB-183 (c): `register` is read as Register.shared")
    let hits = CommitmentSortGuard.hits(tree, roots: roots)
    for h in hits.sorted(by: { $0.root < $1.root }) {
        expect(false, "PB-183 (c): \(h.root) sorts the register or parses its dates on the main thread: \(h.path)")
    }
    // the tips window's On me push is followed to the register (the guard would see a sort there again)
    let push = MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.coldReads, roots: ["PrompterController.tick"],
                                        primitives: ["Register.shared.open(", "CommitmentRegister.sorted("], aliases: CommitmentSortGuard.aliases(tree))
    expect(push.contains { $0.path.contains("NotionTasks.callPayload") },
           "PB-183 (c): the tips window's tick is followed to NotionTasks.callPayload: \(push.map(\.path).joined(separator: "; "))")
}
