import Foundation
import LiveTipsCore

/// rules/google.yaml > meet.find: another meeting's record never names the voices of a call.
func meetPick() {
    let t0 = Date(timeIntervalSince1970: 1_800_000_000), end = t0.addingTimeInterval(1800)
    func conf(_ n: String, _ from: Double, _ to: Double?, _ a: String = "mike@example.com") -> MeetPick.Conference {
        .init(name: n, start: t0.addingTimeInterval(from * 60), end: to.map { t0.addingTimeInterval($0 * 60) }, accounts: [a])
    }
    func pick(_ c: [MeetPick.Conference], code: Bool = false, complete: Bool = true) -> MeetPick.Choice {
        MeetPick.choose(c, byCode: code, start: t0, end: end, complete: complete)
    }
    let own = conf("a", 2, 29), before = conf("b", -50, -5)
    expect(pick([]) == .none, "meet pick: nothing found")
    expect(pick([own]) == .one(own), "meet pick: the only conference, at the call's time")
    expect(pick([conf("a", 10, 29)]) == .one(conf("a", 10, 29)) && pick([conf("a", 11, 29)]) == .ask([conf("a", 11, 29)]), "meet pick: 10 minutes away at most")
    expect(pick([conf("a", -8, -1)]) == .ask([conf("a", -8, -1)]), "meet pick: one that ended before the call is a question")
    expect(pick([conf("a", 1, nil)]) == .one(conf("a", 1, nil)), "meet pick: one still running")
    expect(pick([before, own]) == .ask([own, before]), "meet pick: two conferences are a question, the closest first")
    expect(pick([own], complete: false) == .ask([own]), "meet pick: an account not read is a question")
    expect(pick([before, own], code: true, complete: false) == .one(own) && pick([before], code: true) == .one(before), "meet pick: the code decides")
    var both = own; both.accounts = ["mike@example.com", "emily@example.com"]
    expect(pick([own, conf("a", 2, 29, "emily@example.com")]) == .one(both), "meet pick: one conference in two accounts")
    let items: [[String: Any]] = [["name": "conferenceRecords/x", "startTime": "2027-01-15T08:02:00.123Z", "endTime": "2027-01-15T08:29:00Z"], ["name": "conferenceRecords/y"]]
    let read = MeetPick.conferences(items, account: "m")
    expect(read.count == 1 && read[0].end != nil && abs(read[0].start.timeIntervalSince(t0) - 120.123) < 0.01, "meet pick: the records as Google sends them \(read)")

    func ev(_ t: String, _ from: Double, _ code: String?) -> MeetPick.Event {
        .init(title: t, start: t0.addingTimeInterval(from * 60), end: t0.addingTimeInterval(from * 60 + 1800), code: code)
    }
    func code(_ e: [MeetPick.Event], _ title: String = "Weekly sync") -> String? { MeetPick.code(e, title: title, start: t0, end: end) }
    expect(code([ev("Weekly sync", 0, "abc-defg-hij"), ev("Demo", 0, "xyz-abcd-efg")]) == "abc-defg-hij", "meet code: the event with the call's title")
    expect(code([ev("Weekly sync", 0, nil), ev("Demo", 0, "xyz-abcd-efg")]) == nil, "meet code: the call's own event is not a Meet")
    expect(code([ev("Demo", 5, "xyz-abcd-efg")]) == "xyz-abcd-efg", "meet code: the only event of that time")
    expect(code([ev("Demo", 0, "xyz-abcd-efg"), ev("Review", 0, nil)]) == nil && code([ev("Demo", 0, "a"), ev("Review", 0, "b")]) == nil, "meet code: two events, not clear")
    expect(code([ev("Weekly sync", 40, "abc-defg-hij")]) == nil && code([ev("Weekly sync", -29.9, "abc-defg-hij")]) == "abc-defg-hij" && code([]) == nil, "meet code: only the call's time")

    let utc = TimeZone(identifier: "UTC")!
    expect(MeetPick.label(own, people: ["Mike Brown", "Emily Clark"], timeZone: utc) == "08:02-08:29 · Mike Brown, Emily Clark"
           && MeetPick.label(conf("a", 2, nil), people: [], timeZone: utc) == "08:02"
           && MeetPick.label(own, people: ["A", "B", "C", "D", "E", "F"], timeZone: utc).hasSuffix("A, B, C, D +2"), "meet pick: the answer's text")

    // The app target is not linked into CoreChecks: pin the wiring.
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: app.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    expect(src("GoogleService.swift").contains("MeetPick.choose(") && !src("GoogleService.swift").contains("recs.min(by:"), "meet pick: the service asks the rule")
    expect(src("MeetAfterCall.swift").contains("case .one(let m)? = try? await"), "meet pick: the read after End call writes only a sure one")
    expect(src("MenuBar.swift").contains("meetCode: ce.liveEventID.flatMap"), "meet code: kept with the call at its end")
}
