import Foundation

/// PB-155: each build line keeps its own folder under ~/Library/Application Support so a side-by-side build
/// (like io.github.bodco.pacenote) never opens the standard build's settings, projects or local data (Keychain
/// secrets are isolated per bundle id by SecretStore(service:)).
public enum SupportFolder {
    public static let defaultBundleID = "io.github.example.livetips"
    public static let defaultName = "LiveTips"

    /// Folder name under Application Support: "LiveTips" for the default or an empty bundle id,
    /// "LiveTips-<last dot-separated part>" for any other id.
    public static func name(bundleID: String?) -> String {
        let id = (bundleID ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !id.isEmpty, id != defaultBundleID else { return defaultName }
        guard let last = id.split(separator: ".").last, !last.isEmpty, !last.contains("/"), !last.contains("\\") else { return defaultName }
        return defaultName + "-" + last
    }

    /// Full support folder URL: a non-empty `LT_SUPPORT_DIR` wins over the bundle id rule.
    public static func url(applicationSupport: URL, bundleID: String?, envDir: String?) -> URL {
        if let d = envDir, !d.isEmpty { return URL(fileURLWithPath: d) }
        return applicationSupport.appendingPathComponent(name(bundleID: bundleID))
    }
}
