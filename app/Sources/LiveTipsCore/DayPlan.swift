import Foundation

/// The Day screen (new look): what a day holds and how it is drawn. Pure, so CoreChecks can pin every rule.
/// A day is any date, not the 36 hours Up next reads: the screen asks the calendars for the week it shows.
/// Two calls at the same time are normal (owner): Pacenote never chooses between them, it shows both and remembers
/// which one the PM joins.
public enum DayPlan {
    /// One call on the time line. `id` is one occurrence (the calendar event id holds the start), so a moved meeting
    /// is a new slot and asks again.
    public struct Slot: Equatable {
        public var id: String
        public var start: Date
        public var end: Date
        public init(id: String, start: Date, end: Date) { self.id = id; self.start = start; self.end = end }
        /// Back to back is not an overlap.
        public func overlaps(_ o: Slot) -> Bool { id != o.id && start < o.end && o.start < end }
    }

    // MARK: days

    /// Midnight to midnight in the user's calendar (23 or 25 hours on the days the clock changes).
    public static func bounds(_ day: Date, calendar: Calendar = .current) -> DateInterval {
        let s = calendar.startOfDay(for: day)
        return DateInterval(start: s, end: calendar.date(byAdding: .day, value: 1, to: s) ?? s.addingTimeInterval(86400))
    }

    /// The days of the strip: Monday to Friday of the week of `day`; Saturday and Sunday join when `day` is one of
    /// them or a call is on them.
    public static func strip(_ day: Date, calls: [Slot] = [], calendar: Calendar = .current) -> [Date] {
        let s = calendar.startOfDay(for: day)
        let back = (calendar.component(.weekday, from: s) + 5) % 7          // Monday = 0, whatever the locale starts with
        let all = (0..<7).compactMap { calendar.date(byAdding: .day, value: $0 - back, to: s) }
        return all.enumerated().filter { i, d in
            i < 5 || i == back || !on(d, calls, calendar: calendar).isEmpty
        }.map(\.element)
    }

    /// The calls of a day by start. A call over midnight belongs to the day it starts on.
    public static func on(_ day: Date, _ calls: [Slot], calendar: Calendar = .current) -> [Slot] {
        let b = bounds(day, calendar: calendar)
        return calls.filter { $0.start >= b.start && $0.start < b.end }.sorted { ($0.start, $0.end, $0.id) < ($1.start, $1.end, $1.id) }
    }

    /// The hours the time line shows: 9 to 17, longer when a call starts earlier or ends later.
    public static func hours(_ day: Date, _ calls: [Slot], calendar: Calendar = .current) -> ClosedRange<Int> {
        var lo = 9, hi = 17
        let b = bounds(day, calendar: calendar)
        for c in on(day, calls, calendar: calendar) {
            lo = min(lo, calendar.component(.hour, from: c.start))
            if c.end >= b.end { hi = 24; continue }
            let h = calendar.component(.hour, from: c.end), m = calendar.component(.minute, from: c.end)
            hi = max(hi, m > 0 ? h + 1 : h)
        }
        return lo...hi
    }

    // MARK: side by side

    /// Where a call stands when several overlap: its column and how many columns its group has.
    public struct Lane: Equatable {
        public var column: Int, columns: Int
        public init(column: Int, columns: Int) { self.column = column; self.columns = columns }
    }

    /// Calls that touch each other, also through a third one, share one set of columns, so blocks never cover each other.
    public static func lanes(_ calls: [Slot]) -> [String: Lane] {
        var out: [String: Lane] = [:]
        var group: [(id: String, column: Int)] = [], ends: [Date] = [], until = Date.distantPast
        func close() {
            for g in group { out[g.id] = Lane(column: g.column, columns: ends.count) }
            group = []; ends = []
        }
        for c in calls.sorted(by: { ($0.start, $1.end, $0.id) < ($1.start, $0.end, $1.id) }) {
            if c.start >= until { close() }
            if let i = ends.firstIndex(where: { $0 <= c.start }) { ends[i] = c.end; group.append((c.id, i)) }
            else { ends.append(c.end); group.append((c.id, ends.count - 1)) }
            until = max(until, c.end)
        }
        close()
        return out
    }

    // MARK: which one are you joining

    /// The calls the PM chose where several overlap: event id to the start of that call. Kept in a file of its own.
    public struct Choices: Codable, Equatable {
        public private(set) var joined: [String: Date]
        public init(joined: [String: Date] = [:]) { self.joined = joined }

        /// Joining a call takes back the choice of any call at the same time (Swap).
        public mutating func join(_ c: Slot, among calls: [Slot]) {
            for o in calls where o.overlaps(c) { joined[o.id] = nil }
            joined[c.id] = c.start
        }
        /// Choices older than `days` go, so the file stays small.
        public mutating func prune(now: Date, days: Int = 30) {
            let edge = now.addingTimeInterval(-Double(days) * 86400)
            joined = joined.filter { $0.value >= edge }
        }
    }

    public enum Standing: Equatable {
        case alone              // nothing at the same time, or what was there is not joined
        case ask([String])      // the calls at the same time, by start: the screen asks
        case joined([String])   // chosen; the others stay as a row to swap to
        case left(String)       // the PM joins another call at this time
    }

    /// How a call stands against the others at the same time. A call left for another one does not compete any more:
    /// with A chosen over B, a call C that overlaps only B is alone.
    public static func standing(_ c: Slot, among calls: [Slot], choices: Choices) -> Standing {
        let rivals = calls.filter { $0.overlaps(c) }.sorted { ($0.start, $0.id) < ($1.start, $1.id) }
        guard !rivals.isEmpty else { return .alone }
        if choices.joined[c.id] != nil { return .joined(rivals.map(\.id)) }
        if let j = rivals.first(where: { choices.joined[$0.id] != nil }) { return .left(j.id) }
        let open = rivals.filter { r in !calls.contains { $0.overlaps(r) && choices.joined[$0.id] != nil } }
        return open.isEmpty ? .alone : .ask(open.map(\.id))
    }

    // MARK: what was recorded

    /// A recorded call as the day needs it: `title` is the slug both sides use.
    public struct Recording: Equatable {
        public var file: String, title: String, start: Date
        public init(file: String, title: String, start: Date) { self.file = file; self.title = title; self.start = start }
    }

    /// Which recording belongs to which call of the day: the same title started from half an hour before the call to its
    /// end; or, for a renamed call, a start from 10 minutes before to the end when only one call was on at that moment.
    /// With two calls at that time and another title Pacenote does not guess: the recording stays a call of its own.
    /// One recording per call (the nearest start), one call per recording.
    public static func recordings(_ recs: [Recording], of calls: [(slot: Slot, title: String)]) -> [String: String] {
        var out: [String: String] = [:], used = Set<String>()
        func take(_ pairs: [(id: String, file: String, gap: TimeInterval)]) {
            for p in pairs.sorted(by: { ($0.gap, $0.id, $0.file) < ($1.gap, $1.id, $1.file) }) where out[p.id] == nil && !used.contains(p.file) {
                out[p.id] = p.file; used.insert(p.file)
            }
        }
        func gap(_ r: Recording, _ s: Slot) -> TimeInterval { abs(r.start.timeIntervalSince(s.start)) }
        take(recs.flatMap { r in
            calls.filter { !r.title.isEmpty && $0.title == r.title && r.start >= $0.slot.start.addingTimeInterval(-1800) && r.start < $0.slot.end }
                .map { ($0.slot.id, r.file, gap(r, $0.slot)) }
        })
        take(recs.filter { !used.contains($0.file) }.compactMap { r in
            let on = calls.filter { r.start >= $0.slot.start.addingTimeInterval(-600) && r.start < $0.slot.end }
            return on.count == 1 ? (on[0].slot.id, r.file, gap(r, on[0].slot)) : nil
        })
        return out
    }

    /// The call the screen opens on: the next one, counted as next until 5 minutes after its start (the same rule as Up
    /// next), else one still going; nil when the day is over. A call left for another one is never opened by itself.
    public static func opening(_ calls: [Slot], choices: Choices, now: Date) -> String? {
        let open = calls.filter { c in
            if case .left = standing(c, among: calls, choices: choices) { return false }
            return c.end > now
        }.sorted { ($0.start, $0.id) < ($1.start, $1.id) }
        return (open.first { $0.start > now.addingTimeInterval(-300) } ?? open.last)?.id
    }
}

/// The colour of a project on the Day screen. Every project gets a slot of the palette once and keeps it: a project
/// added later never recolours the others.
public struct ProjectColours: Codable, Equatable {
    public static let count = 8
    public private(set) var slots: [String: Int]
    public init(slots: [String: Int] = [:]) { self.slots = slots.filter { (0..<Self.count).contains($0.value) } }

    /// The project's slot; nil for a call without a project (drawn in grey).
    public func slot(_ project: String?) -> Int? { project.flatMap { slots[$0] } }

    /// Gives every new project the least used colour, the first of the palette when equal. True when something changed.
    @discardableResult public mutating func assign(_ projects: [String]) -> Bool {
        var changed = false
        for p in projects where !p.isEmpty && slots[p] == nil {
            var used = [Int](repeating: 0, count: Self.count)
            for s in slots.values { used[s] += 1 }
            slots[p] = used.indices.min { (used[$0], $0) < (used[$1], $1) }
            changed = true
        }
        return changed
    }

    /// The PM's own choice (a colour out of the palette is ignored).
    public mutating func set(_ project: String, to slot: Int) {
        if !project.isEmpty, (0..<Self.count).contains(slot) { slots[project] = slot }
    }

    private enum CodingKeys: String, CodingKey { case slots }
    public init(from d: Decoder) throws {
        self.init(slots: try d.container(keyedBy: CodingKeys.self).decodeIfPresent([String: Int].self, forKey: .slots) ?? [:])
    }
}

/// The call's context in Daybook: the people have their own place on the screen, so the line "Participants: ..." is kept
/// in the context (the speakers offered on the call come from it) and is not shown in the field "What matters today?".
public enum DayContext {
    private static func isPeople(_ line: String) -> Bool {
        line.trimmingCharacters(in: .whitespaces).range(of: "^(учасники|participants|attendees)\\s*:", options: [.regularExpression, .caseInsensitive]) != nil
    }

    public static func shown(_ context: String) -> String {
        context.components(separatedBy: "\n").filter { !isPeople($0) }.joined(separator: "\n")
    }

    /// What was typed, with the line of people of the old context after it; a line of people typed by hand wins.
    public static func stored(_ typed: String, over old: String) -> String {
        guard !typed.components(separatedBy: "\n").contains(where: isPeople),
              let line = old.components(separatedBy: "\n").first(where: isPeople) else { return typed }
        return typed + "\n" + line
    }
}
