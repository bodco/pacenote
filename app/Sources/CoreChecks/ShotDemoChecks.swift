import Foundation
import LiveTipsCore

/// PB-2: the frozen clock of the shot modes. Off by default (the app's clock is the real one); on, it gives the same
/// instant every time, a Wednesday mid-morning, so the demo offsets stay on the same day and week.
func shotDemoPB2() {
    expect(!ShotDemo.active && ShotDemo.frozen == nil, "PB-2: the shot demo is off unless a shot mode turns it on")
    let before = Date(), live = ShotDemo.now, after = Date()
    expect(live >= before && live <= after, "PB-2: off, ShotDemo.now is the real time")

    var cal = Calendar(identifier: .gregorian)
    for tz in ["America/New_York", "Europe/Kyiv", "Pacific/Auckland"] {
        cal.timeZone = TimeZone(identifier: tz)!
        let r = ShotDemo.reference(calendar: cal)
        let c = cal.dateComponents([.year, .month, .day, .hour, .minute, .second, .weekday], from: r)
        expect(c.year == 2026 && c.month == 11 && c.day == 18 && c.hour == 10 && c.minute == 25 && c.second == 0,
               "PB-2: the reference is 18 Nov 2026 10:25:00 local time (\(tz): \(c))")
        expect(c.weekday == 4, "PB-2: the reference is a Wednesday (\(tz))")
        // The demo offsets of ShotMode stay on the same day (next full hour, -10 min, +5 min, an hour of calls) and the
        // same week (-3 days for the oldest recent call, +1 day for tomorrow's call).
        for off: TimeInterval in [-3600, -600, 300, 2100, 3 * 3600] {
            expect(cal.isDate(r.addingTimeInterval(off), inSameDayAs: r), "PB-2: offset \(off) s stays on the same day (\(tz))")
        }
        for days in [-2, -1, 1] {
            let d = cal.date(byAdding: .day, value: days, to: r)!
            expect(cal.isDate(d, equalTo: r, toGranularity: .weekOfYear), "PB-2: \(days) days stays in the same week (\(tz))")
        }
    }

    ShotDemo.start()
    let a = ShotDemo.now
    Thread.sleep(forTimeInterval: 0.02)
    let b = ShotDemo.now
    expect(ShotDemo.active && a == b && a == ShotDemo.reference(), "PB-2: on, the clock does not move (\(a) \(b))")
    let fixed = Date(timeIntervalSince1970: 1_800_000_000)
    ShotDemo.start(at: fixed)
    expect(ShotDemo.now == fixed, "PB-2: start(at:) freezes at the given instant")

    // Today, tomorrow and yesterday against the frozen clock (Calendar.isDateInToday uses the real one).
    let cal0 = Calendar.current
    expect(ShotDemo.isToday(fixed.addingTimeInterval(60)) == cal0.isDate(fixed.addingTimeInterval(60), inSameDayAs: fixed),
           "PB-2: isToday compares with the frozen day")
    let tomorrow = cal0.date(byAdding: .day, value: 1, to: fixed)!, yesterday = cal0.date(byAdding: .day, value: -1, to: fixed)!
    expect(ShotDemo.isTomorrow(tomorrow) && !ShotDemo.isToday(tomorrow) && !ShotDemo.isYesterday(tomorrow), "PB-2: tomorrow of the frozen day")
    expect(ShotDemo.isYesterday(yesterday) && !ShotDemo.isTomorrow(yesterday), "PB-2: yesterday of the frozen day")

    // Live timers drawn as text at the frozen time, the way Text(_, style: .timer) shows them.
    expect(ShotDemo.elapsed(since: fixed.addingTimeInterval(-14 * 60)) == "14:00", "PB-2: a 14 minute timer")
    expect(ShotDemo.elapsed(since: fixed.addingTimeInterval(-3723)) == "1:02:03", "PB-2: a timer over an hour")
    expect(ShotDemo.elapsed(since: fixed.addingTimeInterval(60)) == "0:00", "PB-2: a start in the future shows 0:00")

    // The web view's clock: Date.now() and new Date() at the frozen instant, other constructors untouched.
    let js = ShotDemo.frozenDateJS(fixed)
    expect(js.contains("var T=1800000000000,") && js.contains("F.now=function(){return T}") && js.contains("window.Date=F"),
           "PB-2: the page clock is frozen at the same instant in milliseconds")
    expect(!js.contains("\u{2014}"), "PB-2: no long dash in the script")

    ShotDemo.stop()
    expect(!ShotDemo.active && abs(ShotDemo.now.timeIntervalSinceNow) < 1, "PB-2: stop() gives the real clock back")
    let real = Date()
    expect(ShotDemo.isToday(real) == cal0.isDateInToday(real)
           && ShotDemo.isTomorrow(real.addingTimeInterval(86400)) == cal0.isDateInTomorrow(real.addingTimeInterval(86400))
           && ShotDemo.isYesterday(real.addingTimeInterval(-86400)) == cal0.isDateInYesterday(real.addingTimeInterval(-86400)),
           "PB-2: off, the day checks give the same answers as Calendar")
}
