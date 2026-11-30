import Foundation
import LiveTipsCore

/// PB-155: each build line keeps its own folder under Application Support (LiveTips for the default or empty
/// bundle id, LiveTips-<last part> for any other id; LT_SUPPORT_DIR still wins).
func supportFolderPB155() {
    // Pure folder-name rule
    expect(SupportFolder.name(bundleID: "io.github.example.livetips") == "LiveTips",
           "PB-155: default bundle id keeps LiveTips")
    expect(SupportFolder.name(bundleID: "") == "LiveTips",
           "PB-155: empty bundle id keeps LiveTips")
    expect(SupportFolder.name(bundleID: nil) == "LiveTips",
           "PB-155: nil bundle id keeps LiveTips")
    expect(SupportFolder.name(bundleID: "   ") == "LiveTips",
           "PB-155: whitespace-only bundle id keeps LiveTips")
    expect(SupportFolder.name(bundleID: "io.github.bodco.pacenote") == "LiveTips-pacenote",
           "PB-155: own build bundle id gets LiveTips-pacenote")
    expect(SupportFolder.name(bundleID: "pacenote") == "LiveTips-pacenote",
           "PB-155: bundle id without dots uses the id as suffix")
    expect(SupportFolder.name(bundleID: "com.acme.tools.staging") == "LiveTips-staging",
           "PB-155: any other dotted bundle id uses its last part")
    expect(SupportFolder.name(bundleID: "io.github.bodco.pacenote.") == "LiveTips-pacenote",
           "PB-155: trailing dot still uses the last non-empty part")
    expect(SupportFolder.name(bundleID: "...") == "LiveTips",
           "PB-155: dots-only id falls back to LiveTips")
    expect(SupportFolder.name(bundleID: "a/b") == "LiveTips",
           "PB-155: slash in bundle id falls back to LiveTips")

    // Full URL resolution and LT_SUPPORT_DIR precedence
    let base = URL(fileURLWithPath: "/Users/example/Library/Application Support", isDirectory: true)
    expect(SupportFolder.url(applicationSupport: base, bundleID: "io.github.bodco.pacenote", envDir: "/tmp/demo").path == "/tmp/demo",
           "PB-155: LT_SUPPORT_DIR wins over bundle id")
    expect(SupportFolder.url(applicationSupport: base, bundleID: "io.github.example.livetips", envDir: "/tmp/demo").path == "/tmp/demo",
           "PB-155: LT_SUPPORT_DIR wins over default bundle id")
    expect(SupportFolder.url(applicationSupport: base, bundleID: "io.github.bodco.pacenote", envDir: "").path == "/Users/example/Library/Application Support/LiveTips-pacenote",
           "PB-155: empty LT_SUPPORT_DIR falls through to bundle id")
    expect(SupportFolder.url(applicationSupport: base, bundleID: "io.github.bodco.pacenote", envDir: nil).path == "/Users/example/Library/Application Support/LiveTips-pacenote",
           "PB-155: nil LT_SUPPORT_DIR uses LiveTips-pacenote for own build")
    expect(SupportFolder.url(applicationSupport: base, bundleID: "io.github.example.livetips", envDir: nil).path == "/Users/example/Library/Application Support/LiveTips",
           "PB-155: nil LT_SUPPORT_DIR uses LiveTips for default build")

    // Source wiring checks
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    let appSources = repo.appendingPathComponent("app/Sources")
    let settingsView = (try? String(contentsOf: appSources.appendingPathComponent("LiveTips/SettingsView.swift"), encoding: .utf8)) ?? ""
    expect(settingsView.contains("SupportFolder.url(") && settingsView.contains("Bundle.main.bundleIdentifier") && settingsView.contains("LT_SUPPORT_DIR"),
           "PB-155: AppPaths.support resolves through SupportFolder.url with bundle id and LT_SUPPORT_DIR")
    let callEngine = (try? String(contentsOf: appSources.appendingPathComponent("LiveTips/CallEngine.swift"), encoding: .utf8)) ?? ""
    expect(callEngine.contains("EvidencePrep.env(&env, on: sc[\"evidence\"] != nil, support: AppPaths.support.path)"),
           "PB-155: live tips engine gets AppPaths.support when project memory is enabled")

    // No non-comment hard-coded "Application Support/LiveTips" in app Swift sources
    var hardcoded: [String] = []
    for target in ["LiveTips", "LiveTipsCore"] {
        let dir = appSources.appendingPathComponent(target)
        if let e = FileManager.default.enumerator(at: dir, includingPropertiesForKeys: nil) {
            for case let u as URL in e where u.pathExtension == "swift" {
                let text = (try? String(contentsOf: u, encoding: .utf8)) ?? ""
                for (idx, line) in text.split(separator: "\n", omittingEmptySubsequences: false).enumerated() {
                    let trimmed = line.trimmingCharacters(in: .whitespaces)
                    if trimmed.hasPrefix("//") { continue }
                    if line.contains("Application Support/LiveTips") {
                        hardcoded.append("\(target)/\(u.lastPathComponent):\(idx + 1)")
                    }
                }
            }
        }
    }
    expect(hardcoded.isEmpty, "PB-155: no hard-coded Application Support/LiveTips in app Swift code (\(hardcoded.joined(separator: ", ")))")
}
