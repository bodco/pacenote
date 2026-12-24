import Foundation
import LiveTipsCore

/// PB-341: the spend ledger is read incrementally and rotates by month (spend-ledger-YYYY-MM.jsonl). The month totals
/// equal a full parse, only new bytes are read, nothing is lost when a line is appended during the rename.
func spendLedgerPB341() {
    let fm = FileManager.default
    let dir = fm.temporaryDirectory.appendingPathComponent("pb341-" + UUID().uuidString)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    let cur = dir.appendingPathComponent("spend-ledger.jsonl").path
    let month = ProviderLimits.month()
    let last = AIUsageLedger.shift(month, by: -1)

    func line(_ m: String, _ route: String = "api", _ usd: Double = 1, job: String = "live") -> String {
        "{\"at\": \"\(m)-10T10:00:00+0200\", \"job\": \"\(job)\", \"route\": \"\(route)\", \"model\": \"m\", \"input\": 10, \"output\": 5, \"usd\": \(usd)}\n"
    }
    func write(_ s: String, _ path: String) { try? s.write(toFile: path, atomically: false, encoding: .utf8) }
    func append(_ s: String, _ path: String) {
        guard let fh = FileHandle(forWritingAtPath: path) else { write(s, path); return }
        defer { try? fh.close() }
        _ = try? fh.seekToEnd()
        try? fh.write(contentsOf: Data(s.utf8))
    }
    func names() -> [String] { ((try? fm.contentsOfDirectory(atPath: dir.path)) ?? []).filter { $0.hasPrefix("spend-ledger") }.sorted() }
    func archivePath(_ n: String) -> String { dir.appendingPathComponent(n).path }

    // names and months
    expect(AIUsageLedger.archiveMonth("spend-ledger-2026-12.jsonl") == "2026-12" && AIUsageLedger.archiveMonth("spend-ledger-2026-12-2.jsonl") == "2026-12"
           && AIUsageLedger.archiveMonth("spend-ledger.jsonl") == nil && AIUsageLedger.archiveMonth("spend-ledger-x.jsonl") == nil, "PB-341: archive names")
    expect(AIUsageLedger.shift("2026-01", by: -1) == "2025-12" && AIUsageLedger.shift("2026-12", by: 1) == "2027-01", "PB-341: month shift")

    // 50,000 lines: the month total equals a full parse, in the same order
    var big = ""
    for i in 0..<50000 {
        let route = ["api", "openai", "gemini", "code"][i % 4]
        big += line(i % 5 == 0 ? last : month, route, Double(i % 97) * 0.0001, job: ["live", "prep", "after_notes"][i % 3])
    }
    write(big, cur)
    let want = ProviderLimits.monthSpend(AIUsage.load(path: cur), month: month)
    let t = AIUsageLedger.Tally(path: cur)
    let got = t.monthSpend(month)
    expect(got == want && !got.isEmpty, "PB-341: 50,000 lines: the month totals equal a full parse")
    let first = t.bytesRead
    expect(first > 1_000_000, "PB-341: the first pass reads the file")
    _ = t.monthSpend(month)
    expect(t.bytesRead == first, "PB-341: nothing new, nothing read")
    append(line(month, "api", 2.5), cur)
    let after = t.monthSpend(month)
    expect(t.bytesRead - first == line(month).utf8.count && abs((after["claude"] ?? 0) - ((want["claude"] ?? 0) + 2.5)) < 1e-9,
           "PB-341: only the new bytes are read after the first pass")
    expect(after == ProviderLimits.monthSpend(AIUsage.load(path: cur), month: month), "PB-341: the incremental total equals a full parse after an append")

    // a half line waits for its end
    let half = line(month, "openai", 4)
    append(String(half.prefix(30)), cur)
    let before = t.monthSpend(month)["openai"] ?? 0
    append(String(half.dropFirst(30)), cur)
    expect(abs((t.monthSpend(month)["openai"] ?? 0) - before - 4) < 1e-9, "PB-341: a half-written line is counted once, when it is whole")

    // a shorter file (and a replaced one): a full pass
    write(line(month, "api", 7), cur)
    expect(t.monthSpend(month) == ["claude": 7], "PB-341: a shorter file is read again from the start")

    // rotation: the current file goes to the archive named after its newest line, no line is lost
    write(line("2001-01") + line(last, "api", 3), cur)
    let tr = AIUsageLedger.Tally(path: cur)
    expect(tr.monthSpend(month).isEmpty, "PB-341: nothing of this month yet")
    expect(names() == ["spend-ledger-\(last).jsonl"], "PB-341: the current file was renamed to the archive of its newest month")
    expect(AIUsage.load(path: archivePath("spend-ledger-\(last).jsonl")).count == 2, "PB-341: the archive keeps all its lines")
    expect(abs((AIUsage.total(AIUsageLedger.loadAll(path: cur).filter { $0.day.hasPrefix(last) }).usd) - 3) < 1e-9, "PB-341: past months are still read")
    append(line(month, "api", 1), cur)                                  // the next writer starts a new current file
    expect(tr.monthSpend(month) == ["claude": 1] && names().count == 2, "PB-341: the new file counts, the archive stays")

    // an existing archive is never overwritten
    try? fm.removeItem(atPath: cur)
    write(line(last, "api", 5), cur)
    expect(AIUsageLedger.rotate(path: cur, month: month) && names() == ["spend-ledger-\(last)-2.jsonl", "spend-ledger-\(last).jsonl"],
           "PB-341: a taken archive name gets -2")
    expect(AIUsage.total(AIUsage.load(path: archivePath("spend-ledger-\(last).jsonl"))).usd == 4, "PB-341: the first archive is untouched")
    // oldest first by month, then the number: the newest archive (the preparation estimate reads it) is the last one
    write(line(last, "api", 1), archivePath("spend-ledger-\(last)-10.jsonl"))
    write(line("2001-01", "api", 1), archivePath("spend-ledger-2001-01.jsonl"))
    expect(AIUsageLedger.archives(of: cur).map { ($0 as NSString).lastPathComponent }
           == ["spend-ledger-2001-01.jsonl", "spend-ledger-\(last).jsonl", "spend-ledger-\(last)-2.jsonl", "spend-ledger-\(last)-10.jsonl"],
           "PB-341: archives come oldest first, -2 after the plain name and -10 after -2")

    // the month's lines that sit in an archive count in the month total (the old single file renamed whole)
    try? fm.removeItem(at: dir)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    write(line("2001-01", "api", 50) + line(month, "api", 1) + line(month, "openai", 0.25), archivePath("spend-ledger-\(month).jsonl"))
    write(line(month, "api", 0.5), cur)
    expect(AIUsageLedger.Tally(path: cur).monthSpend(month) == ["claude": 1.5, "openai": 0.25], "PB-341: month lines in an archive count")

    // a line appended during the rename is never lost: an open handle lands in the renamed file and still counts
    try? fm.removeItem(at: dir)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    write(line(last, "api", 1), cur)
    if let fh = FileHandle(forWritingAtPath: cur) {
        _ = try? fh.seekToEnd()
        expect(AIUsageLedger.rotate(path: cur, month: month), "PB-341: rotated with a writer's handle open")
        try? fh.write(contentsOf: Data(line(month, "api", 4).utf8))
        try? fh.close()
        expect(!fm.fileExists(atPath: cur), "PB-341: the writer's handle follows the renamed file")
        expect(AIUsageLedger.Tally(path: cur).monthSpend(month) == ["claude": 4], "PB-341: that line counts in the month total")
        expect(AIUsageLedger.loadAll(path: cur).count == 2, "PB-341: and it is in the past-days view")
    }

    // many appends from another thread while the rotation runs: every line is somewhere
    try? fm.removeItem(at: dir)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    write(String(repeating: line(last), count: 200), cur)
    let stop = NSLock(); var done = false; var wrote = 0
    let th = Thread {
        while true {
            stop.lock(); let d = done; stop.unlock()
            if d { break }
            append(line(month, "api", 0.01), cur)
            stop.lock(); wrote += 1; stop.unlock()
        }
    }
    th.start()
    Thread.sleep(forTimeInterval: 0.05)
    stop.lock(); let started = wrote; stop.unlock()
    expect(started > 0, "PB-341: this month's lines are already the newest")
    // so rotate as at the next month: a real rename
    expect(AIUsageLedger.rotate(path: cur, month: AIUsageLedger.shift(month, by: 1)), "PB-341: rotated while appends run")
    expect(names().contains("spend-ledger-\(month).jsonl"), "PB-341: the archive exists after the rename")
    Thread.sleep(forTimeInterval: 0.05)
    stop.lock(); done = true; stop.unlock()
    Thread.sleep(forTimeInterval: 0.1)
    stop.lock(); let w = wrote; stop.unlock()
    expect(AIUsageLedger.loadAll(path: cur).count == 200 + w, "PB-341: no line is lost when appends run during the rename (\(w) appended)")

    // call_usage rows of a call over the month end come from last month's archive too
    try? fm.removeItem(at: dir)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    write("{\"at\": \"\(last)-30T23:59:00+0200\", \"job\": \"after_notes\", \"call\": \"c1\"}\n", archivePath("spend-ledger-\(last).jsonl"))
    write("{\"at\": \"\(month)-01T00:10:00+0200\", \"job\": \"after_notion\", \"call\": \"c1\"}\n", cur)
    expect(CallUsageEvents.rows(cur).count == 2, "PB-341: CallUsageEvents reads the archive of last month")
}
