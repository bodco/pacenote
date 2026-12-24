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

/// The colour of a project on the Day screen. Every project gets a colour once and keeps it: a project added later never
/// recolours the others. One exception: when the PM gives a project the automatic colour of another one, that other one
/// moves to a free colour, if there is one. PB-373 (owner 2026-12-24): the PM can choose the colour of a project; a choice is kept apart from the
/// automatic ones and nothing but the PM changes it. Slots 4 and 6 (the second blue and the second green) are never given
/// automatically and never offered; an old file may still hold them until it is folded.
public struct ProjectColours: Codable, Equatable {
    public static let count = 8
    /// The slots given automatically and offered, in this order: blue, green, terracotta, plum, mustard, brown. The same list
    /// is PNProjectPalette.automatic (generated from design/themes/themes.daybook.js; a check compares them).
    public static let automatic = [0, 1, 2, 3, 5, 7]
    /// 2: one key per project, no automatic slot 4 or 6 (PB-373). A file without a version is 1.
    public static let currentVersion = 2
    /// The automatic colours, by project key.
    public private(set) var slots: [String: Int]
    /// The PM's own choices, by project key.
    public private(set) var chosen: [String: Int]
    public private(set) var version: Int
    public init(slots: [String: Int] = [:], chosen: [String: Int] = [:], version: Int = ProjectColours.currentVersion) {
        self.slots = slots.filter { (0..<Self.count).contains($0.value) }
        self.chosen = chosen.filter { (0..<Self.count).contains($0.value) }
        self.version = version
    }

    /// The project's slot (the PM's choice first); nil for a call without a project (drawn in grey).
    public func slot(_ project: String?) -> Int? { project.flatMap { chosen[$0] ?? slots[$0] } }

    /// True when the PM chose this project's colour (false = Automatic).
    public func isChosen(_ project: String?) -> Bool { project.map { chosen[$0] != nil } ?? false }

    /// Gives every new project the least used automatic colour, the first of the order when equal. True when something changed.
    @discardableResult public mutating func assign(_ projects: [String]) -> Bool {
        var changed = false
        for p in projects where !p.isEmpty && slots[p] == nil && chosen[p] == nil {
            slots[p] = leastUsed()
            changed = true
        }
        return changed
    }

    private func leastUsed(excluding skip: Set<String> = []) -> Int {
        var used: [Int: Int] = [:]
        for k in Set(slots.keys).union(chosen.keys) where !skip.contains(k) {
            if let s = chosen[k] ?? slots[k] { used[s, default: 0] += 1 }
        }
        return Self.automatic.min { (used[$0] ?? 0, $0) < (used[$1] ?? 0, $1) } ?? 0
    }

    /// The PM's own choice; nil = Automatic (the choice goes, the project takes a colour again). A colour that is not offered
    /// is ignored.
    public mutating func set(_ project: String, to slot: Int?) {
        guard !project.isEmpty else { return }
        guard let slot else { chosen[project] = nil; slots[project] = nil; assign([project]); return }
        guard Self.automatic.contains(slot) else { return }
        chosen[project] = slot
        for k in slots.keys.sorted() where k != project && chosen[k] == nil && slots[k] == slot {
            let used = Set(Set(slots.keys).union(chosen.keys).compactMap { self.slot($0) })
            guard let free = Self.automatic.first(where: { !used.contains($0) }) else { break }
            slots[k] = free
        }
    }

    /// One key per project (PB-373): the project's key as the colours keep it. "project:<slug>" for a project of the registry
    /// (found by its name or its slug), "workspace:<name>", else "name:<folded name>"; nil for no project. What is written
    /// exactly wins (slug, project, workspace), then a project or a workspace without case, spaces and dashes; so a
    /// workspace "Orbit" is not taken for a project "orbit-", and a known name costs no folding.
    public static func key(_ raw: String, projects: [(slug: String, name: String)], workspaces: [String]) -> String? {
        if projects.contains(where: { $0.slug == raw }) { return key(ofProjectKey: raw) }
        if let p = projects.first(where: { $0.name == raw }) { return key(ofProjectKey: p.slug) }
        if workspaces.contains(raw) { return "workspace:" + raw }
        return key(ofProjectKey: ProjectKey.key(raw, projects: projects, workspaces: workspaces))
    }

    /// The same for a key of ProjectKey (a slug, "workspace:<name>" or "other:<folded name>"; "" = no project).
    public static func key(ofProjectKey k: String) -> String? {
        if k.isEmpty { return nil }
        if k.hasPrefix("workspace:") { return k }
        if k.hasPrefix("other:") { return "name:" + String(k.dropFirst(6)) }
        return "project:" + k
    }

    /// An old key as it is written now: "name:<name or slug>" of a project the registry knows becomes "project:<slug>".
    public static func canonical(_ key: String, projects: [(slug: String, name: String)], workspaces: [String]) -> String {
        guard key.hasPrefix("name:") else { return key }
        return Self.key(String(key.dropFirst(5)), projects: projects, workspaces: workspaces) ?? key
    }

    /// Folds an old file once: keys that mean one project become one, a project on slot 4 or 6 takes a free automatic colour
    /// (the freed colours are given out again). The PM's choices keep their colours. Done in sorted order, so it gives the same
    /// answer every time, and again on the folded file it changes nothing (a key the registry does not know stays as it is, so
    /// a registry that was not loaded yet loses nothing). True when something changed.
    @discardableResult public mutating func fold(canonical canon: (String) -> String) -> Bool {
        let before = self
        func merge(_ m: [String: Int]) -> [String: Int] {
            var out: [String: Int] = [:]
            for k in m.keys.sorted() {
                let c = canon(k)
                if out[c] == nil || k == c { out[c] = m[k] }
            }
            return out
        }
        slots = merge(slots); chosen = merge(chosen)
        for k in slots.keys where chosen[k] != nil { slots[k] = nil }
        let freed = slots.filter { !Self.automatic.contains($0.value) }.keys.sorted()
        for k in freed { slots[k] = nil }
        for k in freed where chosen[k] == nil { slots[k] = leastUsed() }
        version = Self.currentVersion
        return self != before
    }

    private enum CodingKeys: String, CodingKey { case slots, chosen, version }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        self.init(slots: try c.decodeIfPresent([String: Int].self, forKey: .slots) ?? [:],
                  chosen: try c.decodeIfPresent([String: Int].self, forKey: .chosen) ?? [:],
                  version: try c.decodeIfPresent(Int.self, forKey: .version) ?? 1)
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
