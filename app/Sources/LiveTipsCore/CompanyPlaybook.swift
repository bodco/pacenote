import Foundation

/// PB-118 (SX9): the Company playbook, an organization's own knowledge (site pages read with Research this website,
/// case studies, services, standard answers) that HELP NOW, typed questions and live tips search before they say there
/// is no data. One folder per organization on this Mac, `<support>/company/<org>`; added once, used by every call of
/// that organization. Local-first: the server never gets it and never sends it to an AI (owner decision pending on
/// PB-122, server as the source of truth). The engine part is `spikes/m0/livetips_m0/company.py`.
public enum CompanyPlaybook {
    /// The folder key of the organization: its id with only letters, digits, "-" and "_"; signed out (no organization) is "local".
    public static func key(org: String?) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-_"))
        let s = String((org ?? "").unicodeScalars.filter { allowed.contains($0) && $0.isASCII })
        return s.isEmpty ? "local" : String(s.prefix(64))
    }

    /// The playbook folder of an organization under the app's support folder.
    public static func dir(support: String, org: String?) -> String {
        ((support as NSString).appendingPathComponent("company") as NSString).appendingPathComponent(key(org: org))
    }

    /// Where Read website puts the pages of a site: `web/<host>` inside the playbook (searched; not hidden).
    public static func webDir(playbook: String, host: String) -> String {
        let h = key(org: host.replacingOccurrences(of: ".", with: "-"))
        return ((playbook as NSString).appendingPathComponent("web") as NSString).appendingPathComponent(h)
    }

    /// The sidecar config block of a call; nil when the organization has no playbook folder (nothing changes then).
    public static func sidecarBlock(support: String, org: String?, exists: (String) -> Bool) -> [String: Any]? {
        let d = dir(support: support, org: org)
        return exists(d) ? ["dir": d, "org": key(org: org)] : nil
    }

    /// The searchable files of a playbook folder (text files the engine reads), without its README.
    public static func fileCount(_ dir: String, fm: FileManager = .default) -> Int {
        guard let e = fm.enumerator(atPath: dir) else { return 0 }
        var n = 0
        for case let rel as String in e {
            let name = (rel as NSString).lastPathComponent
            if name.hasPrefix(".") || name == "README.md" { continue }
            if ["md", "txt"].contains((name as NSString).pathExtension.lowercased()) { n += 1 }
        }
        return n
    }
}
