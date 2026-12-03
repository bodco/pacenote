import Foundation
import LiveTipsCore

/// PB-161: pacenote://start?project=<slug> | ?meeting=<id> opens the call form; it carries no secret, never records by
/// itself, and anything malformed or unknown is refused with a notice.
func startLinkPB161() {
    func parse(_ s: String) -> StartLink.Request? { URL(string: s).flatMap { StartLink.parse($0) } }

    // acceptance 1: a project or a meeting, with an optional title; scheme and host in any case
    expect(parse("pacenote://start?project=acme") == .init(target: .project("acme")), "PB-161: project link")
    expect(parse("PACENOTE://Start/?project=acme") == .init(target: .project("acme")), "PB-161: case and one slash")
    expect(parse("pacenote://start?meeting=EVT-1%401800000000&title=Weekly%20with%20Emily")
           == .init(target: .meeting("EVT-1@1800000000"), title: "Weekly with Emily"), "PB-161: meeting link with a title")
    expect(parse("pacenote://start?title=Demo%20for%20Mike&project=acme")?.title == "Demo for Mike", "PB-161: any key order")

    // acceptance 2 and 3: no secret and no recording switch is accepted; malformed links are refused whole
    let bad = [
        "pacenote://start", "pacenote://start?", "pacenote://start?project=", "pacenote://start?project=%20",
        "pacenote://start?project=acme&meeting=x",            // both targets
        "pacenote://start?title=Hello",                       // no target
        "pacenote://start?project=acme&project=beta",         // repeated key
        "pacenote://start?project=acme&record=1",             // never a recording switch
        "pacenote://start?project=acme&token=abc",            // never a secret
        "pacenote://start?project=acme&key=abc",
        "pacenote://start?project=acme&autostart=true",
        "pacenote://start?project",                           // key without a value
        "pacenote://start/now?project=acme",                  // a path
        "pacenote://start?project=..%2Fetc",                  // a path separator
        "pacenote://start?project=a%5Cb",
        "pacenote://start?project=a%2Fb", "pacenote://start?project=..",
        "pacenote://start?meeting=a%0Ab",                     // control character
        "pacenote://start?project=acme#x",
        "pacenote://mike:secret@start?project=acme",
        "pacenote://start?project=" + String(repeating: "a", count: StartLink.maxProject + 1),
        "pacenote://start?meeting=" + String(repeating: "a", count: StartLink.maxMeeting + 1),
        "pacenote://start?project=acme&title=" + String(repeating: "a", count: StartLink.maxTitle + 1),
    ]
    for b in bad { expect(parse(b) == nil, "PB-161: refused \(b.prefix(70))") }
    expect(parse("pacenote://call/x") == nil && parse("https://start?project=acme") == nil, "PB-161: other links are not start links")

    // pick: a damaged start link is still a start link (its own notice, never the call link one); none = nil
    let u = { (s: String) in URL(string: s)! }
    expect(StartLink.pick([u("pacenote://start?project=acme&token=x")]) == .malformed, "PB-161: damaged start link is picked as malformed")
    expect(StartLink.pick([u("pacenote://call/abc")]) == nil, "PB-161: a call link is not a start link")
    expect(StartLink.pick([u("pacenote://start?x=1"), u("pacenote://start?project=acme")]) == .request(.init(target: .project("acme"))),
           "PB-161: a good start link among the opened URLs wins")
    expect(InviteLink.pick([u("pacenote://start?project=acme")]) == nil, "PB-161: a start link is not an invite link")

    // resolve: a known project (any case), a meeting by occurrence id or by iCalendar UID, else a notice
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    let ev: [(id: String, uid: String?, start: Date, end: Date)] = [
        ("E@1", "UID-1", now.addingTimeInterval(-7200), now.addingTimeInterval(-3600)),   // ended
        ("E@2", "UID-1", now.addingTimeInterval(3600), now.addingTimeInterval(5400)),     // next occurrence
        ("E@3", "UID-1", now.addingTimeInterval(86400), now.addingTimeInterval(88200)),
        ("F@1", "UID-2", now.addingTimeInterval(-7200), now.addingTimeInterval(-3600)),
    ]
    let projects = [(slug: "acme", name: "Acme Corp"), (slug: "проєкт-мрія", name: "Проєкт мрія")]
    let res = { (r: StartLink.Request) in StartLink.resolve(r, projects: projects, events: ev, now: now) }
    expect(res(.init(target: .project("ACME"))) == .project("acme"), "PB-161: project slug in any case")
    expect(res(.init(target: .project("gamma"))) == .notice("startLink.noProject"), "PB-161: unknown project is refused")
    expect(res(.init(target: .project("acme corp"))) == .project("acme"), "PB-161: project by its name")
    expect(parse("pacenote://start?project=%D0%BF%D1%80%D0%BE%D1%94%D0%BA%D1%82-%D0%BC%D1%80%D1%96%D1%8F").map(res) == .project("проєкт-мрія"),
           "PB-161: a Unicode slug (folder names in any language)")
    expect(res(.init(target: .meeting("E@3"))) == .meeting("E@3"), "PB-161: exact occurrence id")
    expect(res(.init(target: .meeting("UID-1"))) == .meeting("E@2"), "PB-161: UID gives the next occurrence that has not ended")
    expect(res(.init(target: .meeting("UID-2"))) == .meeting("F@1"), "PB-161: UID with only ended occurrences gives the latest")
    expect(res(.init(target: .meeting("nope"))) == .notice("startLink.noMeeting"), "PB-161: unknown meeting is refused")

    // round 1 (review): a meeting link that started the app waits for the first Google calendar load, never refused early
    expect(StartLink.step(res(.init(target: .meeting("nope"))), calendarsLoading: true) == .wait,
           "PB-161: meeting not found while calendars load waits")
    expect(StartLink.step(res(.init(target: .meeting("nope"))), calendarsLoading: false) == .act(.notice("startLink.noMeeting")),
           "PB-161: meeting not found after the load is refused")
    expect(StartLink.step(res(.init(target: .meeting("E@3"))), calendarsLoading: true) == .act(.meeting("E@3")),
           "PB-161: a found meeting opens at once")
    expect(StartLink.step(res(.init(target: .project("gamma"))), calendarsLoading: true) == .act(.notice("startLink.noProject")),
           "PB-161: an unknown project never waits for calendars")
    expect(StartLink.step(res(.init(target: .project("acme"))), calendarsLoading: true) == .act(.project("acme")),
           "PB-161: a project opens at once while calendars load")

    // the link other apps build parses back (values with spaces, &, +, @)
    let built = StartLink.url(meeting: "EVT+1@1800000000", title: "Mike & Emily: Q1")
    expect(parse(built) == .init(target: .meeting("EVT+1@1800000000"), title: "Mike & Emily: Q1"), "PB-161: built link parses back (\(built))")
    expect(StartLink.url(project: "acme") == "pacenote://start?project=acme", "PB-161: project link text")
    expect(StartLink.url() == "", "PB-161: no target, no link")

    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()

    // acceptance 2: the app side only opens the call form; it never starts a call or a recording from a link
    let src = (try? String(contentsOf: repo.appendingPathComponent("Sources/LiveTips/MenuBar.swift"), encoding: .utf8)) ?? ""
    if let a = src.range(of: "if let start = pendingStartLink {"),
       let b = src.range(of: "guard let id = pendingCallLink else", range: a.upperBound..<src.endIndex) {
        let body = String(src[a.upperBound..<b.lowerBound])
        for banned in ["launchAsync", "launch(", "CallEngine.shared.start", "startRecording", "Recorder", "accept()"] {
            expect(!body.contains(banned), "PB-161: the start link block never calls \(banned)")
        }
        expect(body.contains("StartCallWindow.getReady") && body.contains("StartCallWindow.startNow"), "PB-161: a link opens the call form")
        expect(body.contains("signedIn: a.signedIn"), "PB-161: the start link waits for the signed-in person")
        if let t = body.range(of: "m.title = t"), let d = body.range(of: "m.applyProjectDefaults()") {
            expect(t.upperBound <= d.lowerBound, "PB-161: the link's title is set before the project defaults (Sales follows its series)")
        } else { expect(false, "PB-161: project title and defaults found in the start link block") }
        expect(body.contains("StartLink.step(") && body.contains("GoogleService.shared.firstLoadPending"),
               "PB-161: the start link block waits for the first Google calendar load")
        if let s = body.range(of: "StartLink.step("), let n = body.range(of: "pendingStartLink = nil", range: s.upperBound..<body.endIndex) {
            expect(body[s.upperBound..<n.lowerBound].contains("waiting for the calendars"),
                   "PB-161: a waiting link returns before it is cleared")
        } else { expect(false, "PB-161: the link is cleared only after StartLink.step") }
    } else { expect(false, "PB-161: the start link block found in MenuBar.swift") }
    expect(src.contains("PacenoteServer.gate(") && src.contains("pendingStartLink"), "PB-161: a start link waits for the signed-in gate")
    let g = (try? String(contentsOf: repo.appendingPathComponent("Sources/LiveTips/GoogleService.swift"), encoding: .utf8)) ?? ""
    if let a = g.range(of: "private func loaded("), let b = g.range(of: "func reload()", range: a.upperBound..<g.endIndex) {
        let body = String(g[a.upperBound..<b.lowerBound])
        let r = body.range(of: "await refreshAll()"), f = body.range(of: "firstLoadPending = false"), t = body.range(of: "takePendingCallLink()")
        expect(r != nil && f != nil && t != nil && r!.upperBound <= f!.lowerBound && f!.upperBound <= t!.lowerBound,
               "PB-161: after the first Google load the flag is cleared, then the waiting link is taken again")
    } else { expect(false, "PB-161: GoogleService.loaded found") }

    // i18n: every notice exists in en and uk
    for lang in ["en", "uk"] {
        let d = (try? Data(contentsOf: repo.appendingPathComponent("Resources/i18n/\(lang).json")))
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        for k in ["startLink.bad", "startLink.noProject", "startLink.noMeeting"] {
            expect((d[k] as? String)?.isEmpty == false, "PB-161: \(lang) has \(k)")
        }
    }
}
