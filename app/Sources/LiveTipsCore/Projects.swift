import Foundation

/// One project the app records calls for. No secrets. Matches the Control Tower project config.
public struct Project: Codable, Equatable {
    public struct Person: Codable, Equatable {
        public var name: String
        public var role: String
        public var side: String            // "team" | "client"
        public init(name: String, role: String, side: String) { self.name = name; self.role = role; self.side = side }
    }
    public struct IndexSettings: Codable, Equatable {
        public var enabled = true
        public var extra: [String] = []    // e.g. the workspace's Notion mirror (same workspace only)
        public init() {}
    }
    public var name: String
    public var slug: String
    public var root: String
    public var config: String = ""
    public var status: String = "active"
    public var workspace: String = ""
    public var defaultLanguage: String = ""
    public var clientLanguage: String = ""
    public var audienceDefault: String = "auto"
    public var people: [Person] = []
    public var aliases: [String: String] = [:]   // transcript alias -> real name
    /// D5b: may this project's call text go to the model API? Off = local layer only.
    public var apiAllowed: Bool = true
    /// 0.12.0 (B8b): send this project's call notes, decisions, tasks, Meeting Sheet and Drive links to the Pacenote
    /// server (when signed in). Off by default: a client's or an employer's data may not be allowed to leave the Mac.
    public var serverSync: Bool = false
    public var index = IndexSettings()
    /// 0.8.7 (F3): the value of the Meetings and Risks "project" property for this project (option name or page id).
    public var notionValue = ""
    /// 0.8.7 (H): Sales mode on by default for this project's calls, and the method (rules/sales.yaml > methods).
    public var salesEnabled = false
    public var salesMethod = ""
    /// 0.8.7 (I): the CRM company this project is linked to (id and name; never a key).
    public var crmCompanyId = ""
    public var crmCompanyName = ""
    /// 0.17.0 (D38, D40.6): the organization project this project is linked to (its id, organization and name as last
    /// seen); "" when not linked. Linking turns serverSync on; the project's new calls go to that organization.
    public var orgProjectID = ""
    public var orgProjectOrg = ""
    public var orgProjectName = ""
    /// 0.17.0 (D36): new calls of this project are private (a manager sees only that they happened and how long).
    public var privateByDefault = false
    /// 0.17.0 (B6b contract 3, Bohdan 16.11): the organization the project was moved to ("" = where new calls go).
    public var orgID = ""
    /// 0.17.0 (5.2, 5.1): the project card the PM keeps on this Mac (what the project is, the client, the goal, terms
    /// for transcription and preparation, where to look). The server card of an organization project comes later.
    public var about = ""
    public var client = ""
    public var goal = ""
    public var glossary: [String] = []
    public var links: [String] = []
    /// 0.17.0 (5.1): the sample project made at the first start. While it is untouched it never syncs to the server.
    public var sample = false
    /// PB-52 G2 (S5): the project's evidence store key, a random UUID minted once while the flag `evidence_store` is on
    /// (EvidenceUID.mint). A rename or a folder change in the app keeps it. nil until minted, and then not written at all,
    /// so projects.json does not change while the flag is off. Stored as `evidence_uid`.
    public var evidenceUid: String? = nil
    /// PB-122 SX3 (1A.2): where the project is kept, as stored. nil = M1 (This Mac only) and not written at all, so
    /// projects.json does not change for a project that stays in M1 (as `evidenceUid`). Stored as `storage_mode`.
    public fileprivate(set) var storageModeValue: StorageMode? = nil
    /// The mode of the project; a missing or unknown stored value is M1.
    public var storageMode: StorageMode {
        get { storageModeValue ?? .local }
        set { storageModeValue = newValue == .local ? nil : newValue }
    }
    public var linkedToOrgProject: Bool { !orgProjectID.isEmpty && !orgProjectOrg.isEmpty }
    /// Where the project's new calls go: its organization project's organization, else the one it was moved to, else
    /// "" (where new calls go, Settings > Account).
    public var homeOrg: String { linkedToOrgProject ? orgProjectOrg : orgID }

    public init(name: String, slug: String, root: String) { self.name = name; self.slug = slug; self.root = root }

    enum CodingKeys: String, CodingKey {
        case name, slug, root, config, status, workspace, defaultLanguage, clientLanguage, audienceDefault, people, aliases,
             apiAllowed, serverSync, index, notionValue, salesEnabled, salesMethod, crmCompanyId, crmCompanyName,
             orgProjectID, orgProjectOrg, orgProjectName, privateByDefault, orgID, about, client, goal, glossary, links, sample
        case evidenceUid = "evidence_uid"
        case storageModeValue = "storage_mode"
    }

    /// 0.8.7: every field but the name is optional in the file, so new fields never drop a saved project.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        slug = (try? c.decode(String.self, forKey: .slug)) ?? name.lowercased()
        root = (try? c.decode(String.self, forKey: .root)) ?? ""
        config = (try? c.decode(String.self, forKey: .config)) ?? ""
        status = (try? c.decode(String.self, forKey: .status)) ?? "active"
        workspace = (try? c.decode(String.self, forKey: .workspace)) ?? ""
        defaultLanguage = (try? c.decode(String.self, forKey: .defaultLanguage)) ?? ""
        clientLanguage = (try? c.decode(String.self, forKey: .clientLanguage)) ?? ""
        audienceDefault = (try? c.decode(String.self, forKey: .audienceDefault)) ?? "auto"
        people = (try? c.decode([Person].self, forKey: .people)) ?? []
        aliases = (try? c.decode([String: String].self, forKey: .aliases)) ?? [:]
        apiAllowed = (try? c.decode(Bool.self, forKey: .apiAllowed)) ?? true
        serverSync = (try? c.decode(Bool.self, forKey: .serverSync)) ?? false
        index = (try? c.decode(IndexSettings.self, forKey: .index)) ?? IndexSettings()
        notionValue = (try? c.decode(String.self, forKey: .notionValue)) ?? ""
        salesEnabled = (try? c.decode(Bool.self, forKey: .salesEnabled)) ?? false
        salesMethod = (try? c.decode(String.self, forKey: .salesMethod)) ?? ""
        crmCompanyId = (try? c.decode(String.self, forKey: .crmCompanyId)) ?? ""
        crmCompanyName = (try? c.decode(String.self, forKey: .crmCompanyName)) ?? ""
        orgProjectID = (try? c.decode(String.self, forKey: .orgProjectID)) ?? ""
        orgProjectOrg = (try? c.decode(String.self, forKey: .orgProjectOrg)) ?? ""
        orgProjectName = (try? c.decode(String.self, forKey: .orgProjectName)) ?? ""
        privateByDefault = (try? c.decode(Bool.self, forKey: .privateByDefault)) ?? false
        orgID = (try? c.decode(String.self, forKey: .orgID)) ?? ""
        about = (try? c.decode(String.self, forKey: .about)) ?? ""
        client = (try? c.decode(String.self, forKey: .client)) ?? ""
        goal = (try? c.decode(String.self, forKey: .goal)) ?? ""
        glossary = (try? c.decode([String].self, forKey: .glossary)) ?? []
        links = (try? c.decode([String].self, forKey: .links)) ?? []
        sample = (try? c.decode(Bool.self, forKey: .sample)) ?? false
        evidenceUid = (try? c.decode(String.self, forKey: .evidenceUid)).flatMap { $0.isEmpty ? nil : $0 }
        // an unknown name, a wrong type or an explicit "local" all read as M1 (nil)
        let mode = StorageMode.parse(try? c.decode(String.self, forKey: .storageModeValue))
        storageModeValue = mode == .local ? nil : mode
    }
}

public struct ProjectRegistry: Codable, Equatable {
    public var projects: [Project] = []
    /// Workspaces for general calls about several projects (recordings go to the workspace folder).
    public var workspaces: [Workspace] = []
    public var lastUsed: String = ""        // "project:<slug>" or "workspace:<name>"
    /// When each target was last used for a call (target -> ISO 8601), for "Last call" in Start call.
    public var lastUsedAt: [String: String] = [:]
    /// Folders the PM excluded from the folder scan (absolute paths).
    public var excluded: [String] = []
    /// Workspace folders added by hand outside the work folder.
    public var extraWorkspaces: [String] = []
    public init() {}

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        projects = (try? c.decode([Project].self, forKey: .projects)) ?? []
        workspaces = (try? c.decode([Workspace].self, forKey: .workspaces)) ?? []
        lastUsed = (try? c.decode(String.self, forKey: .lastUsed)) ?? ""
        lastUsedAt = (try? c.decode([String: String].self, forKey: .lastUsedAt)) ?? [:]
        excluded = (try? c.decode([String].self, forKey: .excluded)) ?? []
        extraWorkspaces = (try? c.decode([String].self, forKey: .extraWorkspaces)) ?? []
    }

    /// 2026-10-26 (owner): projects without Notion or Control Tower configs. Folder projects are added;
    /// a project already known (same folder) keeps everything it has (config, people, switches).
    public mutating func merge(folders: [Project]) {
        dedupe()
        for p in folders where !projects.contains(where: { Self.norm($0.root) == Self.norm(p.root) }) {
            var q = p
            var n = 2
            while projects.contains(where: { $0.slug == q.slug }) { q.slug = p.slug + "-\(n)"; n += 1 }
            projects.append(q)
        }
        projects.sort { $0.name.lowercased() < $1.name.lowercased() }
    }

    /// PB-196: views find their project by slug, never by a stored index. After a removal the list shrinks and the
    /// indices shift before SwiftUI drops the old body: an index then traps or points at the neighbouring project.
    public func project(slug: String) -> Project? {
        projects.first { $0.slug == slug }
    }

    /// PB-196: change one project by slug; false (and nothing changes) when it is no longer in the list.
    @discardableResult
    public mutating func update(slug: String, _ change: (inout Project) -> Void) -> Bool {
        guard let i = projects.firstIndex(where: { $0.slug == slug }) else { return false }
        change(&projects[i])
        return true
    }

    /// PB-196: remove a project and remember its folder as excluded, whether or not the folder still exists
    /// (the PM may already have deleted it in Finder). Returns false when the slug is unknown.
    @discardableResult
    public mutating func exclude(slug: String) -> Bool {
        guard let p = projects.first(where: { $0.slug == slug }) else { return false }
        if !p.root.isEmpty, !excluded.contains(p.root) { excluded.append(p.root) }
        projects.removeAll { $0.slug == slug }
        return true
    }

    /// PB-196: a project whose folder is gone (removed in Finder while the app runs) is shown as missing, not crashed on.
    public static func folderMissing(_ p: Project, exists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }) -> Bool {
        !p.root.isEmpty && !exists(norm(p.root))
    }

    /// PB-195: the project folders Search calls also reads when the target is a workspace. Workspace.root is its call
    /// folder (WorkspaceScanner.callFolder): the workspace folder, its "* General" folder or the target of a live/ link,
    /// so the projects may sit beside it. A member is a project of the workspace's list or one inside its folder;
    /// archived projects are left out. A project target gets none, so a project search never reads another project.
    public func searchAlso(target: String) -> [String] {
        let t = Self.norm(target)
        guard !t.isEmpty, !projects.contains(where: { Self.norm($0.root) == t }),
              let ws = workspaces.first(where: { Self.norm($0.root) == t }) else { return [] }
        var dirs = [t]
        let parent = (t as NSString).deletingLastPathComponent
        // the "<Workspace> General" folder: its parent is the workspace folder (never the work folder of every workspace)
        if (t as NSString).lastPathComponent.lowercased().hasSuffix(" general"), (parent as NSString).lastPathComponent == ws.name {
            dirs.append(parent)
        }
        var out: [String] = []
        for p in projects where p.status != "archived" {
            let r = Self.norm(p.root)
            guard !r.isEmpty, r != t, !out.contains(r) else { continue }
            if ws.projects.contains(p.slug) || dirs.contains(where: { (r + "/").hasPrefix($0 + "/") }) { out.append(r) }
        }
        return out
    }

    public static func norm(_ path: String) -> String {
        var p = (path as NSString).expandingTildeInPath
        while p.count > 1 && p.hasSuffix("/") { p.removeLast() }
        return p
    }

    /// 2026-10-27: one project per folder. A config import wrote ".../Project/" and a folder scan
    /// ".../Project": the same folder twice. The entry with a config wins; it stays active if either was.
    public mutating func dedupe() {
        var out: [Project] = []
        for p in projects {
            let key = Self.norm(p.root)
            if !key.isEmpty, let i = out.firstIndex(where: { Self.norm($0.root) == key }) {
                var keep = out[i].config.isEmpty && !p.config.isEmpty ? p : out[i]
                if keep.evidenceUid == nil { keep.evidenceUid = out[i].evidenceUid ?? p.evidenceUid }   // PB-52 S5: one folder, one store
                if keep.storageModeValue == nil { keep.storageModeValue = out[i].storageModeValue ?? p.storageModeValue }   // PB-122: the folder keeps its mode
                if out[i].status != "archived" || p.status != "archived" { keep.status = "active" }
                keep.root = key
                out[i] = keep
            } else {
                out.append(p)
            }
        }
        projects = out
    }

    /// PB-164: thread-safe mtime/size/inode cache for projects.json so views and timers do not re-decode it on every tick.
    private final class RegistryCache: @unchecked Sendable {
        /// `fallback`: as AppConfig's: served to the main thread after a failed read with no good copy, never a disk hit.
        struct Entry { var stamp: FileStamp?; var registry: ProjectRegistry; var fallback = false }
        let lock = NSLock()
        var entries: [String: Entry] = [:]
        /// PB-164 (fix round 5): bumped by every save, as in AppConfig
        var generations: [String: Int] = [:]
        var decodes = 0
        var mainReads = 0
    }
    private static let cache = RegistryCache()
    nonisolated(unsafe) public static var onSave: ((URL, ProjectRegistry) -> Void)?

    public static var decodeCount: Int {
        cache.lock.lock(); defer { cache.lock.unlock() }; return cache.decodes
    }

    public static func resetCache() {
        cache.lock.lock(); defer { cache.lock.unlock() }
        cache.entries.removeAll()
        cache.generations.removeAll()
        cache.decodes = 0
        cache.mainReads = 0
    }

    /// PB-164 (fix round 5): how many saves `url` has had; a background read publishes only while it is unchanged.
    public static func generation(for url: URL) -> Int {
        let key = url.standardizedFileURL.path
        cache.lock.lock(); defer { cache.lock.unlock() }
        return cache.generations[key] ?? 0
    }

    public static func isCurrent(_ generation: Int, for url: URL) -> Bool { Self.generation(for: url) == generation }

    public static func loadVersioned(from url: URL) -> (registry: ProjectRegistry, generation: Int) {
        let gen = generation(for: url)
        return (load(from: url), gen)
    }

    /// Pure in-memory read of the last loaded/saved registry for `url` (no file system access).
    public static func cached(from url: URL) -> ProjectRegistry? {
        let key = url.standardizedFileURL.path
        cache.lock.lock(); defer { cache.lock.unlock() }
        return cache.entries[key]?.registry
    }

    /// Review round 10: as `AppConfig.mainServesCache`. Set by the app once its refresher keeps the cache current off the
    /// main thread; a main-thread `load` is then a memory read.
    nonisolated(unsafe) public static var mainServesCache = false

    public static func load(from url: URL) -> ProjectRegistry {
        if Thread.isMainThread {
            if mainServesCache, let r = cached(from: url) { return r }
            return mainRead(from: url)
        }
        return loadFromDisk(url)
    }

    /// The main thread's read with nothing cached yet or no refresher (see `AppConfig.mainRead`).
    static func mainRead(from url: URL) -> ProjectRegistry {
        cache.lock.lock(); cache.mainReads += 1; cache.lock.unlock()
        return loadFromDisk(url)
    }

    public static var mainReadCount: Int { cache.lock.lock(); defer { cache.lock.unlock() }; return cache.mainReads }

    private static func loadFromDisk(_ url: URL) -> ProjectRegistry {
        let key = url.standardizedFileURL.path
        let support = url.deletingLastPathComponent().path
        /// Review round 10, finding 3: a read that fails (the file's details or its bytes could not be read now, or a
        /// half-synced file does not decode) keeps the last good registry (or an empty one marked as a fallback, which
        /// is never a hit), so the next load reads again; before, an empty registry was kept under the valid stamp and
        /// every project stayed hidden until the file changed.
        func lastGood() -> ProjectRegistry {
            cache.lock.lock(); defer { cache.lock.unlock() }
            if let r = cache.entries[key]?.registry { return r }
            var empty = ProjectRegistry()
            empty.addDefaultWorkspace(support: support)
            cache.entries[key] = RegistryCache.Entry(stamp: nil, registry: empty, fallback: true)
            return empty
        }
        // File Provider can report a missing file while it replaces the local copy.
        guard case .stamp(let stamp) = FileStamp.probe(path: key) else { return lastGood() }
        cache.lock.lock()
        let startGen = cache.generations[key] ?? 0
        if let entry = cache.entries[key], entry.stamp == stamp, !entry.fallback {
            cache.lock.unlock()
            return entry.registry
        }
        cache.lock.unlock()
        guard let d = try? Data(contentsOf: url), var result = try? JSONDecoder().decode(ProjectRegistry.self, from: d) else {
            return lastGood()
        }
        result.dedupe()
        result.addDefaultWorkspace(support: support)
        cache.lock.lock(); defer { cache.lock.unlock() }
        cache.decodes += 1
        // a save landed while this read ran: keep the saved registry
        if (cache.generations[key] ?? 0) != startGen, let saved = cache.entries[key] { return saved.registry }
        cache.entries[key] = RegistryCache.Entry(stamp: stamp, registry: result)
        return result
    }

    /// 0.9.0 (owner, 2026-11-03): a call can start without a project. It goes to the app's own folder
    /// (<Application Support>/LiveTips/live), shown as the workspace "My calls". Added on load, never duplicated.
    public static let defaultWorkspaceName = "My calls"

    public mutating func addDefaultWorkspace(support: String) {
        guard !support.isEmpty, !workspaces.contains(where: { $0.name == Self.defaultWorkspaceName }) else { return }
        workspaces.append(Workspace(name: Self.defaultWorkspaceName, root: support, projects: []))
    }

    public func save(to url: URL) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        try enc.encode(self).write(to: url, options: .atomic)
        var cachedCopy = self
        cachedCopy.dedupe()
        cachedCopy.addDefaultWorkspace(support: url.deletingLastPathComponent().path)
        let key = url.standardizedFileURL.path
        let stamp = FileStamp.of(path: key)
        Self.cache.lock.lock()
        Self.cache.entries[key] = RegistryCache.Entry(stamp: stamp, registry: cachedCopy)
        Self.cache.generations[key, default: 0] += 1
        Self.cache.lock.unlock()
        Self.onSave?(url, cachedCopy)
    }

    /// 0.8.8: the workspace of a project (Project.workspace), by name.
    public func workspace(of p: Project) -> Workspace? {
        p.workspace.isEmpty ? workspaces.first { $0.projects.contains(p.slug) } : workspaces.first { $0.name == p.workspace }
    }

    /// 0.8.8 (rules/decisions.yaml > database): what a page of this project gets in a Workspace property: the value set
    /// on its workspace card, else the workspace's name; "" when the project has no workspace.
    public func notionWorkspaceValue(for p: Project) -> String {
        guard let w = workspace(of: p) else { return p.workspace }
        return w.notionValue.isEmpty ? w.name : w.notionValue
    }

    /// 0.8.8: a rescan builds the workspaces again; the values set by hand stay with the same name.
    public mutating func setWorkspaces(_ found: [Workspace]) {
        let old = Dictionary(workspaces.map { ($0.name, $0.notionValue) }, uniquingKeysWith: { a, _ in a })
        workspaces = found.map { w in var w = w; if w.notionValue.isEmpty { w.notionValue = old[w.name] ?? "" }; return w }
    }

    /// Adds or refreshes projects from imported configs. Fields the user sets in the app
    /// (apiAllowed, index, audienceDefault, workspace) survive a re-import.
    public mutating func merge(imported: [Project]) {
        for var p in imported {
            if let i = projects.firstIndex(where: { $0.slug == p.slug }) {
                let old = projects[i]
                p.apiAllowed = old.apiAllowed
                p.index = old.index
                p.audienceDefault = old.audienceDefault
                p.notionValue = old.notionValue; p.salesEnabled = old.salesEnabled; p.salesMethod = old.salesMethod
                p.crmCompanyId = old.crmCompanyId; p.crmCompanyName = old.crmCompanyName
                if p.evidenceUid == nil { p.evidenceUid = old.evidenceUid }      // PB-52 S5: matched by slug, same store
                p.storageModeValue = old.storageModeValue                        // PB-122: a re-import never resets the mode (set in the app)
                if !old.workspace.isEmpty { p.workspace = old.workspace }
                if p.root.isEmpty { p.root = old.root }
                projects[i] = p
            } else {
                projects.append(p)
            }
        }
        projects.sort { $0.name.lowercased() < $1.name.lowercased() }
    }
}

/// Reads a Control Tower project config (projects/<slug>.md): "- **key**: value" lines,
/// "## Local Paths", the team tables and the transcript alias map.
public enum ProjectConfigImporter {
    public static func parse(markdown: String, path: String = "", home: String = NSHomeDirectory()) -> Project? {
        var kv: [String: String] = [:]
        var section = ""
        var people: [Project.Person] = []
        var aliases: [String: String] = [:]
        for raw in markdown.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("## ") || line.hasPrefix("### ") {
                section = line.trimmingCharacters(in: CharacterSet(charactersIn: "# ")).lowercased()
                continue
            }
            if line.hasPrefix("- **"), let end = line.range(of: "**:") {
                let key = String(line[line.index(line.startIndex, offsetBy: 4)..<end.lowerBound])
                var value = String(line[end.upperBound...]).trimmingCharacters(in: .whitespaces)
                if let r = value.range(of: "  (") { value = String(value[..<r.lowerBound]) }   // drop trailing notes
                value = value.trimmingCharacters(in: CharacterSet(charactersIn: " `"))
                kv[key] = value
                continue
            }
            if line.hasPrefix("|") {
                let cells = line.split(separator: "|", omittingEmptySubsequences: false)
                    .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                guard cells.count >= 2, !cells[0].hasPrefix("---"), !cells[0].hasPrefix("{"),
                      cells[0] != "Name", cells[0] != "Transcript says", cells[0] != "...", !cells[0].contains("---") else { continue }
                if section.hasPrefix("team - internal") {
                    people.append(.init(name: cells[0], role: cells[1], side: "team"))
                } else if section.hasPrefix("team - client") {
                    people.append(.init(name: cells[0], role: cells[1], side: "client"))
                } else if section.hasPrefix("transcript alias map") {
                    aliases[cells[0]] = cells[1]
                }
            }
        }
        guard let slug = kv["project_slug"], !slug.isEmpty, !slug.hasPrefix("{") else { return nil }
        var root = kv["project_root"] ?? ""
        if root.hasPrefix("{") || root == "none" { root = "" }
        root = root.replacingOccurrences(of: "~~home-folder", with: home)
        if root.hasPrefix("~") { root = home + root.dropFirst() }
        var p = Project(name: kv["project_name"] ?? slug, slug: slug, root: root)
        p.config = path
        p.status = kv["status"] ?? "active"
        p.defaultLanguage = kv["default_language"] ?? ""
        p.clientLanguage = kv["client_language"] ?? ""
        p.people = people
        p.aliases = aliases
        return p
    }

    /// Every active project config in a folder (files starting with "_" and *.instructions.md skipped).
    public static func importFolder(_ dir: String) -> [Project] {
        let fm = FileManager.default
        guard let names = try? fm.contentsOfDirectory(atPath: dir) else { return [] }
        return names.sorted().compactMap { n -> Project? in
            guard n.hasSuffix(".md"), !n.hasPrefix("_"), !n.hasSuffix(".instructions.md"), n != "SKILL.md" else { return nil }
            let path = (dir as NSString).appendingPathComponent(n)
            guard let text = try? String(contentsOfFile: path, encoding: .utf8),
                  let p = parse(markdown: text, path: path), p.status != "archived" else { return nil }
            return p
        }
    }
}
