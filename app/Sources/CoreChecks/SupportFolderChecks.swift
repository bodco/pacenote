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
    expect(SupportFolder.name(bundleID: "a\\b") == "LiveTips",
           "PB-155: backslash in bundle id falls back to LiveTips")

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
        let hasExactFolder: (String, String) -> Bool = { rendered, folder in
            guard let r = rendered.range(of: "Application Support/\(folder)") else { return false }
            if r.upperBound == rendered.endIndex { return true }
            let next = rendered[r.upperBound]
            return !next.isLetter && !next.isNumber && next != "-" && next != "_"
        }
        expect(hasExactFolder(renderedOwn, "LiveTips-pacenote") && !renderedOwn.contains("{folder}")
               && hasExactFolder(renderedDefault, "LiveTips") && !renderedDefault.contains("Application Support/LiveTips-")
               && !renderedDefault.contains("{folder}"),
               "PB-155: set.settingsSaveAutomaticallyAnd (\(lang)) renders the exact folder per bundle id")
    }

    // Live tips engine environment passes SupportFolder.url only when EvidenceLive.sidecarBlock turned memory on
    var reg = ProjectRegistry()
    var withMemory = Project(name: "Northpoint", slug: "northpoint", root: "/w/Northpoint")
    withMemory.evidenceUid = "uid-n"
    reg.projects = [withMemory, Project(name: "Globex", slug: "globex", root: "/w/Globex")]
    let workState = "/Users/example/work/Tools/LiveTips/state/ai-routes.json"
    for (bundleID, expectedFolder) in [("io.github.bodco.pacenote", "LiveTips-pacenote"),
                                       (SupportFolder.defaultBundleID, "LiveTips")] {
        let support = SupportFolder.url(applicationSupport: base, bundleID: bundleID, envDir: nil).path
        var scOn: [String: Any] = ["variant": "app"]
        if let ev = EvidenceLive.sidecarBlock(flagOn: true, registry: reg, root: "/w/Northpoint") {
            for (k, v) in ev { scOn[k] = v }
        }
        var envOn = ["LT_AI_STATE": workState]
        EvidenceLive.env(&envOn, sidecarConfig: scOn, support: support)
        expect(envOn["LT_SUPPORT_DIR"] == "/Users/example/Library/Application Support/\(expectedFolder)"
               && envOn["LT_AI_STATE"] == workState,
               "PB-155: EvidenceLive.env sets LT_SUPPORT_DIR to \(expectedFolder) when project memory is on")
    }
    var scOff: [String: Any] = ["variant": "app"]
    if let ev = EvidenceLive.sidecarBlock(flagOn: false, registry: reg, root: "/w/Northpoint") {
        for (k, v) in ev { scOff[k] = v }
    }
    var envOff = ["LT_AI_STATE": workState]
    EvidenceLive.env(&envOff, sidecarConfig: scOff, support: "/Users/example/Library/Application Support/LiveTips-pacenote")
    expect(envOff["LT_SUPPORT_DIR"] == nil && envOff["LT_AI_STATE"] == workState,
           "PB-155: EvidenceLive.env leaves env unchanged when project memory is off")
    var scNoUid: [String: Any] = ["variant": "app"]
    if let ev = EvidenceLive.sidecarBlock(flagOn: true, registry: reg, root: "/w/Globex") {
        for (k, v) in ev { scNoUid[k] = v }
    }
    var envNoUid = ["LT_AI_STATE": workState]
    EvidenceLive.env(&envNoUid, sidecarConfig: scNoUid, support: "/Users/example/Library/Application Support/LiveTips-pacenote")
    expect(envNoUid["LT_SUPPORT_DIR"] == nil && envNoUid["LT_AI_STATE"] == workState,
           "PB-155: EvidenceLive.env leaves env unchanged when project has no evidenceUid")

    // Structural wiring invariants (LiveTips is an executable target so CoreChecks cannot import it directly)
    let stripLineComments: (Substring) -> String = { block in
        block.split(separator: "\n", omittingEmptySubsequences: false).map { line -> Substring in
            if let c = line.range(of: "//") { return line[..<c.lowerBound] }
            return line
        }.joined(separator: "\n")
    }
    let callEngineSrc = (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/CallEngine.swift"), encoding: .utf8)) ?? ""
    if let liveStart = callEngineSrc.range(of: "\"-m\", \"livetips_m0.live\""),
       let liveEnd = callEngineSrc.range(of: "p.environment = env", range: liveStart.upperBound..<callEngineSrc.endIndex) {
        let liveLaunchCode = stripLineComments(callEngineSrc[liveStart.lowerBound..<liveEnd.upperBound])
        let callsEvidenceLive = liveLaunchCode.split(separator: "\n").contains { line in
            line.contains("EvidenceLive.env(") && line.contains("support: AppPaths.support.path")
        }
        expect(callsEvidenceLive,
               "PB-155: CallEngine live tips launch passes AppPaths.support.path through EvidenceLive.env")
    } else {
        expect(false, "PB-155: CallEngine live tips launch block found")
    }
    let settingsSrc = (try? String(contentsOf: repo.appendingPathComponent("app/Sources/LiveTips/SettingsView.swift"), encoding: .utf8)) ?? ""
    let settingsCode = stripLineComments(settingsSrc[...])
    expect(settingsCode.contains("SupportFolder.name(bundleID: Bundle.main.bundleIdentifier)")
           && settingsCode.contains("SupportFolder.url(")
           && settingsCode.contains("L(\"set.settingsSaveAutomaticallyAnd\", [\"folder\": AppPaths.folderName])"),
           "PB-155: SettingsView resolves AppPaths and footer folder through SupportFolder")

    // No non-comment hard-coded "Application Support/LiveTips" in Swift sources outside the one intentional
    // cross-app lock folder in MeetingCallLock.swift (shared across builds and host apps so two apps never start
    // calls for the same meeting). Also no direct .applicationSupportDirectory outside SettingsView.swift.
    let sharedLockRel = "Packages/PacenoteCalls/Sources/PacenoteCallsCore/MeetingCallLock.swift"
    var hardcoded: [String] = []
    var sawSharedLockException = false
    var directAppSupport: [String] = []
    for relRoot in ["app/Sources/LiveTips", "app/Sources/LiveTipsCore", "app/Helpers", "Packages", "Samples", "recorder/src"] {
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
