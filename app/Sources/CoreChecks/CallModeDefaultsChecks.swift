import Foundation
import LiveTipsCore

/// PB-250: the call type picked in the tips window is kept for the meeting series (project and title), the reset
/// forgets it; the start request sends it, else "auto" (the engine reads the calendar).
func callModeDefaultsPB250() {
    typealias D = CallModeDefaults
    expect(D.kinds == ["client_call", "client_standup", "internal_daily", "pm_standup", "one_on_one", "rehearsal"],
           "PB-250: the six call types, as livetips_m0/call_mode.py KINDS")
    expect(D.clean(" Internal_Daily ") == "internal_daily" && D.clean("auto") == nil && D.clean(nil) == nil, "PB-250: clean")

    let suite = "pb250-checks-" + UUID().uuidString
    if let ud = UserDefaults(suiteName: suite) {
        expect(D.request(slug: "orbit", title: "Team daily", in: ud) == "auto", "PB-250: nothing kept: auto")
        D.remember("client_call", slug: "orbit", title: "Team daily", in: ud)
        expect(D.request(slug: "orbit", title: "Team Daily!", in: ud) == "client_call", "PB-250: kept for the series (same title key)")
        expect(D.request(slug: "orbit", title: "Sprint planning", in: ud) == "auto", "PB-250: another series is not touched")
        expect(D.request(slug: "acme", title: "Team daily", in: ud) == "auto", "PB-250: another project is not touched")
        D.remember("auto", slug: "orbit", title: "Team daily", in: ud)
        expect(D.request(slug: "orbit", title: "Team daily", in: ud) == "auto", "PB-250: the reset forgets the pick")
        D.remember("one_on_one", slug: "", title: "Team daily", in: ud)
        D.remember("one_on_one", slug: "orbit", title: "!!", in: ud)
        expect(D.remembered(slug: "", title: "Team daily", in: ud) == nil && D.remembered(slug: "orbit", title: "!!", in: ud) == nil,
               "PB-250: no project or no title: nothing kept")
        ud.removePersistentDomain(forName: suite)
    } else { expect(false, "PB-250: test defaults suite") }

    // wiring: the start request, the engine config and the tips window
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let read: (String) -> String = { (try? String(contentsOf: app.appendingPathComponent($0), encoding: .utf8)) ?? "" }
    let menu = read("Sources/LiveTips/MenuBar.swift"), tips = read("Sources/LiveTips/Prompter.swift")
    let engine = read("Sources/LiveTips/CallEngine.swift"), js = read("Resources/tips/tips.js")
    expect(menu.contains("\"call_kind\": CallModeDefaults.request(slug: languageSlug, title: sentTitle"), "PB-250: the start request sends the series' type")
    expect(tips.contains("CallModeDefaults.remember(v, slug:"), "PB-250: the tips window pick is kept for the series")
    expect(engine.contains("\"hiring_role\", \"call_kind\"]"), "PB-250: the tips engine gets the call type")
    expect(js.contains("key: 'call_kind', value: 'auto'") && js.contains("key: 'call_kind', value: item.slice(5)"),
           "PB-250: the window changes the type and resets it")
}
