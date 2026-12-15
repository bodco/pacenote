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
    // PB-9: the failed branch draws `failedRows` (on the service error block or plain); the rows and the buttons live there
    let failedBranch = region(src("Setup.swift"), from: "} else if !model.busy && !failed.isEmpty {", to: "} else if showButton")
    let failed = region(src("Setup.swift"), from: "@ViewBuilder var failedRows: some View {", to: "var nowLine")
    expect(failedBranch.contains("failedRows") && failed.contains("L(\"setup.retry\")") && failed.contains("CopyDiagnosticsButton()"),
           "PB-243: a failed required part shows Copy diagnostics next to Retry")
    let comp = region(src("OptionalComponents.swift"), from: "struct ComponentAction: View", to: "default:")
    expect(comp.contains("case .failed") && comp.contains("L(\"comp.retry\")") && comp.contains("CopyDiagnosticsButton()"),
           "PB-243: a failed optional component shows Copy diagnostics next to Retry")
    let check = src("SystemCheckView.swift")
    expect(check.contains("CopyDiagnosticsButton()") && !check.contains("L(\"diag.copy\")"), "PB-243: the System check screen uses the shared button")

    // fix round 1: the cards that say a call cannot start (Fix) have the button too
    let banner = src("CallReadyBanner.swift")
    let blocked = region(banner, from: "case .blocked(let missing):", to: "case .transcriptOnly")
    expect(blocked.contains("L(\"preflight.fix\")") && blocked.contains("CopyDiagnosticsButton()"),
           "PB-243: the blocked call card has Copy diagnostics next to Fix")
    let tipsMissing = region(banner, from: "if why == \"tips_missing\"", to: "} else {")
    expect(tipsMissing.contains("L(\"preflight.fix\")") && tipsMissing.contains("CopyDiagnosticsButton()"),
           "PB-243: the tips_missing card has Copy diagnostics next to Fix")
    let cancelled = region(src("Setup.swift"), from: "} else if model.cancelled", to: "} else if !model.busy && !failed.isEmpty {")
    expect(cancelled.contains("CopyDiagnosticsButton()"), "PB-243: a cancelled install with a failed part keeps Copy diagnostics")

    // fix round 1: the helper error card (CallEngine.ensureAudioHelper) is marked, and every place that shows it has the button
    let probe = src("SystemProbe.swift")
    expect(probe.contains("static func isHelperError(") && probe.contains("helperError(L(\"sys.helper.other\"))"),
           "PB-243: SystemProbe marks the helper error card texts")
    expect(src("CallEngine.swift").contains("SystemProbe.helperError(L(\"eng.helperWaitingApproval\"))"),
           "PB-243: the waiting-for-approval helper text is a helper error card too")
    let setupForm = src("CallSetup.swift").components(separatedBy: "SystemProbe.isHelperError(model.note) { CopyDiagnosticsButton()").count - 1
    expect(setupForm == 2, "PB-243: the call form (window and page) shows Copy diagnostics under a helper error, got \(setupForm)")
    expect(src("UpcomingCallPage.swift").contains("SystemProbe.isHelperError(note) { CopyDiagnosticsButton() }"),
           "PB-243: the upcoming call page shows Copy diagnostics under a helper error")
    expect(src("HomeWindow.swift").contains("SystemProbe.isHelperError(note) { CopyDiagnosticsButton() }"),
           "PB-243: Home shows Copy diagnostics under a helper error of a call started from it")
    expect(src("MenuBarPanel.swift").contains("action: .copyDiagnostics"), "PB-243: the menu bar start notice of a helper error has Copy diagnostics")
    let sheet = src("MeetingSheetPrep.swift").components(separatedBy: "SystemProbe.isHelperError(draft.note) { CopyDiagnosticsButton() }").count - 1
    expect(sheet == 2, "PB-243: the Meeting Sheet (Quick and Expert) shows Copy diagnostics under a helper error, got \(sheet)")
    let switchFailed = region(src("MenuBar.swift"), from: "func notifySwitchFailed(", to: "\n    }")
    expect(switchFailed.contains("SystemProbe.isHelperError(text) ? .copyDiagnostics"), "PB-243: a failed switch notice of a helper error has Copy diagnostics")
    let notice = src("NoticeCenter.swift")
    expect(notice.contains("case .copyDiagnostics: Diagnostics.copyText()"), "PB-243: the notice action copies the diagnostics")

    // the helper texts point to a place that exists for everyone, not only the Help menu
    for lang in ["en", "uk"] {
        let raw = (try? Data(contentsOf: repo.appendingPathComponent("app/Resources/i18n/\(lang).json"))) ?? Data()
        let dict = ((try? JSONSerialization.jsonObject(with: raw)) as? [String: Any]) ?? [:]
        let about = lang == "en" ? "Settings > About" : "Налаштування > Про застосунок"
        for key in ["sys.helper.newer", "sys.helper.newerUnknown", "sys.helper.signature", "sys.helper.permission", "sys.helper.other",
                    "eng.helperWaitingApproval"] {
            let s = dict[key] as? String ?? ""
            expect(s.contains(about) && !s.contains("Help >") && !s.contains("Довідка >"), "PB-243: \(lang) \(key) names \(about)")
        }
    }

    // the same look everywhere: the title key lives in the shared view, the two menus, the notice action and nowhere else
    let files = (try? FileManager.default.contentsOfDirectory(atPath: repo.appendingPathComponent("app/Sources/LiveTips").path)) ?? []
    let users = files.filter { $0.hasSuffix(".swift") && src($0).contains("L(\"diag.copy\")") }.sorted()
    expect(users == ["CopyDiagnosticsButton.swift", "MenuBar.swift", "MenuBarPanel.swift", "NoticeCenter.swift"],
           "PB-243: diag.copy is drawn only by the shared button, the two menus and the notice action, got \(users)")

    // the help cards and the docs say where it is
    let cards = (try? String(contentsOf: repo.appendingPathComponent("rules/help_cards.yaml"), encoding: .utf8)) ?? ""
    expect(cards.contains("Copy diagnostics") && cards.contains("Скопіювати діагностику"), "PB-243: a help card names Copy diagnostics (EN and UK)")
    let en = (try? String(contentsOf: repo.appendingPathComponent("docs/en/live-tips.md"), encoding: .utf8)) ?? ""
    let uk = (try? String(contentsOf: repo.appendingPathComponent("docs/uk/live-tips.md"), encoding: .utf8)) ?? ""
    expect(en.contains("Settings > About and Settings > Components"), "PB-243: the EN guide says where the button is")
    expect(uk.contains("Налаштування > Про застосунок і Налаштування > Компоненти"), "PB-243: the UK guide says where the button is")
}
