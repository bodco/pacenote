import AppKit
import LiveTipsCore

/// PB-278: the app side of CarryOver. At launch (main.swift, before anything reads the support folder) it gathers the
/// facts, asks CarryOver.decide and copies; the first window after that says once what was carried over. It reads
/// only the old folder and the old app's Info.plist (its server); never another app's Keychain.
enum CarryOverRunner {
    private static var support: URL { AppPaths.support }
    private static let announcedKey = "carryOverAnnounced"     // UserDefaults of this app: the notice was shown

    /// How many items the copy carried over, while the notice has not been shown yet (nil: nothing to say).
    nonisolated(unsafe) private static var pendingCount: Int?
    /// How many items could not be copied (the notice says so; app.log names them).
    nonisolated(unsafe) private static var pendingFailed = 0

    static func runAtLaunch() {
        let v = BuildVariant.current
        guard !v.carryFromBundleID.isEmpty else { return }
        let fm = FileManager.default
        let new = support        // AppPaths.support is the one place that resolves Application Support (PB-155)
        let old = new.deletingLastPathComponent().appendingPathComponent(SupportFolder.name(bundleID: v.carryFromBundleID))
        let markerURL = new.appendingPathComponent(CarryOver.markerName)
        func hasSettings(_ dir: URL) -> Bool { CarryOver.settingsFiles.contains { fm.fileExists(atPath: dir.appendingPathComponent($0).path) } }
        let env = ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] ?? ""
        // The copy was made in an earlier launch whose notice never showed (the first launch from a disk image moves the
        // app and starts again): say it now. The UserDefaults flag makes it once.
        if env.isEmpty, !UserDefaults.standard.bool(forKey: announcedKey),
           let data = try? Data(contentsOf: markerURL), let m = try? JSONDecoder().decode(CarryOver.Marker.self, from: data) {
            pendingCount = m.copied.count
            pendingFailed = m.failed?.count ?? 0
        }
        // Which server did the old install use? Two facts, either may be missing: the signing key of its entitlements
        // cache (the cache sits in the old config's app root) and the Info.plist of the old app copies still installed.
        let oldConfig = AppConfig.load(from: old.appendingPathComponent("config.json"))
        // the old install used the old rule (<work folder>/Tools/LiveTips), not this variant's own data folder
        let oldRoot = oldConfig.effectiveAppRoot(appSupport: old.path, dataFolder: AppConfig.defaultDataFolder)
        let cache = URL(fileURLWithPath: oldRoot).appendingPathComponent("state/entitlements.json")
        let kids = CarryOver.signingKeyIDs(entitlementsCache: fm.contents(atPath: cache.path))
        let hosts = NSWorkspace.shared.urlsForApplications(withBundleIdentifier: v.carryFromBundleID).map { url -> String in
            let d = Bundle(url: url)?.object(forInfoDictionaryKey: BuildVariant.infoKey) as? [String: Any]
            return CarryOver.host(d?["api"] as? String)
        }
        let decision = CarryOver.decide(
            carryFromID: v.carryFromBundleID, customSupportDir: !env.isEmpty,
            sameFolder: old.standardizedFileURL.path == new.standardizedFileURL.path,
            markerExists: fm.fileExists(atPath: markerURL.path),
            targetHasSettings: hasSettings(new), sourceHasSettings: hasSettings(old),
            cachedKids: kids, thisKids: Set(v.entitlementKeys.keys), oldAppHosts: hosts, thisHost: CarryOver.host(v.api))
        guard case .copy = decision else {
            if case .skip(let why) = decision, !why.hasPrefix("this variant") { AppLog.app("carry-over: skipped (\(why))") }
            return
        }
        do {
            // Review round 1: with a work folder the old data (state/, calls) sits in <work folder>/Tools/LiveTips;
            // it is copied to this variant's own data folder (Dev: Tools/LiveTips-dev), never shared.
            let data = CarryOver.dataRoots(oldConfig: oldConfig, oldSupport: old.path, dataFolder: AppConfig.dataFolder)
            let r = try CarryOver.copy(from: old, to: new, data: data)
            let m = CarryOver.Marker(from: old.path, at: ISO8601DateFormatter().string(from: Date()), copied: r.copied, failed: r.failed)
            try JSONEncoder().encode(m).write(to: markerURL, options: .atomic)
            UserDefaults.standard.set(false, forKey: announcedKey)
            pendingCount = r.copied.count
            pendingFailed = r.failed.count
            AppLog.app("carry-over: copied \(r.copied.count) items from \(old.lastPathComponent)\(data.map { " and \($0.old)" } ?? ""), "
                       + "\(r.skipped.count) already there, \(r.pathsRewritten) paths rewritten"
                       + (r.failed.isEmpty ? "" : "; not copied: \(r.failed.joined(separator: ", "))"))
        } catch {
            AppLog.app("carry-over: failed (\(error.localizedDescription)); nothing was changed in the old folder")
        }
    }

    /// Once: what was carried over and the new sign-in. No file is read on the main thread here (the facts were gathered
    /// before the app started). The flag is set before the window opens, so a quit or a relaunch never repeats it.
    @MainActor static func announceIfNeeded() {
        guard let n = pendingCount else { return }
        pendingCount = nil
        UserDefaults.standard.set(true, forKey: announcedKey)
        let text = L("carry.body", ["count": String(n)]) + (pendingFailed > 0 ? " " + L("carry.partial", ["count": String(pendingFailed)]) : "")
        _ = MovePrompt.run(title: L("carry.title"), text: text, buttons: [.init(L("carry.ok"), primary: true)])
    }
}
