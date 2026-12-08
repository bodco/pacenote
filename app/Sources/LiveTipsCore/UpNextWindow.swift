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

    /// PB-197: after the end, a call that has no recording waits in the list only this long (a late start still counts).
    public static let graceHours = 2

    /// PB-197: the one rule for a scheduled call in the waiting list (Up next and Missed on Home). A call inside its
    /// window stays; a call with a recording stays (it waits for processing, until the stale limit); a call without a
    /// recording leaves the list `graceHours` after its end.
    public static func staysInWaitingList(start: Date, calendarEnd: Date?, hasRecording: Bool, now: Date) -> Bool {
        if !isMissed(start: start, calendarEnd: calendarEnd, now: now) { return true }
        if hasRecording { return !isStale(start: start, calendarEnd: calendarEnd, now: now) }
        return now < end(start: start, calendarEnd: calendarEnd).addingTimeInterval(TimeInterval(graceHours * 3600))
    }

    /// The "Preparation failed" reason as shown on a call's card: one line, at most 160 characters, long token-like
    /// runs (a key or a fragment of one) replaced by "...". Nil when nothing is left.
    public static func safeReason(_ s: String?) -> String? {
        guard var t = s?.split(whereSeparator: \.isNewline).joined(separator: " ").trimmingCharacters(in: .whitespaces), !t.isEmpty else { return nil }
        t = t.replacingOccurrences(of: "[A-Za-z0-9_\\-]{20,}", with: "...", options: .regularExpression)
        t = String(t.prefix(160)).trimmingCharacters(in: CharacterSet(charactersIn: ". ").union(.whitespaces))
        return t.isEmpty ? nil : t
    }
}
