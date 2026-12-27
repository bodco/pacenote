import CryptoKit
import Foundation

/// Pacenote 0.8 (F5, idea 01): the commitments register, rules/commitments.yaml. One append-only JSON-lines file
/// per project, next to the transcripts (<project>/live/commitments.jsonl), written by the app's engine, the app and
/// the skill. The register is the events folded by id; the same fold as livetips_m0/commitments.py.
public struct Commitment: Equatable, Identifiable {
    public var id: String
    public var text: String
    public var owner: String            // "me" or a name ("on them")
    public var project: String
    public var series: String
    public var call: String             // transcript file name
    public var t: String
    public var created: String          // ISO time
    public var due: String
    public var by: String
    public var status: String = "open"  // open | done | dropped
    public var doneAt = ""
    public var doneSource = ""
    public var folder = ""              // the live folder of the register (set by the reader)
    public var from = ""                // 0.8.6: the id this item replaces ("Mine" on an "on them" item)
    public var notionPage = ""          // 0.8.6 (op link): the Notion task this item is
    public var notionNote = ""          // "removed" when the linked page was removed in Notion
    public var crmTask = ""             // PB-17 (op crm_link): the HubSpot task this item is
    public var crmPortal = ""           // PB-17: the HubSpot portal of that task (writes go only to this portal)

    public var mine: Bool { owner.isEmpty || owner.lowercased() == "me" }
    public var createdDate: Date? { CommitmentRegister.iso(created) }
}

public enum CommitmentRegister {
    public static let fileName = "commitments.jsonl"

    public static func path(folder: String) -> String {
        (folder as NSString).lastPathComponent == fileName ? folder : (folder as NSString).appendingPathComponent(fileName)
    }

    /// The transcript name without folders, ".md" and the app's ".app" part (the app's and the skill's files match).
    public static func callKey(_ call: String) -> String {
        var n = (call as NSString).lastPathComponent
        if n.hasSuffix(".md") { n = String(n.dropLast(3)) }
        return n.replacingOccurrences(of: ".app", with: "")
    }

    /// "<project slug>|<title in lower case, letters and digits only>" (rules/commitments.yaml > series_key).
    public static func seriesKey(project: String, title: String) -> String {
        project + "|" + title.lowercased().replacingOccurrences(of: "[^\\p{L}\\p{N}]", with: "", options: .regularExpression)
    }

    public static func makeID(call: String, owner: String, text: String) -> String {
        let raw = callKey(call) + "|" + owner.trimmingCharacters(in: .whitespaces).lowercased() + "|" + text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let hex = Insecure.SHA1.hash(data: Data(raw.utf8)).map { String(format: "%02x", $0) }.joined()
        return "c-" + hex.prefix(10)
    }

    static func words(_ s: String) -> Set<String> {
        let rx = try! NSRegularExpression(pattern: "[\\p{L}\\p{N}_']+")
        let low = s.lowercased()
        let r = rx.matches(in: low, range: NSRange(low.startIndex..., in: low)).compactMap { Range($0.range, in: low).map { String(low[$0]) } }
        return Set(r.filter { $0.count > 2 })
    }

    /// At least 60% of the shorter text's words are shared (rules/commitments.yaml > duplicates).
    public static func similar(_ a: String, _ b: String, share: Double = 0.6) -> Bool {
        let x = words(a), y = words(b)
        if x.isEmpty || y.isEmpty { return a.trimmingCharacters(in: .whitespaces).lowercased() == b.trimmingCharacters(in: .whitespaces).lowercased() }
        return Double(x.intersection(y).count) / Double(min(x.count, y.count)) >= share
    }

    public static func fold(_ events: [[String: Any]]) -> [Commitment] {
        var items: [String: Commitment] = [:], order: [String] = [], alias: [String: String] = [:]
        func s(_ e: [String: Any], _ k: String) -> String { (e[k] as? String) ?? "" }
        for e in events {
            let op = s(e, "op"), cid = s(e, "id")
            guard !op.isEmpty, !cid.isEmpty else { continue }
            if op == "add" {
                if items[cid] != nil || alias[cid] != nil { continue }
                let owner = s(e, "owner").isEmpty ? "me" : s(e, "owner")
                if let twin = order.compactMap({ items[$0] }).first(where: { $0.status == "open" && callKey($0.call) == callKey(s(e, "call"))
                        && $0.owner.lowercased() == owner.lowercased() && similar($0.text, s(e, "text")) }) {
                    alias[cid] = twin.id
                    continue
                }
                items[cid] = Commitment(id: cid, text: s(e, "text"), owner: owner, project: s(e, "project"), series: s(e, "series"),
                                        call: s(e, "call"), t: s(e, "t"), created: s(e, "created"), due: s(e, "due"), by: s(e, "by"))
                items[cid]?.from = s(e, "from")
                order.append(cid)
                continue
            }
            if op == "move" {            // 0.10.1 (A2): the item went with its call to another project
                if items.removeValue(forKey: cid) != nil { order.removeAll { $0 == cid } }
                alias = alias.filter { $0.value != cid }
                alias.removeValue(forKey: cid)
                continue
            }
            guard var it = items[alias[cid] ?? cid] else { continue }
            switch op {
            case "done": it.status = "done"; it.doneAt = s(e, "at"); it.doneSource = s(e, "source").isEmpty ? "manual" : s(e, "source")
            case "reopen": it.status = "open"; it.doneAt = ""; it.doneSource = ""
            case "drop": it.status = "dropped"
            case "edit":          // 0.8.7: the PM changed text, owner or due on the call page
                if let v = e["text"] as? String { it.text = v }
                if let v = e["owner"] as? String, !v.isEmpty { it.owner = v }
                if let v = e["due"] as? String { it.due = v }
            case "link": it.notionPage = s(e, "notion_page"); it.notionNote = ""
            case "unlink": it.notionPage = ""; it.notionNote = (s(e, "reason").isEmpty || s(e, "reason") == "removed") ? "removed" : ""
            case "crm_link": it.crmTask = s(e, "crm_task"); it.crmPortal = s(e, "crm_portal"); it.notionNote = ""
            case "crm_unlink": it.crmTask = ""; it.crmPortal = ""; it.notionNote = (s(e, "reason").isEmpty || s(e, "reason") == "removed") ? "crmRemoved" : ""
            default: break
            }
            items[it.id] = it
        }
        return order.compactMap { items[$0] }
    }

    /// PB-431: the register items a list shows. Open ones always; ticked ones only when the list wants them (the Tracker's
    /// Done and All); dropped ones never. An item of a deleted call is gone from the fold (op move), so it is in no list.
    public static func listed(_ c: Commitment, includeDone: Bool) -> Bool {
        c.status == "open" || (includeDone && c.status == "done")
    }

    /// PB-431: the words of an empty Tracker list for its status filter ("open", "done", "all").
    public static func emptyTasksKey(status: String) -> String {
        status == "done" ? "day.tasks.noneDone" : status == "all" ? "day.tasks.noneAll" : "day.tasks.none"
    }

    public static func readEvents(folder: String) -> [[String: Any]] {
        guard let text = try? String(contentsOfFile: path(folder: folder), encoding: .utf8) else { return [] }
        return text.split(separator: "\n").compactMap { (try? JSONSerialization.jsonObject(with: Data($0.utf8))) as? [String: Any] }
    }

    public static func load(folder: String) -> [Commitment] {
        fold(readEvents(folder: folder)).map { var c = $0; c.folder = folder; return c }
    }

    /// Appends events; never rewrites the file.
    public static func append(folder: String, _ events: [[String: Any]]) {
        guard !events.isEmpty else { return }
        let p = path(folder: folder)
        try? FileManager.default.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        var out = Data()
        for var e in events {
            e["v"] = 1
            if let d = try? JSONSerialization.data(withJSONObject: e, options: [.sortedKeys]) { out.append(d); out.append(0x0A) }
        }
        if let h = FileHandle(forWritingAtPath: p) {
            h.seekToEndOfFile(); h.write(out); try? h.close()
        } else {
            try? out.write(to: URL(fileURLWithPath: p))
        }
    }

    public static func nowISO() -> String {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; f.timeZone = .current
        return f.string(from: Date())
    }

    public static func iso(_ s: String) -> Date? {
        if let d = isoPlain.date(from: s) { return d }
        return isoFraction.date(from: s)
    }

    // PB-183: the parse made a formatter (and a regex) per call, twice per comparison of a sort. They are made once per
    // thread now and never changed after that: the register is read on its own queue and on the main thread at once.
    public static func perThread<T: AnyObject>(_ key: String, _ make: () -> T) -> T {
        let d = Thread.current.threadDictionary
        if let v = d[key] as? T { return v }
        let v = make()
        d[key] = v
        return v
    }
    static var isoPlain: ISO8601DateFormatter { perThread("pn.commitments.iso") { ISO8601DateFormatter() } }
    static var isoFraction: ISO8601DateFormatter {
        perThread("pn.commitments.isoFraction") {
            let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]; return f
        }
    }
    static var isoDay: DateFormatter {
        perThread("pn.commitments.isoDay") {
            let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; f.locale = Locale(identifier: "en_US_POSIX")
            f.timeZone = .autoupdatingCurrent       // follows a time zone change, as a new formatter per call did
            return f
        }
    }
    /// Compiled once; NSRegularExpression is immutable and safe to share between threads.
    static let isoDayPattern = try! NSRegularExpression(pattern: "\\d{4}-\\d{2}-\\d{2}")
    static let dayMonthPattern = try! NSRegularExpression(pattern: "\\b\\d{1,2}[./]\\d{1,2}([./]\\d{2,4})?\\b")
    static func firstMatch(_ rx: NSRegularExpression, in t: String) -> Range<String.Index>? {
        rx.firstMatch(in: t, range: NSRange(t.startIndex..., in: t)).flatMap { Range($0.range, in: t) }
    }

    public static func mark(folder: String, id: String, op: String = "done", source: String = "manual", call: String = "",
                            notionPage: String = "", crmTask: String = "", crmPortal: String = "") {
        var e: [String: Any] = ["op": op, "id": id, "at": nowISO()]
        if op == "done" { e["source"] = source; if !call.isEmpty { e["call"] = (call as NSString).lastPathComponent } }
        if op == "link" { e["notion_page"] = notionPage }
        if op == "crm_link" { e["crm_task"] = crmTask; e["crm_portal"] = crmPortal }
        if op == "unlink" || op == "crm_unlink" { e["reason"] = ["removed", "undo"].contains(source) ? source : "removed" }
        append(folder: folder, [e])
    }

    /// 0.8.7 (E): an edit of an item's text, owner or due date from the call page (op edit, rules/commitments.yaml).
    public static func edit(folder: String, id: String, text: String? = nil, owner: String? = nil, due: String? = nil) {
        var e: [String: Any] = ["op": "edit", "id": id, "at": nowISO()]
        if let text { e["text"] = text }
        if let owner { e["owner"] = owner }
        if let due { e["due"] = due }
        guard e.count > 3 else { return }
        append(folder: folder, [e])
    }

    /// 0.8.7 (E2): the PM adds an item under "+ Add" on the call page (op add, by app; rules/commitments.yaml > call_page).
    /// Returns the new id, or nil for empty text.
    @discardableResult
    public static func add(folder: String, text: String, owner: String = "me", project: String, title: String, call: String,
                           due: String = "", by: String = "app") -> String? {
        let t = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(120))
        guard !t.isEmpty else { return nil }
        let o = owner.trimmingCharacters(in: .whitespaces).isEmpty ? "me" : owner.trimmingCharacters(in: .whitespaces)
        let id = makeID(call: call, owner: o, text: t)
        append(folder: folder, [["op": "add", "id": id, "text": t, "owner": o, "project": project,
                                 "series": seriesKey(project: project, title: title), "call": (call as NSString).lastPathComponent,
                                 "t": "", "created": nowISO(), "due": due, "by": by]])
        return id
    }

    // MARK: 0.13.3 (L5): an old call's tasks (the picture before the register) on the call page

    /// `by` of an item the PM added or touched on the call page. Such items do not stand for the call's own register.
    public static let pageBy = "page"

    /// The register owner of a picture task: "me" for the PM's, else its owner (`them` when the picture names nobody).
    public static func legacyOwner(_ t: CallLists.Task, them: String) -> String {
        if t.mine ?? t.owner.trimmingCharacters(in: .whitespaces).isEmpty { return "me" }
        let o = t.owner.trimmingCharacters(in: .whitespaces)
        return o.isEmpty ? them : o
    }

    /// The id a picture task gets when the call page adopts it (the same id `add` writes).
    public static func legacyID(_ t: CallLists.Task, call: String, them: String) -> String {
        makeID(call: call, owner: legacyOwner(t, them: them), text: String(t.text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(120)))
    }

    /// The picture tasks the call page still shows as they are. None when the call has its own register items (the
    /// engine's or the skill's, anything not added on the call page). Otherwise every picture task the PM has not
    /// touched yet: a touched one (edit, done, owner, due, delete) was adopted into the register and shows from there,
    /// or, dropped, nowhere. `items`: the register items of this call in every status, dropped included.
    public static func legacy(_ tasks: [CallLists.Task], items: [Commitment], call: String, them: String) -> [CallLists.Task] {
        let mine = items.filter { callKey($0.call) == callKey(call) }
        if mine.contains(where: { $0.by != pageBy }) { return [] }
        return tasks.filter { t in
            let id = legacyID(t, call: call, them: them), o = legacyOwner(t, them: them).lowercased()
            return !mine.contains { $0.id == id || ($0.owner.lowercased() == o && similar($0.text, t.text)) }
        }
    }

    /// Adopts a picture task into the register (op add, by page) so an edit, a tick or a drop sticks and the task
    /// never comes back from the notes. Returns the id to send the PM's op to.
    @discardableResult
    public static func adopt(_ t: CallLists.Task, folder: String, project: String, title: String, call: String, them: String) -> String? {
        add(folder: folder, text: t.text, owner: legacyOwner(t, them: them), project: project, title: title, call: call,
            due: t.due, by: pageBy)
    }

    /// A due date from free text: an ISO date, "31.10", "31.10.2026", "10/31", a weekday (English or Ukrainian,
    /// the next one after `from`), "today", "tomorrow". Nil when the text names no date.
    public static func dueDate(_ text: String, from: Date, calendar cal: Calendar = .current) -> Date? {
        let t = text.lowercased().trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty else { return nil }
        let start = cal.startOfDay(for: from)
        if let r = firstMatch(isoDayPattern, in: t) {
            return isoDay.date(from: String(t[r]))
        }
        if let r = firstMatch(dayMonthPattern, in: t) {
            let parts = t[r].split(whereSeparator: { $0 == "." || $0 == "/" }).compactMap { Int($0) }
            let slash = t[r].contains("/")
            var c = cal.dateComponents([.year], from: from)
            c.day = slash ? parts[1] : parts[0]; c.month = slash ? parts[0] : parts[1]
            if parts.count > 2 { c.year = parts[2] < 100 ? 2000 + parts[2] : parts[2] }
            if let d = cal.date(from: c) { return (parts.count < 3 && d < cal.date(byAdding: .month, value: -6, to: start)!) ? cal.date(byAdding: .year, value: 1, to: d) : d }
        }
        if t.contains("today") || t.contains("сьогодні") { return start }
        if t.contains("tomorrow") || t.contains("завтра") { return cal.date(byAdding: .day, value: 1, to: start) }
        let days: [(Int, [String])] = [(2, ["monday", "понеділ"]), (3, ["tuesday", "вівтор"]), (4, ["wednesday", "серед"]),
                                       (5, ["thursday", "четвер"]), (6, ["friday", "п'ятниц", "пʼятниц", "пятниц"]),
                                       (7, ["saturday", "субот"]), (1, ["sunday", "неділ"])]
        for (wd, names) in days where names.contains(where: { t.contains($0) }) {
            var c = DateComponents(); c.weekday = wd
            return cal.nextDate(after: start.addingTimeInterval(-1), matching: c, matchingPolicy: .nextTime)
        }
        return nil
    }

    /// rules/commitments.yaml > order: overdue first, then with a due date (soonest first), then the rest (newest first).
    /// PB-183: the key is worked out once per item (it parses two dates), never inside the comparison.
    public static func sorted(_ items: [Commitment], now: Date = ShotDemo.now) -> [Commitment] {
        let cal = Calendar.current, today = cal.startOfDay(for: now)
        return ordered(items.map { ($0, sortKey($0, now: now, today: today, calendar: cal)) })
    }

    /// Where an item stands in the order: 0 overdue, 1 with a due date, 2 the rest; then the due time (soonest first)
    /// or minus the creation time (newest first). Depends on the day of `now` only.
    public struct SortKey: Equatable {
        public let rank: Int
        public let value: Double
        public init(rank: Int, value: Double) { self.rank = rank; self.value = value }
        public var overdue: Bool { rank == 0 }
    }

    public static func sortKey(_ c: Commitment, now: Date = ShotDemo.now) -> SortKey {
        let cal = Calendar.current
        return sortKey(c, now: now, today: cal.startOfDay(for: now), calendar: cal)
    }

    static func sortKey(_ c: Commitment, now: Date, today: Date, calendar cal: Calendar) -> SortKey {
        let created = c.createdDate
        if let d = dueDate(c.due, from: created ?? now, calendar: cal) { return SortKey(rank: d < today ? 0 : 1, value: d.timeIntervalSince1970) }
        return SortKey(rank: 2, value: -(created?.timeIntervalSince1970 ?? 0))
    }

    /// The keys of a register by item id (made off the main thread by the app, with the register's load).
    public static func sortKeys(_ items: [Commitment], now: Date = ShotDemo.now) -> [String: SortKey] {
        let cal = Calendar.current, today = cal.startOfDay(for: now)
        var out: [String: SortKey] = [:]
        for c in items where out[c.id] == nil { out[c.id] = sortKey(c, now: now, today: today, calendar: cal) }
        return out
    }

    /// Items by their keys; equal keys keep the order they came in (as the 0.29.0 sort did).
    public static func ordered(_ rows: [(Commitment, SortKey)]) -> [Commitment] {
        rows.enumerated().sorted { a, b in
            let x = a.element.1, y = b.element.1
            if x.rank != y.rank { return x.rank < y.rank }
            if x.value != y.value { return x.value < y.value }
            return a.offset < b.offset
        }.map { $0.element.0 }
    }

    public static func isOverdue(_ c: Commitment, now: Date = ShotDemo.now) -> Bool {
        guard let d = dueDate(c.due, from: c.createdDate ?? now) else { return false }
        return d < Calendar.current.startOfDay(for: now)
    }
}
