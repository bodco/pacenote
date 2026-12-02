import Foundation
import LiveTipsCore

/// PB-163: a call never started stops being Up next at its calendar end time.
func upNextWindowPB163() {
    let day = Date(timeIntervalSince1970: 1_800_000_000)
    let start = day, end = day.addingTimeInterval(30 * 60)
    expect(!UpNextWindow.isMissed(start: start, calendarEnd: end, now: day.addingTimeInterval(10 * 60)), "PB-163: inside the window is Now, not missed")
    expect(UpNextWindow.isMissed(start: start, calendarEnd: end, now: end), "PB-163: at the calendar end the call is missed")
    // the reported case: 11:00 call, looked at about 4 hours later, the event is no longer known (3 h of history)
    expect(UpNextWindow.isMissed(start: start, calendarEnd: nil, now: day.addingTimeInterval(4 * 3600)), "PB-163: event gone, still missed 4 h later")
    expect(!UpNextWindow.isMissed(start: start, calendarEnd: nil, now: day.addingTimeInterval(59 * 60)), "PB-163: no end known, 59 min in is still Now")
    expect(UpNextWindow.isMissed(start: start, calendarEnd: nil, now: day.addingTimeInterval(60 * 60)), "PB-163: no end known, missed after the fallback hour")
    // a stored end that is not after the start (call moved later by hand) falls back
    expect(UpNextWindow.end(start: start, calendarEnd: start.addingTimeInterval(-60)) == start.addingTimeInterval(3600), "PB-163: a stale end falls back")
    expect(!UpNextWindow.isStale(start: start, calendarEnd: end, now: day.addingTimeInterval(86400)), "PB-163: a missed call stays a day")
    expect(UpNextWindow.isStale(start: start, calendarEnd: end, now: day.addingTimeInterval(15 * 86400)), "PB-163: and goes after 14 days")
}
