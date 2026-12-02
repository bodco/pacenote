import Foundation

/// PB-163: when a scheduled call that was never started stops being "Up next". "Now" means the call is inside its
/// time window; at the calendar end time the call is missed: it leaves the Up next list and waits in Recent calls.
public enum UpNextWindow {
    /// A call without a known end (set up by hand, or saved before the end was stored) is taken as this long.
    public static let fallbackMinutes = 60
    /// A missed call stays in Recent calls for this many days, then it goes quietly.
    public static let missedKeepDays = 14

    /// The end of the window: the calendar end when it is after the start, else the start plus the fallback.
    public static func end(start: Date, calendarEnd: Date?) -> Date {
        if let e = calendarEnd, e > start { return e }
        return start.addingTimeInterval(TimeInterval(fallbackMinutes * 60))
    }

    /// True when the window is over and the call was never started.
    public static func isMissed(start: Date, calendarEnd: Date?, now: Date) -> Bool {
        end(start: start, calendarEnd: calendarEnd) <= now
    }

    /// True when a missed call is old enough to be dropped.
    public static func isStale(start: Date, calendarEnd: Date?, now: Date) -> Bool {
        end(start: start, calendarEnd: calendarEnd).addingTimeInterval(TimeInterval(missedKeepDays * 86400)) <= now
    }
}
