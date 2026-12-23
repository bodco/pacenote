import Foundation

/// Which Google Meet conference is this call's (rules/google.yaml > meet.find). With the meeting code the conference of
/// that code; without it only one that can be no other meeting. Anything else is a question to the PM, never a guess:
/// the record names the voices of the call.
public enum MeetPick {
    /// Without a code the conference has to start this close to the call.
    public static let maxShift: TimeInterval = 600

    public struct Conference: Equatable {
        public var name: String          // conferenceRecords/<id>, the same in every account that sees it
        public var start: Date
        public var end: Date?            // nil while it still runs
        public var accounts: [String]    // the connected accounts that can read it
        public init(name: String, start: Date, end: Date?, accounts: [String]) { self.name = name; self.start = start; self.end = end; self.accounts = accounts }
    }

    public enum Choice: Equatable { case none, one(Conference), ask([Conference]) }

    /// One account's conferenceRecords.list items.
    public static func conferences(_ items: [[String: Any]], account: String) -> [Conference] {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let g = ISO8601DateFormatter()
        func d(_ v: Any?) -> Date? { (v as? String).flatMap { f.date(from: $0) ?? g.date(from: $0) } }
        return items.compactMap { o in
            guard let n = o["name"] as? String, let s = d(o["startTime"]) else { return nil }
            return Conference(name: n, start: s, end: d(o["endTime"]), accounts: [account])
        }
    }

    /// The same conference seen by two accounts is one.
    public static func merged(_ all: [Conference]) -> [Conference] {
        var out: [Conference] = []
        for c in all {
            if let i = out.firstIndex(where: { $0.name == c.name }) { out[i].accounts += c.accounts.filter { !out[i].accounts.contains($0) } } else { out.append(c) }
        }
        return out
    }

    /// `found`: every conference of the time window. `complete`: false when an account could not be read, so another
    /// conference may exist: without a code that is a question too.
    public static func choose(_ found: [Conference], byCode: Bool, start: Date, end: Date, complete: Bool = true) -> Choice {
        let near = merged(found).sorted { abs($0.start.timeIntervalSince(start)) < abs($1.start.timeIntervalSince(start)) }
        guard let first = near.first else { return .none }
        if byCode { return .one(first) }
        let fits = abs(first.start.timeIntervalSince(start)) <= maxShift && first.start < end && (first.end ?? .distantFuture) > start
        return near.count == 1 && fits && complete ? .one(first) : .ask(near)
    }

    public struct Event: Equatable {
        public var title: String; public var start: Date; public var end: Date; public var code: String?
        public init(title: String, start: Date, end: Date, code: String?) { self.title = title; self.start = start; self.end = end; self.code = code }
    }

    /// The meeting code of a call that has none kept, from the calendar of its day: events that start within 30 minutes
    /// of the call and overlap it. The one with the call's title wins; without such a title only when the one event
    /// there is a Meet. nil when it is not clear.
    public static func code(_ events: [Event], title: String, start: Date, end: Date) -> String? {
        let near = events.filter { abs($0.start.timeIntervalSince(start)) < 1800 && $0.start < end && $0.end > start }
        let same = near.filter { !MeetSpeakers.normal(title).isEmpty && MeetSpeakers.normal($0.title) == MeetSpeakers.normal(title) }
        let codes = Set((same.isEmpty ? near : same).map { $0.code ?? "" })
        guard codes.count == 1, let c = codes.first, !c.isEmpty else { return nil }
        return c
    }

    /// "10:02-10:41 · Mike Brown, Emily Clark +2": one answer of the question.
    public static func label(_ c: Conference, people: [String], timeZone: TimeZone = .current) -> String {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "HH:mm"; f.timeZone = timeZone
        let time = f.string(from: c.start) + (c.end.map { "-" + f.string(from: $0) } ?? "")
        let who = people.prefix(4).joined(separator: ", ") + (people.count > 4 ? " +\(people.count - 4)" : "")
        return who.isEmpty ? time : time + " · " + who
    }
}
