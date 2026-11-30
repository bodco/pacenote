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

    // Project memory env passes the resolved support folder only when enabled
    let ownSupport = SupportFolder.url(applicationSupport: base, bundleID: "io.github.bodco.pacenote", envDir: nil)
    var liveEnvOn: [String: String] = ["PATH": "/usr/bin"]
    EvidencePrep.env(&liveEnvOn, on: true, support: ownSupport.path)
    expect(liveEnvOn["LT_SUPPORT_DIR"] == "/Users/example/Library/Application Support/LiveTips-pacenote",
           "PB-155: project memory env passes own build support folder when enabled")
    var liveEnvOff: [String: String] = ["PATH": "/usr/bin"]
    EvidencePrep.env(&liveEnvOff, on: false, support: ownSupport.path)
    expect(liveEnvOff["LT_SUPPORT_DIR"] == nil,
           "PB-155: project memory env leaves LT_SUPPORT_DIR unset when disabled")

    // Settings footer i18n substitutes the build's support folder name in both EN and UK
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
    let i18nDir = repo.appendingPathComponent("app/Resources/i18n")
    for lang in ["en", "uk"] {
        let data = (try? Data(contentsOf: i18nDir.appendingPathComponent("\(lang).json"))) ?? Data()
        let catalog = (try? JSONSerialization.jsonObject(with: data)) as? [String: String] ?? [:]
        let text = catalog["set.settingsSaveAutomaticallyAnd"] ?? ""
        expect(text.contains("Application Support/{folder}") && !text.contains("Application Support/LiveTips"),
               "PB-155: set.settingsSaveAutomaticallyAnd (\(lang)) uses {folder} placeholder instead of hardcoded LiveTips")
        let renderedOwn = text.replacingOccurrences(of: "{folder}", with: SupportFolder.name(bundleID: "io.github.bodco.pacenote"))
        let renderedDefault = text.replacingOccurrences(of: "{folder}", with: SupportFolder.name(bundleID: SupportFolder.defaultBundleID))
        expect(renderedOwn.contains("Application Support/LiveTips-pacenote") && renderedDefault.contains("Application Support/LiveTips"),
               "PB-155: set.settingsSaveAutomaticallyAnd (\(lang)) renders the right folder per bundle id")
    }

    // No non-comment hard-coded "Application Support/LiveTips" in Swift sources outside the one intentional
    // cross-app lock folder in MeetingCallLock.swift (shared across builds and host apps so two apps never start
    // calls for the same meeting). Also no direct .applicationSupportDirectory outside SettingsView.swift.
    let sharedLockRel = "Packages/PacenoteCalls/Sources/PacenoteCallsCore/MeetingCallLock.swift"
    var hardcoded: [String] = []
    var sawSharedLockException = false
    var directAppSupport: [String] = []
    for relRoot in ["app/Sources/LiveTips", "app/Sources/LiveTipsCore", "Packages", "Samples"] {
        let dir = repo.appendingPathComponent(relRoot)
        if let e = FileManager.default.enumerator(at: dir, includingPropertiesForKeys: nil) {
            for case let u as URL in e where u.pathExtension == "swift" {
                let rel = u.path.hasPrefix(repo.path + "/") ? String(u.path.dropFirst(repo.path.count + 1)) : u.path
                if rel.contains("/.build/") || rel.hasPrefix(".build/") { continue }
                let text = (try? String(contentsOf: u, encoding: .utf8)) ?? ""
                for (idx, line) in text.split(separator: "\n", omittingEmptySubsequences: false).enumerated() {
                    let trimmed = line.trimmingCharacters(in: .whitespaces)
                    if trimmed.hasPrefix("//") { continue }
                    if line.contains("Application Support/LiveTips") {
                        if rel == sharedLockRel && line.contains("Application Support/LiveTips/call-locks") {
                            sawSharedLockException = true
                        } else {
                            hardcoded.append("\(rel):\(idx + 1)")
                        }
                    }
                    if line.contains(".applicationSupportDirectory") && rel != "app/Sources/LiveTips/SettingsView.swift" {
                        directAppSupport.append("\(rel):\(idx + 1)")
                    }
                }
            }
        }
    }
    expect(hardcoded.isEmpty, "PB-155: no hard-coded Application Support/LiveTips in Swift code (\(hardcoded.joined(separator: ", ")))")
    expect(sawSharedLockException, "PB-155: documented shared call-locks exception still present in \(sharedLockRel)")
    expect(directAppSupport.isEmpty, "PB-155: only AppPaths.support resolves .applicationSupportDirectory (\(directAppSupport.joined(separator: ", ")))")
}
