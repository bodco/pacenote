import Foundation

/// PB-23 (White-label W6): the addresses and keys that differ between build variants (Pacenote, Volya). The values
/// live only in app/variants/<id>.json; bundle.sh writes the chosen file's runtime part into Info.plist (PNVariant,
/// app/buildtools/variant.py). No address of any variant is written in the Swift sources (CoreChecks variantPB23).
/// An empty value turns that feature or link off; a missing field is empty, never another variant's value.
public struct BuildVariant: Equatable {
    public var id: String
    public var api: String          // the account server
    public var console: String      // the web console (Settings > Console)
    public var site: String         // the product site, the Google Picker page origin
    public var website: String      // Settings > About > Website
    public var privacy: String
    public var terms: String
    public var telemetry: String    // the usage fallback endpoint when the server is down
    public var source: String       // the public source repository (About: GitHub, License, the manual update check)
    public var entitlementKeys: [String: String]   // kid -> public Ed25519 key (base64url) the entitlements are checked with
    public var bundleID: String = ""  // the source tree file's bundle id (unbundled runs); a bundle has Bundle.main's
    public var support: String = ""   // PB-178: the support mail address (Help > Ask about Pacenote > Write to support); empty: no button

    /// PB-278: the small label next to the mark on Home ("Dev"); empty (Prod) shows nothing. From the variant file.
    public var badge: String = ""
    /// PB-278: the bundle id of the old app whose settings a first launch may copy (CarryOver); empty: none.
    public var carryFromBundleID: String = ""
    /// PB-278 (review round 1): the data folder under <work folder>/Tools ("LiveTips-dev" for Dev, from the variant file
    /// field ownDataFolder); empty keeps "LiveTips" (Prod and the own build). A value with a path separator is ignored.
    public var dataFolder: String = ""

    public static let infoKey = "PNVariant"
    public static let urlFields = ["api", "console", "site", "website", "privacy", "terms", "telemetry", "source"]
    public static let empty = BuildVariant(id: "", api: "", console: "", site: "", website: "", privacy: "", terms: "",
                                           telemetry: "", source: "", entitlementKeys: [:], bundleID: "", support: "")

    /// The Info.plist dictionary (flat: id, the URL fields, entitlementKeys). Nil without an id.
    public static func from(plist: Any?) -> BuildVariant? {
        guard let d = plist as? [String: Any], let id = d["id"] as? String, !id.isEmpty else { return nil }
        func s(_ k: String) -> String { ((d[k] as? String) ?? "").trimmingCharacters(in: .whitespaces) }
        return BuildVariant(id: id, api: s("api"), console: s("console"), site: s("site"), website: s("website"),
                            privacy: s("privacy"), terms: s("terms"), telemetry: s("telemetry"), source: s("source"),
                            entitlementKeys: (d["entitlementKeys"] as? [String: String]) ?? [:], bundleID: s("bundleID"), support: s("support"),
                            badge: s("badge"), carryFromBundleID: s("carryFromBundleID"),
                            dataFolder: s("dataFolder").contains("/") || s("dataFolder").hasPrefix(".") ? "" : s("dataFolder"))
    }

    /// An app/variants/<id>.json file (the URL fields sit under "urls").
    public static func from(json: Data) -> BuildVariant? {
        guard let o = (try? JSONSerialization.jsonObject(with: json)) as? [String: Any] else { return nil }
        var flat: [String: Any] = (o["urls"] as? [String: Any]) ?? [:]
        flat["id"] = o["id"]; flat["entitlementKeys"] = o["entitlementKeys"]; flat["bundleID"] = o["bundleID"]; flat["support"] = o["support"]
        flat["badge"] = o["badge"]; flat["carryFromBundleID"] = (o["carryFrom"] as? [String: Any])?["bundleID"]
        if (o["ownDataFolder"] as? Bool) == true { flat["dataFolder"] = SupportFolder.name(bundleID: o["bundleID"] as? String) }
        return from(plist: flat)
    }

    /// The Info.plist value wins. A bundled app without it gets no addresses at all (never the source tree's, so a
    /// broken Volya bundle cannot reach a Pacenote server); only an unbundled run (swift run, CoreChecks) reads the
    /// source tree's variant file.
    public static func resolve(plist: Any?, isAppBundle: Bool, devFile: () -> Data?) -> BuildVariant {
        if let v = from(plist: plist) { return v }
        if isAppBundle { return .empty }
        return devFile().flatMap { from(json: $0) } ?? .empty
    }

    /// app/variants/<id>.json in the source tree (`PN_VARIANT`, default pacenote), for unbundled runs only.
    public static func sourceTreeFile(id: String?) -> URL {
        let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let name = (id ?? "").isEmpty ? "pacenote" : id!
        return app.appendingPathComponent("variants").appendingPathComponent(name + ".json")
    }

    public static let current: BuildVariant = resolve(
        plist: Bundle.main.object(forInfoDictionaryKey: infoKey),
        isAppBundle: Bundle.main.bundleURL.pathExtension == "app",
        devFile: { try? Data(contentsOf: sourceTreeFile(id: ProcessInfo.processInfo.environment["PN_VARIANT"])) })

    /// PB-23: the app's bundle id, the Keychain service of its secrets: the bundle's own, or the source tree variant's
    /// in an unbundled run. The one place the app gets it; no bundle id is written in the sources.
    public static var appBundleID: String { Bundle.main.bundleIdentifier ?? current.bundleID }

    /// The console's host, lowercased ("" when there is no console).
    public var consoleHost: String { URL(string: console)?.host?.lowercased() ?? "" }

    /// The latest release on GitHub for the manual update check (owner/repo of `source`); nil without a GitHub source.
    public var releasesAPI: URL? {
        guard let u = BuildVariant.link(source), u.host?.lowercased() == "github.com" else { return nil }
        let parts = u.path.split(separator: "/")
        guard parts.count == 2 else { return nil }
        return URL(string: "https://api.github.com/repos/\(parts[0])/\(parts[1])/releases/latest")
    }

    /// A link to show, nil when this variant has none (the link is hidden).
    public static func link(_ s: String) -> URL? {
        guard !s.isEmpty, let u = URL(string: s), u.scheme == "https", u.host != nil else { return nil }
        return u
    }
}
