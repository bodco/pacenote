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
    // PB-197: the waiting list rule
    let stays = { (rec: Bool, after: TimeInterval) in
        UpNextWindow.staysInWaitingList(start: start, calendarEnd: end, hasRecording: rec, now: end.addingTimeInterval(after)) }
    expect(!stays(false, 3 * 3600), "PB-197: a past call without a recording is gone after the grace window")
    expect(!stays(false, 36 * 86400), "PB-197: an old unrecorded call (25.10 seen on 30.11) is gone")
    expect(stays(true, 3 * 3600) && stays(true, 86400), "PB-197: a past call with a recording waiting for processing stays")
    expect(stays(false, 3600), "PB-197: inside the grace window it still shows")
    expect(UpNextWindow.staysInWaitingList(start: start, calendarEnd: end, hasRecording: false, now: day.addingTimeInterval(10 * 60)), "PB-197: a call in progress stays")
    expect(UpNextWindow.isStale(start: start, calendarEnd: end, now: day.addingTimeInterval(15 * 86400)), "PB-163: and goes after 14 days")
    // the shown prep failure reason: no key values, one line, capped
    let fakeKey = "sk-" + String(repeating: "aB3", count: 12)
    let masked = UpNextWindow.safeReason("Incorrect API key provided: \(fakeKey). Check OPENAI_API_KEY") ?? ""
    expect(!masked.contains(fakeKey) && !masked.contains("aB3aB3aB3"), "PB-163: a key-like run is masked in the reason")
    expect(masked.hasPrefix("Incorrect API key provided") && masked.contains("OPENAI_API_KEY"), "PB-163: the rest of the reason stays")
    expect(UpNextWindow.safeReason("OpenAI API: key rejected (401)") == "OpenAI API: key rejected (401)", "PB-163: a short reason passes unchanged")
    expect(!(UpNextWindow.safeReason("line one\nline two") ?? "\n").contains("\n"), "PB-163: the reason is one line")
    expect((UpNextWindow.safeReason(String(repeating: "word ", count: 100)) ?? "").count <= 160, "PB-163: the reason is capped at 160")
    expect(UpNextWindow.safeReason(nil) == nil && UpNextWindow.safeReason("") == nil && UpNextWindow.safeReason("  \n ") == nil, "PB-163: no reason gives nil")
}
