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
        public var skipped: [String] = []
        public var pathsRewritten = 0
        public init() {}
    }

    /// Every string inside a JSON value that starts with `from` now starts with `to`.
    public static func rewritePaths(_ value: Any, from: String, to: String, count: inout Int) -> Any {
        if let s = value as? String {
            guard !from.isEmpty, s == from || s.hasPrefix(from + "/") else { return s }
            count += 1
            return to + String(s.dropFirst(from.count))
        }
        if let a = value as? [Any] { return a.map { rewritePaths($0, from: from, to: to, count: &count) } }
        if let d = value as? [String: Any] { return d.mapValues { rewritePaths($0, from: from, to: to, count: &count) } }
        return value
    }

    /// Copies the old folder's items into the new folder (which must not hold settings). The old folder is only read.
    /// The two settings files get the old folder's path replaced by the new one, so the new app never points into the old.
    public static func copy(from old: URL, to new: URL, fm: FileManager = .default) throws -> Result {
        var r = Result()
        try fm.createDirectory(at: new, withIntermediateDirectories: true)
        for item in ((try? fm.contentsOfDirectory(atPath: old.path)) ?? []).sorted() {
            if skipItems.contains(item) || item == markerName { continue }
            let src = old.appendingPathComponent(item), dst = new.appendingPathComponent(item)
            if fm.fileExists(atPath: dst.path) { r.skipped.append(item); continue }
            do {
                if settingsFiles.contains(item), let data = fm.contents(atPath: src.path),
                   let json = try? JSONSerialization.jsonObject(with: data) {
                    var n = 0
                    let out = rewritePaths(json, from: old.path, to: new.path, count: &n)
                    try JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]).write(to: dst, options: .atomic)
                    r.pathsRewritten += n
                } else {
                    try fm.copyItem(at: src, to: dst)
                }
                r.copied.append(item)
            } catch {
                r.skipped.append(item)
            }
        }
        return r
    }

    /// The marker left in the new folder: where the copy came from. Its presence stops a second copy.
    public struct Marker: Codable, Equatable {
        public var from: String
        public var at: String
        public var copied: [String]
        public init(from: String, at: String, copied: [String]) {
            self.from = from; self.at = at; self.copied = copied
        }
    }
}
