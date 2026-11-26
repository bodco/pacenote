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

    /// The organization of a call's playbook: where the project's calls go (D36) when the account is known, else the
    /// project's own organization (offline, or before the account is refreshed), else nil ("local").
    public static func org(me: PacenoteServer.Me?, homeOrg: String) -> String? {
        let o = me.map { PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: homeOrg, me: $0) } ?? homeOrg
        return o.isEmpty ? nil : o
    }

    /// True when `path` is `folder` or inside it (symlinks resolved), so a folder added to a call never brings the
    /// playbook in as a project folder.
    public static func inside(_ path: String, _ folder: String) -> Bool {
        guard !path.isEmpty, !folder.isEmpty else { return false }
        func norm(_ p: String) -> String { (((p as NSString).expandingTildeInPath as NSString).resolvingSymlinksInPath as NSString).standardizingPath }
        let a = norm(path), b = norm(folder)
        return a == b || a.hasPrefix(b.hasSuffix("/") ? b : b + "/")
    }

    /// Where Read website writes before the pages replace the site's earlier copy: outside every playbook folder
    /// (`<support>/company/.reading/...`), so a call never searches half a read.
    public static func stagingDir(support: String, org: String?, host: String) -> String {
        let name = key(org: org) + "--" + key(org: host.replacingOccurrences(of: ".", with: "-"))
        return (((support as NSString).appendingPathComponent("company") as NSString).appendingPathComponent(".reading") as NSString)
            .appendingPathComponent(name)
    }

    /// Whether a finished Read website may replace the site's earlier copy (`earlier` = its file count): some page read,
    /// not stopped, not cut short, and when pages failed (a dropped network) only if it holds at least as many pages.
    public static func readComplete(usable: Int, errors: Int, earlier: Int, stopped: Bool, cutShort: Bool) -> Bool {
        usable > 0 && !stopped && !cutShort && (errors == 0 || usable >= earlier)
    }

    /// The end of a Read website: a complete read (pages read, not stopped, not cut short) replaces the site's earlier
    /// copy in `out`; anything else keeps the earlier copy and drops the staged pages. With no earlier copy, the pages a
    /// partial read did get are kept. Returns true when `out` now holds the staged pages.
    @discardableResult
    public static func finishRead(staged: String, out: String, complete: Bool, fm: FileManager = .default) -> Bool {
        func hasFiles(_ d: String) -> Bool {
            guard let e = fm.enumerator(atPath: d) else { return false }
            for case let rel as String in e {
                var isDir: ObjCBool = false
                if fm.fileExists(atPath: (d as NSString).appendingPathComponent(rel), isDirectory: &isDir), !isDir.boolValue { return true }
            }
            return false
        }
        defer { try? fm.removeItem(atPath: staged) }
        guard hasFiles(staged) else { return false }
        let earlier = fm.fileExists(atPath: out)
        if earlier && !complete { return false }
        try? fm.createDirectory(atPath: (out as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        guard earlier else { return (try? fm.moveItem(atPath: staged, toPath: out)) != nil }
        // the earlier copy goes aside next to the staged one (outside the playbook), then the new one moves in
        let aside = staged + ".old"
        try? fm.removeItem(atPath: aside)
        guard (try? fm.moveItem(atPath: out, toPath: aside)) != nil else { return false }
        if (try? fm.moveItem(atPath: staged, toPath: out)) != nil {
            try? fm.removeItem(atPath: aside)
            return true
        }
        try? fm.moveItem(atPath: aside, toPath: out)
        return false
    }

    /// The sidecar config block of a call; nil when the organization has no playbook folder (nothing changes then).
    /// `orLocal`: the account is not known (offline or signed out), so without the organization's folder the signed-out
    /// one, `local`, is used (the one Settings shows then).
    public static func sidecarBlock(support: String, org: String?, orLocal: Bool = false, exists: (String) -> Bool) -> [String: Any]? {
        let d = dir(support: support, org: org)
        if exists(d) { return ["dir": d, "org": key(org: org)] }
        return orLocal && org != nil ? sidecarBlock(support: support, org: nil, exists: exists) : nil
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
