import Foundation

/// The team's calls by day, week and month (style Daybook, Calls > Team). Pure, so CoreChecks can pin every rule: which
/// dates a span covers, how a shared calendar event and the call recorded from it become one entry, who is shown.
/// Nothing here is stored: the team's calls live in memory only (D47.9).
public enum TeamBoard {
    public enum Span: String, CaseIterable, Identifiable { case day, week, month; public var id: String { rawValue } }

    // MARK: dates

    /// The dates a span covers: a day, Monday to Monday, the first of the month to the first of the next one.
    public static func range(_ s: Span, _ day: Date, calendar: Calendar = .current) -> DateInterval {
        switch s {
        case .day: return DayPlan.bounds(day, calendar: calendar)
        case .week:
            let from = monday(day, calendar: calendar)
            return DateInterval(start: from, end: calendar.date(byAdding: .day, value: 7, to: from) ?? from.addingTimeInterval(7 * 86400))
        case .month:
            let from = calendar.date(from: calendar.dateComponents([.era, .year, .month], from: day)) ?? calendar.startOfDay(for: day)
            return DateInterval(start: from, end: calendar.date(byAdding: .month, value: 1, to: from) ?? from.addingTimeInterval(31 * 86400))
        }
    }

    /// Monday = 0, whatever day the locale starts the week with.
    static func weekday(_ d: Date, _ calendar: Calendar) -> Int { (calendar.component(.weekday, from: d) + 5) % 7 }

    static func monday(_ d: Date, calendar: Calendar) -> Date {
        let s = calendar.startOfDay(for: d)
        return calendar.date(byAdding: .day, value: -weekday(s, calendar), to: s) ?? s
    }

    /// Previous and next: a day, a week or a month away. A month is counted from its first day, so 31 January goes to
    /// February and not over it.
    public static func move(_ s: Span, _ day: Date, by n: Int, calendar: Calendar = .current) -> Date {
        switch s {
        case .day: return calendar.date(byAdding: .day, value: n, to: calendar.startOfDay(for: day)) ?? day
        case .week: return calendar.date(byAdding: .day, value: 7 * n, to: calendar.startOfDay(for: day)) ?? day
        case .month: return calendar.date(byAdding: .month, value: n, to: range(.month, day, calendar: calendar).start) ?? day
        }
    }

    /// The columns of a week: Monday to Friday; Saturday or Sunday only when a call is on it.
    public static func weekDays(_ day: Date, _ entries: [Entry], calendar: Calendar = .current) -> [Date] {
        let from = monday(day, calendar: calendar)
        return (0..<7).compactMap { calendar.date(byAdding: .day, value: $0, to: from) }.enumerated()
            .filter { $0.offset < 5 || !on($0.element, entries, calendar: calendar).isEmpty }.map(\.element)
    }

    /// The month as rows of weeks. nil is a day of another month; the weekend columns are there only when a call is on a
    /// weekend of this month; a row without a day of this month is left out.
    public static func monthRows(_ day: Date, _ entries: [Entry], calendar: Calendar = .current) -> [[Date?]] {
        let r = range(.month, day, calendar: calendar)
        let busy = Set(entries.filter { $0.start >= r.start && $0.start < r.end }.map { weekday($0.start, calendar) })
        let columns = (0..<7).filter { $0 < 5 || busy.contains($0) }
        var out: [[Date?]] = [], from = monday(r.start, calendar: calendar)
        while from < r.end {
            let row = columns.map { i -> Date? in
                calendar.date(byAdding: .day, value: i, to: from).flatMap { $0 >= r.start && $0 < r.end ? $0 : nil }
            }
            if row.contains(where: { $0 != nil }) { out.append(row) }
            guard let next = calendar.date(byAdding: .day, value: 7, to: from), next > from else { break }
            from = next
        }
        return out
    }

    // MARK: entries

    /// One call of a colleague: recorded (it has a page) or only in the calendar they share.
    public struct Entry: Identifiable, Equatable {
        public var id: String
        /// The call on the server; nil for a calendar event.
        public var callID: String?
        public var orgID: String
        public var ownerID: String
        public var ownerName: String
        /// "" for someone's private call and for a call without a name.
        public var title: String
        public var start: Date
        public var end: Date
        public var isPrivate = false
        public var projectID = ""
        public var projectName = ""
        public var hasNotes = false
        public var attendees = 0
        public var link: URL?
        /// Opened to me by name, not through my team.
        public var granted = false
        public var comments = 0
        public init(id: String, callID: String?, orgID: String, ownerID: String, ownerName: String, title: String, start: Date, end: Date) {
            self.id = id; self.callID = callID; self.orgID = orgID; self.ownerID = ownerID; self.ownerName = ownerName
            self.title = title; self.start = start; self.end = end
        }
        public var slot: DayPlan.Slot { .init(id: id, start: start, end: end) }
    }

    private static func words(_ s: String) -> String { s.lowercased().filter { $0.isLetter || $0.isNumber } }

    /// The calls and the shared calendar as one list by start. My own calls are not the team's. A call that came both
    /// ways (through the team and by name) is there once, as the team's. An event is left out when its person's call was
    /// recorded from it (the rule of the own day, DayPlan.recordings); a private call never takes the event's name.
    public static func merge(org: String, calls: [TeamCalls.Item], granted: [TeamCalls.Item] = [], events: [TeamCalendar.Shared], me: String) -> [Entry] {
        merge([Answers(org: org, calls: calls, granted: granted, events: events)], me: me)
    }

    /// What one organization answered for a span.
    public struct Answers {
        public var org: String
        public var calls: [TeamCalls.Item]
        public var granted: [TeamCalls.Item]
        public var events: [TeamCalendar.Shared]
        public init(org: String, calls: [TeamCalls.Item], granted: [TeamCalls.Item] = [], events: [TeamCalendar.Shared] = []) {
            self.org = org; self.calls = calls; self.granted = granted; self.events = events
        }
    }

    /// Several organizations as one list. Who shares a calendar with two of them has each event once, and a call recorded
    /// in one takes the place of the event that the other one shows.
    public static func merge(_ all: [Answers], me: String) -> [Entry] {
        var out: [Entry] = [], seen = Set<String>()
        for (org, items, byName) in all.map({ ($0.org, $0.calls, false) }) + all.map({ ($0.org, $0.granted, true) }) {
            for i in items where !TeamCalendar.isMine(i.ownerID, me: me) && !seen.contains(i.id) {
                guard let s = i.start else { continue }
                seen.insert(i.id)
                var e = Entry(id: "c:" + i.id, callID: i.id, orgID: org, ownerID: i.ownerID, ownerName: i.ownerName, title: i.title ?? "",
                              start: s, end: s.addingTimeInterval(Double(max(60, i.durationS))))
                e.isPrivate = i.isPrivate; e.projectID = i.projectID; e.projectName = i.projectName; e.hasNotes = i.hasSummary
                e.granted = byName; e.comments = i.comments
                out.append(e)
            }
        }
        var shown = Set<String>()
        let theirs = all.flatMap { a in a.events.map { (org: a.org, event: $0) } }.enumerated().filter { x in
            let e = x.element.event
            guard !TeamCalendar.isMine(e.ownerID, me: me) else { return false }
            return all.count < 2 || shown.insert("\(e.ownerID)|\(e.start.timeIntervalSince1970)|\(e.end.timeIntervalSince1970)|\(e.title)").inserted
        }
        for (owner, evs) in Dictionary(grouping: theirs, by: \.element.event.ownerID) {
            let recs = out.filter { $0.ownerID == owner && $0.callID != nil }.map { DayPlan.Recording(file: $0.id, title: words($0.title), start: $0.start) }
            let taken = DayPlan.recordings(recs, of: evs.map { (.init(id: "e:\($0.offset)", start: $0.element.event.start, end: $0.element.event.end), words($0.element.event.title)) })
            for (n, y) in evs where taken["e:\(n)"] == nil {
                let x = y.event
                var e = Entry(id: "e:\(n):" + x.id, callID: nil, orgID: y.org, ownerID: owner, ownerName: x.ownerName, title: x.title,
                              start: x.start, end: max(x.end, x.start.addingTimeInterval(60)))
                e.attendees = x.attendees; e.link = x.link
                out.append(e)
            }
        }
        return out.sorted { ($0.start, $0.ownerID, $0.id) < ($1.start, $1.ownerID, $1.id) }
    }

    /// The entries of a day by start. One over midnight belongs to the day it starts on.
    public static func on(_ day: Date, _ entries: [Entry], calendar: Calendar = .current) -> [Entry] {
        let b = DayPlan.bounds(day, calendar: calendar)
        return entries.filter { $0.start >= b.start && $0.start < b.end }
    }

    // MARK: people

    public struct Person: Identifiable, Equatable {
        public var id: String
        public var name: String
        public init(id: String, name: String) { self.id = id; self.name = name }
    }

    /// Whom the filter offers: the people the server lists, and whoever has a call here and is not on that list, by name.
    public static func people(_ list: [TeamCalls.Person], _ entries: [Entry], me: String) -> [Person] {
        var seen = Set<String>()
        var out = list.filter { !TeamCalendar.isMine($0.id, me: me) && seen.insert($0.id).inserted }.map { Person(id: $0.id, name: $0.label) }
        for e in entries where !e.ownerID.isEmpty && seen.insert(e.ownerID).inserted { out.append(Person(id: e.ownerID, name: e.ownerName)) }
        return out.sorted { a, b in
            let c = a.name.localizedCaseInsensitiveCompare(b.name)
            return c == .orderedSame ? a.id < b.id : c == .orderedAscending
        }
    }

    /// A click on a person: chosen, or not any more. Nobody chosen means everyone.
    public static func toggled(_ picked: Set<String>, _ id: String) -> Set<String> { picked.symmetricDifference([id]) }

    /// The choice as it works now: someone who is not on the list any more does not leave the screen empty.
    public static func picked(_ p: Set<String>, among people: [Person]) -> Set<String> { p.intersection(people.map(\.id)) }

    public static func filter(_ entries: [Entry], _ picked: Set<String>) -> [Entry] {
        picked.isEmpty ? entries : entries.filter { picked.contains($0.ownerID) }
    }

    /// What a button calls a person: the first name; with a letter of the last name when two share it; the whole name
    /// when that is not enough. An address without a name is shown up to its @.
    public static func shortNames(_ people: [Person]) -> [String: String] {
        func parts(_ p: Person) -> [String] {
            let n = p.name.contains(" ") ? p.name : String(p.name.prefix { $0 != "@" })
            return n.split(separator: " ").map(String.init)
        }
        func first(_ p: Person) -> String { parts(p).first ?? p.name }
        func longer(_ p: Person) -> String {
            let w = parts(p)
            return w.count > 1 ? first(p) + " " + w[w.count - 1].prefix(1) + "." : first(p)
        }
        let one = Dictionary(grouping: people) { first($0).lowercased() }, two = Dictionary(grouping: people) { longer($0).lowercased() }
        return Dictionary(people.map { p in
            (p.id, one[first(p).lowercased()]!.count == 1 ? first(p) : two[longer(p).lowercased()]!.count == 1 ? longer(p) : p.name)
        }, uniquingKeysWith: { a, _ in a })
    }

    /// Who had calls and how many, the busiest first.
    public static func tally(_ entries: [Entry]) -> [(person: Person, n: Int)] {
        Dictionary(grouping: entries, by: \.ownerID).map { (Person(id: $0.key, name: $0.value[0].ownerName), $0.value.count) }
            .sorted { ($1.n, $0.person.name, $0.person.id) < ($0.n, $1.person.name, $1.person.id) }
    }

    // MARK: loading

    /// Whose team is shown: the organization chosen in the side menu; with "All organizations", or a choice that is not
    /// mine any more, every one with a team side. Empty: the chosen one has none.
    public static func orgs(chosen: String, mine: [String], team: [String]) -> [String] {
        mine.contains(chosen) ? team.filter { $0 == chosen } : team
    }

    /// What to say when not every organization answered: the words alone when all say the same, else each with its name.
    public static func problem(_ failed: [(org: String, text: String)], asked: Int) -> String? {
        guard let first = failed.first else { return nil }
        if failed.count == asked, failed.allSatisfy({ $0.text == first.text }) { return first.text }
        return failed.map { $0.org.isEmpty ? $0.text : $0.org + ": " + $0.text }.joined(separator: "\n")
    }

    /// The pages (of 100 calls) one span follows. With more the screen says so, and choosing people asks the server for theirs.
    public static let maxPages = 10

    /// What to ask a server for that refuses a longer calendar: the hours Home asks for, where they are in the span.
    public static func nearCalendar(_ r: DateInterval, now: Date) -> DateInterval? {
        guard let x = r.intersection(with: DateInterval(start: now.addingTimeInterval(-3 * 3600), end: now.addingTimeInterval(36 * 3600))), x.duration > 0 else { return nil }
        return x == r ? nil : x
    }

    /// "one", "few" or "many" for a number of calls (English has no "few" of its own, its text is the same as "many").
    public static func plural(_ n: Int, lang: String) -> String {
        guard lang == "uk" else { return n == 1 ? "one" : "many" }
        let d = n % 10, h = n % 100
        if d == 1 && h != 11 { return "one" }
        return (2...4).contains(d) && !(12...14).contains(h) ? "few" : "many"
    }
}
