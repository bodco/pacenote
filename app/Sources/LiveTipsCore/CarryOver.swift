import Foundation

/// PB-278: the Dev line has its own bundle id and its own support folder. The old Volya install shared the standard
/// build's bundle id, so its settings and call data sit in the standard folder ("LiveTips"). On the first launch of
/// a variant that names such an old id (variant file field carryFrom), the settings are COPIED over, never moved, and
/// only when the old app on this Mac is the one for this variant's own server. A folder of the other server (the
/// Prod build) is never copied. Nothing is read from another app's Keychain: the Dev app asks for one new sign-in.
/// The decision is pure (CoreChecks); the app side only gathers the facts (CarryOverRunner.swift).
public enum CarryOver {
    public static let markerName = ".carried-over.json"
    /// The engine runtime and the local models are not copied: Settings > Components downloads them for the new app.
    public static let skipItems: Set<String> = [".DS_Store", "python", "python.fallback", ".venv", "models"]
    /// The files that say whether a support folder holds settings at all (a log alone does not).
    public static let settingsFiles = ["config.json", "projects.json"]

    public enum Decision: Equatable {
        case copy
        case skip(String)
    }

    /// The host of an API address, lowercased; "" when there is none.
    public static func host(_ api: String?) -> String { URL(string: api ?? "")?.host?.lowercased() ?? "" }

    /// The `kid` of each signed record in an old folder's entitlements cache (state/entitlements.json): which server's
    /// signing key the old install was checked with. Records that cannot be read give nothing.
    public static func signingKeyIDs(entitlementsCache data: Data?) -> [String] {
        guard let c = Entitlements.Cache.decode(data) else { return [] }
        var out: [String] = []
        for token in c.orgs + [c.catalog] {
            guard let head = token.split(separator: ".").first, let raw = Entitlements.unb64url(head),
                  let o = (try? JSONSerialization.jsonObject(with: raw)) as? [String: Any], let kid = o["kid"] as? String, !kid.isEmpty else { continue }
            if !out.contains(kid) { out.append(kid) }
        }
        return out
    }

    /// Two facts say which server the old install used, and either may be missing: the signing key ids in its
    /// entitlements cache (`cachedKids`, to compare with `thisKids`, this variant's own keys) and the server host in the
    /// Info.plist of the old app copies still installed (`oldAppHosts`). Any fact that names another server stops the
    /// copy; at least one fact must name this variant's own server.
    public static func decide(carryFromID: String, customSupportDir: Bool, sameFolder: Bool, markerExists: Bool,
                              targetHasSettings: Bool, sourceHasSettings: Bool, cachedKids: [String] = [], thisKids: Set<String> = [],
                              oldAppHosts: [String], thisHost: String) -> Decision {
        if carryFromID.isEmpty { return .skip("this variant has no old app to take over from") }
        if customSupportDir { return .skip("LT_SUPPORT_DIR is set") }
        if sameFolder { return .skip("the old folder is this folder") }
        if markerExists { return .skip("already carried over") }
        if targetHasSettings { return .skip("this app's folder already has settings") }
        if !sourceHasSettings { return .skip("the old folder has no settings") }
        if thisHost.isEmpty { return .skip("this variant has no server") }
        if cachedKids.contains(where: { !thisKids.contains($0) }) { return .skip("the old install was signed by another server's key") }
        if oldAppHosts.contains(where: { $0.isEmpty || $0 != thisHost }) { return .skip("the old app talks to another server") }
        if cachedKids.isEmpty && oldAppHosts.isEmpty { return .skip("nothing tells which server the old install used") }
        return .copy
    }

    public struct Result: Equatable {
        public var copied: [String] = []
        public var skipped: [String] = []     // already there in the new folder: left as is
        public var failed: [String] = []      // could not be copied (review round 1: said in the notice and the log)
        public var pathsRewritten = 0
        public init() {}
    }

    /// PB-278 (review round 1): where the old install kept its data (state/, calls, control/) and where Dev keeps it.
    /// With a work folder the data root is <work folder>/Tools/LiveTips, outside the support folder, so it must be copied
    /// on its own; nil when the old data root is the old support folder or inside it (the support copy carries it).
    /// The new root is the old one's sibling named `dataFolder` ("LiveTips-dev"): never the old root itself.
    public static func dataRoots(oldConfig: AppConfig, oldSupport: String, dataFolder: String) -> (old: String, new: String)? {
        let o = (oldConfig.effectiveAppRoot(appSupport: oldSupport, dataFolder: AppConfig.defaultDataFolder) as NSString).standardizingPath
        let s = (oldSupport as NSString).standardizingPath
        if o == s || o.hasPrefix(s + "/") { return nil }
        let parent = (o as NSString).deletingLastPathComponent
        var n = (parent as NSString).appendingPathComponent(dataFolder)
        if n == o { n += "-carried" }
        return (o, n)
    }

    /// Every string inside a JSON value that starts with `from` now starts with `to`.
    public static func rewritePaths(_ value: Any, from: String, to: String, count: inout Int) -> Any {
        rewritePaths(value, pairs: [(from, to)], count: &count)
    }

    /// The same for several (from, to) pairs: the first pair whose `from` is a whole-component prefix wins. A leading
    /// "~" is expanded before the comparison, so a path written from the home folder ("~/...") is found too.
    public static func rewritePaths(_ value: Any, pairs: [(String, String)], count: inout Int) -> Any {
        if let s = value as? String {
            let e = (s as NSString).expandingTildeInPath
            for (from, to) in pairs where !from.isEmpty && (e == from || e.hasPrefix(from + "/")) {
                count += 1
                return to + String(e.dropFirst(from.count))
            }
            return s
        }
        if let a = value as? [Any] { return a.map { rewritePaths($0, pairs: pairs, count: &count) } }
        if let d = value as? [String: Any] { return d.mapValues { rewritePaths($0, pairs: pairs, count: &count) } }
        return value
    }

    /// Copies the old folder's items into the new folder (which must not hold settings), and, when the old data root
    /// lives outside the old folder (`data`, from dataRoots), its items into the new data root. The old folders are only
    /// read. The settings files are written last, with every path into the old folders pointing to the new ones, so the
    /// new app never points into the old; a launch that stopped before them leaves no settings, so the next one tries
    /// again (items already there are kept). An item that could not be copied is listed in `failed`.
    public static func copy(from old: URL, to new: URL, data: (old: String, new: String)? = nil, fm: FileManager = .default) throws -> Result {
        var r = Result()
        try fm.createDirectory(at: new, withIntermediateDirectories: true)
        func items(_ dir: URL) -> [String] {
            ((try? fm.contentsOfDirectory(atPath: dir.path)) ?? []).filter { !skipItems.contains($0) && $0 != markerName }.sorted()
        }
        func copyTree(_ src: URL, _ dst: URL, label: String) {
            if fm.fileExists(atPath: dst.path) { r.skipped.append(label); return }
            do { try fm.copyItem(at: src, to: dst); r.copied.append(label) } catch { r.failed.append(label) }
        }
        if let d = data {
            let src = URL(fileURLWithPath: d.old), dst = URL(fileURLWithPath: d.new)
            do {
                try fm.createDirectory(at: dst, withIntermediateDirectories: true)
                for item in items(src) { copyTree(src.appendingPathComponent(item), dst.appendingPathComponent(item), label: dst.lastPathComponent + "/" + item) }
            } catch { r.failed.append(dst.lastPathComponent) }
        }
        let all = items(old)
        for item in all where !settingsFiles.contains(item) {
            copyTree(old.appendingPathComponent(item), new.appendingPathComponent(item), label: item)
        }
        var pairs = [(old.standardizedFileURL.path, new.standardizedFileURL.path)]
        if let d = data { pairs.append((d.old, d.new)) }
        for item in all where settingsFiles.contains(item) {
            let src = old.appendingPathComponent(item), dst = new.appendingPathComponent(item)
            if fm.fileExists(atPath: dst.path) { r.skipped.append(item); continue }
            do {
                if let raw = fm.contents(atPath: src.path), let json = try? JSONSerialization.jsonObject(with: raw) {
                    var n = 0
                    let out = rewritePaths(json, pairs: pairs, count: &n)
                    try JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]).write(to: dst, options: .atomic)
                    r.pathsRewritten += n
                } else {
                    try fm.copyItem(at: src, to: dst)
                }
                r.copied.append(item)
            } catch {
                r.failed.append(item)
            }
        }
        return r
    }

    /// The marker left in the new folder: where the copy came from. Its presence stops a second copy.
    public struct Marker: Codable, Equatable {
        public var from: String
        public var at: String
        public var copied: [String]
        public var failed: [String]? = nil
        public init(from: String, at: String, copied: [String], failed: [String] = []) {
            self.from = from; self.at = at; self.copied = copied; self.failed = failed.isEmpty ? nil : failed
        }
    }
}
