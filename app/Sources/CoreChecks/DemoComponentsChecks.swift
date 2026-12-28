import Foundation
import LiveTipsCore

/// PB-444: Help > Demo call without the components was an empty white window. The demo window now says what happened:
/// a page that did not load (or whose script did not start) is logged by domain and number and replaced by the shared
/// PB-430 sentence with the Install button (components absent) or the demo's own sentence (components there).
/// The window code is in the app target, which a check cannot call, so this reads its source like PB-439 does.
func demoWithoutComponentsPB444() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: app.appendingPathComponent(f), encoding: .utf8)) ?? "" }
    let prompter = src("Sources/LiveTips/Prompter.swift"), menu = src("Sources/LiveTips/MenuBar.swift"), gate = src("Sources/LiveTips/ComponentsMissing.swift")
    expect(prompter.contains("didFailProvisionalNavigation") && prompter.contains("didFail navigation") && prompter.contains("webViewWebContentProcessDidTerminate"),
           "PB-444: a page that fails to load, or whose web process ends, is seen by the tips window")
    expect(prompter.contains("tips window: page did not load (") && prompter.contains("ns.domain") && prompter.contains("ns.code"),
           "PB-444: the failure goes to app.log by domain and number only")
    expect(prompter.contains("typeof window.addItems === 'function'") && prompter.contains("typeof window.setStatus === 'function'"),
           "PB-444: the demo checks that the page's script started")
    expect(prompter.contains("document.getElementById(id)") && prompter.contains("innerText.trim().length > 0") && prompter.contains("code: 3)")
           && prompter.contains("PrompterController.demoDrawLimit"), "PB-444: a page that started but drew nothing is caught, with its own number")
    expect(prompter.contains("showDemoUnavailable") && prompter.contains("DemoUnavailableView(missing:"),
           "PB-444: a demo page that failed is replaced by the explaining view, never left empty")
    expect(prompter.contains("asyncAfter(deadline: .now() + PrompterController.demoLoadLimit)"), "PB-444: a page that never answers is caught by a time limit")
    expect(gate.contains("struct DemoUnavailableView") && gate.contains("EngineGate.sentence") && gate.contains("InstallComponentsButton()")
           && gate.contains("L(\"demo.unavailable\")"), "PB-444: the view is the shared PB-430 sentence and button, or the demo's own sentence")
    expect(menu.contains("PrompterController(args: prompterArgs([\"LiveTips\", flag]))") && menu.contains("openDemo(\"--prompter-demo\")")
           && menu.contains("openDemo(\"--prompter-demo-presentation\")"), "PB-444: both demos (call, presentation) open through the one entry")
    let res = app.appendingPathComponent("Resources/i18n")
    for l in ["en", "uk"] {
        let o = (try? Data(contentsOf: res.appendingPathComponent("\(l).json"))).flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: String] } ?? [:]
        expect(!(o["demo.unavailable"] ?? "").isEmpty && !(o["components.missing"] ?? "").isEmpty && !(o["components.install"] ?? "").isEmpty,
               "PB-444: \(l) has the demo sentence and the shared components sentence and button")
        expect(!(o["demo.unavailable"] ?? "").contains("\u{2014}"), "PB-444: \(l) text has no long dash")
    }
}
