import Foundation

/// One occurrence of a calendar meeting as the package sees it. `id` is in the format of the meeting call lock
/// (`CallCalendarEventID`), so the same meeting has the same id in Pacenote and in a host app and both lock it.
public struct CallCalendarEvent: Equatable, Sendable {
    public var id: String
    public var title: String
    public var start: Date
    public var end: Date
    /// the meeting link (Meet, Zoom, Teams), nil when the invitation has none
    public var meetingLink: URL?
    /// the other people's names, as the calendar gives them
    public var attendees: [String]

    public init(id: String, title: String, start: Date, end: Date, meetingLink: URL? = nil, attendees: [String] = []) {
        self.id = id
        self.title = title
        self.start = start
        self.end = end
        self.meetingLink = meetingLink
        self.attendees = attendees
    }
}

/// The calendar a host app reads. The host decides where events come from (the Mac calendar, Google directly); it
/// gives every event an id made with `CallCalendarEventID`, so a meeting both apps show is one meeting.
public protocol CallCalendarSource: AnyObject {
    /// The events that overlap `start..<end`, in any order.
    func events(from start: Date, to end: Date) -> [CallCalendarEvent]
}

/// The calendar event ids Pacenote gives one occurrence of a meeting. A host app must use the same ids.
public enum CallCalendarEventID {
    /// A Mac calendar event: its event identifier and its start in whole seconds (`MeetingCallLock.calendarEventID`).
    public static func mac(eventIdentifier: String, start: Date) -> String {
        MeetingCallLock.calendarEventID(eventIdentifier: eventIdentifier, start: start)
    }

    /// An event read from Google directly: "g:" + the Google event id + "@" + the start in whole seconds.
    public static func google(eventID: String, start: Date) -> String {
        googlePrefix + eventID + "@" + String(Int(start.timeIntervalSince1970))
    }

    public static let googlePrefix = "g:"

    /// The event was read from Google directly (its id has the Google prefix).
    public static func isGoogle(_ id: String) -> Bool { id.hasPrefix(googlePrefix) }
}

/// The calendar of one day.
public enum CallCalendarDay {
    /// The events of the day `day` falls in (in `calendar`'s time zone) from `source`: the ones that overlap the day,
    /// sorted by start (then title), without an event whose id is not a meeting key or that ends before it starts, and
    /// without a second event with the same id.
    public static func events(on day: Date, from source: CallCalendarSource?, calendar: Calendar = .current) -> [CallCalendarEvent] {
        guard let source else { return [] }
        let from = calendar.startOfDay(for: day)
        guard let to = calendar.date(byAdding: .day, value: 1, to: from) else { return [] }
        var seen = Set<String>()
        return source.events(from: from, to: to)
            .filter { MeetingCallLock.key(calendarEventID: $0.id) != nil && $0.end >= $0.start && $0.start < to && ($0.end > from || $0.start >= from) }
            .sorted { ($0.start, $0.title) < ($1.start, $1.title) }
            .filter { seen.insert($0.id).inserted }
    }
}
