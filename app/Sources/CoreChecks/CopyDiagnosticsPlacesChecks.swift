import Foundation

/// PB-243: Copy diagnostics is easy to find. Reads the Swift sources (the views are not in LiveTipsCore), so taking the
/// button out of a place, or drawing a second copy of it, fails here.
func copyDiagnosticsPlacesPB243() {
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    func src(_ name: String) -> String {
        (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/" + name), encoding: .utf8)) ?? ""
    }
    /// The text from `start` up to the next `end` (or the end of the file); empty when `start` is gone.
    func region(_ text: String, from start: String, to end: String) -> String {
        guard let s = text.range(of: start) else { return "" }
        let rest = text[s.upperBound...]
        return String(text[s.lowerBound..<(rest.range(of: end)?.lowerBound ?? text.endIndex)])
    }
    let shared = src("CopyDiagnosticsButton.swift")
    expect(shared.contains("struct CopyDiagnosticsButton: View") && shared.contains("L(\"diag.copy\")") && shared.contains("Diagnostics.copyText"),
           "PB-243: one shared CopyDiagnosticsButton view calls Diagnostics.copyText")
    expect(shared.contains("L(\"diag.copied\")"), "PB-243: the shared button says what was copied right next to itself")

    let about = region(src("SettingsView.swift"), from: "struct AboutView: View", to: "\n    func isOK(")
    expect(about.contains("CopyDiagnosticsButton()"), "PB-243: Settings > About has Copy diagnostics")
    expect(src("SettingsComponents.swift").contains("CopyDiagnosticsButton()"), "PB-243: Settings > Components has Copy diagnostics")
    let setupWindow = region(src("Setup.swift"), from: "struct SetupView: View", to: "struct SetupLoader")
    expect(setupWindow.contains("CopyDiagnosticsButton()"), "PB-243: the Setup window has Copy diagnostics")
    let failed = region(src("Setup.swift"), from: "} else if !model.busy && !failed.isEmpty {", to: "} else if showButton")
    expect(failed.contains("L(\"setup.retry\")") && failed.contains("CopyDiagnosticsButton()"),
           "PB-243: a failed required part shows Copy diagnostics next to Retry")
    let comp = region(src("OptionalComponents.swift"), from: "struct ComponentAction: View", to: "default:")
    expect(comp.contains("case .failed") && comp.contains("L(\"comp.retry\")") && comp.contains("CopyDiagnosticsButton()"),
           "PB-243: a failed optional component shows Copy diagnostics next to Retry")
    let check = src("SystemCheckView.swift")
    expect(check.contains("CopyDiagnosticsButton()") && !check.contains("L(\"diag.copy\")"), "PB-243: the System check screen uses the shared button")

    // the same look everywhere: the title key lives in the shared view, the two menus and nowhere else
    let files = (try? FileManager.default.contentsOfDirectory(atPath: repo.appendingPathComponent("app/Sources/LiveTips").path)) ?? []
    let users = files.filter { $0.hasSuffix(".swift") && src($0).contains("L(\"diag.copy\")") }.sorted()
    expect(users == ["CopyDiagnosticsButton.swift", "MenuBar.swift", "MenuBarPanel.swift"],
           "PB-243: diag.copy is drawn only by the shared button and the two menus, got \(users)")

    // the help cards and the docs say where it is
    let cards = (try? String(contentsOf: repo.appendingPathComponent("rules/help_cards.yaml"), encoding: .utf8)) ?? ""
    expect(cards.contains("Copy diagnostics") && cards.contains("Скопіювати діагностику"), "PB-243: a help card names Copy diagnostics (EN and UK)")
    let en = (try? String(contentsOf: repo.appendingPathComponent("docs/en/live-tips.md"), encoding: .utf8)) ?? ""
    let uk = (try? String(contentsOf: repo.appendingPathComponent("docs/uk/live-tips.md"), encoding: .utf8)) ?? ""
    expect(en.contains("Settings > About and Settings > Components"), "PB-243: the EN guide says where the button is")
    expect(uk.contains("Налаштування > Про застосунок і Налаштування > Компоненти"), "PB-243: the UK guide says where the button is")
}
