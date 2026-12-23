import Foundation

/// 0.9.3 (owner, 2026-11-04): AI used through API keys (Claude, OpenAI, Gemini), from state/spend-ledger.jsonl: one
/// line per model request of the engine (livetips_m0.routing.spend_ledger) and one per preparation (PrepRunner.ledger).
/// Only the API ways count here; the Claude and ChatGPT accounts are paid by their plans. Pure, for CoreChecks.
public enum AIUsage {
    public static let providers = ["claude", "openai", "gemini"]
    public static let stages = ["prep", "live", "after"]

    public struct Row: Equatable, Sendable {
        public var day: String            // yyyy-MM-dd, the local day the line was written
        public var stage: String          // prep | live | after
        public var provider: String       // claude | openai | gemini
        public var model: String
        public var input = 0
        public var output = 0
        public var cacheRead = 0
        public var usd = 0.0
        public var priced = true          // 0.26.2: false when the model has no price in the app (usd null), so it counts as $0
        public var error = false
        public init(day: String, stage: String, provider: String, model: String) {
            self.day = day; self.stage = stage; self.provider = provider; self.model = model
        }
    }

    public struct Total: Equatable, Sendable {
        public var requests = 0
        public var input = 0
        public var output = 0
        public var usd = 0.0
        public var unpriced = 0           // 0.26.2: requests of a model without a price: not in `usd`
        public init() {}
        public mutating func add(_ r: Row) {
            requests += 1; input += r.input + r.cacheRead; output += r.output; usd += r.usd
            if !r.priced { unpriced += 1 }
        }
    }

    /// The provider of an API way; nil for the accounts (code, codex), the model on this Mac and the plan.
    public static func provider(route: String) -> String? {
        switch route { case "api": return "claude"; case "openai": return "openai"; case "gemini": return "gemini"; default: return nil }
    }

    /// The stage of a ledger job: "live" during the call, "prep*" before it, the rest after it; nil for a route check.
    public static func stage(job: String) -> String? {
        let j = job.lowercased()
        if j == "ping" || j.isEmpty { return nil }
        if j.hasPrefix("prep") { return "prep" }
        if j == "live" || j == "tips" || j == "agent" { return "live" }     // 0.9.6: the call agent works during the call
        return "after"
    }

    private static func int(_ v: Any?) -> Int { (v as? NSNumber)?.intValue ?? Int((v as? String) ?? "") ?? 0 }

    /// One ledger line, or nil when it is not an API request (or not readable).
    public static func parse(_ line: String) -> Row? {
        guard let d = line.data(using: .utf8), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let at = o["at"] as? String, at.count >= 10,
              let provider = provider(route: (o["route"] as? String) ?? ""), let stage = stage(job: (o["job"] as? String) ?? "")
        else { return nil }
        var r = Row(day: String(at.prefix(10)), stage: stage, provider: provider, model: (o["model"] as? String) ?? "")
        r.input = int(o["input"] ?? o["input_tokens"])
        r.output = int(o["output"] ?? o["output_tokens"])
        r.cacheRead = int(o["cache_read"])
        r.usd = (o["usd"] as? NSNumber)?.doubleValue ?? 0
        r.error = (o["error"] as? Bool) ?? false
        r.priced = (o["usd"] is NSNumber) || r.error || r.input + r.output + r.cacheRead == 0
        if r.model.isEmpty { r.model = "unknown" }
        return r
    }

    public static func parse(text: String) -> [Row] { text.split(separator: "\n").compactMap { parse(String($0)) } }

    public static func load(path: String) -> [Row] {
        guard let t = try? String(contentsOfFile: path, encoding: .utf8) else { return [] }
        return parse(text: t)
    }

    /// Rows of the days from `from` to `to`, both included (yyyy-MM-dd compares as text).
    public static func filter(_ rows: [Row], from: String, to: String) -> [Row] {
        rows.filter { $0.day >= from && $0.day <= to }
    }

    /// (provider, model, total), by provider order, then by spend.
    public static func byModel(_ rows: [Row]) -> [(provider: String, model: String, total: Total)] {
        var m: [String: Total] = [:]
        for r in rows { m[r.provider + "\u{1}" + r.model, default: Total()].add(r) }
        return m.map { kv -> (provider: String, model: String, total: Total) in
            let p = kv.key.split(separator: "\u{1}", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            return (provider: p[0], model: p.count > 1 ? p[1] : "", total: kv.value)
        }.sorted { a, b in
            let ia = providers.firstIndex(of: a.provider) ?? 9, ib = providers.firstIndex(of: b.provider) ?? 9
            return ia != ib ? ia < ib : (a.total.usd != b.total.usd ? a.total.usd > b.total.usd : a.model < b.model)
        }
    }

    /// stage -> provider -> total; every stage and provider present, zero when unused.
    public static func byStage(_ rows: [Row]) -> [String: [String: Total]] {
        var out: [String: [String: Total]] = [:]
        for s in stages { out[s] = Dictionary(uniqueKeysWithValues: providers.map { ($0, Total()) }) }
        for r in rows { out[r.stage, default: [:]][r.provider, default: Total()].add(r) }
        return out
    }

    public static func total(_ rows: [Row]) -> Total { rows.reduce(into: Total()) { $0.add($1) } }
}

/// PB-341: the ledger by month. Writers (the engine, the app, the tools) keep appending one line at a time to
/// state/spend-ledger.jsonl, the current file. On the first check of a new month the current file is renamed to
/// spend-ledger-YYYY-MM.jsonl (YYYY-MM = the month of its newest line; a taken name gets -2, -3, ...), so a writer with
/// an open handle still lands in the renamed file and the next writer starts a new current file. Lines are never moved or
/// rewritten. A reader sums by the `at` month of each line, never by a file name. The Python side (livetips_m0.cost
/// month_sums, rotate_ledger) follows the same names.
public enum AIUsageLedger {
    public static let currentName = "spend-ledger.jsonl"

    /// "2026-12" of spend-ledger-2026-12.jsonl and spend-ledger-2026-12-2.jsonl; nil for any other name.
    public static func archiveMonth(_ name: String) -> String? {
        let pre = "spend-ledger-", suf = ".jsonl"
        guard name.hasPrefix(pre), name.hasSuffix(suf), name.count > pre.count + suf.count else { return nil }
        let mid = name.dropFirst(pre.count).dropLast(suf.count)
        let p = mid.split(separator: "-", omittingEmptySubsequences: false)
        guard p.count == 2 || p.count == 3, p[0].count == 4, p[1].count == 2, Int(p[0]) != nil, Int(p[1]) != nil,
              p.count == 2 || Int(p[2]) != nil else { return nil }
        return String(p[0]) + "-" + String(p[1])
    }

    /// "2026-12" moved by `d` months.
    public static func shift(_ m: String, by d: Int) -> String {
        guard m.count == 7, let y = Int(m.prefix(4)), let mo = Int(m.suffix(2)) else { return m }
        let n = y * 12 + mo - 1 + d
        return String(format: "%04d-%02d", n / 12, n % 12 + 1)
    }

    /// The current local month, "yyyy-MM" (what ProviderLimits.month() gives).
    public static func monthNow() -> String { ProviderLimits.month() }

    struct FileInfo { var id: UInt64; var size: UInt64; var mtime: Date? }

    static func info(_ path: String) -> FileInfo? {
        guard let a = try? FileManager.default.attributesOfItem(atPath: path) else { return nil }
        return FileInfo(id: (a[.systemFileNumber] as? NSNumber)?.uint64Value ?? 0, size: (a[.size] as? NSNumber)?.uint64Value ?? 0,
                        mtime: a[.modificationDate] as? Date)
    }

    /// The archives that can hold lines of `since` or later, oldest first (a name month of `since` minus one month or later:
    /// a line written through a handle opened before the rename can be one month past the name). All of them when nil.
    public static func archives(of path: String, since: String? = nil) -> [String] {
        let dir = (path as NSString).deletingLastPathComponent
        let lo = since.map { shift($0, by: -1) } ?? ""
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
        // by month, then the number: "-2" after the plain name and "-10" after "-2" (a plain name sort puts "-2" first)
        let found: [(m: String, n: Int, p: String)] = names.compactMap { n in
            guard let m = archiveMonth(n), m >= lo else { return nil }
            let rest = n.dropFirst("spend-ledger-".count + 7).dropLast(".jsonl".count)
            return (m, rest.isEmpty ? 1 : Int(rest.dropFirst()) ?? 1, (dir as NSString).appendingPathComponent(n))
        }
        return found.sorted { ($0.m, $0.n) < ($1.m, $1.n) }.map { $0.p }
    }

    /// Archives (oldest first) then the current file; each file once (two names of one file count once).
    public static func files(of path: String, since: String? = nil) -> [String] {
        var seen = Set<UInt64>(), out: [String] = []
        for p in archives(of: path, since: since) + [path] {
            guard let i = info(p) else { continue }
            if i.id != 0 { guard seen.insert(i.id).inserted else { continue } }
            out.append(p)
        }
        return out
    }

    /// Every API row of the current file and the archives (Settings > Usage: past months too).
    public static func loadAll(path: String) -> [AIUsage.Row] { files(of: path).flatMap { AIUsage.load(path: $0) } }

    /// The month of the newest complete line ("" when there is none), read from the end of the file.
    static func lastLineMonth(_ path: String) -> String {
        guard let fh = FileHandle(forReadingAtPath: path) else { return "" }
        defer { try? fh.close() }
        guard let size = try? fh.seekToEnd() else { return "" }
        try? fh.seek(toOffset: size > 65536 ? size - 65536 : 0)
        guard let data = try? fh.readToEnd(), let nl = data.lastIndex(of: 10) else { return "" }
        for line in data[data.startIndex..<nl].split(separator: 10, omittingEmptySubsequences: true).reversed() {
            if let o = (try? JSONSerialization.jsonObject(with: Data(line))) as? [String: Any], let at = o["at"] as? String, at.count >= 7 {
                return String(at.prefix(7))
            }
        }
        return ""
    }

    /// Renames the current file to its archive when its newest line is from a month before `month`. True when there is
    /// nothing to do or it was done; false when the system refused (the next check tries again). Never overwrites.
    @discardableResult
    public static func rotate(path: String, month: String) -> Bool {
        let last = lastLineMonth(path)
        if last.isEmpty || last >= month { return true }
        let dir = (path as NSString).deletingLastPathComponent
        for n in 1..<100 {
            let dst = (dir as NSString).appendingPathComponent("spend-ledger-" + last + (n == 1 ? "" : "-\(n)") + ".jsonl")
            if FileManager.default.fileExists(atPath: dst) { continue }
            #if canImport(Darwin)
            if renamex_np(path, dst, UInt32(RENAME_EXCL)) == 0 { return true }       // atomic, refuses an existing name
            switch errno {
            case EEXIST: continue
            case ENOENT: return true                                                  // another process rotated it first
            default: return false
            }
            #else
            do { try FileManager.default.moveItem(atPath: path, toPath: dst); return true } catch { return false }
            #endif
        }
        return false
    }

    /// The month totals per provider from the files, read incrementally: the current file from the last offset (the whole
    /// file only when it is new, replaced or shorter), an archive once. One shared instance per path.
    public final class Tally: @unchecked Sendable {
        public let path: String
        private let lock = NSLock()
        private var ino: UInt64 = 0
        private var off: UInt64 = 0
        private var cur: [String: [String: Double]] = [:]          // month -> provider -> usd
        private var arc: [String: (size: UInt64, mtime: Date?, sums: [String: [String: Double]])] = [:]
        private var rotatedFor = ""
        private var triedAt = Date.distantPast
        /// Bytes read from the files since the start (CoreChecks).
        public private(set) var bytesRead = 0

        public init(path: String) { self.path = path }

        private static let sharedLock = NSLock()
        private nonisolated(unsafe) static var shared: [String: Tally] = [:]
        public static func shared(for path: String) -> Tally {
            sharedLock.lock(); defer { sharedLock.unlock() }
            if let t = shared[path] { return t }
            let t = Tally(path: path)
            shared[path] = t
            return t
        }

        private static func add(_ data: Data, to sums: inout [String: [String: Double]]) {
            for line in data.split(separator: 10, omittingEmptySubsequences: true) {
                guard let r = AIUsage.parse(String(decoding: line, as: UTF8.self)) else { continue }
                sums[String(r.day.prefix(7)), default: [:]][r.provider, default: 0] += r.usd
            }
        }

        private func readCurrent() {
            guard let i = AIUsageLedger.info(path) else { ino = 0; off = 0; cur = [:]; return }
            if i.id != ino || i.size < off { ino = i.id; off = 0; cur = [:] }
            guard i.size > off, let fh = FileHandle(forReadingAtPath: path) else { return }
            defer { try? fh.close() }
            try? fh.seek(toOffset: off)
            guard let data = try? fh.readToEnd() else { return }
            bytesRead += data.count
            guard let nl = data.lastIndex(of: 10) else { return }        // a half-written last line waits for its end
            Self.add(data[data.startIndex..<nl], to: &cur)
            off += UInt64(nl - data.startIndex + 1)
        }

        private func archiveSums(_ p: String) -> [String: [String: Double]] {
            guard let i = AIUsageLedger.info(p) else { return [:] }
            if let c = arc[p], c.size == i.size, c.mtime == i.mtime { return c.sums }
            guard let data = FileManager.default.contents(atPath: p) else { return [:] }
            bytesRead += data.count
            var s: [String: [String: Double]] = [:]
            Self.add(data, to: &s)
            arc[p] = (i.size, i.mtime, s)
            return s
        }

        /// This month's spend per provider (the same numbers as ProviderLimits.monthSpend over every row of the files).
        /// Rotates the current file once per month (again after a minute when the system refused).
        public func monthSpend(_ month: String, now: Date = Date()) -> [String: Double] {
            lock.lock(); defer { lock.unlock() }
            if rotatedFor != month, now.timeIntervalSince(triedAt) >= 60 {
                triedAt = now
                if AIUsageLedger.rotate(path: path, month: month) { rotatedFor = month }
            }
            readCurrent()
            var total: [String: Double] = [:]
            let curId = ino
            var seen: Set<UInt64> = curId != 0 ? [curId] : []
            for a in AIUsageLedger.archives(of: path, since: month) {
                guard let i = AIUsageLedger.info(a) else { continue }
                if i.id != 0 { guard seen.insert(i.id).inserted else { continue } }
                for (p, v) in archiveSums(a)[month] ?? [:] { total[p, default: 0] += v }
            }
            for (p, v) in cur[month] ?? [:] { total[p, default: 0] += v }
            return total
        }
    }

    /// The month's spend per provider through the shared tally of `path`.
    public static func monthSpend(path: String, month: String) -> [String: Double] { Tally.shared(for: path).monthSpend(month) }
}
