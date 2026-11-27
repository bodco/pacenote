import Foundation

/// PB-118 (SX9) + PB-133: the Company playbook, an organization's own knowledge (case studies, services, rates, standard
/// answers, links to its site) that HELP NOW, typed questions and live tips search before they say there is no data.
/// It lives on the Pacenote server, one per team organization, managed by its owners and admins in the console
/// (owner decision 26.11). The app keeps a text copy per organization on this Mac, `<support>/company/<org>`, synced in
/// the background (never during a call), and the engine searches only that copy (`spikes/m0/livetips_m0/company.py`).
/// The server only stores and lists the files: it never opens a link and sends nothing to an AI.
public enum CompanyPlaybook {
    /// The folder key of the organization: its id with only ASCII letters, digits, "-" and "_"; nil or empty is "".
    public static func key(org: String?) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-_"))
        return String(String((org ?? "").unicodeScalars.filter { allowed.contains($0) && $0.isASCII }).prefix(64))
    }

    /// `<support>/company`: every organization's copy and the hidden `.sync` folder (manifests, downloads in progress).
    public static func root(support: String) -> String { (support as NSString).appendingPathComponent("company") }

    /// The copy of an organization's playbook under the app's support folder.
    public static func dir(support: String, org: String?) -> String {
        (root(support: support) as NSString).appendingPathComponent(key(org: org))
    }

    /// The sync state of an organization (outside its copy, so the engine never searches it).
    public static func manifestPath(support: String, org: String) -> String {
        ((root(support: support) as NSString).appendingPathComponent(".sync") as NSString).appendingPathComponent(key(org: org) + ".json")
    }

    /// The organization of a call's playbook: where the project's calls go (D36) when the account is known, else the
    /// project's own organization, else the one new calls went to when the account was last loaded (offline start).
    public static func org(me: PacenoteServer.Me?, homeOrg: String, lastDefault: String = "") -> String? {
        let o = me.map { PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: homeOrg, me: $0) }
            ?? (homeOrg.isEmpty ? lastDefault : homeOrg)
        return key(org: o).isEmpty ? nil : o
    }

    /// True when `path` is `folder` or inside it (symlinks resolved), so a folder added to a call never brings the
    /// playbook in as a project folder.
    public static func inside(_ path: String, _ folder: String) -> Bool {
        guard !path.isEmpty, !folder.isEmpty else { return false }
        func norm(_ p: String) -> String { (((p as NSString).expandingTildeInPath as NSString).resolvingSymlinksInPath as NSString).standardizingPath }
        let a = norm(path), b = norm(folder)
        return a == b || a.hasPrefix(b.hasSuffix("/") ? b : b + "/")
    }

    /// The sidecar config block of a call; nil when the organization has no copy on this Mac or its copy has no
    /// searchable file (an empty playbook is no playbook: no no-evidence rule, no playbook card; nothing changes then).
    public static func sidecarBlock(support: String, org: String?, searchable: (String) -> Bool) -> [String: Any]? {
        guard let org, !key(org: org).isEmpty else { return nil }
        let d = dir(support: support, org: org)
        return searchable(d) ? ["dir": d, "org": key(org: org)] : nil
    }

    /// True when the copy holds at least one text copy (a sync keeps only the server items' files there, never hidden).
    public static func hasFiles(_ folder: String) -> Bool {
        ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).contains { !$0.hasPrefix(".") && $0 != "README.md" }
    }

    // MARK: server list (GET /v1/orgs/{org}/playbook)

    public struct Item: Equatable {
        public var id: String, kind: String, name: String, version: Int, url: String
        public init(id: String, kind: String, name: String, version: Int, url: String = "") {
            self.id = id; self.kind = kind; self.name = name; self.version = version; self.url = url
        }
    }

    /// The live items of the server's list (tombstones are left out: what is not live is removed here).
    public static func items(_ d: Data) -> [Item]? {
        guard let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let a = o["items"] as? [[String: Any]] else { return nil }
        return a.compactMap { i in
            guard let id = i["id"] as? String, !key(org: id).isEmpty, let v = i["version"] as? Int else { return nil }
            return Item(id: id, kind: (i["kind"] as? String) ?? "file", name: (i["name"] as? String) ?? "", version: v,
                        url: (i["url"] as? String) ?? "")
        }
    }

    /// Files the engine reads as they are; every other file type is turned into text on this Mac (sheet/readers.py).
    public static let textTypes: Set<String> = ["md", "markdown", "txt", "csv"]

    /// The name of an item's text copy: its name without the type, only safe characters, never hidden, with the id's
    /// start so two items of the same name never share a file. The engine cites it as "Company playbook › <file>".
    public static func fileName(_ i: Item) -> String {
        var stem = i.kind == "link" ? i.name : (i.name as NSString).deletingPathExtension
        stem = String(stem.unicodeScalars.map { CharacterSet.alphanumerics.contains($0) || " -_".unicodeScalars.contains($0) ? Character($0) : "_" })
        stem = stem.trimmingCharacters(in: CharacterSet(charactersIn: " _-."))
        if stem.isEmpty { stem = i.kind == "link" ? "link" : "file" }
        return String(stem.prefix(80)) + "-" + String(key(org: i.id).prefix(8)) + ".md"
    }

    /// The text kept for an item: a title, then the readable text (the reader's first line with its state is dropped).
    /// A link is kept as its name and address: Pacenote does not open it.
    public static func copyText(_ i: Item, body: String) -> String? {
        if i.kind == "link" { return "# \(i.name)\n\nLink: \(i.url)\n" }
        var b = body
        if b.hasPrefix("<!-- pacenote-read ") { b = b.firstIndex(of: "\n").map { String(b[b.index(after: $0)...]) } ?? "" }
        b = b.trimmingCharacters(in: .whitespacesAndNewlines)
        return b.isEmpty ? nil : "# \(i.name)\n\n\(b)\n"
    }

    // MARK: the copy on this Mac

    public struct Entry: Codable, Equatable {
        public var name: String, version: Int
        /// The text copy's file name; "" when the file has no readable text (counted, not searched).
        public var file: String
    }

    public struct Manifest: Codable, Equatable {
        /// The list's ETag, set only when every item was copied (else the next sync asks for the whole list again).
        public var etag: String = ""
        public var items: [String: Entry] = [:]
        public var synced: Date?
        public init() {}
        public var files: Int { items.values.filter { !$0.file.isEmpty }.count }
        public var unreadable: Int { items.values.filter { $0.file.isEmpty }.count }
    }

    public static func manifest(support: String, org: String) -> Manifest? {
        guard let d = FileManager.default.contents(atPath: manifestPath(support: support, org: org)) else { return nil }
        return try? JSONDecoder().decode(Manifest.self, from: d)
    }

    static func save(_ m: Manifest, support: String, org: String) {
        let p = manifestPath(support: support, org: org)
        try? FileManager.default.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true,
                                                 attributes: [.posixPermissions: 0o700])
        if let d = try? JSONEncoder().encode(m) { try? d.write(to: URL(fileURLWithPath: p), options: .atomic) }
    }

    /// Removes an organization's copy and its sync state (no access any more, or signed out).
    public static func remove(support: String, org: String) {
        guard !key(org: org).isEmpty else { return }
        try? FileManager.default.removeItem(atPath: dir(support: support, org: org))
        try? FileManager.default.removeItem(atPath: manifestPath(support: support, org: org))
    }

    /// Removes the copies of organizations not in `keep` (left the organization, or signed out with `keep` empty).
    public static func prune(support: String, keep: Set<String>) {
        let fm = FileManager.default, r = root(support: support), kept = Set(keep.map { key(org: $0) })
        for name in (try? fm.contentsOfDirectory(atPath: r)) ?? [] where !name.hasPrefix(".") && !kept.contains(name) {
            try? fm.removeItem(atPath: (r as NSString).appendingPathComponent(name))
        }
        let s = (r as NSString).appendingPathComponent(".sync")
        for name in (try? fm.contentsOfDirectory(atPath: s)) ?? [] {
            let base = (name as NSString).deletingPathExtension
            if name.hasSuffix(".json") && kept.contains(base) { continue }
            try? fm.removeItem(atPath: (s as NSString).appendingPathComponent(name))
        }
    }

    // MARK: sync

    public enum Outcome: Equatable { case unchanged, updated, removed, failed, stoppedForCall }

    /// One sync of an organization's playbook. `get(path, ifNoneMatch)` is the signed-in server request (data, status,
    /// ETag); `toText(src, out)` turns a downloaded file into its text in `out` (.md) and deletes `src`; `inCall` is
    /// asked before every request, so a call that starts stops the sync (nothing is requested during a call).
    /// A cancelled task stops the same way. 304: nothing to do. 404/410: no playbook for this person (a personal
    /// organization, or access lost), the copy is removed. A network, plan (403) or server error keeps the copy.
    public static func sync(org: String, support: String,
                            get: (String, String?) async throws -> (Data, Int, String?),
                            toText: (String, String) async -> Bool,
                            inCall: () async -> Bool, now: Date = Date()) async -> Outcome {
        let fm = FileManager.default
        guard !key(org: org).isEmpty else { return .failed }
        if Task.isCancelled { return .stoppedForCall }
        if await inCall() { return .stoppedForCall }
        let folder = dir(support: support, org: org)
        let had = manifest(support: support, org: org)
        var m = had ?? Manifest()
        let base = "/v1/orgs/\(org)/playbook"
        let ask = (had != nil && fm.fileExists(atPath: folder) && !m.etag.isEmpty) ? m.etag : nil
        guard let (d, code, etag) = try? await get(base, ask) else { return .failed }
        if code == 304 { return .unchanged }
        if [404, 410].contains(code) { remove(support: support, org: org); return .removed }
        guard code == 200, let live = items(d) else { return .failed }
        try? fm.createDirectory(atPath: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        // deleted on the server (a tombstone, or gone from the list): the copy goes
        let ids = Set(live.map(\.id))
        for (id, e) in m.items where !ids.contains(id) {
            if !e.file.isEmpty { try? fm.removeItem(atPath: (folder as NSString).appendingPathComponent(e.file)) }
            m.items[id] = nil
        }
        m.etag = ""
        save(m, support: support, org: org)
        var complete = true
        for i in live {
            let file = fileName(i), old = m.items[i.id]
            let have = old.map { $0.version == i.version && ($0.file.isEmpty || fm.fileExists(atPath: (folder as NSString).appendingPathComponent($0.file))) } ?? false
            if have { continue }
            let stop = Task.isCancelled ? true : await inCall()
            if stop { save(m, support: support, org: org); return .stoppedForCall }
            var body = ""
            if i.kind != "link" {
                guard let (data, c, _) = try? await get(base + "/" + i.id, nil), c == 200 else { complete = false; continue }
                let ext = (i.name as NSString).pathExtension.lowercased()
                if textTypes.contains(ext) {
                    body = String(decoding: data, as: UTF8.self)
                } else {
                    let tmp = ((root(support: support) as NSString).appendingPathComponent(".sync") as NSString)
                        .appendingPathComponent("tmp-" + UUID().uuidString)
                    try? fm.createDirectory(atPath: tmp, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                    let src = (tmp as NSString).appendingPathComponent(key(org: i.id) + (ext.isEmpty ? "" : "." + key(org: ext)))
                    let out = (tmp as NSString).appendingPathComponent(key(org: i.id) + ".md")
                    let read = fm.createFile(atPath: src, contents: data) ? await toText(src, out) : false
                    if read { body = (try? String(contentsOfFile: out, encoding: .utf8)) ?? "" }
                    try? fm.removeItem(atPath: tmp)     // the download never stays, also when it could not be read
                    // the reader did not run (no engine yet): tried again next time; a file without text is counted
                    guard read else { complete = false; continue }
                }
            }
            if let old, !old.file.isEmpty, old.file != file { try? fm.removeItem(atPath: (folder as NSString).appendingPathComponent(old.file)) }
            if let text = copyText(i, body: body) {
                guard (try? Data(text.utf8).write(to: URL(fileURLWithPath: (folder as NSString).appendingPathComponent(file)), options: .atomic)) != nil
                else { complete = false; continue }
                m.items[i.id] = Entry(name: i.name, version: i.version, file: file)
            } else {
                m.items[i.id] = Entry(name: i.name, version: i.version, file: "")
            }
        }
        // a file in the copy that no item names (an older sync's leftover) is never searched
        let named = Set(m.items.values.map(\.file))
        for f in (try? fm.contentsOfDirectory(atPath: folder)) ?? [] where !named.contains(f) {
            try? fm.removeItem(atPath: (folder as NSString).appendingPathComponent(f))
        }
        if complete { m.etag = etag ?? "" }
        m.synced = now
        save(m, support: support, org: org)
        return complete ? .updated : .failed
    }
}
