import CryptoKit
import Foundation

/// PB-168: where a project's search index lives. Under the support folder (`<support>/index/<key>`), never inside the
/// project folder, so Google Drive and the like do not sync it. Same rule as recorder/src/semantic.py (index_key,
/// index_dir); a golden vector in CoreChecks and in the Python tests pins both.
public enum IndexLocation {
    /// The old place inside the project folder: read by the engine until the new index exists, never written or deleted.
    public static let legacyFolder = ".livetips-index"

    /// `<safe folder name>-<12 hex of sha256(real path, NFC)>`; the folder name keeps ASCII letters, digits and `._-`
    /// (anything else becomes `_`), drops leading dots and is cut to 40 characters ("project" when empty).
    public static func key(root: String) -> String {
        let expanded = (root as NSString).expandingTildeInPath
        let resolved: String = {
            guard let p = realpath(expanded, nil) else { return expanded }
            defer { free(p) }
            return String(cString: p)
        }()
        let real = resolved.precomposedStringWithCanonicalMapping
        let digest = SHA256.hash(data: Data(real.utf8)).map { String(format: "%02x", $0) }.joined().prefix(12)
        var trimmed = real
        while trimmed.count > 1 && trimmed.hasSuffix("/") { trimmed.removeLast() }
        let base = trimmed == "/" ? "" : (trimmed as NSString).lastPathComponent.precomposedStringWithCanonicalMapping
        var safe = String(String.UnicodeScalarView(base.unicodeScalars.map { s -> Unicode.Scalar in
            s.isASCII && (CharacterSet.alphanumerics.contains(s) || "._-".unicodeScalars.contains(s)) ? s : "_"
        }))
        while safe.hasPrefix(".") { safe.removeFirst() }
        safe = String(safe.prefix(40))
        return (safe.isEmpty ? "project" : safe) + "-" + digest
    }

    /// The folder every Pacenote build on this Mac shares for indexes (a cache of the project folder, so one copy is
    /// enough), from this build's support folder (AppPaths.support): a side-by-side build's `LiveTips-<x>` maps to its
    /// sibling `LiveTips`, any other folder (the default one, a demo `LT_SUPPORT_DIR`) is used as is. Same as
    /// semantic.support_dir, so `lt`, the recorder, the engine and the Cowork skill find it without being told.
    public static func support(buildSupport: URL) -> String {
        guard buildSupport.lastPathComponent.hasPrefix(SupportFolder.defaultName + "-") else { return buildSupport.path }
        return buildSupport.deletingLastPathComponent().appendingPathComponent(SupportFolder.defaultName).path
    }

    public static func dir(support: String, root: String) -> String {
        ((support as NSString).appendingPathComponent("index") as NSString).appendingPathComponent(key(root: root))
    }

    /// True once the project has an index in the new place. An old `.livetips-index` alone does not count, so the
    /// app runs `lt index` once and the engine moves its rows over (unchanged files are not embedded again).
    public static func exists(support: String, root: String) -> Bool {
        FileManager.default.fileExists(atPath: (dir(support: support, root: root) as NSString).appendingPathComponent("manifest.json"))
    }
}
