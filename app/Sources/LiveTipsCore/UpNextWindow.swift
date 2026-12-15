import Foundation

/// PB-163: when a scheduled call that was never started stops being "Up next". "Now" means the call is inside its
/// time window; at the calendar end time the call is missed: it leaves the Up next list and waits in Recent calls.
public enum UpNextWindow {
    /// A call without a known end (set up by hand, or saved before the end was stored) is taken as this long.
    public static let fallbackMinutes = 60
    /// PB-163 limit for a missed call; PB-197 (`place`) drops one without a recording much sooner, after `graceHours`.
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

    /// PB-197: after the end, a call that has no recording shows as missed only this long (a late start still counts).
    public static let graceHours = 2
    /// A recording of the call takes over from its Up next entry this long after the start.
    public static let recordingTakesOverMinutes = 30

    /// PB-197: where a scheduled call shows on Home.
    public enum Place: Equatable {
        /// Up next or Now: the call is inside its window.
        case upNext
        /// Missed: the window is over, no recording, still inside the grace window.
        case missed
        /// Its recording shows in Recent calls and waits for processing there; the Up next entry goes.
        case recentCalls
        /// Nowhere: no recording and the grace window is over.
        case gone
    }

    /// PB-197: the one rule for a scheduled call (UpNext.pruneHeld and UpNext.missed). A call with a recording leaves
    /// Up next 30 min after its start, its recording stays in Recent calls; a call inside its window is Up next; a call
    /// without a recording is missed for `graceHours` after its end, then gone.
    public static func place(start: Date, calendarEnd: Date?, hasRecording: Bool, now: Date) -> Place {
        if hasRecording && start < now.addingTimeInterval(TimeInterval(-recordingTakesOverMinutes * 60)) { return .recentCalls }
        if !isMissed(start: start, calendarEnd: calendarEnd, now: now) { return .upNext }
        if now < end(start: start, calendarEnd: calendarEnd).addingTimeInterval(TimeInterval(graceHours * 3600)) { return .missed }
        return .gone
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
