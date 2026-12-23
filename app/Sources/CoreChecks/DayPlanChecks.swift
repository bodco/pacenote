import Foundation
import LiveTipsCore

/// The Day screen: any day, calls side by side, the PM's choice between overlapping calls, a colour per project.
func dayPlanChecks() {
    typealias S = DayPlan.Slot
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(identifier: "Europe/Kyiv")!
    func at(_ d: Int, _ h: Int, _ m: Int = 0, month: Int = 11) -> Date {
        cal.date(from: DateComponents(year: 2026, month: month, day: d, hour: h, minute: m))!
    }
    func s(_ id: String, _ h: Int, _ m: Int, _ h2: Int, _ m2: Int, day: Int = 18) -> S { S(id: id, start: at(day, h, m), end: at(day, h2, m2)) }

    // days
    expect(DayPlan.bounds(at(25, 12, month: 10), calendar: cal).duration == 25 * 3600, "Day: the day the clock goes back has 25 hours")
    let week = DayPlan.strip(at(18, 15), calendar: cal)
    expect(week.map { cal.component(.day, from: $0) } == [16, 17, 18, 19, 20], "Day: the strip is Monday to Friday")
    var us = cal; us.firstWeekday = 1
    expect(DayPlan.strip(at(22, 9), calendar: us).map { us.component(.day, from: $0) } == [16, 17, 18, 19, 20, 22],
           "Day: a Sunday belongs to the week before it and shows only when it is open")
    expect(DayPlan.strip(at(18, 9), calls: [s("sat", 10, 0, 11, 0, day: 21)], calendar: cal).count == 6, "Day: a Saturday with a call shows")
    let night = S(id: "n", start: at(18, 23, 30), end: at(19, 0, 30))
    expect(DayPlan.on(at(18, 1), [night], calendar: cal).count == 1 && DayPlan.on(at(19, 1), [night], calendar: cal).isEmpty,
           "Day: a call over midnight is on the day it starts")
    expect(DayPlan.hours(at(18, 1), [], calendar: cal) == 9...17, "Day: an empty day shows 9 to 17")
    expect(DayPlan.hours(at(18, 1), [s("a", 7, 30, 8, 0), s("b", 18, 0, 19, 15)], calendar: cal) == 7...20, "Day: early and late calls fit")
    expect(DayPlan.hours(at(18, 1), [night], calendar: cal) == 9...24, "Day: a call over midnight ends the line at 24")

    // side by side
    let a = s("a", 10, 0, 11, 0), b = s("b", 10, 30, 11, 30), c = s("c", 11, 0, 12, 0), d = s("d", 12, 0, 13, 0)
    let l = DayPlan.lanes([d, c, b, a])
    expect(l["a"] == .init(column: 0, columns: 2) && l["b"] == .init(column: 1, columns: 2) && l["c"] == .init(column: 0, columns: 2),
           "Day: calls joined through a third one share two columns")
    expect(l["d"] == .init(column: 0, columns: 1), "Day: back to back is not an overlap, the call has the full width")
    expect(DayPlan.lanes([]).isEmpty, "Day: no calls, no columns")

    // which one are you joining
    var ch = DayPlan.Choices()
    let day = [a, b, c, d]
    expect(DayPlan.standing(d, among: day, choices: ch) == .alone, "Day: nothing at the same time, nothing to ask")
    expect(DayPlan.standing(a, among: day, choices: ch) == .ask(["b"]) && DayPlan.standing(b, among: day, choices: ch) == .ask(["a", "c"]),
           "Day: overlapping calls are both offered, none is chosen for the PM")
    ch.join(a, among: day)
    expect(DayPlan.standing(a, among: day, choices: ch) == .joined(["b"]) && DayPlan.standing(b, among: day, choices: ch) == .left("a"),
           "Day: the chosen call keeps the other one as a row to swap to")
    expect(DayPlan.standing(c, among: day, choices: ch) == .alone, "Day: a call that overlaps only a left one is not asked about")
    ch.join(b, among: day)
    expect(ch.joined.keys.sorted() == ["b"] && DayPlan.standing(a, among: day, choices: ch) == .left("b"), "Day: a swap takes the first choice back")
    let moved = S(id: "b2", start: at(18, 10, 15), end: at(18, 11, 15))
    expect(DayPlan.standing(a, among: [a, moved], choices: ch) == .ask(["b2"]), "Day: a moved meeting asks again")
    let back = (try? JSONEncoder().encode(ch)).flatMap { try? JSONDecoder().decode(DayPlan.Choices.self, from: $0) }
    expect(back == ch, "Day: the choice survives a restart")
    ch.prune(now: at(18, 12).addingTimeInterval(31 * 86400))
    expect(ch.joined.isEmpty, "Day: choices older than a month go")

    // a colour per project
    var p = ProjectColours()
    expect(p.assign(["orbit", "northwind", ""]) && p.slot("orbit") == 0 && p.slot("northwind") == 1 && p.slots.count == 2, "Day: projects take the palette in order")
    expect(!p.assign(["northwind", "orbit"]), "Day: a known project is left alone")
    p.set("orbit", to: 5); p.set("orbit", to: 99)
    p.assign(["hiring"])
    expect(p.slot("orbit") == 5 && p.slot("northwind") == 1 && p.slot("hiring") == 0, "Day: the PM's colour stays, a new project takes a free one")
    p.assign((0..<8).map { "x\($0)" })
    expect(Set(p.slots.values).count == ProjectColours.count, "Day: every colour is used before one repeats")
    expect(p.slot(nil) == nil && p.slot("unknown") == nil, "Day: a call without a project has no colour")
    let bad = try? JSONDecoder().decode(ProjectColours.self, from: Data(#"{"slots":{"a":42,"b":2}}"#.utf8))
    expect(bad?.slots == ["b": 2], "Day: a colour that is not in the palette is dropped")
}
